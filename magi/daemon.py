"""Slack を一定の間隔で見に行き、「@MAGI 〜」の投稿に答える。

自分の投稿には、すべてのモデルで、見つけたその場で答える。
ほかの人の投稿には、公開チャンネルのものだけに、ローカルのモデルで、1 つずつ順に答える。
"""

from __future__ import annotations

import json
import logging
import queue
import re
import threading
import time
from concurrent.futures import Executor, ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

from . import council, image
from .config import Config
from .request import Request, RequestError, is_trigger, parse
from .slack import Slack, SlackError

log = logging.getLogger("magi")

_THREAD_TS = re.compile(r"[?&]thread_ts=(\d+\.\d+)")


@dataclass
class Message:
    channel: str
    ts: str
    thread_ts: str  # スレッドの親の ts。親そのものなら ts と同じ
    text: str
    user: str

    @property
    def key(self) -> str:
        return f"{self.channel}:{self.ts}"


class State:
    """どこまで見たかと、答えた投稿を覚えておく。"""

    def __init__(self, path: Path):
        self.path = path
        if path.is_file():
            raw = json.loads(path.read_text())
        else:
            raw = {"since": time.time(), "done": []}  # 初めて動かした時より前の投稿には答えない
        self.since: float = raw["since"]
        self.done: list[str] = raw["done"]

    def mark(self, key: str) -> None:
        self.done = (self.done + [key])[-500:]
        self.save()

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"since": self.since, "done": self.done}))
        tmp.replace(self.path)


def search_mine(slack: Slack, me: str) -> list[Message]:
    """検索で、MAGI を含む投稿を新しい順に取る。自分の投稿かどうかは呼ぶ側で見る。

    MCP Connect の token は search:read.public などの細かいスコープなので、
    search.messages ではなく assistant.search.context を使う（2026-12-17 に確かめた）。
    """
    r = slack.call(
        "assistant.search.context",
        query="MAGI",
        content_types="messages",
        channel_types="public_channel,private_channel,mpim,im",
        sort="timestamp",
        sort_dir="desc",
        limit=20,
    )
    out = []
    for m in r.get("results", {}).get("messages", []):
        t = _THREAD_TS.search(m.get("permalink", ""))
        out.append(
            Message(
                channel=m["channel_id"],
                ts=m["message_ts"],
                thread_ts=t.group(1) if t else m["message_ts"],
                text=m.get("content", ""),
                user=m.get("author_user_id", ""),
            )
        )
    return out


def history_mine(slack: Slack, me: str, channels: list[str], since: float) -> list[Message]:
    """検索が使えないときの代わり。決めたチャンネルの履歴とスレッドを読む。"""
    out = []
    for ch in channels:
        r = slack.call("conversations.history", channel=ch, oldest=f"{since:.6f}", limit=100)
        for m in r.get("messages", []):
            out.append(Message(ch, m["ts"], m.get("thread_ts", m["ts"]), m.get("text", ""), m.get("user", "")))
            if m.get("reply_count") and float(m.get("latest_reply", 0)) > since:
                rr = slack.call("conversations.replies", channel=ch, ts=m["ts"], oldest=f"{since:.6f}", limit=200)
                for x in rr.get("messages", [])[1:]:
                    out.append(Message(ch, x["ts"], m["ts"], x.get("text", ""), x.get("user", "")))
    return out


def thread_context(slack: Slack, msg: Message, limit: int) -> str:
    if msg.thread_ts == msg.ts:
        return ""
    r = slack.call("conversations.replies", channel=msg.channel, ts=msg.thread_ts, limit=200)
    before = [m for m in r.get("messages", []) if float(m["ts"]) < float(msg.ts)][-limit:]
    return "\n".join(f"{slack.user_name(m.get('user', '?'))}: {m.get('text', '')}" for m in before)


def for_guest(cfg: Config, req: Request) -> Request:
    """ほかの人の相談を、ローカルのモデルと souls/ の立場だけに絞る。"""
    g = cfg.guests
    if req.models is None:
        req.models = list(g.models)
    elif any(m not in g.allowed for m in req.models):
        raise RequestError(f"ほかの人の相談で使えるモデルは {', '.join(g.allowed)} だけです")
    bad = [v for v in req.souls.values() if not cfg.has_soul_file(v)]
    if bad:
        names = ", ".join(sorted(p.stem for p in cfg.souls_dir.glob("*.md")))
        raise RequestError(f"ほかの人の相談では、立場は決まった名前（{names}）だけ使えます")
    return req


def handle(cfg: Config, slack: Slack, msg: Message, guest: bool = False) -> None:
    slack.react(msg.channel, msg.ts, "eyes")
    try:
        req = parse(msg.text)
        if req.help:
            slack.post(msg.channel, msg.thread_ts, council.usage(cfg, guest, _owner_name(slack)))
            slack.unreact(msg.channel, msg.ts, "eyes")
            slack.react(msg.channel, msg.ts, "white_check_mark")
            return
        if guest:
            req = for_guest(cfg, req)
        plan = council.resolve(cfg, req)  # モデル名の誤りを、考え始める前に返す
    except RequestError as e:
        slack.post(msg.channel, msg.thread_ts, f"*MAGI*: 受け付けられません。{e}")
        slack.unreact(msg.channel, msg.ts, "eyes")
        return

    code = case_code(msg.ts)
    sages = [(s.name, s.number, m.name) for s, m, _, _ in plan]
    board = image.Board(code, req.question, council.is_choice(req.question), sages, local=guest)
    panel = Panel(slack, msg, code)

    # 1. 審議中の画像を載せた投稿を 1 つ出す（通知はここで 1 回）
    panel.show(board.png(), "*MAGI*: 審議中")

    # 2. 1 人の判定が出るたびに、同じ投稿を書き替える（編集なので通知は出ない）
    def on_opinion(op):
        board.add(op)
        panel.show(board.png(), f"*MAGI*: 審議中（{len(board.done)}/3）")

    res = council.deliberate(cfg, req, thread_context(slack, msg, cfg.context_messages), on_opinion)

    # 3. 同じ投稿を、決議の箱に結果を入れた画像に書き替える。できなければ表で出す
    if not panel.show(board.png(res), council.format_decision(res), final=True):
        slack.post(msg.channel, msg.thread_ts, council.format_decision(res), council.decision_blocks(res))

    # 4. 判定の 1 行と 3 人の意見を、1 つの投稿にまとめる（通知は 2 回目）。
    #    ほかの人の相談では、ここでホストに知らせる（編集で足したメンションは通知されないため）
    head = council.decision_headline(res)
    if guest:
        head = f"{_host_mention(slack)}{head}"
    slack.post(msg.channel, msg.thread_ts, "\n\n".join([head] + [council.format_opinion(op) for op in res.opinions]))
    slack.unreact(msg.channel, msg.ts, "eyes")
    slack.react(msg.channel, msg.ts, "white_check_mark")


class Panel:
    """スレッドに出す判定の画像の投稿。1 つの投稿を、画像を替えながら書き替えていく。"""

    def __init__(self, slack: Slack, msg: Message, code: str):
        self.slack, self.msg, self.code = slack, msg, code
        self.ts: str | None = None
        self.file_id: str | None = None
        self.count = 0

    def show(self, png: bytes, text: str, final: bool = False) -> bool:
        self.count += 1
        name = f"magi-{self.code}.png" if final else f"magi-{self.code}-{self.count}.png"
        fid = None
        try:
            fid = self.slack.upload_hidden(name, png)
            if self.ts is None:
                self.ts = self.slack.post_image(self.msg.channel, self.msg.thread_ts, text, fid)
            else:
                self.slack.update_image(self.msg.channel, self.ts, text, fid)
        except Exception:
            log.exception("画像を出せませんでした: %s", name)
            if fid:
                self.slack.remove_file(fid)
            return False
        old, self.file_id = self.file_id, fid
        if old:
            self.slack.remove_file(old)  # 差し替える前の画像は、ファイルだけを消す
        return True


def case_code(ts: str) -> str:
    """画像の CODE に出す 3 桁の番号。投稿の時刻から作る。"""
    return f"{int(ts.replace('.', '')) % 1000:03d}"


def is_public(slack: Slack, channel: str, cache: dict[str, bool]) -> bool:
    """公開チャンネルなら True。DM・グループ DM・プライベートチャンネルは False。"""
    if channel not in cache:
        if channel[:1] in ("D", "G"):
            cache[channel] = False
        else:
            try:
                c = slack.call("conversations.info", channel=channel)["channel"]
                cache[channel] = not (c.get("is_im") or c.get("is_mpim") or c.get("is_private"))
            except SlackError:
                cache[channel] = False  # 分からないところでは答えない
    return cache[channel]


def _host_mention(slack: Slack) -> str:
    """ホスト（token の持ち主）あてのメンション。分からなければ空。"""
    try:
        return f"<@{slack.me()}> "
    except Exception:
        return ""


def _owner_name(slack: Slack) -> str:
    """使い方に出す持ち主の名前（Slack の表示名）。"""
    try:
        return slack.user_name(slack.me())
    except Exception:
        return "持ち主"


def _is_help(text: str) -> bool:
    try:
        return parse(text).help
    except RequestError:
        return False


class GuestLine:
    """ほかの人の相談の待ち行列。1 つずつ順に答える。"""

    def __init__(self, cfg: Config, slack: Slack):
        self.cfg, self.slack = cfg, slack
        self.q: queue.Queue[Message] = queue.Queue()
        self.last: dict[str, float] = {}  # 人 -> 最後に受け付けた時刻
        self.public: dict[str, bool] = {}

    def offer(self, msg: Message, now: float) -> bool:
        """受け付けたら True。断ったら、呼び出しの投稿にリアクションだけ付けて False。"""
        g = self.cfg.guests
        if not is_public(self.slack, msg.channel, self.public):
            return False  # DM などでは、何も返さない
        if _is_help(msg.text):  # 使い方は、回数に数えず、待ちにも並ばせずにその場で返す
            handle(self.cfg, self.slack, msg, guest=True)
            return True
        if now - self.last.get(msg.user, -1e9) < g.cooldown_seconds or self.q.qsize() >= g.max_waiting:
            self.slack.react(msg.channel, msg.ts, "no_entry_sign")
            return False
        self.last[msg.user] = now
        self.slack.react(msg.channel, msg.ts, "hourglass_flowing_sand")
        self.q.put(msg)
        return True

    def work_one(self) -> None:
        msg = self.q.get()
        try:
            self.slack.unreact(msg.channel, msg.ts, "hourglass_flowing_sand")
            handle(self.cfg, self.slack, msg, guest=True)
        except Exception:
            log.exception("答えられませんでした: %s", msg.key)

    def start(self) -> None:
        def loop():
            while True:
                self.work_one()

        threading.Thread(target=loop, name="guests", daemon=True).start()


def _handle_safe(cfg: Config, slack: Slack, msg: Message) -> None:
    try:
        handle(cfg, slack, msg)
    except Exception:
        log.exception("答えられませんでした: %s", msg.key)


def poll_once(cfg: Config, slack: Slack, me: str, state: State, use_search: bool,
              guests: GuestLine | None = None, owner_pool: Executor | None = None) -> bool:
    """1 回見に行く。検索が使えなくなったら False を返す。

    owner_pool を渡すと、自分の相談をそこで答え、見回りは止めない
    （相談が動いているあいだも、次の「@MAGI」を見つけられるようにする）。
    """
    try:
        found = search_mine(slack, me) if use_search else history_mine(slack, me, cfg.watch_channels, state.since)
    except SlackError as e:
        if use_search and e.error in ("missing_scope", "not_allowed_token_type", "not_authed"):
            log.warning("assistant.search.context が使えません（%s）。watch_channels の履歴を読みます", e.error)
            return False
        raise
    for msg in sorted(found, key=lambda m: float(m.ts)):
        if float(msg.ts) <= state.since or msg.key in state.done or not is_trigger(msg.text):
            continue
        if msg.user == me:
            log.info("相談を受けました: %s", msg.key)
            state.mark(msg.key)  # 途中で落ちても二重に答えないよう、先に覚える
            if owner_pool is not None:
                owner_pool.submit(_handle_safe, cfg, slack, msg)
            else:
                _handle_safe(cfg, slack, msg)
        elif guests is not None and msg.user:
            state.mark(msg.key)  # 断った投稿も、二度は見ない
            if guests.offer(msg, time.time()):
                log.info("ほかの人の相談を受けました: %s（%s）", msg.key, msg.user)
    return True


def run(cfg: Config) -> None:
    slack = Slack(cfg.token_file, prefix=f":{cfg.emoji}: " if cfg.emoji else "")
    me = slack.me()
    state = State(cfg.state_file)
    state.save()
    use_search = True
    guests = None
    if cfg.guests.enabled:
        guests = GuestLine(cfg, slack)
        guests.start()
    owner_pool = ThreadPoolExecutor(max_workers=3, thread_name_prefix="owner")  # 自分の相談は 3 つまで同時に
    log.info("動き始めました（自分: %s、%s 秒ごと、ほかの人: %s）", me, cfg.poll_seconds,
             "ローカルのモデルで答える" if guests else "答えない")
    while True:
        try:
            if not poll_once(cfg, slack, me, state, use_search, guests, owner_pool):
                use_search = False
                if not cfg.watch_channels:
                    log.error("watch_channels が空なので、見に行く先がありません")
        except Exception:
            log.exception("見に行けませんでした")
        time.sleep(cfg.poll_seconds)
