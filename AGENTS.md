# magi-system の決まり

Slack に自分が「@MAGI 〜」と書くと、3 つのモデルが立場ごとに意見を出し、多数決で判定する。nidavellir（`ssh nida`）で常駐させる（nida は作者のサーバー。ほかの人が動かすときは、自分のサーバーに読み替える。使い方の返事にはサーバーの名前を出さず「（token の持ち主の表示名）のサーバー」と出す。`host_name` を書いたときだけ、その名前を出す）。

## 仕組み

- Slack のアプリを新しく足さない（使うワークスペースは、アプリの数が上限に達している）。ワークスペースの共用アプリ「MCP Connect」（[slack-mcp-oauth](https://github.com/YosukeIida/slack-mcp-oauth)）で受け取った自分の user token（`xoxp-`）を、nida の `~/.secrets/slack-user-token` に置いて使う。token をリポジトリやログに書かない。
- user token なのでイベントは届かない。`assistant.search.context` で MAGI を含む投稿を 20 秒ごとに探す（token のスコープが細かい形なので、`search.messages` は `missing_scope` になる）。検索が使えなければ、`magi.toml` の `watch_channels` の履歴を読む。
- 答えるのは、本文が `@MAGI` で始まる投稿。自分の投稿にはすべてのモデルで答える。ほかの人の投稿には、公開チャンネルのものだけに、ローカルのモデル（`[guests]`）で 1 つずつ答える。サブスクリプションの CLI をほかの人のために動かさない（規約で、アカウントをほかの人に使わせることが禁じられている）。返事は自分の名前で投稿されるので、MAGI 自身の投稿は `*` で始めて、呼び出しと区別する。
- モデルは、サブスクリプションでログインした CLI（`codex exec`・`agy -p`）と ollama で動かす。API キーは使わない。CLI は相談ごとに作る空の一時フォルダの中で、道具を使えない形で動かす（スレッドにほかの人の発言が混ざるため）。

## ファイル

- `magi.toml`: 使えるモデル（`[models]`）、既定の 3 人（`[[sages]]`）、Slack の設定。
- `souls/`: 立場（SOUL）。1 行目の見出しが、Slack に出る立場の名前になる。`MEL: 会計` のように、ファイル名で呼べる。
- `magi/request.py`: 投稿の読み取り。`magi/council.py`: 3 人への相談と多数決。`magi/runners.py`: モデルの呼び出し。`magi/daemon.py`: Slack の見回り。`magi/image.py`: 判定の画像（型はコードに書き、判定・モデル名・件名を差し込んで描く）。
- `systemd/magi.service`: nida のユーザーの systemd で動かすユニット。

## 作業のしかた

- 外部のライブラリは、判定の画像を描く Pillow だけ（`uv run --no-project --with pillow` で足す）。ほかは標準ライブラリで書く。
- テスト: `uv run --no-project --with pillow python -m unittest discover -s tests -t .`
- Slack を使わずに試す: `uv run --no-project --with pillow python -m magi ask '@MAGI [luna, gemini, gemma] 質問'`
- nida へ送る: `rsync -a --delete --exclude .git --exclude __pycache__ ./ nida:magi-system/` のあと `ssh nida systemctl --user restart magi`（ユニットを変えたら `cp systemd/magi.service ~/.config/systemd/user/` と `daemon-reload` も）
