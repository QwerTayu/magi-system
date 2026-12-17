import unittest
from unittest import mock

from magi import config, council, runners
from magi.request import Request, RequestError


class VerdictTest(unittest.TestCase):
    def test_split(self):
        body, v = council.split_verdict("理由その 1。理由その 2。\n\n判定: 可決")
        self.assertEqual(body, "理由その 1。理由その 2。")
        self.assertEqual(v, "可決")

    def test_split_decorated(self):
        self.assertEqual(council.split_verdict("本文\n**判定：「A」**")[1], "A")

    def test_normalize_explanations(self):
        # gemma が括弧で説明を付け、多数決が不成立になった（2026-12-17、Slack の DM で）
        gemma = "慎重な検討が必要（または「可決」か「否決」なら「否決」に近い検討）"
        self.assertEqual(council.normalize(gemma), "慎重な検討が必要")
        self.assertEqual(council.normalize("否決（ただし条件付き）"), "否決")
        self.assertEqual(council.normalize("否決とする"), "否決")
        self.assertEqual(council.normalize("A"), "A")

    def test_question_kind(self):
        # 「2 泊にするべきか？」に あるモデルが「2泊」と答え、多数決が不成立になった（2026-12-17）
        self.assertFalse(council.is_choice("サークルの合宿は 2 泊にするべきか？"))
        self.assertTrue(council.is_choice("学祭の企画は A と B のどちらがいい？"))
        self.assertTrue(council.is_choice("どの案がいい？"))

    def test_rule_in_system_prompt(self):
        seen = []
        cfg = config.load()
        with mock.patch.object(runners, "run", lambda spec, system, prompt, url: seen.append(system) or "x\n判定: 可決"):
            council.deliberate(cfg, Request("合宿は 2 泊にするべきか？"))
            council.deliberate(cfg, Request("A と B のどちらがいい？"))
        self.assertIn(council.RULE_YES_NO, seen[0])
        self.assertIn(council.RULE_CHOICE, seen[3])

    def test_normalize_spaces(self):
        # sol が「2 泊」、ほかが「2泊」と書いた（2026-12-17）
        self.assertEqual(council.normalize("2 泊"), council.normalize("2泊"))

    def test_normalize_yes_no_words(self):
        self.assertEqual(council.normalize("賛成"), "可決")
        self.assertEqual(council.normalize("反対です"), "否決")

    def test_split_inline(self):
        # qwen が最後の文の後ろに続けて書き、判定が読めなかった（2026-12-17）
        ans = "1泊で十分な成果が得られるなら、2泊は無駄なコスト増となる。データがあれば判断できる。判定: 否決"
        body, v = council.split_verdict(ans)
        self.assertEqual(v, "否決")
        self.assertEqual(body, "1泊で十分な成果が得られるなら、2泊は無駄なコスト増となる。データがあれば判断できる。")
        self.assertEqual(council.split_verdict("2泊は無理。\n1泊で十分。判定: 否決")[0], "2泊は無理。\n1泊で十分。")

    def test_split_missing(self):
        self.assertEqual(council.split_verdict("判定を書き忘れた返事"), ("判定を書き忘れた返事", None))

    def test_majority(self):
        self.assertEqual(council.majority(["可決", "否決", "可決"]), ("可決", 2))
        self.assertEqual(council.majority(["A", "B", "C"]), (None, 1))
        self.assertEqual(council.majority([None, None, "A"]), (None, 1))
        self.assertEqual(council.majority([None, None, None]), (None, 0))


class DeliberateTest(unittest.TestCase):
    def setUp(self):
        self.cfg = config.load()

    def test_resolve_defaults_and_overrides(self):
        plan = council.resolve(self.cfg, Request("q", ["sol", "sol", "luna"], {"CASPER": "会計", "MELCHIOR": "猫の立場で"}))
        self.assertEqual([m.name for _, m, _, _ in plan], ["sol", "sol", "luna"])
        self.assertEqual(plan[0][2], "猫の立場で")  # 文章はそのまま立場になる
        self.assertEqual(plan[1][2], "母")  # 既定の SOUL の見出し
        self.assertEqual(plan[2][2], "会計担当")  # souls/会計.md の見出し

    def test_unknown_model(self):
        with self.assertRaises(RequestError):
            council.resolve(self.cfg, Request("q", ["luna", "gpt-9", "gemma"]))

    def test_soul_ref_cannot_escape_dir(self):
        label, body = self.cfg.soul_text("../magi")
        self.assertEqual(body, "../magi")

    def test_deliberate_with_one_failure(self):
        answers = {
            "MELCHIOR": "根拠がある。\n判定: 可決",
            "BALTHASAR": "危ない。\n判定: 否決",
        }

        def fake_run(spec, system, prompt, url):
            for name, ans in answers.items():
                if name in system:
                    return ans
            raise runners.RunError("落ちた")

        with mock.patch.object(runners, "run", fake_run):
            res = council.deliberate(self.cfg, Request("やる？"))
        self.assertEqual([o.verdict for o in res.opinions], ["可決", "否決", None])
        self.assertEqual(res.opinions[2].error, "落ちた")
        self.assertIsNone(res.decision)
        self.assertIn("不成立", council.format_decision(res))
        self.assertIn("応答なし", council.format_opinion(res.opinions[2]))


if __name__ == "__main__":
    unittest.main()
