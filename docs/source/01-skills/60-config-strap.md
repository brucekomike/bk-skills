# config-strap

`config-strap` is a one-shot assistant skill for creating and reviewing workspace-level skill
profiles. It identifies the workspace, inventories existing config filenames without revealing
secrets, asks which profiles to set up, and writes only the exact files the user approved.

## Shared Nextcloud credentials

The suggested common file is `<workspace-root>/.config/.credentials.sh` with mode `600`. It can hold
one Nextcloud array, for example `NC_MAIN=(url username app-password proxy-or-nil)`. Deck and
Collective app profiles source that file and copy the array to `DECK_MAIN` or `COLLECTIVE_MAIN`, so
the secret is stored once. Collective also needs Files access because page bodies are transported
through WebDAV.

MediaWiki is a separate service: `MW_MAIN` must use its wiki URL and BotPassword, not the Nextcloud
array. `MK_MERGE` and the push skill's `.push.sh` preference are also independent; the latter's
file existence enables the push signal, so config-strap does not create it unless the user chooses.

The skill never asks for secrets in chat, overwrites an existing config without approval, or makes
live API requests. It leaves placeholders for the user to fill locally, uses mode `600`, and
proposes ignoring `.config/` if the workspace root is a Git repo.
