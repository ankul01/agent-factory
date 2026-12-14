"""Integration tests for base-ref resolution in plan review (real git repos)."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from factory_engine.cli import main as _cli_main  # noqa: F401 — load cli before stages (import cycle)
from factory_engine.stages.plan_review import _list_base_tree_files


def _delete_local_branch_if_present(repo: Path, branch: str) -> None:
    show = subprocess.run(
        ["git", "show-ref", "--verify", "--quiet", f"refs/heads/{branch}"],
        cwd=repo,
        capture_output=True,
    )
    if show.returncode == 0:
        subprocess.run(
            ["git", "branch", "-D", branch],
            cwd=repo,
            check=True,
            capture_output=True,
        )


def _git_config(repo: Path) -> None:
    subprocess.run(
        ["git", "config", "user.name", "Test"],
        cwd=repo,
        check=True,
        capture_output=True,
    )
    subprocess.run(
        ["git", "config", "user.email", "test@example.com"],
        cwd=repo,
        check=True,
        capture_output=True,
    )


def _init_with_file(repo: Path, branch: str, filename: str = "base.txt") -> None:
    subprocess.run(
        ["git", "init", "-b", branch],
        cwd=repo,
        check=True,
        capture_output=True,
    )
    _git_config(repo)
    (repo / filename).write_text("content\n", encoding="utf-8")
    subprocess.run(["git", "add", filename], cwd=repo, check=True, capture_output=True)
    subprocess.run(
        ["git", "commit", "-m", "init"],
        cwd=repo,
        check=True,
        capture_output=True,
    )


def _bare_upstream(tmp_path: Path, branch: str = "main") -> Path:
    bare = tmp_path / "upstream.git"
    bare.mkdir()
    subprocess.run(["git", "init", "--bare", bare], check=True, capture_output=True)
    work = tmp_path / "seed"
    work.mkdir()
    _init_with_file(work, branch, "tracked.txt")
    subprocess.run(
        ["git", "remote", "add", "origin", str(bare)],
        cwd=work,
        check=True,
        capture_output=True,
    )
    subprocess.run(
        ["git", "push", "-u", "origin", branch],
        cwd=work,
        check=True,
        capture_output=True,
    )
    return bare


def _add_remote_branch(bare_parent: Path, bare: Path, branch: str, extra_file: str) -> None:
    work = bare_parent / f"work-{branch.replace('/', '-')}"
    work.mkdir()
    subprocess.run(
        ["git", "clone", str(bare), str(work)],
        check=True,
        capture_output=True,
    )
    _git_config(work)
    subprocess.run(
        ["git", "checkout", "-b", branch],
        cwd=work,
        check=True,
        capture_output=True,
    )
    (work / extra_file).write_text("x\n", encoding="utf-8")
    subprocess.run(["git", "add", extra_file], cwd=work, check=True, capture_output=True)
    subprocess.run(
        ["git", "commit", "-m", f"add {branch}"],
        cwd=work,
        check=True,
        capture_output=True,
    )
    subprocess.run(
        ["git", "push", "origin", branch],
        cwd=work,
        check=True,
        capture_output=True,
    )


def test_list_base_tree_local_main_branch(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    _init_with_file(repo, "main", "only-on-main.txt")
    files = _list_base_tree_files(repo, "main")
    assert "only-on-main.txt" in files


def test_list_base_tree_origin_main_only(tmp_path: Path) -> None:
    bare = _bare_upstream(tmp_path, "main")
    _add_remote_branch(tmp_path, bare, "plan/test", "plan.md")
    clone_dir = tmp_path / "clone"
    subprocess.run(
        ["git", "clone", str(bare), str(clone_dir)],
        check=True,
        capture_output=True,
    )
    _git_config(clone_dir)
    subprocess.run(
        ["git", "checkout", "-b", "plan/test", "origin/plan/test"],
        cwd=clone_dir,
        check=True,
        capture_output=True,
    )
    _delete_local_branch_if_present(clone_dir, "main")
    files = _list_base_tree_files(clone_dir, "main")
    assert "tracked.txt" in files


def test_list_base_tree_missing_ref_clear_error(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    _init_with_file(repo, "main")
    subprocess.run(
        ["git", "branch", "-m", "main", "trunk"],
        cwd=repo,
        check=True,
        capture_output=True,
    )
    with pytest.raises(ValueError, match=r"Base ref 'main'") as exc:
        _list_base_tree_files(repo, "main")
    msg = str(exc.value)
    assert "origin/main" in msg
    assert str(repo) in msg
    assert "Candidates tried" in msg


@pytest.mark.parametrize("base_name", ["develop", "release/1.x", "master"])
def test_list_base_tree_other_branch_names(tmp_path: Path, base_name: str) -> None:
    bare = _bare_upstream(tmp_path, base_name)
    _add_remote_branch(tmp_path, bare, "plan/test", "feature.txt")
    clone_dir = tmp_path / "local-only"
    subprocess.run(
        ["git", "clone", str(bare), str(clone_dir)],
        check=True,
        capture_output=True,
    )
    _git_config(clone_dir)
    subprocess.run(
        ["git", "checkout", "-b", "plan/test", "origin/plan/test"],
        cwd=clone_dir,
        check=True,
        capture_output=True,
    )
    files = _list_base_tree_files(clone_dir, base_name)
    assert "tracked.txt" in files

    _delete_local_branch_if_present(clone_dir, base_name)
    files_remote = _list_base_tree_files(clone_dir, base_name)
    assert "tracked.txt" in files_remote


def test_list_base_tree_shallow_with_origin_main(tmp_path: Path) -> None:
    bare = _bare_upstream(tmp_path, "main")
    _add_remote_branch(tmp_path, bare, "feature", "feat.txt")
    clone_dir = tmp_path / "shallow"
    subprocess.run(
        [
            "git",
            "clone",
            "--depth",
            "1",
            "--branch",
            "feature",
            "--single-branch",
            str(bare),
            str(clone_dir),
        ],
        check=True,
        capture_output=True,
    )
    _git_config(clone_dir)
    # origin/main may still exist from default ref advertisement on single-branch clone
    subprocess.run(
        ["git", "fetch", "origin", "main:refs/remotes/origin/main", "--depth", "1"],
        cwd=clone_dir,
        check=True,
        capture_output=True,
    )
    subprocess.run(
        ["git", "checkout", "--detach", "HEAD"],
        cwd=clone_dir,
        check=True,
        capture_output=True,
    )
    _delete_local_branch_if_present(clone_dir, "main")
    files = _list_base_tree_files(clone_dir, "main")
    assert "tracked.txt" in files


def test_list_base_tree_shallow_without_origin_main(tmp_path: Path) -> None:
    bare = _bare_upstream(tmp_path, "main")
    _add_remote_branch(tmp_path, bare, "feature", "feat.txt")
    clone_dir = tmp_path / "shallow-missing"
    subprocess.run(
        [
            "git",
            "clone",
            "--depth",
            "1",
            "--branch",
            "feature",
            "--single-branch",
            str(bare),
            str(clone_dir),
        ],
        check=True,
        capture_output=True,
    )
    _git_config(clone_dir)
    subprocess.run(
        ["git", "checkout", "--detach", "HEAD"],
        cwd=clone_dir,
        check=True,
        capture_output=True,
    )
    with pytest.raises(ValueError, match=r"Base ref 'main'"):
        _list_base_tree_files(clone_dir, "main")


def test_list_base_tree_tag_and_sha(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    _init_with_file(repo, "main", "tagged.txt")
    subprocess.run(
        ["git", "tag", "v1.0.0"],
        cwd=repo,
        check=True,
        capture_output=True,
    )
    sha = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=repo,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    assert "tagged.txt" in _list_base_tree_files(repo, "v1.0.0")
    assert "tagged.txt" in _list_base_tree_files(repo, sha)


def test_list_base_tree_unsafe_ref_before_git(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    _init_with_file(repo, "main")
    with pytest.raises(ValueError, match="Unsafe base_ref"):
        _list_base_tree_files(repo, "main;rm -rf")


def test_list_base_tree_ci_detached_head_layout(tmp_path: Path) -> None:
    bare = _bare_upstream(tmp_path, "main")
    _add_remote_branch(tmp_path, bare, "plan/20261214-test", "plan.md")
    clone_dir = tmp_path / "ci-target"
    subprocess.run(
        ["git", "clone", "--no-checkout", str(bare), str(clone_dir)],
        check=True,
        capture_output=True,
    )
    _git_config(clone_dir)
    subprocess.run(
        ["git", "fetch", "origin", "+refs/heads/*:refs/remotes/origin/*"],
        cwd=clone_dir,
        check=True,
        capture_output=True,
    )
    subprocess.run(
        ["git", "checkout", "--detach", "origin/plan/20261214-test"],
        cwd=clone_dir,
        check=True,
        capture_output=True,
    )
    files = _list_base_tree_files(clone_dir, "main")
    assert "tracked.txt" in files