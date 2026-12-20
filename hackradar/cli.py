"""Command-line interface for HackRadar."""

import argparse
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

from . import fetch as fetcher
from . import hidden as hiddenscan
from . import llm
from . import render
from .extract import extract

DEFAULT_TZ = "Europe/Bucharest"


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


def build_report(url, tz=DEFAULT_TZ, no_llm=False, max_pages=6, file_path=None):
    """Run the full pipeline for one hackathon URL or local HTML file.

    Returns a dict with: result, hidden_findings, meta, markdown, json,
    summary, slug.
    """
    if file_path:
        path = os.path.abspath(file_path)
        with open(path, encoding="utf-8", errors="replace") as fh:
            html = fh.read()
        final_url = Path(path).as_uri()
        pages = [{"url": final_url, "html": html}]
    else:
        if not url:
            raise ValueError("a URL or file_path is required")
        final_url, html = fetcher.fetch_page(url)
        pages = [{"url": final_url, "html": html}]

        seen_urls = {
            fetcher.normalize_url(url),
            fetcher.normalize_url(final_url),
        }
        extra_links = fetcher.discover_links(final_url, html)
        for link in extra_links[: max(0, max_pages - 1)]:
            key = fetcher.normalize_url(link)
            if key in seen_urls:
                continue
            seen_urls.add(key)
            try:
                link_url, link_html = fetcher.fetch_page(link)
            except OSError as exc:
                print(f"note: skipping {link}: {exc}", file=sys.stderr)
                continue
            final_key = fetcher.normalize_url(link_url)
            if final_key in seen_urls and final_key != key:
                continue
            seen_urls.add(final_key)
            pages.append({"url": link_url, "html": link_html})

    hidden_findings = []
    hidden_elements_ignored = 0
    text_pages = []
    for page in pages:
        page_findings = hiddenscan.scan_hidden(page["url"], page["html"])
        hidden_findings.extend(page_findings)
        hidden_elements_ignored += getattr(
            page_findings, "hidden_elements_ignored", 0
        )
        text_pages.append(
            {"url": page["url"], "text": fetcher.html_to_text(page["html"])}
        )

    warning = None
    usage_start = len(llm.USAGE)
    if no_llm:
        result = _empty_result(pages, url or final_url)
        warning = (
            "AI extraction skipped (--no-llm): rule sections are empty; "
            "only fetching and the hidden scan ran."
        )
    else:
        try:
            result = extract(text_pages, tz)
        except llm.BudgetExceeded as exc:
            result = _empty_result(pages, url or final_url)
            warning = (
                f"Budget stop: {exc}. Completed: fetch + hidden scan of "
                f"{len(pages)} page(s). Skipped due to budget: AI extraction."
            )
            print(f"warning: {warning}", file=sys.stderr)
        except Exception as exc:  # report and still emit the report
            result = _empty_result(pages, url or final_url)
            warning = f"AI extraction failed: {exc}"
            print(f"warning: {warning}", file=sys.stderr)
    usage = [dict(record) for record in llm.USAGE[usage_start:]]

    meta = {
        "source_urls": [page["url"] for page in pages],
        "generated_at": datetime.now(timezone.utc),
        "tz": tz,
        "usage": usage,
        "warning": warning,
        "hidden_elements_ignored": hidden_elements_ignored,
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
    slug_source = os.path.basename(file_path) if file_path else final_url
    return {
        "result": result,
        "hidden_findings": hidden_findings,
        "meta": meta,
        "markdown": markdown,
        "json": as_json,
        "summary": summary,
        "slug": _slug(slug_source),
    }


def run_pipeline(
    url=None,
    tz=DEFAULT_TZ,
    out_dir="out",
    no_llm=False,
    max_pages=6,
    file_path=None,
):
    """Fetch/read, scan, extract, render, and write out/<slug>.md and .json."""
    report = build_report(
        url, tz=tz, no_llm=no_llm, max_pages=max_pages, file_path=file_path
    )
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
        prog="hackradar",
        description="Turn hackathon rules pages into a dated checklist.",
    )
    parser.add_argument("url", nargs="?", help="hackathon URL")
    parser.add_argument(
        "--file",
        help="local HTML file to scan instead of a URL (no link discovery)",
    )
    parser.add_argument(
        "--tz", default=DEFAULT_TZ,
        help=f"IANA timezone for local deadline times (default: {DEFAULT_TZ})",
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
    parser.add_argument(
        "--max-budget", type=float, default=None,
        help="hard USD budget for AI calls; stops once reached "
        "(default: HACKRADAR_MAX_BUDGET or unlimited)",
    )
    args = parser.parse_args(argv)
    if args.max_budget is not None:
        llm.set_budget(args.max_budget)
    if args.file and args.url:
        parser.error("provide either a URL or --file PATH, not both")
    if not args.file and not args.url:
        parser.error("provide a URL or --file PATH")
    try:
        run_pipeline(
            args.url,
            tz=args.tz,
            out_dir=args.out,
            no_llm=args.no_llm,
            max_pages=args.max_pages,
            file_path=args.file,
        )
    except OSError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
