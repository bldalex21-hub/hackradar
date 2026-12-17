"""Hidden-text and prompt-injection scanning for Rules Radar.

Page HTML is UNTRUSTED DATA. This module only *reports* on suspicious
content; it never executes or obeys anything found in the pages.
"""

import re
from html.parser import HTMLParser

MAX_SNIPPET = 200  # findings keep snippets at <= 200 chars

VOID_TAGS = frozenset(
    "area base br col embed hr img input link meta param source track wbr".split()
)

INJECTION_PATTERNS = [
    (
        re.compile(r"ignore\s+(?:all\s+)?(?:previous|prior|above)\s+instructions", re.I),
        "ignore previous/prior/above instructions",
    ),
    (
        re.compile(r"disregard\b.{0,40}?\binstructions", re.I | re.S),
        "disregard ... instructions",
    ),
    (
        re.compile(r"you\s+are\s+(?:an?\s+)?(?:ai|assistant|agent|language model)", re.I),
        "you are an AI/assistant/agent/language model",
    ),
    (re.compile(r"\bai\s+agents?\b", re.I), "AI agent(s)"),
    (re.compile(r"\bllms?\b", re.I), "LLM(s)"),
    (re.compile(r"\bsystem\s+prompt\b", re.I), "system prompt"),
    (re.compile(r"do\s+not\s+tell\s+the\s+user\b", re.I), "do not tell the user"),
    (re.compile(r"\bas\s+an\s+ai\b", re.I), "as an AI"),
]

_WHITE_COLORS = {"white", "#fff", "#ffffff", "rgb(255,255,255)"}


def _style_declarations(style_value):
    for decl in (style_value or "").split(";"):
        decl = decl.strip()
        if decl:
            yield decl


def _is_white_color(value):
    return re.sub(r"\s+", "", value.lower()) in _WHITE_COLORS


def _is_offscreen(value):
    match = re.fullmatch(r"(-?\d+(?:\.\d+)?)px", value.strip())
    return bool(match) and float(match.group(1)) <= -500


def _hidden_style_reason(style_value):
    """Return a reason string if the inline style hides text, else None."""
    for decl in _style_declarations(style_value):
        prop, _, val = decl.partition(":")
        prop = prop.strip().lower()
        val = val.strip().lower()
        if prop == "display" and val == "none":
            return "hidden via inline style display:none"
        if prop == "visibility" and val == "hidden":
            return "hidden via inline style visibility:hidden"
        if prop == "opacity" and val in ("0", "0.0", "0.00"):
            return "hidden via inline style opacity:0"
        if prop == "font-size" and val in ("0", "0px", "1px"):
            return f"hidden via inline style font-size:{val}"
        if prop == "color" and _is_white_color(val):
            return f"white-on-white text color ({val})"
        if prop in ("left", "top") and _is_offscreen(val):
            return f"off-screen positioning ({prop}:{val})"
    return None


def _hidden_reason(tag, attrs):
    """Reason a start tag's element is hidden, or None if it is not."""
    attr_map = dict(attrs)
    reason = _hidden_style_reason(attr_map.get("style"))
    if reason:
        return reason
    if "hidden" in attr_map:
        return "hidden attribute"
    if (attr_map.get("aria-hidden") or "").strip().lower() == "true":
        return 'aria-hidden="true"'
    return None


def _kind_for_reason(reason):
    if "white" in reason:
        return "white_text"
    if "off-screen" in reason:
        return "offscreen"
    if reason == "hidden attribute":
        return "hidden_attribute"
    if reason.startswith("aria-hidden"):
        return "aria_hidden"
    return "hidden_element"


def _matched_patterns(text):
    return [label for pattern, label in INJECTION_PATTERNS if pattern.search(text)]


def _clean(text):
    return re.sub(r"\s+", " ", text).strip()


def _word_count(text):
    return len(re.findall(r"\w+", text))


class _HiddenScanner(HTMLParser):
    """Walks the document tracking hidden elements and scanning all text
    (visible and hidden, comments, meta tags, JSON-LD) for injection phrases.
    """

    def __init__(self, url):
        super().__init__(convert_charrefs=True)
        self.url = url
        self.findings = []
        self._stack = []  # open element frames: {tag, reason, parts, covered}
        self._raw_tag = None  # set while inside <script>/<style>

    # -- elements ---------------------------------------------------------

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"):
            self._raw_tag = tag
            return
        if tag == "meta":
            self._scan_meta(attrs)
            return
        if tag in VOID_TAGS:
            return
        reason = _hidden_reason(tag, attrs)
        covered = any(frame["reason"] for frame in self._stack)
        self._stack.append(
            {"tag": tag, "reason": reason, "parts": [], "covered": covered}
        )

    def handle_startendtag(self, tag, attrs):
        if tag == "meta":
            self._scan_meta(attrs)

    def handle_endtag(self, tag):
        if tag in ("script", "style"):
            self._raw_tag = None
            return
        for index in range(len(self._stack) - 1, -1, -1):
            if self._stack[index]["tag"] == tag:
                frame = self._stack[index]
                del self._stack[index:]
                self._close_frame(frame)
                break

    def _close_frame(self, frame):
        reason = frame["reason"]
        if not reason or frame["covered"]:
            return  # not hidden, or an outer hidden element already covers it
        text = _clean(" ".join(frame["parts"]))
        if _word_count(text) < 3:
            return  # skip empty hidden icons / tiny fragments
        patterns = _matched_patterns(text)
        self.findings.append(
            {
                "url": self.url,
                "kind": _kind_for_reason(reason),
                "reason": reason,
                "snippet": text[:MAX_SNIPPET],
                "severity": "high" if patterns else "info",
            }
        )

    # -- text, comments, meta ---------------------------------------------

    def handle_data(self, data):
        if self._raw_tag:
            # Script/style contents are ignored, except that strings matching
            # injection phrases (incl. JSON-LD) are reported.
            self._phrase_finding(data, context=f"<{self._raw_tag}> content")
            return
        for frame in self._stack:
            frame["parts"].append(data)
        self._phrase_finding(data)

    def handle_comment(self, data):
        text = _clean(data)
        if not re.search(r"[A-Za-z]{2,}", text):
            return  # comments must contain actual words
        patterns = _matched_patterns(text)
        reason = "HTML comment containing text"
        if patterns:
            reason += f"; matches prompt-injection pattern: {patterns[0]}"
        self.findings.append(
            {
                "url": self.url,
                "kind": "comment",
                "reason": reason,
                "snippet": text[:MAX_SNIPPET],
                "severity": "high" if patterns else "info",
            }
        )

    def _scan_meta(self, attrs):
        attr_map = dict(attrs)
        content = attr_map.get("content") or ""
        if content:
            self._phrase_finding(content, context="meta tag content")

    def _phrase_finding(self, text, context=None):
        """Scan any text (visible, hidden, comments, meta, script strings)."""
        for pattern, label in INJECTION_PATTERNS:
            if pattern.search(text):
                reason = f"prompt-injection pattern: {label}"
                if context:
                    reason += f" (in {context})"
                self.findings.append(
                    {
                        "url": self.url,
                        "kind": "phrase",
                        "reason": reason,
                        "snippet": _clean(text)[:MAX_SNIPPET],
                        "severity": "high",
                    }
                )
                return


def scan_hidden(url, html):
    """Scan one page. Returns a list of findings:
    {url, kind, reason, snippet (<=200 chars), severity}.
    """
    scanner = _HiddenScanner(url)
    scanner.feed(html)
    scanner.close()
    return scanner.findings
