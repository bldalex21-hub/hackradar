"""Minimal Fireworks chat-completions client that returns parsed JSON.

The API key is read only from the FIREWORKS_API_KEY environment variable and
is never printed or logged.
"""

import json
import os
import time
import urllib.error
import urllib.request

API_URL = "https://api.fireworks.ai/inference/v1/chat/completions"
# bLd, Dec 17: HackRadar must never use Nexus Auto. Pin one open-weight model.
# Empty = no pinned model available on this plan; AI extraction refuses to run.
DEFAULT_MODEL = ""
ROUTER_MODELS = {"auto", "nexus", "firerouter", "firerouter/auto"}


def resolve_model():
    """Return the pinned model ID, or raise if none is set or it is a router."""
    model = (os.environ.get("HACKRADAR_MODEL") or DEFAULT_MODEL).strip()
    if not model:
        raise RuntimeError(
            "No pinned model: set HACKRADAR_MODEL to one open-weight Fireworks model "
            "(Nexus Auto is not allowed for HackRadar). Use --no-llm for fetch + hidden scan only."
        )
    if model.lower() in ROUTER_MODELS or model.lower().endswith("/auto"):
        raise RuntimeError(
            f"Model {model!r} is a router (Nexus Auto); HackRadar must use one pinned open-weight model."
        )
    return model
DEFAULT_MAX_TOKENS = 6000
TIMEOUT_SECONDS = 180
RETRIES = 2

# Module-level usage log: one record per API response (including responses
# whose JSON content failed to parse).
# {model, prompt_tokens, completion_tokens, cost}
USAGE = []


def _strip_code_fences(text):
    """Strip a leading ``` / ```lang fence and trailing ``` before json.loads."""
    stripped = text.strip()
    if stripped.startswith("```"):
        newline = stripped.find("\n")
        if newline != -1:
            stripped = stripped[newline + 1 :]
        if stripped.rstrip().endswith("```"):
            stripped = stripped.rstrip()[:-3]
    return stripped.strip()


def _close_brackets(stack):
    return "".join("]" if b == "[" else "}" for b in reversed(stack))


def _repair_json(text):
    """Best-effort repair of truncated/broken JSON (stdlib only).

    Tries to close an unterminated string and any open brackets, first on
    the whole text, then on progressively shorter prefixes cut right after
    a completed string value or a closed bracket (dropping trailing
    incomplete content). Returns the parsed object or None.
    """
    # Scan once: collect safe cut points and the final (stack, in_string).
    cut_points = []
    stack = []
    in_string = False
    escape = False
    for i, ch in enumerate(text):
        if in_string:
            if escape:
                escape = False
            elif ch == "\\":
                escape = True
            elif ch == '"':
                in_string = False
                cut_points.append(i + 1)
        elif ch == '"':
            in_string = True
        elif ch in "[{":
            stack.append(ch)
        elif ch in "]}":
            expected = "[" if ch == "]" else "{"
            if not stack or stack[-1] != expected:
                return None  # mismatched brackets: not repairable
            stack.pop()
            cut_points.append(i + 1)

    candidates = []
    if in_string:  # close the unterminated string, then the brackets
        candidates.append(text + '"' + _close_brackets(stack))
    candidates.append(text + _close_brackets(stack))
    for cut in cut_points[-30:]:
        piece = text[:cut].rstrip()
        if piece.endswith(","):
            piece = piece[:-1].rstrip()
        # Recompute bracket state for the shorter prefix.
        sub_stack = []
        sub_in_string = False
        sub_escape = False
        broken = False
        for ch in piece:
            if sub_in_string:
                if sub_escape:
                    sub_escape = False
                elif ch == "\\":
                    sub_escape = True
                elif ch == '"':
                    sub_in_string = False
            elif ch == '"':
                sub_in_string = True
            elif ch in "[{":
                sub_stack.append(ch)
            elif ch in "]}":
                expected = "[" if ch == "]" else "{"
                if not sub_stack or sub_stack[-1] != expected:
                    broken = True
                    break
                sub_stack.pop()
        if not broken and not sub_in_string:
            candidates.append(piece + _close_brackets(sub_stack))
    for candidate in candidates:
        try:
            return json.loads(candidate, strict=False)
        except ValueError:
            continue
    return None


def _parse_content(content):
    """Parse the model's content as JSON; repair when possible.

    Returns (parsed_object_or_None, first_error_or_None).
    """
    if not isinstance(content, str):
        return None, ValueError(
            f"model content is {type(content).__name__}, not a string"
        )
    text = _strip_code_fences(content)
    error = None
    try:
        return json.loads(text), None
    except ValueError as exc:
        error = exc
    try:  # allow raw control characters (tab/newline) inside strings
        return json.loads(text, strict=False), None
    except ValueError:
        pass
    repaired = _repair_json(text)
    if repaired is not None:
        return repaired, None
    return None, error


def _record_usage(data, payload):
    """Record token usage / cost / served model for one API response,
    even when the response content later fails to parse."""
    usage = data.get("usage") or {}
    USAGE.append(
        {
            "model": data.get("model") or payload["model"],
            "prompt_tokens": usage.get("prompt_tokens"),
            "completion_tokens": usage.get("completion_tokens"),
            "cost": usage.get("cost"),
        }
    )


def chat_json(messages):
    """Send a chat completion request and return the parsed JSON object.

    Raises RuntimeError if the API key is missing or all attempts fail.
    Records token usage / cost / served model into USAGE.
    """
    api_key = os.environ.get("FIREWORKS_API_KEY")
    if not api_key:
        raise RuntimeError(
            "FIREWORKS_API_KEY is not set (use --no-llm to skip AI extraction)"
        )
    raw_max_tokens = os.environ.get(
        "HACKRADAR_MAX_TOKENS", str(DEFAULT_MAX_TOKENS)
    )
    try:
        max_tokens = max(1, int(raw_max_tokens))
    except ValueError:
        max_tokens = DEFAULT_MAX_TOKENS
    payload = {
        "model": resolve_model(),
        "temperature": 0,
        "max_tokens": max_tokens,
        "response_format": {"type": "json_object"},
        "messages": messages,
    }
    body = json.dumps(payload).encode("utf-8")

    last_error = None
    for attempt in range(RETRIES + 1):
        request = urllib.request.Request(
            API_URL,
            data=body,
            headers={
                "Authorization": "Bearer " + api_key,
                "Content-Type": "application/json",
                "Accept": "application/json",
            },
            method="POST",
        )
        data = None
        try:
            with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
                data = json.loads(response.read().decode("utf-8"))
        except (urllib.error.URLError, OSError, ValueError) as exc:
            last_error = exc

        if data is not None:
            # Record usage for every response, even ones whose JSON
            # content later fails to parse, so the cost is reported.
            _record_usage(data, payload)
            try:
                content = data["choices"][0]["message"]["content"]
            except (KeyError, IndexError, TypeError) as exc:
                last_error = ValueError(f"unexpected response shape: {exc!r}")
                content = None
            if content is not None:
                result, error = _parse_content(content)
                if result is not None:
                    return result
                last_error = ValueError(
                    f"invalid JSON in model response: {error}"
                )

        if attempt < RETRIES:
            time.sleep(1.0 * (attempt + 1))
    detail = f": {last_error}" if last_error else ""
    raise RuntimeError(f"LLM request failed after retries{detail}") from last_error
