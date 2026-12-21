#!/usr/bin/env bash
# Installs Claude Code and its managed settings in the librarian's VM, which never reaches the
# download host. The devbox fetches the release PA_LIBRARIAN_CLAUDE_VERSION pins (its manifest,
# the manifest's signature and the linux-x64 binary) into PA_CLAUDE_CACHE, checks the signature
# against Anthropic's key by its fingerprint and the binary against the manifest's checksum,
# then pushes the binary to /usr/local/bin/claude and the managed settings to
# /etc/claude-code/, both owned by root, so the librarian can't replace either. The VM is started
# for this and stopped after. update.sh --vm librarian snapshots the VM first, then runs this.
set -euo pipefail
source "$(dirname "$0")/lib.sh"
select_vm librarian

install_fenced_claude "$PA_LIBRARIAN_CLAUDE_VERSION" "$PA_LIBRARIAN_MANAGED_SETTINGS"
