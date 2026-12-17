#!/usr/bin/env bash
# MCP Connect で受け取った Slack の user token を、入力を画面に出さずに受け取って保存する。
# 使い方（Mac などから）: ssh -t nida magi-system/scripts/save-token.sh
# （~/ を付けると Mac 側のシェルが Mac のホームに展開してしまう）
set -euo pipefail

dest="${1:-$HOME/.secrets/slack-user-token}"
umask 077
mkdir -p "$(dirname "$dest")"

read -rsp "token を貼り付けて Enter（画面には出ません）: " token
echo
token="${token//[[:space:]]/}"

if [[ "$token" != xoxp-* ]]; then
  echo "xoxp- で始まっていません。保存せずに終わります。" >&2
  exit 1
fi

printf '%s' "$token" > "$dest"
chmod 600 "$dest"
unset token
echo "保存しました: $dest（$(wc -c < "$dest") 文字）"
