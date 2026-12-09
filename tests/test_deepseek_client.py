"""Tests for ai_capability/deepseek_client.py.

No network: urlopen and the factory cost logger are mocked. No test ever
reads or prints a real key.

    python -m unittest tests.test_deepseek_client -v
"""

import json
import sys
import unittest
import urllib.error
from pathlib import Path
from unittest.mock import patch

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from ai_capability import deepseek_client as dc


class _FakeResponse:
    def __init__(self, payload):
        self._payload = payload

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self):
        return json.dumps(self._payload).encode("utf-8")


class TestDeepSeekClient(unittest.TestCase):
    def test_missing_key_raises_before_any_network_call(self):
        with patch.object(dc, "get_deepseek_key", return_value=None), \
             patch("urllib.request.urlopen") as urlopen:
            with self.assertRaises(RuntimeError):
                dc.deepseek_chat("sys", "user")
            urlopen.assert_not_called()

    def test_request_shape_and_returned_content(self):
        captured = {}

        def fake_urlopen(req, timeout=None):
            captured["url"] = req.full_url
            captured["headers"] = dict(req.header_items())
            captured["body"] = json.loads(req.data.decode("utf-8"))
            return _FakeResponse({
                "choices": [{"message": {"content": "ds answer"}}],
                "usage": {"prompt_tokens": 4, "completion_tokens": 2},
            })

        with patch.object(dc, "get_deepseek_key", return_value="sk-test"), \
             patch("urllib.request.urlopen", fake_urlopen), \
             patch("book_generator._log_ai_cost") as log_cost:
            out = dc.deepseek_chat("sys prompt", "user prompt", max_tokens=64)

        self.assertEqual(out, "ds answer")
        self.assertEqual(captured["url"], dc.DEEPSEEK_API_URL)
        self.assertEqual(captured["body"]["model"], dc.DEEPSEEK_MODEL)
        self.assertEqual(captured["body"]["max_tokens"], 64)
        self.assertEqual(captured["body"]["messages"], [
            {"role": "system", "content": "sys prompt"},
            {"role": "user", "content": "user prompt"},
        ])
        headers = {k.lower(): v for k, v in captured["headers"].items()}
        self.assertEqual(headers["authorization"], "Bearer sk-test")
        log_cost.assert_called_once()

    def test_http_401_is_not_retried(self):
        calls = {"n": 0}

        def fake_urlopen(req, timeout=None):
            calls["n"] += 1
            raise urllib.error.HTTPError(req.full_url, 401, "Unauthorized", {}, None)

        with patch.object(dc, "get_deepseek_key", return_value="sk-test"), \
             patch("urllib.request.urlopen", fake_urlopen), \
             patch("time.sleep") as sleep:
            with self.assertRaises(RuntimeError):
                dc.deepseek_chat("sys", "user", retries=3)
        self.assertEqual(calls["n"], 1)
        sleep.assert_not_called()

    def test_retries_transient_failures(self):
        calls = {"n": 0}

        def fake_urlopen(req, timeout=None):
            calls["n"] += 1
            if calls["n"] == 1:
                raise urllib.error.URLError("temporary")
            return _FakeResponse({"choices": [{"message": {"content": "ok"}}], "usage": {}})

        with patch.object(dc, "get_deepseek_key", return_value="sk-test"), \
             patch("urllib.request.urlopen", fake_urlopen), \
             patch("time.sleep") as sleep:
            out = dc.deepseek_chat("sys", "user", retries=3)
        self.assertEqual(out, "ok")
        self.assertEqual(calls["n"], 2)
        sleep.assert_called_once()


if __name__ == "__main__":
    unittest.main()
