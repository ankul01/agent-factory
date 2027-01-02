#!/usr/bin/env bash
# Release smoke (manual): full Tier-1 pipeline on a disposable repo with ONLY GROQ_API_KEY.
# Requires: gh auth, empty TARGET_REPO, factory checkout, and non-Gemini/non-Cursor keys only.
set -euo pipefail

TARGET_REPO="${TARGET_REPO:-}"
if [[ -z "$TARGET_REPO" ]]; then
  echo "Set TARGET_REPO=owner/disposable-smoke" >&2
  exit 1
fi

echo "Smoke install into $TARGET_REPO (not implemented in CI for this PR)."
echo "Steps: install.sh --repo $TARGET_REPO --provider groq --coder gemini_cli"
echo "Then: planner.yml → merge plan → trigger-coder → pr-review → qa-test"
echo "Assert: auto-fix stops at 2 via factory-autofix-attempt markers."
exit 0