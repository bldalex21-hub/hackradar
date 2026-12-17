# Fix round 4 (real test on 5 hackathons)

1. Dark Factory run failed with "LLM extraction failed: Unterminated string starting at: line 57 column 9". The model's JSON was invalid (an unescaped quote or newline inside a string, or truncated output), and the whole report came back empty.
   - In llm.py: when json.loads fails, retry the request once more (within the existing retry loop is fine, total attempts <= 3). Record usage for every response, including ones whose JSON failed to parse, so cost is reported.
   - Add a best-effort repair before giving up: strip trailing incomplete content and close open strings/brackets, or use json.loads(..., strict=False) to allow raw control characters in strings. Keep it small and stdlib-only.
   - If extraction still fails, the Markdown must show a clear warning line at the top ("AI extraction failed: ...") instead of silently empty sections.
   - Add tests with a fake HTTP layer or monkeypatched urlopen returning invalid JSON once then valid JSON, and a repairable JSON string.

2. Stellar (DoraHacks) missed all deadlines. The page shows a sidebar "event timeline (UTC)" with "Pre-registration 2026/12/10 16:00", "Submission 2026/12/14 16:00", "Deadline 2026/12/29 20:00" (slash dates, time zone stated in the heading). DoraHacks pages also link the site-wide "/legal/terms" page (89k chars of Terms of Service), which is fetched and takes part of the 60k char budget.
   - Do not follow generic platform legal pages: skip links whose path is /legal/..., /privacy..., /terms (site-wide, not under the hackathon path), /code-of-conduct is OK to keep. Only follow /terms if it is under the same hackathon path.
   - Add a deterministic fallback in extract.py: after the model result, scan each page text for timeline entries of the form "<label>" followed on the same or next line by a date "YYYY/MM/DD HH:MM" (also "YYYY-MM-DD HH:MM"), where the surrounding text says the timeline is in UTC (e.g. "event timeline (UTC)"). If no deadline in the result has the same UTC instant, add it with label, datetime_original, iso_utc and local (converted with zoneinfo, like the others). Mark such entries with "added_by": "timeline_scan" in JSON. Add tests.

Run python3 -m unittest discover -s tests until all pass. Do not edit SPEC.md, FIXES-*.md, NEXUS_LOG.md, SCRIPT.md, examples/ or realtest/. Never read ../nexus-opencode.json or print keys. No network in tests.
