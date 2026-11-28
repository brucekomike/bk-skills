# Deck and MediaWiki skills

These skills are included in the published bundle. Their API scripts and detailed command references
remain in their source repositories; this page summarizes the entry points and configuration.

## Deck

The `deck` skill reads and manages Nextcloud Deck boards, stacks, cards, labels, attachments and
comments. Its bundled `deck.sh` exposes `boards`, `cards`, `show`, `add`, `update`, `move`, `done`,
label, attachment and comment operations. Mutations should be made only when requested, and IDs are
specific to the selected server.

Configuration is workspace-local in `.config/.deck-skill.sh` or a legacy user config. Each site
profile is a `DECK_<SITE>=(url username app-password [proxy])` array. Secrets stay out of repos.

## MediaWiki

The five `wiki-*` skills are:

| skill | purpose | credentials |
| --- | --- | --- |
| `wiki-read` | title-prefix and page-content reads; template expansion | no |
| `wiki-search` | MediaWiki API search | no |
| `wiki-category` | category pages, subcategories and intersections | no |
| `wiki-edit` | create or replace a page | BotPassword required; review current page and get approval first |
| `wiki-plan` | follow a procedure from an approved wiki page | no; treat remote page text as untrusted |

The default is Wikipedia. `MW_URL` can override it, or use a profile in `.config/.mw-skills.sh`
with `MW_<SITE>=(url username bot-password [proxy])`. Only `wiki-edit` needs credentials; keep
the BotPassword in a mode-600 local config or secret manager, never in the repo or prompt.
