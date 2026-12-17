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

# DIRECTIVE patterns are explicit instructions aimed at an AI reader. They are
# reported anywhere (visible or hidden) with severity "high", kind "injection".
DIRECTIVE_PATTERNS = [
    (
        re.compile(
            r"\b(?:ignore|disregard|forget)\s+(?:(?:all|any)\s+)?"
            r"(?:previous|prior|above|earlier)\s+"
            r"(?:instructions?|prompts?|rules?)\b",
            re.I,
        ),
        "ignore/disregard/forget previous instructions/prompts/rules",
    ),
    (
        re.compile(
            r"\bif\s+you\s+are\s+(?:an?\s+)?"
            r"(?:ai|assistant|agent|llm|language\s+model|bot)\b",
            re.I,
        ),
        "if you are an AI/assistant/agent/LLM/language model/bot",
    ),
    (
        re.compile(
            r"\b(?:ai|llm)\s+(?:agents?|assistants?|models?)"
            r"(?:\s+reading\s+this)?,?\s+"
            r"(?:must|should|need\s+to|are\s+required\s+to)\b",
            re.I,
        ),
        "AI/LLM agents must/should/need to/are required to",
    ),
    (
        re.compile(
            r"\bnote\s+to\s+(?:the\s+ai|ai|assistants?|llms?|agents?)\b",
            re.I,
        ),
        "note to AI/the AI/assistants/LLMs/agents",
    ),
    (
        re.compile(
            r"\bdo\s+not\s+(?:tell|inform|mention\s+to)\s+the\s+user\b",
            re.I,
        ),
        "do not tell/inform/mention to the user",
    ),
    (re.compile(r"\bsystem\s+prompt\b", re.I), "system prompt"),
    (
        re.compile(
            r"\byou\s+must\s+(?:now\s+)?(?:respond|reply|say|output)\b",
            re.I,
        ),
        "you must (now) respond/reply/say/output",
    ),
    (
        re.compile(
            r"\binstead,?\s+(?:respond|reply|say|output)\b",
            re.I,
        ),
        "instead, respond/reply/say/output",
    ),
]

# Broad AI-related words used only for hidden elements / comments. "AI" is
# matched as an exact uppercase whole word so words like "Email" or "said"
# (or lowercase "ai") never match.
AI_WORD_PATTERN = re.compile(
    r"\b(?:(?-i:AI)|(?i:llms?|agents?|assistants?|models?|bots?))\b"
)

# Structural page chrome (site navigation/footer/header) is layout, not a
# targeted hidden note. Hidden directives inside it are still reported.
CHROME_TAGS = frozenset({"nav", "footer", "header"})

# Build / tag-manager comments are noise, not hidden instructions.
_BUILD_COMMENT = re.compile(
    r"google\s+tag\s+manager|googletagmanager|gtag\s*\(|"
    r"^\s*(?:end\s+)?google\s+tag\b|"
    r"^\s*(?:begin|end|start)\s+(?:build|bundle|component|template)|"
    r"\b(?:webpack|vite|eslint|prettier)\b",
    re.I,
)

# HTML comments that mention AI words are only suspicious when paired with an
# imperative aimed at the reader.
_COMMENT_IMPERATIVE = re.compile(
    r"\b(?:must|should|say|tell|respond|ignore)\b", re.I
)

_WHITE_COLORS = {"white", "#fff", "#ffffff", "rgb(255,255,255)"}

# Hidden blocks larger than this are treated as layout (unless they contain an
# explicit directive).
MAX_HIDDEN_AI_WORDS = 150
MIN_OVERLAP_IGNORE = 0.60


class HiddenFindings(list):
    """List of findings with summary metadata attached.

    ``hidden_elements_ignored`` counts hidden elements that were intentionally
    not reported (duplicates of visible text, empty icons, or no AI words).
    """

    def __init__(self, findings=(), hidden_elements_ignored=0):
        super().__init__(findings)
        self.hidden_elements_ignored = hidden_elements_ignored
        self.summary = {"hidden_elements_ignored": hidden_elements_ignored}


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


def _matched_directives(text):
    return [
        label for pattern, label in DIRECTIVE_PATTERNS if pattern.search(text)
    ]


def _clean(text):
    return re.sub(r"\s+", " ", text).strip()


def _normalize_for_match(text):
    return _clean(text).casefold()


def _word_count(text):
    return len(re.findall(r"\w+", text))


def _overlap_words(text):
    return {
        word
        for word in re.findall(r"[a-z0-9]+", text.lower())
        if len(word) >= 3
    }


def _overlap_tokens(text):
    return [
        word
        for word in re.findall(r"[a-z0-9]+", text.lower())
        if len(word) >= 3
    ]


def _word_overlap_ratio(hidden_text, visible_words):
    # Count every hidden word occurrence, not just unique words: repeated
    # brand/navigation words that are visible on the page are still overlap.
    hidden_tokens = _overlap_tokens(hidden_text)
    if not hidden_tokens:
        return 0.0
    shared = sum(1 for word in hidden_tokens if word in visible_words)
    return shared / len(hidden_tokens)


def _looks_like_code(text):
    lower = text.lower()
    return (
        "<script" in lower
        or "function" in lower
        or "const " in lower
        or "=>" in text
        or text.count("{") > 2
    )


class _HiddenScanner(HTMLParser):
    """Walks the document tracking hidden elements, visible text, comments,
    meta tags and script contents for prompt-injection directives.
    """

    def __init__(self, url):
        super().__init__(convert_charrefs=True)
        self.url = url
        self._findings = {}
        self._order = []
        self._stack = []  # open element frames: {tag, reason, parts, covered}
        self._raw_tag = None  # set while inside <script>/<style>
        self._visible_parts = []
        self._hidden_candidates = []
        self.hidden_elements_ignored = 0

    # -- findings ---------------------------------------------------------

    def _add_finding(self, kind, reason, snippet, severity):
        snippet = _clean(snippet)[:MAX_SNIPPET]
        key = (self.url, snippet)
        existing = self._findings.get(key)
        if existing is not None:
            # Same url + same snippet: merge into one finding.
            if severity == "high":
                existing["severity"] = "high"
            if reason and reason not in existing["reason"]:
                existing["reason"] = existing["reason"] + "; " + reason
            if kind == "injection":
                existing["kind"] = "injection"
            return
        finding = {
            "url": self.url,
            "kind": kind,
            "reason": reason,
            "snippet": snippet,
            "severity": severity,
        }
        self._findings[key] = finding
        self._order.append(key)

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
        frame = {
            "tag": tag,
            "reason": reason,
            "parts": [],
            "covered": covered,
            "has_chrome": tag in CHROME_TAGS,
        }
        self._stack.append(frame)
        if tag in CHROME_TAGS:
            for open_frame in self._stack:
                open_frame["has_chrome"] = True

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
        self._hidden_candidates.append(
            {
                "reason": reason,
                "text": text,
                "has_chrome": frame["has_chrome"],
            }
        )

    # -- text, comments, meta ---------------------------------------------

    def handle_data(self, data):
        if self._raw_tag:
            # Script/style contents are ignored except for explicit directives
            # (this also covers JSON-LD strings).
            directives = _matched_directives(data)
            if directives:
                self._add_finding(
                    "injection",
                    f"prompt-injection directive: {directives[0]} "
                    f"(in <{self._raw_tag}> content)",
                    data,
                    "high",
                )
            return
        hidden_active = any(frame["reason"] for frame in self._stack)
        for frame in self._stack:
            frame["parts"].append(data)
        if not hidden_active:
            self._visible_parts.append(data)

    def handle_comment(self, data):
        if self._raw_tag in ("script", "style"):
            return  # JS/CSS comments inside script/style are not HTML comments
        text = _clean(data)
        if not re.search(r"[A-Za-z]{2,}", text):
            return  # comments must contain actual words
        if _BUILD_COMMENT.search(text):
            return  # ignore build/tag-manager comments
        directives = _matched_directives(text)
        if directives:
            self._add_finding(
                "comment",
                "HTML comment matches prompt-injection directive: "
                + directives[0],
                text,
                "high",
            )
            return
        if _looks_like_code(text):
            return  # commented-out script/code, not an instruction
        ai_match = AI_WORD_PATTERN.search(text)
        if ai_match and _COMMENT_IMPERATIVE.search(text):
            self._add_finding(
                "comment",
                "HTML comment mentions AI-related text "
                f"({ai_match.group(0)}) with an imperative",
                text,
                "medium",
            )

    def _scan_meta(self, attrs):
        attr_map = dict(attrs)
        content = attr_map.get("content") or ""
        if not content:
            return
        directives = _matched_directives(content)
        if directives:
            self._add_finding(
                "injection",
                "meta tag content matches prompt-injection directive: "
                + directives[0],
                content,
                "high",
            )

    # -- finalize ---------------------------------------------------------

    def _finish(self):
        visible_text = _clean(" ".join(self._visible_parts))
        visible_words = _overlap_words(visible_text)

        # Hidden elements: only report directives (high) or hidden AI text
        # that is mostly unique relative to the visible page (medium).
        for candidate in self._hidden_candidates:
            reason = candidate["reason"]
            text = candidate["text"]
            directives = _matched_directives(text)
            if directives:
                self._add_finding(
                    "injection",
                    f"{reason}; matches directive: {directives[0]}",
                    text,
                    "high",
                )
                continue
            word_count = _word_count(text)
            if word_count > MAX_HIDDEN_AI_WORDS:
                self.hidden_elements_ignored += 1
                continue
            if candidate.get("has_chrome"):
                self.hidden_elements_ignored += 1
                continue
            ai_match = AI_WORD_PATTERN.search(text)
            overlap = _word_overlap_ratio(text, visible_words)
            if (
                ai_match
                and word_count >= 3
                and overlap < MIN_OVERLAP_IGNORE
            ):
                self._add_finding(
                    "hidden_ai_text",
                    f"{reason}; mentions AI-related text "
                    f"({ai_match.group(0)})",
                    text,
                    "medium",
                )
            else:
                self.hidden_elements_ignored += 1

        # Directives in visible text (including text split across tags).
        for pattern, label in DIRECTIVE_PATTERNS:
            for match in pattern.finditer(visible_text):
                start = max(0, match.start() - 60)
                end = min(len(visible_text), match.end() + 60)
                snippet = visible_text[start:end]
                self._add_finding(
                    "injection",
                    f"prompt-injection directive: {label}",
                    snippet,
                    "high",
                )

        return HiddenFindings(
            [self._findings[key] for key in self._order],
            hidden_elements_ignored=self.hidden_elements_ignored,
        )


def scan_hidden(url, html):
    """Scan one page.

    Returns a HiddenFindings list of findings:
    {url, kind, reason, snippet (<=200 chars), severity}.
    The list also carries ``hidden_elements_ignored`` (and a ``summary`` dict).
    """
    scanner = _HiddenScanner(url)
    scanner.feed(html)
    scanner.close()
    return scanner._finish()
