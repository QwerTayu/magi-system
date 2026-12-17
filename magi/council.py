"""3 人の賢者に相談を渡し、意見と判定を集め、多数決を取る。"""

from __future__ import annotations

import logging
import re
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass

from . import runners
from .config import Config
from .request import Request, RequestError

SYSTEM_TEMPLATE = """\
あなたは MAGI システムを構成する 3 つの人格のひとつ、{name}・{number} です。
相談に対して、下の「立場」から意見を述べます。ほかの 2 人とは独立に判断します。

決まり:
- 日本語で、2〜3 文、150 字以内で答える（判定の行は数えない）。前置き・見出し・箇条書きは使わない。
- 立場から見て大事な点を 1 つに絞り、理由を具体的に書く。
- 最後の行には必ず「判定: 」に続けて、{verdict_rule}
  迷っても必ずどれか 1 つに決める。「保留」「慎重に」や、括弧での説明は書かない。
- 判定は、本文で述べた意見と食い違わないようにする。
- ファイルを読んだり、コマンドを打ったりしない。

立場:
{soul}
"""

RULE_YES_NO = (
    "「可決」か「否決」のどちらかだけを書く。"
    "この相談は賛否を問うもので、相談の案に賛成なら「可決」、反対なら「否決」。"
)
RULE_CHOICE = "選んだ選択肢の名前だけを、相談に書かれたとおりの言葉で書く（「A」など）。この相談は選択肢から選ぶもの。"

_CHOICE_WORDS = re.compile(r"どちら|どっち|どれ|どの|いずれ")


def is_choice(question: str) -> bool:
    """選択肢から選ぶ相談か。そうでなければ賛否の相談として扱う。"""
    return bool(_CHOICE_WORDS.search(question))


_INLINE_VERDICT = re.compile(r"[*_]*判定\s*[:：]\s*([^:：]+?)\s*[*_]*\s*$")
_VERDICT = re.compile(r"^\s*[*_]*\s*判定\s*[:：]\s*(.+?)\s*[*_]*\s*$")


@dataclass
class Opinion:
    sage: str
    number: int
    model: str
    soul_label: str
    text: str = ""  # 判定の行を除いた本文
    verdict: str | None = None
    error: str | None = None


@dataclass
class Result:
    question: str
    opinions: list[Opinion]
    decision: str | None  # 2 人以上がそろった判定。そろわなければ None
    votes: int
    choice: bool = False  # 選択肢から選ぶ相談か（False なら賛否の相談）


def resolve(cfg: Config, req: Request) -> list[tuple]:
    """各賢者の (SageSpec, ModelSpec, 見出し, SOUL 本文) を決める。"""
    names = req.models or [s.model for s in cfg.sages]
    unknown = [n for n in names if n not in cfg.models]
    if unknown:
        raise RequestError(
            f"知らないモデルです: {', '.join(unknown)}（使えるのは {', '.join(cfg.models)}）"
        )
    out = []
    for sage, model_name in zip(cfg.sages, names):
        label, body = cfg.soul_text(req.souls.get(sage.name, sage.soul))
        out.append((sage, cfg.models[model_name], label, body))
    return out


def split_verdict(answer: str) -> tuple[str, str | None]:
    """返事から最後の「判定: 〜」の行を取り出す。"""
    lines = answer.rstrip().splitlines()
    for i in range(len(lines) - 1, -1, -1):
        m = _VERDICT.match(lines[i])
        if m:
            body = "\n".join(lines[:i] + lines[i + 1:]).strip()
            return body, normalize(m.group(1))
    # 行を分けずに、最後の文の後ろへ続けて書くモデルもある（qwen3 など）
    if lines:
        m = _INLINE_VERDICT.search(lines[-1])
        if m:
            last = lines[-1][: m.start()].rstrip()
            body = "\n".join(lines[:-1] + ([last] if last else [])).strip()
            return body, normalize(m.group(1))
    return answer.strip(), None


_PARENS = re.compile(r"[（(][^）)]*[）)]")


def normalize(verdict: str) -> str:
    v = _PARENS.sub("", verdict).strip().strip("「」『』\"'*_。．.").strip()
    v = re.sub(r"\s+", "", v)  # 「2 泊」と「2泊」を同じ判定として数える
    # 「可決」「否決」の片方だけを含む言い回しは、それに読み替える（「否決とする」「賛成」など）
    has = {w for key, w in (("可決", "可決"), ("賛成", "可決"), ("否決", "否決"), ("反対", "否決")) if key in v}
    if len(has) == 1 and len(v) <= 12:
        return has.pop()
    return v


def majority(verdicts: list[str | None]) -> tuple[str | None, int]:
    counts = Counter(v for v in verdicts if v)
    if not counts:
        return None, 0
    top, n = counts.most_common(1)[0]
    return (top, n) if n >= 2 else (None, n)


def deliberate(cfg: Config, req: Request, context: str = "", on_opinion=None) -> Result:
    """3 人に相談する。on_opinion を渡すと、1 人の判定が出るたびに Opinion を渡して呼ぶ。"""
    plan = resolve(cfg, req)
    rule = RULE_CHOICE if is_choice(req.question) else RULE_YES_NO
    prompt = req.question if not context else f"これまでのスレッド:\n{context}\n\n相談:\n{req.question}"

    def ask(item) -> Opinion:
        sage, model, label, body = item
        op = Opinion(sage=sage.name, number=sage.number, model=model.name, soul_label=label)
        system = SYSTEM_TEMPLATE.format(
            name=sage.name, number=sage.number, soul=body, verdict_rule=rule
        )
        try:
            op.text, op.verdict = split_verdict(runners.run(model, system, prompt, cfg.ollama_url))
        except runners.RunError as e:
            op.error = str(e)
        return op

    with ThreadPoolExecutor(max_workers=3) as pool:
        futures = [pool.submit(ask, item) for item in plan]
        for f in as_completed(futures):
            if on_opinion:
                try:
                    on_opinion(f.result())
                except Exception:  # 知らせる側（画像の差し替えなど）の失敗で、相談を止めない
                    logging.getLogger("magi").exception("途中の知らせに失敗しました")
        opinions = [f.result() for f in futures]  # 並びは MELCHIOR・BALTHASAR・CASPER のまま
    decision, votes = majority([o.verdict for o in opinions])
    return Result(
        question=req.question, opinions=opinions, decision=decision, votes=votes,
        choice=is_choice(req.question),
    )


def format_opinion(op: Opinion) -> str:
    head = f"*{op.sage}・{op.number}*　{op.model}／{op.soul_label}"
    if op.error:
        return f"{head}\n（応答なし: {op.error}）"
    verdict = op.verdict or "（判定なし）"
    return f"{head}\n{op.text}\n*判定: {verdict}*"


def decision_headline(res: Result) -> str:
    if res.decision:
        return f"*MAGI 判定: {res.decision}*（{res.votes} 対 {3 - res.votes}）"
    return "*MAGI 判定: 不成立*（多数がそろいませんでした）"


def decision_blocks(res: Result) -> list[dict]:
    """判定のまとめを Slack の table ブロックにする。"""

    def cell(text: str) -> dict:
        return {"type": "raw_text", "text": text}

    rows = [[cell("賢者"), cell("モデル"), cell("立場"), cell("判定")]]
    for o in res.opinions:
        verdict = o.verdict or ("応答なし" if o.error else "判定なし")
        rows.append([cell(f"{o.sage}・{o.number}"), cell(o.model), cell(o.soul_label), cell(verdict)])
    return [
        {"type": "section", "text": {"type": "mrkdwn", "text": decision_headline(res)}},
        {"type": "table", "rows": rows},
    ]


def format_decision(res: Result) -> str:
    tally = "　".join(f"{o.sage}: {o.verdict or '—'}" for o in res.opinions)
    return f"{decision_headline(res)}\n{tally}"


_KIND_LABEL = {"codex": "Codex CLI", "agy": "Antigravity CLI", "ollama": "ローカル"}


REPO_URL = "https://github.com/QwerTayu/magi-system"


def usage(cfg: Config, guest: bool = False, owner: str = "持ち主") -> str:
    """「@MAGI --help」への返事。guest なら、ほかの人が使えるものだけを見せる。"""
    if guest:
        defaults = list(cfg.guests.models)
        names = list(cfg.guests.allowed)
    else:
        defaults = [s.model for s in cfg.sages]
        names = list(cfg.models)
    sages = "、".join(
        f"{s.name}: {m}／{cfg.soul_text(s.soul)[0]}" for s, m in zip(cfg.sages, defaults)
    )
    souls = "、".join(
        f"`{p.stem}`（{cfg.soul_text(p.stem)[0]}）" for p in sorted(cfg.souls_dir.glob("*.md"))
    )
    local = "・".join(f"`{m}`" for m in cfg.guests.allowed)
    where = f"{cfg.host_name} のローカル" if cfg.host_name else f"{owner}のサーバーのローカル"

    def kind(n: str) -> str:
        k = cfg.models[n].kind
        return where if k == "ollama" else _KIND_LABEL.get(k, k)

    lines = [
        "*MAGI の使い方*（`@MAGI --help` か `@MAGI -h` でこの説明）",
        f"• `@MAGI 質問`　既定の 3 人で答えます（{sages}）",
        "• `@MAGI [a, b, c] 質問`　その回だけモデルを替えます（MELCHIOR・BALTHASAR・CASPER の順）",
        "• 2 行目から `MEL: 会計` のように書くと、その回だけ立場を替えます（`MEL`・`BAL`・`CAS`）",
        "• 「どちら」「どれ」などを含む質問は選択肢で、それ以外は可決・否決で判定します",
        "• スレッドの中で呼ぶと、そのスレッドの前の投稿も読みます",
    ]
    if cfg.guests.enabled:
        lines += [
            f"• {owner}以外の人が使えるのは、{where}の {local} だけです（公開チャンネルだけ。"
            f"1 つずつ順に答え、同じ人は {cfg.guests.cooldown_seconds // 60} 分に 1 回まで）",
        ]
    lines += ["", "*使えるモデル*"]
    lines += [f"• `{n}`　{kind(n)}（{cfg.models[n].model}）" for n in names]
    lines += ["", "*使える立場*", souls + ("" if guest else "。決まった名前のほかに、文章でも書けます")]
    lines += ["", f"コード: {REPO_URL}"]
    return "\n".join(lines)
