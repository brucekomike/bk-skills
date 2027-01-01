# Workspace profile templates

These are templates only. Never fill them with guessed paths or real credentials from a prompt.
Ask the owner for the exact workspace and selected apps. Use a sibling `.credentials.sh` so multiple
Nextcloud app profiles can share one site secret.

## Shared Nextcloud credentials

File: `<workspace-root>/.config/.credentials.sh` (mode 600)

```bash
NC_MAIN=("https://cloud.example" "<username>" "<Nextcloud-app-password>" "nil")
# Optional separate site:
# NC_HOME=("https://nextcloud.example" "<username>" "<app-password>" "nil")
```

`nil` means no proxy. Keep secrets out of Git and chat. If this file is shared by Deck and Collective,
the Nextcloud user/app password must have access to both apps; Collective additionally needs Files
access for its WebDAV page content.

## Collective app profile

File: `<workspace-root>/.config/.collective-skill.sh` (mode 600)

```bash
source "$(dirname "${BASH_SOURCE[0]}")/.credentials.sh"
COLLECTIVE_MAIN=("${NC_MAIN[@]}")
COLLECTIVE_SITE=main
```

Collective is included in the bk-skills bundle. A workspace config can be prepared when the skill is
installed; real API access is a separate test the user must request.

## Deck app profile

File: `<workspace-root>/.config/.deck-skill.sh` (mode 600)

```bash
source "$(dirname "${BASH_SOURCE[0]}")/.credentials.sh"
DECK_MAIN=("${NC_MAIN[@]}")
DECK_SITE=main
```

## MediaWiki profile (separate service and secret)

File: `<workspace-root>/.config/.mw-skills.sh` (mode 600)

```bash
MW_MAIN=("https://wiki.example/w/" "<Bot@BotPassword>" "<MediaWiki-BotPassword>" "nil")
MW_SITE=main
```

Do not use the Nextcloud app password for MediaWiki. The `MW_` profile is for a MediaWiki URL and
BotPassword; only the MediaWiki edit skill needs it.

## Mission kickoff and git-policy

- Build `.config/.mission-kickoff.sh` from the source repo's `config.sh.example`, filling only paths
  the owner supplied or verified. Keep `MK_MERGE="ask"` unless they explicitly choose `auto`.
- When `.config/.git-policy.sh` (legacy `.config/.push.sh`) does not exist, include it in the
  setup plan with safe defaults (`COMMIT_MODE="ask"`, `MERGE_MODE="ask"`, `PUSH_MODE="ask"`,
  `SANITIZE_MODE="auto"`). Note explicitly that creating the file enables the `git-policy` skill;
  any `auto` mode needs an explicit choice from the owner.
- Never couple `COMMIT_MODE`, `MERGE_MODE` (`MK_MERGE`), `PUSH_MODE`, and `SANITIZE_MODE`.
