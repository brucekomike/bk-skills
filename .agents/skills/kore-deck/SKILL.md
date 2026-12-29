---
name: kore-deck
description: Manage local workspace-scoped Kanban boards (`kanban.json`) and multi-repo project plans (`projects.json`) stored in <Workspace>/.local/kore-deck/, sharing the exact JSON schemas used by the Kore desktop app's KanbanManager and ProjectPlanManager. Supports boards, stacks, cards, labels, projects, repos, specs, versions, milestones, features, schedules, Markdown export, card links, atomic writes, and zero external dependencies.
compatibility: Requires Python 3 (stdlib only) or Bash wrapper. No network calls or credentials required.
---

# kore-deck — Local Kanban Boards & Multi-Repo Project Plans

Manage local Kanban boards and multi-repo project plans directly inside a workspace at:

```text
<Workspace>/.local/kore-deck/kanban.json
<Workspace>/.local/kore-deck/projects.json
<Workspace>/.local/kore-deck/specs/<project-slug>/<spec-slug>.md   # optional local Markdown specs
```

The Kanban JSON format (`{ "version": 1, "boards": [...] }`) matches `kore/src/KanbanManager.cpp` and the Projects JSON format (`{ "version": 1, "projects": [...] }`) matches `kore/src/ProjectPlanManager.cpp`, so both this CLI skill and the **Kore** desktop app (`Kanban (K)` and `Projects (M)`) read and write the same files cleanly.

## Store resolution order

### `kanban.json`
1. `--store <path>` (explicit flag, placed before or after subcommand)
2. `KORE_DECK_STORE` environment variable
3. `<--workspace>/.local/kore-deck/kanban.json` (when `--workspace <path>` is passed)
4. Walk up from the current working directory looking for an existing `.local/kore-deck/kanban.json`
5. Else walk up from the current working directory looking for the nearest `.config/` or `.git/` directory and use `<root>/.local/kore-deck/kanban.json`
6. Else `<cwd>/.local/kore-deck/kanban.json`

### `projects.json`
1. `--projects-store <path>` (explicit flag, placed before or after subcommand)
2. `KORE_DECK_PROJECTS_STORE` environment variable
3. Sibling `projects.json` next to explicit `--store <path>` or `KORE_DECK_STORE`
4. `<--workspace>/.local/kore-deck/projects.json` (when `--workspace <path>` is passed)
5. Walk up from CWD for existing `.local/kore-deck/projects.json`, else sibling next to existing `.local/kore-deck/kanban.json`, else nearest `.config/` or `.git/`, else `<cwd>/.local/kore-deck/projects.json`

## Safety & non-destructive conventions

- **Atomic saves**: writes to a temporary file in the same directory and replaces via `os.replace`.
- **Corrupt JSON protection**: invalid or non-object JSON in either `kanban.json` or `projects.json` exits non-zero and **never overwrites** the file.
- **Backward-compatible card links**: cards support 5 optional link fields (`projectId`, `versionId`, `milestoneId`, `featureId`, `repoId`). Empty link fields are **omitted** from serialized JSON so unlinked/legacy cards retain the exact original 9 keys.
- **Case-insensitive lookup**: boards, stacks, labels, projects (by ID, slug, or name), repos, specs, versions, milestones, and features match case-insensitively.
- **Referential cleanup on delete**:
  - `remove-repo` strips the repo ID from `specs[].repoIds`, `features[].repoIds`, and `versions[].repoRefs`.
  - `delete-version` clears `versionId` on specs, milestones, and features.
  - `delete-milestone` clears `milestoneId` on features.
  - `delete-spec` clears `specId` on features.
  - `project-unlink-board` removes the board ID from `boardIds` and clears `defaultBoardId` if equal.
- **Keep current value**: pass `-` on legacy Kanban update commands to leave a field unchanged; on project commands omit the flag.
- **Clear optional fields**: pass `none` to clear `dueDate` (card/milestone/feature), `startDate`, `releaseDate`, `workspacePath`, or optional link IDs (`--version none`, `--milestone none`, `--spec none`, `--board none`, `--repo none`).
- **Independent completion**: `done` / `undone` toggles completion and `completedAt` independently of which stack a card sits in.
- **Explicit deletes**: all `delete-*` commands and `remove-repo` require `--yes`. Prefer archiving (`update-board ... 1`, `update-project ... --archive 1`, `archive-stack`).
- **Read-only hint**: `hint` parses `MK_TASK_BOARD_NAME` from `<workspace>/.config/.mission-kickoff.sh` without executing shell code.

## Running the CLI

Via Python directly (cross-platform, recommended on Windows — use `python` if
`python3` is only the Microsoft Store alias stub):

```bash
python3 ~/.agents/skills/kore-deck/scripts/kore_deck.py <command> [args...]
# or on Windows:
python ~/.agents/skills/kore-deck/scripts/kore_deck.py <command> [args...]
```

Or via the wrapper (Git Bash / cmd.exe), which probes for a working interpreter
(`python3`, `python`, then `py -3`):

```bash
~/.agents/skills/kore-deck/scripts/kore-deck.sh <command> [args...]
```

Add `--json` to any read command for structured JSON output. Add `--store <path>`, `--projects-store <path>`, or `--workspace <path>` to target a specific store/workspace.

## Command reference

### Store & workspace hint

| Command | Description |
| --- | --- |
| `path` | Print the resolved `kanban.json` path |
| `projects-path` | Print the resolved `projects.json` path |
| `hint [--workspace <path>]` | Read `MK_TASK_BOARD_NAME` from `.config/.mission-kickoff.sh` (read-only) |

### Boards

| Command | Description |
| --- | --- |
| `boards [--workspace <path>\|--all] [--include-global] [--archived]` | List boards |
| `board <board>` | Show board summary with stacks and labels |
| `create-board <title> [color] [--workspace <path>] [--no-default-stacks]` | Create board (default stacks: `To-do`, `Doing`, `Done`) |
| `update-board <board> [title\|-] [color\|-] [archive:0\|1\|-] [--workspace <path>\|none]` | Update board metadata, archive state, or workspace assignment |
| `delete-board <board> --yes` | Permanently delete board and all its stacks/cards |

### Stacks

| Command | Description |
| --- | --- |
| `stacks <board> [archived]` | List stacks on a board |
| `stack <board> <stack>` | Show stack details and its cards |
| `create-stack <board> <title> [order]` | Create a new stack |
| `update-stack <board> <stack> [title\|-] [order\|-] [archive:0\|1\|-]` | Update stack title, order, or archive state |
| `archive-stack <board> <stack>` | Archive a stack |
| `unarchive-stack <board> <stack>` | Restore an archived stack |

### Cards

| Command | Description |
| --- | --- |
| `cards <board> [stack]` | List cards on a board (optionally filtered to one stack) |
| `show <board> <card>` | Show full card details |
| `add <board> <stack\|-> <title> [desc\|-] [duedate\|-]` | Add a card (`-` selects default stack: `To-do`/`Todo`/`Pending`/`Backlog`, else lowest `order`) |
| `update <board> <card> [title\|-] [desc\|-] [duedate\|-\|none]` | Update card fields (`none` clears `dueDate`) |
| `move <board> <card> <stack> [order]` | Move card to target stack and deterministically re-index orders |
| `done <board> <card>` | Mark card done (sets `completedAt`, keeps current stack) |
| `undone <board> <card>` | Mark card open (clears `completedAt`, keeps current stack) |
| `delete-card <board> <card> --yes` | Permanently delete a card |
| `assign-label <board> <card> <label>` | Assign a board-scoped label to a card |
| `unassign-label <board> <card> <label>` | Remove a label from a card |

### Labels (board-scoped)

| Command | Description |
| --- | --- |
| `labels <board>` | List labels on a board |
| `label <board> <label>` | Show a single label |
| `create-label <board> <title> [color]` | Create a label (default color `31CC7C`) |
| `update-label <board> <label> [title\|-] [color\|-]` | Update label title or color |
| `delete-label <board> <label> --yes` | Delete label and strip its ID from all cards on the board |

### Multi-repo Projects (`projects.json`)

| Command | Description |
| --- | --- |
| `projects [--archived]` | List projects |
| `project <project>` | Show project summary, linked boards, counts, and progress |
| `create-project <name> [--slug <s>] [--description <d>] [--status <s>] [--color <hex>] [--with-board]` | Create a project (`--with-board` creates & links a default Kanban board) |
| `update-project <project> [--name <n>] [--slug <s>] [--description <d>] [--status <s>] [--color <hex>] [--archive 0\|1] [--workspace <p\|none>]` | Update project fields |
| `delete-project <project> --yes` | Permanently delete a project |
| `project-link-board <project> <board> [--default]` | Link an existing Kanban board to a project |
| `project-unlink-board <project> <board>` | Unlink a board (clears `defaultBoardId` if equal) |
| `project-export <project> [--output <path>] [--include-cards]` | Export project plan and schedule as Markdown |

Normalized status values (lowercase):
- `project.status`: `planning` \| `active` \| `on_hold` \| `completed` \| `archived` (default `active`)
- `spec.status`: `draft` \| `active` \| `approved` \| `deprecated` (default `draft`)
- `version.status`: `planned` \| `in_progress` \| `released` \| `archived` (default `planned`)
- `milestone.status`: `planned` \| `active` \| `completed` \| `blocked` (default `planned`)
- `feature.status`: `proposed` \| `planned` \| `in_progress` \| `done` \| `blocked` \| `cut` (default `planned`)
- `feature.priority`: `low` \| `medium` \| `high` \| `critical` (default `medium`)

### Repos

| Command | Description |
| --- | --- |
| `repos <project>` | List repositories linked to a project |
| `add-repo <project> <name> <path> [--role <r>] [--branch <b>] [--notes <n>]` | Add a repository |
| `update-repo <project> <repo> [--name <n>] [--path <p>] [--role <r>] [--branch <b>] [--notes <n>]` | Update repository metadata |
| `remove-repo <project> <repo> --yes` | Remove repo and strip its ID from specs, features, and version `repoRefs` |

### Specs (with optional local `.md` files)

| Command | Description |
| --- | --- |
| `specs <project> [--version <v>] [--status <s>]` | List specs |
| `spec <project> <spec> [--load-file]` | Show spec details (`--load-file` reads disk `.md` when stored `content` is empty) |
| `create-spec <project> <title> [--status <s>] [--file-path <p>] [--create-file] [--summary <s>] [--content <txt>] [--content-file <p>] [--version <v>] [--repo <r>]...` | Create spec (`--create-file` creates `.local/kore-deck/specs/<project-slug>/<spec-slug>.md`) |
| `update-spec <project> <spec> [--title <t>] [--status <s>] [--file-path <p\|none>] [--summary <s>] [--content <txt>] [--content-file <p>] [--write-file] [--version <v\|none>] [--repo <r>]... [--clear-repos]` | Update spec (`--write-file` writes `content` back to `filePath`) |
| `delete-spec <project> <spec> --yes` | Delete spec and clear `specId` on features |

### Versions & Milestones

| Command | Description |
| --- | --- |
| `versions <project> [--status <s>]` | List versions |
| `create-version <project> <name> [--status <s>] [--start YYYY-MM-DD] [--release YYYY-MM-DD] [--summary <s>] [--repo-ref repo=ref]... [--order <n>]` | Create version with repeatable `--repo-ref` tags/branches |
| `update-version <project> <version> [--name <n>] [--status <s>] [--start <d\|none>] [--release <d\|none>] [--summary <s>] [--repo-ref repo=ref]... [--clear-repo-refs] [--order <n>]` | Update version |
| `delete-version <project> <version> --yes` | Delete version and clear `versionId` on specs, milestones, and features |
| `milestones <project> [--version <v>] [--status <s>]` | List milestones |
| `create-milestone <project> <title> [--description <d>] [--version <v>] [--status <s>] [--start YYYY-MM-DD] [--due YYYY-MM-DD] [--order <n>]` | Create milestone |
| `update-milestone <project> <milestone> [--title <t>] [--description <d>] [--version <v\|none>] [--status <s>] [--start <d\|none>] [--due <d\|none>] [--order <n>]` | Update milestone |
| `delete-milestone <project> <milestone> --yes` | Delete milestone and clear `milestoneId` on features |

### Features, Card Links & Schedule

| Command | Description |
| --- | --- |
| `features <project> [--version <v>] [--milestone <m>] [--repo <r>] [--status <s>] [--priority <p>]` | List features |
| `create-feature <project> <title> [--description <d>] [--status <s>] [--priority <p>] [--version <v>] [--milestone <m>] [--spec <s>] [--repo <r>]... [--board <b>] [--start YYYY-MM-DD] [--due YYYY-MM-DD] [--order <n>] [--create-card [stack]]` | Create feature (optionally creating a linked Kanban card) |
| `update-feature <project> <feature> [--title <t>] [--description <d>] [--status <s>] [--priority <p>] [--version <v\|none>] [--milestone <m\|none>] [--spec <s\|none>] [--repo <r>]... [--clear-repos] [--board <b\|none>] [--start <d\|none>] [--due <d\|none>] [--order <n>]` | Update feature |
| `delete-feature <project> <feature> --yes` | Delete feature |
| `feature-to-card <project> <feature> [--board <b>] [--stack <s>]` | Create a linked Kanban card from an existing feature and record its ID in `feature.cardIds` |
| `link-card <project> <board> <card> [--version <v\|none>] [--milestone <m\|none>] [--feature <f\|none>] [--repo <r\|none>] [--unlink]` | Link or unlink an existing Kanban card with a project |
| `schedule <project> [--version <v>] [--include-cards] [--overdue]` | Show chronological timeline across versions, milestones, features, and optionally linked cards |

## Kore desktop app integration

Open **Kore** and press:
- `K` (or click **Kanban (K)**) for boards in `<Workspace>/.local/kore-deck/kanban.json`
- `M` (or click **Projects (M)**) for multi-repo project planning in `<Workspace>/.local/kore-deck/projects.json`

Press `Ctrl+R` inside either dialog to reload edits made by `kore-deck` from the command line.
