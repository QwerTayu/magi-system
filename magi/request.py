"""Slack の投稿から MAGI への相談を読み取る。

書き方:
    @MAGI <質問>
    @MAGI [sol, gemini, gemma] <質問>          その回だけ 3 人のモデルを替える
    @MAGI <質問>
    MEL: 会計担当の立場で                     その回だけ立場を替える（行ごと。MEL・BAL・CAS か正式名）
"""

from __future__ import annotations

import html
import re
from dataclasses import dataclass, field

SAGE_NAMES = ("MELCHIOR", "BALTHASAR", "CASPER")

_TRIGGER = re.compile(r"^\s*@MAGI(?=[\s\[]|$)")
_MODELS = re.compile(r"^\s*\[([^\]]*)\]")
_SOUL_LINE = re.compile(
    r"^\s*(MELCHIOR|BALTHASAR|CASPER|MEL|BAL|CAS)\s*[:：]\s*(.+?)\s*$", re.IGNORECASE
)
_HELP = {"--help", "-h", "help", "ヘルプ"}
_SHORT = {"MEL": "MELCHIOR", "BAL": "BALTHASAR", "CAS": "CASPER"}


@dataclass
class Request:
    question: str
    models: list[str] | None = None  # 3 人分。None なら既定
    souls: dict[str, str] = field(default_factory=dict)  # 賢者の名前 -> 立場の名前か文章
    help: bool = False  # 「@MAGI --help」。相談せず、使い方を返す


class RequestError(ValueError):
    """書き方の誤り。Slack に返して直してもらう。"""


def is_trigger(text: str) -> bool:
    return bool(_TRIGGER.match(slack_unescape(text)))


def slack_unescape(text: str) -> str:
    # Slack は & < > だけを実体参照にする。
    return html.unescape(text)


def parse(text: str) -> Request:
    text = slack_unescape(text)
    m = _TRIGGER.match(text)
    if not m:
        raise RequestError("@MAGI で始まっていません")
    rest = text[m.end():]
    if rest.strip().lower() in _HELP:
        return Request(question="", help=True)

    models = None
    mm = _MODELS.match(rest)
    if mm:
        models = [x.strip().lower() for x in re.split(r"[,、\s]+", mm.group(1)) if x.strip()]
        if len(models) != 3:
            raise RequestError(f"モデルは 3 つ指定してください（指定されたのは {len(models)} つ）")
        rest = rest[mm.end():]

    souls: dict[str, str] = {}
    question_lines = []
    for line in rest.splitlines():
        sm = _SOUL_LINE.match(line)
        if sm:
            name = sm.group(1).upper()
            souls[_SHORT.get(name, name)] = sm.group(2)
        else:
            question_lines.append(line)

    question = "\n".join(question_lines).strip()
    if not question:
        raise RequestError("質問が空です")
    return Request(question=question, models=models, souls=souls)
