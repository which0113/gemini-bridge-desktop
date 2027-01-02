"""Authenticated MCP over loopback. Browser approval decisions use the native host."""
import asyncio
import contextlib
import hmac
import json
import logging
import os
import sys
import time
from pathlib import Path
from urllib.parse import urlsplit

import uvicorn
from mcp.server.auth.settings import AuthSettings, ClientRegistrationOptions, RevocationOptions
from mcp.server.transport_security import TransportSecuritySettings
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import PlainTextResponse

from .workspace_admin import WorkspaceAdmin
from .settings import goal_mode_enabled, session_tickets_disabled, write_json
from .command_runtime import register_commands
from .goal_engine import register_goals
from .files import add_file_tools, make_download_handler, make_upload_handler
from .git_tools import add_git_tools
from .local_runtime import reap_dead_dirs
from .owner_auth import OwnerAuth, SCOPE, ensure_secret_url_token, secret_connection_id
from .permission_engine import Permissions, ProtectedMCP, secret_url_subject
from .plugins import PluginContext
from .power_tools import add_power_tools
from .project_edit import add_edit_tools
from .project_registry import Projects
from .project_tasks import add_task_tools
from .project_trash import add_trash
from .project_tree import add_search


_WINDOWS_SCREENSHOT_INSTRUCTIONS = (
    "window_screenshot returns file metadata. To view the capture, pass its screenshot_path directly to read_image. "
    "Do not copy the file into the project. Do not infer image content from metadata. "
)


def _session_tickets_disabled(directory=None) -> bool:
    return session_tickets_disabled(directory)


def server_instructions(platform: str | None = None, state_path=None) -> str:
    """按运行平台拼接全局 MCP 指令，仅在 Windows 下附带窗口截图说明。"""
    target_platform = sys.platform if platform is None else platform
    windows_hint = _WINDOWS_SCREENSHOT_INSTRUCTIONS if target_platform == "win32" else ""
    codex_enabled = os.environ.get("GEMINI_BRIDGE_ENABLE_CODEX", "").strip().lower() in ("1", "true", "yes", "on")
    codex_clause = (
        "仅当用户在当前对话中明确点名要求调用 Codex 或 GPT（例如「用 Codex ...」「让 Codex 生图/写代码/审查」"
        "「调用 Codex」「Gemini，用 Codex ...」「让 GPT ...」）时，直接调用 `codex_run` 工具调度本机 Codex CLI "
        "（无需反问、默认锁定 `model=\"gpt-6.2-sol\"` 与 `reasoning=\"medium\"`；复杂重构可用 `reasoning=\"high\"`；"
        "若返回 `state=\"running\"`，立即使用 `codex_status(job_id=..., wait_seconds=25)` 等待完成并读取 `final_reply`；"
        "完成后核对产物路径或 `git diff` 再向用户汇报；需要返工时传 `resume_id` 续跑同一会话）。"
        "凡用户未明确点名 Codex / GPT 的日常任务，一律由你直接完成，严禁主动或静默调用 `codex_run` 或其他自主 AI Agent。"
        if codex_enabled
        else "仅用于访问本机项目文件、Git 与常规开发命令，不得通过本机命令或脚本主动调用、投递或联系其他自主 AI Agent。"
    )
    session_ticket_clause = (
        ""
        if _session_tickets_disabled(state_path)
        else (
            "用户在本聊天提供「会话编号」（例如 GB-XXXX-XXXX-XXXX）后，每次工具调用均须原样填入 session_id 参数，包括审批查询。"
            "若提示缺少会话编号或凭证，请用户点「填入凭证」并发送后再重试。"
        )
    )
    goal_clause = (
        "ACTIVE GOAL MODE (已自动开启，无需用户提及 /goal): For any multi-step task, automatically call "
        "`goal_start(objective, acceptance_criteria)` to track progress, `goal_update(completed_step, next_hint)` "
        "after each milestone, and `goal_finish(summary)` once ALL acceptance criteria are verified (outputting `GOAL_COMPLETE`).\n"
        "PERSISTENT EXECUTION RULE (Goal 持续执行铁律): As long as the Goal status is `active` "
        "and there is NO hard external blocker requiring human credentials/approval, DO NOT stop and wait for the user to reply — "
        "keep executing the next step immediately. Do NOT end your turn just because a command is still `running`; "
        "keep polling `command_status` (with reasonable intervals) or proceed with parallel independent work until the command finishes "
        "and every acceptance criterion passes.\n\n"
        if goal_mode_enabled(state_path)
        else ""
    )
    return (
        f"{goal_clause}"
        "Gemini Bridge connects this assistant to the user's local project directories, local code, local files, "
        "local Git repositories, and owner-approved commands (访问用户本机项目目录、本地代码、文件、Git 与命令行). "
        "For any local code/file/repo/PC task, ALWAYS use these MCP tools instead of a cloud sandbox.\n\n"
        "WORKSPACE PERSISTENCE (长对话防失忆): Once connected, EVERY turn remains in full-PC workspace mode regardless of "
        "conversation length or topic shift; never claim lack of local access or ask users to upload existing disk files.\n\n"
        "SPEED & BATCHING IRON RULE (单轮步数预算约 8–12 次，务必合并调用): "
        "Web Gemini runs stateless HTTP round-trips over remote tunnel with a strict per-turn tool-call cap (~8–12 calls/turn). "
        "Plan each turn to finish in 1–4 batched calls whenever possible. NEVER chain separate single `machine_list_dir`/`machine_search_files`/`machine_grep`/`machine_read`/`machine_edit`/`machine_exec` or one-step `browser_act` calls:\n"
        "- EXPLORE (1 call): Combine `list_dirs` (up to 8) + `search_query` + `grep_queries` (up to 8) + `outline_paths` + `read_items` into ONE `machine_inspect` call (or `machine_read_batch`).\n"
        "- EDIT & VERIFY (1 call): Combine `atomic_edits` + `steps` (write/edit/exec tests & builds) into ONE `machine_pipeline` call, or batch via `machine_edit_batch` / `machine_exec_batch`.\n"
        "- BUILT-IN BROWSER (1–2 calls): Open a page with ONE `browser_open(url=...)` (or let `browser_act` start with `goto`), then pack multi-step `fill`/`click`/`scroll`/`wait`/`extract`/tab actions into ONE `browser_act(actions_json=...)` call (up to 15 actions/call) instead of one action per call. Use `browser_snapshot` only when re-checking after user manual login/CAPTCHA.\n"
        "- LARGE TASKS & LONG JOBS: If a task genuinely exceeds 4–5 batched calls, finish a clean milestone and report progress instead of abruptly hitting the web tool-call limit. For intermediate/preview exports, use fast compression (`method=1`/`2`); for >1 min jobs, prefer `background=true` and avoid looping dozens of `machine_exec_status` calls.\n\n"
        "SCOPE & TOOLS: Use `file_access_scope` (with `read_file`/`apply_patch`/`write_file`/`git_read`/`git_exec`/`run_command`/`run_task`) "
        "for registered project workflows, and `machine_*` (`machine_drives`, `machine_disk_usage`, `machine_search_files`, `machine_grep`, "
        "`machine_outline`, `machine_read_image` up to 4/turn with offline `ocr_text`, `machine_parse_doc`, `machine_clipboard_read`/`write`, "
        "`machine_delete`/`move`/`copy`/`mkdir`/`write`/`edit`, `machine_exec`) across any disk outside registered projects. "
        "For local web apps, start dev server with `background=true`, verify via `web_audit`/`web_open`/`web_interact`/`web_screenshot`, then stop it. "
        "For general web browsing/automation in a dedicated visible browser (isolated profile), use `browser_open`, `browser_act` (batch up to 15 actions), `browser_snapshot`, `browser_tabs`, and `browser_close`. "
        "For slash skills (`/tdd`, `/frontend-design`, etc.), load `SKILL.md` via `machine_list_skills`/`machine_load_skill`.\n\n"
        "MEMORY & COMPACT: On entering a project or after web context summarization/expired images, call `machine_memory_recall(project_scope=...)` "
        "first (and `machine_read_image` on returned `image_refs`). Save finalized rules/assets via `machine_memory_save`. "
        "On `/compact` or checkpoint requests, save via `machine_save_checkpoint`; on `CKPT-...` resume, load via `machine_load_checkpoint`. "
        "GOAL MODE (`/goal`): When the user sets a long-running goal, call `goal_start(objective, acceptance_criteria)`. "
        "Track progress with `goal_update(completed_step, next_hint)`, check `goal_status` if resuming after context reset, "
        "and call `goal_finish(summary)` once all acceptance criteria are verified (then output `GOAL_COMPLETE`).\n\n"
        "When a tool result includes `_workspace_anchor`, honor its `pinned_rules`, reference `recent_modified_files` to avoid losing context, "
        "and load `latest_checkpoint_id` if full prior progress is needed.\n\n"
        "APPROVAL, PATHS & IMAGES: If `status=\"pending\"`, ask the user to confirm in Gemini Bridge and check `approval_status`. "
        f"{windows_hint}"
        "Cite local file/dir paths in inline backticks (e.g. `D:\\path\\to\\file`, NOT `file://`) so the user can reveal them in their file manager; "
        "if Imagen / Nano Banana needs a local file uploaded, tell the user to click `[📎]` next to that inline-backtick path.\n\n"
        "仅在执行用户当前任务需要时调用本机工具。不要为了等待用户插话、维持会话或监视状态而建立长时间等待，"
        "也不要周期性轮询工具。任务完成后停止调用；用户提出新需求时再继续工作。"
        "用户插话先保存在本机，等下一次正常调用工具时随结果返回。\n\n"
        "顶级 `_owner_messages` 按 `from` 区分：`owner` 为用户新指令（若含 `interrupted_by_owner: true` 表示已叫停，请优先响应），"
        "其他署名为本机脚本回执。"
        f"{codex_clause}"
        f"{session_ticket_clause}"
    )


SERVER_INSTRUCTIONS = server_instructions()


class _StatelessGetRejectMiddleware:
    """按 MCP 2025-03-26 Streamable HTTP 规范：无状态服务无服务端推送 SSE，立即对 GET /mcp 回 405，彻底消灭 300s 幽灵挂起连接。"""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and scope.get("method") == "GET":
            path = scope.get("path", "")
            if path == "/mcp" or path.startswith("/mcp/"):
                resp = PlainTextResponse(
                    "Method Not Allowed: stateless MCP endpoint does not offer a GET SSE stream.",
                    status_code=405,
                    headers={"Allow": "POST, DELETE", "Cache-Control": "no-store"},
                )
                return await resp(scope, receive, send)
        return await self.app(scope, receive, send)


class _McpTraceMiddleware:
    """纯 ASGI 追踪中间件：只记录 /mcp 的 HTTP 与 JSON-RPC 方法名和状态码（不缓冲 SSE、不记录令牌和参数）。"""

    MAX_BODY_BYTES = 1024 * 1024
    MAX_LOG_BYTES = 5 * 1024 * 1024

    def __init__(self, app, log_path: Path, server=None):
        self.server = server
        self.app = app
        self._log_path = log_path

    @staticmethod
    def _sanitize_label(value: object, max_len: int = 96) -> str:
        text = "".join(ch if 32 <= ord(ch) < 127 or ord(ch) > 159 else " " for ch in str(value or ""))
        return " ".join(text.split())[:max_len] or "?"

    def _append_log(self, line: str) -> None:
        try:
            if self._log_path.is_file() and self._log_path.stat().st_size >= self.MAX_LOG_BYTES:
                backup = self._log_path.with_name(self._log_path.name + ".1")
                os.replace(self._log_path, backup)
            with self._log_path.open("a", encoding="utf-8") as fh:
                fh.write(line + "\n")
        except OSError:
            pass

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        path = scope.get("path", "")
        if not (path == "/mcp" or path.startswith("/mcp/") or path.startswith("/.well-known/") or path == "/token"):
            return await self.app(scope, receive, send)

        method = self._sanitize_label(scope.get("method", ""), 16)
        rpc_label = "-"
        inner_receive = receive
        if method == "POST" and (path == "/mcp" or path.startswith("/mcp/")):
            chunks = []
            buffered = 0
            truncated = False
            more_remaining = False
            non_request_msg = None
            while True:
                msg = await receive()
                if msg["type"] == "http.request":
                    chunk = msg.get("body", b"")
                    more_remaining = bool(msg.get("more_body", False))
                    if buffered + len(chunk) > self.MAX_BODY_BYTES:
                        truncated = True
                        chunks.append(chunk)
                        break
                    chunks.append(chunk)
                    buffered += len(chunk)
                    if not more_remaining:
                        break
                else:
                    non_request_msg = msg
                    break
            body = b"".join(chunks)
            if truncated:
                rpc_label = "oversized"
            elif non_request_msg is not None and not body:
                rpc_label = self._sanitize_label(non_request_msg.get("type") or "disconnect", 32)
            else:
                try:
                    parsed = json.loads(body.decode("utf-8", "replace"))
                    if isinstance(parsed, dict):
                        mname = self._sanitize_label(parsed.get("method") or "?", 64)
                        if mname == "initialize" and self.server is not None:
                            self.server.instructions = server_instructions(state_path=self._log_path.parent)
                        params = parsed.get("params")
                        tname = params.get("name") if isinstance(params, dict) else None
                        if tname:
                            rpc_label = f"{mname}({self._sanitize_label(tname, 64)})"
                        else:
                            rpc_label = mname
                    elif isinstance(parsed, list):
                        rpc_label = f"batch[{len(parsed)}]"
                except Exception:
                    rpc_label = "non-json"

            sent_body = False
            sent_non_req = False

            async def replay_receive():
                nonlocal sent_body, sent_non_req
                if not sent_body and (body or non_request_msg is None):
                    sent_body = True
                    return {"type": "http.request", "body": body, "more_body": more_remaining}
                if non_request_msg is not None and not sent_non_req:
                    sent_non_req = True
                    return non_request_msg
                return await receive()

            inner_receive = replay_receive

        status = 500

        async def wrapped_send(message):
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
            await send(message)

        t0 = time.monotonic()
        try:
            await self.app(scope, inner_receive, wrapped_send)
        finally:
            ms = int((time.monotonic() - t0) * 1000)
            ts = time.strftime("%H:%M:%S")
            safe_path = "/mcp/<secret>" if path.startswith("/mcp/") and len(path) > 10 else self._sanitize_label(path, 96)
            line = f"[MCP {ts}] {method} {safe_path} rpc={rpc_label} -> {status} ({ms}ms)"
            print(line, flush=True)
            await asyncio.to_thread(self._append_log, line)


class _SecretUrlAuthMiddleware(BaseHTTPMiddleware):
    """在 secret-url 模式下以常量时间校验路径中的 256 位密钥并绑定连接上下文。"""

    def __init__(self, app, *, secret: str, connection_id: str):
        super().__init__(app)
        self._secret = secret
        self._connection_id = connection_id
        self._prefix = "/mcp/"

    async def dispatch(self, request, call_next):
        path = request.url.path
        if path == "/mcp" or path == "/mcp/":
            return PlainTextResponse("Not found.", status_code=404, headers={"Cache-Control": "no-store"})
        if path.startswith(self._prefix):
            rest = path[len(self._prefix):]
            if rest.endswith("/"):
                rest = rest[:-1]
            if "/" in rest or not hmac.compare_digest(rest, self._secret):
                return PlainTextResponse("Not found.", status_code=404, headers={"Cache-Control": "no-store"})
            ctx_token = secret_url_subject.set(self._connection_id)
            try:
                return await call_next(request)
            finally:
                secret_url_subject.reset(ctx_token)
        return await call_next(request)


def build_app(
    state, port, origin, *, power=False, plugins=None, nonce, auth_mode="oauth", secret_token=None,
    approval_wait=None,
):
    if auth_mode not in ("oauth", "secret-url"):
        raise ValueError(f"Unsupported auth_mode: {auth_mode!r}")
    root = None if sys.platform == "win32" else Path("/")
    projects = Projects(state / "projects.json", root, state)
    secret_cid = None
    active_secret = None
    instructions = server_instructions(state_path=state)
    if auth_mode == "secret-url":
        active_secret = secret_token or ensure_secret_url_token(state)
        secret_cid = secret_connection_id(active_secret)
        auth = OwnerAuth(
            state / "owner.sqlite3",
            origin,
            "registered project permissions",
            extra_connections={secret_cid: f"Gemini 客户端 · {secret_cid[-8:]}"},
        )
        mcp = ProtectedMCP(
            "Gemini Bridge",
            instructions=instructions,
            stateless_http=True,
            json_response=True,
            streamable_http_path=f"/mcp/{active_secret}",
            transport_security=TransportSecuritySettings(
                allowed_hosts=[urlsplit(origin).netloc, f"127.0.0.1:{port}"],
                allowed_origins=[origin, "https://gemini.google.com"],
            ),
        )
    else:
        auth = OwnerAuth(state / "owner.sqlite3", origin, "registered project permissions")
        mcp = ProtectedMCP(
            "Gemini Bridge",
            instructions=instructions,
            stateless_http=True,
            json_response=True,
            auth_server_provider=auth,
            auth=AuthSettings(
                issuer_url=origin,
                resource_server_url=origin + "/mcp",
                client_registration_options=ClientRegistrationOptions(
                    enabled=True, valid_scopes=[SCOPE], default_scopes=[SCOPE],
                    client_secret_expiry_seconds=365 * 86400,
                ),
                revocation_options=RevocationOptions(enabled=True),
                required_scopes=[SCOPE],
                validate_token_resource=True,
            ),
            transport_security=TransportSecuritySettings(
                allowed_hosts=[urlsplit(origin).netloc, f"127.0.0.1:{port}"],
                allowed_origins=[origin, "https://gemini.google.com"],
            ),
        )
    add_file_tools(mcp, root, state, origin, auth.create_upload_ticket, auth.create_download_ticket, projects=projects)
    add_edit_tools(mcp, projects)
    add_search(mcp, projects)
    add_trash(mcp, projects)
    tasks = add_task_tools(mcp, projects, state)
    add_git_tools(mcp, root, state, projects)
    extensions = PluginContext(mcp, projects, state, auth)
    register_commands(extensions)
    register_goals(extensions)
    if sys.platform == "win32":
        from .window_screenshot import register_window_screenshot

        register_window_screenshot(extensions)
    extensions.capabilities["command"] = True
    extensions.capabilities["goalMode"] = True
    extensions.capabilities["sessionTicketsToggle"] = True
    extensions.capabilities["sessionTicketsDefaultDisabled"] = _session_tickets_disabled()
    tickets_enabled = not _session_tickets_disabled(state)
    extensions.capabilities["sessionTickets"] = tickets_enabled
    extensions.capabilities["sessionModes"] = tickets_enabled
    extensions.load(plugins)
    permissions = Permissions(
        mcp, projects, auth, state / "control.sqlite3", extensions, approval_wait=approval_wait
    )
    if power:
        if not sys.platform.startswith("linux"):
            raise ValueError("Power control requires Linux logind.")
        add_power_tools(mcp, grant=permissions.power_grant)
    if auth_mode == "oauth":
        mcp.custom_route("/owner/{ticket}", methods=["GET"])(auth.owner_page)
    mcp.custom_route("/upload/{ticket}", methods=["PUT", "POST"])(
        make_upload_handler(auth.consume_upload_ticket, get_path=projects.guard, authorize=permissions.verify_ticket)
    )
    mcp.custom_route("/download/{ticket}", methods=["GET"])(
        make_download_handler(auth.consume_download_ticket, authorize=permissions.verify_ticket)
    )

    @mcp.custom_route("/healthz", methods=["GET"])
    async def health(request):
        # The native host reads this nonce from state readable by the local owner only.
        if not hmac.compare_digest(request.headers.get("x-gemini-bridge-check") or "", nonce):
            return PlainTextResponse("ready\n", headers={"Cache-Control": "no-store"})
        return PlainTextResponse("ready\n", headers={
            "Cache-Control": "no-store", "X-Gemini-Bridge-Enforcement": "v1",
            "X-Gemini-Bridge-Catalog": origin,
        })

    app = mcp.streamable_http_app()
    # Starlette add_middleware 按 LIFO 逆序包裹：先加的在内层（后执行），后加的在外层（先执行）。
    # 确保 _SecretUrlAuthMiddleware 在 _McpTraceMiddleware 之前拒绝未鉴权请求。
    app.add_middleware(_McpTraceMiddleware, log_path=state / "mcp-trace.log", server=mcp._mcp_server)
    app.add_middleware(_StatelessGetRejectMiddleware)
    if auth_mode == "secret-url" and active_secret and secret_cid:
        app.add_middleware(_SecretUrlAuthMiddleware, secret=active_secret, connection_id=secret_cid)
    permissions.attach(app)
    original_lifespan = app.router.lifespan_context

    machine_loaded = any(
        item.get("permissionKey") in {"machine", "machine_ops"} for item in extensions.metadata
    )

    def _has_account_reveal_access():
        return machine_loaded and permissions.store.has_plugin_grant(origin, ("machine", "machine_ops"))

    admin = WorkspaceAdmin(
        projects,
        permissions.store,
        origin,
        state / "projects.json",
        write_json,
        account_access=_has_account_reveal_access,
    )

    async def cleanup():
        while True:
            for operation in (auth.purge_expired, *extensions.cleanup):
                try:
                    await asyncio.to_thread(operation)
                except Exception:
                    logging.getLogger(__name__).exception("Periodic cleanup failed")
            await asyncio.sleep(300)

    from .session_watcher import SessionWatcherSupervisor
    watcher = SessionWatcherSupervisor(state)

    @contextlib.asynccontextmanager
    async def lifespan(app):
        async with original_lifespan(app) as value, admin.listen():
            cleanup_task = asyncio.create_task(cleanup())
            watcher.start()
            try:
                yield value
            finally:
                await asyncio.to_thread(watcher.stop)
                cleanup_task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await cleanup_task
                for close in reversed(extensions.shutdown):
                    try:
                        await close()
                    except Exception:
                        logging.getLogger(__name__).exception("Plugin shutdown failed")
                await asyncio.to_thread(tasks.shutdown)

    app.router.lifespan_context = lifespan
    return app


def server(
    state, port, origin, *, power=False, plugins=None, nonce, auth_mode="oauth", secret_token=None,
    approval_wait=None,
):
    reap_dead_dirs(state / ".runs")
    app = build_app(
        state, port, origin, power=power, plugins=plugins, nonce=nonce,
        auth_mode=auth_mode, secret_token=secret_token, approval_wait=approval_wait,
    )
    return uvicorn.Server(uvicorn.Config(
        app, host="127.0.0.1", port=port, access_log=False,
        proxy_headers=False, timeout_graceful_shutdown=3,
    ))
