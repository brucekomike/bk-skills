#!/usr/bin/env python3
"""kore-deck: local workspace-scoped Kanban CLI matching Kore's KanbanManager schema."""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import tempfile
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

SCHEMA_VERSION = 1
DEFAULT_BOARD_COLOR = "3b82f6"
DEFAULT_LABEL_COLOR = "31CC7C"
DEFAULT_ORDER = 999
REL_STORE_PATH = Path(".local") / "kore-deck" / "kanban.json"
PREFERRED_DEFAULT_STACKS = {"to-do", "todo", "pending", "backlog"}

_MK_BOARD_RE = re.compile(
    r"""^\s*(?:export\s+)?MK_TASK_BOARD_NAME\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s#]+))"""
)


class KoreDeckError(Exception):
    """Domain or I/O error surfaced cleanly as a non-zero CLI exit."""


def now_iso_utc() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def generate_id() -> str:
    return str(uuid.uuid4())


def normalize_color(color: Optional[str], fallback: str = DEFAULT_BOARD_COLOR) -> str:
    if not color:
        return fallback
    c = color.strip()
    if c.startswith("#"):
        c = c[1:].strip()
    if len(c) == 3 and all(ch in "0123456789abcdefABCDEF" for ch in c):
        return "".join(ch * 2 for ch in c)
    if len(c) == 6 and all(ch in "0123456789abcdefABCDEF" for ch in c):
        return c
    return fallback


def normalize_workspace_path(workspace_path: Optional[str]) -> str:
    if not workspace_path:
        return ""
    raw = workspace_path.strip()
    if not raw:
        return ""
    # Normalize separators to forward slashes and collapse redundant segments
    converted = raw.replace("\\", "/")
    cleaned = os.path.normpath(converted).replace("\\", "/")
    if cleaned == ".":
        return "."
    return cleaned


def workspace_paths_equal(a: str, b: str) -> bool:
    na = normalize_workspace_path(a)
    nb = normalize_workspace_path(b)
    if not na or not nb:
        return False
    if os.name == "nt":
        return na.lower() == nb.lower()
    return na == nb


def resolve_store_path(store_arg: Optional[str] = None, workspace_arg: Optional[str] = None) -> Path:
    if store_arg and store_arg.strip():
        return Path(store_arg.strip()).expanduser()

    env_store = os.environ.get("KORE_DECK_STORE", "").strip()
    if env_store:
        return Path(env_store).expanduser()

    if workspace_arg and workspace_arg.strip():
        return Path(workspace_arg.strip()).expanduser() / REL_STORE_PATH

    cwd = Path.cwd().resolve()
    parents = [cwd, *cwd.parents]

    # 1. Existing .local/kore-deck/kanban.json walking upward
    for parent in parents:
        candidate = parent / REL_STORE_PATH
        if candidate.is_file():
            return candidate

    # 2. Nearest .config or .git directory walking upward
    for parent in parents:
        if (parent / ".config").is_dir() or (parent / ".git").exists():
            return parent / REL_STORE_PATH

    # 3. Fallback to CWD
    return cwd / REL_STORE_PATH


def detect_workspace_board_hint(workspace_path: Optional[str]) -> str:
    norm = normalize_workspace_path(workspace_path)
    if not norm:
        return ""
    cfg = Path(norm) / ".config" / ".mission-kickoff.sh"
    if not cfg.is_file():
        return ""
    try:
        text = cfg.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""

    last_match = ""
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        m = _MK_BOARD_RE.match(line)
        if m:
            val = m.group(1)
            if not val and m.group(2) is not None:
                val = m.group(2)
            elif not val and m.group(3) is not None:
                val = m.group(3)
            last_match = (val or "").strip()
    return last_match


def _sort_and_reindex_stacks(board: dict[str, Any]) -> None:
    stacks = board.setdefault("stacks", [])
    stacks.sort(key=lambda s: (int(s.get("order", DEFAULT_ORDER)), s.get("title", "").lower()))
    for idx, stack in enumerate(stacks):
        stack["order"] = idx
        _sort_and_reindex_cards(stack)


def _sort_and_reindex_cards(stack: dict[str, Any]) -> None:
    cards = stack.setdefault("cards", [])
    cards.sort(key=lambda c: (int(c.get("order", DEFAULT_ORDER)), c.get("createdAt", ""), c.get("title", "").lower()))
    for idx, card in enumerate(cards):
        card["order"] = idx


class KoreDeckStore:
    def __init__(self, path: Path):
        self.path = path
        self.boards: list[dict[str, Any]] = []

    def load(self) -> None:
        if not self.path.exists():
            self.boards = []
            return
        try:
            raw = self.path.read_text(encoding="utf-8")
        except OSError as exc:
            raise KoreDeckError(f"Cannot read {self.path}: {exc}") from exc

        try:
            data = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise KoreDeckError(f"Invalid JSON in {self.path}: {exc}") from exc

        if not isinstance(data, dict):
            raise KoreDeckError(f"Invalid store in {self.path}: root must be a JSON object")

        boards_raw = data.get("boards", [])
        if not isinstance(boards_raw, list):
            raise KoreDeckError(f"Invalid store in {self.path}: 'boards' must be a list")

        boards: list[dict[str, Any]] = []
        for item in boards_raw:
            if not isinstance(item, dict):
                continue
            bid = str(item.get("id", "")).strip()
            if not bid:
                continue
            board: dict[str, Any] = {
                "id": bid,
                "title": str(item.get("title", "")),
                "color": normalize_color(item.get("color"), DEFAULT_BOARD_COLOR),
                "archived": bool(item.get("archived", False)),
                "workspacePath": normalize_workspace_path(item.get("workspacePath", "")),
                "createdAt": str(item.get("createdAt", "")).strip(),
                "updatedAt": str(item.get("updatedAt", "")).strip(),
                "labels": [],
                "stacks": [],
            }
            for lbl in item.get("labels", []) or []:
                if not isinstance(lbl, dict):
                    continue
                lid = str(lbl.get("id", "")).strip()
                if not lid:
                    continue
                board["labels"].append({
                    "id": lid,
                    "title": str(lbl.get("title", "")),
                    "color": normalize_color(lbl.get("color"), DEFAULT_LABEL_COLOR),
                })
            for stk in item.get("stacks", []) or []:
                if not isinstance(stk, dict):
                    continue
                sid = str(stk.get("id", "")).strip()
                if not sid:
                    continue
                stack: dict[str, Any] = {
                    "id": sid,
                    "title": str(stk.get("title", "")),
                    "order": int(stk.get("order", DEFAULT_ORDER)),
                    "archived": bool(stk.get("archived", False)),
                    "cards": [],
                }
                for crd in stk.get("cards", []) or []:
                    if not isinstance(crd, dict):
                        continue
                    cid = str(crd.get("id", "")).strip()
                    if not cid:
                        continue
                    label_ids: list[str] = []
                    for lid in crd.get("labelIds", []) or []:
                        s_lid = str(lid).strip()
                        if s_lid and s_lid not in label_ids:
                            label_ids.append(s_lid)
                    stack["cards"].append({
                        "id": cid,
                        "title": str(crd.get("title", "")),
                        "description": str(crd.get("description", "")),
                        "order": int(crd.get("order", DEFAULT_ORDER)),
                        "dueDate": str(crd.get("dueDate", "")).strip(),
                        "done": bool(crd.get("done", False)),
                        "completedAt": str(crd.get("completedAt", "")).strip(),
                        "labelIds": label_ids,
                        "createdAt": str(crd.get("createdAt", "")).strip(),
                    })
                board["stacks"].append(stack)
            _sort_and_reindex_stacks(board)
            boards.append(board)

        self.boards = boards

    def save(self) -> None:
        payload = {
            "version": SCHEMA_VERSION,
            "boards": self.boards,
        }
        encoded = json.dumps(payload, indent=2, ensure_ascii=False) + "\n"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(prefix=".kanban-", suffix=".tmp", dir=str(self.path.parent))
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
                fh.write(encoded)
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp_name, self.path)
        except Exception as exc:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
            raise KoreDeckError(f"Failed to save {self.path}: {exc}") from exc

    # --- Lookups (case-insensitive id or title) ---

    def find_board(self, id_or_title: str) -> Optional[dict[str, Any]]:
        needle = id_or_title.strip().lower()
        if not needle:
            return None
        for b in self.boards:
            if b["id"].lower() == needle:
                return b
        for b in self.boards:
            if b["title"].strip().lower() == needle:
                return b
        return None

    def require_board(self, id_or_title: str) -> dict[str, Any]:
        board = self.find_board(id_or_title)
        if not board:
            raise KoreDeckError(f"Board not found: {id_or_title}")
        return board

    def find_stack(self, board: dict[str, Any], id_or_title: str) -> Optional[dict[str, Any]]:
        needle = id_or_title.strip().lower()
        if not needle:
            return None
        for s in board["stacks"]:
            if s["id"].lower() == needle:
                return s
        for s in board["stacks"]:
            if s["title"].strip().lower() == needle:
                return s
        return None

    def require_stack(self, board: dict[str, Any], id_or_title: str) -> dict[str, Any]:
        stack = self.find_stack(board, id_or_title)
        if not stack:
            raise KoreDeckError(f"Stack not found on board '{board['title']}': {id_or_title}")
        return stack

    def find_label(self, board: dict[str, Any], id_or_title: str) -> Optional[dict[str, Any]]:
        needle = id_or_title.strip().lower()
        if not needle:
            return None
        for lbl in board["labels"]:
            if lbl["id"].lower() == needle:
                return lbl
        for lbl in board["labels"]:
            if lbl["title"].strip().lower() == needle:
                return lbl
        return None

    def require_label(self, board: dict[str, Any], id_or_title: str) -> dict[str, Any]:
        lbl = self.find_label(board, id_or_title)
        if not lbl:
            raise KoreDeckError(f"Label not found on board '{board['title']}': {id_or_title}")
        return lbl

    def find_card_location(self, board: dict[str, Any], card_id: str) -> tuple[Optional[dict[str, Any]], Optional[dict[str, Any]], int]:
        needle = card_id.strip().lower()
        if not needle:
            return None, None, -1
        for stack in board["stacks"]:
            for idx, card in enumerate(stack["cards"]):
                if card["id"].lower() == needle:
                    return stack, card, idx
        for stack in board["stacks"]:
            for idx, card in enumerate(stack["cards"]):
                if card["title"].strip().lower() == needle:
                    return stack, card, idx
        return None, None, -1

    def require_card(self, board: dict[str, Any], card_id: str) -> tuple[dict[str, Any], dict[str, Any], int]:
        stack, card, idx = self.find_card_location(board, card_id)
        if stack is None or card is None:
            raise KoreDeckError(f"Card not found on board '{board['title']}': {card_id}")
        return stack, card, idx

    def default_target_stack(self, board: dict[str, Any]) -> Optional[dict[str, Any]]:
        active = [s for s in board["stacks"] if not s.get("archived", False)]
        if not active:
            return None
        active.sort(key=lambda s: int(s.get("order", DEFAULT_ORDER)))
        for s in active:
            if s["title"].strip().lower() in PREFERRED_DEFAULT_STACKS:
                return s
        return active[0]

    def list_boards(
        self,
        include_archived: bool = False,
        workspace: Optional[str] = None,
        include_global: bool = False,
        all_boards: bool = True,
    ) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for b in self.boards:
            if not include_archived and b.get("archived", False):
                continue
            if not all_boards:
                ws = b.get("workspacePath", "")
                if ws:
                    if not workspace or not workspace_paths_equal(ws, workspace):
                        continue
                else:
                    if not include_global:
                        continue
            out.append(b)
        return out

    # --- Mutations ---

    def create_board(
        self,
        title: str,
        color: Optional[str] = None,
        workspace_path: str = "",
        create_default_stacks: bool = True,
    ) -> dict[str, Any]:
        t = title.strip()
        if not t:
            raise KoreDeckError("Board title cannot be empty")
        ts = now_iso_utc()
        board: dict[str, Any] = {
            "id": generate_id(),
            "title": t,
            "color": normalize_color(color, DEFAULT_BOARD_COLOR),
            "archived": False,
            "workspacePath": normalize_workspace_path(workspace_path),
            "createdAt": ts,
            "updatedAt": ts,
            "labels": [],
            "stacks": [],
        }
        if create_default_stacks:
            for idx, name in enumerate(("To-do", "Doing", "Done")):
                board["stacks"].append({
                    "id": generate_id(),
                    "title": name,
                    "order": idx,
                    "archived": False,
                    "cards": [],
                })
        self.boards.append(board)
        return board

    def update_board(
        self,
        board: dict[str, Any],
        title: str = "-",
        color: str = "-",
        archived: str = "-",
        workspace_path: Optional[str] = None,
    ) -> dict[str, Any]:
        if title != "-":
            t = title.strip()
            if not t:
                raise KoreDeckError("Board title cannot be empty")
            board["title"] = t
        if color != "-":
            board["color"] = normalize_color(color, DEFAULT_BOARD_COLOR)
        if archived != "-":
            if archived not in ("0", "1", "true", "false"):
                raise KoreDeckError(f"Invalid archive value '{archived}' (expected 0, 1, or -)")
            board["archived"] = archived in ("1", "true")
        if workspace_path is not None:
            if workspace_path.strip().lower() == "none":
                board["workspacePath"] = ""
            else:
                board["workspacePath"] = normalize_workspace_path(workspace_path)
        board["updatedAt"] = now_iso_utc()
        return board

    def delete_board(self, board: dict[str, Any]) -> None:
        self.boards = [b for b in self.boards if b["id"] != board["id"]]

    def create_stack(self, board: dict[str, Any], title: str, order: Optional[int] = None) -> dict[str, Any]:
        t = title.strip()
        if not t:
            raise KoreDeckError("Stack title cannot be empty")
        stack: dict[str, Any] = {
            "id": generate_id(),
            "title": t,
            "order": len(board["stacks"]) if order is None else int(order),
            "archived": False,
            "cards": [],
        }
        board["stacks"].append(stack)
        _sort_and_reindex_stacks(board)
        board["updatedAt"] = now_iso_utc()
        return stack

    def update_stack(
        self,
        board: dict[str, Any],
        stack: dict[str, Any],
        title: str = "-",
        order: str = "-",
        archived: str = "-",
    ) -> dict[str, Any]:
        if title != "-":
            t = title.strip()
            if not t:
                raise KoreDeckError("Stack title cannot be empty")
            stack["title"] = t
        if order != "-":
            try:
                stack["order"] = int(order)
            except ValueError as exc:
                raise KoreDeckError(f"Invalid stack order: {order}") from exc
        if archived != "-":
            if archived not in ("0", "1", "true", "false"):
                raise KoreDeckError(f"Invalid archive value '{archived}' (expected 0, 1, or -)")
            stack["archived"] = archived in ("1", "true")
        _sort_and_reindex_stacks(board)
        board["updatedAt"] = now_iso_utc()
        return stack

    def create_card(
        self,
        board: dict[str, Any],
        stack_ref: str,
        title: str,
        description: str = "",
        due_date: str = "",
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        t = title.strip()
        if not t:
            raise KoreDeckError("Card title cannot be empty")
        if stack_ref in ("", "-"):
            stack = self.default_target_stack(board)
            if not stack:
                raise KoreDeckError(f"Board '{board['title']}' has no active stack")
        else:
            stack = self.require_stack(board, stack_ref)

        card: dict[str, Any] = {
            "id": generate_id(),
            "title": t,
            "description": "" if description == "-" else description,
            "order": len(stack["cards"]),
            "dueDate": "" if due_date in ("-", "none") else due_date.strip(),
            "done": False,
            "completedAt": "",
            "labelIds": [],
            "createdAt": now_iso_utc(),
        }
        stack["cards"].append(card)
        _sort_and_reindex_cards(stack)
        board["updatedAt"] = now_iso_utc()
        return stack, card

    def update_card(
        self,
        board: dict[str, Any],
        card: dict[str, Any],
        title: str = "-",
        description: str = "-",
        due_date: str = "-",
    ) -> dict[str, Any]:
        if title != "-":
            t = title.strip()
            if not t:
                raise KoreDeckError("Card title cannot be empty")
            card["title"] = t
        if description != "-":
            card["description"] = description
        if due_date != "-":
            card["dueDate"] = "" if due_date.strip().lower() == "none" else due_date.strip()
        board["updatedAt"] = now_iso_utc()
        return card

    def move_card(
        self,
        board: dict[str, Any],
        card_id: str,
        target_stack_ref: str,
        target_order: Optional[int] = None,
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        src_stack, card, src_idx = self.require_card(board, card_id)
        dst_stack = self.require_stack(board, target_stack_ref)

        src_stack["cards"].pop(src_idx)
        dst_cards = dst_stack["cards"]
        if target_order is None or target_order < 0 or target_order >= len(dst_cards):
            dst_cards.append(card)
        else:
            dst_cards.insert(int(target_order), card)

        _sort_and_reindex_cards_preserve_order(src_stack)
        if dst_stack is not src_stack:
            _sort_and_reindex_cards_preserve_order(dst_stack)
        board["updatedAt"] = now_iso_utc()
        return dst_stack, card

    def set_card_done(self, board: dict[str, Any], card: dict[str, Any], done: bool) -> dict[str, Any]:
        card["done"] = bool(done)
        card["completedAt"] = now_iso_utc() if done else ""
        board["updatedAt"] = now_iso_utc()
        return card

    def delete_card(self, board: dict[str, Any], card_id: str) -> None:
        src_stack, _, src_idx = self.require_card(board, card_id)
        src_stack["cards"].pop(src_idx)
        _sort_and_reindex_cards_preserve_order(src_stack)
        board["updatedAt"] = now_iso_utc()

    def create_label(self, board: dict[str, Any], title: str, color: Optional[str] = None) -> dict[str, Any]:
        t = title.strip()
        if not t:
            raise KoreDeckError("Label title cannot be empty")
        label: dict[str, Any] = {
            "id": generate_id(),
            "title": t,
            "color": normalize_color(color, DEFAULT_LABEL_COLOR),
        }
        board["labels"].append(label)
        board["updatedAt"] = now_iso_utc()
        return label

    def update_label(
        self,
        board: dict[str, Any],
        label: dict[str, Any],
        title: str = "-",
        color: str = "-",
    ) -> dict[str, Any]:
        if title != "-":
            t = title.strip()
            if not t:
                raise KoreDeckError("Label title cannot be empty")
            label["title"] = t
        if color != "-":
            label["color"] = normalize_color(color, DEFAULT_LABEL_COLOR)
        board["updatedAt"] = now_iso_utc()
        return label

    def delete_label(self, board: dict[str, Any], label: dict[str, Any]) -> None:
        lid = label["id"]
        board["labels"] = [l for l in board["labels"] if l["id"] != lid]
        for stack in board["stacks"]:
            for card in stack["cards"]:
                if lid in card["labelIds"]:
                    card["labelIds"] = [x for x in card["labelIds"] if x != lid]
        board["updatedAt"] = now_iso_utc()

    def assign_label(self, board: dict[str, Any], card: dict[str, Any], label: dict[str, Any]) -> dict[str, Any]:
        if label["id"] not in card["labelIds"]:
            card["labelIds"].append(label["id"])
            board["updatedAt"] = now_iso_utc()
        return card

    def unassign_label(self, board: dict[str, Any], card: dict[str, Any], label: dict[str, Any]) -> dict[str, Any]:
        if label["id"] in card["labelIds"]:
            card["labelIds"] = [x for x in card["labelIds"] if x != label["id"]]
            board["updatedAt"] = now_iso_utc()
        return card


def _sort_and_reindex_cards_preserve_order(stack: dict[str, Any]) -> None:
    for idx, card in enumerate(stack["cards"]):
        card["order"] = idx


def _print_json(obj: Any) -> None:
    print(json.dumps(obj, indent=2, ensure_ascii=False))


def _format_card_line(stack: dict[str, Any], card: dict[str, Any]) -> str:
    state = "DONE" if card.get("done") else "open"
    due = card.get("dueDate") or "-"
    return f"{card['id']} | [{stack['title']}] | {state} | {due} | {card['title']}"


def _extract_global_flags(argv: list[str]) -> tuple[Optional[str], Optional[str], bool, list[str]]:
    store_arg: Optional[str] = None
    workspace_arg: Optional[str] = None
    json_out = False
    rest: list[str] = []

    i = 0
    while i < len(argv):
        tok = argv[i]
        if tok == "--json":
            json_out = True
            i += 1
        elif tok == "--store" and i + 1 < len(argv):
            store_arg = argv[i + 1]
            i += 2
        elif tok.startswith("--store="):
            store_arg = tok.split("=", 1)[1]
            i += 1
        elif tok == "--workspace" and i + 1 < len(argv):
            workspace_arg = argv[i + 1]
            i += 2
        elif tok.startswith("--workspace="):
            workspace_arg = tok.split("=", 1)[1]
            i += 1
        else:
            rest.append(tok)
            i += 1
    return store_arg, workspace_arg, json_out, rest


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="kore-deck",
        description="Manage local workspace-scoped Kanban boards (<Workspace>/.local/kore-deck/kanban.json).",
    )
    sub = p.add_subparsers(dest="command", required=True)

    sub.add_parser("path", help="Print resolved kanban.json path")
    sub.add_parser("hint", help="Read MK_TASK_BOARD_NAME from .config/.mission-kickoff.sh")

    p_boards = sub.add_parser("boards", help="List boards")
    p_boards.add_argument("--all", action="store_true", help="List all boards regardless of workspace")
    p_boards.add_argument("--include-global", action="store_true", help="Include global/unassigned boards with --workspace")
    p_boards.add_argument("--archived", action="store_true", help="Include archived boards")

    p_board = sub.add_parser("board", help="Show a board")
    p_board.add_argument("board")

    p_cb = sub.add_parser("create-board", help="Create a board")
    p_cb.add_argument("title")
    p_cb.add_argument("color", nargs="?", default=DEFAULT_BOARD_COLOR)
    p_cb.add_argument("--no-default-stacks", action="store_true")

    p_ub = sub.add_parser("update-board", help="Update a board")
    p_ub.add_argument("board")
    p_ub.add_argument("title", nargs="?", default="-")
    p_ub.add_argument("color", nargs="?", default="-")
    p_ub.add_argument("archive", nargs="?", default="-")

    p_db = sub.add_parser("delete-board", help="Delete a board (requires --yes)")
    p_db.add_argument("board")
    p_db.add_argument("--yes", action="store_true")

    p_stacks = sub.add_parser("stacks", help="List stacks on a board")
    p_stacks.add_argument("board")
    p_stacks.add_argument("archived", nargs="?", default="")

    p_stack = sub.add_parser("stack", help="Show a stack and its cards")
    p_stack.add_argument("board")
    p_stack.add_argument("stack")

    p_cs = sub.add_parser("create-stack", help="Create a stack")
    p_cs.add_argument("board")
    p_cs.add_argument("title")
    p_cs.add_argument("order", nargs="?", type=int, default=None)

    p_us = sub.add_parser("update-stack", help="Update a stack")
    p_us.add_argument("board")
    p_us.add_argument("stack")
    p_us.add_argument("title", nargs="?", default="-")
    p_us.add_argument("order", nargs="?", default="-")
    p_us.add_argument("archive", nargs="?", default="-")

    p_as = sub.add_parser("archive-stack", help="Archive a stack")
    p_as.add_argument("board")
    p_as.add_argument("stack")

    p_uas = sub.add_parser("unarchive-stack", help="Unarchive a stack")
    p_uas.add_argument("board")
    p_uas.add_argument("stack")

    p_cards = sub.add_parser("cards", help="List cards on a board")
    p_cards.add_argument("board")
    p_cards.add_argument("stack", nargs="?", default="")

    p_show = sub.add_parser("show", help="Show card details")
    p_show.add_argument("board")
    p_show.add_argument("card")

    p_add = sub.add_parser("add", help="Add a card")
    p_add.add_argument("board")
    p_add.add_argument("stack")
    p_add.add_argument("title")
    p_add.add_argument("description", nargs="?", default="")
    p_add.add_argument("duedate", nargs="?", default="")

    p_uc = sub.add_parser("update", help="Update a card")
    p_uc.add_argument("board")
    p_uc.add_argument("card")
    p_uc.add_argument("title", nargs="?", default="-")
    p_uc.add_argument("description", nargs="?", default="-")
    p_uc.add_argument("duedate", nargs="?", default="-")

    p_mv = sub.add_parser("move", help="Move a card to a stack")
    p_mv.add_argument("board")
    p_mv.add_argument("card")
    p_mv.add_argument("stack")
    p_mv.add_argument("order", nargs="?", type=int, default=None)

    p_done = sub.add_parser("done", help="Mark a card done")
    p_done.add_argument("board")
    p_done.add_argument("card")

    p_undone = sub.add_parser("undone", help="Mark a card open")
    p_undone.add_argument("board")
    p_undone.add_argument("card")

    p_dc = sub.add_parser("delete-card", help="Delete a card (requires --yes)")
    p_dc.add_argument("board")
    p_dc.add_argument("card")
    p_dc.add_argument("--yes", action="store_true")

    p_labels = sub.add_parser("labels", help="List labels on a board")
    p_labels.add_argument("board")

    p_label = sub.add_parser("label", help="Show a label")
    p_label.add_argument("board")
    p_label.add_argument("label")

    p_cl = sub.add_parser("create-label", help="Create a label")
    p_cl.add_argument("board")
    p_cl.add_argument("title")
    p_cl.add_argument("color", nargs="?", default=DEFAULT_LABEL_COLOR)

    p_ul = sub.add_parser("update-label", help="Update a label")
    p_ul.add_argument("board")
    p_ul.add_argument("label")
    p_ul.add_argument("title", nargs="?", default="-")
    p_ul.add_argument("color", nargs="?", default="-")

    p_dl = sub.add_parser("delete-label", help="Delete a label (requires --yes)")
    p_dl.add_argument("board")
    p_dl.add_argument("label")
    p_dl.add_argument("--yes", action="store_true")

    p_al = sub.add_parser("assign-label", help="Assign a label to a card")
    p_al.add_argument("board")
    p_al.add_argument("card")
    p_al.add_argument("label")

    p_ual = sub.add_parser("unassign-label", help="Unassign a label from a card")
    p_ual.add_argument("board")
    p_ual.add_argument("card")
    p_ual.add_argument("label")

    return p


def main(argv: Optional[list[str]] = None) -> int:
    raw_argv = list(sys.argv[1:] if argv is None else argv)
    store_arg, workspace_arg, json_out, rest = _extract_global_flags(raw_argv)

    parser = build_parser()
    try:
        args = parser.parse_args(rest)
    except SystemExit as exc:
        return int(exc.code) if isinstance(exc.code, int) else 2

    store_path = resolve_store_path(store_arg, workspace_arg)
    store = KoreDeckStore(store_path)

    try:
        cmd = args.command

        if cmd == "path":
            if json_out:
                _print_json({"path": str(store_path)})
            else:
                print(store_path)
            return 0

        if cmd == "hint":
            target_ws = workspace_arg if workspace_arg else str(Path.cwd())
            hint = detect_workspace_board_hint(target_ws)
            if json_out:
                _print_json({"workspace": normalize_workspace_path(target_ws), "hint": hint})
            elif hint:
                print(hint)
            return 0

        store.load()

        if cmd == "boards":
            all_boards = args.all or not workspace_arg
            boards = store.list_boards(
                include_archived=args.archived,
                workspace=workspace_arg,
                include_global=args.include_global,
                all_boards=all_boards,
            )
            if json_out:
                _print_json(boards)
            else:
                for b in boards:
                    ws = b["workspacePath"] or "global"
                    arch = " [archived]" if b["archived"] else ""
                    print(f"{b['id']} | #{b['color']} | {ws} | {b['title']}{arch}")
            return 0

        if cmd == "board":
            board = store.require_board(args.board)
            if json_out:
                _print_json(board)
            else:
                ws = board["workspacePath"] or "global"
                print(f"{board['id']} | #{board['color']} | {ws} | {board['title']}")
                for s in board["stacks"]:
                    arch = " [archived]" if s["archived"] else ""
                    print(f"  stack: {s['id']} | {s['order']} | {s['title']}{arch} ({len(s['cards'])} cards)")
                for lbl in board["labels"]:
                    print(f"  label: {lbl['id']} | #{lbl['color']} | {lbl['title']}")
            return 0

        if cmd == "create-board":
            ws_val = ""
            if workspace_arg and workspace_arg.strip().lower() != "none":
                ws_val = workspace_arg
            board = store.create_board(
                args.title,
                color=args.color,
                workspace_path=ws_val,
                create_default_stacks=not args.no_default_stacks,
            )
            store.save()
            if json_out:
                _print_json(board)
            else:
                print(f"{board['id']} | {board['title']}")
            return 0

        if cmd == "update-board":
            board = store.require_board(args.board)
            store.update_board(
                board,
                title=args.title,
                color=args.color,
                archived=args.archive,
                workspace_path=workspace_arg,
            )
            store.save()
            if json_out:
                _print_json(board)
            else:
                print(f"{board['id']} | {board['title']}")
            return 0

        if cmd == "delete-board":
            if not args.yes:
                raise KoreDeckError("Refusing to delete board without --yes")
            board = store.require_board(args.board)
            store.delete_board(board)
            store.save()
            if json_out:
                _print_json({"deleted": board["id"]})
            else:
                print(f"deleted board {board['id']}")
            return 0

        if cmd == "stacks":
            board = store.require_board(args.board)
            show_archived = args.archived.lower() in ("archived", "all", "1", "true")
            stacks = [s for s in board["stacks"] if show_archived or not s.get("archived", False)]
            if json_out:
                _print_json(stacks)
            else:
                for s in stacks:
                    arch = " [archived]" if s["archived"] else ""
                    print(f"{s['id']} | {s['order']} | {s['title']}{arch} ({len(s['cards'])})")
            return 0

        if cmd == "stack":
            board = store.require_board(args.board)
            stack = store.require_stack(board, args.stack)
            if json_out:
                _print_json(stack)
            else:
                print(f"{stack['id']} | {stack['order']} | {stack['title']}")
                for c in stack["cards"]:
                    print("  " + _format_card_line(stack, c))
            return 0

        if cmd == "create-stack":
            board = store.require_board(args.board)
            stack = store.create_stack(board, args.title, args.order)
            store.save()
            if json_out:
                _print_json(stack)
            else:
                print(f"{stack['id']} | {stack['order']} | {stack['title']}")
            return 0

        if cmd == "update-stack":
            board = store.require_board(args.board)
            stack = store.require_stack(board, args.stack)
            store.update_stack(board, stack, args.title, args.order, args.archive)
            store.save()
            if json_out:
                _print_json(stack)
            else:
                print(f"{stack['id']} | {stack['order']} | {stack['title']}")
            return 0

        if cmd == "archive-stack":
            board = store.require_board(args.board)
            stack = store.require_stack(board, args.stack)
            store.update_stack(board, stack, archived="1")
            store.save()
            if json_out:
                _print_json(stack)
            else:
                print(f"archived stack {stack['id']}")
            return 0

        if cmd == "unarchive-stack":
            board = store.require_board(args.board)
            stack = store.require_stack(board, args.stack)
            store.update_stack(board, stack, archived="0")
            store.save()
            if json_out:
                _print_json(stack)
            else:
                print(f"unarchived stack {stack['id']}")
            return 0

        if cmd == "cards":
            board = store.require_board(args.board)
            if args.stack:
                stacks = [store.require_stack(board, args.stack)]
            else:
                stacks = board["stacks"]
            rows: list[tuple[dict[str, Any], dict[str, Any]]] = []
            for s in stacks:
                for c in s["cards"]:
                    rows.append((s, c))
            if json_out:
                _print_json([{**c, "stackId": s["id"], "stackTitle": s["title"]} for s, c in rows])
            else:
                for s, c in rows:
                    print(_format_card_line(s, c))
            return 0

        if cmd == "show":
            board = store.require_board(args.board)
            stack, card, _ = store.require_card(board, args.card)
            if json_out:
                _print_json({**card, "stackId": stack["id"], "stackTitle": stack["title"]})
            else:
                print(_format_card_line(stack, card))
                if card["description"]:
                    print(card["description"])
                if card["labelIds"]:
                    lbl_map = {l["id"]: l["title"] for l in board["labels"]}
                    names = [lbl_map.get(lid, lid) for lid in card["labelIds"]]
                    print("labels: " + ", ".join(names))
            return 0

        if cmd == "add":
            board = store.require_board(args.board)
            stack, card = store.create_card(board, args.stack, args.title, args.description, args.duedate)
            store.save()
            if json_out:
                _print_json({**card, "stackId": stack["id"], "stackTitle": stack["title"]})
            else:
                print(_format_card_line(stack, card))
            return 0

        if cmd == "update":
            board = store.require_board(args.board)
            stack, card, _ = store.require_card(board, args.card)
            store.update_card(board, card, args.title, args.description, args.duedate)
            store.save()
            if json_out:
                _print_json({**card, "stackId": stack["id"], "stackTitle": stack["title"]})
            else:
                print(_format_card_line(stack, card))
            return 0

        if cmd == "move":
            board = store.require_board(args.board)
            stack, card = store.move_card(board, args.card, args.stack, args.order)
            store.save()
            if json_out:
                _print_json({**card, "stackId": stack["id"], "stackTitle": stack["title"]})
            else:
                print(_format_card_line(stack, card))
            return 0

        if cmd == "done":
            board = store.require_board(args.board)
            stack, card, _ = store.require_card(board, args.card)
            store.set_card_done(board, card, True)
            store.save()
            if json_out:
                _print_json({**card, "stackId": stack["id"], "stackTitle": stack["title"]})
            else:
                print(_format_card_line(stack, card))
            return 0

        if cmd == "undone":
            board = store.require_board(args.board)
            stack, card, _ = store.require_card(board, args.card)
            store.set_card_done(board, card, False)
            store.save()
            if json_out:
                _print_json({**card, "stackId": stack["id"], "stackTitle": stack["title"]})
            else:
                print(_format_card_line(stack, card))
            return 0

        if cmd == "delete-card":
            if not args.yes:
                raise KoreDeckError("Refusing to delete card without --yes")
            board = store.require_board(args.board)
            _, card, _ = store.require_card(board, args.card)
            store.delete_card(board, card["id"])
            store.save()
            if json_out:
                _print_json({"deleted": card["id"]})
            else:
                print(f"deleted card {card['id']}")
            return 0

        if cmd == "labels":
            board = store.require_board(args.board)
            if json_out:
                _print_json(board["labels"])
            else:
                for lbl in board["labels"]:
                    print(f"{lbl['id']} | #{lbl['color']} | {lbl['title']}")
            return 0

        if cmd == "label":
            board = store.require_board(args.board)
            lbl = store.require_label(board, args.label)
            if json_out:
                _print_json(lbl)
            else:
                print(f"{lbl['id']} | #{lbl['color']} | {lbl['title']}")
            return 0

        if cmd == "create-label":
            board = store.require_board(args.board)
            lbl = store.create_label(board, args.title, args.color)
            store.save()
            if json_out:
                _print_json(lbl)
            else:
                print(f"{lbl['id']} | #{lbl['color']} | {lbl['title']}")
            return 0

        if cmd == "update-label":
            board = store.require_board(args.board)
            lbl = store.require_label(board, args.label)
            store.update_label(board, lbl, args.title, args.color)
            store.save()
            if json_out:
                _print_json(lbl)
            else:
                print(f"{lbl['id']} | #{lbl['color']} | {lbl['title']}")
            return 0

        if cmd == "delete-label":
            if not args.yes:
                raise KoreDeckError("Refusing to delete label without --yes")
            board = store.require_board(args.board)
            lbl = store.require_label(board, args.label)
            store.delete_label(board, lbl)
            store.save()
            if json_out:
                _print_json({"deleted": lbl["id"]})
            else:
                print(f"deleted label {lbl['id']}")
            return 0

        if cmd == "assign-label":
            board = store.require_board(args.board)
            _, card, _ = store.require_card(board, args.card)
            lbl = store.require_label(board, args.label)
            store.assign_label(board, card, lbl)
            store.save()
            if json_out:
                _print_json(card)
            else:
                print(f"assigned label {lbl['title']} to {card['id']}")
            return 0

        if cmd == "unassign-label":
            board = store.require_board(args.board)
            _, card, _ = store.require_card(board, args.card)
            lbl = store.require_label(board, args.label)
            store.unassign_label(board, card, lbl)
            store.save()
            if json_out:
                _print_json(card)
            else:
                print(f"unassigned label {lbl['title']} from {card['id']}")
            return 0

        raise KoreDeckError(f"Unknown command: {cmd}")
    except KoreDeckError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
