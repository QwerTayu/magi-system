import unittest

from magi import image
from magi.council import Opinion, Result

SAGES = [("MELCHIOR", 1, "luna"), ("BALTHASAR", 2, "gemini"), ("CASPER", 3, "gemma")]


def op(name, n, verdict=None, error=None):
    return Opinion(name, n, "m", "立場", "本文", verdict, error)


def board(choice=False):
    return image.Board("209", "q", choice, SAGES)


class BoardTest(unittest.TestCase):
    def test_pending(self):
        panels, status, color = board().layout()
        self.assertEqual([p.color for p in panels], [image.PENDING] * 3)
        self.assertEqual((status, color), ("審議中", image.ORANGE))

    def test_partial_keeps_status_pending(self):
        b = board()
        b.add(op("CASPER", 3, "否決"))
        panels, status, _ = b.layout()
        self.assertEqual([p.color for p in panels], [image.PENDING, image.PENDING, image.REJECT])
        self.assertEqual(panels[2].verdict, "否決")
        self.assertEqual(status, "審議中")

    def test_final_yes_no(self):
        b = board()
        ops = [op("MELCHIOR", 1, "否決"), op("BALTHASAR", 2, "可決"), op("CASPER", 3, "可決")]
        for o in ops:
            b.add(o)
        panels, status, color = b.layout(Result("q", ops, "可決", 2))
        self.assertEqual([p.color for p in panels], [image.REJECT, image.APPROVE, image.APPROVE])
        self.assertEqual((status, color), ("可決", image.APPROVE))

    def test_choice_colors_do_not_change_midway(self):
        # 途中の画像と最後の画像で、同じ選択肢の色が変わらない
        b = board(choice=True)
        b.add(op("MELCHIOR", 1, "2泊"))
        first = b.layout()[0][0].color
        ops = [op("MELCHIOR", 1, "2泊"), op("BALTHASAR", 2, "1泊"), op("CASPER", 3, "1泊")]
        for o in ops[1:]:
            b.add(o)
        panels, status, color = b.layout(Result("q", ops, "1泊", 2, choice=True))
        self.assertEqual(panels[0].color, first)
        self.assertEqual(panels[1].color, image.CHOICE_COLORS[1])
        self.assertEqual((status, color), ("1泊", image.CHOICE_COLORS[1]))

    def test_silent_and_no_decision(self):
        b = board()
        ops = [op("MELCHIOR", 1, "可決"), op("BALTHASAR", 2, "否決"), op("CASPER", 3, error="落ちた")]
        for o in ops:
            b.add(o)
        panels, status, _ = b.layout(Result("q", ops, None, 1))
        self.assertEqual((panels[2].color, panels[2].verdict), (image.SILENT, "応答なし"))
        self.assertEqual(status, "不成立")


class RenderTest(unittest.TestCase):
    def test_png(self):
        b = image.Board("209", "合宿は 2 泊にするべきか？" * 5, False, SAGES)
        self.assertTrue(b.png().startswith(b"\x89PNG"))
        b.add(op("MELCHIOR", 1, "可決"))
        self.assertTrue(b.png(Result("q", [], "可決", 2)).startswith(b"\x89PNG"))

    def test_fit(self):
        f = image.mono(18)
        long = image.fit("SUBJECT : " + "合宿" * 50, f, image.INFO_WIDTH)
        self.assertTrue(long.endswith("…"))
        self.assertLessEqual(f.getlength(long), image.INFO_WIDTH)
        self.assertEqual(image.fit("短い", f, image.INFO_WIDTH), "短い")


if __name__ == "__main__":
    unittest.main()
