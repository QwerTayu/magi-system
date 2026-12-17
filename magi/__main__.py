"""使い方:
    python -m magi run                 Slack を見回って答え続ける
    python -m magi ask '@MAGI 〜'       Slack を使わずに 1 回だけ相談し、結果を出す
    python -m magi check               token と、投稿の探し方（検索か履歴か）を確かめる。投稿はしない
"""

from __future__ import annotations

import logging
import sys

from . import config, council, daemon
from .request import RequestError, parse
from .slack import Slack, SlackError


def main(argv: list[str]) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    if not argv:
        print(__doc__)
        return 2
    cfg = config.load()
    cmd = argv[0]

    if cmd == "run":
        daemon.run(cfg)
        return 0

    if cmd == "ask":
        text = " ".join(a for a in argv[1:] if a != "--guest")
        if not text.lstrip().startswith("@MAGI"):
            text = f"@MAGI {text}"
        try:
            req = parse(text)
            if req.help:
                print(council.usage(cfg, guest="--guest" in argv))
                return 0
            council.resolve(cfg, req)
        except RequestError as e:
            print(f"受け付けられません: {e}", file=sys.stderr)
            return 1
        res = council.deliberate(cfg, req)
        for op in res.opinions:
            print(council.format_opinion(op), end="\n\n")
        print(council.format_decision(res))
        return 0

    if cmd == "check":
        slack = Slack(cfg.token_file)
        me = slack.me()
        print(f"token は使えます（自分: {me}）")
        try:
            found = daemon.search_mine(slack, me)
            mine = [m for m in found if m.user == me]
            print(f"assistant.search.context が使えます（MAGI を含む投稿: {len(found)} 件、うち自分: {len(mine)} 件）")
        except SlackError as e:
            print(f"assistant.search.context は使えません（{e.error}）。watch_channels の履歴を読む形になります")
        return 0

    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
