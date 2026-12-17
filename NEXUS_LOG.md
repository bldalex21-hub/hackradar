# NEXUS_LOG - how Fireworks Nexus was used to build HackRadar

Times are Europe/Bucharest (UTC+2).

## Setup (2026-12-17)
- 08:20 Installed Nexus CLI v0.12.9 (`curl -fsSL https://nexus.fireworks.ai/install.sh | bash`), signed in with `nexus login` (account bldalex21-sav74vqszg; key kept in the OS keychain, never in the repo).
- `nexus model list` shows one option for this account: **auto (Nexus Auto)**. With no Anthropic/OpenAI keys connected, Auto routes only to Fireworks-hosted open-weight models (our model option: open-weight only).
- 08:24 `nexus opencode --config-path ../nexus-opencode.json` wrote an OpenCode provider "nexus-fireworks" (OpenAI-compatible, https://api.fireworks.ai/inference/v1, model auto). The config sits outside the repo (it holds the key) and is passed with OPENCODE_CONFIG.
- 08:25 Smoke test: `opencode2 run -m nexus-fireworks/auto "Reply with exactly: pong"` -> "pong".
- 08:26 Direct API check with model "auto": response model field = `deepseek-v4p1-flash-1214-ultrafast` (open-weight DeepSeek V4.1 Flash), 47 tokens, cost $0.000032.

## Build steps (OpenCode + Nexus Auto)

All coding sessions: `OPENCODE_CONFIG=../nexus-opencode.json opencode2 run --auto -m nexus-fireworks/auto "<task>"` (OpenCode 2.5.1). Session costs below are OpenCode's own estimates from the token usage Fireworks returned; the Nexus dashboard is the source of truth.

| Time (EET) | Session | Task | Result | Tokens in / out / reasoning / cache-read | Est. cost |
|---|---|---|---|---|---|
| 08:21-08:28 | hackradar-build | Implement SPEC.md from scratch | 8 modules, CLI, local web page, 32 offline tests passing | 130k / 18k / 36k / 829k | $0.53 |
| 08:30 | hackradar-fix1 | FIXES-1.md: timezone default, URL dedupe, scanner rewrite (directive vs. hidden-AI-text), max_tokens, --file, demo fixture | 53 tests passing | 66k / 18k / 14k / 336k | $0.08 |
| 08:31 | hackradar-fix2 | FIXES-2.md: visible-overlap rule, script comments | 57 tests passing | 79k / 5k / 6k / 256k | $0.05 |
| 08:32-08:33 | hackradar-fix3 | FIXES-3.md: root-cause of the Fireworks nav false positive (repeated words counted once -> 58.5% overlap), code-like comments, whole-word "AI" | 61 tests passing; 0 false positives on the real pages | 102k / 8k / 14k / 827k | $0.08 |

Coding total: about $0.73 (estimate).

## Runtime: HackRadar's own model calls
HackRadar calls `https://api.fireworks.ai/inference/v1/chat/completions` with model `auto` (Nexus Auto, open-weight only) using the same Nexus key from the environment. The response `model` field shows which open model served each call; HackRadar prints it in the Usage section.

| Run | Page | Served model | Cost |
|---|---|---|---|
| v0.1 | fireworks rules | deepseek-v4p1-flash-1214-ultrafast | $0.0082 |
| v0.1 | dark factory | kimi-k3p1-pro-ultrafast (7.7k output tokens) | $0.2514 |
| v0.1 | contextcon | glm-5p3 | $0.0238 |
| fix1 | fireworks / dark factory / contextcon / demo | glm-5p3 / deepseek-v4p1-flash / glm-5p3 / glm-5p3 | $0.0102 / $0.0081 / $0.0119 / $0.0019 |
| final | fireworks / dark factory / contextcon / demo | deepseek-v4p1-flash-1214-ultrafast / deepseek-v4p1-flash-1214-ultrafast / deepseek-v4p1-flash-1214-ultrafast / deepseek-v4p1-flash-1214-ultrafast | $0.0064 / $0.0050 / $0.0048 / $0.0009 |

The expensive Kimi call ($0.25) led to the max_tokens cap and the "concise values" prompt in fix 1; later runs cost under 1.2 cents per hackathon.

## Favorite Nexus feature
Nexus Auto routing plus one-command setup: `nexus opencode` connected OpenCode to Fireworks without hand-editing config, and Auto picked a different open model per turn (DeepSeek V4.1 Flash, GLM 5.3, Kimi K3.1 Pro). Example: the first build session (spec to 8 modules and 32 passing tests) took about 7 minutes, and each fix round took under a minute.

## Real test on 5 hackathons (2026-12-17, 09:15-09:25 EET)
Full LLM mode via run-hackradar.sh (Nexus Auto, open-weight models).

| Run | Dark Factory | Night Shift | Stellar | ContextCon | Fireworks |
|---|---|---|---|---|---|
| 1 (09:15) | JSON parse failed, empty report (cost not recorded) | $0.0065 | $0.1497 (Kimi, deadlines missed) | $0.0116 | $0.0103 |
| 2 (09:21, after fix 4) | $0.1563 (Kimi, deadlines empty) | $0.0066 | $0.0064 (deadline found) | $0.0053 | $0.0059 |
| 3 (09:23, DF only) | $0.0075 (DeepSeek, deadlines correct) | | | | |

Fix round 4 by OpenCode via Nexus Auto (hackradar-fix4): $0.44 estimate. Retries/repairs invalid model JSON, records cost of failed parses, warning at top of report; skips site-wide legal pages; deterministic scan of "timeline (UTC)" dates.
Finding: Nexus Auto sometimes routes to Kimi K3.1 Pro, which is ~25x more expensive per run and less reliable here (empty deadlines, invalid JSON).

## Pinned model attempt (2026-12-17 09:25 EET)
bLd: HackRadar must not use Nexus Auto. Tried pinned IDs on the direct Fireworks API: accounts/fireworks/models/deepseek-v4p1-flash-1214-ultrafast and .../kimi-k3p1-pro-ultrafast ("Model not found"), deepseek-v4p1-flash-1214-ultrafast, accounts/fireworks/models/deepseek-v4p1-flash, .../deepseek-v4p1-flash-1214, accounts/fireworks/routers/deepseek-v4p1-flash-1214-ultrafast, .../glm-5p3, .../glm-5p3-fast ("Your Nexus plan includes the Nexus router (firerouter, nexus or auto) and Claude, GPT and Gemini models. Model ... is not included."). Only the routers auto, nexus and firerouter are allowed, so pinning is not possible on this plan.
Change: DEFAULT_MODEL is now empty; llm.resolve_model() refuses an unset model and the routers auto/nexus/firerouter, with no fallback. AI extraction stays off until a pinned open model is available (e.g. a Fireworks Platform API key). 80 tests pass.

## Policy change: Auto allowed, Kimi rejected (2026-12-17 09:35 EET)
bLd approved: use the Nexus router `auto`, but reject any answer served by Kimi (checked in the response `model` field and in x-served-model/x-model headers), retry up to 3 times, and record rejected attempts and their cost in the report (Usage section, `rejected_attempts` in JSON). `nexus` and `firerouter` stay blocked. Default model is `auto` again. 84 tests pass. Reason for rejecting Kimi: earlier Kimi-served runs cost ~25x more and returned invalid JSON or empty deadlines.

## Opportunities run (2026-12-17 ~09:40 EET), Auto with Kimi rejection
16 reachable pages run in full LLM mode (Devpost 403 Cloudflare challenge; Kaggle PLE, Kaggle Name That LLM, Pi Next JS-only). Cost $1.62 total, of which $1.49 is 9 rejected Kimi answers: Kimi used the full 6000 output tokens on these long pages (~$0.15-0.19 each). AMD Physical AI and TelcoRetrieve failed (Kimi 4 times in a row); Merry Shipmas failed (DeepSeek output hit the 6000-token cap 3 times, invalid JSON). Budget of $1 exceeded; no reruns.
