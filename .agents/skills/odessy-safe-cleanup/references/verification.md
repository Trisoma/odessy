# Cleanup verification

Start from the [contributor check map](../../../../CONTRIBUTING.md#run-the-relevant-checks)
and the affected [workflows](../../../../.github/workflows/). Run the same
focused case before and after the change. Capture the revision, dirty paths,
and commands; do not use a historical pass as the baseline.

For authority changes, start with the [authority verification](../../../../docs/reference/authority-boundary.mdx#authority-verification).
For package changes, use [release verification](../../../../docs/release-verification.md).
Use isolated fixtures, not actual credentials, provider accounts, or installed
state. An unused-code report cannot rule out dynamic or packaged consumers.

Record: candidate | static/dynamic/external/package consumers | replacement |
before/after result | coverage limits | retain/remove/defer. Incomplete evidence
means defer, not delete.
