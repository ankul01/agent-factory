import {
  getProvider,
  getProviderRegistry,
  listProviderSlugs,
  type ProviderSlug,
} from "@/lib/providers";

export interface InstallScriptOptions {
  /** Canonical origin without trailing slash (e.g. https://agent-factory-weld.vercel.app). */
  origin: string;
}

function shellEscapeSingleQuoted(value: string): string {
  return `'${value.replace(/'/g, `'\"'\"'`)}'`;
}

/** POSIX `sh` installer served as GET /install (and rewritten from /install.sh). */
export function generateInstallScript(options: InstallScriptOptions): string {
  const origin = options.origin.replace(/\/+$/, "");
  const registry = getProviderRegistry();
  const slugs = listProviderSlugs();
  const defaultProvider = registry.defaultProvider;
  const defaultSecret = getProvider(defaultProvider)?.secretEnv ?? "GEMINI_API_KEY";
  const providerHelp = registry.providers
    .map((p) => `  ${p.slug}  ${p.label} (default model: ${p.defaultModel}, secret: ${p.secretEnv})`)
    .join("\n");
  const validSlugsList = slugs.join(" ");

  return `#!/bin/sh
# Agent Factory Tier 1 installer — generated from providers.json (do not edit in production).
set -eu

ORIGIN=${shellEscapeSingleQuoted(origin)}
VALID_PROVIDERS=${shellEscapeSingleQuoted(validSlugsList)}
DEFAULT_PROVIDER=${shellEscapeSingleQuoted(defaultProvider)}
DEFAULT_SECRET_ENV=${shellEscapeSingleQuoted(defaultSecret)}

usage() {
  cat <<EOF
Agent Factory Tier 1 (GitHub-only) installer

Usage:
  curl -fsSL "${origin}/install.sh" | sh -s -- [options]

Options:
  --repo OWNER/REPO       Target repository (default: git remote origin, else prompt)
  --create                Create a new private repository with --repo name
  --ref TAG               Pin caller workflows to factory tag (default: v1)
  --allow-unpinned        Allow non-v* refs with --ref
  --provider SLUG         LLM provider for plan/review (default: gemini)
  --model PROVIDER/MODEL  Optional model override
  --runtime none|python312  pr-review runtime input (default: none)
  --key-env NAME          Read API key from env var (never pass key as argv)
  --key-stdin             Read API key from stdin (save script first; see below)
  --placeholder-secret    Write REPLACE_ME_* placeholder to GitHub Actions secret slot
  --force                 Overwrite existing scaffold files on existing repos
  --yes                   Non-interactive (skip tty prompts)
  --dry-run               Print actions without mutating GitHub or git remotes
  -h, --help              Show this help

Supported providers (from providers.json):
${providerHelp}

Install never fails when no API key is provided. Add or replace your key under
GitHub → Repo Settings → Secrets and variables → Actions before running planner.yml.

--key-stdin reads the shell stdin (not /dev/tty). Piping curl straight into sh
leaves stdin as the install script, so to pipe a key use:
  curl -fsSL "${origin}/install.sh" -o install.sh
  printf '%s' '<your-api-key>' | sh install.sh --repo OWNER/REPO --key-stdin
An empty stdin with --key-stdin is OK; install continues without a real API key.
EOF
}

log() {
  printf '%s\\n' "$1"
}

die() {
  printf 'Error: %s\\n' "$1" >&2
  exit 1
}

is_valid_provider() {
  for p in \$VALID_PROVIDERS; do
    if [ "\$1" = "\$p" ]; then
      return 0
    fi
  done
  return 1
}

validate_provider_or_exit() {
  if ! is_valid_provider "\$PROVIDER"; then
    die "Unknown provider '\$PROVIDER'. Valid providers: \$VALID_PROVIDERS"
  fi
}

fetch_template() {
  rel_path="\$1"
  if [ -n "\$MODEL" ]; then
    curl -fsSL --connect-timeout 15 --max-time 60 -G "\$ORIGIN/install" \
      --data-urlencode "path=\$rel_path" \
      --data-urlencode "ref=\$REF" \
      --data-urlencode "provider=\$PROVIDER" \
      --data-urlencode "model=\$MODEL" \
      --data-urlencode "runtime=\$RUNTIME"
  else
    curl -fsSL --connect-timeout 15 --max-time 60 -G "\$ORIGIN/install" \
      --data-urlencode "path=\$rel_path" \
      --data-urlencode "ref=\$REF" \
      --data-urlencode "provider=\$PROVIDER" \
      --data-urlencode "runtime=\$RUNTIME"
  fi
}

have_tty() {
  if ! [ -r /dev/tty ] 2>/dev/null; then
    return 1
  fi
  if ! ( : </dev/tty ) 2>/dev/null; then
    return 1
  fi
  if ! printf '' >/dev/tty 2>/dev/null; then
    return 1
  fi
  return 0
}

stage8_coder_secret_hint() {
  if [ "\$PROVIDER" != "gemini" ]; then
    log "Note: code/fix workflows also need GEMINI_API_KEY or CURSOR_API_KEY for trigger-coder and code-fix."
  fi
}

stage8_secret_notice() {
  log ""
  log "================================================================="
  log "Stage 8 — API key required before your first planner.yml run"
  log "================================================================="
  log "Add or replace your provider API key in GitHub:"
  log "  Repo Settings → Secrets and variables → Actions → \${SECRET_NAME}"
  log "  https://github.com/\${REPO_FULL}/settings/secrets/actions"
  stage8_coder_secret_hint
  log ""
  log "Then dispatch planning, for example:"
  log "  gh workflow run planner.yml -f requirement=\\"Add hello world endpoint\\""
  log "================================================================="
}

provider_secret_env() {
  case "\$PROVIDER" in
${registry.providers.map((p) => `    ${p.slug}) printf '%s' '${p.secretEnv}' ;;`).join("\n")}
    *) printf '%s' "\$DEFAULT_SECRET_ENV" ;;
  esac
}

write_placeholder_secret() {
  placeholder="REPLACE_ME_\$(openssl rand -hex 8 2>/dev/null || date +%s)"
  if [ "\$DRY_RUN" = true ]; then
    log "[dry-run] gh secret set \$SECRET_NAME (placeholder)"
  else
    if ! printf '%s' "\$placeholder" | gh secret set "\$SECRET_NAME" --repo "\$REPO_FULL" 2>/dev/null; then
      log "Warning: could not write placeholder secret \$SECRET_NAME (continuing to Stage 8)."
    fi
  fi
  placeholder=""
  REAL_KEY_SET=false
}

validate_ref_or_exit() {
  if [ \${#REF} -gt 100 ]; then
    die "Invalid --ref: exceeds 100 characters"
  fi
  case "\$REF" in
    *..*) die "Invalid --ref: .. is not allowed" ;;
  esac
  if printf '%s' "\$REF" | grep -q '[[:space:]]'; then
    die "Invalid --ref: whitespace is not allowed"
  fi
  if printf '%s' "\$REF" | grep -q '[[:cntrl:]]'; then
    die "Invalid --ref: control characters are not allowed"
  fi
  if ! printf '%s' "\$REF" | grep -qE '^[A-Za-z0-9._/-]+\$'; then
    die "Invalid --ref: use only letters, digits, and . _ / -"
  fi
}

validate_model_or_exit() {
  if [ -z "\$MODEL" ]; then
    return 0
  fi
  if [ \${#MODEL} -gt 128 ]; then
    die "Invalid --model: exceeds 128 characters"
  fi
  if printf '%s' "\$MODEL" | grep -q '[[:space:]]'; then
    die "Invalid --model: whitespace is not allowed"
  fi
  if printf '%s' "\$MODEL" | grep -q '[[:cntrl:]]'; then
    die "Invalid --model: control characters are not allowed"
  fi
  if ! printf '%s' "\$MODEL" | grep -qE '^[A-Za-z0-9._:/-]+\$'; then
    die "Invalid --model: use only letters, digits, and . _ : / -"
  fi
}

validate_key_env_or_exit() {
  if [ "\$KEY_ENV_EXPLICIT" != true ]; then
    return 0
  fi
  if [ -z "\$KEY_ENV" ]; then
    die "Invalid --key-env: empty"
  fi
  if ! printf '%s' "\$KEY_ENV" | grep -qE '^[A-Z][A-Z0-9_]*\$'; then
    die "Invalid --key-env: use only uppercase letters, digits, and underscore (e.g. GEMINI_API_KEY)"
  fi
}

REPO_FULL=""
REF="v1"
PROVIDER="\$DEFAULT_PROVIDER"
MODEL=""
RUNTIME="none"
KEY_ENV=""
KEY_ENV_EXPLICIT=false
KEY_STDIN=false
KEY_PROMPTED=false
PLACEHOLDER_SECRET=false
FORCE=false
YES=false
DRY_RUN=false
CREATE=false
ALLOW_UNPINNED=false
SECRET_NAME=""
REAL_KEY_SET=false

while [ \$# -gt 0 ]; do
  case "\$1" in
    --repo)
      [ \$# -ge 2 ] || die "Missing value for \$1"
      REPO_FULL=\$2
      shift 2
      ;;
    --create) CREATE=true; shift ;;
    --ref)
      [ \$# -ge 2 ] || die "Missing value for \$1"
      REF=\$2
      shift 2
      ;;
    --allow-unpinned) ALLOW_UNPINNED=true; shift ;;
    --provider)
      [ \$# -ge 2 ] || die "Missing value for \$1"
      PROVIDER=\$2
      shift 2
      ;;
    --model)
      [ \$# -ge 2 ] || die "Missing value for \$1"
      MODEL=\$2
      shift 2
      ;;
    --runtime)
      [ \$# -ge 2 ] || die "Missing value for \$1"
      RUNTIME=\$2
      shift 2
      ;;
    --key-env)
      [ \$# -ge 2 ] || die "Missing value for \$1"
      KEY_ENV=\$2
      KEY_ENV_EXPLICIT=true
      shift 2
      ;;
    --key-stdin) KEY_STDIN=true; shift ;;
    --placeholder-secret) PLACEHOLDER_SECRET=true; shift ;;
    --force) FORCE=true; shift ;;
    --yes) YES=true; shift ;;
    --dry-run) DRY_RUN=true; shift ;;
    -h|--help) usage; exit 0 ;;
    *) die "Unknown option: \$1 (use --help)" ;;
  esac
done

validate_provider_or_exit
validate_ref_or_exit
validate_model_or_exit
validate_key_env_or_exit

case "\$REF" in
  v*) ;;
  *)
    if [ "\$ALLOW_UNPINNED" != true ]; then
      die "Ref '\$REF' is not a v* tag. Pass --allow-unpinned to proceed."
    fi
    ;;
esac

main() {
  log "Stage 1/8 — Preflight"
  command -v sh >/dev/null 2>&1 || die "sh is required"
  command -v curl >/dev/null 2>&1 || die "curl is required"
  command -v git >/dev/null 2>&1 || die "git is required"
  command -v gh >/dev/null 2>&1 || die "GitHub CLI (gh) is required"

  if [ "\$DRY_RUN" != true ]; then
    _gh_auth=\$(gh auth status -h github.com 2>&1) || die "Run 'gh auth login' and retry."
    if ! printf '%s\\n' "\$_gh_auth" | grep -Eq '(^|[^[:alnum:]_])repo([^[:alnum:]_]|$)' \\
      || ! printf '%s\\n' "\$_gh_auth" | grep -Eq '(^|[^[:alnum:]_])workflow([^[:alnum:]_]|$)'; then
      log "Tip: gh auth refresh -h github.com -s repo,workflow"
    fi
  fi

  log "Stage 2/8 — Resolve target repository"
  if [ -z "\$REPO_FULL" ]; then
    if git rev-parse --is-inside-work-tree >/dev/null 2>&1; then
      origin_url=\$(git remote get-url origin 2>/dev/null || true)
      case "\$origin_url" in
        *github.com*)
          REPO_FULL=\$(printf '%s' "\$origin_url" | sed -E 's#.*github\\.com[:/]([^/]+/[^/]+)\$#\\1#; s#\\.git\$##')
          ;;
      esac
    fi
  fi
  if [ -z "\$REPO_FULL" ] && [ "\$YES" != true ]; then
    if have_tty; then
      printf 'GitHub repo (OWNER/REPO): ' >/dev/tty
      IFS= read -r REPO_FULL </dev/tty || REPO_FULL=""
    fi
  fi
  if [ -z "\$REPO_FULL" ]; then
    die "--repo OWNER/REPO is required when not inside a git repo (or use --yes with --repo)."
  fi

  if [ "\$CREATE" = true ]; then
    if [ "\$DRY_RUN" = true ]; then
      log "[dry-run] gh repo create \$REPO_FULL --private"
    else
      gh repo create "\$REPO_FULL" --private
    fi
  fi

  SECRET_NAME=\$(provider_secret_env)

  log "Stage 3/8 — Fetch templates (ref=\$REF provider=\$PROVIDER)"
  TMPROOT=\$(mktemp -d 2>/dev/null || mktemp -d -t af-tier1)
  trap 'rm -rf "\$TMPROOT"' EXIT INT HUP
  mkdir -p "\$TMPROOT/.github/workflows"
  for rel in .agent-factory.yml .github/workflows/planner.yml .github/workflows/planner-revise.yml .github/workflows/trigger-coder.yml .github/workflows/pr-review.yml .github/workflows/code-fix.yml; do
    if [ "\$DRY_RUN" = true ]; then
      log "[dry-run] fetch \$rel from \$ORIGIN/install"
      printf '' > "\$TMPROOT/\$rel"
    else
      fetch_template "\$rel" > "\$TMPROOT/\$rel"
    fi
  done

  log "Stage 4/8 — Clone and detect empty vs existing repository"
  WORKDIR=\$(mktemp -d 2>/dev/null || mktemp -d -t af-clone)
  trap 'rm -rf "\$TMPROOT" "\$WORKDIR"' EXIT INT HUP
  if [ "\$DRY_RUN" = true ]; then
    log "[dry-run] gh repo clone \$REPO_FULL"
    EMPTY_REPO=true
  else
    if gh repo clone "\$REPO_FULL" "\$WORKDIR/repo" 2>/dev/null; then
      :
    else
      mkdir -p "\$WORKDIR/repo"
      (cd "\$WORKDIR/repo" && git init -b main && git remote add origin "https://github.com/\$REPO_FULL.git")
    fi
    if ! git -C "\$WORKDIR/repo" rev-parse --verify HEAD >/dev/null 2>&1; then
      EMPTY_REPO=true
    else
      EMPTY_REPO=false
    fi
  fi

  TARGET="\$WORKDIR/repo"
  if [ "\$EMPTY_REPO" = true ]; then
    log "Stage 4/8 — Empty repository: write scaffold and push main"
    if [ "\$DRY_RUN" != true ]; then
      (cd "\$TARGET" && git checkout -B main)
    fi
    for rel in .agent-factory.yml .github/workflows/planner.yml .github/workflows/planner-revise.yml .github/workflows/trigger-coder.yml .github/workflows/pr-review.yml .github/workflows/code-fix.yml; do
      dest="\$TARGET/\$rel"
      mkdir -p "\$(dirname "\$dest")"
      if [ "\$DRY_RUN" = true ]; then
        log "[dry-run] write \$rel"
      else
        cp "\$TMPROOT/\$rel" "\$dest"
      fi
    done
    if [ "\$DRY_RUN" != true ]; then
      (cd "\$TARGET" && git add .agent-factory.yml .github/workflows && git commit -m "feat: add Agent Factory Tier 1 workflows" && git push -u origin main)
    fi
  else
    log "Stage 5/8 — Existing repository: branch agent-factory/tier1"
    BRANCH=agent-factory/tier1
    if [ "\$DRY_RUN" = true ]; then
      log "[dry-run] create branch \$BRANCH and open PR"
    else
      (cd "\$TARGET" && git checkout -B "\$BRANCH")
      for rel in .agent-factory.yml .github/workflows/planner.yml .github/workflows/planner-revise.yml .github/workflows/trigger-coder.yml .github/workflows/pr-review.yml .github/workflows/code-fix.yml; do
        dest="\$TARGET/\$rel"
        if [ -f "\$dest" ] && [ "\$FORCE" != true ]; then
          log "skip existing \$rel (use --force to overwrite)"
          continue
        fi
        mkdir -p "\$(dirname "\$dest")"
        cp "\$TMPROOT/\$rel" "\$dest"
      done
      (cd "\$TARGET" && git add .agent-factory.yml .github/workflows)
      if git -C "\$TARGET" diff --cached --quiet; then
        log "All scaffold files already present; skipping commit/PR."
      else
        (cd "\$TARGET" && git commit -m "feat: add Agent Factory Tier 1 workflows" && git push -u origin "\$BRANCH")
        if ! gh pr create --repo "\$REPO_FULL" --head "\$BRANCH" --fill; then
          log "Note: could not create PR for \$BRANCH (a pull request may already exist)."
        fi
      fi
    fi
  fi

  log "Stage 6/8 — GitHub Actions permissions (least-privilege)"
  if [ "\$DRY_RUN" = true ]; then
    log "[dry-run] skip gh api PUT repos/\$REPO_FULL/actions/permissions/workflow"
  elif ! gh api -X PUT "repos/\$REPO_FULL/actions/permissions/workflow" -f default_workflow_permissions=read -F can_approve_pull_request_reviews=true >/dev/null 2>&1; then
    log "Warning: could not set workflow permissions (often HTTP 403). Enable Settings → Actions → General → \\"Allow GitHub Actions to create and approve pull requests\\"."
  fi

  log "Stage 7/8 — Set Actions secret (never blocks install)"
  api_key=""
  if [ "\$KEY_STDIN" = true ]; then
    api_key=\$(cat)
    if [ -z "\$api_key" ]; then
      log "Note: --key-stdin read an empty value; continuing without a real API key."
    fi
  elif [ "\$KEY_ENV_EXPLICIT" = true ]; then
    if [ -n "\$(printenv "\$KEY_ENV" 2>/dev/null || true)" ]; then
      api_key=\$(printenv "\$KEY_ENV")
    fi
  elif [ -n "\$(printenv "\$SECRET_NAME" 2>/dev/null || true)" ]; then
    api_key=\$(printenv "\$SECRET_NAME")
  elif [ "\$YES" != true ] && [ "\$PLACEHOLDER_SECRET" != true ] && have_tty; then
    KEY_PROMPTED=true
    printf 'API key for %s (paste, then Enter; empty Enter to skip): ' "\$SECRET_NAME" >/dev/tty
    _tty_echo_off=false
    if stty -echo < /dev/tty 2>/dev/null; then
      _tty_echo_off=true
    fi
    IFS= read -r api_key </dev/tty || api_key=""
    if [ "\$_tty_echo_off" = true ]; then
      stty echo < /dev/tty 2>/dev/null || true
    fi
    printf '\\n' >/dev/tty
  fi

  if [ -n "\$api_key" ]; then
    if [ "\$DRY_RUN" = true ]; then
      log "[dry-run] gh secret set \$SECRET_NAME"
      REAL_KEY_SET=true
    elif ! printf '%s' "\$api_key" | gh secret set "\$SECRET_NAME" --repo "\$REPO_FULL" 2>/dev/null; then
      log "Warning: could not set \$SECRET_NAME (continuing to Stage 8)."
      REAL_KEY_SET=false
    else
      REAL_KEY_SET=true
    fi
    unset api_key
  elif [ "\$PLACEHOLDER_SECRET" = true ]; then
    write_placeholder_secret
  else
    REAL_KEY_SET=false
  fi

  log "Stage 8/8 — Verify"
  if [ "\$DRY_RUN" != true ]; then
    _wf_list=\$(gh workflow list --repo "\$REPO_FULL" 2>/dev/null || true)
    case "\$_wf_list" in
      *planner.yml*) log "Verified: planner.yml appears in gh workflow list." ;;
      *) log "Note: planner.yml is not yet listed by gh workflow list --repo \$REPO_FULL." ;;
    esac
  fi
  if [ "\$REAL_KEY_SET" != true ]; then
    stage8_secret_notice
  else
    log "Secret \$SECRET_NAME is set. Run:"
    log "  gh workflow run planner.yml --repo \$REPO_FULL -f requirement=\\"Your first requirement\\""
    stage8_coder_secret_hint
  fi
}

main
`;
}

export const INSTALL_KEY_ENV_RE = /^[A-Z][A-Z0-9_]*$/;

export function validateInstallKeyEnvFlag(argv: string[]): string | null {
  const idx = argv.indexOf("--key-env");
  if (idx === -1) {
    return null;
  }
  const value = argv[idx + 1];
  if (!value || value.startsWith("-")) {
    return "Invalid --key-env: empty";
  }
  if (!INSTALL_KEY_ENV_RE.test(value)) {
    return "Invalid --key-env: use only uppercase letters, digits, and underscore (e.g. GEMINI_API_KEY)";
  }
  return null;
}

export function validateInstallProviderFlag(argv: string[]): string | null {
  const idx = argv.indexOf("--provider");
  if (idx === -1) {
    return null;
  }
  const value = argv[idx + 1];
  if (!value || value.startsWith("-")) {
    return "Missing value for --provider";
  }
  if (!listProviderSlugs().includes(value as ProviderSlug)) {
    return `Unknown provider "${value}". Valid providers: ${listProviderSlugs().join(", ")}`;
  }
  return null;
}