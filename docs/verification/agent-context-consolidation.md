# Agent-context consolidation record

The [disposition ledger](agent-context-dispositions.csv) records the practical
review of all 93 agent-facing files inventoried at `fe391f0`. It records one
decision and reason per file, not a proof of every statement. **42** were kept,
**16** shortened, **28** consolidated, **none** removed, and **7** deferred.
Their combined normalized size fell from **637,218** to **555,150** bytes,
excluding this record and the ledger. That is a documentation measurement, not
an estimate of agent prompt savings.

The follow-up did not change production code. It removed duplicate standalone
invocations of three test modules from the lint and Docs workflows; the Python
suite still collects those tests, and the workflows still check the actual
branch, Dart boundaries, and translated shell blocks. Keep the agent reference,
setup receipt, and generated reference checks because they protect live links,
release integrity, and runtime defaults respectively. Keep the route inventory
because the desktop API guide uses it to inspect actual registered routes.

The original one-task, blinded DeepSeek Flash experiment is closed as
inconclusive. Three attempts per condition produced probe scores of `0, 0, 0`
for full text, `0, 0, 0` for domain-only, and `0, 0, 8` (out of 8) for minimal
text. All nine reached the turn cap; only the last produced a patch. Transcript
replay checked exposure and distinguished opening a file from seeing its name.
No independent judge ran. These results do not establish a general agent or
context-window benefit and were not used to remove documents.

The ledger names the deferrals: four files with possible handoff worker overlap
(the historical handoff note, collaboration reference, API contract, and stdio
worker guide), plus device job compatibility, release build recipes, and SSH
runtime ownership. Those paths were not changed in this follow-up.
