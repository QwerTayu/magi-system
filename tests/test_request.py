import unittest

from magi.request import RequestError, is_trigger, parse


class TriggerTest(unittest.TestCase):
    def test_starts_with_magi(self):
        self.assertTrue(is_trigger("@MAGI 明日の会議はやる？"))
        self.assertTrue(is_trigger("  @MAGI\n質問"))
        self.assertTrue(is_trigger("@MAGI[luna, sol, gemma] 質問"))

    def test_not_trigger(self):
        self.assertFalse(is_trigger("MAGI 質問"))  # @ のない書き方では呼ばない（2026-12-17 に @MAGI へ替えた）
        self.assertFalse(is_trigger("@MAGIC 質問"))  # 別の単語
        self.assertFalse(is_trigger("magi 質問"))  # 小文字は呼ばない
        self.assertFalse(is_trigger("昨日 MAGI に聞いた"))  # 文の途中
        self.assertFalse(is_trigger("*MAGI 判定: 可決*（2 対 1）"))  # MAGI 自身の判定の投稿

    def test_own_opinion_posts_are_not_triggers(self):
        self.assertFalse(is_trigger("*MELCHIOR・1*　luna／科学者\n本文"))
        self.assertFalse(is_trigger("*MAGI*: 受け付けられません。質問が空です"))


class ParseTest(unittest.TestCase):
    def test_question_only(self):
        r = parse("@MAGI 学祭の企画は A と B のどちらがいい？")
        self.assertEqual(r.question, "学祭の企画は A と B のどちらがいい？")
        self.assertIsNone(r.models)
        self.assertEqual(r.souls, {})

    def test_models(self):
        r = parse("@MAGI [Sol, gemini、gemma] 質問")
        self.assertEqual(r.models, ["sol", "gemini", "gemma"])
        self.assertEqual(r.question, "質問")

    def test_models_must_be_three(self):
        with self.assertRaises(RequestError):
            parse("@MAGI [sol, gemini] 質問")

    def test_souls(self):
        r = parse("@MAGI 質問の 1 行目\n2 行目\nmelchior: 会計\nCASPER：新入生の立場で")
        self.assertEqual(r.question, "質問の 1 行目\n2 行目")
        self.assertEqual(r.souls, {"MELCHIOR": "会計", "CASPER": "新入生の立場で"})

    def test_help(self):
        for t in ("@MAGI --help", "@MAGI -h", "@MAGI  help ", "@MAGI ヘルプ"):
            self.assertTrue(parse(t).help, t)
        self.assertFalse(parse("@MAGI --help の意味は？").help)  # 質問の中の --help は相談として扱う

    def test_short_names(self):
        r = parse("@MAGI 質問\nMEL: 会計\nCAS：新入生の立場で\nbal: 母")
        self.assertEqual(r.question, "質問")
        self.assertEqual(r.souls, {"MELCHIOR": "会計", "CASPER": "新入生の立場で", "BALTHASAR": "母"})

    def test_short_name_needs_colon(self):
        r = parse("@MAGI MELON を買うべきか？\nCASE: 1")
        self.assertEqual(r.souls, {})  # MEL・CAS で始まるだけの語は立場の指定にしない

    def test_slack_escapes(self):
        r = parse("@MAGI A &lt; B &amp;&amp; C &gt; D？")
        self.assertEqual(r.question, "A < B && C > D？")

    def test_empty_question(self):
        with self.assertRaises(RequestError):
            parse("@MAGI [luna, sol, gemma]\nCASPER: 会計")


if __name__ == "__main__":
    unittest.main()
