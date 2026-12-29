---
name: vercel-token-pass
description: >-
  Check live Vercel Token Pass usage, remaining monthly allowance, 5-hour
  window cap, reset countdowns, and AI Gateway credit balance via the Vercel AI
  Gateway /v1/credits API. Use this skill whenever the user asks about Vercel
  Token Pass limits, usage, remaining credits, 5-hour window quota, when their
  Token Pass resets, or AI Gateway credit balance.
---

# Vercel Token Pass Usage

Check live **Vercel Token Pass** usage, remaining monthly allowance, active
5-hour window cap, and reset times via `GET https://ai-gateway.vercel.sh/v1/credits`
using a zero-dependency cross-platform Node.js helper (works on Windows, macOS,
and Linux).

## Helper Script

Use the bundled Node.js script located alongside this `SKILL.md`:

- [scripts/token_pass_usage.mjs](./scripts/token_pass_usage.mjs)

Resolve `<SKILL_DIR>` to the directory containing this `SKILL.md` (for example,
`~/.agents/skills/vercel-token-pass`, `~/.claude/skills/vercel-token-pass`,
`~/.codex/skills/vercel-token-pass`, or `~/.gemini/config/skills/vercel-token-pass`).

## Workflow

1. **Determine the user's intent**:
   - **Check usage / limits / reset time** ("check my vercel token pass", "how much token pass do I have left?", "`$vercel-token-pass`") → run `status` (default).
   - **Structured output** (when combining with a chart, table, or script) → run `status --json` (or `--raw` for the exact `/v1/credits` payload).
   - **Help / guide** ("`$vercel-token-pass guide`", "`$vercel-token-pass help`") → run `guide`.

2. **Run the command**:

   ```bash
   # macOS / Linux
   node "<SKILL_DIR>/scripts/token_pass_usage.mjs" status

   # Windows (PowerShell)
   node "<SKILL_DIR>\scripts\token_pass_usage.mjs" status

   # Structured JSON output (never includes the API key)
   node "<SKILL_DIR>/scripts/token_pass_usage.mjs" status --json

   # Force reading Pi's auth.json even if AI_GATEWAY_API_KEY is set
   node "<SKILL_DIR>/scripts/token_pass_usage.mjs" status --from-pi

   # Quick guide
   node "<SKILL_DIR>/scripts/token_pass_usage.mjs" guide
   ```

3. **Report clearly to the user (always include text progress bars)**:
   - Always render visual text progress bars (using the script's `[█…·]` bars verbatim in monospace/code format) so used % is immediately readable at a glance.
   - **Monthly pool:** text progress bar, percentage used, used / granted, remaining, and reset timestamp (with relative countdown).
   - **5-hour window** (present on the $5 Token Pass tier, capped at 20% of monthly allowance per 5-hour window; absent on uncapped tiers like Token Pass Plus): text progress bar, percentage used, used / limit, remaining, and window reset time.
   - **AI Gateway totals:** balance and total used.
   - If the user also wants the dashboard UI, point them to their Vercel Team → **AI Gateway → Token Pass** (`https://vercel.com/<team>/~/ai-gateway/token-pass`).

## Credential Resolution & Security

- The script reads the API key silently and **never prints or logs it**.
- Lookup order:
  1. `--key-file <path>` (file path, never pass raw secrets as CLI arguments)
  2. `AI_GATEWAY_API_KEY` environment variable (skipped if `--from-pi` is passed)
  3. `$PI_CODING_AGENT_DIR/auth.json` or `~/.pi/agent/auth.json` (`vercel-token-pass` first, then `vercel-ai-gateway`)
- **Limit behavior with Token Pass-scoped keys:** Hitting the 5-hour window cap returns HTTP `429` (`rate_limit_exceeded` with `Retry-After`); exhausting the monthly pool returns HTTP `403` (`no_providers_available`) with no pay-as-you-go fallback.
- **Cross-platform:** Requires only Node.js 18+ (built-in `fetch`, no `jq` or `curl` needed).
