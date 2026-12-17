import json
import os
import unittest
from unittest import mock

from hackradar import llm


class _FakeResponse:
    def __init__(self, payload):
        self._data = json.dumps(payload).encode("utf-8")

    def read(self):
        return self._data

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


def _api_payload(content, usage=None):
    return {
        "model": "test-model",
        "choices": [{"message": {"content": content}}],
        "usage": usage
        or {"prompt_tokens": 10, "completion_tokens": 5, "cost": 0.00001},
    }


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
            os.environ, {"FIREWORKS_API_KEY": "test-key", "HACKRADAR_MODEL": "accounts/fireworks/models/test-pinned"}, clear=False
        ), mock.patch("urllib.request.urlopen", side_effect=fake_urlopen):
            os.environ.pop("HACKRADAR_MAX_TOKENS", None)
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
            {"FIREWORKS_API_KEY": "test-key", "HACKRADAR_MODEL": "accounts/fireworks/models/test-pinned", "HACKRADAR_MAX_TOKENS": "1234"},
            clear=False,
        ), mock.patch("urllib.request.urlopen", side_effect=fake_urlopen):
            llm.chat_json([{"role": "user", "content": "hi"}])
        self.assertEqual(captured["body"]["max_tokens"], 1234)


class LlmRetryTests(unittest.TestCase):
    """Invalid model JSON must be retried, usage always recorded, and
    repairable JSON salvaged instead of failing the whole report."""

    def _call(self, contents):
        """Run chat_json with the model returning the given contents in order."""
        responses = [_FakeResponse(_api_payload(content)) for content in contents]
        calls = []

        def fake_urlopen(request, timeout=None):
            calls.append(request)
            return responses[len(calls) - 1]

        with mock.patch.dict(
            os.environ, {"FIREWORKS_API_KEY": "test-key", "HACKRADAR_MODEL": "accounts/fireworks/models/test-pinned"}, clear=False
        ), mock.patch("urllib.request.urlopen", side_effect=fake_urlopen), mock.patch(
            "hackradar.llm.time.sleep"
        ) as sleep:
            usage_before = len(llm.USAGE)
            result = llm.chat_json([{"role": "user", "content": "hi"}])
        return result, len(calls), llm.USAGE[usage_before:], sleep

    def test_invalid_json_once_then_valid(self):
        # Mismatched brackets: not repairable, so the request is retried.
        result, calls, usage, sleep = self._call(
            ['{"name": "Dark Factory"]', '{"ok": true}']
        )
        self.assertEqual(result, {"ok": True})
        self.assertEqual(calls, 2)  # retried once
        self.assertEqual(len(usage), 2)  # usage recorded for both responses
        self.assertEqual(usage[0]["completion_tokens"], 5)
        sleep.assert_called_once()

    def test_repairable_truncated_json(self):
        content = (
            '{"name": "Dark Factory", "deadlines": ['
            '{"label": "Submissions close", "datetime_original": "Dec 21'
        )
        result, calls, usage, _ = self._call([content])
        self.assertEqual(calls, 1)  # repaired, no retry needed
        self.assertEqual(result["name"], "Dark Factory")
        self.assertEqual(result["deadlines"][0]["label"], "Submissions close")
        self.assertEqual(result["deadlines"][0]["datetime_original"], "Dec 21")
        self.assertEqual(len(usage), 1)

    def test_repairable_raw_newline_in_string(self):
        content = '{"name": "Dark\nFactory", "ok": true}'
        result, _, _, _ = self._call([content])
        self.assertEqual(result, {"name": "Dark\nFactory", "ok": True})

    def test_repairable_dangling_partial_key(self):
        # Truncated mid-key: the repair drops the incomplete "deadline" part.
        content = '{"name": "X", "deadline'
        result, _, _, _ = self._call([content])
        self.assertEqual(result, {"name": "X"})

    def test_all_attempts_invalid_raises_with_parse_error(self):
        responses = [
            _FakeResponse(_api_payload(c))
            for c in ('{"broken": ', '{"also broken', "[nope")
        ]
        calls = []

        def fake_urlopen(request, timeout=None):
            calls.append(request)
            return responses[len(calls) - 1]

        with mock.patch.dict(
            os.environ, {"FIREWORKS_API_KEY": "test-key", "HACKRADAR_MODEL": "accounts/fireworks/models/test-pinned"}, clear=False
        ), mock.patch("urllib.request.urlopen", side_effect=fake_urlopen), mock.patch(
            "hackradar.llm.time.sleep"
        ):
            with self.assertRaises(RuntimeError) as ctx:
                llm.chat_json([{"role": "user", "content": "hi"}])
        self.assertEqual(len(calls), 3)
        self.assertIn("invalid JSON", str(ctx.exception))
        self.assertIn("line", str(ctx.exception).lower())

    def test_all_attempts_invalid_usage_recorded(self):
        usage_before = len(llm.USAGE)
        responses = [
            _FakeResponse(_api_payload(c)) for c in ('{"broken": ', '{"also broken', "[nope")
        ]
        calls = []

        def fake_urlopen(request, timeout=None):
            calls.append(request)
            return responses[len(calls) - 1]

        with mock.patch.dict(
            os.environ, {"FIREWORKS_API_KEY": "test-key", "HACKRADAR_MODEL": "accounts/fireworks/models/test-pinned"}, clear=False
        ), mock.patch("urllib.request.urlopen", side_effect=fake_urlopen), mock.patch(
            "hackradar.llm.time.sleep"
        ):
            with self.assertRaises(RuntimeError):
                llm.chat_json([{"role": "user", "content": "hi"}])
        self.assertEqual(len(calls), 3)  # total attempts <= 3
        self.assertEqual(len(llm.USAGE) - usage_before, 3)  # cost of every response


if __name__ == "__main__":
    unittest.main()


class RouterPolicyTests(unittest.TestCase):
    def test_default_is_auto(self):
        from hackradar import llm
        self.assertEqual(llm.DEFAULT_MODEL, "auto")
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("HACKRADAR_MODEL", None)
            self.assertEqual(llm.resolve_model(), "auto")

    def test_other_routers_refused(self):
        from hackradar import llm
        for m in ("nexus", "firerouter", "firerouter/auto", "NEXUS"):
            with mock.patch.dict(os.environ, {"HACKRADAR_MODEL": m}):
                with self.assertRaises(RuntimeError):
                    llm.resolve_model()

    def test_pinned_model_accepted(self):
        from hackradar import llm
        with mock.patch.dict(os.environ, {"HACKRADAR_MODEL": "accounts/fireworks/models/deepseek-v4p1-flash"}):
            self.assertEqual(llm.resolve_model(), "accounts/fireworks/models/deepseek-v4p1-flash")


class _FakeResponse:
    def __init__(self, payload, headers=None):
        self._body = json.dumps(payload).encode("utf-8")
        self.headers = headers or {}

    def read(self):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def _answer(model, content='{"ok": true}', cost=0.01):
    return {"model": model, "choices": [{"message": {"content": content}}],
            "usage": {"prompt_tokens": 10, "completion_tokens": 5, "cost": cost}}


class KimiRejectionTests(unittest.TestCase):
    def setUp(self):
        llm.USAGE.clear()

    def _run(self, responses):
        calls = []

        def fake(request, timeout=None):
            calls.append(1)
            return _FakeResponse(*responses[len(calls) - 1])

        env = {"FIREWORKS_API_KEY": "test-key"}
        with mock.patch.dict(os.environ, env, clear=False), \
                mock.patch.object(llm.time, "sleep", lambda s: None), \
                mock.patch("urllib.request.urlopen", side_effect=fake):
            os.environ.pop("HACKRADAR_MODEL", None)
            try:
                return llm.chat_json([{"role": "user", "content": "hi"}]), calls
            except RuntimeError as exc:
                return exc, calls

    def test_kimi_rejected_then_other_model_used(self):
        result, calls = self._run([
            (_answer("kimi-k3p1-pro-ultrafast", '{"from": "kimi"}', 0.15),),
            (_answer("deepseek-v4p1-flash-1214-ultrafast"),),
        ])
        self.assertEqual(result, {"ok": True})
        self.assertEqual(len(calls), 2)
        self.assertEqual(llm.USAGE[0].get("rejected"), "served by Kimi")
        self.assertEqual(llm.USAGE[0]["cost"], 0.15)
        self.assertNotIn("rejected", llm.USAGE[1])

    def test_kimi_in_header_rejected(self):
        result, calls = self._run([
            (_answer("auto"), {"x-served-model": "Kimi-K3"}),
            (_answer("glm-5p3"),),
        ])
        self.assertEqual(result, {"ok": True})
        self.assertEqual(len(calls), 2)
        self.assertTrue(llm.USAGE[0].get("rejected"))

    def test_gives_up_after_three_retries(self):
        kimi = (_answer("kimi-k3p1-pro-ultrafast"),)
        result, calls = self._run([kimi] * 5)
        self.assertIsInstance(result, RuntimeError)
        self.assertEqual(len(calls), 4)  # first answer + 3 retries
        self.assertEqual(sum(1 for u in llm.USAGE if u.get("rejected")), 4)

    def test_report_lists_rejected_attempts(self):
        from hackradar import render
        usage = [{"model": "kimi-k3p1-pro-ultrafast", "prompt_tokens": 1, "completion_tokens": 1,
                  "cost": 0.15, "rejected": "served by Kimi"},
                 {"model": "glm-5p3", "prompt_tokens": 1, "completion_tokens": 1, "cost": 0.01}]
        md = render.to_markdown({}, [], {"usage": usage})
        self.assertIn("Rejected Kimi answers: 1", md)
        data = json.loads(render.to_json({}, [], {"usage": usage}))
        self.assertEqual(len(data["rejected_attempts"]), 1)
