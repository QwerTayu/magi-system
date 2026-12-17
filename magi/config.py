"""magi.toml と souls/ を読む。"""

from __future__ import annotations

import tomllib
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


@dataclass(frozen=True)
class ModelSpec:
    name: str  # Slack で指定する名前（luna など）
    kind: str  # codex / agy / ollama
    model: str  # CLI や ollama に渡すモデル名
    timeout: int = 180
    think: bool = False  # ollama だけ。考える過程を出させるか


@dataclass(frozen=True)
class SageSpec:
    name: str  # MELCHIOR など
    number: int
    model: str  # ModelSpec.name
    soul: str  # souls/ のファイル名（拡張子なし）


@dataclass(frozen=True)
class Guests:
    """自分以外の人の「@MAGI」への答え方。ローカルのモデルだけを使う。"""

    enabled: bool = False
    models: tuple[str, ...] = ("qwen", "qwen", "qwen")  # 既定の 3 人
    allowed: tuple[str, ...] = ("qwen",)  # [a, b, c] で選べるモデル（ollama のものだけ）
    cooldown_seconds: int = 180  # 同じ人が続けて呼べる間隔
    max_waiting: int = 5  # 待たせておく相談の数の上限


@dataclass(frozen=True)
class Config:
    models: dict[str, ModelSpec]
    sages: list[SageSpec]
    souls_dir: Path
    token_file: Path
    state_file: Path
    poll_seconds: int
    ollama_url: str
    context_messages: int
    watch_channels: list[str]
    guests: Guests = Guests()
    emoji: str = ""  # MAGI の投稿の頭に付ける絵文字の名前（コロンなし）。空なら付けない
    host_name: str = ""  # 使い方に出す、ローカルのモデルを動かすサーバーの名前

    def has_soul_file(self, ref: str) -> bool:
        return "/" not in ref and (self.souls_dir / f"{ref}.md").is_file()

    def soul_text(self, ref: str) -> tuple[str, str]:
        """立場の名前か文章から (見出し, 本文) を返す。souls/ にあればファイルを読む。"""
        if self.has_soul_file(ref):
            body = (self.souls_dir / f"{ref}.md").read_text(encoding="utf-8").strip()
            return soul_label(body, ref), body
        return ref, ref


def soul_label(body: str, fallback: str) -> str:
    """SOUL の 1 行目の見出し（# 科学者 など）を短い名前として使う。"""
    first = body.splitlines()[0] if body else ""
    return first.lstrip("#").strip() or fallback


def load(path: Path | None = None) -> Config:
    path = path or ROOT / "magi.toml"
    raw = tomllib.loads(path.read_text(encoding="utf-8"))

    models = {
        name: ModelSpec(
            name=name,
            kind=m["kind"],
            model=m["model"],
            timeout=m.get("timeout", 180),
            think=m.get("think", False),
        )
        for name, m in raw["models"].items()
    }
    sages = [
        SageSpec(name=s["name"], number=i + 1, model=s["model"], soul=s["soul"])
        for i, s in enumerate(raw["sages"])
    ]
    for s in sages:
        if s.model not in models:
            raise ValueError(f"{s.name} のモデル {s.model} が [models] にありません")

    g = raw.get("guests", {})
    guests = Guests(
        enabled=g.get("enabled", False),
        models=tuple(g.get("models", Guests.models)),
        allowed=tuple(g.get("allowed", Guests.allowed)),
        cooldown_seconds=g.get("cooldown_seconds", Guests.cooldown_seconds),
        max_waiting=g.get("max_waiting", Guests.max_waiting),
    )
    for name in set(guests.models) | set(guests.allowed):
        if name not in models:
            raise ValueError(f"[guests] のモデル {name} が [models] にありません")
        if models[name].kind != "ollama":
            raise ValueError(f"[guests] に使えるのは ollama のモデルだけです（{name} は {models[name].kind}）")
    if len(guests.models) != len(sages):
        raise ValueError(f"[guests] models は {len(sages)} つ書いてください")

    slack = raw.get("slack", {})
    return Config(
        models=models,
        sages=sages,
        souls_dir=ROOT / raw.get("souls_dir", "souls"),
        token_file=Path(slack.get("token_file", "~/.secrets/slack-user-token")).expanduser(),
        state_file=Path(slack.get("state_file", "~/.local/state/magi/state.json")).expanduser(),
        poll_seconds=slack.get("poll_seconds", 20),
        ollama_url=raw.get("ollama_url", "http://localhost:11434"),
        host_name=raw.get("host_name", ""),
        context_messages=slack.get("context_messages", 30),
        watch_channels=slack.get("watch_channels", []),
        emoji=slack.get("emoji", "").strip(":"),
        guests=guests,
    )
