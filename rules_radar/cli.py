"""Command-line interface for Rules Radar."""

import argparse
import os
import re
import sys
from datetime import datetime, timezone
from urllib.parse import urlsplit

from . import fetch as fetcher
from . import hidden as hiddenscan
from . import llm
from . import render
from .extract import extract


def _slug(url):
    parts = urlsplit(url)
    raw = (parts.netloc + parts.path).lower()
    slug = re.sub(r"[^a-z0-9]+", "-", raw).strip("-")
    return slug[:80] or "result"


def _empty_result(pages, url):
    host = urlsplit(pages[0]["url"] if pages else url).netloc
    return {
        "name": f"Hackathon ({host})" if host else "Hackathon",
        "organizer": None,
        "deadlines": [],
        "deliverables": [],
        "eligibility": [],
        "judging": [],
        "prizes": [],
        "payout": {"method": None, "timing": None, "kyc": None},
        "disqualifiers": [],
        "unknowns": [],
    }


def build_report(url, tz="UTC", no_llm=False, max_pages=6):
    """Run the full pipeline for one hackathon URL.

    Returns a dict with: result, hidden_findings, meta, markdown, json,
    summary, slug.
    """
    final_url, html = fetcher.fetch_page(url)
    pages = [{"url": final_url, "html": html}]

    extra_links = fetcher.discover_links(final_url, html)
    for link in extra_links[: max(0, max_pages - 1)]:
        try:
            link_url, link_html = fetcher.fetch_page(link)
        except OSError as exc:
            print(f"note: skipping {link}: {exc}", file=sys.stderr)
            continue
        pages.append({"url": link_url, "html": link_html})

    hidden_findings = []
    text_pages = []
    for page in pages:
        hidden_findings.extend(hiddenscan.scan_hidden(page["url"], page["html"]))
        text_pages.append(
            {"url": page["url"], "text": fetcher.html_to_text(page["html"])}
        )

    warning = None
    usage_start = len(llm.USAGE)
    if no_llm:
        result = _empty_result(pages, url)
        warning = (
            "AI extraction skipped (--no-llm): rule sections are empty; "
            "only fetching and the hidden scan ran."
        )
    else:
        try:
            result = extract(text_pages, tz)
        except Exception as exc:  # report and still emit the report
            result = _empty_result(pages, url)
            warning = f"LLM extraction failed: {exc}"
            print(f"warning: {warning}", file=sys.stderr)
    usage = [dict(record) for record in llm.USAGE[usage_start:]]

    meta = {
        "source_urls": [page["url"] for page in pages],
        "generated_at": datetime.now(timezone.utc),
        "tz": tz,
        "usage": usage,
        "warning": warning,
    }
    markdown = render.to_markdown(result, hidden_findings, meta)
    as_json = render.to_json(result, hidden_findings, meta)

    cost = sum(record.get("cost") or 0 for record in usage)
    cost_str = f"${cost:.6f}" if usage else "n/a"
    summary = (
        f"{len(result.get('deadlines') or [])} deadlines, "
        f"{len(result.get('disqualifiers') or [])} disqualifiers, "
        f"{len(hidden_findings)} hidden warnings, cost {cost_str}"
    )
    return {
        "result": result,
        "hidden_findings": hidden_findings,
        "meta": meta,
        "markdown": markdown,
        "json": as_json,
        "summary": summary,
        "slug": _slug(final_url),
    }


def run_pipeline(url, tz="UTC", out_dir="out", no_llm=False, max_pages=6):
    """Fetch, scan, extract, render, and write out/<slug>.md and .json."""
    report = build_report(url, tz=tz, no_llm=no_llm, max_pages=max_pages)
    os.makedirs(out_dir, exist_ok=True)
    md_path = os.path.join(out_dir, report["slug"] + ".md")
    json_path = os.path.join(out_dir, report["slug"] + ".json")
    with open(md_path, "w", encoding="utf-8") as fh:
        fh.write(report["markdown"])
    with open(json_path, "w", encoding="utf-8") as fh:
        fh.write(report["json"])
    print(md_path)
    print(report["summary"])
    return md_path


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="rules-radar",
        description="Turn hackathon rules pages into a dated checklist.",
    )
    parser.add_argument("url", help="hackathon URL")
    parser.add_argument(
        "--tz", default="UTC",
        help="IANA timezone for local deadline times (default: UTC)",
    )
    parser.add_argument(
        "--out", default="out", help="output directory (default: out)",
    )
    parser.add_argument(
        "--no-llm", action="store_true",
        help="run fetch + hidden scan only, skip AI extraction",
    )
    parser.add_argument(
        "--max-pages", type=int, default=6,
        help="max pages fetched, including the main page (default: 6)",
    )
    args = parser.parse_args(argv)
    try:
        run_pipeline(
            args.url,
            tz=args.tz,
            out_dir=args.out,
            no_llm=args.no_llm,
            max_pages=args.max_pages,
        )
    except OSError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
