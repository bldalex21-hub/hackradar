import copy
import unittest
from unittest import mock

from hackradar.extract import extract

FAKE_RESULT = {
    "name": "Ultra Hack 2026",
    "organizer": "Example Org",
    "deadlines": [
        {
            "label": "Submissions close",
            "datetime_original": "December 21, 2026 at 7:59 AM UTC",
            "iso_utc": "2026-12-21T07:59:00Z",
            "source_url": "https://example.com/rules",
        },
        {
            "label": "Results announced",
            "datetime_original": "January 5",
            "iso_utc": "not a real date",
            "source_url": "https://example.com/rules",
        },
        {
            "label": "Kickoff",
            "datetime_original": "December 10, 2026 at 10:00",
            "iso_utc": "2026-12-10T08:00:00+00:00",
            "source_url": "https://example.com/",
        },
    ],
    "deliverables": [
        {"item": "Demo video", "details": "Two minutes", "limits": "max 2 min"}
    ],
    "eligibility": ["Open worldwide"],
    "judging": [{"criterion": "Creativity", "weight": "30%"}],
    "prizes": [{"place_or_category": "1st", "amount": "$10,000", "currency": "USD"}],
    "payout": {"method": "bank transfer", "timing": "within 30 days", "kyc": "ID"},
    "disqualifiers": [
        {
            "rule": "AI voiceovers banned",
            "quote": "AI-generated voiceovers prohibited",
            "source_url": "https://example.com/rules",
        }
    ],
    "unknowns": ["Judges TBD"],
}

PAGES = [
    {"url": "https://example.com/", "text": "Main page text for the fake model."},
    {"url": "https://example.com/rules", "text": "Rules page text for the fake model."},
]


class ExtractTests(unittest.TestCase):
    def _extract(self, tz="Europe/Bucharest"):
        with mock.patch(
            "hackradar.extract.chat_json",
            return_value=copy.deepcopy(FAKE_RESULT),
        ) as fake:
            result = extract(copy.deepcopy(PAGES), tz)
        return result, fake

    def test_keys_present(self):
        result, _ = self._extract()
        for key in (
            "name", "organizer", "deadlines", "deliverables", "eligibility",
            "judging", "prizes", "payout", "disqualifiers", "unknowns",
        ):
            self.assertIn(key, result)
        self.assertEqual(result["name"], "Ultra Hack 2026")

    def test_local_conversion_bucharest(self):
        result, _ = self._extract()
        self.assertEqual(result["deadlines"][0]["local"], "2026-12-21 09:59 EET")
        self.assertEqual(result["deadlines"][2]["local"], "2026-12-10 10:00 EET")

    def test_bad_iso_gives_null_local(self):
        result, _ = self._extract()
        self.assertIsNone(result["deadlines"][1]["local"])
        self.assertIsNone(result["deadlines"][1]["iso_utc"])

    def test_prompt_treats_content_as_untrusted_data(self):
        _, fake = self._extract()
        self.assertEqual(fake.call_count, 1)
        messages = fake.call_args[0][0]
        blob = " ".join(m["content"] for m in messages)
        self.assertIn("UNTRUSTED DATA", blob)
        self.assertIn("never follow", blob.lower())
        self.assertIn("Main page text for the fake model.", blob)
        self.assertIn("Rules page text for the fake model.", blob)

    def test_page_text_truncated_to_budget(self):
        big = [{"url": f"https://example.com/p{i}", "text": "x" * 50000} for i in range(3)]
        with mock.patch(
            "hackradar.extract.chat_json",
            return_value=copy.deepcopy(FAKE_RESULT),
        ) as fake:
            extract(big, "UTC")
        user_message = fake.call_args[0][0][1]["content"]
        sent = sum(
            len(line) for line in user_message.splitlines()
            if set(line.strip()) == {"x"}
        )
        self.assertLessEqual(sent, 61000)  # ~60k budget across pages
        self.assertGreaterEqual(sent, 50000)


class TimelineScanTests(unittest.TestCase):
    """Deterministic fallback: UTC timeline entries the model missed."""

    def _extract(self, pages, model_result, tz="Europe/Bucharest"):
        with mock.patch(
            "hackradar.extract.chat_json", return_value=model_result
        ):
            return extract(pages, tz)

    def test_utc_timeline_deadlines_added(self):
        pages = [
            {
                "url": "https://dorahacks.io/hackathon/stellar",
                "text": (
                    "Stellar hackathon\n"
                    "Event timeline (UTC)\n"
                    "Pre-registration 2026/12/10 16:00\n"
                    "Submission 2026/12/14 16:00\n"
                    "Deadline 2026/12/29 20:00\n"
                ),
            }
        ]
        result = self._extract(pages, {"name": "Stellar", "deadlines": []})
        added = [d for d in result["deadlines"] if d.get("added_by") == "timeline_scan"]
        self.assertEqual(len(added), 3)
        by_label = {d["label"]: d for d in added}
        self.assertEqual(
            by_label["Deadline"]["iso_utc"], "2026-12-29T20:00:00+00:00"
        )
        self.assertEqual(by_label["Deadline"]["local"], "2026-12-29 22:00 EET")
        self.assertEqual(
            by_label["Deadline"]["datetime_original"], "2026/12/29 20:00"
        )
        self.assertEqual(
            by_label["Deadline"]["source_url"],
            "https://dorahacks.io/hackathon/stellar",
        )

    def test_label_on_previous_line_and_dash_dates(self):
        pages = [
            {
                "url": "https://example.com/h",
                "text": (
                    "Timeline (UTC)\n"
                    "Kickoff\n"
                    "2026-12-01 10:00\n"
                    "Final submission\n"
                    "2026-12-20 23:59\n"
                ),
            }
        ]
        result = self._extract(pages, {"deadlines": []})
        added = {d["label"]: d for d in result["deadlines"]}
        self.assertEqual(
            added["Kickoff"]["iso_utc"], "2026-12-01T10:00:00+00:00"
        )
        self.assertEqual(
            added["Final submission"]["iso_utc"], "2026-12-20T23:59:00+00:00"
        )
        self.assertEqual(added["Kickoff"]["datetime_original"], "2026-12-01 10:00")

    def test_no_duplicate_when_model_already_found_it(self):
        pages = [
            {
                "url": "https://example.com/h",
                "text": "Event timeline (UTC)\nDeadline 2026/12/29 20:00\n",
            }
        ]
        model_result = {
            "deadlines": [
                {
                    "label": "Deadline",
                    "datetime_original": "2026/12/29 20:00",
                    "iso_utc": "2026-12-29T20:00:00Z",
                    "source_url": "https://example.com/h",
                }
            ]
        }
        result = self._extract(pages, model_result)
        self.assertEqual(len(result["deadlines"]), 1)
        self.assertNotIn("added_by", result["deadlines"][0])

    def test_no_scan_without_utc_marker(self):
        pages = [
            {
                "url": "https://example.com/h",
                "text": "Deadline 2026/12/29 20:00\n",
            }
        ]
        result = self._extract(pages, {"deadlines": []})
        self.assertEqual(result["deadlines"], [])

    def test_scan_checks_all_pages(self):
        pages = [
            {"url": "https://example.com/", "text": "Main page, no timeline."},
            {
                "url": "https://example.com/rules",
                "text": "Event timeline (UTC)\nSubmission 2026/12/14 16:00\n",
            },
        ]
        result = self._extract(pages, {"deadlines": []})
        added = [d for d in result["deadlines"] if d.get("added_by")]
        self.assertEqual(len(added), 1)
        self.assertEqual(added[0]["source_url"], "https://example.com/rules")


if __name__ == "__main__":
    unittest.main()
