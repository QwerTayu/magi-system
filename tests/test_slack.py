import json
import unittest
from unittest import mock

from magi import council
from magi.slack import Slack, SlackError


class FakeSlack(Slack):
    def __init__(self, reject_blocks: bool):
        self.reject_blocks = reject_blocks
        self.calls = []

    def call(self, method, **params):
        self.calls.append(params)
        if "blocks" in params and self.reject_blocks:
            raise SlackError(method, "invalid_blocks")
        return {"ok": True, "ts": "1.0"}


class PostTest(unittest.TestCase):
    def test_blocks_sent_with_text(self):
        s = FakeSlack(reject_blocks=False)
        s.post("C1", "1.0", "文字", [{"type": "table", "rows": []}])
        self.assertEqual(len(s.calls), 1)
        self.assertEqual(s.calls[0]["text"], "文字")
        self.assertEqual(json.loads(s.calls[0]["blocks"])[0]["type"], "table")

    def test_falls_back_to_text_when_blocks_rejected(self):
        s = FakeSlack(reject_blocks=True)
        s.post("C1", "1.0", "文字", [{"type": "table", "rows": []}])
        self.assertEqual(len(s.calls), 2)
        self.assertNotIn("blocks", s.calls[1])
        self.assertEqual(s.calls[1]["text"], "文字")


class PrefixTest(unittest.TestCase):
    def test_prefix_on_posts_and_upload_comments(self):
        # MAGI の投稿は、頭にカスタム絵文字 :magi: を付ける（2026-12-17）
        s = FakeSlack(reject_blocks=False)
        s.prefix = ":magi: "
        s.post("C1", "1.0", "*MAGI*: 受け付けられません")
        self.assertEqual(s.calls[0]["text"], ":magi: *MAGI*: 受け付けられません")

    def test_prefixed_posts_are_not_triggers(self):
        from magi.request import is_trigger
        self.assertFalse(is_trigger(":magi: <@U1> *MAGI 判定: 可決*"))


class ImagePostTest(unittest.TestCase):
    def test_retries_while_image_is_processing(self):
        # アップロードした直後の画像を指すと invalid_blocks になった（2026-12-17）
        class S(Slack):
            def __init__(self):
                self.calls, self.prefix = [], ":magi: "

            def call(self, method, **params):
                self.calls.append(method)
                if len(self.calls) == 1:
                    raise SlackError(method, "invalid_blocks")
                return {"ok": True, "ts": "7.0"}

        s = S()
        with mock.patch("magi.slack.time.sleep"):
            self.assertEqual(s.post_image("C1", "1.0", "*MAGI*: 審議中", "F1"), "7.0")
        self.assertEqual(s.calls, ["chat.postMessage", "chat.postMessage"])

    def test_remove_file_does_not_delete_posts(self):
        calls = []

        class S(Slack):
            def __init__(self):
                pass

            def call(self, method, **params):
                calls.append(method)
                return {"ok": True}

        S().remove_file("F1")
        self.assertEqual(calls, ["files.delete"])  # 画像を指している投稿は消さない


class DeleteFileTest(unittest.TestCase):
    def test_deletes_share_posts_then_file(self):
        calls = []

        class S(Slack):
            def __init__(self):
                pass

            def call(self, method, **params):
                calls.append((method, params))
                if method == "files.info":
                    return {"file": {"shares": {"private": {"D1": [{"ts": "5.0"}]}}}}
                return {"ok": True}

        S().delete_file("F1")
        self.assertEqual([c[0] for c in calls], ["files.info", "chat.delete", "files.delete"])
        self.assertEqual(calls[1][1], {"channel": "D1", "ts": "5.0"})


class DecisionBlocksTest(unittest.TestCase):
    def test_table(self):
        ops = [
            council.Opinion("MELCHIOR", 1, "gemini", "科学者", "本文", "可決"),
            council.Opinion("BALTHASAR", 2, "gemma", "母", "本文", "否決"),
            council.Opinion("CASPER", 3, "luna", "女", error="落ちた"),
        ]
        res = council.Result("q", ops, None, 1)
        head, table = council.decision_blocks(res)
        self.assertIn("不成立", head["text"]["text"])
        rows = [[c["text"] for c in r] for r in table["rows"]]
        self.assertEqual(rows[0], ["賢者", "モデル", "立場", "判定"])
        self.assertEqual(rows[1], ["MELCHIOR・1", "gemini", "科学者", "可決"])
        self.assertEqual(rows[3], ["CASPER・3", "luna", "女", "応答なし"])


if __name__ == "__main__":
    unittest.main()
