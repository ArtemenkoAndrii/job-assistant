#!/bin/bash
# Merges the container-level Claude Code settings into the user settings in $CLAUDE_CONFIG_DIR.
# Keys from claude-settings.json win, so the sandbox cannot be switched off by an old settings file.
# These settings apply only inside the dev container, not to Claude Code on the host.
set -euo pipefail

CONFIG_DIR="${CLAUDE_CONFIG_DIR:-$HOME/.claude}"
MANAGED="/usr/local/share/devcontainer/claude-settings.json"
TARGET="$CONFIG_DIR/settings.json"

mkdir -p "$CONFIG_DIR"
if [ -f "$TARGET" ]; then
  jq -s '.[0] * .[1]' "$TARGET" "$MANAGED" > "$TARGET.tmp" && mv "$TARGET.tmp" "$TARGET"
else
  cp "$MANAGED" "$TARGET"
fi
echo "Claude Code settings: sandbox enabled, failIfUnavailable=true ($TARGET)"

# Git hooks from the repo (pre-commit secret scan)
git config core.hooksPath .githooks
echo "Git hooks: .githooks (gitleaks $(gitleaks version 2>/dev/null || echo missing))"

# Git over HTTPS to GitHub uses the agent's own gh token, not the host's credentials. VS Code
# injects a credential helper that forwards the host's personal Git login; `gh auth setup-git`
# adds a github.com-specific helper that resets that list, so the agent always pushes with its
# narrow token (docs/dev-environment.md). Skipped until `gh auth login` has been done once.
if gh auth status >/dev/null 2>&1; then
  gh auth setup-git
  echo "Git credentials for github.com: gh (agent token)"
else
  echo "Git credentials for github.com: run 'gh auth login' and 'gh auth setup-git' (docs/dev-environment.md)"
fi
