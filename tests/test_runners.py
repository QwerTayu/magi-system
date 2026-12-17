import io
import json
import unittest
from unittest import mock

from magi import runners
from magi.config import ModelSpec


class OllamaTest(unittest.TestCase):
    def call(self, spec, reply):
        sent = {}

        def fake_urlopen(req, timeout):
            sent.update(json.loads(req.data))
            return io.BytesIO(json.dumps(reply).encode())

        with mock.patch("urllib.request.urlopen", fake_urlopen):
            out = runners.run(spec, "system", "prompt", "http://x")
        return sent, out

    def test_thinking_is_off_by_default(self):
        # gemma 4 は考える過程に枠を使い切ると content が空になった（2026-12-17）
        sent, out = self.call(
            ModelSpec("gemma", "ollama", "gemma"), {"message": {"content": "本文\n判定: 否決"}}
        )
        self.assertIs(sent["think"], False)
        self.assertEqual(out, "本文\n判定: 否決")

    def test_thinking_can_be_turned_on(self):
        sent, _ = self.call(
            ModelSpec("q", "ollama", "q", think=True), {"message": {"content": "x"}}
        )
        self.assertIs(sent["think"], True)

    def test_empty_content_is_an_error(self):
        with self.assertRaises(runners.RunError):
            self.call(ModelSpec("gemma", "ollama", "gemma"), {"message": {"content": "", "thinking": "..."}})


if __name__ == "__main__":
    unittest.main()
