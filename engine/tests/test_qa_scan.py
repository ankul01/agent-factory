"""Offline tests for QA security scan heuristics."""

from __future__ import annotations

from factory_engine.security.qa_scan import scan_qa_security


def test_exec_does_not_flag_method_calls() -> None:
    diff = (
        "diff --git a/app.py b/app.py\n"
        "--- a/app.py\n"
        "+++ b/app.py\n"
        "@@ -0,0 +1,2 @@\n"
        "+cursor.exec('select 1')\n"
        "+pool.exec(query)\n"
    )
    findings = scan_qa_security(diff)
    assert all(f.pattern_name != "exec_call" for f in findings)


def test_bare_exec_is_still_flagged() -> None:
    diff = (
        "diff --git a/app.py b/app.py\n"
        "--- a/app.py\n"
        "+++ b/app.py\n"
        "@@ -0,0 +1 @@\n"
        "+exec(user_input)\n"
    )
    findings = scan_qa_security(diff)
    assert any(f.pattern_name == "exec_call" for f in findings)
