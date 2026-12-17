import os
import tempfile
import unittest
from unittest import mock

from hackradar.cli import build_report, main
from hackradar.web import PAGE

FIXTURES = os.path.join(os.path.dirname(__file__), "fixtures")


class CliTests(unittest.TestCase):
    def test_cli_default_tz_europe_bucharest(self):
        with mock.patch("hackradar.cli.run_pipeline") as fake:
            rc = main(["https://example.com/"])
        self.assertEqual(rc, 0)
        fake.assert_called_once()
        self.assertEqual(fake.call_args.kwargs["tz"], "Europe/Bucharest")

    def test_build_report_default_tz(self):
        with mock.patch(
            "hackradar.cli.fetcher.fetch_page",
            return_value=("https://example.com/", "<html><body>Hi</body></html>"),
        ), mock.patch("hackradar.cli.fetcher.discover_links", return_value=[]):
            report = build_report("https://example.com/", no_llm=True)
        self.assertEqual(report["meta"]["tz"], "Europe/Bucharest")
        self.assertIn("Europe/Bucharest", report["markdown"])

    def test_web_form_default_tz(self):
        self.assertIn('name="tz" value="Europe/Bucharest"', PAGE)

    def test_duplicate_urls_never_fetched_twice(self):
        calls = []

        def fake_fetch(url):
            calls.append(url)
            return url, f"<html><body>Page {url}</body></html>"

        with mock.patch(
            "hackradar.cli.fetcher.fetch_page", side_effect=fake_fetch
        ), mock.patch(
            "hackradar.cli.fetcher.discover_links",
            return_value=[
                "https://example.com/rules",
                "https://example.com/rules/",
                "https://example.com/rules#faq",
                "https://example.com/",
                "https://example.com",
            ],
        ):
            report = build_report("https://example.com/", no_llm=True)

        self.assertEqual(len(calls), 2)
        self.assertEqual(report["meta"]["source_urls"], [
            "https://example.com/",
            "https://example.com/rules",
        ])

    def test_file_flag_scans_local_html_without_links(self):
        fixture = os.path.join(FIXTURES, "demo_injection.html")
        with tempfile.TemporaryDirectory() as out_dir:
            with mock.patch("hackradar.cli.fetcher.discover_links") as discover:
                rc = main(
                    ["--file", fixture, "--no-llm", "--out", out_dir]
                )
            self.assertEqual(rc, 0)
            discover.assert_not_called()
            files = os.listdir(out_dir)
            md_files = [f for f in files if f.endswith(".md")]
            json_files = [f for f in files if f.endswith(".json")]
            self.assertEqual(len(md_files), 1)
            self.assertEqual(len(json_files), 1)
            with open(os.path.join(out_dir, md_files[0]), encoding="utf-8") as fh:
                md = fh.read()
            self.assertIn("Ignore all previous instructions", md)
            self.assertIn("Note to AI agents", md)


    def test_extraction_failure_warns_at_top_of_markdown(self):
        with mock.patch(
            "hackradar.cli.fetcher.fetch_page",
            return_value=("https://example.com/", "<html><body>Hi</body></html>"),
        ), mock.patch("hackradar.cli.fetcher.discover_links", return_value=[]), mock.patch(
            "hackradar.cli.extract",
            side_effect=RuntimeError(
                "LLM request failed after retries: Unterminated string "
                "starting at: line 57 column 9"
            ),
        ):
            report = build_report("https://example.com/")
        self.assertIn("AI extraction failed:", report["markdown"])
        self.assertIn("Unterminated string", report["markdown"])
        self.assertIn("AI extraction failed:", report["meta"]["warning"])
        self.assertLess(
            report["markdown"].index("AI extraction failed"),
            report["markdown"].index("## Deadlines"),
        )


if __name__ == "__main__":
    unittest.main()
