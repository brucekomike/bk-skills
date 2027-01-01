---
name: config-strap
description: Set up or review Agent Skill profiles for one workspace. Identify the workspace root, choose the skill configs to create, share Nextcloud credentials through .config/.credentials.sh, validate config safely, and preserve existing settings. Use when the user asks to configure a workspace, set up skill config, connect Deck/Collective/MediaWiki, initialize mission-kickoff or enable the workspace push signal.
compatibility: Requires Bash 4+ (Git Bash on Windows) and the bk-skills shared loader. Writes only the explicitly approved workspace config files and, if approved, a .gitignore entry. No API or network calls.
---

# Workspace config setup

One-shot setup for **one named workspace**. Inventory first, propose exact files and settings,
wait for approval, then write only what was approved. This skill creates configuration structure,
not credentials, and never commits or pushes.

## 1. Identify the workspace root

- Use a root the user named.
- If they say "this workspace", check the current path for an unambiguous workspace marker such as
  `.config/.mission-kickoff.sh` or `.config/.git-policy.sh` (or legacy `.config/.push.sh`).
- If there is no marker, or more than one plausible root, ask. Do not guess from `$HOME`, the Git
  root, or the nearest directory named `Workspace`.

## 2. Inspect without exposing secrets

Check installed skill directories under `~/.agents/skills/` and filenames under the selected root's
`.config/`. Report only which files exist, their modes, and which expected skill profiles are
missing. **Never `cat`, print, or paste `.credentials.sh` or another credential-bearing file.**
Don't source an unfamiliar config just to inspect it.

For each installed/configurable skill, explain the proposed file:

| purpose | workspace file | notes |
| --- | --- | --- |
| shared Nextcloud auth | `.config/.credentials.sh` | one `NC_<SITE>` array, mode 600; only if the user wants it |
| Deck | `.config/.deck-skill.sh` | maps selected `NC_<SITE>` arrays to `DECK_<SITE>` |
| Collectives | `.config/.collective-skill.sh` | maps selected `NC_<SITE>` arrays to `COLLECTIVE_<SITE>`; only if Collective is installed |
| MediaWiki | `.config/.mw-skills.sh` | separate `MW_<SITE>` BotPassword profiles, not Nextcloud credentials |
| mission-kickoff | `.config/.mission-kickoff.sh` | docs/goals/todo paths must come from the user or verified workspace docs |
| git-policy | `.config/.git-policy.sh` | **file existence turns the policy on**; `COMMIT_MODE`, `MERGE_MODE`, `PUSH_MODE` (default `ask`), `SANITIZE_MODE` |

## 3. Ask for the exact setup

Before writing, show a plan that **defaults to creating every missing config file** in the table
above (leaving any existing file untouched). List each filename to be created, which existing files
will be preserved, selected site aliases, values that will remain placeholders, proposed
permissions (`600`), and any `.gitignore` edit. Ask the user to approve that exact plan (they may
remove any file they do not want created).

For `.config/.git-policy.sh`, include it in the default plan whenever it is missing, using safe
defaults (`COMMIT_MODE="ask"`, `MERGE_MODE="ask"`, `PUSH_MODE="ask"`, `SANITIZE_MODE="auto"`), and
call out explicitly that its existence turns the git policy on in `ask` mode.

Never ask the user to paste an app password, token, or BotPassword into chat. Put placeholders in
the local template and ask the user to fill them in with their local editor or secret manager.

### Shared Nextcloud profile

Deck and Collective can reuse one Nextcloud site profile. The shared file holds the values once;
each app profile makes a Bash array copy with its own prefix:

```bash
# .config/.credentials.sh (mode 600; values are placeholders until user-filled)
NC_MAIN=("https://cloud.example" "<username>" "<Nextcloud-app-password>" "nil")
```

```bash
# .config/.deck-skill.sh
source "$(dirname "${BASH_SOURCE[0]}")/.credentials.sh"
DECK_MAIN=("${NC_MAIN[@]}")
DECK_SITE=main
```

```bash
# .config/.collective-skill.sh (only if Collective is installed)
source "$(dirname "${BASH_SOURCE[0]}")/.credentials.sh"
COLLECTIVE_MAIN=("${NC_MAIN[@]}")
COLLECTIVE_SITE=main
```

Use the **array copy** form, not scalar assignment like `DECK_MAIN=$NC_MAIN`; Bash arrays need
`("${NC_MAIN[@]}")`. A shared Nextcloud app password must have the access both apps need. Collective
reads/writes page files over WebDAV and therefore needs Files access. Separate app passwords reduce
the impact and scope of revocation; explain this tradeoff and let the user choose.

The Collective source uses the shared loader and `COLLECTIVE_<SITE>` arrays. Collective is included
in the bk-skills bundle when its manifest source resolves successfully.

### MediaWiki is a separate service

Do not map `NC_MAIN` to `MW_MAIN`. `MW` is MediaWiki, not a Nextcloud app; it needs the wiki URL and,
for editing, a MediaWiki BotPassword. Keep its credentials in `.config/.mw-skills.sh` (or its own
secret source), with a separate site array such as:

```bash
MW_MAIN=("https://wiki.example/w/" "Bot@BotPassword" "<MediaWiki-BotPassword>" "nil")
```

### Git policy preferences

- Include `.config/.git-policy.sh` in the default setup plan whenever it does not already exist
  (its **existence enables** the workspace git policy, so call this out in the plan).
- `PUSH_MODE="ask"` is the default and must stay `ask` unless the user explicitly chooses `auto`.
- `COMMIT_MODE="ask"` and `MERGE_MODE="ask"` are the safe defaults; `auto` may be set independently.
- `SANITIZE_MODE="auto"` runs `repo-sanitize` scans before commit/push; list full-private repos in
  `SANITIZE_SKIP_REPOS` to exempt them.
- Keep `COMMIT_MODE`, `MERGE_MODE`, `PUSH_MODE`, and `SANITIZE_MODE` independent. Never infer one from another.
- Do not fill mission paths, goals, boards, or forge settings by guessing. Ask or use verified
  project documentation.

## 4. Protect and validate the files

- Never overwrite an existing profile or `.credentials.sh`. Show that it exists and ask before
  changing it; preserve a backup if the user approves an edit.
- Create `.config/` files with mode `600`. If the workspace root is a Git repo, propose adding
  `.config/` to `.gitignore`; do this only as part of the approved plan. If `.gitignore` exists,
  append only the missing rule and preserve its other contents.
- Validate syntax with `bash -n` without sourcing/printing credential values. Check file modes and
  show `collective.sh sites`, `deck.sh sites`, `merge.sh policy`, or `policy.sh status` only when
  those checks are relevant and the user approves the validation plan. These checks should not
  make network calls; stop if a chosen command would.
- Finish with the files created/left unchanged, their modes, and any user-filled placeholders still
  required. Do not claim a live API connection succeeded unless the user explicitly asked for and
  approved a live test.

## Boundaries

- No writes before the user approves the exact plan.
- No real secrets in chat, output, commits, or this skill's files.
- No API calls, server login, commits, pushes, merges, or changes to skills outside the selected
  workspace setup.
- A `.git-policy.sh` file and credentials files are different things; never create one as
  an accidental side effect of another.
