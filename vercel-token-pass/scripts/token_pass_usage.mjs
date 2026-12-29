#!/usr/bin/env node
/**
 * Check Vercel Token Pass usage, 5-hour window meter, and AI Gateway credits.
 * Zero external dependencies — runs on Node.js 18+ across Windows, macOS, and Linux.
 */

import fs from "node:fs";
import os from "node:os";
import path from "node:path";

const DEFAULT_BASE_URL = "https://ai-gateway.vercel.sh";
const REQUEST_TIMEOUT_MS = 15_000;

function printGuide() {
  console.log(`Vercel Token Pass Usage Helper

Usage:
  node token_pass_usage.mjs [status] [options]
  node token_pass_usage.mjs guide

Commands:
  status                 Show live Token Pass monthly allowance, 5-hour window,
                         reset times, and AI Gateway credit balance (default).
  guide | help           Print this quick usage guide.

Options:
  --json                 Print structured JSON summary (no secrets included).
  --raw                  Print the raw /v1/credits API response JSON.
  --from-pi              Ignore AI_GATEWAY_API_KEY env var and read Pi auth.json.
  --key-file <path>      Read the API key from a specific file (never CLI argv).
  --base-url <url>       Override AI Gateway base URL (default: ${DEFAULT_BASE_URL}).
  -h, --help             Show this help message.

Credential resolution order (never printed):
  1. --key-file <path>
  2. AI_GATEWAY_API_KEY environment variable (unless --from-pi is passed)
  3. $PI_CODING_AGENT_DIR/auth.json or ~/.pi/agent/auth.json
     ("vercel-token-pass" first, then "vercel-ai-gateway")

Dashboard:
  https://vercel.com/d?to=/%5Bteam%5D/~/ai-gateway/token-pass`);
}

function parseArgs(argv) {
  const opts = {
    command: "status",
    json: false,
    raw: false,
    fromPi: false,
    keyFile: null,
    baseUrl: DEFAULT_BASE_URL,
  };

  let commandSet = false;
  for (let i = 0; i < argv.length; i++) {
    const arg = argv[i];
    if (arg === "-h" || arg === "--help") {
      opts.command = "guide";
      commandSet = true;
    } else if (arg === "--json") {
      opts.json = true;
    } else if (arg === "--raw") {
      opts.raw = true;
    } else if (arg === "--from-pi") {
      opts.fromPi = true;
    } else if (arg === "--key-file") {
      opts.keyFile = argv[++i];
      if (!opts.keyFile) throw new Error("--key-file requires a path");
    } else if (arg === "--base-url") {
      opts.baseUrl = argv[++i];
      if (!opts.baseUrl) throw new Error("--base-url requires a URL");
    } else if (!arg.startsWith("-") && !commandSet) {
      opts.command = arg;
      commandSet = true;
    } else {
      throw new Error(`Unknown argument: ${arg}`);
    }
  }
  return opts;
}

function resolveApiKey(opts) {
  if (opts.keyFile) {
    const raw = fs.readFileSync(opts.keyFile, "utf8").trim();
    if (!raw) throw new Error(`Key file is empty: ${opts.keyFile}`);
    return { key: raw, source: `file (${opts.keyFile})` };
  }

  if (!opts.fromPi && process.env.AI_GATEWAY_API_KEY?.trim()) {
    return {
      key: process.env.AI_GATEWAY_API_KEY.trim(),
      source: "env (AI_GATEWAY_API_KEY)",
    };
  }

  const agentDir =
    process.env.PI_CODING_AGENT_DIR?.trim() ||
    path.join(os.homedir(), ".pi", "agent");
  const authPath = path.join(agentDir, "auth.json");

  if (!fs.existsSync(authPath)) {
    throw new Error(
      `No API key found. Set AI_GATEWAY_API_KEY or configure "vercel-token-pass" / "vercel-ai-gateway" in ${authPath}.`
    );
  }

  let auth;
  try {
    auth = JSON.parse(fs.readFileSync(authPath, "utf8"));
  } catch (err) {
    throw new Error(`Failed to parse ${authPath}: ${err.message}`);
  }

  for (const provider of ["vercel-token-pass", "vercel-ai-gateway"]) {
    const entry = auth?.[provider];
    const key = typeof entry === "string" ? entry.trim() : entry?.key?.trim();
    if (key && !key.startsWith("!")) {
      return { key, source: `${authPath} (${provider})` };
    }
  }

  throw new Error(
    `No "vercel-token-pass" or "vercel-ai-gateway" API key found in ${authPath}.`
  );
}

function toNum(val) {
  const n = Number(val);
  return Number.isFinite(n) ? n : null;
}

function formatNum(val, decimals = 4) {
  const n = toNum(val);
  if (n === null) return "n/a";
  return n.toFixed(decimals).replace(/\.?0+$/, (m) => (m.startsWith(".") ? "" : m));
}

function formatPct(used, total) {
  if (used === null || total === null || total <= 0) return null;
  return (used / total) * 100;
}

const PARTIAL_BLOCKS = ["", "▏", "▎", "▍", "▌", "▋", "▊", "▉"];

function progressBar(pct, width = 20) {
  if (pct === null || !Number.isFinite(pct)) return "[" + "?".repeat(width) + "]";
  const clamped = Math.max(0, Math.min(100, pct));
  const exact = (clamped / 100) * width;
  let full = Math.floor(exact);
  let fracIdx = Math.floor((exact - full) * 8);
  if (clamped > 0 && full === 0 && fracIdx === 0) fracIdx = 1;
  if (full >= width) {
    full = width;
    fracIdx = 0;
  }
  const partial = fracIdx > 0 ? PARTIAL_BLOCKS[fracIdx] : "";
  const empty = Math.max(0, width - full - (partial ? 1 : 0));
  return `[${"█".repeat(full)}${partial}${"░".repeat(empty)}]`;
}

function formatRelative(iso) {
  if (!iso) return "";
  const target = Date.parse(iso);
  if (!Number.isFinite(target)) return "";
  const diffMs = target - Date.now();
  const isPast = diffMs < 0;
  const totalSec = Math.floor(Math.abs(diffMs) / 1000);
  if (totalSec < 60) return isPast ? "just now" : "in <1m";
  const days = Math.floor(totalSec / 86400);
  const hours = Math.floor((totalSec % 86400) / 3600);
  const mins = Math.floor((totalSec % 3600) / 60);
  const parts = [];
  if (days > 0) parts.push(`${days}d`);
  if (hours > 0 || days > 0) parts.push(`${hours}h`);
  if (days === 0) parts.push(`${mins}m`);
  const span = parts.join(" ");
  return isPast ? `${span} ago` : `in ${span}`;
}

function formatTimestamp(iso) {
  if (!iso) return "n/a";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  const local = d.toLocaleString(undefined, {
    year: "numeric",
    month: "short",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
    timeZoneName: "short",
  });
  const rel = formatRelative(iso);
  return rel ? `${local} (${rel}) [${iso}]` : `${local} [${iso}]`;
}

function roundClean(n, decimals = 10) {
  return n === null ? null : Number(n.toFixed(decimals));
}

function buildSummary(data, source) {
  const tp = data?.token_pass ?? null;
  const granted = toNum(tp?.granted);
  const remaining = toNum(tp?.remaining);
  const monthlyUsed =
    granted !== null && remaining !== null
      ? roundClean(Math.max(0, granted - remaining))
      : toNum(data?.total_used);
  const monthlyPct = formatPct(monthlyUsed, granted);

  const win = tp?.window ?? null;
  const winLimit = toNum(win?.limit);
  const winUsed = toNum(win?.used);
  const winRemaining =
    winLimit !== null && winUsed !== null
      ? roundClean(Math.max(0, winLimit - winUsed))
      : null;
  const winPct = formatPct(winUsed, winLimit);

  return {
    keySource: source,
    active: Boolean(tp),
    monthly: tp
      ? {
          granted,
          used: monthlyUsed,
          remaining,
          percentUsed: monthlyPct !== null ? Number(monthlyPct.toFixed(2)) : null,
          bar: progressBar(monthlyPct),
          resetsAt: tp.resets_at ?? null,
          resetsIn: formatRelative(tp.resets_at),
        }
      : null,
    window: win
      ? {
          limit: winLimit,
          used: winUsed,
          remaining: winRemaining,
          percentUsed: winPct !== null ? Number(winPct.toFixed(2)) : null,
          bar: progressBar(winPct),
          startedAt: win.started_at ?? null,
          resetsAt: win.resets_at ?? null,
          resetsIn: formatRelative(win.resets_at),
        }
      : null,
    account: {
      balance: toNum(data?.balance),
      totalUsed: toNum(data?.total_used),
    },
  };
}

function printHuman(summary) {
  console.log("Vercel Token Pass Usage");
  console.log("=======================");
  console.log(`Key source: ${summary.keySource}`);

  if (!summary.active) {
    console.log("\nToken Pass: Not active on this key/team (no token_pass field returned).");
  } else {
    const m = summary.monthly;
    const mPctStr = m.percentUsed !== null ? `${m.percentUsed.toFixed(2)}%` : "n/a";
    console.log("\nMonthly Allowance:");
    console.log(
      `  ${progressBar(m.percentUsed)} ${mPctStr} used (${formatNum(m.used)} / ${formatNum(m.granted)} used, ${formatNum(m.remaining)} remaining)`
    );
    console.log(`  Resets:     ${formatTimestamp(m.resetsAt)}`);

    if (summary.window) {
      const w = summary.window;
      const wPctStr = w.percentUsed !== null ? `${w.percentUsed.toFixed(2)}%` : "n/a";
      console.log("\n5-Hour Window:");
      console.log(
        `  ${progressBar(w.percentUsed)} ${wPctStr} used (${formatNum(w.used)} / ${formatNum(w.limit)} used, ${formatNum(w.remaining)} remaining)`
      );
      console.log(`  Started:    ${formatTimestamp(w.startedAt)}`);
      console.log(`  Resets:     ${formatTimestamp(w.resetsAt)}`);
    } else {
      console.log("\n5-Hour Window:");
      console.log("  No 5-hour window cap active (Token Pass Plus / uncapped tier).");
    }
  }

  console.log("\nAI Gateway Totals:");
  console.log(
    `  Balance:    ${formatNum(summary.account.balance)} | Total used: ${formatNum(summary.account.totalUsed)}`
  );
}

async function fetchCredits(baseUrl, key) {
  const url = `${baseUrl.replace(/\/+$/, "")}/v1/credits`;
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), REQUEST_TIMEOUT_MS);
  try {
    const res = await fetch(url, {
      method: "GET",
      headers: {
        Authorization: `Bearer ${key}`,
        Accept: "application/json",
      },
      signal: controller.signal,
    });
    const text = await res.text();
    let parsed = null;
    try {
      parsed = JSON.parse(text);
    } catch {
      // handled below
    }
    if (!res.ok) {
      const msg = parsed?.error?.message || text.slice(0, 300) || res.statusText;
      throw new Error(`HTTP ${res.status} from ${url}: ${msg}`);
    }
    if (!parsed || typeof parsed !== "object") {
      throw new Error(`Unexpected non-JSON response from ${url}`);
    }
    return parsed;
  } finally {
    clearTimeout(timer);
  }
}

async function main() {
  const opts = parseArgs(process.argv.slice(2));
  if (opts.command === "guide" || opts.command === "help") {
    printGuide();
    return;
  }
  if (opts.command !== "status") {
    throw new Error(`Unknown command "${opts.command}". Run with "guide" for usage.`);
  }

  const { key, source } = resolveApiKey(opts);
  const raw = await fetchCredits(opts.baseUrl, key);

  if (opts.raw) {
    console.log(JSON.stringify(raw, null, 2));
    return;
  }

  const summary = buildSummary(raw, source);
  if (opts.json) {
    console.log(JSON.stringify(summary, null, 2));
    return;
  }

  printHuman(summary);
}

main().catch((err) => {
  console.error(`Error: ${err.message}`);
  process.exit(1);
});
