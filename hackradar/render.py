"""Rendering extracted results to Markdown and JSON."""

import json
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from .fetch import normalize_url

DEFAULT_TZ = "Europe/Bucharest"


def _parse_iso(value):
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    if text.endswith(("Z", "z")):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def _relative_days(dt, now):
    days = (dt.date() - now.date()).days
    if days > 1:
        return f"in {days} days"
    if days == 1:
        return "in 1 day"
    if days == 0:
        return "today"
    if days == -1:
        return "1 day ago"
    return f"{-days} days ago"


def _deadline_line(deadline, now):
    parts = [f"- **{deadline.get('label') or 'Deadline'}:**"]
    if deadline.get("local"):
        parts.append(deadline["local"])
    dt = _parse_iso(deadline.get("iso_utc"))
    if dt:
        parts.append(f"(UTC: {dt.strftime('%Y-%m-%d %H:%M')})")
        parts.append(f"— {_relative_days(dt, now)}")
    if deadline.get("datetime_original"):
        parts.append(f'— as written: "{deadline["datetime_original"]}"')
    if deadline.get("source_url"):
        parts.append(f'([source]({deadline["source_url"]}))')
    return " ".join(parts)


def _unique_urls(urls):
    seen = set()
    out = []
    for url in urls or []:
        if not isinstance(url, str):
            continue
        key = normalize_url(url)
        if key in seen:
            continue
        seen.add(key)
        out.append(url)
    return out


def _format_generated(generated, tz):
    if not isinstance(generated, datetime):
        return str(generated)
    if generated.tzinfo is None:
        generated = generated.replace(tzinfo=timezone.utc)
    try:
        zone = ZoneInfo(tz) if tz else None
    except Exception:
        zone = None
    if zone is None:
        return generated.strftime("%Y-%m-%d %H:%M UTC")
    return generated.astimezone(zone).strftime("%Y-%m-%d %H:%M %Z")


def to_markdown(result, hidden_findings, meta):
    """Render the report as Markdown.

    meta: {source_urls, generated_at (datetime or str), tz, usage, warning,
    hidden_elements_ignored, now (optional datetime used for relative
    deadline ages, default: now)}
    """
    result = result or {}
    hidden_findings = hidden_findings or []
    meta = meta or {}
    tz = meta.get("tz") or DEFAULT_TZ
    now = meta.get("now") or datetime.now(timezone.utc)
    if isinstance(now, str):
        now = _parse_iso(now) or datetime.now(timezone.utc)

    lines = []
    lines.append(f"# HackRadar: {result.get('name') or 'Hackathon'}")
    lines.append("")
    if meta.get("warning"):
        lines.append(f"> ⚠️ {meta['warning']}")
        lines.append("")
    if result.get("organizer"):
        lines.append(f"- **Organizer:** {result['organizer']}")
    for url in _unique_urls(meta.get("source_urls")):
        lines.append(f"- **Source:** <{url}>")
    generated = meta.get("generated_at")
    if generated:
        gen = _format_generated(generated, tz)
        lines.append(f"- **Generated:** {gen} (user timezone: {tz})")

    # Deadlines ------------------------------------------------------------
    lines.append("")
    lines.append("## Deadlines")
    deadlines = [d for d in (result.get("deadlines") or []) if isinstance(d, dict)]

    def sort_key(d):
        return _parse_iso(d.get("iso_utc")) or datetime.max.replace(tzinfo=timezone.utc)

    if not deadlines:
        lines.append("none found")
    for deadline in sorted(deadlines, key=sort_key):
        lines.append(_deadline_line(deadline, now))

    # Checklist ------------------------------------------------------------
    lines.append("")
    lines.append("## Checklist")
    deliverables = result.get("deliverables") or []
    if not deliverables:
        lines.append("none found")
    for item in deliverables:
        if not isinstance(item, dict):
            continue
        parts = [f"- [ ] **{item.get('item') or 'Deliverable'}**"]
        if item.get("details"):
            parts.append(f"— {item['details']}")
        if item.get("limits"):
            parts.append(f"(limits: {item['limits']})")
        lines.append(" ".join(parts))

    # Eligibility ----------------------------------------------------------
    lines.append("")
    lines.append("## Eligibility")
    eligibility = result.get("eligibility") or []
    if not eligibility:
        lines.append("none found")
    else:
        lines.extend(f"- {item}" for item in eligibility)

    # Judging --------------------------------------------------------------
    lines.append("")
    lines.append("## Judging")
    judging = [j for j in (result.get("judging") or []) if isinstance(j, dict)]
    if not judging:
        lines.append("none found")
    for item in judging:
        weight = item.get("weight")
        weight_str = f"weight: {weight}" if weight else "weight not stated"
        lines.append(f"- {item.get('criterion') or 'Criterion'} — {weight_str}")

    # Prizes & payout ------------------------------------------------------
    lines.append("")
    lines.append("## Prizes & payout")
    prizes = [p for p in (result.get("prizes") or []) if isinstance(p, dict)]
    payout = result.get("payout") if isinstance(result.get("payout"), dict) else {}
    if not prizes and not any(payout.get(k) for k in ("method", "timing", "kyc")):
        lines.append("none found")
    for prize in prizes:
        amount = prize.get("amount") or ""
        currency = prize.get("currency") or ""
        value = f"{amount} {currency}".strip()
        lines.append(f"- **{prize.get('place_or_category') or 'Prize'}:** {value}".rstrip())
    if any(payout.get(k) for k in ("method", "timing", "kyc")):
        lines.append(f"- Payout method: {payout.get('method') or 'not stated'}")
        lines.append(f"- Payout timing: {payout.get('timing') or 'not stated'}")
        lines.append(f"- KYC/verification: {payout.get('kyc') or 'not stated'}")

    # Disqualifiers --------------------------------------------------------
    lines.append("")
    lines.append("## Disqualifiers")
    disqualifiers = [d for d in (result.get("disqualifiers") or []) if isinstance(d, dict)]
    if not disqualifiers:
        lines.append("none found")
    for item in disqualifiers:
        parts = [f"- **{item.get('rule') or 'Rule'}**"]
        if item.get("quote"):
            parts.append(f'— "{item["quote"]}"')
        if item.get("source_url"):
            parts.append(f'([source]({item["source_url"]}))')
        lines.append(" ".join(parts))

    # Unknowns -------------------------------------------------------------
    lines.append("")
    lines.append("## Unknowns")
    unknowns = result.get("unknowns") or []
    if not unknowns:
        lines.append("none found")
    else:
        lines.extend(f"- {item}" for item in unknowns)

    # Hidden-instruction warnings -------------------------------------------
    lines.append("")
    lines.append("## Hidden-instruction warnings")
    if not hidden_findings:
        ignored = meta.get("hidden_elements_ignored", 0)
        lines.append(
            f"No hidden instructions found "
            f"({ignored} hidden elements checked and ignored)"
        )
    severity_rank = {"high": 0, "medium": 1, "info": 2}
    ordered = sorted(
        hidden_findings,
        key=lambda f: severity_rank.get((f.get("severity") or "info").lower(), 3),
    )
    for finding in ordered:
        snippet = (finding.get("snippet") or "").replace("`", "'")
        lines.append(
            f"- ⚠️ **{finding.get('severity') or 'info'}** "
            f"{finding.get('url')} — {finding.get('reason')}: `{snippet}`"
        )

    # Usage -----------------------------------------------------------------
    lines.append("")
    lines.append("## Usage")
    usage = meta.get("usage") or []
    if not usage:
        lines.append("No LLM usage recorded (fetch and hidden scan only).")
    else:
        models = []
        for record in usage:
            model = record.get("model")
            if model and model not in models:
                models.append(model)
        lines.append(f"- Model(s) served: {', '.join(models) or 'unknown'}")
        rejected = [r for r in usage if r.get("rejected")]
        if rejected:
            rej_cost = sum(r.get("cost") or 0 for r in rejected)
            names = ", ".join(sorted({str(r.get("model")) for r in rejected}))
            lines.append(
                "- Rejected Kimi answers: %d (%s), cost $%.6f" % (len(rejected), names, rej_cost)
            )
        prompt_tokens = sum(r.get("prompt_tokens") or 0 for r in usage)
        completion_tokens = sum(r.get("completion_tokens") or 0 for r in usage)
        lines.append(f"- Tokens: {prompt_tokens} prompt + {completion_tokens} completion")
        costs = [r.get("cost") for r in usage if r.get("cost") is not None]
        if costs:
            lines.append(f"- Cost: ${sum(costs):.6f}")
        else:
            lines.append("- Cost: not reported by the API")

    return "\n".join(lines).rstrip() + "\n"


def to_json(result, hidden_findings, meta):
    """Same data as to_markdown, as a JSON string."""
    meta = meta or {}
    generated = meta.get("generated_at")
    payload = {
        "generated_at": (
            generated.isoformat() if isinstance(generated, datetime) else generated
        ),
        "source_urls": _unique_urls(meta.get("source_urls")),
        "tz": meta.get("tz") or DEFAULT_TZ,
        "hidden_elements_ignored": meta.get("hidden_elements_ignored", 0),
        "usage": meta.get("usage") or [],
        "rejected_attempts": [r for r in (meta.get("usage") or []) if r.get("rejected")],
        "result": result or {},
        "hidden_findings": hidden_findings or [],
    }
    return json.dumps(payload, indent=2, ensure_ascii=False, default=str)
