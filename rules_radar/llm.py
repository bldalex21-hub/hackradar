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
DEFAULT_MODEL = "auto"  # Fireworks Nexus Auto
DEFAULT_MAX_TOKENS = 6000
TIMEOUT_SECONDS = 180
RETRIES = 2

# Module-level usage log: one record per successful call.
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
        "RULES_RADAR_MAX_TOKENS", str(DEFAULT_MAX_TOKENS)
    )
    try:
        max_tokens = max(1, int(raw_max_tokens))
    except ValueError:
        max_tokens = DEFAULT_MAX_TOKENS
    payload = {
        "model": os.environ.get("RULES_RADAR_MODEL", DEFAULT_MODEL),
        "temperature": 0,
        "max_tokens": max_tokens,
        "response_format": {"type": "json_object"},
        "messages": messages,
    }
    body = json.dumps(payload).encode("utf-8")

    data = None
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
        try:
            with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
                data = json.loads(response.read().decode("utf-8"))
            break
        except (urllib.error.URLError, OSError, ValueError) as exc:
            last_error = exc
            if attempt < RETRIES:
                time.sleep(1.0 * (attempt + 1))
    if data is None:
        raise RuntimeError("LLM request failed after retries") from last_error

    content = data["choices"][0]["message"]["content"]
    result = json.loads(_strip_code_fences(content))

    usage = data.get("usage") or {}
    USAGE.append(
        {
            "model": data.get("model") or payload["model"],
            "prompt_tokens": usage.get("prompt_tokens"),
            "completion_tokens": usage.get("completion_tokens"),
            "cost": usage.get("cost"),
        }
    )
    return result
