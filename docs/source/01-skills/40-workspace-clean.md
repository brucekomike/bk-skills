# workspace clean

`workspace-clean` is a one-shot review of every Git checkout found under a named workspace. It
surveys working-tree paths, upstream state, local branches, worktrees and remotes, then asks what
the user wants to commit, merge and push.

```bash
python3 ~/.agents/skills/workspace-clean/scripts/scan.py <workspace-root>
```

The scanner is read-only: it does not stage, commit, merge, push or delete anything. It hides
credentialed remote URLs, prints paths/counts but no file contents or commit subjects, and reports
depth limits and skipped symlink/generated directories. The user should inspect excluded locations
if they may contain repos.

## approval order

1. **Commit:** exact repo, paths and message; stage only the selected paths.
2. **Merge:** exact source → target branches; stop for active worker worktrees, dirty trees or
   conflicts.
3. **Push:** exact branch → remote/ref; rescan after commits/merges and verify the remote.

Each operation is separately approved. This one-shot skill always asks, even if mission-kickoff's
`MK_MERGE` or the push skill is set to `auto`. It never deletes, stashes, resets, force-pushes or
rewrites history. A rejected or credentialed remote is a stop, never a reason to retry with another
destination.

The skill is locally developed and is **not yet in the published bundle**.
