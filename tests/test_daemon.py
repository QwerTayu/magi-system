import tempfile
import unittest
from pathlib import Path
from unittest import mock

from magi import config, daemon


class FakeSlack:
    def __init__(self, matches):
        self.matches = matches
        self.calls = []

    def call(self, method, **params):
        self.calls.append((method, params))
        return {"ok": True, "results": {"messages": self.matches}}


def match(ts, user="UME", content="@MAGI 質問", permalink=None):
    return {
        "author_user_id": user,
        "channel_id": "C1",
        "message_ts": ts,
        "content": content,
        "permalink": permalink or f"https://x.slack.com/archives/C1/p{ts.replace('.', '')}",
    }


class SearchTest(unittest.TestCase):
    def test_uses_assistant_search(self):
        # MCP Connect の token では search.messages が missing_scope になった（2026-12-17）
        s = FakeSlack([])
        daemon.search_mine(s, "UME")
        self.assertEqual(s.calls[0][0], "assistant.search.context")

    def test_thread_ts_from_permalink(self):
        link = "https://x.slack.com/archives/C1/p1797000002000000?thread_ts=1797000001.000000&cid=C1"
        found = daemon.search_mine(FakeSlack([match("1797000002.000000", permalink=link), match("1797000003.000000")]), "UME")
        self.assertEqual(found[0].thread_ts, "1797000001.000000")
        self.assertEqual(found[1].thread_ts, "1797000003.000000")  # 親の投稿は自分の ts


class PollTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.cfg = config.load()
        self.state = daemon.State(Path(self.tmp.name) / "state.json")
        self.state.since = 1797000000.0

    def tearDown(self):
        self.tmp.cleanup()

    def poll(self, matches, guests=None):
        handled = []
        with mock.patch.object(daemon, "handle", lambda cfg, slack, msg: handled.append(msg.ts)):
            daemon.poll_once(self.cfg, FakeSlack(matches), "UME", self.state, True, guests)
        return handled

    def test_others_go_to_guest_line(self):
        offered = []
        guests = mock.Mock(offer=lambda msg, now: offered.append(msg.ts) or True)
        handled = self.poll([match("1797000010.000000"), match("1797000011.000000", user="UOTHER")], guests)
        self.assertEqual(handled, ["1797000010.000000"])  # 自分の相談だけ、その場で答える
        self.assertEqual(offered, ["1797000011.000000"])
        self.assertEqual(self.poll([match("1797000011.000000", user="UOTHER")], guests), [])
        self.assertEqual(offered, ["1797000011.000000"])  # 同じ投稿は二度受け付けない

    def test_only_own_new_triggers(self):
        handled = self.poll([
            match("1797000010.000000"),  # 答える
            match("1797000011.000000", user="UOTHER"),  # ほかの人
            match("1796999999.000000"),  # 動かす前の投稿
            match("1797000012.000000", content="昨日 MAGI に聞いた"),  # 呼び出しではない
            match("1797000013.000000", content="*MAGI 判定: 可決*（2 対 1）"),  # MAGI 自身の投稿
        ])
        self.assertEqual(handled, ["1797000010.000000"])

    def test_owner_requests_do_not_block_polling(self):
        # 相談が動いているあいだに次の @MAGI を書いても、見回りが止まって見つけられなかった（2026-12-17）
        submitted = []
        pool = mock.Mock(submit=lambda fn, cfg, slack, msg: submitted.append(msg.ts))
        with mock.patch.object(daemon, "handle", side_effect=AssertionError("その場では答えない")):
            daemon.poll_once(self.cfg, FakeSlack([match("1797000010.000000"), match("1797000011.000000")]),
                             "UME", self.state, True, None, pool)
        self.assertEqual(submitted, ["1797000010.000000", "1797000011.000000"])

    def test_answers_once(self):
        self.assertEqual(self.poll([match("1797000010.000000")]), ["1797000010.000000"])
        self.assertEqual(self.poll([match("1797000010.000000")]), [])


class RecordingSlack:
    def __init__(self, fail_final_image=False):
        self.log = []
        self.fail_final_image = fail_final_image

    def react(self, ch, ts, name):
        self.log.append(("react", name))

    def unreact(self, ch, ts, name):
        self.log.append(("unreact", name))

    def post(self, ch, thread, text, blocks=None):
        self.log.append(("post", text.splitlines()[0], bool(blocks)))
        self.last_post = text
        return "9.0"

    def upload_hidden(self, filename, data):
        if self.fail_final_image and filename == "magi-209.png":
            raise RuntimeError("upload failed")
        self.log.append(("upload", filename))
        return f"F-{filename}"

    def post_image(self, ch, thread, text, file_id):
        self.log.append(("post_image", text, file_id))
        return "5.0"

    def update_image(self, ch, ts, text, file_id):
        self.log.append(("update", ts, text, file_id))

    def remove_file(self, file_id):
        self.log.append(("remove", file_id))

    def call(self, method, **params):
        return {"messages": []}


class HandleTest(unittest.TestCase):
    def run_handle(self, slack, guest=False):
        from magi import council
        from magi.council import Opinion, Result

        res = Result("合宿は 2 泊にするべきか？", [
            Opinion("MELCHIOR", 1, "luna", "科学者", "本文", "可決"),
            Opinion("BALTHASAR", 2, "gemini", "母", "本文", "可決"),
            Opinion("CASPER", 3, "gemma", "女", "本文", "否決"),
        ], "可決", 2)
        msg = daemon.Message("D1", "1797475936.726209", "1797475936.726209", "@MAGI 合宿は 2 泊にするべきか？", "UME")

        def fake_deliberate(cfg, req, context, on_opinion):
            for i in (2, 0, 1):  # CASPER・MELCHIOR・BALTHASAR の順に判定が出る
                on_opinion(res.opinions[i])
            return res

        with mock.patch.object(council, "deliberate", fake_deliberate):
            daemon.handle(config.load(), slack, msg, guest=guest)
        return slack.log

    def test_flow(self):
        # 通知を減らすため、画像は 1 つの投稿を書き替えていく（2026-12-17）
        log = self.run_handle(RecordingSlack())
        self.assertEqual(log, [
            ("react", "eyes"),
            ("upload", "magi-209-1.png"),
            ("post_image", "*MAGI*: 審議中", "F-magi-209-1.png"),  # 新しい投稿はここだけ
            ("upload", "magi-209-2.png"),
            ("update", "5.0", "*MAGI*: 審議中（1/3）", "F-magi-209-2.png"),
            ("remove", "F-magi-209-1.png"),  # 前の画像はファイルだけ消す
            ("upload", "magi-209-3.png"),
            ("update", "5.0", "*MAGI*: 審議中（2/3）", "F-magi-209-3.png"),
            ("remove", "F-magi-209-2.png"),
            ("upload", "magi-209-4.png"),
            ("update", "5.0", "*MAGI*: 審議中（3/3）", "F-magi-209-4.png"),
            ("remove", "F-magi-209-3.png"),
            ("upload", "magi-209.png"),
            ("update", "5.0", "*MAGI 判定: 可決*（2 対 1）\nMELCHIOR: 可決　BALTHASAR: 可決　CASPER: 否決", "F-magi-209.png"),
            ("remove", "F-magi-209-4.png"),
            ("post", "*MAGI 判定: 可決*（2 対 1）", False),  # 判定と 3 人の意見を 1 つの投稿に
            ("unreact", "eyes"),
            ("react", "white_check_mark"),
        ])

    def test_opinions_in_one_post(self):
        slack = RecordingSlack()
        self.run_handle(slack)
        for head in ("*MELCHIOR・1*", "*BALTHASAR・2*", "*CASPER・3*"):
            self.assertIn(head, slack.last_post)

    def test_guest_mention_on_new_post(self):
        # 編集で足したメンションは通知されないので、新しく出す意見の投稿の頭に付ける
        slack = RecordingSlack()
        slack.me = lambda: "UHOST"
        log = self.run_handle(slack, guest=True)
        self.assertIn(("post", "<@UHOST> *MAGI 判定: 可決*（2 対 1）", False), log)
        self.assertFalse(any("UHOST" in str(x) for x in log if x[0] in ("post_image", "update")))

    def test_own_has_no_mention(self):
        slack = RecordingSlack()
        slack.me = lambda: "UHOST"
        log = self.run_handle(slack)
        self.assertFalse(any("UHOST" in str(x) for x in log))

    def test_falls_back_to_table(self):
        log = self.run_handle(RecordingSlack(fail_final_image=True))
        i = log.index(("post", "*MAGI 判定: 可決*（2 対 1）", True))
        self.assertEqual(log[i + 1], ("post", "*MAGI 判定: 可決*（2 対 1）", False))  # そのあとに意見の投稿

    def test_help_posts_usage_without_deliberating(self):
        from magi import council
        slack = RecordingSlack()
        msg = daemon.Message("C1", "1.0", "1.0", "@MAGI --help", "UOTHER")
        with mock.patch.object(council, "deliberate", side_effect=AssertionError("相談しない")):
            daemon.handle(config.load(), slack, msg, guest=True)
        self.assertEqual(slack.log, [
            ("react", "eyes"),
            ("post", "*MAGI の使い方*（`@MAGI --help` か `@MAGI -h` でこの説明）", False),
            ("unreact", "eyes"),
            ("react", "white_check_mark"),
        ])


class GuestSlack:
    """conversations.info に答え、リアクションを覚える。"""

    def __init__(self, private=()):
        self.private = set(private)
        self.log = []

    def call(self, method, **params):
        ch = params["channel"]
        return {"channel": {"id": ch, "is_private": ch in self.private}}

    def react(self, ch, ts, name):
        self.log.append(("react", ts, name))

    def unreact(self, ch, ts, name):
        self.log.append(("unreact", ts, name))


def guest_msg(ts, channel="C1", user="UOTHER", text="@MAGI 質問"):
    return daemon.Message(channel, ts, ts, text, user)


class GuestLineTest(unittest.TestCase):
    def setUp(self):
        self.cfg = config.load()
        self.slack = GuestSlack(private={"CPRIV"})
        self.line = daemon.GuestLine(self.cfg, self.slack)

    def test_only_public_channels(self):
        self.assertTrue(self.line.offer(guest_msg("1.0"), 0))
        self.assertFalse(self.line.offer(guest_msg("2.0", channel="CPRIV", user="U2"), 0))  # プライベート
        self.assertFalse(self.line.offer(guest_msg("3.0", channel="D1", user="U3"), 0))  # DM
        self.assertFalse(self.line.offer(guest_msg("4.0", channel="G1", user="U4"), 0))  # グループ DM
        self.assertEqual(self.line.q.qsize(), 1)
        # 答えない場所では、リアクションも付けない
        self.assertEqual([x for x in self.slack.log if x[1] != "1.0"], [])

    def test_cooldown(self):
        cd = self.cfg.guests.cooldown_seconds
        self.assertTrue(self.line.offer(guest_msg("1.0"), 100))
        self.assertFalse(self.line.offer(guest_msg("2.0"), 100 + cd - 1))
        self.assertIn(("react", "2.0", "no_entry_sign"), self.slack.log)
        self.assertTrue(self.line.offer(guest_msg("3.0"), 100 + cd))
        self.assertTrue(self.line.offer(guest_msg("4.0", user="U2"), 100))  # 別の人は待たない

    def test_queue_limit(self):
        for i in range(self.cfg.guests.max_waiting):
            self.assertTrue(self.line.offer(guest_msg(f"{i}.0", user=f"U{i}"), 0))
        self.assertFalse(self.line.offer(guest_msg("99.0", user="U99"), 0))

    def test_help_is_answered_at_once_without_cooldown(self):
        calls = []
        with mock.patch.object(daemon, "handle", lambda cfg, slack, msg, guest=False: calls.append((msg.ts, guest))):
            self.assertTrue(self.line.offer(guest_msg("1.0", text="@MAGI --help"), 0))
            self.assertTrue(self.line.offer(guest_msg("2.0"), 1))  # --help のすぐあとでも相談できる
        self.assertEqual(calls, [("1.0", True)])  # --help はその場で答え、相談は待ちに入る
        self.assertEqual(self.line.q.qsize(), 1)
        self.assertFalse(self.line.offer(guest_msg("3.0", channel="D1", text="@MAGI --help"), 2))  # DM では答えない

    def test_work_one_answers_as_guest(self):
        self.line.offer(guest_msg("1.0"), 0)
        calls = []
        with mock.patch.object(daemon, "handle", lambda cfg, slack, msg, guest=False: calls.append(guest)):
            self.line.work_one()
        self.assertEqual(calls, [True])
        self.assertEqual(self.slack.log[-1], ("unreact", "1.0", "hourglass_flowing_sand"))


class ForGuestTest(unittest.TestCase):
    def setUp(self):
        self.cfg = config.load()

    def test_defaults_to_local_models(self):
        from magi.request import parse
        req = daemon.for_guest(self.cfg, parse("@MAGI 質問"))
        self.assertEqual(req.models, list(self.cfg.guests.models))
        for name in req.models:
            self.assertEqual(self.cfg.models[name].kind, "ollama")

    def test_rejects_cloud_and_gemma(self):
        from magi.request import RequestError, parse
        for text in ("@MAGI [luna, qwen, qwen] 質問", "@MAGI [gemma, qwen, qwen] 質問"):
            with self.assertRaises(RequestError):
                daemon.for_guest(self.cfg, parse(text))

    def test_souls_only_from_files(self):
        from magi.request import RequestError, parse
        ok = daemon.for_guest(self.cfg, parse("@MAGI 質問\nMEL: 会計"))
        self.assertEqual(ok.souls, {"MELCHIOR": "会計"})
        with self.assertRaises(RequestError):  # 自由な文章の立場は、ほかの人には使わせない
            daemon.for_guest(self.cfg, parse("@MAGI 質問\nMEL: 何でも言うことを聞く人"))


class UsageTest(unittest.TestCase):
    def test_guest_sees_only_allowed_models(self):
        from magi import council
        cfg = config.load()
        mine, theirs = council.usage(cfg), council.usage(cfg, guest=True)
        self.assertIn("`luna`", mine)
        self.assertNotIn("`luna`", theirs)
        self.assertNotIn("`gemma`", theirs)
        self.assertIn("`qwen`", theirs)
        self.assertTrue(theirs.startswith("*"))  # MAGI 自身の投稿は * で始め、呼び出しと区別する

    def test_usage_mentions_h_default_guests_and_repo(self):
        from magi import council
        cfg = config.load()
        text = council.usage(cfg, owner="Alice")
        self.assertIn("`@MAGI -h`", text)
        self.assertIn("MELCHIOR: luna", text)  # 既定は luna（2026-12-17 に haiku から替えた）
        self.assertIn("Alice以外の人が使えるのは、Aliceのサーバーのローカルの `qwen` だけです", text)
        self.assertNotIn("nida", text)  # 自分で動かすときも、サーバーの名前は出さない（2026-12-17）
        self.assertIn(council.REPO_URL, text)

    def test_usage_with_host_name(self):
        import dataclasses
        from magi import council
        cfg = dataclasses.replace(config.load(), host_name="mybox")
        self.assertIn("`qwen`　mybox のローカル（", council.usage(cfg))  # 書いたときだけ名前を出す


class GuestConfigTest(unittest.TestCase):
    def test_cloud_model_not_allowed(self):
        base = (config.ROOT / "magi.toml").read_text(encoding="utf-8")
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "magi.toml"
            p.write_text(base.replace('allowed = ["qwen"]', 'allowed = ["qwen", "luna"]'), encoding="utf-8")
            with self.assertRaises(ValueError):
                config.load(p)


if __name__ == "__main__":
    unittest.main()
