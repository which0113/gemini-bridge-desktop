"""Gemini Bridge Desktop 单元测试套件（配置 / 提示词 / 提示音 / 桌面窗口冒烟 / 双通道客户端）。"""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

from bridge_desktop import __version__
from bridge_desktop.bridge_client import BridgeClient, BridgeClientError
from bridge_desktop.config import DEFAULT_CONFIG, load_config, sanitize_config, save_config
from bridge_desktop.desktop_app import (
    DesktopApp,
    auto_approve_pending_items,
    compute_desktop_context_metrics,
    format_approval_risk,
    resolve_palette,
    summarize_tokens,
)
from bridge_desktop.memory_store import (
    build_checkpoint_injection_prompt,
    build_memories_injection_prompt,
    delete_checkpoint_record,
    delete_memory_record,
    list_checkpoints,
    list_memories,
    list_memory_projects,
    save_memory_record,
)
from bridge_desktop.prompts import (
    build_compact_prompt,
    build_memory_recall_prompt,
    build_memory_save_prompt,
    build_resume_prompt,
    mention_prefix,
)
from bridge_desktop.sound import build_chime_wav, normalize_volume


class TestConfig(unittest.TestCase):
    def test_load_save_roundtrip_and_sanitize(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            self.assertEqual(load_config(root)["connectorName"], DEFAULT_CONFIG["connectorName"])

            saved = save_config(
                {
                    "connectorName": "My Local MCP",
                    "theme": "dark",
                    "soundVolume": 150,  # 应被钳制到 100
                    "pasteDirectlyIntoGemini": False,
                    "soundEnabled": False,
                    # 旧版灵动岛字段应被自动忽略
                    "dockPosition": "top",
                    "autoHideWhenUnfocused": False,
                },
                root,
            )
            self.assertEqual(saved["connectorName"], "My Local MCP")
            self.assertEqual(saved["theme"], "dark")
            self.assertEqual(saved["soundVolume"], 100)
            self.assertFalse(saved["pasteDirectlyIntoGemini"])
            self.assertFalse(saved["soundEnabled"])
            self.assertNotIn("dockPosition", saved)
            self.assertNotIn("autoHideWhenUnfocused", saved)

            reloaded = load_config(root)
            self.assertEqual(reloaded, saved)

    def test_corrupted_json_falls_back_to_defaults(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "config.json").write_text("{broken json", encoding="utf-8")
            self.assertEqual(load_config(root), DEFAULT_CONFIG)

    def test_invalid_enum_values_ignored(self):
        cfg = sanitize_config({"theme": "neon", "soundVolume": -10, "dockPosition": "sideways"})
        self.assertEqual(cfg["theme"], "auto")
        self.assertEqual(cfg["soundVolume"], 0)
        self.assertNotIn("dockPosition", cfg)


class TestPromptsAndSound(unittest.TestCase):
    def test_prompts_contain_clean_mention_prefix(self):
        self.assertEqual(mention_prefix("@@Gemini Bridge "), "@Gemini Bridge ")
        self.assertTrue(build_compact_prompt("Gemini Bridge").startswith("@Gemini Bridge "))
        self.assertIn("CKPT-01", build_resume_prompt("Gemini Bridge", "CKPT-01"))
        self.assertIn("machine_memory_save", build_memory_save_prompt("MyBridge"))
        self.assertIn("machine_memory_recall", build_memory_recall_prompt("MyBridge"))

    def test_chime_wav_header_and_volume(self):
        self.assertEqual(normalize_volume("abc"), 80)
        self.assertEqual(normalize_volume(120), 100)
        self.assertEqual(normalize_volume(-5), 0)
        wav = build_chime_wav("high", 75)
        self.assertTrue(wav.startswith(b"RIFF"))
        self.assertIn(b"WAVE", wav[:16])
        self.assertGreater(len(wav), 2000)


class TestDesktopWindow(unittest.TestCase):
    def _make_app(self, td: str) -> DesktopApp:
        app = DesktopApp(config_dir=Path(td), enable_system_hooks=False)
        app.cfg["soundEnabled"] = False
        app.cfg["taskDoneSound"] = False
        return app

    def test_window_renders_all_pages_and_states(self):
        with tempfile.TemporaryDirectory() as td:
            app = self._make_app(td)
            try:
                app.dashboard = {
                    "service": {"state": "ready"},
                    "projects": [{"id": "demo", "isDefault": True}],
                    "policies": [{"projectId": "demo", "revision": 1, "policy": {"read": "allow", "write": "ask", "plugins": {"machine_ops": "allow", "web": "allow"}}}],
                    "activeCalls": [{"id": "c1", "action": "machine_exec", "summary": "running test"}],
                    "memoryInfo": {"enabled": True, "memoryCount": 12, "checkpointCount": 3, "memoryDir": "D:////mem", "latestCheckpointId": "CKPT-1"},
                }
                app.activities = [{"id": "a1", "seq": 1, "action": "machine_read", "status": "succeeded", "summary": "ok", "estTokens": 120}]
                app.approvals = [{
                    "id": "apr-1",
                    "action": "machine_write",
                    "impact": "high",
                    "summary": "覆写文件",
                    "targets": ["D:////demo////a.txt"],
                    "allowOptions": [{"decision": "allow_once", "label": "允许一次"}, {"decision": "allow_all", "label": "允许全部"}],
                }]
                app.selected_project_id = "demo"
                for page in ("overview", "approvals", "memory", "permissions", "settings"):
                    app.page = page
                    app._render_page()
                    app.root.update_idletasks()

                app.page = "memory"
                for tab in ("memories", "checkpoints", "projects"):
                    app._mem_tab = tab
                    app._render_page()
                    app.root.update_idletasks()

                app.page = "settings"
                app._update_info = {
                    "hasUpdate": True,
                    "latestVersion": "0.3.0",
                    "downloadUrl": "https://github.com/SDAS123F/Gemini-Bridge-Desktop/releases/download/v0.3.0/demo.zip",
                    "releaseUrl": "https://example.com/release",
                }
                app._render_page()
                app.show_toast("测试提示", "ok", 2.0)
                app.root.update_idletasks()

                # 空状态（无审批 / 无活动 / 无策略 / 报错）
                app.page = "approvals"
                app.approvals = []
                app._render_page()
                app.page = "overview"
                app.activities = []
                app.dashboard = {"service": {"state": "offline"}, "projects": [], "policies": [], "activeCalls": []}
                app.last_error = "连接失败"
                app._render_page()
                app.root.update_idletasks()
                self.assertIsNotNone(app._scroll)
            finally:
                app.shutdown()

    def test_settings_callbacks_persist_and_theme_switch(self):
        with tempfile.TemporaryDirectory() as td:
            app = self._make_app(td)
            try:
                app._set_cfg_flag("soundEnabled", False)
                self.assertFalse(load_config(Path(td))["soundEnabled"])
                app._change_theme("light")
                self.assertFalse(app.palette["dark"])
                self.assertEqual(load_config(Path(td))["theme"], "light")
                app._change_theme("dark")
                self.assertTrue(app.palette["dark"])
                app.show_toast("hello")
                app.root.update_idletasks()
            finally:
                app.shutdown()


class TestBridgeClientAndHelpers(unittest.TestCase):
    def test_inproc_mock_dispatch_client(self):
        seen: list[dict] = []

        def fake_dispatch(req, directory=None):
            seen.append(dict(req))
            op = req["op"]
            if op == "dashboard.get":
                return {"ok": True, "data": {"service": {"state": "ready"}, "projects": []}}
            if op == "approvals.decide":
                return {"ok": True, "data": {"id": req["id"], "decision": req["decision"]}}
            return {"ok": False, "error": {"code": "unsupported", "message": "bad op"}}

        client = BridgeClient(prefer_inproc=False)
        client._dispatch_fn = fake_dispatch
        self.assertEqual(client.transport_mode, "inproc")

        dash = client.get_dashboard()
        self.assertEqual(dash["service"]["state"], "ready")
        res = client.decide_approval("apr-1", "allow_once")
        self.assertEqual(res["decision"], "allow_once")

        # 测试完全自动审批批量放行（仅放行 pending 项）
        remaining, approved = auto_approve_pending_items(
            client,
            [
                {"id": "apr-2", "status": "pending", "summary": "写文件"},
                {"id": "apr-3", "status": "approved", "summary": "已处理"},
                {"id": "apr-4", "status": "pending", "summary": "跑命令"},
            ],
        )
        self.assertEqual(remaining, [])
        self.assertEqual([x["id"] for x in approved], ["apr-2", "apr-4"])

        with self.assertRaises(BridgeClientError):
            client.request("unknown.op")
        self.assertEqual(
            [x["op"] for x in seen],
            ["dashboard.get", "approvals.decide", "approvals.decide", "approvals.decide", "unknown.op"],
        )

    def test_ui_helpers(self):
        self.assertEqual(__version__, "0.2.0")
        self.assertEqual(resolve_palette("light")["dark"], False)
        self.assertEqual(resolve_palette("dark")["dark"], True)
        self.assertEqual(format_approval_risk({"action": "machine_write"})[1], "danger")
        self.assertEqual(format_approval_risk({"action": "read_file"})[1], "warn")
        self.assertEqual(summarize_tokens([{"estTokens": 1200}, {"estTokens": 300}]), "1.5K")
        self.assertEqual(summarize_tokens([{"est_tokens": 420}]), "420")
        cm = compute_desktop_context_metrics(
            [{"seq": 1, "estTokens": 50000}, {"seq": 2, "estTokens": 120000}],
            limit_tokens=256000,
            baseline_seq=0,
        )
        self.assertEqual(cm["toolCalls"], 2)
        self.assertEqual(cm["level"], "warn")
        cm_reset = compute_desktop_context_metrics(
            [{"seq": 1, "estTokens": 50000}, {"seq": 2, "estTokens": 120000}],
            limit_tokens=256000,
            baseline_seq=2,
        )
        self.assertEqual(cm_reset["toolCalls"], 0)
        self.assertEqual(cm_reset["level"], "ok")

    def test_win32_sendinput_struct_size_on_64bit(self):
        import ctypes
        from bridge_desktop.win32_dock import IS_WINDOWS, _INPUT

        if IS_WINDOWS and ctypes.sizeof(ctypes.c_void_p) == 8:
            self.assertEqual(ctypes.sizeof(_INPUT), 40, "64 位 Windows 上 INPUT 结构体必须为 40 字节，否则 SendInput 会静默失败")

    def test_memory_store_crud_checkpoints_and_injection_prompt(self):
        with tempfile.TemporaryDirectory() as td:
            mdir = Path(td) / "mem"
            cdir = Path(td) / "ckpt"
            cdir.mkdir(parents=True, exist_ok=True)

            rec1 = save_memory_record(
                mdir,
                title="UI 图标资源规范",
                content="保持 2048px 透明通道，禁止覆盖原始矢量工程。",
                kind="pin",
                project_display="DemoProject",
                tags="ui,资产",
                refs=["D:\\DemoProject\\icon.png"],
            )
            rec2 = save_memory_record(
                mdir,
                title="不要删软链目录",
                content="缓存目录存在符号链接引用，严禁整删。",
                kind="pitfall",
                project_display="DemoProject",
            )
            self.assertEqual(len(list_memories(mdir)), 2)
            self.assertEqual(len(list_memories(mdir, query="软链")), 1)
            self.assertEqual(list_memory_projects(mdir), [("DemoProject", 2)])

            prompt = build_memories_injection_prompt("Gemini Bridge", [rec1, rec2])
            self.assertTrue(prompt.startswith("@Gemini Bridge "))
            self.assertIn("UI 图标资源规范", prompt)
            self.assertIn("不要删软链目录", prompt)

            self.assertTrue(delete_memory_record(mdir, rec2.id))
            self.assertEqual(len(list_memories(mdir)), 1)

            # 检查点读取、注入与删除
            ckpt_md = cdir / "CKPT-demo.md"
            ckpt_md.write_text("# 进度\n已完成核心界面开发，下一步打包测试。", encoding="utf-8")
            (cdir / "index.json").write_text(
                json.dumps(
                    [
                        {
                            "id": "CKPT-demo",
                            "title": "界面开发阶段交接",
                            "workspace": "D:\\DemoProject",
                            "created_at": "2026-12-20 22:00:00",
                            "created_ts": 1797775200.0,
                            "chars": 24,
                            "path": str(ckpt_md),
                            "preview": "已完成核心界面开发",
                            "auto": False,
                        }
                    ],
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            ckpts = list_checkpoints(cdir)
            self.assertEqual(len(ckpts), 1)
            ck_prompt = build_checkpoint_injection_prompt("Gemini Bridge", ckpts[0])
            self.assertIn("已完成核心界面开发", ck_prompt)
            self.assertTrue(delete_checkpoint_record(cdir, "CKPT-demo"))
            self.assertEqual(list_checkpoints(cdir), [])


class TestSelfUpdaterAndDoneChime(unittest.TestCase):
    def test_version_comparison_and_url_whitelist(self):
        from bridge_desktop.self_updater import _validate_download_url, compare_versions

        self.assertGreater(compare_versions("0.1.1", "0.1.0"), 0)
        self.assertGreater(compare_versions("0.1.0-plus.1", "0.1.0"), 0)
        self.assertLess(compare_versions("0.1.0-rc1", "0.1.0"), 0)
        self.assertEqual(compare_versions("v0.1.0", "0.1.0"), 0)

        _validate_download_url("https://github.com/SDAS123F/Gemini-Bridge-Desktop/releases/download/v0.1.1/pkg.zip")
        with self.assertRaises(ValueError):
            _validate_download_url("https://github.com/evil/repo/releases/download/v1.0/pkg.zip")
        with self.assertRaises(ValueError):
            _validate_download_url("https://github.com/SDAS123F/Gemini-Bridge-Desktop/releases/download/../evil.zip")

    def test_check_update_cache_and_apply_with_rollback_safety(self):
        import zipfile
        from bridge_desktop.self_updater import apply_desktop_update, check_desktop_update

        calls = {"n": 0}

        def fake_fetcher():
            calls["n"] += 1
            return {
                "tag_name": "v0.1.2",
                "name": "Gemini Bridge Desktop v0.1.2",
                "html_url": "https://github.com/SDAS123F/Gemini-Bridge-Desktop/releases/tag/v0.1.2",
                "body": "新增实时更新提醒按钮",
                "assets": [
                    {
                        "name": "Gemini-Bridge-Desktop-v0.1.2.zip",
                        "browser_download_url": "https://github.com/SDAS123F/Gemini-Bridge-Desktop/releases/download/v0.1.2/Gemini-Bridge-Desktop-v0.1.2.zip",
                    }
                ],
            }

        with tempfile.TemporaryDirectory() as td:
            cfg_dir = Path(td) / "cfg"
            r1 = check_desktop_update(cfg_dir, force=False, current_version="0.1.0", fetcher=fake_fetcher)
            self.assertTrue(r1["hasUpdate"])
            self.assertEqual(r1["latestVersion"], "0.1.2")
            self.assertFalse(r1["cached"])
            # 第二次命中缓存不重发网络请求
            r2 = check_desktop_update(cfg_dir, force=False, current_version="0.1.0", fetcher=fake_fetcher)
            self.assertTrue(r2["cached"])
            self.assertEqual(calls["n"], 1)

            # 模拟原地安全更新（验证不触碰用户无关文件）
            inst = Path(td) / "install"
            (inst / "bridge_desktop").mkdir(parents=True)
            (inst / "bridge_desktop" / "__init__.py").write_text('__version__ = "0.1.0"\n', encoding="utf-8")
            (inst / "user_keep.txt").write_text("keep-me", encoding="utf-8")

            def fake_downloader(_url: str, dst: Path) -> None:
                with zipfile.ZipFile(dst, "w") as zf:
                    zf.writestr("Gemini-Bridge-Desktop-v0.1.2/bridge_desktop/__init__.py", '__version__ = "0.1.2"\n')
                    zf.writestr("Gemini-Bridge-Desktop-v0.1.2/README.md", "# updated\n")

            upd = apply_desktop_update(inst, r1["downloadUrl"], downloader=fake_downloader)
            self.assertTrue(upd["updated"])
            self.assertEqual(upd["version"], "0.1.2")
            self.assertIn("0.1.2", (inst / "bridge_desktop" / "__init__.py").read_text(encoding="utf-8"))
            self.assertEqual((inst / "user_keep.txt").read_text(encoding="utf-8"), "keep-me")

    def test_done_chime_wav_valid(self):
        wav = build_chime_wav("done", 75)
        self.assertTrue(wav.startswith(b"RIFF"))
        self.assertGreater(len(wav), 1000)

    def test_isolated_browser_open_and_clear_state(self):
        from bridge_desktop.browser_helper import (
            COOKIE_CLEAR_MARKER,
            COOKIE_SYNC_FILE,
            browser_profile_dir,
            clear_isolated_browser_state,
            get_isolated_browser_info,
            open_isolated_browser,
        )

        with tempfile.TemporaryDirectory() as td:
            state_dir = Path(td) / "state"
            fake_exe = Path(td) / "chrome.exe"
            fake_exe.write_bytes(b"MZ")
            launched: list[list[str]] = []

            info0 = get_isolated_browser_info(state_dir)
            self.assertFalse(info0["exists"])

            res = open_isolated_browser(state_dir, executable=fake_exe, launcher=lambda cmd: launched.append(cmd))
            self.assertTrue(res["opened"])
            self.assertEqual(len(launched), 1)
            self.assertIn(f"--user-data-dir={browser_profile_dir(state_dir)}", launched[0])
            self.assertTrue(launched[0][-1].endswith("welcome.html"))
            self.assertTrue((browser_profile_dir(state_dir) / "welcome.html").is_file())

            # 模拟已有登录态与同步 cookie，并确认清理不会影响 state_dir 下其他文件
            pdir = browser_profile_dir(state_dir)
            (pdir / "Default" / "Network").mkdir(parents=True, exist_ok=True)
            (pdir / "Default" / "Network" / "Cookies").write_bytes(b"demo-cookie")
            (pdir / COOKIE_SYNC_FILE).write_text('{"count": 3, "cookies": [1, 2, 3]}', encoding="utf-8")
            keep_other = state_dir / "control.sqlite3"
            keep_other.write_bytes(b"sqlite-keep")

            info1 = get_isolated_browser_info(state_dir)
            self.assertTrue(info1["hasLocalProfile"])
            self.assertTrue(info1["hasSyncedCookies"])

            clr = clear_isolated_browser_state(state_dir)
            self.assertTrue(clr["cleared"])
            self.assertFalse((pdir / "Default" / "Network" / "Cookies").exists())
            self.assertFalse((pdir / COOKIE_SYNC_FILE).exists())
            self.assertTrue((pdir / COOKIE_CLEAR_MARKER).is_file())
            self.assertTrue(keep_other.is_file())

    def test_import_cookies_filters_google_and_supports_json_and_netscape(self):
        from bridge_desktop.browser_helper import (
            COOKIE_SYNC_FILE,
            browser_profile_dir,
            import_cookies_to_isolated_browser,
        )

        with tempfile.TemporaryDirectory() as td:
            state_dir = Path(td) / "state"
            sample_json = json.dumps([
                {"name": "SESSDATA", "value": "abc", "domain": ".bilibili.com", "path": "/", "secure": True, "httpOnly": True},
                {"name": "SID", "value": "secret", "domain": ".google.com", "path": "/", "secure": True},
                {"name": "YSC", "value": "yt", "domain": ".youtube.com", "path": "/"},
            ])
            r1 = import_cookies_to_isolated_browser(state_dir, sample_json)
            self.assertEqual(r1["imported"], 1)
            self.assertEqual(r1["skippedGoogle"], 2)
            saved = json.loads((browser_profile_dir(state_dir) / COOKIE_SYNC_FILE).read_text(encoding="utf-8"))
            self.assertEqual([c["domain"] for c in saved["cookies"]], [".bilibili.com"])

            sample_txt = (
                "# Netscape HTTP Cookie File\n"
                ".github.com\tTRUE\t/\tTRUE\t1893456000\tlogged_in\tyes\n"
                ".accounts.google.com\tTRUE\t/\tTRUE\t1893456000\tHSID\tblocked\n"
            )
            r2 = import_cookies_to_isolated_browser(state_dir, sample_txt)
            self.assertEqual(r2["imported"], 1)
            self.assertEqual(r2["skippedGoogle"], 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
