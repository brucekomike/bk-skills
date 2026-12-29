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
REL_PROJECTS_STORE_PATH = Path(".local") / "kore-deck" / "projects.json"
REL_SPECS_DIR = Path(".local") / "kore-deck" / "specs"
PREFERRED_DEFAULT_STACKS = {"to-do", "todo", "pending", "backlog"}

CARD_LINK_FIELDS = ("projectId", "versionId", "milestoneId", "featureId", "repoId")

PROJECT_STATUSES = ("planning", "active", "on_hold", "completed", "archived")
SPEC_STATUSES = ("draft", "active", "approved", "deprecated")
VERSION_STATUSES = ("planned", "in_progress", "released", "archived")
MILESTONE_STATUSES = ("planned", "active", "completed", "blocked")
FEATURE_STATUSES = ("proposed", "planned", "in_progress", "done", "blocked", "cut")
FEATURE_PRIORITIES = ("low", "medium", "high", "critical")

_SLUG_NON_ALNUM_RE = re.compile(r"[^a-z0-9]+")
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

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


def resolve_projects_store_path(
    projects_store_arg: Optional[str] = None,
    store_arg: Optional[str] = None,
    workspace_arg: Optional[str] = None,
) -> Path:
    if projects_store_arg and projects_store_arg.strip():
        return Path(projects_store_arg.strip()).expanduser()

    env_proj = os.environ.get("KORE_DECK_PROJECTS_STORE", "").strip()
    if env_proj:
        return Path(env_proj).expanduser()

    if store_arg and store_arg.strip():
        return Path(store_arg.strip()).expanduser().parent / "projects.json"

    env_store = os.environ.get("KORE_DECK_STORE", "").strip()
    if env_store:
        return Path(env_store).expanduser().parent / "projects.json"

    if workspace_arg and workspace_arg.strip():
        return Path(workspace_arg.strip()).expanduser() / REL_PROJECTS_STORE_PATH

    cwd = Path.cwd().resolve()
    parents = [cwd, *cwd.parents]

    # 1. Existing .local/kore-deck/projects.json walking upward
    for parent in parents:
        candidate = parent / REL_PROJECTS_STORE_PATH
        if candidate.is_file():
            return candidate

    # 2. Existing .local/kore-deck/kanban.json walking upward (sibling projects.json)
    for parent in parents:
        candidate = parent / REL_STORE_PATH
        if candidate.is_file():
            return candidate.parent / "projects.json"

    # 3. Nearest .config or .git directory walking upward
    for parent in parents:
        if (parent / ".config").is_dir() or (parent / ".git").exists():
            return parent / REL_PROJECTS_STORE_PATH

    # 4. Fallback to CWD
    return cwd / REL_PROJECTS_STORE_PATH


def slugify(text: str, fallback: str = "project") -> str:
    raw = (text or "").strip().lower()
    ascii_only = raw.encode("ascii", "ignore").decode("ascii")
    slug = _SLUG_NON_ALNUM_RE.sub("-", ascii_only).strip("-")
    return slug or fallback


def normalize_enum_lenient(value: Any, valid: tuple[str, ...], default: str) -> str:
    if value is None:
        return default
    norm = str(value).strip().lower().replace("-", "_").replace(" ", "_")
    return norm if norm in valid else default


def validate_enum(value: str, valid: tuple[str, ...], field_name: str) -> str:
    norm = value.strip().lower().replace("-", "_").replace(" ", "_")
    if norm not in valid:
        raise KoreDeckError(f"Invalid {field_name} '{value}' (expected one of: {', '.join(valid)})")
    return norm


def normalize_date_lenient(value: Any) -> str:
    s = str(value or "").strip()
    if not s or s.lower() == "none":
        return ""
    if _DATE_RE.match(s):
        try:
            datetime.strptime(s, "%Y-%m-%d")
            return s
        except ValueError:
            return ""
    return s


def validate_date(value: str, field_name: str) -> str:
    s = value.strip()
    if not s or s.lower() == "none":
        return ""
    if not _DATE_RE.match(s):
        raise KoreDeckError(f"Invalid {field_name} '{value}' (expected YYYY-MM-DD or none)")
    try:
        datetime.strptime(s, "%Y-%m-%d")
    except ValueError as exc:
        raise KoreDeckError(f"Invalid {field_name} '{value}': {exc}") from exc
    return s


def _dedupe_str_list(values: Any) -> list[str]:
    out: list[str] = []
    if not isinstance(values, list):
        return out
    for item in values:
        s = str(item).strip()
        if s and s not in out:
            out.append(s)
    return out


def _atomic_write_text(path: Path, text: str, prefix: str = ".kore-deck-") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=prefix, suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_name, path)
    except Exception as exc:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise KoreDeckError(f"Failed to save {path}: {exc}") from exc


def _workspace_root_from_projects_path(projects_path: Path, project: Optional[dict[str, Any]] = None) -> Optional[Path]:
    parent = projects_path.parent
    if parent.name == "kore-deck" and parent.parent.name == ".local":
        return parent.parent.parent
    if project and project.get("workspacePath"):
        return Path(project["workspacePath"])
    return None


def _resolve_spec_disk_path(
    projects_path: Path,
    file_path: str,
    project: Optional[dict[str, Any]] = None,
    for_write: bool = False,
) -> Optional[Path]:
    fp = (file_path or "").strip()
    if not fp:
        return None
    p = Path(fp).expanduser()
    if p.is_absolute():
        return p

    rel_norm = fp.replace("\\", "/")
    prefix = ".local/kore-deck/"
    sibling_candidate: Optional[Path] = None
    if rel_norm.startswith(prefix):
        sibling_candidate = projects_path.parent / rel_norm[len(prefix):]

    ws_root = _workspace_root_from_projects_path(projects_path, project)
    ws_candidate = (ws_root / fp) if ws_root is not None else None

    if for_write:
        if sibling_candidate is not None and (
            projects_path.parent.name == "kore-deck" and projects_path.parent.parent.name == ".local"
        ):
            return sibling_candidate
        if sibling_candidate is not None:
            return sibling_candidate
        if ws_candidate is not None:
            return ws_candidate
        return projects_path.parent / fp

    # For reading: try existing candidates
    for cand in (sibling_candidate, ws_candidate, projects_path.parent / fp):
        if cand is not None and cand.is_file():
            return cand
    return sibling_candidate or ws_candidate or (projects_path.parent / fp)


def _serialize_card_for_disk(card: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {
        "id": card["id"],
        "title": card["title"],
        "description": card["description"],
        "order": card["order"],
        "dueDate": card["dueDate"],
        "done": card["done"],
        "completedAt": card["completedAt"],
        "labelIds": list(card["labelIds"]),
        "createdAt": card["createdAt"],
    }
    for field in CARD_LINK_FIELDS:
        val = str(card.get(field, "")).strip()
        if val:
            out[field] = val
    return out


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
                    card_obj: dict[str, Any] = {
                        "id": cid,
                        "title": str(crd.get("title", "")),
                        "description": str(crd.get("description", "")),
                        "order": int(crd.get("order", DEFAULT_ORDER)),
                        "dueDate": str(crd.get("dueDate", "")).strip(),
                        "done": bool(crd.get("done", False)),
                        "completedAt": str(crd.get("completedAt", "")).strip(),
                        "labelIds": label_ids,
                        "createdAt": str(crd.get("createdAt", "")).strip(),
                    }
                    for field in CARD_LINK_FIELDS:
                        val = str(crd.get(field, "")).strip()
                        if val:
                            card_obj[field] = val
                    stack["cards"].append(card_obj)
                board["stacks"].append(stack)
            _sort_and_reindex_stacks(board)
            boards.append(board)

        self.boards = boards

    def save(self) -> None:
        serialized_boards: list[dict[str, Any]] = []
        for board in self.boards:
            serialized_stacks: list[dict[str, Any]] = []
            for stack in board.get("stacks", []):
                serialized_stacks.append({
                    **stack,
                    "cards": [_serialize_card_for_disk(c) for c in stack.get("cards", [])],
                })
            serialized_boards.append({
                **board,
                "stacks": serialized_stacks,
            })
        payload = {
            "version": SCHEMA_VERSION,
            "boards": serialized_boards,
        }
        encoded = json.dumps(payload, indent=2, ensure_ascii=False) + "\n"
        _atomic_write_text(self.path, encoded, prefix=".kanban-")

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

    def set_card_links(
        self,
        board: dict[str, Any],
        card: dict[str, Any],
        links: dict[str, Optional[str]],
    ) -> dict[str, Any]:
        changed = False
        for field in CARD_LINK_FIELDS:
            if field not in links:
                continue
            val = links[field]
            if val is None:
                continue
            cleaned = val.strip()
            if not cleaned or cleaned.lower() == "none":
                if field in card:
                    del card[field]
                    changed = True
            else:
                if card.get(field) != cleaned:
                    card[field] = cleaned
                    changed = True
        if changed:
            board["updatedAt"] = now_iso_utc()
        return card


def _sort_and_reindex_ordered(items: list[dict[str, Any]], tie_key: str) -> None:
    items.sort(key=lambda x: (int(x.get("order", DEFAULT_ORDER)), x.get("createdAt", ""), str(x.get(tie_key, "")).lower()))
    for idx, item in enumerate(items):
        item["order"] = idx


class ProjectStore:
    def __init__(self, path: Path):
        self.path = path
        self.projects: list[dict[str, Any]] = []

    def load(self) -> None:
        if not self.path.exists():
            self.projects = []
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

        projects_raw = data.get("projects", [])
        if not isinstance(projects_raw, list):
            raise KoreDeckError(f"Invalid store in {self.path}: 'projects' must be a list")

        projects: list[dict[str, Any]] = []
        for item in projects_raw:
            if not isinstance(item, dict):
                continue
            pid = str(item.get("id", "")).strip()
            if not pid:
                continue
            name = str(item.get("name", ""))
            slug = slugify(str(item.get("slug", "")).strip() or name, fallback="project")
            status = normalize_enum_lenient(item.get("status"), PROJECT_STATUSES, "active")

            repos: list[dict[str, Any]] = []
            for r in item.get("repos", []) or []:
                if not isinstance(r, dict):
                    continue
                rid = str(r.get("id", "")).strip()
                if not rid:
                    continue
                repos.append({
                    "id": rid,
                    "name": str(r.get("name", "")),
                    "path": normalize_workspace_path(str(r.get("path", ""))),
                    "role": str(r.get("role", "")),
                    "defaultBranch": str(r.get("defaultBranch", "main")).strip() or "main",
                    "notes": str(r.get("notes", "")),
                })

            specs: list[dict[str, Any]] = []
            for sp in item.get("specs", []) or []:
                if not isinstance(sp, dict):
                    continue
                spid = str(sp.get("id", "")).strip()
                if not spid:
                    continue
                specs.append({
                    "id": spid,
                    "title": str(sp.get("title", "")),
                    "status": normalize_enum_lenient(sp.get("status"), SPEC_STATUSES, "draft"),
                    "filePath": str(sp.get("filePath", "")).strip().replace("\\", "/"),
                    "summary": str(sp.get("summary", "")),
                    "content": str(sp.get("content", "")),
                    "versionId": str(sp.get("versionId", "")).strip(),
                    "repoIds": _dedupe_str_list(sp.get("repoIds", [])),
                    "createdAt": str(sp.get("createdAt", "")).strip(),
                    "updatedAt": str(sp.get("updatedAt", "")).strip(),
                })

            versions: list[dict[str, Any]] = []
            for v in item.get("versions", []) or []:
                if not isinstance(v, dict):
                    continue
                vid = str(v.get("id", "")).strip()
                if not vid:
                    continue
                repo_refs_raw = v.get("repoRefs", {})
                repo_refs: dict[str, str] = {}
                if isinstance(repo_refs_raw, dict):
                    for k, val in repo_refs_raw.items():
                        ks = str(k).strip()
                        vs = str(val).strip()
                        if ks and vs:
                            repo_refs[ks] = vs
                versions.append({
                    "id": vid,
                    "name": str(v.get("name", "")),
                    "status": normalize_enum_lenient(v.get("status"), VERSION_STATUSES, "planned"),
                    "startDate": normalize_date_lenient(v.get("startDate", "")),
                    "releaseDate": normalize_date_lenient(v.get("releaseDate", "")),
                    "summary": str(v.get("summary", "")),
                    "repoRefs": repo_refs,
                    "order": int(v.get("order", DEFAULT_ORDER)),
                    "createdAt": str(v.get("createdAt", "")).strip(),
                    "updatedAt": str(v.get("updatedAt", "")).strip(),
                })
            _sort_and_reindex_ordered(versions, "name")

            milestones: list[dict[str, Any]] = []
            for m in item.get("milestones", []) or []:
                if not isinstance(m, dict):
                    continue
                mid = str(m.get("id", "")).strip()
                if not mid:
                    continue
                milestones.append({
                    "id": mid,
                    "title": str(m.get("title", "")),
                    "description": str(m.get("description", "")),
                    "versionId": str(m.get("versionId", "")).strip(),
                    "status": normalize_enum_lenient(m.get("status"), MILESTONE_STATUSES, "planned"),
                    "startDate": normalize_date_lenient(m.get("startDate", "")),
                    "dueDate": normalize_date_lenient(m.get("dueDate", "")),
                    "order": int(m.get("order", DEFAULT_ORDER)),
                    "createdAt": str(m.get("createdAt", "")).strip(),
                    "updatedAt": str(m.get("updatedAt", "")).strip(),
                })
            _sort_and_reindex_ordered(milestones, "title")

            features: list[dict[str, Any]] = []
            for f in item.get("features", []) or []:
                if not isinstance(f, dict):
                    continue
                fid = str(f.get("id", "")).strip()
                if not fid:
                    continue
                features.append({
                    "id": fid,
                    "title": str(f.get("title", "")),
                    "description": str(f.get("description", "")),
                    "status": normalize_enum_lenient(f.get("status"), FEATURE_STATUSES, "planned"),
                    "priority": normalize_enum_lenient(f.get("priority"), FEATURE_PRIORITIES, "medium"),
                    "versionId": str(f.get("versionId", "")).strip(),
                    "milestoneId": str(f.get("milestoneId", "")).strip(),
                    "specId": str(f.get("specId", "")).strip(),
                    "repoIds": _dedupe_str_list(f.get("repoIds", [])),
                    "boardId": str(f.get("boardId", "")).strip(),
                    "cardIds": _dedupe_str_list(f.get("cardIds", [])),
                    "startDate": normalize_date_lenient(f.get("startDate", "")),
                    "dueDate": normalize_date_lenient(f.get("dueDate", "")),
                    "order": int(f.get("order", DEFAULT_ORDER)),
                    "createdAt": str(f.get("createdAt", "")).strip(),
                    "updatedAt": str(f.get("updatedAt", "")).strip(),
                })
            _sort_and_reindex_ordered(features, "title")

            board_ids = _dedupe_str_list(item.get("boardIds", []))
            default_board_id = str(item.get("defaultBoardId", "")).strip()
            projects.append({
                "id": pid,
                "slug": slug,
                "name": name,
                "description": str(item.get("description", "")),
                "status": status,
                "color": normalize_color(item.get("color"), DEFAULT_BOARD_COLOR),
                "archived": bool(item.get("archived", False)),
                "workspacePath": normalize_workspace_path(item.get("workspacePath", "")),
                "defaultBoardId": default_board_id,
                "boardIds": board_ids,
                "repos": repos,
                "specs": specs,
                "versions": versions,
                "milestones": milestones,
                "features": features,
                "createdAt": str(item.get("createdAt", "")).strip(),
                "updatedAt": str(item.get("updatedAt", "")).strip(),
            })

        self.projects = projects

    def save(self) -> None:
        payload = {
            "version": SCHEMA_VERSION,
            "projects": self.projects,
        }
        encoded = json.dumps(payload, indent=2, ensure_ascii=False) + "\n"
        _atomic_write_text(self.path, encoded, prefix=".projects-")

    # --- Lookups (case-insensitive id, slug, or name/title) ---

    def find_project(self, ref: str) -> Optional[dict[str, Any]]:
        needle = ref.strip().lower()
        if not needle:
            return None
        for p in self.projects:
            if p["id"].lower() == needle:
                return p
        for p in self.projects:
            if p["slug"].lower() == needle:
                return p
        for p in self.projects:
            if p["name"].strip().lower() == needle:
                return p
        return None

    def require_project(self, ref: str) -> dict[str, Any]:
        proj = self.find_project(ref)
        if not proj:
            raise KoreDeckError(f"Project not found: {ref}")
        return proj

    def find_repo(self, project: dict[str, Any], ref: str) -> Optional[dict[str, Any]]:
        needle = ref.strip().lower()
        if not needle:
            return None
        for r in project["repos"]:
            if r["id"].lower() == needle:
                return r
        for r in project["repos"]:
            if r["name"].strip().lower() == needle or slugify(r["name"], "") == needle:
                return r
        for r in project["repos"]:
            if r["path"].strip().lower() == needle:
                return r
        return None

    def require_repo(self, project: dict[str, Any], ref: str) -> dict[str, Any]:
        repo = self.find_repo(project, ref)
        if not repo:
            raise KoreDeckError(f"Repo not found on project '{project['name']}': {ref}")
        return repo

    def find_spec(self, project: dict[str, Any], ref: str) -> Optional[dict[str, Any]]:
        needle = ref.strip().lower()
        if not needle:
            return None
        for sp in project["specs"]:
            if sp["id"].lower() == needle:
                return sp
        for sp in project["specs"]:
            if sp["title"].strip().lower() == needle or slugify(sp["title"], "") == needle:
                return sp
        return None

    def require_spec(self, project: dict[str, Any], ref: str) -> dict[str, Any]:
        sp = self.find_spec(project, ref)
        if not sp:
            raise KoreDeckError(f"Spec not found on project '{project['name']}': {ref}")
        return sp

    def find_version(self, project: dict[str, Any], ref: str) -> Optional[dict[str, Any]]:
        needle = ref.strip().lower()
        if not needle:
            return None
        for v in project["versions"]:
            if v["id"].lower() == needle:
                return v
        for v in project["versions"]:
            if v["name"].strip().lower() == needle:
                return v
        return None

    def require_version(self, project: dict[str, Any], ref: str) -> dict[str, Any]:
        v = self.find_version(project, ref)
        if not v:
            raise KoreDeckError(f"Version not found on project '{project['name']}': {ref}")
        return v

    def find_milestone(self, project: dict[str, Any], ref: str) -> Optional[dict[str, Any]]:
        needle = ref.strip().lower()
        if not needle:
            return None
        for m in project["milestones"]:
            if m["id"].lower() == needle:
                return m
        for m in project["milestones"]:
            if m["title"].strip().lower() == needle:
                return m
        return None

    def require_milestone(self, project: dict[str, Any], ref: str) -> dict[str, Any]:
        m = self.find_milestone(project, ref)
        if not m:
            raise KoreDeckError(f"Milestone not found on project '{project['name']}': {ref}")
        return m

    def find_feature(self, project: dict[str, Any], ref: str) -> Optional[dict[str, Any]]:
        needle = ref.strip().lower()
        if not needle:
            return None
        for f in project["features"]:
            if f["id"].lower() == needle:
                return f
        for f in project["features"]:
            if f["title"].strip().lower() == needle:
                return f
        return None

    def require_feature(self, project: dict[str, Any], ref: str) -> dict[str, Any]:
        f = self.find_feature(project, ref)
        if not f:
            raise KoreDeckError(f"Feature not found on project '{project['name']}': {ref}")
        return f

    # --- Project CRUD & board linking ---

    def list_projects(self, include_archived: bool = False) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for p in self.projects:
            if not include_archived and (p.get("archived", False) or p.get("status") == "archived"):
                continue
            out.append(p)
        return out

    def create_project(
        self,
        name: str,
        slug: Optional[str] = None,
        description: str = "",
        status: str = "active",
        color: Optional[str] = None,
        workspace_path: str = "",
    ) -> dict[str, Any]:
        n = name.strip()
        if not n:
            raise KoreDeckError("Project name cannot be empty")
        st = validate_enum(status, PROJECT_STATUSES, "project status")
        ts = now_iso_utc()
        project: dict[str, Any] = {
            "id": generate_id(),
            "slug": slugify(slug if slug else n, fallback="project"),
            "name": n,
            "description": description,
            "status": st,
            "color": normalize_color(color, DEFAULT_BOARD_COLOR),
            "archived": st == "archived",
            "workspacePath": normalize_workspace_path(workspace_path),
            "defaultBoardId": "",
            "boardIds": [],
            "repos": [],
            "specs": [],
            "versions": [],
            "milestones": [],
            "features": [],
            "createdAt": ts,
            "updatedAt": ts,
        }
        self.projects.append(project)
        return project

    def update_project(
        self,
        project: dict[str, Any],
        name: Optional[str] = None,
        slug: Optional[str] = None,
        description: Optional[str] = None,
        status: Optional[str] = None,
        color: Optional[str] = None,
        archived: Optional[str] = None,
        workspace_path: Optional[str] = None,
    ) -> dict[str, Any]:
        if name is not None:
            n = name.strip()
            if not n:
                raise KoreDeckError("Project name cannot be empty")
            project["name"] = n
        if slug is not None:
            project["slug"] = slugify(slug, fallback="project")
        if description is not None:
            project["description"] = "" if description.strip().lower() == "none" else description
        if status is not None:
            project["status"] = validate_enum(status, PROJECT_STATUSES, "project status")
        if color is not None:
            project["color"] = normalize_color(color, DEFAULT_BOARD_COLOR)
        if archived is not None:
            if archived not in ("0", "1", "true", "false"):
                raise KoreDeckError(f"Invalid archive value '{archived}' (expected 0, 1, true, or false)")
            project["archived"] = archived in ("1", "true")
        if workspace_path is not None:
            if workspace_path.strip().lower() == "none":
                project["workspacePath"] = ""
            else:
                project["workspacePath"] = normalize_workspace_path(workspace_path)
        project["updatedAt"] = now_iso_utc()
        return project

    def delete_project(self, project: dict[str, Any]) -> None:
        self.projects = [p for p in self.projects if p["id"] != project["id"]]

    def link_board(self, project: dict[str, Any], board_id: str, make_default: bool = False) -> dict[str, Any]:
        bid = board_id.strip()
        if not bid:
            raise KoreDeckError("Board ID cannot be empty")
        if bid not in project["boardIds"]:
            project["boardIds"].append(bid)
        if make_default or not project["defaultBoardId"]:
            project["defaultBoardId"] = bid
        project["updatedAt"] = now_iso_utc()
        return project

    def unlink_board(self, project: dict[str, Any], board_id: str) -> dict[str, Any]:
        bid = board_id.strip()
        project["boardIds"] = [x for x in project["boardIds"] if x != bid]
        if project["defaultBoardId"] == bid:
            project["defaultBoardId"] = ""
        project["updatedAt"] = now_iso_utc()
        return project

    # --- Repo CRUD (with referential cleanup on remove) ---

    def add_repo(
        self,
        project: dict[str, Any],
        name: str,
        path: str,
        role: str = "",
        default_branch: str = "main",
        notes: str = "",
    ) -> dict[str, Any]:
        n = name.strip()
        if not n:
            raise KoreDeckError("Repo name cannot be empty")
        repo: dict[str, Any] = {
            "id": generate_id(),
            "name": n,
            "path": normalize_workspace_path(path),
            "role": role.strip(),
            "defaultBranch": default_branch.strip() or "main",
            "notes": notes,
        }
        project["repos"].append(repo)
        project["updatedAt"] = now_iso_utc()
        return repo

    def update_repo(
        self,
        project: dict[str, Any],
        repo: dict[str, Any],
        name: Optional[str] = None,
        path: Optional[str] = None,
        role: Optional[str] = None,
        default_branch: Optional[str] = None,
        notes: Optional[str] = None,
    ) -> dict[str, Any]:
        if name is not None:
            n = name.strip()
            if not n:
                raise KoreDeckError("Repo name cannot be empty")
            repo["name"] = n
        if path is not None:
            repo["path"] = normalize_workspace_path(path)
        if role is not None:
            repo["role"] = "" if role.strip().lower() == "none" else role.strip()
        if default_branch is not None:
            repo["defaultBranch"] = default_branch.strip() or "main"
        if notes is not None:
            repo["notes"] = "" if notes.strip().lower() == "none" else notes
        project["updatedAt"] = now_iso_utc()
        return repo

    def remove_repo(self, project: dict[str, Any], repo: dict[str, Any]) -> None:
        rid = repo["id"]
        project["repos"] = [r for r in project["repos"] if r["id"] != rid]
        for sp in project["specs"]:
            if rid in sp["repoIds"]:
                sp["repoIds"] = [x for x in sp["repoIds"] if x != rid]
        for f in project["features"]:
            if rid in f["repoIds"]:
                f["repoIds"] = [x for x in f["repoIds"] if x != rid]
        for v in project["versions"]:
            if rid in v["repoRefs"]:
                del v["repoRefs"][rid]
        project["updatedAt"] = now_iso_utc()

    # --- Spec CRUD ---

    def create_spec(
        self,
        project: dict[str, Any],
        title: str,
        status: str = "draft",
        file_path: str = "",
        create_file: bool = False,
        summary: str = "",
        content: str = "",
        version_id: str = "",
        repo_ids: Optional[list[str]] = None,
    ) -> dict[str, Any]:
        t = title.strip()
        if not t:
            raise KoreDeckError("Spec title cannot be empty")
        st = validate_enum(status, SPEC_STATUSES, "spec status")
        fp = file_path.strip().replace("\\", "/")
        if create_file and not fp:
            spec_slug = slugify(t, fallback="spec")
            fp = f".local/kore-deck/specs/{project['slug']}/{spec_slug}.md"

        final_content = content
        if create_file and fp:
            disk_path = _resolve_spec_disk_path(self.path, fp, project, for_write=True)
            if disk_path is not None:
                if disk_path.exists():
                    if not final_content:
                        try:
                            final_content = disk_path.read_text(encoding="utf-8")
                        except OSError as exc:
                            raise KoreDeckError(f"Cannot read existing spec file {disk_path}: {exc}") from exc
                else:
                    body = final_content if final_content else (f"# {t}\n\n{summary}\n" if summary else f"# {t}\n")
                    _atomic_write_text(disk_path, body, prefix=".spec-")
                    if not final_content:
                        final_content = body

        ts = now_iso_utc()
        spec: dict[str, Any] = {
            "id": generate_id(),
            "title": t,
            "status": st,
            "filePath": fp,
            "summary": summary,
            "content": final_content,
            "versionId": version_id.strip(),
            "repoIds": _dedupe_str_list(repo_ids or []),
            "createdAt": ts,
            "updatedAt": ts,
        }
        project["specs"].append(spec)
        project["updatedAt"] = ts
        return spec

    def update_spec(
        self,
        project: dict[str, Any],
        spec: dict[str, Any],
        title: Optional[str] = None,
        status: Optional[str] = None,
        file_path: Optional[str] = None,
        summary: Optional[str] = None,
        content: Optional[str] = None,
        write_file: bool = False,
        version_id: Optional[str] = None,
        repo_ids: Optional[list[str]] = None,
        clear_repos: bool = False,
    ) -> dict[str, Any]:
        if title is not None:
            t = title.strip()
            if not t:
                raise KoreDeckError("Spec title cannot be empty")
            spec["title"] = t
        if status is not None:
            spec["status"] = validate_enum(status, SPEC_STATUSES, "spec status")
        if file_path is not None:
            spec["filePath"] = "" if file_path.strip().lower() == "none" else file_path.strip().replace("\\", "/")
        if summary is not None:
            spec["summary"] = "" if summary.strip().lower() == "none" else summary
        if content is not None:
            spec["content"] = content
        if version_id is not None:
            spec["versionId"] = "" if version_id.strip().lower() == "none" else version_id.strip()
        if clear_repos:
            spec["repoIds"] = []
        elif repo_ids is not None:
            spec["repoIds"] = _dedupe_str_list(repo_ids)
        if write_file and spec["filePath"]:
            disk_path = _resolve_spec_disk_path(self.path, spec["filePath"], project, for_write=True)
            if disk_path is not None:
                _atomic_write_text(disk_path, spec["content"], prefix=".spec-")
        ts = now_iso_utc()
        spec["updatedAt"] = ts
        project["updatedAt"] = ts
        return spec

    def delete_spec(self, project: dict[str, Any], spec: dict[str, Any]) -> None:
        spid = spec["id"]
        project["specs"] = [sp for sp in project["specs"] if sp["id"] != spid]
        for f in project["features"]:
            if f["specId"] == spid:
                f["specId"] = ""
        project["updatedAt"] = now_iso_utc()

    # --- Version CRUD ---

    def create_version(
        self,
        project: dict[str, Any],
        name: str,
        status: str = "planned",
        start_date: str = "",
        release_date: str = "",
        summary: str = "",
        repo_refs: Optional[dict[str, str]] = None,
        order: Optional[int] = None,
    ) -> dict[str, Any]:
        n = name.strip()
        if not n:
            raise KoreDeckError("Version name cannot be empty")
        st = validate_enum(status, VERSION_STATUSES, "version status")
        sd = validate_date(start_date, "startDate") if start_date else ""
        rd = validate_date(release_date, "releaseDate") if release_date else ""
        ts = now_iso_utc()
        version: dict[str, Any] = {
            "id": generate_id(),
            "name": n,
            "status": st,
            "startDate": sd,
            "releaseDate": rd,
            "summary": summary,
            "repoRefs": dict(repo_refs or {}),
            "order": len(project["versions"]) if order is None else int(order),
            "createdAt": ts,
            "updatedAt": ts,
        }
        project["versions"].append(version)
        _sort_and_reindex_ordered(project["versions"], "name")
        project["updatedAt"] = ts
        return version

    def update_version(
        self,
        project: dict[str, Any],
        version: dict[str, Any],
        name: Optional[str] = None,
        status: Optional[str] = None,
        start_date: Optional[str] = None,
        release_date: Optional[str] = None,
        summary: Optional[str] = None,
        repo_refs_patch: Optional[dict[str, str]] = None,
        clear_repo_refs: bool = False,
        order: Optional[int] = None,
    ) -> dict[str, Any]:
        if name is not None:
            n = name.strip()
            if not n:
                raise KoreDeckError("Version name cannot be empty")
            version["name"] = n
        if status is not None:
            version["status"] = validate_enum(status, VERSION_STATUSES, "version status")
        if start_date is not None:
            version["startDate"] = validate_date(start_date, "startDate")
        if release_date is not None:
            version["releaseDate"] = validate_date(release_date, "releaseDate")
        if summary is not None:
            version["summary"] = "" if summary.strip().lower() == "none" else summary
        if clear_repo_refs:
            version["repoRefs"] = {}
        if repo_refs_patch:
            for rid, ref in repo_refs_patch.items():
                if not ref or ref.strip().lower() == "none":
                    version["repoRefs"].pop(rid, None)
                else:
                    version["repoRefs"][rid] = ref.strip()
        if order is not None:
            version["order"] = int(order)
        _sort_and_reindex_ordered(project["versions"], "name")
        ts = now_iso_utc()
        version["updatedAt"] = ts
        project["updatedAt"] = ts
        return version

    def delete_version(self, project: dict[str, Any], version: dict[str, Any]) -> None:
        vid = version["id"]
        project["versions"] = [v for v in project["versions"] if v["id"] != vid]
        for sp in project["specs"]:
            if sp["versionId"] == vid:
                sp["versionId"] = ""
        for m in project["milestones"]:
            if m["versionId"] == vid:
                m["versionId"] = ""
        for f in project["features"]:
            if f["versionId"] == vid:
                f["versionId"] = ""
        _sort_and_reindex_ordered(project["versions"], "name")
        project["updatedAt"] = now_iso_utc()

    # --- Milestone CRUD ---

    def create_milestone(
        self,
        project: dict[str, Any],
        title: str,
        description: str = "",
        version_id: str = "",
        status: str = "planned",
        start_date: str = "",
        due_date: str = "",
        order: Optional[int] = None,
    ) -> dict[str, Any]:
        t = title.strip()
        if not t:
            raise KoreDeckError("Milestone title cannot be empty")
        st = validate_enum(status, MILESTONE_STATUSES, "milestone status")
        sd = validate_date(start_date, "startDate") if start_date else ""
        dd = validate_date(due_date, "dueDate") if due_date else ""
        ts = now_iso_utc()
        milestone: dict[str, Any] = {
            "id": generate_id(),
            "title": t,
            "description": description,
            "versionId": version_id.strip(),
            "status": st,
            "startDate": sd,
            "dueDate": dd,
            "order": len(project["milestones"]) if order is None else int(order),
            "createdAt": ts,
            "updatedAt": ts,
        }
        project["milestones"].append(milestone)
        _sort_and_reindex_ordered(project["milestones"], "title")
        project["updatedAt"] = ts
        return milestone

    def update_milestone(
        self,
        project: dict[str, Any],
        milestone: dict[str, Any],
        title: Optional[str] = None,
        description: Optional[str] = None,
        version_id: Optional[str] = None,
        status: Optional[str] = None,
        start_date: Optional[str] = None,
        due_date: Optional[str] = None,
        order: Optional[int] = None,
    ) -> dict[str, Any]:
        if title is not None:
            t = title.strip()
            if not t:
                raise KoreDeckError("Milestone title cannot be empty")
            milestone["title"] = t
        if description is not None:
            milestone["description"] = "" if description.strip().lower() == "none" else description
        if version_id is not None:
            milestone["versionId"] = "" if version_id.strip().lower() == "none" else version_id.strip()
        if status is not None:
            milestone["status"] = validate_enum(status, MILESTONE_STATUSES, "milestone status")
        if start_date is not None:
            milestone["startDate"] = validate_date(start_date, "startDate")
        if due_date is not None:
            milestone["dueDate"] = validate_date(due_date, "dueDate")
        if order is not None:
            milestone["order"] = int(order)
        _sort_and_reindex_ordered(project["milestones"], "title")
        ts = now_iso_utc()
        milestone["updatedAt"] = ts
        project["updatedAt"] = ts
        return milestone

    def delete_milestone(self, project: dict[str, Any], milestone: dict[str, Any]) -> None:
        mid = milestone["id"]
        project["milestones"] = [m for m in project["milestones"] if m["id"] != mid]
        for f in project["features"]:
            if f["milestoneId"] == mid:
                f["milestoneId"] = ""
        _sort_and_reindex_ordered(project["milestones"], "title")
        project["updatedAt"] = now_iso_utc()

    # --- Feature CRUD ---

    def create_feature(
        self,
        project: dict[str, Any],
        title: str,
        description: str = "",
        status: str = "planned",
        priority: str = "medium",
        version_id: str = "",
        milestone_id: str = "",
        spec_id: str = "",
        repo_ids: Optional[list[str]] = None,
        board_id: str = "",
        start_date: str = "",
        due_date: str = "",
        order: Optional[int] = None,
    ) -> dict[str, Any]:
        t = title.strip()
        if not t:
            raise KoreDeckError("Feature title cannot be empty")
        st = validate_enum(status, FEATURE_STATUSES, "feature status")
        pr = validate_enum(priority, FEATURE_PRIORITIES, "feature priority")
        sd = validate_date(start_date, "startDate") if start_date else ""
        dd = validate_date(due_date, "dueDate") if due_date else ""
        ts = now_iso_utc()
        feature: dict[str, Any] = {
            "id": generate_id(),
            "title": t,
            "description": description,
            "status": st,
            "priority": pr,
            "versionId": version_id.strip(),
            "milestoneId": milestone_id.strip(),
            "specId": spec_id.strip(),
            "repoIds": _dedupe_str_list(repo_ids or []),
            "boardId": board_id.strip(),
            "cardIds": [],
            "startDate": sd,
            "dueDate": dd,
            "order": len(project["features"]) if order is None else int(order),
            "createdAt": ts,
            "updatedAt": ts,
        }
        project["features"].append(feature)
        _sort_and_reindex_ordered(project["features"], "title")
        project["updatedAt"] = ts
        return feature

    def update_feature(
        self,
        project: dict[str, Any],
        feature: dict[str, Any],
        title: Optional[str] = None,
        description: Optional[str] = None,
        status: Optional[str] = None,
        priority: Optional[str] = None,
        version_id: Optional[str] = None,
        milestone_id: Optional[str] = None,
        spec_id: Optional[str] = None,
        repo_ids: Optional[list[str]] = None,
        clear_repos: bool = False,
        board_id: Optional[str] = None,
        start_date: Optional[str] = None,
        due_date: Optional[str] = None,
        order: Optional[int] = None,
    ) -> dict[str, Any]:
        if title is not None:
            t = title.strip()
            if not t:
                raise KoreDeckError("Feature title cannot be empty")
            feature["title"] = t
        if description is not None:
            feature["description"] = "" if description.strip().lower() == "none" else description
        if status is not None:
            feature["status"] = validate_enum(status, FEATURE_STATUSES, "feature status")
        if priority is not None:
            feature["priority"] = validate_enum(priority, FEATURE_PRIORITIES, "feature priority")
        if version_id is not None:
            feature["versionId"] = "" if version_id.strip().lower() == "none" else version_id.strip()
        if milestone_id is not None:
            feature["milestoneId"] = "" if milestone_id.strip().lower() == "none" else milestone_id.strip()
        if spec_id is not None:
            feature["specId"] = "" if spec_id.strip().lower() == "none" else spec_id.strip()
        if clear_repos:
            feature["repoIds"] = []
        elif repo_ids is not None:
            feature["repoIds"] = _dedupe_str_list(repo_ids)
        if board_id is not None:
            feature["boardId"] = "" if board_id.strip().lower() == "none" else board_id.strip()
        if start_date is not None:
            feature["startDate"] = validate_date(start_date, "startDate")
        if due_date is not None:
            feature["dueDate"] = validate_date(due_date, "dueDate")
        if order is not None:
            feature["order"] = int(order)
        _sort_and_reindex_ordered(project["features"], "title")
        ts = now_iso_utc()
        feature["updatedAt"] = ts
        project["updatedAt"] = ts
        return feature

    def delete_feature(self, project: dict[str, Any], feature: dict[str, Any]) -> None:
        fid = feature["id"]
        project["features"] = [f for f in project["features"] if f["id"] != fid]
        _sort_and_reindex_ordered(project["features"], "title")
        project["updatedAt"] = now_iso_utc()

    # --- Linked card creation, schedule, progress, markdown export ---

    def _collect_linked_cards(
        self,
        project: dict[str, Any],
        kanban_store: Optional[KoreDeckStore],
    ) -> list[tuple[dict[str, Any], dict[str, Any], dict[str, Any]]]:
        if kanban_store is None:
            return []
        feature_card_ids: set[str] = set()
        for f in project["features"]:
            for cid in f["cardIds"]:
                feature_card_ids.add(cid)
        seen: set[str] = set()
        out: list[tuple[dict[str, Any], dict[str, Any], dict[str, Any]]] = []
        for board in kanban_store.boards:
            for stack in board["stacks"]:
                for card in stack["cards"]:
                    cid = card["id"]
                    if cid in seen:
                        continue
                    if card.get("projectId") == project["id"] or cid in feature_card_ids:
                        seen.add(cid)
                        out.append((board, stack, card))
        return out

    def create_linked_kanban_card(
        self,
        project: dict[str, Any],
        feature: dict[str, Any],
        kanban_store: KoreDeckStore,
        board_ref: Optional[str] = None,
        stack_ref: str = "-",
    ) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
        if board_ref:
            board = kanban_store.require_board(board_ref)
        elif feature.get("boardId"):
            board = kanban_store.require_board(feature["boardId"])
        elif project.get("defaultBoardId"):
            board = kanban_store.require_board(project["defaultBoardId"])
        elif project.get("boardIds"):
            board = kanban_store.require_board(project["boardIds"][0])
        else:
            raise KoreDeckError(
                f"No board linked to project '{project['name']}'; pass --board or link a board first"
            )

        stack, card = kanban_store.create_card(
            board,
            stack_ref or "-",
            feature["title"],
            description=feature.get("description", ""),
            due_date=feature.get("dueDate", ""),
        )
        repo_id = feature["repoIds"][0] if len(feature["repoIds"]) == 1 else ""
        kanban_store.set_card_links(
            board,
            card,
            {
                "projectId": project["id"],
                "versionId": feature.get("versionId", ""),
                "milestoneId": feature.get("milestoneId", ""),
                "featureId": feature["id"],
                "repoId": repo_id,
            },
        )
        if not feature.get("boardId"):
            feature["boardId"] = board["id"]
        if card["id"] not in feature["cardIds"]:
            feature["cardIds"].append(card["id"])
        ts = now_iso_utc()
        feature["updatedAt"] = ts
        project["updatedAt"] = ts
        return board, stack, card

    def build_schedule(
        self,
        project: dict[str, Any],
        kanban_store: Optional[KoreDeckStore] = None,
        version_filter: str = "",
        include_cards: bool = False,
        overdue_only: bool = False,
        today: Optional[str] = None,
    ) -> list[dict[str, Any]]:
        today_str = today if today else datetime.now().strftime("%Y-%m-%d")
        version_map = {v["id"]: v["name"] for v in project["versions"]}
        version_id_filter = ""
        if version_filter:
            ver = self.require_version(project, version_filter)
            version_id_filter = ver["id"]

        items: list[dict[str, Any]] = []
        kind_order = {"version": 0, "milestone": 1, "feature": 2, "card": 3}

        for v in project["versions"]:
            if version_id_filter and v["id"] != version_id_filter:
                continue
            eff_date = v["releaseDate"] or v["startDate"]
            overdue = bool(eff_date and eff_date < today_str and v["status"] not in ("released", "archived"))
            items.append({
                "kind": "version",
                "id": v["id"],
                "title": v["name"],
                "status": v["status"],
                "startDate": v["startDate"],
                "dueDate": v["releaseDate"],
                "date": eff_date,
                "overdue": overdue,
                "versionId": v["id"],
                "versionName": v["name"],
                "milestoneId": "",
                "boardId": "",
                "stackTitle": "",
                "done": v["status"] == "released",
            })

        for m in project["milestones"]:
            if version_id_filter and m["versionId"] != version_id_filter:
                continue
            eff_date = m["dueDate"] or m["startDate"]
            overdue = bool(eff_date and eff_date < today_str and m["status"] != "completed")
            items.append({
                "kind": "milestone",
                "id": m["id"],
                "title": m["title"],
                "status": m["status"],
                "startDate": m["startDate"],
                "dueDate": m["dueDate"],
                "date": eff_date,
                "overdue": overdue,
                "versionId": m["versionId"],
                "versionName": version_map.get(m["versionId"], ""),
                "milestoneId": m["id"],
                "boardId": "",
                "stackTitle": "",
                "done": m["status"] == "completed",
            })

        feature_version_by_card: dict[str, str] = {}
        for f in project["features"]:
            for cid in f["cardIds"]:
                if f["versionId"]:
                    feature_version_by_card[cid] = f["versionId"]
            if version_id_filter and f["versionId"] != version_id_filter:
                continue
            eff_date = f["dueDate"] or f["startDate"]
            overdue = bool(eff_date and eff_date < today_str and f["status"] not in ("done", "cut"))
            items.append({
                "kind": "feature",
                "id": f["id"],
                "title": f["title"],
                "status": f["status"],
                "startDate": f["startDate"],
                "dueDate": f["dueDate"],
                "date": eff_date,
                "overdue": overdue,
                "versionId": f["versionId"],
                "versionName": version_map.get(f["versionId"], ""),
                "milestoneId": f["milestoneId"],
                "boardId": f["boardId"],
                "stackTitle": "",
                "done": f["status"] == "done",
            })

        if include_cards and kanban_store is not None:
            for board, stack, card in self._collect_linked_cards(project, kanban_store):
                card_vid = str(card.get("versionId", "")).strip() or feature_version_by_card.get(card["id"], "")
                if version_id_filter and card_vid != version_id_filter:
                    continue
                eff_date = card.get("dueDate", "")
                overdue = bool(eff_date and eff_date < today_str and not card.get("done", False))
                items.append({
                    "kind": "card",
                    "id": card["id"],
                    "title": card["title"],
                    "status": "done" if card.get("done", False) else "open",
                    "startDate": "",
                    "dueDate": eff_date,
                    "date": eff_date,
                    "overdue": overdue,
                    "versionId": card_vid,
                    "versionName": version_map.get(card_vid, ""),
                    "milestoneId": str(card.get("milestoneId", "")).strip(),
                    "boardId": board["id"],
                    "stackTitle": stack["title"],
                    "done": bool(card.get("done", False)),
                })

        if overdue_only:
            items = [it for it in items if it["overdue"]]

        items.sort(key=lambda it: (0 if it["date"] else 1, it["date"], kind_order.get(it["kind"], 9), it["title"].lower()))
        return items

    def compute_progress(
        self,
        project: dict[str, Any],
        kanban_store: Optional[KoreDeckStore] = None,
    ) -> dict[str, Any]:
        features = project["features"]
        f_total = len(features)
        f_done = sum(1 for f in features if f["status"] == "done")
        f_in_prog = sum(1 for f in features if f["status"] == "in_progress")
        f_blocked = sum(1 for f in features if f["status"] == "blocked")
        f_cut = sum(1 for f in features if f["status"] == "cut")

        milestones = project["milestones"]
        m_total = len(milestones)
        m_done = sum(1 for m in milestones if m["status"] == "completed")
        m_active = sum(1 for m in milestones if m["status"] == "active")
        m_blocked = sum(1 for m in milestones if m["status"] == "blocked")

        linked_cards = self._collect_linked_cards(project, kanban_store)
        c_total = len(linked_cards)
        c_done = sum(1 for _, _, c in linked_cards if c.get("done", False))

        return {
            "features": {
                "total": f_total,
                "active": f_total - f_cut,
                "done": f_done,
                "inProgress": f_in_prog,
                "blocked": f_blocked,
                "cut": f_cut,
            },
            "milestones": {
                "total": m_total,
                "completed": m_done,
                "active": m_active,
                "blocked": m_blocked,
            },
            "cards": {
                "total": c_total,
                "done": c_done,
            },
        }

    def export_project_markdown(
        self,
        project: dict[str, Any],
        kanban_store: Optional[KoreDeckStore] = None,
        include_cards: bool = True,
    ) -> str:
        repo_map = {r["id"]: r["name"] for r in project["repos"]}
        ver_map = {v["id"]: v["name"] for v in project["versions"]}
        ms_map = {m["id"]: m["title"] for m in project["milestones"]}
        sp_map = {s["id"]: s["title"] for s in project["specs"]}
        progress = self.compute_progress(project, kanban_store)

        lines: list[str] = [
            f"# {project['name']}",
            "",
            f"- **Slug:** `{project['slug']}`",
            f"- **Status:** `{project['status']}`",
            f"- **Color:** `#{project['color']}`",
        ]
        if project.get("workspacePath"):
            lines.append(f"- **Workspace:** `{project['workspacePath']}`")
        if project.get("defaultBoardId"):
            lines.append(f"- **Default Board:** `{project['defaultBoardId']}`")
        if project.get("boardIds"):
            lines.append(f"- **Boards:** {', '.join(f'`{bid}`' for bid in project['boardIds'])}")
        fp = progress["features"]
        mp = progress["milestones"]
        cp = progress["cards"]
        lines.append(
            f"- **Progress:** {fp['done']}/{fp['active']} features done, "
            f"{mp['completed']}/{mp['total']} milestones completed, "
            f"{cp['done']}/{cp['total']} linked cards done"
        )
        if project.get("description"):
            lines.extend(["", project["description"]])

        lines.extend(["", "## Repositories", ""])
        if project["repos"]:
            lines.append("| Name | Path | Role | Branch | Notes |")
            lines.append("| --- | --- | --- | --- | --- |")
            for r in project["repos"]:
                lines.append(f"| {r['name']} | `{r['path']}` | {r['role'] or '-'} | `{r['defaultBranch']}` | {r['notes'] or '-'} |")
        else:
            lines.append("_No repositories linked._")

        lines.extend(["", "## Specs", ""])
        if project["specs"]:
            for sp in project["specs"]:
                vlabel = ver_map.get(sp["versionId"], "-") if sp["versionId"] else "-"
                rlabel = ", ".join(repo_map.get(rid, rid) for rid in sp["repoIds"]) or "-"
                lines.append(f"### {sp['title']} (`{sp['status']}`)")
                lines.append(f"- **Version:** {vlabel} | **Repos:** {rlabel}")
                if sp["filePath"]:
                    lines.append(f"- **File:** `{sp['filePath']}`")
                if sp["summary"]:
                    lines.append(f"- **Summary:** {sp['summary']}")
                body = sp["content"]
                if not body and sp["filePath"]:
                    disk = _resolve_spec_disk_path(self.path, sp["filePath"], project, for_write=False)
                    if disk is not None and disk.is_file():
                        try:
                            body = disk.read_text(encoding="utf-8")
                        except OSError:
                            body = ""
                if body:
                    lines.extend(["", body.rstrip()])
                lines.append("")
        else:
            lines.append("_No specs yet._")

        lines.extend(["", "## Versions", ""])
        if project["versions"]:
            for v in project["versions"]:
                dates = f"{v['startDate'] or '?'} → {v['releaseDate'] or '?'}"
                lines.append(f"### {v['name']} (`{v['status']}`) — {dates}")
                if v["summary"]:
                    lines.append(v["summary"])
                if v["repoRefs"]:
                    refs_str = ", ".join(f"`{repo_map.get(rid, rid)}@{ref}`" for rid, ref in v["repoRefs"].items())
                    lines.append(f"- **Repo Refs:** {refs_str}")
                lines.append("")
        else:
            lines.append("_No versions yet._")

        lines.extend(["", "## Milestones", ""])
        if project["milestones"]:
            lines.append("| Title | Status | Version | Start | Due |")
            lines.append("| --- | --- | --- | --- | --- |")
            for m in project["milestones"]:
                vlabel = ver_map.get(m["versionId"], "-") if m["versionId"] else "-"
                lines.append(f"| {m['title']} | `{m['status']}` | {vlabel} | {m['startDate'] or '-'} | {m['dueDate'] or '-'} |")
        else:
            lines.append("_No milestones yet._")

        lines.extend(["", "## Features", ""])
        if project["features"]:
            lines.append("| Title | Status | Priority | Version | Milestone | Spec | Due | Cards |")
            lines.append("| --- | --- | --- | --- | --- | --- | --- | --- |")
            for f in project["features"]:
                vlabel = ver_map.get(f["versionId"], "-") if f["versionId"] else "-"
                mlabel = ms_map.get(f["milestoneId"], "-") if f["milestoneId"] else "-"
                slabel = sp_map.get(f["specId"], "-") if f["specId"] else "-"
                lines.append(
                    f"| {f['title']} | `{f['status']}` | `{f['priority']}` | {vlabel} | {mlabel} | {slabel} | {f['dueDate'] or '-'} | {len(f['cardIds'])} |"
                )
        else:
            lines.append("_No features yet._")

        sched = self.build_schedule(project, kanban_store=kanban_store, include_cards=include_cards)
        lines.extend(["", "## Schedule", ""])
        if sched:
            lines.append("| Date | Kind | Title | Status | Version | Overdue |")
            lines.append("| --- | --- | --- | --- | --- | --- |")
            for it in sched:
                ov = "OVERDUE" if it["overdue"] else ""
                lines.append(
                    f"| {it['date'] or '-'} | `{it['kind']}` | {it['title']} | `{it['status']}` | {it['versionName'] or '-'} | {ov} |"
                )
        else:
            lines.append("_No scheduled items._")

        return "\n".join(lines).rstrip() + "\n"


def _sort_and_reindex_cards_preserve_order(stack: dict[str, Any]) -> None:
    for idx, card in enumerate(stack["cards"]):
        card["order"] = idx


def _print_json(obj: Any) -> None:
    print(json.dumps(obj, indent=2, ensure_ascii=False))


def _format_card_line(stack: dict[str, Any], card: dict[str, Any]) -> str:
    state = "DONE" if card.get("done") else "open"
    due = card.get("dueDate") or "-"
    return f"{card['id']} | [{stack['title']}] | {state} | {due} | {card['title']}"


def _extract_global_flags(argv: list[str]) -> tuple[Optional[str], Optional[str], Optional[str], bool, list[str]]:
    store_arg: Optional[str] = None
    projects_store_arg: Optional[str] = None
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
        elif tok == "--projects-store" and i + 1 < len(argv):
            projects_store_arg = argv[i + 1]
            i += 2
        elif tok.startswith("--projects-store="):
            projects_store_arg = tok.split("=", 1)[1]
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
    return store_arg, projects_store_arg, workspace_arg, json_out, rest


def _parse_repo_ref_pair(pair: str) -> tuple[str, str]:
    if "=" not in pair:
        raise KoreDeckError(f"Invalid --repo-ref '{pair}' (expected repo=ref)")
    repo_ref, git_ref = pair.split("=", 1)
    if not repo_ref.strip():
        raise KoreDeckError(f"Invalid --repo-ref '{pair}': repo cannot be empty")
    return repo_ref.strip(), git_ref.strip()


def _resolve_repo_ids(pstore: ProjectStore, project: dict[str, Any], refs: list[str]) -> list[str]:
    out: list[str] = []
    for ref in refs:
        repo = pstore.require_repo(project, ref)
        if repo["id"] not in out:
            out.append(repo["id"])
    return out


def _read_content_arg(content: Optional[str], content_file: Optional[str]) -> Optional[str]:
    if content_file is not None:
        p = Path(content_file).expanduser()
        try:
            return p.read_text(encoding="utf-8")
        except OSError as exc:
            raise KoreDeckError(f"Cannot read content file {p}: {exc}") from exc
    return content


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

    # --- Projects store path ---
    sub.add_parser("projects-path", help="Print resolved projects.json path")

    # --- Projects ---
    p_projs = sub.add_parser("projects", help="List projects")
    p_projs.add_argument("--archived", action="store_true", help="Include archived projects")

    p_proj = sub.add_parser("project", help="Show project details")
    p_proj.add_argument("project")

    p_cp = sub.add_parser("create-project", help="Create a project")
    p_cp.add_argument("name")
    p_cp.add_argument("--slug", default=None)
    p_cp.add_argument("--description", default="")
    p_cp.add_argument("--status", default="active")
    p_cp.add_argument("--color", default=DEFAULT_BOARD_COLOR)
    p_cp.add_argument("--with-board", action="store_true", help="Also create and link a Kanban board")

    p_up = sub.add_parser("update-project", help="Update a project")
    p_up.add_argument("project")
    p_up.add_argument("--name", default=None)
    p_up.add_argument("--slug", default=None)
    p_up.add_argument("--description", default=None)
    p_up.add_argument("--status", default=None)
    p_up.add_argument("--color", default=None)
    p_up.add_argument("--archive", default=None)

    p_dp = sub.add_parser("delete-project", help="Delete a project (requires --yes)")
    p_dp.add_argument("project")
    p_dp.add_argument("--yes", action="store_true")

    p_plb = sub.add_parser("project-link-board", help="Link a Kanban board to a project")
    p_plb.add_argument("project")
    p_plb.add_argument("board")
    p_plb.add_argument("--default", action="store_true", dest="make_default")

    p_pub = sub.add_parser("project-unlink-board", help="Unlink a Kanban board from a project")
    p_pub.add_argument("project")
    p_pub.add_argument("board")

    p_pex = sub.add_parser("project-export", help="Export a project summary as Markdown")
    p_pex.add_argument("project")
    p_pex.add_argument("--output", default=None)
    p_pex.add_argument("--include-cards", action="store_true")

    # --- Repos ---
    p_repos = sub.add_parser("repos", help="List repos in a project")
    p_repos.add_argument("project")

    p_ar = sub.add_parser("add-repo", help="Add a repository to a project")
    p_ar.add_argument("project")
    p_ar.add_argument("name")
    p_ar.add_argument("path")
    p_ar.add_argument("--role", default="")
    p_ar.add_argument("--branch", default="main")
    p_ar.add_argument("--notes", default="")

    p_ur = sub.add_parser("update-repo", help="Update a repository in a project")
    p_ur.add_argument("project")
    p_ur.add_argument("repo")
    p_ur.add_argument("--name", default=None)
    p_ur.add_argument("--path", default=None)
    p_ur.add_argument("--role", default=None)
    p_ur.add_argument("--branch", default=None)
    p_ur.add_argument("--notes", default=None)

    p_rr = sub.add_parser("remove-repo", help="Remove a repository from a project (requires --yes)")
    p_rr.add_argument("project")
    p_rr.add_argument("repo")
    p_rr.add_argument("--yes", action="store_true")

    # --- Specs ---
    p_specs = sub.add_parser("specs", help="List specs in a project")
    p_specs.add_argument("project")
    p_specs.add_argument("--version", default=None)
    p_specs.add_argument("--status", default=None)

    p_spec = sub.add_parser("spec", help="Show a spec")
    p_spec.add_argument("project")
    p_spec.add_argument("spec")
    p_spec.add_argument("--load-file", action="store_true", help="Load content from filePath if stored content is empty")

    p_csp = sub.add_parser("create-spec", help="Create a spec in a project")
    p_csp.add_argument("project")
    p_csp.add_argument("title")
    p_csp.add_argument("--status", default="draft")
    p_csp.add_argument("--file-path", default="")
    p_csp.add_argument("--create-file", action="store_true")
    p_csp.add_argument("--summary", default="")
    p_csp.add_argument("--content", default=None)
    p_csp.add_argument("--content-file", default=None)
    p_csp.add_argument("--version", default=None)
    p_csp.add_argument("--repo", action="append", default=[])

    p_usp = sub.add_parser("update-spec", help="Update a spec in a project")
    p_usp.add_argument("project")
    p_usp.add_argument("spec")
    p_usp.add_argument("--title", default=None)
    p_usp.add_argument("--status", default=None)
    p_usp.add_argument("--file-path", default=None)
    p_usp.add_argument("--summary", default=None)
    p_usp.add_argument("--content", default=None)
    p_usp.add_argument("--content-file", default=None)
    p_usp.add_argument("--write-file", action="store_true")
    p_usp.add_argument("--version", default=None)
    p_usp.add_argument("--repo", action="append", default=None)
    p_usp.add_argument("--clear-repos", action="store_true")

    p_dsp = sub.add_parser("delete-spec", help="Delete a spec (requires --yes)")
    p_dsp.add_argument("project")
    p_dsp.add_argument("spec")
    p_dsp.add_argument("--yes", action="store_true")

    # --- Versions ---
    p_vers = sub.add_parser("versions", help="List versions in a project")
    p_vers.add_argument("project")
    p_vers.add_argument("--status", default=None)

    p_cv = sub.add_parser("create-version", help="Create a version in a project")
    p_cv.add_argument("project")
    p_cv.add_argument("name")
    p_cv.add_argument("--status", default="planned")
    p_cv.add_argument("--start", default="")
    p_cv.add_argument("--release", default="")
    p_cv.add_argument("--summary", default="")
    p_cv.add_argument("--repo-ref", action="append", default=[])
    p_cv.add_argument("--order", type=int, default=None)

    p_uv = sub.add_parser("update-version", help="Update a version in a project")
    p_uv.add_argument("project")
    p_uv.add_argument("version")
    p_uv.add_argument("--name", default=None)
    p_uv.add_argument("--status", default=None)
    p_uv.add_argument("--start", default=None)
    p_uv.add_argument("--release", default=None)
    p_uv.add_argument("--summary", default=None)
    p_uv.add_argument("--repo-ref", action="append", default=None)
    p_uv.add_argument("--clear-repo-refs", action="store_true")
    p_uv.add_argument("--order", type=int, default=None)

    p_dv = sub.add_parser("delete-version", help="Delete a version (requires --yes)")
    p_dv.add_argument("project")
    p_dv.add_argument("version")
    p_dv.add_argument("--yes", action="store_true")

    # --- Milestones ---
    p_mss = sub.add_parser("milestones", help="List milestones in a project")
    p_mss.add_argument("project")
    p_mss.add_argument("--version", default=None)
    p_mss.add_argument("--status", default=None)

    p_cm = sub.add_parser("create-milestone", help="Create a milestone in a project")
    p_cm.add_argument("project")
    p_cm.add_argument("title")
    p_cm.add_argument("--description", default="")
    p_cm.add_argument("--version", default=None)
    p_cm.add_argument("--status", default="planned")
    p_cm.add_argument("--start", default="")
    p_cm.add_argument("--due", default="")
    p_cm.add_argument("--order", type=int, default=None)

    p_um = sub.add_parser("update-milestone", help="Update a milestone in a project")
    p_um.add_argument("project")
    p_um.add_argument("milestone")
    p_um.add_argument("--title", default=None)
    p_um.add_argument("--description", default=None)
    p_um.add_argument("--version", default=None)
    p_um.add_argument("--status", default=None)
    p_um.add_argument("--start", default=None)
    p_um.add_argument("--due", default=None)
    p_um.add_argument("--order", type=int, default=None)

    p_dm = sub.add_parser("delete-milestone", help="Delete a milestone (requires --yes)")
    p_dm.add_argument("project")
    p_dm.add_argument("milestone")
    p_dm.add_argument("--yes", action="store_true")

    # --- Features ---
    p_feats = sub.add_parser("features", help="List features in a project")
    p_feats.add_argument("project")
    p_feats.add_argument("--version", default=None)
    p_feats.add_argument("--milestone", default=None)
    p_feats.add_argument("--repo", default=None)
    p_feats.add_argument("--status", default=None)
    p_feats.add_argument("--priority", default=None)

    p_cf = sub.add_parser("create-feature", help="Create a feature in a project")
    p_cf.add_argument("project")
    p_cf.add_argument("title")
    p_cf.add_argument("--description", default="")
    p_cf.add_argument("--status", default="planned")
    p_cf.add_argument("--priority", default="medium")
    p_cf.add_argument("--version", default=None)
    p_cf.add_argument("--milestone", default=None)
    p_cf.add_argument("--spec", default=None)
    p_cf.add_argument("--repo", action="append", default=[])
    p_cf.add_argument("--board", default=None)
    p_cf.add_argument("--start", default="")
    p_cf.add_argument("--due", default="")
    p_cf.add_argument("--order", type=int, default=None)
    p_cf.add_argument("--create-card", nargs="?", const="-", default=None, metavar="STACK")

    p_uf = sub.add_parser("update-feature", help="Update a feature in a project")
    p_uf.add_argument("project")
    p_uf.add_argument("feature")
    p_uf.add_argument("--title", default=None)
    p_uf.add_argument("--description", default=None)
    p_uf.add_argument("--status", default=None)
    p_uf.add_argument("--priority", default=None)
    p_uf.add_argument("--version", default=None)
    p_uf.add_argument("--milestone", default=None)
    p_uf.add_argument("--spec", default=None)
    p_uf.add_argument("--repo", action="append", default=None)
    p_uf.add_argument("--clear-repos", action="store_true")
    p_uf.add_argument("--board", default=None)
    p_uf.add_argument("--start", default=None)
    p_uf.add_argument("--due", default=None)
    p_uf.add_argument("--order", type=int, default=None)

    p_df = sub.add_parser("delete-feature", help="Delete a feature (requires --yes)")
    p_df.add_argument("project")
    p_df.add_argument("feature")
    p_df.add_argument("--yes", action="store_true")

    p_f2c = sub.add_parser("feature-to-card", help="Create a linked Kanban card from a feature")
    p_f2c.add_argument("project")
    p_f2c.add_argument("feature")
    p_f2c.add_argument("--board", default=None)
    p_f2c.add_argument("--stack", default="-")

    p_lc = sub.add_parser("link-card", help="Link or unlink an existing Kanban card with a project")
    p_lc.add_argument("project")
    p_lc.add_argument("board")
    p_lc.add_argument("card")
    p_lc.add_argument("--version", default=None)
    p_lc.add_argument("--milestone", default=None)
    p_lc.add_argument("--feature", default=None)
    p_lc.add_argument("--repo", default=None)
    p_lc.add_argument("--unlink", action="store_true")

    # --- Schedule ---
    p_sch = sub.add_parser("schedule", help="Show chronological project schedule")
    p_sch.add_argument("project")
    p_sch.add_argument("--version", default="")
    p_sch.add_argument("--include-cards", action="store_true")
    p_sch.add_argument("--overdue", action="store_true")

    return p


def _load_optional_kanban(store: KoreDeckStore) -> Optional[KoreDeckStore]:
    if not store.path.exists():
        return None
    store.load()
    return store


def _dispatch_project_command(
    cmd: str,
    args: argparse.Namespace,
    pstore: ProjectStore,
    store: KoreDeckStore,
    workspace_arg: Optional[str],
    json_out: bool,
) -> int:
    pstore.load()

    # --- Projects ---
    if cmd == "projects":
        projs = pstore.list_projects(include_archived=args.archived)
        if json_out:
            _print_json(projs)
        else:
            for p in projs:
                arch = " [archived]" if p["archived"] else ""
                print(
                    f"{p['id']} | {p['slug']} | {p['status']} | "
                    f"{len(p['repos'])}r/{len(p['specs'])}s/{len(p['versions'])}v/{len(p['milestones'])}m/{len(p['features'])}f | "
                    f"{p['name']}{arch}"
                )
        return 0

    if cmd == "project":
        proj = pstore.require_project(args.project)
        if json_out:
            _print_json(proj)
        else:
            kstore = _load_optional_kanban(store)
            prog = pstore.compute_progress(proj, kstore)
            print(f"{proj['id']} | {proj['slug']} | #{proj['color']} | {proj['status']} | {proj['name']}")
            if proj["workspacePath"]:
                print(f"  workspace: {proj['workspacePath']}")
            if proj["defaultBoardId"] or proj["boardIds"]:
                print(f"  boards: {', '.join(proj['boardIds']) or '-'} (default: {proj['defaultBoardId'] or '-'})")
            print(
                f"  counts: {len(proj['repos'])} repos, {len(proj['specs'])} specs, "
                f"{len(proj['versions'])} versions, {len(proj['milestones'])} milestones, "
                f"{len(proj['features'])} features"
            )
            print(
                f"  progress: features {prog['features']['done']}/{prog['features']['active']}, "
                f"milestones {prog['milestones']['completed']}/{prog['milestones']['total']}, "
                f"cards {prog['cards']['done']}/{prog['cards']['total']}"
            )
        return 0

    if cmd == "create-project":
        ws_val = ""
        if workspace_arg and workspace_arg.strip().lower() != "none":
            ws_val = workspace_arg
        proj = pstore.create_project(
            args.name,
            slug=args.slug,
            description=args.description,
            status=args.status,
            color=args.color,
            workspace_path=ws_val,
        )
        created_board = None
        if args.with_board:
            store.load()
            created_board = store.create_board(
                proj["name"],
                color=proj["color"],
                workspace_path=ws_val,
                create_default_stacks=True,
            )
            pstore.link_board(proj, created_board["id"], make_default=True)
            store.save()
        pstore.save()
        if json_out:
            _print_json({**proj, "createdBoard": created_board} if created_board is not None else proj)
        else:
            extra = f" | board: {created_board['id']}" if created_board else ""
            print(f"{proj['id']} | {proj['slug']} | {proj['name']}{extra}")
        return 0

    if cmd == "update-project":
        proj = pstore.require_project(args.project)
        pstore.update_project(
            proj,
            name=args.name,
            slug=args.slug,
            description=args.description,
            status=args.status,
            color=args.color,
            archived=args.archive,
            workspace_path=workspace_arg,
        )
        pstore.save()
        if json_out:
            _print_json(proj)
        else:
            print(f"{proj['id']} | {proj['slug']} | {proj['status']} | {proj['name']}")
        return 0

    if cmd == "delete-project":
        if not args.yes:
            raise KoreDeckError("Refusing to delete project without --yes")
        proj = pstore.require_project(args.project)
        pstore.delete_project(proj)
        pstore.save()
        if json_out:
            _print_json({"deleted": proj["id"]})
        else:
            print(f"deleted project {proj['id']}")
        return 0

    if cmd == "project-link-board":
        proj = pstore.require_project(args.project)
        store.load()
        board = store.require_board(args.board)
        pstore.link_board(proj, board["id"], make_default=args.make_default)
        pstore.save()
        if json_out:
            _print_json(proj)
        else:
            print(f"linked board {board['id']} ({board['title']}) to project {proj['slug']}")
        return 0

    if cmd == "project-unlink-board":
        proj = pstore.require_project(args.project)
        board_id = args.board.strip()
        if store.path.exists():
            store.load()
            found = store.find_board(args.board)
            if found is not None:
                board_id = found["id"]
        pstore.unlink_board(proj, board_id)
        pstore.save()
        if json_out:
            _print_json(proj)
        else:
            print(f"unlinked board {board_id} from project {proj['slug']}")
        return 0

    if cmd == "project-export":
        proj = pstore.require_project(args.project)
        kstore = _load_optional_kanban(store)
        md = pstore.export_project_markdown(proj, kanban_store=kstore, include_cards=args.include_cards)
        out_path: Optional[str] = None
        if args.output:
            target = Path(args.output).expanduser()
            _atomic_write_text(target, md, prefix=".export-")
            out_path = str(target)
        if json_out:
            payload: dict[str, Any] = {"projectId": proj["id"], "slug": proj["slug"], "markdown": md}
            if out_path is not None:
                payload["output"] = out_path
            _print_json(payload)
        elif out_path is not None:
            print(out_path)
        else:
            sys.stdout.write(md)
        return 0

    # --- Repos ---
    if cmd == "repos":
        proj = pstore.require_project(args.project)
        if json_out:
            _print_json(proj["repos"])
        else:
            for r in proj["repos"]:
                print(f"{r['id']} | {r['name']} | {r['path']} | {r['role'] or '-'} | {r['defaultBranch']}")
        return 0

    if cmd == "add-repo":
        proj = pstore.require_project(args.project)
        repo = pstore.add_repo(
            proj,
            args.name,
            args.path,
            role=args.role,
            default_branch=args.branch,
            notes=args.notes,
        )
        pstore.save()
        if json_out:
            _print_json(repo)
        else:
            print(f"{repo['id']} | {repo['name']} | {repo['path']}")
        return 0

    if cmd == "update-repo":
        proj = pstore.require_project(args.project)
        repo = pstore.require_repo(proj, args.repo)
        pstore.update_repo(
            proj,
            repo,
            name=args.name,
            path=args.path,
            role=args.role,
            default_branch=args.branch,
            notes=args.notes,
        )
        pstore.save()
        if json_out:
            _print_json(repo)
        else:
            print(f"{repo['id']} | {repo['name']} | {repo['path']}")
        return 0

    if cmd == "remove-repo":
        if not args.yes:
            raise KoreDeckError("Refusing to remove repo without --yes")
        proj = pstore.require_project(args.project)
        repo = pstore.require_repo(proj, args.repo)
        pstore.remove_repo(proj, repo)
        pstore.save()
        if json_out:
            _print_json({"removed": repo["id"]})
        else:
            print(f"removed repo {repo['id']}")
        return 0

    # --- Specs ---
    if cmd == "specs":
        proj = pstore.require_project(args.project)
        items = list(proj["specs"])
        if args.version:
            ver = pstore.require_version(proj, args.version)
            items = [sp for sp in items if sp["versionId"] == ver["id"]]
        if args.status:
            st = validate_enum(args.status, SPEC_STATUSES, "spec status")
            items = [sp for sp in items if sp["status"] == st]
        if json_out:
            _print_json(items)
        else:
            for sp in items:
                print(f"{sp['id']} | {sp['status']} | {sp['filePath'] or '-'} | {sp['title']}")
        return 0

    if cmd == "spec":
        proj = pstore.require_project(args.project)
        sp = pstore.require_spec(proj, args.spec)
        out_sp = dict(sp)
        if args.load_file and not out_sp["content"] and out_sp["filePath"]:
            disk = _resolve_spec_disk_path(pstore.path, out_sp["filePath"], proj, for_write=False)
            if disk is not None and disk.is_file():
                out_sp["content"] = disk.read_text(encoding="utf-8")
        if json_out:
            _print_json(out_sp)
        else:
            print(f"{out_sp['id']} | {out_sp['status']} | {out_sp['title']}")
            if out_sp["filePath"]:
                print(f"file: {out_sp['filePath']}")
            if out_sp["summary"]:
                print(f"summary: {out_sp['summary']}")
            if out_sp["content"]:
                print(out_sp["content"].rstrip())
        return 0

    if cmd == "create-spec":
        proj = pstore.require_project(args.project)
        ver_id = ""
        if args.version:
            ver_id = pstore.require_version(proj, args.version)["id"]
        repo_ids = _resolve_repo_ids(pstore, proj, args.repo or [])
        content = _read_content_arg(args.content, args.content_file) or ""
        sp = pstore.create_spec(
            proj,
            args.title,
            status=args.status,
            file_path=args.file_path,
            create_file=args.create_file,
            summary=args.summary,
            content=content,
            version_id=ver_id,
            repo_ids=repo_ids,
        )
        pstore.save()
        if json_out:
            _print_json(sp)
        else:
            print(f"{sp['id']} | {sp['status']} | {sp['filePath'] or '-'} | {sp['title']}")
        return 0

    if cmd == "update-spec":
        proj = pstore.require_project(args.project)
        sp = pstore.require_spec(proj, args.spec)
        ver_id: Optional[str] = None
        if args.version is not None:
            ver_id = "" if args.version.strip().lower() == "none" else pstore.require_version(proj, args.version)["id"]
        repo_ids: Optional[list[str]] = None
        if args.repo is not None:
            repo_ids = _resolve_repo_ids(pstore, proj, args.repo)
        content = _read_content_arg(args.content, args.content_file)
        pstore.update_spec(
            proj,
            sp,
            title=args.title,
            status=args.status,
            file_path=args.file_path,
            summary=args.summary,
            content=content,
            write_file=args.write_file,
            version_id=ver_id,
            repo_ids=repo_ids,
            clear_repos=args.clear_repos,
        )
        pstore.save()
        if json_out:
            _print_json(sp)
        else:
            print(f"{sp['id']} | {sp['status']} | {sp['filePath'] or '-'} | {sp['title']}")
        return 0

    if cmd == "delete-spec":
        if not args.yes:
            raise KoreDeckError("Refusing to delete spec without --yes")
        proj = pstore.require_project(args.project)
        sp = pstore.require_spec(proj, args.spec)
        pstore.delete_spec(proj, sp)
        pstore.save()
        if json_out:
            _print_json({"deleted": sp["id"]})
        else:
            print(f"deleted spec {sp['id']}")
        return 0

    # --- Versions ---
    if cmd == "versions":
        proj = pstore.require_project(args.project)
        items = list(proj["versions"])
        if args.status:
            st = validate_enum(args.status, VERSION_STATUSES, "version status")
            items = [v for v in items if v["status"] == st]
        if json_out:
            _print_json(items)
        else:
            for v in items:
                dates = f"{v['startDate'] or '-'}..{v['releaseDate'] or '-'}"
                print(f"{v['id']} | {v['status']} | {dates} | {v['name']}")
        return 0

    if cmd == "create-version":
        proj = pstore.require_project(args.project)
        repo_refs: dict[str, str] = {}
        for pair in args.repo_ref or []:
            r_ref, g_ref = _parse_repo_ref_pair(pair)
            repo = pstore.require_repo(proj, r_ref)
            if g_ref and g_ref.lower() != "none":
                repo_refs[repo["id"]] = g_ref
        ver = pstore.create_version(
            proj,
            args.name,
            status=args.status,
            start_date=args.start,
            release_date=args.release,
            summary=args.summary,
            repo_refs=repo_refs,
            order=args.order,
        )
        pstore.save()
        if json_out:
            _print_json(ver)
        else:
            print(f"{ver['id']} | {ver['status']} | {ver['name']}")
        return 0

    if cmd == "update-version":
        proj = pstore.require_project(args.project)
        ver = pstore.require_version(proj, args.version)
        repo_refs_patch: dict[str, str] = {}
        if args.repo_ref:
            for pair in args.repo_ref:
                r_ref, g_ref = _parse_repo_ref_pair(pair)
                repo = pstore.require_repo(proj, r_ref)
                repo_refs_patch[repo["id"]] = g_ref
        pstore.update_version(
            proj,
            ver,
            name=args.name,
            status=args.status,
            start_date=args.start,
            release_date=args.release,
            summary=args.summary,
            repo_refs_patch=repo_refs_patch or None,
            clear_repo_refs=args.clear_repo_refs,
            order=args.order,
        )
        pstore.save()
        if json_out:
            _print_json(ver)
        else:
            print(f"{ver['id']} | {ver['status']} | {ver['name']}")
        return 0

    if cmd == "delete-version":
        if not args.yes:
            raise KoreDeckError("Refusing to delete version without --yes")
        proj = pstore.require_project(args.project)
        ver = pstore.require_version(proj, args.version)
        pstore.delete_version(proj, ver)
        pstore.save()
        if json_out:
            _print_json({"deleted": ver["id"]})
        else:
            print(f"deleted version {ver['id']}")
        return 0

    # --- Milestones ---
    if cmd == "milestones":
        proj = pstore.require_project(args.project)
        items = list(proj["milestones"])
        if args.version:
            ver = pstore.require_version(proj, args.version)
            items = [m for m in items if m["versionId"] == ver["id"]]
        if args.status:
            st = validate_enum(args.status, MILESTONE_STATUSES, "milestone status")
            items = [m for m in items if m["status"] == st]
        if json_out:
            _print_json(items)
        else:
            for m in items:
                print(f"{m['id']} | {m['status']} | {m['dueDate'] or '-'} | {m['title']}")
        return 0

    if cmd == "create-milestone":
        proj = pstore.require_project(args.project)
        ver_id = pstore.require_version(proj, args.version)["id"] if args.version else ""
        ms = pstore.create_milestone(
            proj,
            args.title,
            description=args.description,
            version_id=ver_id,
            status=args.status,
            start_date=args.start,
            due_date=args.due,
            order=args.order,
        )
        pstore.save()
        if json_out:
            _print_json(ms)
        else:
            print(f"{ms['id']} | {ms['status']} | {ms['dueDate'] or '-'} | {ms['title']}")
        return 0

    if cmd == "update-milestone":
        proj = pstore.require_project(args.project)
        ms = pstore.require_milestone(proj, args.milestone)
        ver_id = None
        if args.version is not None:
            ver_id = "" if args.version.strip().lower() == "none" else pstore.require_version(proj, args.version)["id"]
        pstore.update_milestone(
            proj,
            ms,
            title=args.title,
            description=args.description,
            version_id=ver_id,
            status=args.status,
            start_date=args.start,
            due_date=args.due,
            order=args.order,
        )
        pstore.save()
        if json_out:
            _print_json(ms)
        else:
            print(f"{ms['id']} | {ms['status']} | {ms['dueDate'] or '-'} | {ms['title']}")
        return 0

    if cmd == "delete-milestone":
        if not args.yes:
            raise KoreDeckError("Refusing to delete milestone without --yes")
        proj = pstore.require_project(args.project)
        ms = pstore.require_milestone(proj, args.milestone)
        pstore.delete_milestone(proj, ms)
        pstore.save()
        if json_out:
            _print_json({"deleted": ms["id"]})
        else:
            print(f"deleted milestone {ms['id']}")
        return 0

    # --- Features ---
    if cmd == "features":
        proj = pstore.require_project(args.project)
        items = list(proj["features"])
        if args.version:
            ver = pstore.require_version(proj, args.version)
            items = [f for f in items if f["versionId"] == ver["id"]]
        if args.milestone:
            ms = pstore.require_milestone(proj, args.milestone)
            items = [f for f in items if f["milestoneId"] == ms["id"]]
        if args.repo:
            repo = pstore.require_repo(proj, args.repo)
            items = [f for f in items if repo["id"] in f["repoIds"]]
        if args.status:
            st = validate_enum(args.status, FEATURE_STATUSES, "feature status")
            items = [f for f in items if f["status"] == st]
        if args.priority:
            pr = validate_enum(args.priority, FEATURE_PRIORITIES, "feature priority")
            items = [f for f in items if f["priority"] == pr]
        if json_out:
            _print_json(items)
        else:
            for f in items:
                print(
                    f"{f['id']} | {f['status']} | {f['priority']} | "
                    f"{f['dueDate'] or '-'} | {len(f['cardIds'])}c | {f['title']}"
                )
        return 0

    if cmd == "create-feature":
        proj = pstore.require_project(args.project)
        ver_id = pstore.require_version(proj, args.version)["id"] if args.version else ""
        ms_id = pstore.require_milestone(proj, args.milestone)["id"] if args.milestone else ""
        sp_id = pstore.require_spec(proj, args.spec)["id"] if args.spec else ""
        repo_ids = _resolve_repo_ids(pstore, proj, args.repo or [])
        board_id = ""
        if args.board:
            store.load()
            board_id = store.require_board(args.board)["id"]
        feat = pstore.create_feature(
            proj,
            args.title,
            description=args.description,
            status=args.status,
            priority=args.priority,
            version_id=ver_id,
            milestone_id=ms_id,
            spec_id=sp_id,
            repo_ids=repo_ids,
            board_id=board_id,
            start_date=args.start,
            due_date=args.due,
            order=args.order,
        )
        created_card_info = None
        if args.create_card is not None:
            if not store.boards:
                store.load()
            board, stack, card = pstore.create_linked_kanban_card(
                proj, feat, store, board_ref=args.board, stack_ref=args.create_card
            )
            store.save()
            created_card_info = {**card, "boardId": board["id"], "stackId": stack["id"], "stackTitle": stack["title"]}
        pstore.save()
        if json_out:
            _print_json({**feat, "createdCard": created_card_info} if created_card_info is not None else feat)
        else:
            extra = f" | card: {created_card_info['id']}" if created_card_info else ""
            print(f"{feat['id']} | {feat['status']} | {feat['priority']} | {feat['title']}{extra}")
        return 0

    if cmd == "update-feature":
        proj = pstore.require_project(args.project)
        feat = pstore.require_feature(proj, args.feature)
        ver_id = None
        if args.version is not None:
            ver_id = "" if args.version.strip().lower() == "none" else pstore.require_version(proj, args.version)["id"]
        ms_id = None
        if args.milestone is not None:
            ms_id = "" if args.milestone.strip().lower() == "none" else pstore.require_milestone(proj, args.milestone)["id"]
        sp_id = None
        if args.spec is not None:
            sp_id = "" if args.spec.strip().lower() == "none" else pstore.require_spec(proj, args.spec)["id"]
        repo_ids = _resolve_repo_ids(pstore, proj, args.repo) if args.repo is not None else None
        board_id = None
        if args.board is not None:
            if args.board.strip().lower() == "none":
                board_id = ""
            else:
                store.load()
                board_id = store.require_board(args.board)["id"]
        pstore.update_feature(
            proj,
            feat,
            title=args.title,
            description=args.description,
            status=args.status,
            priority=args.priority,
            version_id=ver_id,
            milestone_id=ms_id,
            spec_id=sp_id,
            repo_ids=repo_ids,
            clear_repos=args.clear_repos,
            board_id=board_id,
            start_date=args.start,
            due_date=args.due,
            order=args.order,
        )
        pstore.save()
        if json_out:
            _print_json(feat)
        else:
            print(f"{feat['id']} | {feat['status']} | {feat['priority']} | {feat['title']}")
        return 0

    if cmd == "delete-feature":
        if not args.yes:
            raise KoreDeckError("Refusing to delete feature without --yes")
        proj = pstore.require_project(args.project)
        feat = pstore.require_feature(proj, args.feature)
        pstore.delete_feature(proj, feat)
        pstore.save()
        if json_out:
            _print_json({"deleted": feat["id"]})
        else:
            print(f"deleted feature {feat['id']}")
        return 0

    if cmd == "feature-to-card":
        proj = pstore.require_project(args.project)
        feat = pstore.require_feature(proj, args.feature)
        store.load()
        board, stack, card = pstore.create_linked_kanban_card(
            proj, feat, store, board_ref=args.board, stack_ref=args.stack
        )
        store.save()
        pstore.save()
        if json_out:
            _print_json({**card, "boardId": board["id"], "stackId": stack["id"], "stackTitle": stack["title"]})
        else:
            print(_format_card_line(stack, card))
        return 0

    if cmd == "link-card":
        proj = pstore.require_project(args.project)
        store.load()
        board = store.require_board(args.board)
        stack, card, _ = store.require_card(board, args.card)
        pstore_dirty = False
        if args.unlink:
            store.set_card_links(board, card, {field: "" for field in CARD_LINK_FIELDS})
            for f in proj["features"]:
                if card["id"] in f["cardIds"]:
                    f["cardIds"] = [x for x in f["cardIds"] if x != card["id"]]
                    f["updatedAt"] = now_iso_utc()
                    pstore_dirty = True
            if pstore_dirty:
                proj["updatedAt"] = now_iso_utc()
        else:
            links: dict[str, Optional[str]] = {"projectId": proj["id"]}
            if args.version is not None:
                links["versionId"] = "" if args.version.strip().lower() == "none" else pstore.require_version(proj, args.version)["id"]
            if args.milestone is not None:
                links["milestoneId"] = "" if args.milestone.strip().lower() == "none" else pstore.require_milestone(proj, args.milestone)["id"]
            if args.repo is not None:
                links["repoId"] = "" if args.repo.strip().lower() == "none" else pstore.require_repo(proj, args.repo)["id"]
            if args.feature is not None:
                old_fid = str(card.get("featureId", "")).strip()
                if args.feature.strip().lower() == "none":
                    links["featureId"] = ""
                    if old_fid:
                        old_feat = pstore.find_feature(proj, old_fid)
                        if old_feat and card["id"] in old_feat["cardIds"]:
                            old_feat["cardIds"] = [x for x in old_feat["cardIds"] if x != card["id"]]
                            old_feat["updatedAt"] = now_iso_utc()
                            proj["updatedAt"] = now_iso_utc()
                            pstore_dirty = True
                else:
                    feat = pstore.require_feature(proj, args.feature)
                    links["featureId"] = feat["id"]
                    if old_fid and old_fid != feat["id"]:
                        old_feat = pstore.find_feature(proj, old_fid)
                        if old_feat and card["id"] in old_feat["cardIds"]:
                            old_feat["cardIds"] = [x for x in old_feat["cardIds"] if x != card["id"]]
                            old_feat["updatedAt"] = now_iso_utc()
                            pstore_dirty = True
                    if card["id"] not in feat["cardIds"]:
                        feat["cardIds"].append(card["id"])
                        feat["updatedAt"] = now_iso_utc()
                        proj["updatedAt"] = now_iso_utc()
                        pstore_dirty = True
                    if not feat["boardId"]:
                        feat["boardId"] = board["id"]
                        pstore_dirty = True
            store.set_card_links(board, card, links)
        store.save()
        if pstore_dirty:
            pstore.save()
        if json_out:
            _print_json({**card, "boardId": board["id"], "stackId": stack["id"], "stackTitle": stack["title"]})
        else:
            print(_format_card_line(stack, card))
        return 0

    # --- Schedule ---
    if cmd == "schedule":
        proj = pstore.require_project(args.project)
        kstore = _load_optional_kanban(store) if args.include_cards else None
        items = pstore.build_schedule(
            proj,
            kanban_store=kstore,
            version_filter=args.version,
            include_cards=args.include_cards,
            overdue_only=args.overdue,
        )
        if json_out:
            _print_json(items)
        else:
            for it in items:
                ov = " [OVERDUE]" if it["overdue"] else ""
                ver = f" ({it['versionName']})" if it["versionName"] and it["kind"] != "version" else ""
                print(f"{it['date'] or '-':10s} | {it['kind']:9s} | {it['status']:11s} | {it['title']}{ver}{ov}")
        return 0

    raise KoreDeckError(f"Unknown project command: {cmd}")


def main(argv: Optional[list[str]] = None) -> int:
    raw_argv = list(sys.argv[1:] if argv is None else argv)
    store_arg, projects_store_arg, workspace_arg, json_out, rest = _extract_global_flags(raw_argv)

    parser = build_parser()
    try:
        args = parser.parse_args(rest)
    except SystemExit as exc:
        return int(exc.code) if isinstance(exc.code, int) else 2

    store_path = resolve_store_path(store_arg, workspace_arg)
    projects_store_path = resolve_projects_store_path(projects_store_arg, store_arg, workspace_arg)
    store = KoreDeckStore(store_path)
    pstore = ProjectStore(projects_store_path)

    try:
        cmd = args.command

        if cmd == "path":
            if json_out:
                _print_json({"path": str(store_path)})
            else:
                print(store_path)
            return 0

        if cmd == "projects-path":
            if json_out:
                _print_json({"path": str(projects_store_path)})
            else:
                print(projects_store_path)
            return 0

        if cmd == "hint":
            target_ws = workspace_arg if workspace_arg else str(Path.cwd())
            hint = detect_workspace_board_hint(target_ws)
            if json_out:
                _print_json({"workspace": normalize_workspace_path(target_ws), "hint": hint})
            elif hint:
                print(hint)
            return 0

        project_commands = {
            "projects", "project", "create-project", "update-project", "delete-project",
            "project-link-board", "project-unlink-board", "project-export",
            "repos", "add-repo", "update-repo", "remove-repo",
            "specs", "spec", "create-spec", "update-spec", "delete-spec",
            "versions", "create-version", "update-version", "delete-version",
            "milestones", "create-milestone", "update-milestone", "delete-milestone",
            "features", "create-feature", "update-feature", "delete-feature",
            "feature-to-card", "link-card", "schedule",
        }
        if cmd in project_commands:
            return _dispatch_project_command(cmd, args, pstore, store, workspace_arg, json_out)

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
