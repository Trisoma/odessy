---
name: odessy
description: Use when preparing or reviewing an Odessy contribution.
---

# Contribute to Odessy

Follow the [repository branch naming rule](AGENTS.md#branch-naming) for every new branch.

Use [CONTRIBUTING.md](CONTRIBUTING.md) for the reviewed `develop` base, focused changes, compatibility checks and handoff. Preserve unrelated work; do not rewrite shared branches, resolve another owner's conflict, push directly to `main` or `develop`, or handle a pull request without maintainer authorization. Never approve your own changes.

Get maintainer approval before changing core orchestration, model/tool interfaces, MCP, policy, sandbox or filesystem boundaries, inference hot paths, or benchmark methods and reference results. Justify new dependencies and architecture changes. Preserve public compatibility unless the task explicitly permits a break.

Check the full diff before handoff. Report what changed, what ran, failures and evidence gaps, and the commit if one was made. Do not include secrets or machine-local artifacts.
