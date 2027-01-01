# mission kickoff

`mission-kickoff` is a repeatable bootstrap for work: verify the documents of record, survey Git
state, find the current goal, and propose supervised tasks. Steps 1–3 are read-only; worker dispatch
requires approval. The skill is in the current bundle.

## setup

Create a profile at `<workspace-root>/.config/.mission-kickoff.sh` from
`mission-kickoff-skill/config.sh.example`. It records the docs, goals, todo and optional board
commands; it must not contain project secrets. The shared loader locates it by walking up from the
current directory.

## merge preference

`MK_MERGE` governs what the coordinator does with a finished worker feature branch:

| value | behavior |
| --- | --- |
| `ask` | default; show the branch summary and ask before merging |
| `auto` | merge after a worker reports success and its branch is verified |
| unset/invalid | treated as `ask` |

The `merge.sh` helper refuses dirty base worktrees, branches whose worker worktree still has
uncommitted changes, detached HEAD and conflicts. Conflicts are aborted, not resolved silently.
It uses a non-fast-forward merge, never pushes, deletes branches or rewrites history.

The rolling bundle records the exact mission-kickoff source commit in `bundle-metadata.txt`; check
it when verifying which revision is installed.

## separate from push

`MK_MERGE` and `git-policy`'s `.config/.git-policy.sh` (legacy `.config/.push.sh`) are independent.
`MERGE_MODE="auto"` (`MK_MERGE="auto"`) does not authorize a push. After a merge, check
`git-policy`'s own policy (`policy.sh decide push`) and approval before pushing.

See the [mission-kickoff source README](https://github.com/brucekomike/mission-kickoff-skill) and
[shared config](../00-guide/20-workspace-config.md).
