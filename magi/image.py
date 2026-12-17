"""MAGI の判定を、3 つの賢者のパネルを並べた画像にする（Pillow を使う）。

パネルの色は、賛否の相談なら 可決=青・否決=赤、選択の相談なら選んだ選択肢ごとの色、
応答がなければ灰色。審議中は全員を青灰色にする。
"""

from __future__ import annotations

import io
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

W, H = 1200, 660

ORANGE = (240, 120, 24)
LINE = (110, 190, 190)
BLACK = (0, 0, 0)
APPROVE = (26, 180, 232)
REJECT = (216, 25, 32)
PENDING = (58, 104, 144)
SILENT = (80, 80, 80)
CHOICE_COLORS = [APPROVE, (232, 162, 26), (150, 90, 210)]

FONT_DIRS = [Path("/usr/share/fonts/opentype/noto"), Path("/usr/share/fonts/truetype/dejavu")]


def _font(name: str, size: int, index: int = 0) -> ImageFont.FreeTypeFont:
    for d in FONT_DIRS:
        p = d / name
        if p.is_file():
            return ImageFont.truetype(str(p), size, index=index)
    return ImageFont.load_default(size)


def serif(size):
    return _font("NotoSerifCJK-Bold.ttc", size)


def sans(size):
    return _font("NotoSansCJK-Bold.ttc", size)


def mono(size):
    return _font("NotoSansCJK-Bold.ttc", size, index=5)  # Noto Sans Mono CJK JP（日本語も出せる等幅）


@dataclass
class Panel:
    name: str  # MELCHIOR など
    number: int
    model: str
    verdict: str | None  # 表示する判定。None なら出さない
    color: tuple


# 3 つのパネルの形（MELCHIOR・BALTHASAR・CASPER の順）
SHAPES = {
    "BALTHASAR": [(445, 110), (755, 110), (755, 330), (690, 400), (510, 400), (445, 330)],
    "CASPER": [(160, 360), (385, 360), (528, 455), (528, 565), (160, 565)],
    "MELCHIOR": [(672, 455), (815, 360), (1040, 360), (1040, 565), (672, 565)],
}
LABEL_AT = {"BALTHASAR": (600, 240), "CASPER": (330, 475), "MELCHIOR": (870, 475)}


def _panel(base: Image.Image, p: Panel) -> None:
    shape = SHAPES[p.name]
    layer = Image.new("RGB", base.size, BLACK)
    d = ImageDraw.Draw(layer)
    d.polygon(shape, fill=p.color)
    # 走査線
    darker = tuple(int(c * 0.82) for c in p.color)
    for y in range(0, H, 4):
        d.line([(0, y), (W, y)], fill=darker, width=1)
    mask = Image.new("L", base.size, 0)
    ImageDraw.Draw(mask).polygon(shape, fill=255)
    base.paste(layer, (0, 0), mask)

    d = ImageDraw.Draw(base)
    x, y = LABEL_AT[p.name]
    d.text((x, y), f"{p.name}-{p.number}", font=sans(36), fill=BLACK, anchor="mm")
    sub = p.model if p.verdict is None else f"{p.model}  /  {p.verdict}"
    d.text((x, y + 44), sub, font=sans(24), fill=BLACK, anchor="mm")


def _framed_title(d: ImageDraw.ImageDraw, text: str, x0: int, x1: int) -> None:
    for y in (112, 120, 196, 204):
        d.line([(x0, y), (x1, y)], fill=LINE, width=2)
    d.text(((x0 + x1) // 2, 158), text, font=serif(66), fill=ORANGE, anchor="mm")


def render(panels: list[Panel], status: str, status_color: tuple, info: list[str]) -> bytes:
    img = Image.new("RGB", (W, H), BLACK)
    for p in panels:
        _panel(img, p)

    # 文字は光って見えるよう、ぼかした層を下に重ねる
    glow = Image.new("RGB", (W, H), BLACK)
    for target in (glow, img):
        d = ImageDraw.Draw(target)
        _framed_title(d, "提訴", 160, 430)
        _framed_title(d, "決議", 770, 1040)
        d.text((160, 222), info[0], font=mono(28), fill=ORANGE)
        for i, line in enumerate(info[1:]):
            d.text((175, 262 + i * 24), fit(line, mono(18), INFO_WIDTH), font=mono(18), fill=ORANGE)
        d.text((600, 470), "MAGI", font=serif(34), fill=ORANGE, anchor="mm")
        # つなぎの線
        d.line([(478, 372), (448, 398)], fill=ORANGE, width=12)
        d.line([(722, 372), (752, 398)], fill=ORANGE, width=12)
        d.line([(528, 512), (672, 512)], fill=ORANGE, width=14)
        # 決議の箱
        d.rectangle([870, 262, 1040, 342], outline=status_color, width=2)
        d.rectangle([878, 270, 1032, 334], outline=status_color, width=2)
        size = 44 if len(status) <= 3 else max(22, int(44 * 3 / len(status)))
        d.text((955, 302), status, font=sans(size), fill=status_color, anchor="mm")
        if target is glow:
            glow = glow.filter(ImageFilter.GaussianBlur(6))
    out = Image.new("RGB", (W, H))
    out.paste(Image.eval(glow, lambda v: int(v * 0.9)))
    out = Image.composite(img, out, _nonblack(img))

    buf = io.BytesIO()
    out.save(buf, "PNG", optimize=True)
    return buf.getvalue()


def _nonblack(img: Image.Image) -> Image.Image:
    return img.convert("L").point(lambda v: 255 if v > 8 else 0)


INFO_WIDTH = 260  # 左の欄の小さい行の幅。これを超えると中央のパネルにかかる


def fit(text: str, font: ImageFont.FreeTypeFont, width: int) -> str:
    """幅に収まらなければ、末尾を「…」にして切る。"""
    text = " ".join(text.split())
    if font.getlength(text) <= width:
        return text
    while text and font.getlength(text + "…") > width:
        text = text[:-1]
    return text + "…"


# --- 判定の結果から、型に差し込む値を決める ---

def _info(code: str, question: str, choice: bool, local: bool = False) -> list[str]:
    return [
        f"CODE : {code}",
        f"FILE : {'MAGI_LOCAL' if local else 'MAGI_SYS'}",  # LOCAL はローカルのモデルだけで答えた相談
        f"MODE : {'CHOICE' if choice else 'YES / NO'}",
        f"SUBJECT : {question}",
    ]


class Board:
    """審議の盤。判定が 1 人ずつ届くたびに add し、そのときの画像を png で描く。

    選択の相談では、途中で色が変わらないよう、先に出た選択肢から順に色を当てる。
    """

    def __init__(self, code: str, question: str, choice: bool, sages: list[tuple[str, int, str]], local: bool = False):
        self.code, self.question, self.choice, self.local = code, question, choice, local
        self.sages = sages  # (名前, 番号, モデル名) を MELCHIOR・BALTHASAR・CASPER の順に
        self.done: dict = {}  # 名前 -> council.Opinion
        self.seen: list[str] = []  # 選択の相談で、出てきた判定の順

    def add(self, op) -> None:
        self.done[op.sage] = op
        if op.verdict and not op.error and op.verdict not in self.seen:
            self.seen.append(op.verdict)

    def color_of(self, verdict: str | None) -> tuple:
        if self.choice:
            if verdict in self.seen:
                return CHOICE_COLORS[min(self.seen.index(verdict), len(CHOICE_COLORS) - 1)]
            return SILENT
        return {"可決": APPROVE, "否決": REJECT}.get(verdict, SILENT)

    def layout(self, res=None) -> tuple[list[Panel], str, tuple]:
        """各パネルと決議の箱。res（council.Result）を渡すと、決議の箱に結果を出す。"""
        panels = []
        for name, number, model in self.sages:
            o = self.done.get(name)
            if o is None:
                panels.append(Panel(name, number, model, None, PENDING))
            elif o.error:
                panels.append(Panel(name, number, model, "応答なし", SILENT))
            else:
                panels.append(Panel(name, number, model, o.verdict or "判定なし", self.color_of(o.verdict)))
        if res is None:
            return panels, "審議中", ORANGE
        if res.decision:
            return panels, res.decision, self.color_of(res.decision)
        return panels, "不成立", ORANGE

    def png(self, res=None) -> bytes:
        panels, status, color = self.layout(res)
        return render(panels, status, color, _info(self.code, self.question, self.choice, self.local))
