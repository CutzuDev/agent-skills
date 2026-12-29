/*
 * smc_fan.c — Minimal macOS IOKit AppleSMC fan reader/writer.
 * Supports both Apple Silicon (flt + Ftst + F{i}Md) and Intel (fpe2 + FS! ).
 *
 * Build:
 *   clang -O2 -Wall -Wextra -framework IOKit -framework CoreFoundation smc_fan.c -o smc_fan
 *
 * Usage:
 *   smc_fan status                 # Prints JSON with all fans + Ftst + FS!
 *   smc_fan read <KEY>             # Prints JSON for a single 4-char SMC key
 *   smc_fan write-float <KEY> <f>  # Writes float/fpe2 RPM key (requires root)
 *   smc_fan write-u8 <KEY> <n>     # Writes ui8 key (requires root)
 *   smc_fan write-u16 <KEY> <n>    # Writes ui16 key (requires root)
 */

#include <IOKit/IOKitLib.h>
#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define KERNEL_INDEX_SMC 2
#define SMC_CMD_READ_KEYINFO 9
#define SMC_CMD_READ_BYTES 5
#define SMC_CMD_WRITE_BYTES 6

#define EXIT_PERM_DENIED 13

typedef struct {
    char major;
    char minor;
    char build;
    char reserved[1];
    uint16_t release;
} SMCKeyData_vers_t;

typedef struct {
    uint16_t version;
    uint16_t length;
    uint32_t cpuPLimit;
    uint32_t gpuPLimit;
    uint32_t memPLimit;
} SMCKeyData_pLimitData_t;

typedef struct {
    uint32_t dataSize;
    uint32_t dataType;
    char dataAttributes;
} SMCKeyData_keyInfo_t;

typedef struct {
    uint32_t key;
    SMCKeyData_vers_t vers;
    SMCKeyData_pLimitData_t pLimitData;
    SMCKeyData_keyInfo_t keyInfo;
    char result;
    char status;
    char data8;
    uint32_t data32;
    uint8_t bytes[32];
} SMCKeyData_t;

typedef struct {
    int exists;
    char key[5];
    char type[5];
    uint32_t size;
    uint8_t attr;
    uint8_t bytes[32];
    kern_return_t kr;
    int smc_result;
} SMCVal_t;

static uint32_t str2u32(const char *s) {
    return ((uint32_t)(uint8_t)s[0] << 24) |
           ((uint32_t)(uint8_t)s[1] << 16) |
           ((uint32_t)(uint8_t)s[2] << 8) |
           ((uint32_t)(uint8_t)s[3]);
}

static void u322str(uint32_t v, char out[5]) {
    out[0] = (char)((v >> 24) & 0xff);
    out[1] = (char)((v >> 16) & 0xff);
    out[2] = (char)((v >> 8) & 0xff);
    out[3] = (char)(v & 0xff);
    out[4] = '\0';
}

static io_connect_t smc_open(void) {
    io_service_t svc =
        IOServiceGetMatchingService(kIOMainPortDefault, IOServiceMatching("AppleSMC"));
    if (!svc) {
        fprintf(stderr, "Error: AppleSMC IOKit service not found.\n");
        return 0;
    }
    io_connect_t conn = 0;
    kern_return_t kr = IOServiceOpen(svc, mach_task_self(), 0, &conn);
    IOObjectRelease(svc);
    if (kr != kIOReturnSuccess) {
        fprintf(stderr, "Error: IOServiceOpen(AppleSMC) failed (kr=0x%x).\n", kr);
        return 0;
    }
    return conn;
}

static int smc_get_key_info(io_connect_t conn, const char *key, SMCVal_t *val) {
    memset(val, 0, sizeof(*val));
    strncpy(val->key, key, 4);
    val->key[4] = '\0';

    SMCKeyData_t in = {0}, out = {0};
    size_t outSize = sizeof(SMCKeyData_t);
    in.key = str2u32(key);
    in.data8 = SMC_CMD_READ_KEYINFO;

    kern_return_t kr =
        IOConnectCallStructMethod(conn, KERNEL_INDEX_SMC, &in, sizeof(in), &out, &outSize);
    val->kr = kr;
    val->smc_result = (int)(unsigned char)out.result;
    if (kr != kIOReturnSuccess || out.result != 0) {
        val->exists = 0;
        return -1;
    }
    val->exists = 1;
    val->size = out.keyInfo.dataSize;
    val->attr = (uint8_t)out.keyInfo.dataAttributes;
    u322str(out.keyInfo.dataType, val->type);
    return 0;
}

static int smc_read_key(io_connect_t conn, const char *key, SMCVal_t *val) {
    if (smc_get_key_info(conn, key, val) != 0) {
        return -1;
    }
    SMCKeyData_t in = {0}, out = {0};
    size_t outSize = sizeof(SMCKeyData_t);
    in.key = str2u32(key);
    in.keyInfo.dataSize = val->size;
    in.data8 = SMC_CMD_READ_BYTES;

    kern_return_t kr =
        IOConnectCallStructMethod(conn, KERNEL_INDEX_SMC, &in, sizeof(in), &out, &outSize);
    val->kr = kr;
    val->smc_result = (int)(unsigned char)out.result;
    if (kr != kIOReturnSuccess || out.result != 0) {
        return -1;
    }
    uint32_t copy_len = val->size < 32 ? val->size : 32;
    memcpy(val->bytes, out.bytes, copy_len);
    return 0;
}

static int smc_write_bytes(io_connect_t conn, const char *key, const uint8_t *bytes, uint32_t size,
                           kern_return_t *out_kr, int *out_res) {
    SMCKeyData_t in = {0}, out = {0};
    size_t outSize = sizeof(SMCKeyData_t);
    in.key = str2u32(key);
    in.keyInfo.dataSize = size;
    in.data8 = SMC_CMD_WRITE_BYTES;
    memcpy(in.bytes, bytes, size < 32 ? size : 32);

    kern_return_t kr =
        IOConnectCallStructMethod(conn, KERNEL_INDEX_SMC, &in, sizeof(in), &out, &outSize);
    if (out_kr) *out_kr = kr;
    if (out_res) *out_res = (int)(unsigned char)out.result;
    if (kr != kIOReturnSuccess || out.result != 0) {
        return -1;
    }
    return 0;
}

static int decode_float(const SMCVal_t *v, double *out) {
    if (!v->exists) return -1;
    if (strcmp(v->type, "flt ") == 0 && v->size == 4) {
        float f = 0.0f;
        memcpy(&f, v->bytes, 4);
        *out = (double)f;
        return 0;
    }
    if (strcmp(v->type, "fpe2") == 0 && v->size == 2) {
        uint16_t raw = ((uint16_t)v->bytes[0] << 8) | (uint16_t)v->bytes[1];
        *out = (double)raw / 4.0;
        return 0;
    }
    return -1;
}

static int decode_uint(const SMCVal_t *v, uint32_t *out) {
    if (!v->exists) return -1;
    if (strcmp(v->type, "ui8 ") == 0 && v->size == 1) {
        *out = (uint32_t)v->bytes[0];
        return 0;
    }
    if (strcmp(v->type, "ui16") == 0 && v->size == 2) {
        *out = ((uint32_t)v->bytes[0] << 8) | (uint32_t)v->bytes[1];
        return 0;
    }
    return -1;
}

static void print_json_str(const char *s) {
    putchar('"');
    for (const unsigned char *p = (const unsigned char *)s; *p; p++) {
        if (*p == '"' || *p == '\\') {
            putchar('\\');
            putchar(*p);
        } else if (*p >= 32 && *p < 127) {
            putchar(*p);
        }
    }
    putchar('"');
}

static void print_opt_double(int ok, double v) {
    if (!ok || isnan(v) || isinf(v)) {
        printf("null");
    } else {
        printf("%.2f", v);
    }
}

static void print_opt_uint(int ok, uint32_t v) {
    if (!ok) {
        printf("null");
    } else {
        printf("%u", v);
    }
}

static int cmd_status(io_connect_t conn) {
    SMCVal_t fnum_v, ftst_v, fs_v;
    uint32_t fan_count = 0;
    if (smc_read_key(conn, "FNum", &fnum_v) != 0 || decode_uint(&fnum_v, &fan_count) != 0) {
        fprintf(stderr, "Error: failed to read FNum from AppleSMC.\n");
        return 1;
    }

    int has_ftst = (smc_read_key(conn, "Ftst", &ftst_v) == 0);
    uint32_t ftst_val = 0;
    int ftst_ok = has_ftst && (decode_uint(&ftst_v, &ftst_val) == 0);

    int has_fs = (smc_read_key(conn, "FS! ", &fs_v) == 0);
    uint32_t fs_val = 0;
    int fs_ok = has_fs && (decode_uint(&fs_v, &fs_val) == 0);

    printf("{\n");
    printf("  \"fan_count\": %u,\n", fan_count);
    printf("  \"ftst_supported\": %s,\n", has_ftst ? "true" : "false");
    printf("  \"ftst\": ");
    print_opt_uint(ftst_ok, ftst_val);
    printf(",\n");
    printf("  \"fs_mask_supported\": %s,\n", has_fs ? "true" : "false");
    printf("  \"fs_mask\": ");
    print_opt_uint(fs_ok, fs_val);
    printf(",\n");
    printf("  \"fans\": [\n");

    for (uint32_t i = 0; i < fan_count && i < 16; i++) {
        char k_ac[5], k_mn[5], k_mx[5], k_tg[5], k_md[5], k_id[5];
        snprintf(k_ac, sizeof(k_ac), "F%uAc", i);
        snprintf(k_mn, sizeof(k_mn), "F%uMn", i);
        snprintf(k_mx, sizeof(k_mx), "F%uMx", i);
        snprintf(k_tg, sizeof(k_tg), "F%uTg", i);
        snprintf(k_md, sizeof(k_md), "F%uMd", i);
        snprintf(k_id, sizeof(k_id), "F%uID", i);

        SMCVal_t v_ac, v_mn, v_mx, v_tg, v_md, v_id;
        double ac = 0, mn = 0, mx = 0, tg = 0;
        uint32_t md = 0;

        int ac_ok = (smc_read_key(conn, k_ac, &v_ac) == 0 && decode_float(&v_ac, &ac) == 0);
        int mn_ok = (smc_read_key(conn, k_mn, &v_mn) == 0 && decode_float(&v_mn, &mn) == 0);
        int mx_ok = (smc_read_key(conn, k_mx, &v_mx) == 0 && decode_float(&v_mx, &mx) == 0);
        int tg_ok = (smc_read_key(conn, k_tg, &v_tg) == 0 && decode_float(&v_tg, &tg) == 0);
        int md_ok = (smc_read_key(conn, k_md, &v_md) == 0 && decode_uint(&v_md, &md) == 0);

        char label[32] = "";
        if (smc_read_key(conn, k_id, &v_id) == 0 && v_id.size >= 5) {
            size_t copy_n = v_id.size > 4 ? (v_id.size - 4) : 0;
            if (copy_n >= sizeof(label)) copy_n = sizeof(label) - 1;
            memcpy(label, v_id.bytes + 4, copy_n);
            label[copy_n] = '\0';
        }
        if (label[0] == '\0') {
            if (fan_count == 2) {
                snprintf(label, sizeof(label), "%s", i == 0 ? "Left" : "Right");
            } else {
                snprintf(label, sizeof(label), "Fan %u", i);
            }
        }

        int manual = 0;
        if (md_ok) {
            if (ftst_ok) {
                manual = (ftst_val != 0 && md == 1);
            } else {
                manual = (md == 1);
            }
        } else if (fs_ok) {
            manual = ((fs_val >> i) & 1u) != 0;
        }

        printf("    {\n");
        printf("      \"index\": %u,\n", i);
        printf("      \"label\": ");
        print_json_str(label);
        printf(",\n");
        printf("      \"actual_rpm\": ");
        print_opt_double(ac_ok, ac);
        printf(",\n");
        printf("      \"min_rpm\": ");
        print_opt_double(mn_ok, mn);
        printf(",\n");
        printf("      \"max_rpm\": ");
        print_opt_double(mx_ok, mx);
        printf(",\n");
        printf("      \"target_rpm\": ");
        print_opt_double(tg_ok, tg);
        printf(",\n");
        printf("      \"target_type\": ");
        if (v_tg.exists) {
            print_json_str(v_tg.type);
        } else {
            printf("null");
        }
        printf(",\n");
        printf("      \"mode_supported\": %s,\n", md_ok ? "true" : "false");
        printf("      \"mode_raw\": ");
        print_opt_uint(md_ok, md);
        printf(",\n");
        printf("      \"mode\": \"%s\"\n", manual ? "manual" : "auto");
        printf("    }%s\n", (i + 1 < fan_count) ? "," : "");
    }

    printf("  ]\n");
    printf("}\n");
    return 0;
}

static int cmd_read_one(io_connect_t conn, const char *key) {
    if (strlen(key) != 4) {
        fprintf(stderr, "Error: SMC key must be exactly 4 characters.\n");
        return 2;
    }
    SMCVal_t v;
    if (smc_read_key(conn, key, &v) != 0) {
        fprintf(stderr, "Error: failed to read SMC key '%s' (kr=0x%x smc_result=%d).\n", key,
                v.kr, v.smc_result);
        return 1;
    }
    double fval = 0;
    uint32_t uval = 0;
    int f_ok = (decode_float(&v, &fval) == 0);
    int u_ok = (decode_uint(&v, &uval) == 0);

    printf("{\"key\": ");
    print_json_str(v.key);
    printf(", \"type\": ");
    print_json_str(v.type);
    printf(", \"size\": %u, \"float\": ", v.size);
    print_opt_double(f_ok, fval);
    printf(", \"uint\": ");
    print_opt_uint(u_ok, uval);
    printf(", \"hex\": \"");
    for (uint32_t i = 0; i < v.size && i < 32; i++) printf("%02x", v.bytes[i]);
    printf("\"}\n");
    return 0;
}

static int report_write_error(const char *key, kern_return_t kr, int smc_res) {
    if (kr == kIOReturnNotPrivileged || smc_res == 132 || smc_res == 133) {
        fprintf(stderr,
                "Error: permission denied writing SMC key '%s' (kr=0x%x smc_result=%d). Root privileges (sudo) are required.\n",
                key, kr, smc_res);
        return EXIT_PERM_DENIED;
    }
    fprintf(stderr, "Error: failed writing SMC key '%s' (kr=0x%x smc_result=%d).\n", key, kr,
            smc_res);
    return 1;
}

static int cmd_write_float(io_connect_t conn, const char *key, const char *val_str) {
    if (strlen(key) != 4) {
        fprintf(stderr, "Error: SMC key must be exactly 4 characters.\n");
        return 2;
    }
    char *end = NULL;
    double dv = strtod(val_str, &end);
    if (!end || *end != '\0' || isnan(dv) || isinf(dv) || dv < 0.0) {
        fprintf(stderr, "Error: invalid numeric value '%s'.\n", val_str);
        return 2;
    }

    SMCVal_t info;
    if (smc_get_key_info(conn, key, &info) != 0) {
        fprintf(stderr, "Error: SMC key '%s' does not exist.\n", key);
        return 1;
    }

    uint8_t bytes[32] = {0};
    if (strcmp(info.type, "flt ") == 0 && info.size == 4) {
        float f = (float)dv;
        memcpy(bytes, &f, 4);
    } else if (strcmp(info.type, "fpe2") == 0 && info.size == 2) {
        long scaled = lround(dv * 4.0);
        if (scaled < 0) scaled = 0;
        if (scaled > 65535) scaled = 65535;
        bytes[0] = (uint8_t)((scaled >> 8) & 0xff);
        bytes[1] = (uint8_t)(scaled & 0xff);
    } else {
        fprintf(stderr, "Error: SMC key '%s' has unsupported float type '%s' (size %u).\n", key,
                info.type, info.size);
        return 1;
    }

    kern_return_t kr = 0;
    int res = 0;
    if (smc_write_bytes(conn, key, bytes, info.size, &kr, &res) != 0) {
        return report_write_error(key, kr, res);
    }
    return 0;
}

static int cmd_write_uint(io_connect_t conn, const char *key, const char *val_str, uint32_t bits) {
    if (strlen(key) != 4) {
        fprintf(stderr, "Error: SMC key must be exactly 4 characters.\n");
        return 2;
    }
    char *end = NULL;
    unsigned long uv = strtoul(val_str, &end, 0);
    if (!end || *end != '\0') {
        fprintf(stderr, "Error: invalid integer value '%s'.\n", val_str);
        return 2;
    }

    SMCVal_t info;
    if (smc_get_key_info(conn, key, &info) != 0) {
        fprintf(stderr, "Error: SMC key '%s' does not exist.\n", key);
        return 1;
    }

    uint8_t bytes[32] = {0};
    if (bits == 8 && info.size == 1) {
        bytes[0] = (uint8_t)(uv & 0xff);
    } else if (bits == 16 && info.size == 2) {
        bytes[0] = (uint8_t)((uv >> 8) & 0xff);
        bytes[1] = (uint8_t)(uv & 0xff);
    } else {
        fprintf(stderr, "Error: SMC key '%s' has size %u (expected %u bytes).\n", key, info.size,
                bits / 8);
        return 1;
    }

    kern_return_t kr = 0;
    int res = 0;
    if (smc_write_bytes(conn, key, bytes, info.size, &kr, &res) != 0) {
        return report_write_error(key, kr, res);
    }
    return 0;
}

int main(int argc, char **argv) {
    if (argc < 2) {
        fprintf(stderr, "Usage: %s <status|read KEY|write-float KEY VAL|write-u8 KEY VAL|write-u16 KEY VAL>\n", argv[0]);
        return 2;
    }

    io_connect_t conn = smc_open();
    if (!conn) return 1;

    int rc = 2;
    if (strcmp(argv[1], "status") == 0) {
        rc = cmd_status(conn);
    } else if (strcmp(argv[1], "read") == 0 && argc == 3) {
        rc = cmd_read_one(conn, argv[2]);
    } else if (strcmp(argv[1], "write-float") == 0 && argc == 4) {
        rc = cmd_write_float(conn, argv[2], argv[3]);
    } else if (strcmp(argv[1], "write-u8") == 0 && argc == 4) {
        rc = cmd_write_uint(conn, argv[2], argv[3], 8);
    } else if (strcmp(argv[1], "write-u16") == 0 && argc == 4) {
        rc = cmd_write_uint(conn, argv[2], argv[3], 16);
    } else {
        fprintf(stderr, "Error: invalid arguments.\n");
        rc = 2;
    }

    IOServiceClose(conn);
    return rc;
}
