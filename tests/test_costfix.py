import io
import json
import os
import unittest
from unittest import mock

from hackradar import llm


class FakeResp(io.BytesIO):
    def __init__(self, data):
        super().__init__(json.dumps(data).encode("utf-8"))
        self.headers = {}

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def reply(cost, model="accounts/fireworks/models/glm-4p6"):
    return {"model": model, "usage": {"prompt_tokens": 10, "completion_tokens": 5, "cost": cost},
            "choices": [{"message": {"content": '{"ok": true}'}}]}


class CostFixTests(unittest.TestCase):
    def setUp(self):
        llm.set_budget(None)
        llm.reset_spend()
        self.env = mock.patch.dict(os.environ, {"FIREWORKS_API_KEY": "test"}, clear=False)
        self.env.start()
        for k in ("HACKRADAR_MAX_TOKENS", "HACKRADAR_MAX_BUDGET", "HACKRADAR_MODEL"):
            os.environ.pop(k, None)

    def tearDown(self):
        self.env.stop()
        llm.set_budget(None)
        llm.reset_spend()

    def test_auto_output_cap_default(self):
        self.assertEqual(llm.max_tokens_for("auto"), 1500)
        self.assertEqual(llm.max_tokens_for("accounts/x/models/y"), llm.DEFAULT_MAX_TOKENS)

    def test_auto_cap_overridable(self):
        os.environ["HACKRADAR_MAX_TOKENS"] = "800"
        self.assertEqual(llm.max_tokens_for("auto"), 800)

    def test_payload_uses_cap(self):
        sent = []

        def fake(req, timeout=None):
            sent.append(json.loads(req.data))
            return FakeResp(reply(0.001))
        with mock.patch("urllib.request.urlopen", side_effect=fake), \
                mock.patch.object(llm, "resolve_model", return_value="auto"):
            self.assertEqual(llm.chat_json([{"role": "user", "content": "x"}]), {"ok": True})
        self.assertEqual(sent[0]["max_tokens"], 1500)

    def test_budget_stops_further_calls(self):
        llm.set_budget(0.05)
        calls = []

        def fake(req, timeout=None):
            calls.append(1)
            return FakeResp(reply(0.04))
        with mock.patch("urllib.request.urlopen", side_effect=fake):
            llm.chat_json([{"role": "user", "content": "a"}])
            llm.chat_json([{"role": "user", "content": "b"}])  # 0.08 now
            with self.assertRaises(llm.BudgetExceeded):
                llm.chat_json([{"role": "user", "content": "c"}])
        self.assertEqual(len(calls), 2)

    def test_budget_stops_kimi_retry_loop(self):
        os.environ["HACKRADAR_MAX_BUDGET"] = "0.01"
        calls = []

        def fake(req, timeout=None):
            calls.append(1)
            return FakeResp(reply(0.02, model="accounts/fireworks/models/kimi-k2"))
        with mock.patch("urllib.request.urlopen", side_effect=fake), mock.patch("time.sleep"):
            with self.assertRaises(llm.BudgetExceeded):
                llm.chat_json([{"role": "user", "content": "a"}])
        self.assertEqual(len(calls), 1)

    def test_cli_flag_sets_budget(self):
        from hackradar import cli
        with mock.patch.object(cli, "run_pipeline", return_value=None):
            cli.main(["http://example.com", "--max-budget", "0.5"])
        self.assertEqual(llm.BUDGET, 0.5)


if __name__ == "__main__":
    unittest.main()
