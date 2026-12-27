"""Unit tests for the kore-deck CLI skill."""

from __future__ import annotations

import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parent.parent / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import kore_deck  # noqa: E402


def run_cli(*args: str) -> tuple[int, str, str]:
    out = io.StringIO()
    err = io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        rc = kore_deck.main(list(args))
    return rc, out.getvalue(), err.getvalue()


class TestKoreDeck(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.store_path = self.root / ".local" / "kore-deck" / "kanban.json"

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_store_resolution_and_path_cmd(self) -> None:
        rc, out, _ = run_cli("path", "--store", str(self.store_path))
        self.assertEqual(rc, 0)
        self.assertEqual(out.strip(), str(self.store_path))

        rc, out, _ = run_cli("path", "--workspace", str(self.root))
        self.assertEqual(rc, 0)
        self.assertEqual(Path(out.strip()), self.store_path)

        prev = os.environ.get("KORE_DECK_STORE")
        try:
            custom = str(self.root / "env-kanban.json")
            os.environ["KORE_DECK_STORE"] = custom
            rc, out, _ = run_cli("path")
            self.assertEqual(rc, 0)
            self.assertEqual(out.strip(), custom)
        finally:
            if prev is None:
                os.environ.pop("KORE_DECK_STORE", None)
            else:
                os.environ["KORE_DECK_STORE"] = prev

    def test_missing_file_empty_and_schema_parity(self) -> None:
        rc, out, _ = run_cli("boards", "--store", str(self.store_path), "--json")
        self.assertEqual(rc, 0)
        self.assertEqual(json.loads(out), [])

        rc, out, _ = run_cli(
            "create-board",
            "Kore App",
            "#ff5500",
            "--workspace",
            str(self.root),
            "--store",
            str(self.store_path),
            "--json",
        )
        self.assertEqual(rc, 0)
        created = json.loads(out)
        self.assertEqual(created["title"], "Kore App")
        self.assertEqual(created["color"], "ff5500")
        self.assertEqual([s["title"] for s in created["stacks"]], ["To-do", "Doing", "Done"])

        raw = json.loads(self.store_path.read_text(encoding="utf-8"))
        self.assertEqual(raw["version"], 1)
        self.assertIn("boards", raw)
        b = raw["boards"][0]
        self.assertEqual(
            set(b.keys()),
            {"id", "title", "color", "archived", "workspacePath", "createdAt", "updatedAt", "labels", "stacks"},
        )
        s = b["stacks"][0]
        self.assertEqual(set(s.keys()), {"id", "title", "order", "archived", "cards"})

        # Add a card and verify exact card JSON keys matching KanbanManager.cpp
        rc, out, _ = run_cli("add", "kore app", "-", "Ship v1", "desc", "2026-12-31", "--store", str(self.store_path), "--json")
        self.assertEqual(rc, 0)
        raw2 = json.loads(self.store_path.read_text(encoding="utf-8"))
        c = raw2["boards"][0]["stacks"][0]["cards"][0]
        self.assertEqual(
            set(c.keys()),
            {"id", "title", "description", "order", "dueDate", "done", "completedAt", "labelIds", "createdAt"},
        )

    def test_corrupt_json_never_overwritten(self) -> None:
        self.store_path.parent.mkdir(parents=True, exist_ok=True)
        bad = "{not valid json"
        self.store_path.write_text(bad, encoding="utf-8")

        rc, _, err = run_cli("boards", "--store", str(self.store_path))
        self.assertNotEqual(rc, 0)
        self.assertIn("Invalid JSON", err)
        self.assertEqual(self.store_path.read_text(encoding="utf-8"), bad)

        # Non-object root also fails without overwrite
        self.store_path.write_text("[1, 2, 3]", encoding="utf-8")
        rc, _, err = run_cli("create-board", "Nope", "--store", str(self.store_path))
        self.assertNotEqual(rc, 0)
        self.assertIn("root must be a JSON object", err)
        self.assertEqual(self.store_path.read_text(encoding="utf-8"), "[1, 2, 3]")

    def test_workspace_filtering_and_update_clear(self) -> None:
        ws_a = str(self.root / "wsA")
        ws_b = str(self.root / "wsB")
        run_cli("create-board", "Board A", "--workspace", ws_a, "--store", str(self.store_path))
        run_cli("create-board", "Board B", "--workspace", ws_b, "--store", str(self.store_path))
        run_cli("create-board", "Global Board", "--store", str(self.store_path))

        rc, out, _ = run_cli("boards", "--workspace", ws_a, "--store", str(self.store_path), "--json")
        self.assertEqual(rc, 0)
        self.assertEqual([b["title"] for b in json.loads(out)], ["Board A"])

        rc, out, _ = run_cli(
            "boards", "--workspace", ws_a, "--include-global", "--store", str(self.store_path), "--json"
        )
        self.assertEqual(rc, 0)
        self.assertEqual(sorted(b["title"] for b in json.loads(out)), ["Board A", "Global Board"])

        rc, out, _ = run_cli("boards", "--all", "--store", str(self.store_path), "--json")
        self.assertEqual(rc, 0)
        self.assertEqual(len(json.loads(out)), 3)

        # Clear workspacePath with --workspace none and archive board
        rc, _, _ = run_cli(
            "update-board", "board a", "-", "-", "1", "--workspace", "none", "--store", str(self.store_path)
        )
        self.assertEqual(rc, 0)
        rc, out, _ = run_cli("boards", "--all", "--store", str(self.store_path), "--json")
        self.assertNotIn("Board A", [b["title"] for b in json.loads(out)])

        rc, out, _ = run_cli("boards", "--all", "--archived", "--store", str(self.store_path), "--json")
        ba = [b for b in json.loads(out) if b["title"] == "Board A"][0]
        self.assertEqual(ba["workspacePath"], "")
        self.assertTrue(ba["archived"])

    def test_default_target_stack_prefers_pending_or_backlog(self) -> None:
        run_cli("create-board", "Custom", "--no-default-stacks", "--store", str(self.store_path))
        run_cli("create-stack", "Custom", "Review", "0", "--store", str(self.store_path))
        run_cli("create-stack", "Custom", "Pending", "1", "--store", str(self.store_path))

        rc, out, _ = run_cli("add", "custom", "-", "First task", "--store", str(self.store_path), "--json")
        self.assertEqual(rc, 0)
        self.assertEqual(json.loads(out)["stackTitle"], "Pending")

        # Archiving Pending makes Review the fallback
        run_cli("archive-stack", "Custom", "Pending", "--store", str(self.store_path))
        rc, out, _ = run_cli("add", "custom", "-", "Second task", "--store", str(self.store_path), "--json")
        self.assertEqual(rc, 0)
        self.assertEqual(json.loads(out)["stackTitle"], "Review")

    def test_done_independent_of_stack_and_move_reorder(self) -> None:
        run_cli("create-board", "Work", "--store", str(self.store_path))
        _, out1, _ = run_cli("add", "Work", "To-do", "One", "--store", str(self.store_path), "--json")
        _, out2, _ = run_cli("add", "Work", "To-do", "Two", "--store", str(self.store_path), "--json")
        c1 = json.loads(out1)["id"]
        c2 = json.loads(out2)["id"]

        # Mark done: stays in To-do, sets completedAt
        rc, out, _ = run_cli("done", "Work", c1, "--store", str(self.store_path), "--json")
        self.assertEqual(rc, 0)
        done_card = json.loads(out)
        self.assertTrue(done_card["done"])
        self.assertTrue(done_card["completedAt"])
        self.assertEqual(done_card["stackTitle"], "To-do")

        # Undone clears completedAt
        rc, out, _ = run_cli("undone", "Work", c1, "--store", str(self.store_path), "--json")
        self.assertEqual(rc, 0)
        self.assertFalse(json.loads(out)["done"])
        self.assertEqual(json.loads(out)["completedAt"], "")

        # Move c2 to index 0 within To-do
        rc, _, _ = run_cli("move", "Work", c2, "To-do", "0", "--store", str(self.store_path))
        self.assertEqual(rc, 0)
        _, out, _ = run_cli("cards", "Work", "To-do", "--store", str(self.store_path), "--json")
        self.assertEqual([c["id"] for c in json.loads(out)], [c2, c1])
        self.assertEqual([c["order"] for c in json.loads(out)], [0, 1])

        # Move c1 to Doing
        rc, out, _ = run_cli("move", "Work", c1, "doing", "--store", str(self.store_path), "--json")
        self.assertEqual(rc, 0)
        self.assertEqual(json.loads(out)["stackTitle"], "Doing")

        # Clear due date with 'none'
        run_cli("update", "Work", c1, "-", "new desc", "2027-01-01", "--store", str(self.store_path))
        rc, out, _ = run_cli("update", "Work", c1, "-", "-", "none", "--store", str(self.store_path), "--json")
        self.assertEqual(rc, 0)
        self.assertEqual(json.loads(out)["dueDate"], "")
        self.assertEqual(json.loads(out)["description"], "new desc")

    def test_labels_and_delete_strips_cards(self) -> None:
        run_cli("create-board", "Proj", "--store", str(self.store_path))
        _, lbl_out, _ = run_cli("create-label", "Proj", "Bug", "#e11d48", "--store", str(self.store_path), "--json")
        lbl_id = json.loads(lbl_out)["id"]
        _, card_out, _ = run_cli("add", "Proj", "To-do", "Fix crash", "--store", str(self.store_path), "--json")
        card_id = json.loads(card_out)["id"]

        rc, _, _ = run_cli("assign-label", "Proj", card_id, "bug", "--store", str(self.store_path))
        self.assertEqual(rc, 0)
        _, show_out, _ = run_cli("show", "Proj", card_id, "--store", str(self.store_path), "--json")
        self.assertEqual(json.loads(show_out)["labelIds"], [lbl_id])

        # Delete without --yes refused
        rc, _, _ = run_cli("delete-label", "Proj", lbl_id, "--store", str(self.store_path))
        self.assertNotEqual(rc, 0)

        # Delete with --yes strips from card
        rc, _, _ = run_cli("delete-label", "Proj", "bug", "--yes", "--store", str(self.store_path))
        self.assertEqual(rc, 0)
        _, show_out, _ = run_cli("show", "Proj", card_id, "--store", str(self.store_path), "--json")
        self.assertEqual(json.loads(show_out)["labelIds"], [])

    def test_delete_guards(self) -> None:
        run_cli("create-board", "Temp", "--store", str(self.store_path))
        _, card_out, _ = run_cli("add", "Temp", "-", "Task", "--store", str(self.store_path), "--json")
        cid = json.loads(card_out)["id"]

        rc, _, _ = run_cli("delete-card", "Temp", cid, "--store", str(self.store_path))
        self.assertNotEqual(rc, 0)
        rc, _, _ = run_cli("delete-card", "Temp", cid, "--yes", "--store", str(self.store_path))
        self.assertEqual(rc, 0)

        rc, _, _ = run_cli("delete-board", "Temp", "--store", str(self.store_path))
        self.assertNotEqual(rc, 0)
        rc, _, _ = run_cli("delete-board", "Temp", "--yes", "--store", str(self.store_path))
        self.assertEqual(rc, 0)

    def test_hint_parsing(self) -> None:
        cfg_dir = self.root / ".config"
        cfg_dir.mkdir(parents=True, exist_ok=True)
        (cfg_dir / ".mission-kickoff.sh").write_text(
            '# comment\nexport MK_TASK_BOARD_NAME="Kore Board"\n',
            encoding="utf-8",
        )
        rc, out, _ = run_cli("hint", "--workspace", str(self.root))
        self.assertEqual(rc, 0)
        self.assertEqual(out.strip(), "Kore Board")

        empty_ws = self.root / "empty"
        empty_ws.mkdir()
        rc, out, _ = run_cli("hint", "--workspace", str(empty_ws))
        self.assertEqual(rc, 0)
        self.assertEqual(out.strip(), "")


if __name__ == "__main__":
    unittest.main()
