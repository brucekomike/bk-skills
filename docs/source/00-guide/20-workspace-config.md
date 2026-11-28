# shared workspace configuration

`skill-config/loader.sh` is installed as `~/.config/skill-config/loader.sh`. Skills that use it
resolve configuration based on the directory you are working in: a workspace has one `.config/`
directory, with one hidden file per skill.

## resolution order

For `skillconf_find PREFIX`, first match wins:

1. an explicit `PREFIX_CONFIG` (MediaWiki uses `MW_SKILLS_CONFIG`);
2. nearest `<workspace-root>/.config/.<skill-name>.sh` walking upward from the current directory;
3. legacy `./config.sh`;
4. legacy `~/.config/<skill-name>/config.sh`.

The file at `<root>/.config/` carries its own workspace root; it is not repeated inside the file.
For `mission-kickoff`, the marker is `.config/.mission-kickoff.sh`; for the push skill it is
`.config/.push.sh`. The push skill intentionally treats only its workspace marker (or explicit
`PUSH_CONFIG`) as a signal; legacy fallbacks do not turn pushing on.

## skill profiles

| skill | workspace config | setting / values |
| --- | --- | --- |
| `mission-kickoff` | `.config/.mission-kickoff.sh` | `MK_*`, including `MK_MERGE="ask"` or `"auto"` |
| `push` | `.config/.push.sh` | file existence is the signal; `PUSH_MODE="ask"` or `"auto"` |
| `deck` | `.config/.deck-skill.sh` | `DECK_<SITE>=(url user app-password [proxy])` |
| MediaWiki skills | `.config/.mw-skills.sh` | `MW_<SITE>=(url user bot-password [proxy])` |
| `workspace-clean` | no profile; workspace root is passed to the read-only scanner | actions are always asked for in that run |
| `repo-sanitize` | no profile | operates on an explicit/current repository |

`MK_MERGE` and `PUSH_MODE` are deliberately independent. `MK_MERGE` decides if a finished
worker branch can be merged without asking; the push skill decides if the user must approve a push.
The one-shot `workspace-clean` workflow always asks and does not infer approval from either flag.

## credentials and safety

Deck and MediaWiki app passwords belong only in ignored, mode-600 local config or a secret manager;
never commit them or include them in prompts. For workspace profiles, keep `.config/` outside the
Git worktrees when possible. If the workspace root is itself a repository, add `.config/` to its
`.gitignore` and verify before committing.

The loader only reads and resolves profiles. It never writes config or executes profile commands.
