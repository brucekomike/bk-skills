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

    def test_projects_path_resolution(self) -> None:
        proj_path = self.root / ".local" / "kore-deck" / "projects.json"

        rc, out, _ = run_cli("projects-path", "--projects-store", str(proj_path))
        self.assertEqual(rc, 0)
        self.assertEqual(out.strip(), str(proj_path))

        # Sibling next to explicit --store
        rc, out, _ = run_cli("projects-path", "--store", str(self.root / "alt" / "kanban.json"))
        self.assertEqual(rc, 0)
        self.assertEqual(Path(out.strip()), self.root / "alt" / "projects.json")

        rc, out, _ = run_cli("projects-path", "--workspace", str(self.root))
        self.assertEqual(rc, 0)
        self.assertEqual(Path(out.strip()), proj_path)

        prev_p = os.environ.get("KORE_DECK_PROJECTS_STORE")
        prev_k = os.environ.get("KORE_DECK_STORE")
        try:
            os.environ["KORE_DECK_STORE"] = str(self.root / "env" / "kanban.json")
            os.environ.pop("KORE_DECK_PROJECTS_STORE", None)
            rc, out, _ = run_cli("projects-path")
            self.assertEqual(rc, 0)
            self.assertEqual(Path(out.strip()), self.root / "env" / "projects.json")

            custom_p = str(self.root / "explicit-projects.json")
            os.environ["KORE_DECK_PROJECTS_STORE"] = custom_p
            rc, out, _ = run_cli("projects-path")
            self.assertEqual(rc, 0)
            self.assertEqual(out.strip(), custom_p)
        finally:
            if prev_p is None:
                os.environ.pop("KORE_DECK_PROJECTS_STORE", None)
            else:
                os.environ["KORE_DECK_PROJECTS_STORE"] = prev_p
            if prev_k is None:
                os.environ.pop("KORE_DECK_STORE", None)
            else:
                os.environ["KORE_DECK_STORE"] = prev_k

    def test_projects_crud_with_board_and_schema(self) -> None:
        proj_path = self.root / ".local" / "kore-deck" / "projects.json"

        rc, out, _ = run_cli("projects", "--store", str(self.store_path), "--json")
        self.assertEqual(rc, 0)
        self.assertEqual(json.loads(out), [])

        rc, out, _ = run_cli(
            "create-project",
            "Qing Audio Suite",
            "--description",
            "Multi-repo audio tools",
            "--color",
            "#3b82f6",
            "--with-board",
            "--workspace",
            str(self.root),
            "--store",
            str(self.store_path),
            "--json",
        )
        self.assertEqual(rc, 0)
        created = json.loads(out)
        self.assertEqual(created["slug"], "qing-audio-suite")
        self.assertEqual(created["status"], "active")
        self.assertEqual(created["defaultBoardId"], created["createdBoard"]["id"])
        self.assertEqual(created["boardIds"], [created["createdBoard"]["id"]])

        raw = json.loads(proj_path.read_text(encoding="utf-8"))
        self.assertEqual(raw["version"], 1)
        p = raw["projects"][0]
        self.assertEqual(
            set(p.keys()),
            {
                "id", "slug", "name", "description", "status", "color", "archived",
                "workspacePath", "defaultBoardId", "boardIds", "repos", "specs",
                "versions", "milestones", "features", "createdAt", "updatedAt",
            },
        )

        # Case-insensitive lookup by slug and update
        rc, out, _ = run_cli(
            "update-project",
            "QING-AUDIO-SUITE",
            "--status",
            "on_hold",
            "--store",
            str(self.store_path),
            "--json",
        )
        self.assertEqual(rc, 0)
        self.assertEqual(json.loads(out)["status"], "on_hold")

        # Unlink board clears defaultBoardId
        bid = created["createdBoard"]["id"]
        rc, out, _ = run_cli(
            "project-unlink-board",
            "qing-audio-suite",
            bid,
            "--store",
            str(self.store_path),
            "--json",
        )
        self.assertEqual(rc, 0)
        unlinked = json.loads(out)
        self.assertEqual(unlinked["boardIds"], [])
        self.assertEqual(unlinked["defaultBoardId"], "")

        # Re-link board with --default
        rc, out, _ = run_cli(
            "project-link-board",
            "qing-audio-suite",
            bid,
            "--default",
            "--store",
            str(self.store_path),
            "--json",
        )
        self.assertEqual(rc, 0)
        self.assertEqual(json.loads(out)["defaultBoardId"], bid)

        # Delete guard
        rc, _, _ = run_cli("delete-project", "qing-audio-suite", "--store", str(self.store_path))
        self.assertNotEqual(rc, 0)
        rc, _, _ = run_cli("delete-project", "qing-audio-suite", "--yes", "--store", str(self.store_path))
        self.assertEqual(rc, 0)

    def test_corrupt_projects_json_never_overwritten(self) -> None:
        proj_path = self.root / ".local" / "kore-deck" / "projects.json"
        proj_path.parent.mkdir(parents=True, exist_ok=True)
        bad = "{corrupt"
        proj_path.write_text(bad, encoding="utf-8")

        rc, _, err = run_cli("projects", "--projects-store", str(proj_path))
        self.assertNotEqual(rc, 0)
        self.assertIn("Invalid JSON", err)
        self.assertEqual(proj_path.read_text(encoding="utf-8"), bad)

        proj_path.write_text('["not", "object"]', encoding="utf-8")
        rc, _, err = run_cli("create-project", "Nope", "--projects-store", str(proj_path))
        self.assertNotEqual(rc, 0)
        self.assertIn("root must be a JSON object", err)
        self.assertEqual(proj_path.read_text(encoding="utf-8"), '["not", "object"]')

    def test_repos_versions_specs_referential_cleanup(self) -> None:
        run_cli("create-project", "Qing Audio", "--slug", "qing-audio", "--store", str(self.store_path))

        _, r1_out, _ = run_cli(
            "add-repo", "qing-audio", "qq-daddy-slim", "qing-audio/qq-daddy-slim",
            "--role", "app", "--branch", "main", "--notes", "Main app",
            "--store", str(self.store_path), "--json",
        )
        r1 = json.loads(r1_out)
        self.assertEqual(set(r1.keys()), {"id", "name", "path", "role", "defaultBranch", "notes"})

        _, r2_out, _ = run_cli(
            "add-repo", "qing-audio", "audio-core", "qing-audio/audio-core",
            "--role", "lib", "--store", str(self.store_path), "--json",
        )
        r2 = json.loads(r2_out)

        # Create version with repoRefs
        rc, v_out, _ = run_cli(
            "create-version", "qing-audio", "v0.7.0",
            "--status", "in_progress",
            "--start", "2026-01-01",
            "--release", "2026-02-01",
            "--repo-ref", "qq-daddy-slim=release/0.7",
            "--repo-ref", "audio-core=v0.7.0-rc1",
            "--store", str(self.store_path), "--json",
        )
        self.assertEqual(rc, 0)
        ver = json.loads(v_out)
        self.assertEqual(set(ver.keys()), {"id", "name", "status", "startDate", "releaseDate", "summary", "repoRefs", "order", "createdAt", "updatedAt"})
        self.assertEqual(ver["repoRefs"][r1["id"]], "release/0.7")
        self.assertEqual(ver["repoRefs"][r2["id"]], "v0.7.0-rc1")

        # Create spec with --create-file
        rc, sp_out, _ = run_cli(
            "create-spec", "qing-audio", "Architecture Spec",
            "--status", "active",
            "--create-file",
            "--summary", "System layout",
            "--version", "v0.7.0",
            "--repo", "qq-daddy-slim",
            "--repo", "audio-core",
            "--store", str(self.store_path), "--json",
        )
        self.assertEqual(rc, 0)
        sp = json.loads(sp_out)
        self.assertEqual(sp["filePath"], ".local/kore-deck/specs/qing-audio/architecture-spec.md")
        disk_spec = self.root / sp["filePath"]
        self.assertTrue(disk_spec.is_file())
        self.assertIn("# Architecture Spec", disk_spec.read_text(encoding="utf-8"))

        # Update spec content and write back to file
        rc, _, _ = run_cli(
            "update-spec", "qing-audio", "architecture-spec",
            "--content", "# Architecture Spec\n\nUpdated body.\n",
            "--write-file",
            "--store", str(self.store_path),
        )
        self.assertEqual(rc, 0)
        self.assertIn("Updated body.", disk_spec.read_text(encoding="utf-8"))

        # Milestone & feature referencing version, spec, and both repos
        _, ms_out, _ = run_cli(
            "create-milestone", "qing-audio", "M1",
            "--version", "v0.7.0", "--due", "2026-01-15",
            "--store", str(self.store_path), "--json",
        )
        ms = json.loads(ms_out)
        _, ft_out, _ = run_cli(
            "create-feature", "qing-audio", "Stem Export",
            "--version", "v0.7.0", "--milestone", "M1", "--spec", "Architecture Spec",
            "--repo", "qq-daddy-slim", "--repo", "audio-core",
            "--store", str(self.store_path), "--json",
        )
        ft = json.loads(ft_out)

        # Remove r1 -> stripped from spec.repoIds, feature.repoIds, version.repoRefs
        rc, _, _ = run_cli("remove-repo", "qing-audio", r1["id"], "--yes", "--store", str(self.store_path))
        self.assertEqual(rc, 0)
        _, p_out, _ = run_cli("project", "qing-audio", "--store", str(self.store_path), "--json")
        proj = json.loads(p_out)
        self.assertEqual(proj["specs"][0]["repoIds"], [r2["id"]])
        self.assertEqual(proj["features"][0]["repoIds"], [r2["id"]])
        self.assertEqual(list(proj["versions"][0]["repoRefs"].keys()), [r2["id"]])

        # Delete spec -> clears specId on feature
        rc, _, _ = run_cli("delete-spec", "qing-audio", sp["id"], "--yes", "--store", str(self.store_path))
        self.assertEqual(rc, 0)
        _, ft_list, _ = run_cli("features", "qing-audio", "--store", str(self.store_path), "--json")
        self.assertEqual(json.loads(ft_list)[0]["specId"], "")

        # Delete milestone -> clears milestoneId on feature
        rc, _, _ = run_cli("delete-milestone", "qing-audio", ms["id"], "--yes", "--store", str(self.store_path))
        self.assertEqual(rc, 0)
        _, ft_list, _ = run_cli("features", "qing-audio", "--store", str(self.store_path), "--json")
        self.assertEqual(json.loads(ft_list)[0]["milestoneId"], "")

        # Delete version -> clears versionId on feature
        rc, _, _ = run_cli("delete-version", "qing-audio", ver["id"], "--yes", "--store", str(self.store_path))
        self.assertEqual(rc, 0)
        _, ft_list, _ = run_cli("features", "qing-audio", "--store", str(self.store_path), "--json")
        self.assertEqual(json.loads(ft_list)[0]["versionId"], "")
        self.assertEqual(json.loads(ft_list)[0]["id"], ft["id"])

    def test_feature_to_card_link_card_and_exact_kanban_keys(self) -> None:
        _, cp_out, _ = run_cli(
            "create-project", "Kore Suite", "--with-board", "--store", str(self.store_path), "--json"
        )
        proj = json.loads(cp_out)
        bid = proj["defaultBoardId"]
        _, repo_out, _ = run_cli(
            "add-repo", "kore-suite", "kore", "kore", "--store", str(self.store_path), "--json"
        )
        repo_id = json.loads(repo_out)["id"]
        _, ver_out, _ = run_cli(
            "create-version", "kore-suite", "v1.0", "--release", "2027-06-01",
            "--store", str(self.store_path), "--json",
        )
        ver_id = json.loads(ver_out)["id"]
        _, ms_out, _ = run_cli(
            "create-milestone", "kore-suite", "Alpha", "--version", "v1.0", "--due", "2027-03-01",
            "--store", str(self.store_path), "--json",
        )
        ms_id = json.loads(ms_out)["id"]

        # Unlinked card must keep exact original 9 keys
        rc, unlinked_out, _ = run_cli(
            "add", bid, "-", "Legacy Card", "--store", str(self.store_path), "--json"
        )
        self.assertEqual(rc, 0)
        unlinked_id = json.loads(unlinked_out)["id"]

        # Feature with --create-card Doing
        rc, f_out, _ = run_cli(
            "create-feature", "kore-suite", "Project Hub",
            "--priority", "high",
            "--version", "v1.0",
            "--milestone", "Alpha",
            "--repo", "kore",
            "--due", "2027-02-15",
            "--create-card", "Doing",
            "--store", str(self.store_path), "--json",
        )
        self.assertEqual(rc, 0)
        feat = json.loads(f_out)
        self.assertEqual(feat["createdCard"]["stackTitle"], "Doing")
        self.assertEqual(feat["cardIds"], [feat["createdCard"]["id"]])

        # Existing feature -> feature-to-card
        _, f2_out, _ = run_cli(
            "create-feature", "kore-suite", "CLI Parity",
            "--version", "v1.0",
            "--store", str(self.store_path), "--json",
        )
        f2 = json.loads(f2_out)
        rc, f2c_out, _ = run_cli(
            "feature-to-card", "kore-suite", f2["id"], "--stack", "To-do",
            "--store", str(self.store_path), "--json",
        )
        self.assertEqual(rc, 0)
        f2c = json.loads(f2c_out)
        # repoId omitted when feature has no repo, milestoneId omitted when empty
        self.assertNotIn("repoId", f2c)
        self.assertNotIn("milestoneId", f2c)
        self.assertEqual(f2c["projectId"], proj["id"])
        self.assertEqual(f2c["versionId"], ver_id)
        self.assertEqual(f2c["featureId"], f2["id"])

        # Verify raw kanban.json key sets
        kraw = json.loads(self.store_path.read_text(encoding="utf-8"))
        cards_by_id = {
            c["id"]: c
            for s in kraw["boards"][0]["stacks"]
            for c in s["cards"]
        }
        base_9 = {"id", "title", "description", "order", "dueDate", "done", "completedAt", "labelIds", "createdAt"}
        self.assertEqual(set(cards_by_id[unlinked_id].keys()), base_9)
        self.assertEqual(
            set(cards_by_id[feat["createdCard"]["id"]].keys()),
            base_9 | {"projectId", "versionId", "milestoneId", "featureId", "repoId"},
        )
        self.assertEqual(
            set(cards_by_id[f2c["id"]].keys()),
            base_9 | {"projectId", "versionId", "featureId"},
        )

        # Link legacy card to project + milestone, then unlink restores exact 9 keys
        rc, _, _ = run_cli(
            "link-card", "kore-suite", bid, unlinked_id,
            "--milestone", "Alpha", "--repo", "kore",
            "--store", str(self.store_path),
        )
        self.assertEqual(rc, 0)
        kraw2 = json.loads(self.store_path.read_text(encoding="utf-8"))
        c_linked = {c["id"]: c for s in kraw2["boards"][0]["stacks"] for c in s["cards"]}[unlinked_id]
        self.assertEqual(set(c_linked.keys()), base_9 | {"projectId", "milestoneId", "repoId"})
        self.assertEqual(c_linked["milestoneId"], ms_id)
        self.assertEqual(c_linked["repoId"], repo_id)

        rc, _, _ = run_cli(
            "link-card", "kore-suite", bid, unlinked_id, "--unlink",
            "--store", str(self.store_path),
        )
        self.assertEqual(rc, 0)
        kraw3 = json.loads(self.store_path.read_text(encoding="utf-8"))
        c_unlinked = {c["id"]: c for s in kraw3["boards"][0]["stacks"] for c in s["cards"]}[unlinked_id]
        self.assertEqual(set(c_unlinked.keys()), base_9)

    def test_schedule_overdue_and_project_export(self) -> None:
        _, cp_out, _ = run_cli(
            "create-project", "Roadmapped", "--with-board", "--store", str(self.store_path), "--json"
        )
        proj = json.loads(cp_out)
        bid = proj["defaultBoardId"]
        run_cli("add-repo", "roadmapped", "core", "core", "--role", "lib", "--store", str(self.store_path))
        run_cli(
            "create-version", "roadmapped", "v0.1", "--release", "2020-01-10",
            "--repo-ref", "core=tag-0.1", "--store", str(self.store_path),
        )
        run_cli(
            "create-version", "roadmapped", "v0.2", "--release", "2099-05-01",
            "--store", str(self.store_path),
        )
        run_cli(
            "create-milestone", "roadmapped", "Past Milestone", "--version", "v0.1", "--due", "2020-01-05",
            "--store", str(self.store_path),
        )
        run_cli(
            "create-feature", "roadmapped", "Future Feature", "--version", "v0.2", "--due", "2099-04-01",
            "--create-card", "To-do", "--store", str(self.store_path),
        )
        run_cli(
            "create-feature", "roadmapped", "Done Past Feature", "--version", "v0.1",
            "--status", "done", "--due", "2020-01-02", "--store", str(self.store_path),
        )

        # Schedule sorted chronologically with cards
        rc, sch_out, _ = run_cli(
            "schedule", "roadmapped", "--include-cards", "--store", str(self.store_path), "--json"
        )
        self.assertEqual(rc, 0)
        items = json.loads(sch_out)
        dates = [it["date"] for it in items]
        self.assertEqual(dates, sorted(dates))
        self.assertTrue(any(it["kind"] == "card" for it in items))

        # Overdue excludes done feature
        rc, ov_out, _ = run_cli(
            "schedule", "roadmapped", "--overdue", "--store", str(self.store_path), "--json"
        )
        self.assertEqual(rc, 0)
        ov_titles = [it["title"] for it in json.loads(ov_out)]
        self.assertIn("Past Milestone", ov_titles)
        self.assertIn("v0.1", ov_titles)
        self.assertNotIn("Done Past Feature", ov_titles)
        self.assertNotIn("Future Feature", ov_titles)

        # Version filter
        rc, vf_out, _ = run_cli(
            "schedule", "roadmapped", "--version", "v0.2", "--store", str(self.store_path), "--json"
        )
        self.assertEqual(rc, 0)
        self.assertTrue(all(it["versionName"] == "v0.2" for it in json.loads(vf_out)))

        # Markdown export to file
        out_md = self.root / "export.md"
        rc, _, _ = run_cli(
            "project-export", "roadmapped", "--include-cards", "--output", str(out_md),
            "--store", str(self.store_path),
        )
        self.assertEqual(rc, 0)
        md = out_md.read_text(encoding="utf-8")
        self.assertIn("# Roadmapped", md)
        self.assertIn("## Repositories", md)
        self.assertIn("## Versions", md)
        self.assertIn("`core@tag-0.1`", md)
        self.assertIn("## Milestones", md)
        self.assertIn("## Features", md)
        self.assertIn("## Schedule", md)
        self.assertIn("OVERDUE", md)
        self.assertIn(bid, md)


if __name__ == "__main__":
    unittest.main()
