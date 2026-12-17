"""Fetching pages, discovering rules-like links, and converting HTML to text."""

import re
import urllib.request
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit, urlunsplit

USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

MAX_BYTES = 2 * 1024 * 1024  # 2 MB
FETCH_TIMEOUT = 20  # seconds

LINK_KEYWORDS = re.compile(
    r"rules|faq|submit|submission|what-to-submit|prize|award|terms|judging|eligib|official",
    re.IGNORECASE,
)

# Generic platform-wide legal pages: /legal/..., /privacy..., /terms.
# These are ToS/privacy boilerplate for the whole site, not hackathon rules.
GENERIC_LEGAL_PATH = re.compile(r"^/(legal(/|$)|privacy|terms(/|$))", re.IGNORECASE)
TERMS_PATH = re.compile(r"^/terms(/|$)", re.IGNORECASE)


def normalize_url(url):
    """Canonical key for de-duplication: no fragment, no trailing slash.

    The scheme and host are lower-cased; query strings are preserved. The
    root path is normalized to an empty path so ``https://x/`` and
    ``https://x`` compare equal.
    """
    parts = urlsplit(url)
    path = parts.path or ""
    if path == "/":
        path = ""
    else:
        path = path.rstrip("/")
    return urlunsplit(
        (parts.scheme.lower(), parts.netloc.lower(), path, parts.query, "")
    )


def fetch_page(url):
    """Fetch a page with a browser-like User-Agent.

    Returns (final_url, html_text). Raises OSError/urllib.error on failure.
    Reads at most MAX_BYTES (2 MB) and times out after 20 seconds.
    """
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=FETCH_TIMEOUT) as response:
        final_url = response.geturl()
        charset = "utf-8"
        match = re.search(r"charset=([\w-]+)", response.headers.get("Content-Type", ""))
        if match:
            charset = match.group(1)
        chunks = []
        remaining = MAX_BYTES
        while remaining > 0:
            chunk = response.read(min(65536, remaining))
            if not chunk:
                break
            chunks.append(chunk)
            remaining -= len(chunk)
    raw = b"".join(chunks)
    try:
        html = raw.decode(charset, errors="replace")
    except LookupError:
        html = raw.decode("utf-8", errors="replace")
    return final_url, html


class _LinkParser(HTMLParser):
    """Collects (href, anchor_text) pairs from <a> tags."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.links = []
        self._href = None
        self._text = []

    def handle_starttag(self, tag, attrs):
        if tag == "a":
            self._href = dict(attrs).get("href")
            self._text = []

    def handle_endtag(self, tag):
        if tag == "a" and self._href is not None:
            self.links.append((self._href, "".join(self._text)))
            self._href = None

    def handle_data(self, data):
        if self._href is not None:
            self._text.append(data)


def _is_generic_legal_link(link_url, base_url):
    """True when the link is a site-wide platform legal page.

    Skipped: /legal/..., /privacy..., and /terms (site-wide). A /terms page
    that lives under the hackathon's own path (e.g. /hackathon/x/terms) is
    hackathon-specific and kept. /code-of-conduct is not skipped.
    """
    parts = urlsplit(link_url)
    if TERMS_PATH.match(parts.path):
        base_path = urlsplit(base_url).path
        prefix = base_path[: base_path.rfind("/") + 1] or "/"
        if prefix != "/" and parts.path.lower().startswith(prefix.lower()):
            return False  # /terms under the hackathon path: keep it
        return True
    return bool(GENERIC_LEGAL_PATH.match(parts.path))


def discover_links(base_url, html):
    """Return up to 6 same-site links (in document order, deduped).

    A link qualifies when its URL path or its anchor text matches the
    rules/faq/submit/prize/... keyword list. Fragments and trailing slashes
    are normalized away. Site-wide legal pages (/legal/..., /privacy...,
    /terms at the site root) are skipped.
    """
    parser = _LinkParser()
    parser.feed(html)
    parser.close()
    base_host = (urlsplit(base_url).hostname or "").lower()
    seen = set()
    out = []
    for href, text in parser.links:
        if not href:
            continue
        absolute = urljoin(base_url, href)
        parts = urlsplit(absolute)
        if parts.scheme not in ("http", "https"):
            continue
        if (parts.hostname or "").lower() != base_host:
            continue  # same-site only
        normalized = normalize_url(absolute)
        if normalized in seen:
            continue
        if _is_generic_legal_link(absolute, base_url):
            continue  # platform-wide legal boilerplate, not hackathon rules
        if LINK_KEYWORDS.search(parts.path + " " + text):
            seen.add(normalized)
            out.append(normalized)
            if len(out) >= 6:
                break
    return out


class _TextExtractor(HTMLParser):
    """Readable text extraction: drops script/style/noscript/svg contents and
    puts headings and list items (and other block elements) on their own lines.
    """

    SKIP_TAGS = frozenset({"script", "style", "noscript", "svg"})
    LINE_TAGS = frozenset(
        {
            "h1", "h2", "h3", "h4", "h5", "h6", "li", "p", "div", "br",
            "tr", "blockquote", "section", "article", "header", "footer",
            "nav", "ul", "ol", "table", "dd", "dt", "title", "form",
        }
    )

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self._skip_depth = 0

    def handle_starttag(self, tag, attrs):
        if tag in self.SKIP_TAGS:
            self._skip_depth += 1
            return
        if tag in self.LINE_TAGS:
            self.parts.append("\n")

    def handle_startendtag(self, tag, attrs):
        if tag == "br":
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in self.SKIP_TAGS:
            if self._skip_depth:
                self._skip_depth -= 1
            return
        if tag in self.LINE_TAGS:
            self.parts.append("\n")

    def handle_data(self, data):
        if self._skip_depth:
            return
        if data.strip():
            self.parts.append(data)

    def text(self):
        raw = "".join(self.parts)
        lines = (re.sub(r"\s+", " ", line).strip() for line in raw.split("\n"))
        return "\n".join(line for line in lines if line)


def html_to_text(html):
    """Convert HTML to readable text (see _TextExtractor)."""
    parser = _TextExtractor()
    parser.feed(html)
    parser.close()
    return parser.text()
