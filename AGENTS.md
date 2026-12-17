# Contributor instructions

## Branch naming

All agents: name new branches `[type-of-modification]/[what-you-modified]`, for
example `fix/ssh-lab-connection`, never `codex/` or another agent prefix. The
[branch check](scripts/check_branch_name.py) enforces the format on PRs.

For docs, examples, user-facing text and comments, use the [docs skill](.agents/skills/odessy-docs/SKILL.md). Verify the contributor's path from first run to the right file and test. Keep the roadmap focused on one dependable workflow.

For feature, bug, dependency or release changes, follow [release verification](docs/release-verification.md) and affected nested instructions. Verify the actual installed behavior in an isolated candidate, preserve user data and settings, and distinguish checked artifacts from unavailable hardware or provider checks. Source previews do not qualify installers.

Do not push, publish, merge, or change the user's installation without authorization.
