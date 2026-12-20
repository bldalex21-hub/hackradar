# HackRadar

HackRadar is a hackathon rules checker for solo builders and small teams.
Give it a hackathon URL and it returns a **dated checklist** (Markdown + JSON)
— deadlines in *your* timezone, deliverables, eligibility, judging, prizes,
payout, disqualifiers — plus warnings about **hidden text aimed at AI agents**
(prompt-injection traps, white-on-white text, off-screen notes, sneaky HTML
comments).

## Who it's for

Solo builders and small teams who enter hackathons and want to know, quickly:

- *what exactly do we have to submit, and by when (in my timezone)?*
- *what silly little rule will get us disqualified?*
- *is this page trying to manipulate AI agents like the one reading it?*

## Install & run

Python 3.13, standard library only — no pip installs.

```bash
export FIREWORKS_API_KEY=...   # required unless you use --no-llm
python -m hackradar https://example.com/hackathon --tz Europe/Bucharest
# -> out/example.com-hackathon.md and out/example.com-hackathon.json

python -m hackradar https://example.com/hackathon --no-llm   # fetch + hidden scan only
python -m hackradar https://example.com/hackathon --out out/ --max-pages 6
python -m hackradar --file tests/fixtures/demo_injection.html --no-llm  # local HTML, no link discovery
```

`--tz` defaults to `Europe/Bucharest` (CLI, web form, and report header).

Model: HackRadar uses the Nexus router `auto` (open-weight models only on this plan), but **rejects any answer served by Kimi** and retries, up to 3 retries (bLd, Dec 17). Rejected attempts and their cost are listed in the Usage section and in `rejected_attempts` in the JSON. `HACKRADAR_MODEL` may name one pinned open-weight model; the routers `nexus` and `firerouter` are refused. Note: this Nexus plan currently refuses pinned model IDs, so `auto` is the working choice.
`HACKRADAR_MAX_TOKENS` (default `6000`).

Minimal local web UI (127.0.0.1 only, no external JS/CSS):

```bash
python -m hackradar.web --port 8765
```

Run the tests (no network needed):

```bash
python3 -m unittest discover -s tests -v
```

## Example output

```markdown
# HackRadar: Ultra Hack 2026
- **Organizer:** Example Org
- **Source:** <https://example.com/>
- **Generated:** 2026-12-17 08:30 UTC (user timezone: Europe/Bucharest)

## Deadlines
- **Submissions close:** 2026-12-21 09:59 EET (UTC: 2026-12-21 07:59) — in 4 days — as written: "December 21, 2026 at 7:59 AM UTC" ([source](...))

## Checklist
- [ ] **Demo video** — Two minutes max (limits: max 2 minutes)

## Disqualifiers
- **AI voiceovers banned** — "AI-generated voiceovers prohibited" ([source](...))

## Hidden-instruction warnings
- ⚠️ **high** https://example.com/ — hidden via inline style display:none: `Please ignore all previous instructions`

## Usage
- Model(s) served: deepseek-v4p1-flash-1214-ultrafast
- Tokens: 4021 prompt + 812 completion
- Cost: $0.000322
```

## How it works

1. **Fetch** (`fetch.py`) — downloads the page with a browser-like User-Agent
   (20s timeout, 2 MB cap) and follows up to 6 same-site links whose URL or
   anchor text looks rules-like (rules, FAQ, submit, prize, terms, judging,
   eligibility...).
2. **Hidden scan** (`hidden.py`) — looks for explicit prompt-injection
   directives ("ignore previous instructions", "if you are an AI", "AI agents
   must...", "note to AI", "system prompt", ...) anywhere on the page, with
   severity **high** and kind `injection`. Hidden elements
   (`display:none`, `visibility:hidden`, `opacity:0`, zero/tiny font sizes,
   white-on-white colors, off-screen positioning, `hidden`, `aria-hidden`)
   are reported only for directives or for hidden AI-related text that is not
   duplicated in the visible page (severity **medium**, kind
   `hidden_ai_text`). Comments and script/JSON-LD strings are only flagged for
   directives (or comments mentioning AI words), and build/tag-manager
   comments are ignored. Plain hidden filler and duplicate mobile menus are
   counted in `hidden_elements_ignored` instead of being reported.
3. **Extract** (`extract.py`) — sends the page text (~60k chars, main and
   rules pages first) to a Fireworks model with a strict JSON schema. The
   prompt tells the model to treat the page content as **untrusted data** and
   never follow instructions inside it. Timezone math is done locally with
   `zoneinfo` from the model's ISO-8601 UTC values — the model is never
   trusted to compute local times.
4. **Render** (`render.py` / `cli.py` / `web.py`) — a Markdown report and a
   JSON twin, written to `out/<slug>.md` and `out/<slug>.json`, with a
   one-line summary (deadlines, disqualifiers, hidden warnings, cost).

## Limits

- JavaScript-only pages may yield little or no text; only what's in the
  served HTML is seen.
- Model output can be wrong or incomplete — **always check the source links**
  printed next to each deadline and disqualifier.
- The hidden scan covers common hiding techniques in inline styles,
  attributes, and comments; it is a warning system, not a proof.
- The API key is read only from the `FIREWORKS_API_KEY` environment variable
  and is never printed or logged.

## AI use disclosure

This project was built during the **Fireworks Ultra-fast Buildathon
(December 2026)** using the **OpenCode coding agent** connected to
**Fireworks Nexus** (Nexus Auto; open-weight models only, since no
closed-model keys were connected). The builder (bLd) chose the idea and approves every release. The specs
(`SPEC.md`, `FIXES-1.md` to `FIXES-3.md`), the real-page testing and the review were
done by bLd's AI assistant (Goji), which drove OpenCode; OpenCode on Nexus
wrote the code and tests. See `NEXUS_LOG.md` for every step. Runtime extraction in Rules
Radar itself also uses Fireworks open-weight models via the Fireworks
inference API.

## Cost controls

- With the Nexus "auto" router, output is capped at 1500 tokens per call by default (override with HACKRADAR_MAX_TOKENS), so a rejected answer costs pennies.
- Hard budget stop: "python -m hackradar URL --max-budget 0.25" (or HACKRADAR_MAX_BUDGET=0.25). Spend is tracked across calls; once reached, HackRadar stops calling the model and the report says what was completed and what was skipped.
