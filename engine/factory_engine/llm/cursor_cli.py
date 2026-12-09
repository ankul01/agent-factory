"""Headless Cursor ``agent`` CLI adapter for plan and review stages."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
from typing import Literal

CursorCliMode = Literal["plan", "review"]


class CursorCliUnavailable(RuntimeError):
    """Raised when the ``agent`` binary is not on PATH."""


class CursorCliAuthError(RuntimeError):
    """Non-recoverable auth failure from the CLI (no YAML fallback)."""


class CursorCliFallbackError(RuntimeError):
    """CLI failure eligible for stage YAML fallback (rate limit, concurrency, transport)."""


_CONCURRENCY_HINTS = re.compile(
    r"rate.?limit|concurrency|too many requests|429|capacity",
    re.IGNORECASE,
)


def invoke_cursor_cli_plan_review(
    *,
    mode: CursorCliMode,
    prompt: str,
    model: str | None,
    timeout_sec: float,
) -> str:
    """Run ``agent --mode {plan|review}`` with an isolated ``CURSOR_CONFIG_DIR``."""
    agent_bin = shutil.which("agent")
    if not agent_bin:
        raise CursorCliUnavailable("agent binary not found on PATH")

    if len(prompt.encode("utf-8")) > 120_000:
        raise CursorCliFallbackError("Cursor CLI prompt exceeds argv byte limit")

    config_dir = tempfile.mkdtemp(prefix="af-cursor-")
    try:
        env = {**os.environ, "CURSOR_CONFIG_DIR": config_dir}
        cli_mode = "ask" if mode == "review" else mode
        # --trust bypasses the interactive workspace-trust prompt in headless CI;
        # --mode ask keeps PR reviews read-only and stdin=DEVNULL prevents hanging.
        cmd: list[str] = [
            agent_bin,
            "--mode",
            cli_mode,
            "--trust",
            "--output-format",
            "text",
        ]
        if model and model.strip():
            cmd.extend(["--model", model.strip()])
        cmd.extend(["-p", prompt])
        try:
            proc = subprocess.run(
                cmd,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                timeout=timeout_sec,
                env=env,
                check=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise CursorCliFallbackError("CLI subprocess timed out") from exc
        except OSError as exc:
            raise CursorCliFallbackError(
                f"Cursor CLI subprocess failed ({type(exc).__name__}, errno={exc.errno})"
            ) from exc

        if proc.returncode == 0:
            stdout = (proc.stdout or "").strip()
            if not stdout:
                raise CursorCliFallbackError("CLI returned empty stdout")
            return stdout

        combined = f"{proc.stderr or ''}\n{proc.stdout or ''}"
        if _auth_hint(combined):
            raise CursorCliAuthError("CLI auth failure")
        if _CONCURRENCY_HINTS.search(combined) or proc.returncode in (400, 429):
            raise CursorCliFallbackError(f"CLI exit {proc.returncode}")
        raise CursorCliFallbackError(f"CLI exit {proc.returncode}")
    finally:
        shutil.rmtree(config_dir, ignore_errors=True)


def _auth_hint(text: str) -> bool:
    lower = text.lower()
    return "401" in lower or "403" in lower or "unauthorized" in lower or "forbidden" in lower