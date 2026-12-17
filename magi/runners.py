"""モデルを 1 回動かして、返事の文章を得る。

CLI（codex・agy）は、相談ごとに作る空の一時フォルダの中で、道具を使えない形で動かす。
ollama はローカルの HTTP API を呼ぶ。
"""

from __future__ import annotations

import json
import subprocess
import tempfile
import threading
import urllib.request
from pathlib import Path

from .config import ModelSpec

# ローカルのモデルはメモリを食うので、同時に 1 つだけ動かす。
_ollama_lock = threading.Lock()


class RunError(RuntimeError):
    pass


def run(spec: ModelSpec, system: str, prompt: str, ollama_url: str) -> str:
    if spec.kind == "ollama":
        with _ollama_lock:
            return _ollama(spec, system, prompt, ollama_url)
    with tempfile.TemporaryDirectory(prefix="magi-") as tmp:
        if spec.kind == "codex":
            return _codex(spec, system, prompt, Path(tmp))
        if spec.kind == "agy":
            return _agy(spec, system, prompt, Path(tmp))
    raise RunError(f"知らない種類です: {spec.kind}")


def _exec(cmd: list[str], cwd: Path, timeout: int, stdin: str | None = None) -> str:
    try:
        p = subprocess.run(
            cmd, cwd=cwd, input=stdin, capture_output=True, text=True, timeout=timeout
        )
    except subprocess.TimeoutExpired as e:
        raise RunError(f"{timeout} 秒で終わりませんでした") from e
    except FileNotFoundError as e:
        raise RunError(f"{cmd[0]} が見つかりません") from e
    if p.returncode != 0:
        tail = (p.stderr or p.stdout).strip().splitlines()[-3:]
        raise RunError(f"{cmd[0]} が終了コード {p.returncode} で止まりました: {' / '.join(tail)}")
    return p.stdout


def _codex(spec: ModelSpec, system: str, prompt: str, cwd: Path) -> str:
    out = cwd / "last-message.txt"
    cmd = [
        "codex", "exec",
        "-m", spec.model,
        "-s", "read-only",
        "--skip-git-repo-check",
        "--ephemeral",
        "-C", str(cwd),
        "-o", str(out),
        "-",
    ]
    _exec(cmd, cwd, spec.timeout, stdin=f"{system}\n\n---\n\n{prompt}")
    if not out.is_file():
        raise RunError("codex が最後の返事を書きませんでした")
    return out.read_text(encoding="utf-8").strip()


def _agy(spec: ModelSpec, system: str, prompt: str, cwd: Path) -> str:
    cmd = [
        "agy", "-p", f"{system}\n\n---\n\n{prompt}",
        "--model", spec.model,
        "--sandbox",
        "--print-timeout", f"{spec.timeout}s",
    ]
    return _exec(cmd, cwd, spec.timeout + 15).strip()


def _ollama(spec: ModelSpec, system: str, prompt: str, base: str) -> str:
    body = {
        "model": spec.model,
        "stream": False,
        # gemma 4 などは、考える過程に出力の枠を使い切って本文が空になるので切る
        "think": spec.think,
        "keep_alive": "30m",
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": prompt},
        ],
        "options": {"num_predict": 700},
    }
    req = urllib.request.Request(
        f"{base}/api/chat",
        data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=spec.timeout) as r:
            data = json.load(r)
    except OSError as e:
        raise RunError(f"ollama に届きませんでした: {e}") from e
    text = data.get("message", {}).get("content", "")
    if not text:
        raise RunError("ollama の返事が空でした")
    return text.strip()
