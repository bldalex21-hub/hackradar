import os
import unittest

from hackradar.fetch import discover_links, html_to_text, normalize_url

FIXTURES = os.path.join(os.path.dirname(__file__), "fixtures")


def fixture(name):
    with open(os.path.join(FIXTURES, name), encoding="utf-8") as fh:
        return fh.read()


class DiscoverLinksTests(unittest.TestCase):
    def setUp(self):
        self.html = fixture("links.html")

    def test_picks_rules_faq_prize_links(self):
        links = discover_links("https://example.com/", self.html)
        self.assertIn("https://example.com/rules", links)
        self.assertIn("https://example.com/faq", links)
        self.assertIn("https://example.com/prizes", links)
        self.assertIn("https://example.com/terms-and-conditions", links)
        self.assertIn("https://example.com/judging", links)
        self.assertIn("https://example.com/eligibility", links)

    def test_same_site_only(self):
        links = discover_links("https://example.com/", self.html)
        self.assertTrue(links)
        self.assertTrue(all(u.startswith("https://example.com/") for u in links))
        self.assertFalse(any("other-site" in u for u in links))

    def test_max_limit(self):
        links = discover_links("https://example.com/", self.html)
        self.assertLessEqual(len(links), 6)
        self.assertEqual(len(links), 6)
        # beyond the limit, later matches are dropped
        self.assertNotIn("https://example.com/submissions/how-to-enter", links)
        self.assertNotIn("https://example.com/enter", links)

    def test_anchor_text_match(self):
        html = (
            '<a href="/enter">How to submit your entry</a>'
            '<a href="/nope">About us</a>'
        )
        links = discover_links("https://example.com/", html)
        self.assertEqual(links, ["https://example.com/enter"])

    def test_skips_generic_platform_legal_pages(self):
        html = (
            '<a href="/legal/terms">Terms of Service</a>'
            '<a href="/legal/privacy">Privacy Policy</a>'
            '<a href="/privacy">Privacy</a>'
            '<a href="/privacy-policy">Privacy policy</a>'
            '<a href="/terms">Terms</a>'
            '<a href="/terms/">Terms again</a>'
            '<a href="/rules">Rules</a>'
            '<a href="/faq">FAQ</a>'
        )
        links = discover_links("https://dorahacks.io/hackathon/stellar", html)
        self.assertEqual(
            links,
            [
                "https://dorahacks.io/rules",
                "https://dorahacks.io/faq",
            ],
        )

    def test_keeps_terms_under_hackathon_path(self):
        html = (
            '<a href="/hackathon/stellar/terms">Hackathon terms</a>'
            '<a href="/terms">Site terms</a>'
            '<a href="/hackathon/stellar/rules">Rules</a>'
        )
        links = discover_links("https://dorahacks.io/hackathon/stellar", html)
        self.assertIn("https://dorahacks.io/hackathon/stellar/terms", links)
        self.assertIn("https://dorahacks.io/hackathon/stellar/rules", links)
        self.assertNotIn("https://dorahacks.io/terms", links)

    def test_keeps_code_of_conduct(self):
        html = (
            '<a href="/code-of-conduct">Official code of conduct</a>'
            '<a href="/legal/code-of-conduct">Legal code</a>'
        )
        links = discover_links("https://example.com/", html)
        self.assertEqual(links, ["https://example.com/code-of-conduct"])

    def test_non_http_links_ignored(self):
        html = '<a href="mailto:x@example.com">submit by mail</a><a href="javascript:void(0)">rules</a>'
        self.assertEqual(discover_links("https://example.com/", html), [])

    def test_normalize_url_and_dedupe_links(self):
        self.assertEqual(
            normalize_url("https://example.com/rules/#faq"),
            normalize_url("https://example.com/rules"),
        )
        self.assertEqual(
            normalize_url("https://example.com/"),
            normalize_url("https://example.com"),
        )
        html = (
            '<a href="/rules/">Rules</a>'
            '<a href="/rules#top">Rules again</a>'
        )
        self.assertEqual(
            discover_links("https://example.com/", html),
            ["https://example.com/rules"],
        )


class HtmlToTextTests(unittest.TestCase):
    def setUp(self):
        self.text = html_to_text(fixture("text.html"))

    def test_drops_script_style_noscript_svg(self):
        self.assertNotIn("secretScriptVariable", self.text)
        self.assertNotIn("color: red", self.text)
        self.assertNotIn("Please enable JavaScript", self.text)
        self.assertNotIn("circle", self.text)

    def test_keeps_readable_text(self):
        self.assertIn("Ultra Hack 2026", self.text)
        self.assertIn("Intro paragraph with bold words.", self.text)
        self.assertIn("Closing div text", self.text)

    def test_headings_and_list_items_on_own_lines(self):
        lines = [line.strip() for line in self.text.splitlines()]
        self.assertIn("Ultra Hack 2026", lines)
        self.assertIn("Item one", lines)
        self.assertIn("Item two", lines)
        self.assertIn("Closing div text", lines)


if __name__ == "__main__":
    unittest.main()
