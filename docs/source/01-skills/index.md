# skill reference

The bundle combines independent skills with the shared config loader. The table distinguishes
what is currently in the published bundle from skills built locally but not yet published.

| skill | purpose | bundle status | documentation |
| --- | --- | --- | --- |
| `mission-kickoff` | gather workspace context, goals and supervised task plan; optionally merge a finished worker branch | bundled; `MK_MERGE` update pending release | [mission kickoff](10-mission-kickoff.md) |
| `push` | workspace-level signal for asking before committing/pushing | pending publication | [push](20-push.md) |
| `repo-sanitize` | scan sensitive data and, with approval, purge it from Git history | pending publication | [repo sanitize](30-repo-sanitize.md) |
| `workspace-clean` | one-shot repo inventory followed by user-approved commit/merge/push actions | pending publication | [workspace clean](40-workspace-clean.md) |
| `deck` | read and manage Nextcloud Deck boards and cards | bundled | [Deck and wiki skills](50-deck-and-wiki.md) |
| `wiki-read`, `wiki-search`, `wiki-category`, `wiki-edit`, `wiki-plan` | read, search, browse, edit and follow MediaWiki procedures | bundled | [Deck and wiki skills](50-deck-and-wiki.md) |
| `collective` | Nextcloud Collectives client | excluded from v1 pending end-to-end testing | — |

```{toctree}
:hidden:
:maxdepth: 2
10-mission-kickoff
20-push
30-repo-sanitize
40-workspace-clean
50-deck-and-wiki
```
