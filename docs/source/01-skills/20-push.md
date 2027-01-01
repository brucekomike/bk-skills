# git-policy (formerly push)

The `git-policy` skill uses a workspace file as a signal: `<workspace-root>/.config/.git-policy.sh`
(with legacy fallback to `.config/.push.sh`). It governs `commit`, `merge`, `push`, and `sanitize`
behavior across repos under that workspace root, and stays quiet inside secondary Git worktrees
used by parallel agents when `POLICY_WORKTREES="skip"`.

## signal and modes

```bash
bash ~/.agents/skills/git-policy/scripts/policy.sh on --root <workspace-root>
bash ~/.agents/skills/git-policy/scripts/policy.sh status
bash ~/.agents/skills/git-policy/scripts/policy.sh off
```

The file created by `on` defaults to:

```bash
COMMIT_MODE="ask"              # ask | auto
MERGE_MODE="ask"               # ask | auto
PUSH_MODE="ask"                # ask | auto (default: ask)
SANITIZE_MODE="auto"           # auto | ask | skip
SANITIZE_SKIP_REPOS=""
POLICY_BRANCHES="main master"  # push signal applies on these branches only
POLICY_REMOTE="origin"
POLICY_WORKTREES="skip"
```

In `ask` mode, the agent summarizes changes and waits for the user's yes before acting.
`auto` permits automatic execution for the enabled mode only. The script still refuses detached
HEAD, missing remotes and credentialed remote URLs, and never force-pushes.

Each mode is independent; see [workspace config](../00-guide/20-workspace-config.md).
