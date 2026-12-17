# NEXUS_LOG - how Fireworks Nexus was used to build Rules Radar

Times are Europe/Bucharest (UTC+2).

## Setup (2026-12-17)
- 08:20 Installed Nexus CLI v0.12.9 (`curl -fsSL https://nexus.fireworks.ai/install.sh | bash`), signed in with `nexus login` (account bldalex21-sav74vqszg; key kept in the OS keychain, never in the repo).
- `nexus model list` shows one option for this account: **auto (Nexus Auto)**. With no Anthropic/OpenAI keys connected, Auto routes only to Fireworks-hosted open-weight models (our model option: open-weight only).
- 08:24 `nexus opencode --config-path ../nexus-opencode.json` wrote an OpenCode provider "nexus-fireworks" (OpenAI-compatible, https://api.fireworks.ai/inference/v1, model auto). The config sits outside the repo (it holds the key) and is passed with OPENCODE_CONFIG.
- 08:25 Smoke test: `opencode2 run -m nexus-fireworks/auto "Reply with exactly: pong"` -> "pong".
- 08:26 Direct API check with model "auto": response model field = `deepseek-v4p1-flash-1214-ultrafast` (open-weight DeepSeek V4.1 Flash), 47 tokens, cost $0.000032.

## Build steps (OpenCode + Nexus Auto)
