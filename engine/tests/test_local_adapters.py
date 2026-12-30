"""Offline tests for Ollama plan/review routes and custom_cli local coders."""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path
from unittest.mock import patch

import httpx
import pytest
import respx

from factory_engine.coders import git_ops
from factory_engine.coders.base import CoderError, CoderFallbackError
from factory_engine.coders.custom_cli import CustomCliCoder
from factory_engine.config import StageRouteConfig, load_config
from factory_engine.llm.client import LLMClient, LLMError
from factory_engine.llm.models import LLMProfilesConfig, ProfileRoutes, RouteConfig
from factory_engine.llm.stage_orchestrator import run_configured_llm_stage
from factory_engine.stage_routing import expand_llm_stage_chain, llm_provider_to_route


def _planner_llm_client() -> LLMClient:
    route = RouteConfig(
        name="gemini-planner",
        adapter="gemini",
        base_url="https://generativelanguage.googleapis.com/v1beta",
        model="gemini-4-hydrogen",
        api_key_env="GEMINI_API_KEY",
        retries=0,
    )
    cfg = LLMProfilesConfig(
        global_timeout_sec=60.0,
        profiles={"planner": ProfileRoutes(routes=[route])},
    )
    return LLMClient(config=cfg)


def _clear_key_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for key in (
        "GEMINI_API_KEY",
        "GROQ_API_KEY",
        "NVIDIA_API_KEY",
        "OPENAI_API_KEY",
        "OPENROUTER_API_KEY",
        "OPENAI_COMPATIBLE_API_KEY",
        "OLLAMA_BASE_URL",
    ):
        monkeypatch.delenv(key, raising=False)


@respx.mock
def test_plan_ollama_llama33_no_auth_header(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _clear_key_env(monkeypatch)
    (tmp_path / ".agent-factory.yml").write_text(
        """
stages:
  plan:
    provider: ollama
    model: llama3.3
""".lstrip(),
        encoding="utf-8",
    )
    route = respx.post("http://localhost:11434/v1/chat/completions").mock(
        return_value=httpx.Response(
            200,
            json={"choices": [{"message": {"content": "planned"}}]},
        )
    )
    outcome = run_configured_llm_stage(
        config=load_config(tmp_path),
        stage="plan",
        llm=_planner_llm_client(),
        system_prompt="sys",
        user_prompt="user",
        telemetry_stage_name="planner",
    )
    assert outcome is not None
    assert outcome.text == "planned"
    assert route.call_count == 1
    body = json.loads(route.calls[0].request.content)
    assert body["model"] == "llama3.3"
    assert "Authorization" not in route.calls[0].request.headers


@respx.mock
def test_review_ollama_llama33_no_auth_header(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _clear_key_env(monkeypatch)
    (tmp_path / ".agent-factory.yml").write_text(
        """
stages:
  review:
    provider: ollama
    model: llama3.3
""".lstrip(),
        encoding="utf-8",
    )
    route = respx.post("http://localhost:11434/v1/chat/completions").mock(
        return_value=httpx.Response(
            200,
            json={"choices": [{"message": {"content": "reviewed"}}]},
        )
    )
    outcome = run_configured_llm_stage(
        config=load_config(tmp_path),
        stage="review",
        llm=_planner_llm_client(),
        system_prompt="sys",
        user_prompt="diff",
        telemetry_stage_name="pr_review",
    )
    assert outcome is not None
    assert outcome.text == "reviewed"
    body = json.loads(route.calls[0].request.content)
    assert body["model"] == "llama3.3"
    assert "Authorization" not in route.calls[0].request.headers


def test_ollama_default_route_fields(monkeypatch: pytest.MonkeyPatch) -> None:
    _clear_key_env(monkeypatch)
    route = llm_provider_to_route("ollama", None)
    assert route is not None
    assert route.model == "qwen2.5-coder:14b"
    assert route.adapter == "openai_compat"
    assert route.api_key_optional is True
    assert route.timeout_sec == 180.0
    assert route.retries == 0


def test_ollama_stage_timeout_override() -> None:
    chain = expand_llm_stage_chain(
        StageRouteConfig(provider="ollama", timeout_sec=90),
        profile_label="planner",
    )
    assert len(chain) == 1
    assert chain[0].http_route is not None
    assert chain[0].http_route.timeout_sec == 90.0


@pytest.mark.parametrize("base_env", ["", "   "])
def test_ollama_default_base_url_when_env_blank(
    monkeypatch: pytest.MonkeyPatch,
    base_env: str,
) -> None:
    monkeypatch.setenv("OLLAMA_BASE_URL", base_env)
    route = llm_provider_to_route("ollama", None)
    assert route is not None
    assert route.base_url == "http://localhost:11434/v1"


@respx.mock
def test_ollama_custom_base_url_strips_trailing_slash(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("OLLAMA_BASE_URL", "http://127.0.0.1:11434/v1/")
    route = llm_provider_to_route("ollama", "llama3.3")
    assert route is not None
    respx.post("http://127.0.0.1:11434/v1/chat/completions").mock(
        return_value=httpx.Response(
            200,
            json={"choices": [{"message": {"content": "ok"}}]},
        )
    )
    client = LLMClient(
        config=LLMProfilesConfig(
            global_timeout_sec=60.0,
            profiles={"default": ProfileRoutes(routes=[route])},
        )
    )
    resp = client.generate_from_routes(
        [route], profile_label="default", system_prompt="", user_prompt="hi"
    )
    assert resp.text == "ok"


def test_ollama_non_http_base_url_returns_none(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OLLAMA_BASE_URL", "file:///tmp/x")
    assert llm_provider_to_route("ollama", None) is None


def test_load_config_accepts_ollama_plan_and_review(tmp_path: Path) -> None:
    (tmp_path / ".agent-factory.yml").write_text(
        """
stages:
  plan:
    provider: ollama
    fallback:
      - provider: gemini
  review:
    provider: ollama
""".lstrip(),
        encoding="utf-8",
    )
    cfg = load_config(tmp_path)
    assert cfg.stages is not None
    assert cfg.stages.plan is not None
    assert cfg.stages.review is not None


def test_load_config_rejects_ollama_on_code_and_fix(tmp_path: Path) -> None:
    (tmp_path / ".agent-factory.yml").write_text(
        "stages:\n  code:\n    provider: ollama\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="Invalid coder provider"):
        load_config(tmp_path)
    (tmp_path / ".agent-factory.yml").write_text(
        "stages:\n  fix:\n    provider: ollama\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="Invalid coder provider"):
        load_config(tmp_path)


def test_load_config_rejects_custom_cli_on_plan(tmp_path: Path) -> None:
    (tmp_path / ".agent-factory.yml").write_text(
        "stages:\n  plan:\n    provider: custom_cli\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="Invalid LLM provider"):
        load_config(tmp_path)


@respx.mock
def test_cloud_route_skips_when_key_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    route = RouteConfig(
        name="stage-gemini",
        adapter="gemini",
        base_url="https://generativelanguage.googleapis.com/v1beta",
        model="gemini-4-hydrogen",
        api_key_env="GEMINI_API_KEY",
        retries=0,
    )
    gemini_mock = respx.post(
        "https://generativelanguage.googleapis.com/v1beta/models/gemini-4-hydrogen:generateContent"
    ).mock(return_value=httpx.Response(200, json={}))
    client = LLMClient(
        config=LLMProfilesConfig(
            global_timeout_sec=60.0,
            profiles={"default": ProfileRoutes(routes=[route])},
        )
    )
    with pytest.raises(LLMError, match="GEMINI_API_KEY not configured"):
        client.generate_from_routes(
            [route], profile_label="default", system_prompt="", user_prompt="hi"
        )
    assert gemini_mock.call_count == 0


@respx.mock
def test_api_key_optional_route_succeeds_without_env(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _clear_key_env(monkeypatch)
    route = RouteConfig(
        name="stage-ollama",
        adapter="openai_compat",
        base_url="http://localhost:11434/v1",
        model="llama3.3",
        api_key_env="",
        api_key_optional=True,
        retries=0,
    )
    respx.post("http://localhost:11434/v1/chat/completions").mock(
        return_value=httpx.Response(
            200,
            json={"choices": [{"message": {"content": "keyless"}}]},
        )
    )
    client = LLMClient(
        config=LLMProfilesConfig(
            global_timeout_sec=60.0,
            profiles={"default": ProfileRoutes(routes=[route])},
        )
    )
    resp = client.generate_from_routes(
        [route], profile_label="default", system_prompt="", user_prompt="hi"
    )
    assert resp.text == "keyless"


@respx.mock
def test_ollama_401_aborts_stage_chain(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _clear_key_env(monkeypatch)
    monkeypatch.setenv("GEMINI_API_KEY", "gem-key")
    (tmp_path / ".agent-factory.yml").write_text(
        """
stages:
  plan:
    provider: ollama
    model: llama3.3
    fallback:
      - provider: gemini
""".lstrip(),
        encoding="utf-8",
    )
    ollama = respx.post("http://localhost:11434/v1/chat/completions").mock(
        return_value=httpx.Response(401, text="unauthorized")
    )
    gemini = respx.post(
        "https://generativelanguage.googleapis.com/v1beta/models/gemini-4-hydrogen:generateContent"
    ).mock(
        return_value=httpx.Response(
            200,
            json={"candidates": [{"content": {"parts": [{"text": "no"}]}}]},
        )
    )
    llm = _planner_llm_client()
    with pytest.raises(LLMError):
        run_configured_llm_stage(
            config=load_config(tmp_path),
            stage="plan",
            llm=llm,
            system_prompt="sys",
            user_prompt="user",
            telemetry_stage_name="planner",
        )
    assert ollama.call_count == 1
    assert gemini.call_count == 0
    assert any(a.error_type == "HTTP401" for a in llm._last_attempts)


@respx.mock
def test_ollama_403_aborts_stage_chain(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _clear_key_env(monkeypatch)
    monkeypatch.setenv("GEMINI_API_KEY", "gem-key")
    (tmp_path / ".agent-factory.yml").write_text(
        """
stages:
  plan:
    provider: ollama
    model: llama3.3
    fallback:
      - provider: gemini
""".lstrip(),
        encoding="utf-8",
    )
    ollama = respx.post("http://localhost:11434/v1/chat/completions").mock(
        return_value=httpx.Response(403, text="forbidden")
    )
    gemini = respx.post(
        "https://generativelanguage.googleapis.com/v1beta/models/gemini-4-hydrogen:generateContent"
    ).mock(
        return_value=httpx.Response(
            200,
            json={"candidates": [{"content": {"parts": [{"text": "no"}]}}]},
        )
    )
    llm = _planner_llm_client()
    with pytest.raises(LLMError):
        run_configured_llm_stage(
            config=load_config(tmp_path),
            stage="plan",
            llm=llm,
            system_prompt="sys",
            user_prompt="user",
            telemetry_stage_name="planner",
        )
    assert ollama.call_count == 1
    assert gemini.call_count == 0
    assert any(a.error_type == "HTTP403" for a in llm._last_attempts)


@respx.mock
def test_ollama_file_base_url_skips_http_and_falls_back_at_stage(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _clear_key_env(monkeypatch)
    monkeypatch.setenv("OLLAMA_BASE_URL", "file:///tmp/x")
    monkeypatch.setenv("GEMINI_API_KEY", "gem-key")
    (tmp_path / ".agent-factory.yml").write_text(
        """
stages:
  plan:
    provider: ollama
    model: llama3.3
    fallback:
      - provider: gemini
""".lstrip(),
        encoding="utf-8",
    )
    gemini = respx.post(
        "https://generativelanguage.googleapis.com/v1beta/models/gemini-4-hydrogen:generateContent"
    ).mock(
        return_value=httpx.Response(
            200,
            json={"candidates": [{"content": {"parts": [{"text": "gemini after skip"}]}}]},
        )
    )
    outcome = run_configured_llm_stage(
        config=load_config(tmp_path),
        stage="plan",
        llm=_planner_llm_client(),
        system_prompt="sys",
        user_prompt="user",
        telemetry_stage_name="planner",
    )
    assert outcome is not None
    assert outcome.text == "gemini after skip"
    assert gemini.call_count == 1
    assert any(
        a.error_type == "RouteNotConfigured" and a.provider == "ollama"
        for a in outcome.stage_telemetry.attempts
    )


@respx.mock
def test_ollama_404_fails_over_to_gemini(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _clear_key_env(monkeypatch)
    monkeypatch.setenv("GEMINI_API_KEY", "gem-key")
    (tmp_path / ".agent-factory.yml").write_text(
        """
stages:
  plan:
    provider: ollama
    model: llama3.3
    fallback:
      - provider: gemini
""".lstrip(),
        encoding="utf-8",
    )
    ollama = respx.post("http://localhost:11434/v1/chat/completions").mock(
        return_value=httpx.Response(404, text="missing")
    )
    gemini = respx.post(
        "https://generativelanguage.googleapis.com/v1beta/models/gemini-4-hydrogen:generateContent"
    ).mock(
        return_value=httpx.Response(
            200,
            json={"candidates": [{"content": {"parts": [{"text": "fallback plan"}]}}]},
        )
    )
    outcome = run_configured_llm_stage(
        config=load_config(tmp_path),
        stage="plan",
        llm=_planner_llm_client(),
        system_prompt="sys",
        user_prompt="user",
        telemetry_stage_name="planner",
    )
    assert outcome is not None
    assert outcome.text == "fallback plan"
    assert ollama.call_count == 1
    assert gemini.call_count == 1


@respx.mock
def test_ollama_400_fails_over_to_gemini(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _clear_key_env(monkeypatch)
    monkeypatch.setenv("GEMINI_API_KEY", "gem-key")
    (tmp_path / ".agent-factory.yml").write_text(
        """
stages:
  plan:
    provider: ollama
    model: llama3.3
    fallback:
      - provider: gemini
""".lstrip(),
        encoding="utf-8",
    )
    ollama = respx.post("http://localhost:11434/v1/chat/completions").mock(
        return_value=httpx.Response(400, text="bad request")
    )
    gemini = respx.post(
        "https://generativelanguage.googleapis.com/v1beta/models/gemini-4-hydrogen:generateContent"
    ).mock(
        return_value=httpx.Response(
            200,
            json={"candidates": [{"content": {"parts": [{"text": "after 400"}]}}]},
        )
    )
    outcome = run_configured_llm_stage(
        config=load_config(tmp_path),
        stage="plan",
        llm=_planner_llm_client(),
        system_prompt="sys",
        user_prompt="user",
        telemetry_stage_name="planner",
    )
    assert outcome is not None
    assert outcome.text == "after 400"
    assert ollama.call_count == 1
    assert gemini.call_count == 1


@respx.mock
def test_ollama_410_fails_over_to_gemini(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _clear_key_env(monkeypatch)
    monkeypatch.setenv("GEMINI_API_KEY", "gem-key")
    (tmp_path / ".agent-factory.yml").write_text(
        """
stages:
  plan:
    provider: ollama
    model: llama3.3
    fallback:
      - provider: gemini
""".lstrip(),
        encoding="utf-8",
    )
    ollama = respx.post("http://localhost:11434/v1/chat/completions").mock(
        return_value=httpx.Response(410, text="gone")
    )
    gemini = respx.post(
        "https://generativelanguage.googleapis.com/v1beta/models/gemini-4-hydrogen:generateContent"
    ).mock(
        return_value=httpx.Response(
            200,
            json={"candidates": [{"content": {"parts": [{"text": "after 410"}]}}]},
        )
    )
    outcome = run_configured_llm_stage(
        config=load_config(tmp_path),
        stage="plan",
        llm=_planner_llm_client(),
        system_prompt="sys",
        user_prompt="user",
        telemetry_stage_name="planner",
    )
    assert outcome is not None
    assert outcome.text == "after 410"
    assert ollama.call_count == 1
    assert gemini.call_count == 1


@respx.mock
def test_ollama_empty_choices_fails_over_to_gemini(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _clear_key_env(monkeypatch)
    monkeypatch.setenv("GEMINI_API_KEY", "gem-key")
    (tmp_path / ".agent-factory.yml").write_text(
        """
stages:
  plan:
    provider: ollama
    model: llama3.3
    fallback:
      - provider: gemini
""".lstrip(),
        encoding="utf-8",
    )
    ollama = respx.post("http://localhost:11434/v1/chat/completions").mock(
        return_value=httpx.Response(200, json={"choices": []})
    )
    gemini = respx.post(
        "https://generativelanguage.googleapis.com/v1beta/models/gemini-4-hydrogen:generateContent"
    ).mock(
        return_value=httpx.Response(
            200,
            json={"candidates": [{"content": {"parts": [{"text": "after empty choices"}]}}]},
        )
    )
    outcome = run_configured_llm_stage(
        config=load_config(tmp_path),
        stage="plan",
        llm=_planner_llm_client(),
        system_prompt="sys",
        user_prompt="user",
        telemetry_stage_name="planner",
    )
    assert outcome is not None
    assert outcome.text == "after empty choices"
    assert ollama.call_count == 1
    assert gemini.call_count == 1


@respx.mock
def test_ollama_empty_content_fails_over_to_gemini(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _clear_key_env(monkeypatch)
    monkeypatch.setenv("GEMINI_API_KEY", "gem-key")
    (tmp_path / ".agent-factory.yml").write_text(
        """
stages:
  plan:
    provider: ollama
    model: llama3.3
    fallback:
      - provider: gemini
""".lstrip(),
        encoding="utf-8",
    )
    ollama = respx.post("http://localhost:11434/v1/chat/completions").mock(
        return_value=httpx.Response(
            200,
            json={"choices": [{"message": {"content": "   "}}]},
        )
    )
    gemini = respx.post(
        "https://generativelanguage.googleapis.com/v1beta/models/gemini-4-hydrogen:generateContent"
    ).mock(
        return_value=httpx.Response(
            200,
            json={"candidates": [{"content": {"parts": [{"text": "after empty content"}]}}]},
        )
    )
    outcome = run_configured_llm_stage(
        config=load_config(tmp_path),
        stage="plan",
        llm=_planner_llm_client(),
        system_prompt="sys",
        user_prompt="user",
        telemetry_stage_name="planner",
    )
    assert outcome is not None
    assert outcome.text == "after empty content"
    assert ollama.call_count == 1
    assert gemini.call_count == 1


@respx.mock
def test_ollama_500_single_attempt_then_fallback(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _clear_key_env(monkeypatch)
    monkeypatch.setenv("GEMINI_API_KEY", "gem-key")
    (tmp_path / ".agent-factory.yml").write_text(
        """
stages:
  review:
    provider: ollama
    model: llama3.3
    fallback:
      - provider: gemini
""".lstrip(),
        encoding="utf-8",
    )
    ollama = respx.post("http://localhost:11434/v1/chat/completions").mock(
        return_value=httpx.Response(500, text="error")
    )
    gemini = respx.post(
        "https://generativelanguage.googleapis.com/v1beta/models/gemini-4-hydrogen:generateContent"
    ).mock(
        return_value=httpx.Response(
            200,
            json={"candidates": [{"content": {"parts": [{"text": "ok"}]}}]},
        )
    )
    outcome = run_configured_llm_stage(
        config=load_config(tmp_path),
        stage="review",
        llm=_planner_llm_client(),
        system_prompt="sys",
        user_prompt="diff",
        telemetry_stage_name="pr_review",
    )
    assert outcome is not None
    assert ollama.call_count == 1
    assert gemini.call_count == 1


def test_custom_cli_unset_cmd_no_subprocess(
    default_task_context: dict,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("CUSTOM_CODER_CMD", raising=False)
    with patch("factory_engine.coders.custom_cli.subprocess.run") as run_mock:
        with pytest.raises(CoderFallbackError, match="CUSTOM_CODER_CMD"):
            CustomCliCoder().dispatch(default_task_context)
    run_mock.assert_not_called()


def test_custom_cli_aider_style_argv_no_shell(
    default_task_context: dict,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(
        "CUSTOM_CODER_CMD",
        "aider --yes --message-file {prompt_file}",
    )

    def _git(
        _cwd: Path,
        args: list[str],
        *,
        check: bool = True,
        capture: bool = False,
        github_token: str | None = None,
    ) -> subprocess.CompletedProcess[str]:
        if args[:2] == ["rev-parse", "HEAD"]:
            return subprocess.CompletedProcess(args=args, returncode=0, stdout="abc\n", stderr="")
        if capture:
            return subprocess.CompletedProcess(
                args=args, returncode=0, stdout=" M README.md\n", stderr=""
            )
        return subprocess.CompletedProcess(args=args, returncode=0, stdout="", stderr="")

    prompt_paths: list[str] = []

    def _track_run(argv: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        assert isinstance(argv, list)
        assert "shell" not in kwargs
        for part in argv:
            assert part != "{prompt_file}"
            if part.endswith(".md") or "tmp" in part:
                prompt_paths.append(part)
                assert os.path.isfile(part)
        return subprocess.CompletedProcess(argv, 0, stdout="", stderr="")

    with patch.object(CustomCliCoder, "_git", side_effect=_git):
        with patch(
            "factory_engine.coders.git_ops.open_feature_pr",
            return_value=git_ops.OpenedPullRequest(
                html_url="https://github.com/o/r/pull/2", number=2
            ),
        ) as open_pr_mock:
            with patch("factory_engine.coders.git_ops.dispatch_pr_review"):
                with patch(
                    "factory_engine.coders.custom_cli.subprocess.run",
                    side_effect=_track_run,
                ):
                    CustomCliCoder().dispatch(default_task_context)
    open_pr_mock.assert_called_once()
    for path in prompt_paths:
        assert not os.path.exists(path)


def test_custom_cli_prompt_unlinked_on_nonzero_exit(
    default_task_context: dict,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("CUSTOM_CODER_CMD", "tool {prompt_file}")
    seen: list[str] = []

    def _git(
        _cwd: Path,
        args: list[str],
        *,
        check: bool = True,
        capture: bool = False,
        github_token: str | None = None,
    ) -> subprocess.CompletedProcess[str]:
        if args[:2] == ["rev-parse", "HEAD"]:
            return subprocess.CompletedProcess(args=args, returncode=0, stdout="abc\n", stderr="")
        if capture:
            return subprocess.CompletedProcess(args=args, returncode=0, stdout="", stderr="")
        return subprocess.CompletedProcess(args=args, returncode=0, stdout="", stderr="")

    def _run(argv: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        for part in argv:
            if part.startswith("/") and os.path.isfile(part):
                seen.append(part)
        return subprocess.CompletedProcess(argv, 1, stdout="", stderr="fail")

    with patch.object(CustomCliCoder, "_git", side_effect=_git):
        with patch("factory_engine.coders.custom_cli.subprocess.run", side_effect=_run):
            with pytest.raises(CoderFallbackError):
                CustomCliCoder().dispatch(default_task_context)
    assert seen
    assert all(not os.path.exists(p) for p in seen)


def test_custom_cli_protected_path_blocks_commit(
    default_task_context: dict,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    work_dir = Path(default_task_context["target_dir"])
    (work_dir / ".github" / "workflows").mkdir(parents=True)
    (work_dir / ".github" / "workflows" / "ci.yml").write_text("x", encoding="utf-8")
    monkeypatch.setenv("CUSTOM_CODER_CMD", "tool {prompt_file}")

    def _git(
        _cwd: Path,
        args: list[str],
        *,
        check: bool = True,
        capture: bool = False,
        github_token: str | None = None,
    ) -> subprocess.CompletedProcess[str]:
        if args[:2] == ["rev-parse", "HEAD"]:
            return subprocess.CompletedProcess(args=args, returncode=0, stdout="h\n", stderr="")
        if capture:
            return subprocess.CompletedProcess(
                args=args,
                returncode=0,
                stdout=" M .github/workflows/ci.yml\n",
                stderr="",
            )
        return subprocess.CompletedProcess(args=args, returncode=0, stdout="", stderr="")

    commit_called = False

    def _git_track(
        _cwd: Path,
        args: list[str],
        **kwargs: object,
    ) -> subprocess.CompletedProcess[str]:
        nonlocal commit_called
        if args[:2] == ["commit", "-m"]:
            commit_called = True
        return _git(_cwd, args, **kwargs)  # type: ignore[arg-type]

    with patch.object(CustomCliCoder, "_git", side_effect=_git_track):
        with patch("factory_engine.coders.custom_cli.subprocess.run") as run_mock:
            run_mock.return_value = subprocess.CompletedProcess([], 0, stdout="", stderr="")
            with pytest.raises(CoderError, match="protected path"):
                CustomCliCoder().dispatch(default_task_context)
    assert not commit_called


def test_custom_cli_fix_mode_no_feature_pr(
    default_task_context: dict,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("CUSTOM_CODER_CMD", "tool {prompt_file}")
    ctx = {
        **default_task_context,
        "mode": "fix",
        "pr_head_ref": "cursor/fix-branch",
        "pr_url": "https://github.com/o/r/pull/1",
    }

    def _git(
        _cwd: Path,
        args: list[str],
        *,
        check: bool = True,
        capture: bool = False,
        github_token: str | None = None,
    ) -> subprocess.CompletedProcess[str]:
        if args[:2] == ["rev-parse", "HEAD"]:
            return subprocess.CompletedProcess(args=args, returncode=0, stdout="h\n", stderr="")
        if capture:
            return subprocess.CompletedProcess(
                args=args, returncode=0, stdout=" M README.md\n", stderr=""
            )
        return subprocess.CompletedProcess(args=args, returncode=0, stdout="", stderr="")

    with patch.object(CustomCliCoder, "_git", side_effect=_git):
        with patch("factory_engine.coders.git_ops.open_feature_pr") as open_pr:
            with patch("factory_engine.coders.git_ops.dispatch_pr_review") as dispatch:
                with patch(
                    "factory_engine.coders.custom_cli.subprocess.run",
                    return_value=subprocess.CompletedProcess([], 0, stdout="", stderr=""),
                ):
                    result = CustomCliCoder().dispatch(ctx)
            dispatch.assert_called_once()
    open_pr.assert_not_called()
    assert result.branch_name == "cursor/fix-branch"
    assert result.tracking_url == "https://github.com/o/r/pull/1"
