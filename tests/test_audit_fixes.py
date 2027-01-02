"""Regression tests for full-stack security and reliability audit fixes."""
from __future__ import annotations

import ctypes
import importlib.util
import io
import json
import os
import sqlite3
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = REPO_ROOT / "src" / "backend" / "source" / "backend"
PLUGINS_DIR = REPO_ROOT / "src" / "backend" / "source" / "plugins"
for _p in (
    BACKEND_DIR,
    PLUGINS_DIR / "machine",
    PLUGINS_DIR / "web",
    REPO_ROOT / "scripts",
):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

HAS_MCP = importlib.util.find_spec("mcp") is not None
HAS_SEND2TRASH = importlib.util.find_spec("send2trash") is not None


class TestUiaAndWatcher(unittest.TestCase):
    def test_input_struct_size(self) -> None:
        from gemini_bridge import gemini_uia

        expected = 40 if ctypes.sizeof(ctypes.c_void_p) == 8 else 28
        self.assertEqual(ctypes.sizeof(gemini_uia._INPUT), expected)

    def test_win32_apis_explicitly_bound(self) -> None:
        from gemini_bridge import gemini_uia

        if sys.platform != "win32":
            self.skipTest("Win32-only test")
        u32, k32 = gemini_uia.bind_win32_apis()
        self.assertIs(k32.GlobalLock.restype, ctypes.c_void_p)
        self.assertIs(k32.GlobalSize.restype, ctypes.c_size_t)
        self.assertIs(k32.OpenProcess.restype, ctypes.c_void_p)
        self.assertIs(u32.SendInput.restype, ctypes.c_uint)

    def test_gb_watcher_queries_active_tool_calls(self) -> None:
        from gemini_bridge import gb_watcher

        with tempfile.TemporaryDirectory() as tmp:
            sdir = Path(tmp)
            (sdir / "active_goal.json").write_text(
                json.dumps({"status": "active", "objective": "test", "updatedAt": 1000.0}),
                encoding="utf-8",
            )
            db = sdir / "control.sqlite3"
            conn = sqlite3.connect(str(db))
            conn.execute("CREATE TABLE active_tool_calls (id TEXT PRIMARY KEY)")
            conn.execute("CREATE TABLE activity (seq INTEGER PRIMARY KEY, created REAL)")
            conn.execute("INSERT INTO active_tool_calls VALUES ('call-1')")
            conn.execute("INSERT INTO activity VALUES (7, 1700000000.0)")
            conn.commit()
            conn.close()

            goal, active_calls, last_ts = gb_watcher.read_goal_state(sdir)
            self.assertIsNotNone(goal)
            self.assertEqual(active_calls, 1)
            self.assertAlmostEqual(last_ts, 1700000000.0)

    def test_session_watcher_stop_event_dacl(self) -> None:
        from gemini_bridge import session_watcher

        self.assertIn("0x00100000;;;AU", session_watcher._STOP_EVENT_SDDL)


class TestCommandPolicyAndGit(unittest.TestCase):
    def test_windows_pathext_and_high_risk(self) -> None:
        from gemini_bridge import command_policy

        self.assertIsNone(command_policy.windows_prefix("npm.cmd install"))
        self.assertIsNone(command_policy.windows_prefix("npx.bat foo"))
        self.assertIsNone(command_policy.windows_prefix("python.exe -c print"))
        self.assertIsNone(command_policy.windows_prefix("powershell.ps1 -NoProfile"))
        self.assertIsNone(command_policy.windows_prefix("wsl id"))
        self.assertIsNone(command_policy.windows_prefix("taskkill /F /IM a.exe"))
        self.assertEqual(command_policy.windows_prefix("pytest tests"), "pytest")

    def test_git_high_risk_allowlist(self) -> None:
        from gemini_bridge import command_policy

        self.assertEqual(command_policy.windows_prefix("git status"), "git")
        self.assertEqual(command_policy.windows_prefix("git diff --stat"), "git")
        self.assertIsNone(command_policy.windows_prefix("git -ccore.sshCommand=calc status"))
        self.assertIsNone(command_policy.windows_prefix("git -C/tmp status"))
        self.assertIsNone(command_policy.windows_prefix("git rebase -x calc"))
        self.assertIsNone(command_policy.windows_prefix("git archive --exec=calc HEAD"))

    @unittest.skipUnless(HAS_MCP, "mcp package not installed")
    def test_git_tools_commit_message_dash_not_rejected(self) -> None:
        from gemini_bridge import git_tools

        # '-m' operand starting with '-' must not be treated as a blocked option
        git_tools._validate_args(["commit", "-m", "-cleanup old files"], ())


class TestSecurityInjectionsAndLimits(unittest.TestCase):
    def test_search_engine_blocks_unc_and_control_chars(self) -> None:
        from gemini_bridge_machine import search_engine

        with self.assertRaises((PermissionError, ValueError)):
            search_engine.normalize_input_path(r"\\attacker.example\share\file.txt")
        with self.assertRaises((PermissionError, ValueError)):
            search_engine.normalize_input_path("//attacker.example/share")
        with self.assertRaises((PermissionError, ValueError)):
            search_engine.normalize_input_path("C:\\temp\x00evil")

    def test_codex_engine_rejects_smart_quotes_and_bad_ids(self) -> None:
        from gemini_bridge_machine import codex_engine

        with self.assertRaises(ValueError):
            codex_engine._ps_quote("hello\u2018world")
        with self.assertRaises(ValueError):
            codex_engine._ps_quote("line1\nline2")
        self.assertEqual(codex_engine._ps_quote("it's ok"), "'it''s ok'")
        self.assertIsNone(codex_engine._CODEX_ID_RE.match("bad;calc"))
        self.assertIsNotNone(codex_engine._CODEX_ID_RE.match("gpt-5.2-codex"))

    def test_self_updater_blocks_archive_and_requires_verified_sha256(self) -> None:
        from gemini_bridge import __plus_repo__, self_updater

        self.assertEqual(__plus_repo__, "which0113/gemini-bridge-desktop")
        with self.assertRaises(ValueError):
            self_updater._validate_download(
                "https://github.com/which0113/gemini-bridge-desktop/archive/refs/heads/main.zip"
            )
        with self.assertRaises(ValueError):
            self_updater._validate_download(
                "https://github.com/SDAS123F/Gemini-Bridge/releases/download/v1.0.0/pkg.zip"
            )
        self_updater._validate_download(
            "https://github.com/which0113/gemini-bridge-desktop/releases/download/v0.7.0/pkg.zip"
        )
        with tempfile.TemporaryDirectory() as tmp:
            sdir = Path(tmp)
            url = "https://github.com/which0113/gemini-bridge-desktop/releases/download/v0.7.0/unverified.zip"
            (sdir / "update-cache.json").write_text(
                json.dumps({"downloadUrl": url, "assetDigest": "sha256:" + "0" * 64}),
                encoding="utf-8",
            )
            def _fake_download(_u: str, dst: Path) -> None:
                dst.write_bytes(b"tampered-bytes")

            with self.assertRaises(ValueError):
                self_updater.apply_plus_update(sdir, url, downloader=_fake_download)

            # Missing sha256 digest when downloader is None must also fail closed
            (sdir / "update-cache.json").write_text(
                json.dumps({"downloadUrl": url, "assetDigest": ""}),
                encoding="utf-8",
            )
            with mock.patch.object(self_updater, "_download_bytes", side_effect=_fake_download):
                with self.assertRaises(ValueError):
                    self_updater.apply_plus_update(sdir, url)

    def test_doc_engine_zip_bomb_guard(self) -> None:
        from gemini_bridge_machine import doc_engine

        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("word/document.xml", "A" * 5000)
        buf.seek(0)
        with zipfile.ZipFile(buf, "r") as zf:
            data = doc_engine._read_zip_xml_bounded(zf, "word/document.xml", max_bytes=10000)
            self.assertEqual(len(data), 5000)
            with self.assertRaises(ValueError):
                doc_engine._read_zip_xml_bounded(zf, "word/document.xml", max_bytes=1024)

    def test_agent_browser_ssrf_blocks_internal_hosts(self) -> None:
        from gemini_bridge_web import agent_browser

        for bad in (
            "http://127.0.0.2:47645/",
            "http://0.0.0.0/",
            "http://169.254.169.254/latest/meta-data/",
            "http://[::1]:47645/",
            "http://localhost:47645/",
            "http://224.0.0.1/",
            "file:///C:/Windows/win.ini",
        ):
            with self.assertRaises(ValueError, msg=f"Expected SSRF block for {bad}"):
                agent_browser.validate_public_url(bad)
        # Custom Bridge port env must also be blocked on loopback
        with mock.patch.dict(os.environ, {"GEMINI_BRIDGE_PORT": "54321"}):
            with self.assertRaises(ValueError):
                agent_browser.validate_public_url("http://127.0.0.1:54321/mcp")
        # Local dev server preview remains allowed
        self.assertEqual(agent_browser.validate_public_url("http://127.0.0.1:3000/"), "http://127.0.0.1:3000/")


class TestCoreStateAndPermissions(unittest.TestCase):
    def test_control_store_bind_local_job_idempotent(self) -> None:
        from gemini_bridge.control_store import Store

        with tempfile.TemporaryDirectory() as tmp:
            store = Store(Path(tmp) / "control.sqlite3", note_instance="inst-1")
            store.bind_local_job("inst-1", "call-multi", "ap-1", "cid-1")
            # Second bind on same (instance, call_id) must NOT raise sqlite3.IntegrityError
            store.bind_local_job("inst-1", "call-multi", "ap-1", "cid-1")

    @unittest.skipUnless(HAS_MCP, "mcp package not installed")
    def test_project_registry_ephemeral_folders_preserve_persistence(self) -> None:
        from gemini_bridge.control_store import Store
        from gemini_bridge.project_registry import Projects
        from gemini_bridge.settings import write_json
        from gemini_bridge.workspace_admin import WorkspaceAdmin

        with tempfile.TemporaryDirectory(dir=str(REPO_ROOT)) as tmp:
            base = Path(tmp)
            state_dir = base / "state"
            bridge_dir = base / "bridge"
            p1 = base / "proj1"
            p2 = base / "proj2"
            mounted = base / "mounted_from_gemini"
            for d in (state_dir, bridge_dir, p1, p2, mounted):
                d.mkdir()
            projects_file = state_dir / "projects.json"
            projects_file.write_text(
                json.dumps({"default": "proj1", "projects": {"proj1": {"root": str(p1), "instructions": []}}}),
                encoding="utf-8",
            )
            store = Store(state_dir / "control.sqlite3", note_instance="inst-1")
            with store.tx() as db:
                db.execute(
                    "INSERT INTO catalogs(instance, data) VALUES (?, ?)",
                    ("inst-1", json.dumps({"projects": {}, "default": "proj1"})),
                )
            with mock.patch("gemini_bridge.project_registry.discover_gemini_mounted_folders", return_value=[mounted]):
                reg = Projects(projects_file, base, bridge_dir)
                self.assertIn("mounted_from_gemini", reg.config["projects"])
                for spec in reg.config["projects"].values():
                    self.assertIn("instructions", spec)
                desc = reg.describe("mounted_from_gemini")
                self.assertEqual(desc["checkout"], str(mounted.resolve()))
                admin = WorkspaceAdmin(reg, store, "inst-1", projects_file, write_json)
                added = admin.add(str(p2))
                self.assertEqual(added["id"], "proj2")
                # Disk file must contain proj2 and must NOT leak ephemeral mounted folder
                saved_disk = json.loads(projects_file.read_text(encoding="utf-8"))
                self.assertIn("proj2", saved_disk["projects"])
                self.assertNotIn("mounted_from_gemini", saved_disk["projects"])
                removed = admin.remove("proj2")
                self.assertEqual(removed["removedId"], "proj2")

    def test_goal_engine_prompt_and_pause_check(self) -> None:
        from gemini_bridge import goal_engine
        from gemini_bridge.settings import write_preferences

        with tempfile.TemporaryDirectory() as tmp:
            sdir = Path(tmp)
            write_preferences({"goalModeEnabled": True, "connectorName": "MyConnector"}, sdir)
            goal = goal_engine.start_goal(sdir, "Finish tests", criteria=["all pass"])
            self.assertEqual(goal["status"], "active")
            prompt = goal_engine.build_goal_continue_prompt(goal, "MyConnector")
            self.assertTrue(prompt.startswith("@MyConnector "))
            self.assertIn("Finish tests", prompt)
            res = goal_engine.check_and_handle_tool_limit_pause(
                sdir, "本轮工具调用次数已用完，请回复继续"
            )
            self.assertTrue(res["shouldContinue"])
            self.assertEqual(res["connectorName"], "MyConnector")
            self.assertEqual(goal_engine.get_active_goal(sdir)["turnCount"], 0)

    @unittest.skipUnless(HAS_MCP and HAS_SEND2TRASH, "mcp/send2trash not installed")
    def test_machine_plugin_imports_cleanly(self) -> None:
        from gemini_bridge_machine import ops_engine, ops_plugin, plugin

        self.assertIsNotNone(plugin.plugin)
        self.assertIsNotNone(ops_plugin.plugin)
        protected = ops_engine._critical_protected_subtrees()
        self.assertTrue(len(protected) > 0)


if __name__ == "__main__":
    unittest.main()
