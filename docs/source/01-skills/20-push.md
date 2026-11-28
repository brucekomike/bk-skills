# push

The `push` skill uses a workspace file as a signal: `<workspace-root>/.config/.push.sh`. It is
designed for solo work on `main` or `master`, and stays quiet on other branches and in Git worktrees
used by parallel agents.

## signal and modes

```bash
bash ~/.agents/skills/push/scripts/push.sh on --root <workspace-root>
bash ~/.agents/skills/push/scripts/push.sh status
bash ~/.agents/skills/push/scripts/push.sh off
```

The file created by `on` defaults to:

```bash
PUSH_MODE="ask"              # ask | auto
PUSH_BRANCHES="main master"
PUSH_REMOTE="origin"
PUSH_WORKTREES="skip"
```

In `ask` mode, the agent summarizes the feature and waits for the user's yes before commit/push.
`auto` permits automatic commit and push for work the agent made, within the configured branches.
The script still refuses detached HEAD, missing remotes and credentialed remote URLs. It never
force-pushes.

This skill is locally developed and is **not yet in the published bundle**. Its setting is
independent of mission-kickoff's `MK_MERGE`; see [workspace config](../00-guide/20-workspace-config.md).
