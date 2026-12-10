#!/bin/sh
# text-forge bootstrap — the "existing repo" door.
#
# Read it before running (piping straight into sh is a habit, not a requirement):
#   curl -fsSL https://raw.githubusercontent.com/shared-goals/text-forge/main/scripts/install.sh | less
#
# What it does:
#   1. installs uv (user-level, no sudo) if it is not on PATH
#   2. installs/upgrades the sg-text-forge CLI via `uv tool`
#   3. runs `text-forge install` as a DRY RUN in the current directory
#
# Nothing is written until you re-run the last step with --apply:
#   curl -fsSL .../scripts/install.sh | sh -s -- --apply
#
# EPUB generation needs pandoc; the site alone does not. The script only warns
# about pandoc — installing it is your package manager's job, not a pipe's.

set -eu

# 1. uv (user-level, no sudo)
if command -v uv >/dev/null 2>&1; then
    echo "ok       uv $(uv --version 2>/dev/null || echo)"
else
    echo "install  uv (user-level, no sudo)"
    curl -LsSf https://astral.sh/uv/install.sh | sh
    case ":$PATH:" in
        *":$HOME/.local/bin:"*) ;;
        *) PATH="$HOME/.local/bin:$PATH" ;;
    esac
    export PATH
    command -v uv >/dev/null 2>&1 || {
        echo "error    uv installed but not on PATH — restart your shell and re-run"
        exit 1
    }
fi

# 2. sg-text-forge CLI in its own isolated env (idempotent)
echo "install  sg-text-forge (uv tool)"
uv tool install --upgrade sg-text-forge

case ":$PATH:" in
    *":$HOME/.local/bin:"*) ;;
    *) PATH="$HOME/.local/bin:$PATH" ;;
esac
export PATH
command -v text-forge >/dev/null 2>&1 || {
    echo "error    text-forge not on PATH — restart your shell and run: text-forge install"
    exit 1
}

# 3. pandoc — EPUB only
if command -v pandoc >/dev/null 2>&1; then
    echo "ok       $(pandoc --version | head -n1)"
else
    echo "warn     pandoc missing — EPUB needs it (site alone works); https://pandoc.org/installing.html"
fi

# 4. dry run in the current directory (args pass through: | sh -s -- --apply)
echo
text-forge install "$@"
