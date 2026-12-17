"""Slack Web API を user token で呼ぶ、最小のクライアント。"""

from __future__ import annotations

import json
import time
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path


class SlackError(RuntimeError):
    def __init__(self, method: str, error: str):
        super().__init__(f"{method}: {error}")
        self.method = method
        self.error = error


class Slack:
    prefix = ""  # MAGI の投稿の頭に付ける文字（「:magi: 」など）

    def __init__(self, token_file: Path, prefix: str = ""):
        self.prefix = prefix
        self._token = token_file.read_text(encoding="utf-8").strip()
        if not self._token.startswith("xoxp-"):
            raise ValueError(f"{token_file} は xoxp- で始まる user token ではありません")
        self._names: dict[str, str] = {}

    def call(self, method: str, **params) -> dict:
        data = urllib.parse.urlencode(
            {k: v for k, v in params.items() if v is not None}
        ).encode()
        req = urllib.request.Request(
            f"https://slack.com/api/{method}",
            data=data,
            headers={"Authorization": f"Bearer {self._token}"},
        )
        for _ in range(3):
            try:
                with urllib.request.urlopen(req, timeout=30) as r:
                    body = json.load(r)
            except urllib.error.HTTPError as e:
                if e.code == 429:
                    time.sleep(int(e.headers.get("Retry-After", "5")))
                    continue
                raise
            if not body.get("ok"):
                raise SlackError(method, body.get("error", "unknown"))
            return body
        raise SlackError(method, "ratelimited")

    def me(self) -> str:
        return self.call("auth.test")["user_id"]

    def user_name(self, user_id: str) -> str:
        if user_id not in self._names:
            try:
                u = self.call("users.info", user=user_id)["user"]
                p = u.get("profile", {})
                self._names[user_id] = p.get("display_name") or p.get("real_name") or u.get("name", user_id)
            except SlackError:
                self._names[user_id] = user_id
        return self._names[user_id]

    def post(self, channel: str, thread_ts: str, text: str, blocks: list | None = None) -> str:
        """blocks を付けて投稿する。blocks が受け付けられなければ、text だけで投稿し直す。"""
        text = self.prefix + text
        if blocks:
            try:
                r = self.call(
                    "chat.postMessage", channel=channel, thread_ts=thread_ts,
                    text=text, blocks=json.dumps(blocks, ensure_ascii=False),
                )
                return r["ts"]
            except SlackError as e:
                if e.error not in ("invalid_blocks", "invalid_blocks_format"):
                    raise
        r = self.call("chat.postMessage", channel=channel, thread_ts=thread_ts, text=text)
        return r["ts"]

    def upload(self, channel: str, thread_ts: str, filename: str, data: bytes, comment: str) -> str:
        """ファイルをスレッドに投稿し、ファイルの ID を返す。"""
        comment = self.prefix + comment
        r = self.call("files.getUploadURLExternal", filename=filename, length=len(data))
        req = urllib.request.Request(r["upload_url"], data=data, method="POST")
        with urllib.request.urlopen(req, timeout=60) as resp:
            if resp.status != 200:
                raise SlackError("upload", f"HTTP {resp.status}")
        self.call(
            "files.completeUploadExternal",
            files=json.dumps([{"id": r["file_id"], "title": filename}]),
            channel_id=channel,
            thread_ts=thread_ts,
            initial_comment=comment,
        )
        return r["file_id"]

    def upload_hidden(self, filename: str, data: bytes) -> str:
        """チャンネルに出さずにアップロードし、ファイルの ID を返す。投稿の画像の部品から指して使う。"""
        r = self.call("files.getUploadURLExternal", filename=filename, length=len(data))
        req = urllib.request.Request(r["upload_url"], data=data, method="POST")
        with urllib.request.urlopen(req, timeout=60) as resp:
            if resp.status != 200:
                raise SlackError("upload", f"HTTP {resp.status}")
        self.call("files.completeUploadExternal", files=json.dumps([{"id": r["file_id"], "title": filename}]))
        return r["file_id"]

    def _image_blocks(self, text: str, file_id: str) -> str:
        return json.dumps([
            {"type": "section", "text": {"type": "mrkdwn", "text": text}},
            {"type": "image", "slack_file": {"id": file_id}, "alt_text": "MAGI"},
        ], ensure_ascii=False)

    def _retry_blocks(self, method: str, **params) -> dict:
        """アップロードした直後の画像は、処理が終わるまで invalid_blocks になるので、少し待って送り直す。"""
        for i in range(8):
            try:
                return self.call(method, **params)
            except SlackError as e:
                if e.error != "invalid_blocks" or i == 7:
                    raise
                time.sleep(2)
        raise AssertionError("ここには来ない")

    def post_image(self, channel: str, thread_ts: str, text: str, file_id: str) -> str:
        """画像を載せた投稿を出し、その ts を返す。"""
        text = self.prefix + text
        r = self._retry_blocks("chat.postMessage", channel=channel, thread_ts=thread_ts, text=text,
                               blocks=self._image_blocks(text, file_id))
        return r["ts"]

    def update_image(self, channel: str, ts: str, text: str, file_id: str) -> None:
        """画像を載せた投稿を、別の画像と文に書き替える。編集では新しい通知は出ない。"""
        text = self.prefix + text
        self._retry_blocks("chat.update", channel=channel, ts=ts, text=text,
                           blocks=self._image_blocks(text, file_id))

    def remove_file(self, file_id: str) -> None:
        """ファイルだけを消す（それを指していた投稿は消さない）。"""
        try:
            self.call("files.delete", file=file_id)
        except SlackError:
            pass

    def delete_file(self, file_id: str) -> None:
        """ファイルと、それを共有した投稿（添えた文ごと）を消す。"""
        try:
            shares = self.call("files.info", file=file_id)["file"].get("shares", {})
            for kind in ("public", "private"):
                for channel, posts in shares.get(kind, {}).items():
                    for p in posts:
                        self.call("chat.delete", channel=channel, ts=p["ts"])
        except SlackError:
            pass
        try:
            self.call("files.delete", file=file_id)
        except SlackError:
            pass

    def react(self, channel: str, ts: str, name: str) -> None:
        try:
            self.call("reactions.add", channel=channel, timestamp=ts, name=name)
        except SlackError as e:
            if e.error != "already_reacted":
                raise

    def unreact(self, channel: str, ts: str, name: str) -> None:
        try:
            self.call("reactions.remove", channel=channel, timestamp=ts, name=name)
        except SlackError:
            pass
