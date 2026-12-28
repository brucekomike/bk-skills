---
name: kore-deck
description: Manage local workspace-scoped Kanban boards stored in <Workspace>/.local/kore-deck/kanban.json, sharing the exact JSON schema used by the Kore desktop app's KanbanManager. Supports boards, stacks, cards, labels, workspace scoping, done toggle independent of stack, atomic writes, and Nextcloud Deck-style commands with zero external dependencies.
compatibility: Requires Python 3 (stdlib only) or Bash wrapper. No network calls or credentials required.
---

# kore-deck — Local Kanban Boards

Manage local Kanban boards directly inside a workspace at:

```text
<Workspace>/.local/kore-deck/kanban.json
```

The JSON format (`{ "version": 1, "boards": [...] }`) matches `kore/src/KanbanManager.cpp` so both this CLI skill and the **Kore** desktop app (`Kanban (K)`) read and write the same file cleanly.

## Store resolution order

1. `--store <path>` (explicit flag, placed before or after subcommand)
2. `KORE_DECK_STORE` environment variable
3. `<--workspace>/.local/kore-deck/kanban.json` (when `--workspace <path>` is passed)
4. Walk up from the current working directory looking for an existing `.local/kore-deck/kanban.json`
5. Else walk up from the current working directory looking for the nearest `.config/` or `.git/` directory and use `<root>/.local/kore-deck/kanban.json`
6. Else `<cwd>/.local/kore-deck/kanban.json`

## Safety & non-destructive conventions

- **Atomic saves**: writes to a temporary file in the same directory and replaces via `os.replace`.
- **Corrupt JSON protection**: invalid or non-object JSON exits non-zero and **never overwrites** the file.
- **Case-insensitive lookup**: boards, stacks, and labels match by ID or title (case-insensitive).
- **Keep current value**: pass `-` on update commands to leave a field unchanged.
- **Clear optional fields**: pass `none` to clear `dueDate` (card) or `workspacePath` (board).
- **Independent completion**: `done` / `undone` toggles completion and `completedAt` independently of which stack a card sits in.
- **Explicit deletes**: `delete-board`, `delete-card`, and `delete-label` require `--yes`. Prefer archiving (`update-board ... 1`, `archive-stack`).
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

Add `--json` to any read command for structured JSON output. Add `--store <path>` or `--workspace <path>` to target a specific store/workspace.

## Command reference

### Store & workspace hint

| Command | Description |
| --- | --- |
| `path` | Print the resolved `kanban.json` path |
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

## Kore desktop app integration

Open **Kore** and press `K` (or click **Kanban (K)** in the toolbar). Kore uses the same `<Workspace>/.local/kore-deck/kanban.json` file; press `Ctrl+R` inside Kore's Kanban dialog to reload edits made by `kore-deck` from the command line.
