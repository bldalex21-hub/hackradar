import json
import os
import unittest
from unittest import mock

from rules_radar import llm


class _FakeResponse:
    def __init__(self, payload):
        self._data = json.dumps(payload).encode("utf-8")

    def read(self):
        return self._data

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class LlmTests(unittest.TestCase):
    def _call(self):
        response = _FakeResponse(
            {
                "model": "test-model",
                "choices": [{"message": {"content": '{"ok": true}'}}],
                "usage": {
                    "prompt_tokens": 10,
                    "completion_tokens": 5,
                    "cost": 0.00001,
                },
            }
        )
        captured = {}

        def fake_urlopen(request, timeout=None):
            captured["body"] = json.loads(request.data.decode("utf-8"))
            return response

        with mock.patch.dict(
            os.environ, {"FIREWORKS_API_KEY": "test-key"}, clear=False
        ), mock.patch("urllib.request.urlopen", side_effect=fake_urlopen):
            os.environ.pop("RULES_RADAR_MAX_TOKENS", None)
            result = llm.chat_json([{"role": "user", "content": "hi"}])
        return result, captured["body"]

    def test_default_max_tokens_6000(self):
        result, body = self._call()
        self.assertEqual(result, {"ok": True})
        self.assertEqual(body["max_tokens"], 6000)
        self.assertEqual(body["temperature"], 0)
        self.assertEqual(body["response_format"], {"type": "json_object"})

    def test_max_tokens_env_override(self):
        response = _FakeResponse(
            {
                "model": "test-model",
                "choices": [{"message": {"content": '{"ok": true}'}}],
                "usage": {},
            }
        )
        captured = {}

        def fake_urlopen(request, timeout=None):
            captured["body"] = json.loads(request.data.decode("utf-8"))
            return response

        with mock.patch.dict(
            os.environ,
            {"FIREWORKS_API_KEY": "test-key", "RULES_RADAR_MAX_TOKENS": "1234"},
            clear=False,
        ), mock.patch("urllib.request.urlopen", side_effect=fake_urlopen):
            llm.chat_json([{"role": "user", "content": "hi"}])
        self.assertEqual(captured["body"]["max_tokens"], 1234)


if __name__ == "__main__":
    unittest.main()
