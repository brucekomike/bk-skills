# repo sanitize

`repo-sanitize` finds likely secrets and sensitive files in a Git repository. Scanning is
read-only. History rewriting is a separate, explicit, dry-run-first operation and never pushes.

## scan

```bash
python3 ~/.agents/skills/repo-sanitize/scripts/scan.py --history
python3 ~/.agents/skills/repo-sanitize/scripts/scan.py --history --pii
```

The scanner covers the working tree; `--history` adds all refs. `--pii` adds possible email
addresses, home paths and private IPs. Reports show masked values and a short fingerprint, not the
secret. A clean scan means **no known patterns were found**, not that the repo is safe.

## remediate and rewrite

Rotate every exposed credential first. Fix the current working tree using environment variables or
an ignored config file. If history contains a real secret and the user approves purging it:

```bash
python3 ~/.agents/skills/repo-sanitize/scripts/scan.py --history --emit-replace <file-outside-repo>
bash ~/.agents/skills/repo-sanitize/scripts/purge.sh --replace-file <file>   # dry run
bash ~/.agents/skills/repo-sanitize/scripts/purge.sh --replace-file <file> --apply
```

`--apply` requires a clean worktree, `git-filter-repo`, and makes a mirror backup before rewriting.
It removes the `origin` remote during history rewrite and **never pushes**. Rewritten history has
new commit IDs; old clones, forks, caches and PR refs may still contain the data. The user must
coordinate any force-push separately and delete both the replace file and backup after verifying
the purge. A history purge does not revoke a credential.

The skill is locally developed and is **not yet in the published bundle**.
