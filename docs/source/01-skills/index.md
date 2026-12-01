# skill reference

The bundle combines independent skills with the shared config loader. External skills are assembled
from the branches in `manifest.tsv`; `config-strap` is maintained in-tree in bk-skills.

| skill | purpose | bundle status | documentation |
| --- | --- | --- | --- |
| `mission-kickoff` | gather workspace context, goals and supervised task plan; optionally merge a finished worker branch | bundled | [mission kickoff](10-mission-kickoff.md) |
| `push` | workspace-level signal for asking before committing/pushing | bundled | [push](20-push.md) |
| `repo-sanitize` | scan sensitive data and, with approval, purge it from Git history | bundled | [repo sanitize](30-repo-sanitize.md) |
| `workspace-clean` | one-shot repo inventory followed by user-approved commit/merge/push actions | bundled | [workspace clean](40-workspace-clean.md) |
| `config-strap` | safely create per-workspace profiles and share Nextcloud credentials across apps | native; auto-included by builder | [config strap](60-config-strap.md) |
| `deck` | read and manage Nextcloud Deck boards and cards | bundled | [Deck, Collective and wiki skills](50-deck-and-wiki.md) |
| `collective` | manage Nextcloud Collectives wikis through OCS and WebDAV | bundled | [Deck, Collective and wiki skills](50-deck-and-wiki.md) |
| `wiki-read`, `wiki-search`, `wiki-category`, `wiki-edit`, `wiki-plan` | read, search, browse, edit and follow MediaWiki procedures | bundled | [Deck, Collective and wiki skills](50-deck-and-wiki.md) |

```{toctree}
:hidden:
:maxdepth: 2
10-mission-kickoff
20-push
30-repo-sanitize
40-workspace-clean
50-deck-and-wiki
60-config-strap
```
