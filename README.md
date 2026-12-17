# MAGI

Slack に「@MAGI 〜」と書くと、3 つのモデル（MELCHIOR・BALTHASAR・CASPER）が、それぞれの立場から意見を述べ、多数決で判定します。ほかの人の呼び出しには、ローカルのモデルだけで答えます。

アニメ『新世紀エヴァンゲリオン』に出てくる MAGI システム（3 つの人格を持つコンピュータが多数決で決める仕組み）から着想を得た、非公式のファンメイドです。名前と判定の画面の雰囲気を借りていますが、原作の権利者とは関係ありません。

## Slack での書き方

```
@MAGI 学祭の企画は A と B のどちらがいい？
```
既定の 3 人（`magi.toml` の `[[sages]]`）で答えます。

```
@MAGI [sol, gemini, gemma] 学祭の企画は A と B のどちらがいい？
```
その回だけ、3 人のモデルを替えます（MELCHIOR・BALTHASAR・CASPER の順）。

```
@MAGI 学祭の企画は A と B のどちらがいい？
MEL: 会計
CAS: 新入生の立場で
```
その回だけ、立場を替えます。行の頭は `MEL:`・`BAL:`・`CAS:`（正式名の `MELCHIOR:` なども使えます）で、中身は `souls/` のファイル名（`会計`）か、文章で書きます。

スレッドの中で呼ぶと、そのスレッドの前の投稿（30 件まで）も読んで答えます。

`@MAGI --help` と書くと、使い方と使えるモデル・立場を返します（ほかの人には、その人が使えるものだけ）。

受け付けると、呼び出しの投稿に :eyes: が付き、スレッドに「審議中」の画像の投稿が出ます。1 人の判定が出るたびに、同じ投稿が、その人のパネルだけ色が付いた画像に書き替わります（右上の箱は「審議中」のまま）。3 人そろうと、同じ投稿が、右上の箱に判定が入った画像（可決は青、否決は赤、応答なしは灰色）に書き替わります。そのあとに、判定と 3 人の意見をまとめた投稿が出ます。新しい投稿はこの 2 つだけで、あとは編集なので、スレッドの通知は 2 回で済みます。最後に :eyes: が :white_check_mark: に変わります。投稿もリアクションも、user token なので自分の名前で出ます。

## ほかの人の呼び出し

ほかの人が `@MAGI` と書いたときは、公開チャンネル（そのスレッドを含む）の投稿にだけ、nida のローカルのモデルで答えます。DM・グループ DM・プライベートチャンネルでは答えません。

- モデルは `magi.toml` の `[guests]` で決めます（既定は qwen 3 人）。`[a, b, c]` で選べるのは `allowed` のモデルだけです。
- 立場の指定は `souls/` のファイル名（`MEL: 会計` など）だけを受け付けます。返事は自分の名前で出るためです。
- 1 つずつ順に答えます。待っているあいだは :hourglass_flowing_sand: が付きます。自分の相談は、ほかの人の相談を待たずに答えます。
- 同じ人は 3 分に 1 回までです。それより早い呼び出しと、待ちが 5 件を超えたときは :no_entry_sign: を付けて断ります。
- 判定の画像の FILE が `MAGI_LOCAL` になります。

## MAGI の投稿の目印

MAGI の投稿は、すべて本文の頭にカスタム絵文字 `:magi:` が付きます。スレッドの通知を受けている人は、本文が `:magi:` で始まる投稿を MAGI のものとして見分け、弾けます。

- 絵文字の画像は `assets/emoji-magi.png`（128×128）です。Slack の「絵文字を追加する」で、名前を `magi` にして追加してください。
- 絵文字の名前は `magi.toml` の `[slack] emoji` で替えられます。空にすると付けません。

## 使えるモデル

| 名前 | 中身 |
|---|---|
| luna | Codex（`gpt-6-luna`） |
| sol | Codex（`gpt-6.2-sol`） |
| gemini | Antigravity CLI（`gemini-4-hydrogen-low`） |
| gemma | nida の ollama（`gemma-4` 26b、abliterated 版） |
| qwen | nida の ollama（`qwen3` 30b-a3b） |
| glm | nida の ollama（`glm-4.7-flash`） |

## nida での動かし方

nida は作者のサーバーの名前です。自分で動かすときは、`nida` を自分のサーバーに読み替え、`magi.toml` の `host_name` は書いても書かなくても構いません（書いたときだけ、使い方の返事に出ます。書かなければ「（token の持ち主の表示名）のサーバー」と出ます）。返事の中の持ち主の名前は、置いた token の持ち主の Slack の表示名から読みます。

Slack のアプリを新しく足さず、ワークスペースの共用アプリ「MCP Connect」（[YosukeIida/slack-mcp-oauth](https://github.com/YosukeIida/slack-mcp-oauth)）で受け取った自分の user token（`xoxp-`）を使います。そのため、MAGI の投稿とリアクションは自分の名前で出ます。

1. token を保存する（`~/.secrets/slack-user-token` に、権限 600 で書かれる）: `ssh -t nida magi-system/scripts/save-token.sh`（`~/` を付けると Mac 側で展開されて見つからない）
2. 確かめる: `ssh nida 'cd magi-system && uv run --no-project --with pillow python -m magi check'`
3. 常駐させる:
   ```sh
   ssh nida 'mkdir -p ~/.config/systemd/user && cp ~/magi-system/systemd/magi.service ~/.config/systemd/user/ && systemctl --user daemon-reload && systemctl --user enable --now magi'
   ```
4. ログを見る: `ssh nida journalctl --user -u magi -f`

## 各サービスの規約についての判断

サブスクリプションでログインした CLI を、常駐のプログラムから呼んでよいかを、2026-12-17 に各社の規約で調べた結果です。作者の読みで、法的な助言ではありません。

| サービス | 判断 | 理由 |
|---|---|---|
| Antigravity CLI（`agy -p`） | 使う | 規約の第 6 条が、CLI を headless mode で使うことを許される使い方として挙げている。禁じられているのは、OAuth のトークンを取り出してほかのソフトで使うことと、権利を複数の人で分け合うこと |
| Codex CLI（`codex exec`） | 使う | 認証の説明に、ログインの資格は信頼できるスクリプトや定期実行のためのものとある。出力の権利は利用者に移る。禁じられているのは、アカウントをほかの人に使わせることと、出力を人が書いたと偽ること |
| Claude Code（`claude -p`） | 使わない | 消費者向けの規約が、bot や script による自動の利用を、API キーで使うときと、はっきり許したときを除いて禁じている。`-p` はスクリプト向けとして説明されているが、サブスクリプションでの利用を許すとはっきり書いたものが見つからなかった。**Claude は判断がつかないため、実装していない** |
| ローカルのモデル（ollama） | 使う | 自分のサーバーで動く |

- 3 社とも、アカウントをほかの人に使わせることを禁じている。そのため、ほかの人の呼び出しには、ローカルのモデルだけで答える。
- MAGI の返事には、立場の名前と判定の画像を付け、AI の出力だと分かるようにしている。
- 使う人は、それぞれ自分のログインで CLI を使う。認証の情報はリポジトリに入れない。

調べた資料（2026-12-17 に読んだもの）:
[Antigravity の規約](https://antigravity.google/terms) ・
[OpenAI の利用規約](https://openai.com/policies/row-terms-of-use/) ・
[Codex の認証](https://learn.chatgpt.com/docs/auth) ・
[Anthropic の消費者向け規約](https://www.anthropic.com/legal/consumer-terms) ・
[Claude Code の法務のページ](https://code.claude.com/docs/en/legal-and-compliance) ・
[Claude Code のヘッドレス](https://code.claude.com/docs/en/headless)
