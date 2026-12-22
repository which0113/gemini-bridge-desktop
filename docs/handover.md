# Gemini Bridge Desktop 交接文档

- 交接日期：2026-12-22
- 当前版本：v0.5.6
- 仓库：<https://github.com/which0113/gemini-bridge-desktop>
- 最新 Release：<https://github.com/which0113/gemini-bridge-desktop/releases/tag/v0.5.6>

本文档面向后续维护者，说明当前交付状态、架构入口、构建发布流程、验证方式与注意事项。界面规范见 `docs/ui-spec.md`，桌面端开发细节见 `src/desktop/README.md`，部署与配置见根目录 `README.md`。

## 1. 项目现状

Gemini Bridge Desktop 是 Gemini Bridge 本机 MCP 后端的 Windows 桌面伴侣程序，使用 Tauri 2 + WebView2 实现，当前包含：

- 五页导航：首页 / 审批 / 记忆 / 权限 / 设置。
- 44px 无边框自定义标题栏：Logo 与应用名、最小化 / 最大化（还原）/ 关闭，原生实时拖动与双击最大化。
- 系统托盘常驻：左键切换窗口显隐；右键在托盘图标位置弹出和应用风格一致的自定义菜单（显示主页面 / 记忆管理 / 设置 / 退出）。
- 全局热键（默认 `Alt + Shift + G`，被占用时回退 `Alt + Shift + F9`，`GB_HOTKEY` 可覆盖）。
- 本机记忆管理（搜索、记忆 / 快照 / 项目包、注入、新建 / 编辑 / 删除、压缩存档、自动防失忆开关）。
- 项目权限策略（允许 / 询问 / 禁止、完全自动审批联动关闭、当前项目切换 / 添加）。
- 软件更新检查（GitHub Releases API，发现新版本仅文字变色并打开下载页，不静默安装）。
- 单实例唤醒、窗口几何记忆、关闭到托盘、桌面通知。
- Apple HIG / iOS 风格视觉：10 / 14 / 20 / 28px 连续曲率圆角、语义色板、浅色 / 深色 / 系统主题。

后端配套：`GeminiBridgeMCPService`（Python MCP 后端，监听 47645）与 `GeminiBridgeCFService`（cloudflared 隧道）；桌面端只作为界面与本地 Native Host 桥，不启动或停止这两个服务。

## 2. 交付物

| 交付物 | 路径 / 地址 |
|---|---|
| NSIS 安装包（当前用户安装） | `src/desktop/src-tauri/target/release/bundle/nsis/Gemini Bridge_0.5.6_x64-setup.exe` |
| 免安装可执行文件 | `src/desktop/src-tauri/target/release/gemini-bridge-desktop.exe` |
| GitHub Actions 自动发布 | `.github/workflows/release.yml`（推送 `v*` 标签或手动触发） |
| 源码仓库 | <https://github.com/which0113/gemini-bridge-desktop>（`main`，tag `v0.5.6`） |

安装前若旧版本仍在托盘中运行，建议先从托盘菜单「退出」，再运行安装包，避免旧进程占用可执行文件。

本机运行状态目录：

- 桌面端配置：`%LOCALAPPDATA%\GeminiBridgeDesktop\config.json`
- 桌面端 WebView2 数据：`%LOCALAPPDATA%\com.geminibridge.desktop\EBWebView`
- 后端状态（记忆、审批、偏好等）：`%LOCALAPPDATA%\GeminiBridge`
- 隧道 token：`C:\ProgramData\cloudflared\token`

## 3. 架构与代码入口

```text
Gemini 桌面端
  -> Cloudflare 隧道（GeminiBridgeCFService）
  -> 本机 MCP 后端（GeminiBridgeMCPService，端口 47645）
  -> Gemini Bridge Desktop（Tauri 2 + WebView2）
       Rust 通过 Native Host 4 字节长度前缀 stdio JSON 调用后端状态
```

桌面端代码位于 `src/desktop/`：

| 文件 | 职责 |
|---|---|
| `web/index.html` | 页面骨架：标题栏、侧栏、主面板、对话框、提示条 |
| `web/tray-menu.html` / `web/tray-menu.js` | 自定义托盘菜单窗口（透明无边框，内容宽 188px，主题同步、键盘导航、Esc 关闭） |
| `web/styles.css` | 语义色板、圆角 / 连续曲率、布局、控件、动效与无障碍 |
| `web/app.js` | 状态管理、五页渲染、Tauri 调用、轮询、事件、快捷键、标题栏交互 |
| `src-tauri/src/lib.rs` | 配置读写、Native Host 桥、Win32 窗口 / 剪贴板 / 粘贴、单实例、托盘、热键、拖动命令 |
| `src-tauri/tauri.conf.json` | 主窗口（无边框 + 阴影）与托盘菜单窗口、NSIS 打包配置 |
| `src-tauri/capabilities/default.json` | 窗口最小权限集（`main` 与 `tray-menu`） |
| `src-tauri/icons/` | 应用图标（32 / 128 / 128@2x / 256 / ico） |
| `scripts/build-installer.bat` | 配置 MSVC / SDK 环境后构建发布版与 NSIS 安装包 |
| `scripts/start-app.bat` | 启动 / 最小化启动 / 停止 / 状态 / 重启 |

关键 Rust 命令与行为：

- `start_window_drag`：在窗口线程调用 `ReleaseCapture()` 与带光标坐标 `lParam` 的 `SendMessageW(WM_NCLBUTTONDOWN, HTCAPTION)`，原生实时拖动；不依赖 tao `startDragging` 的内部状态标记。
- 单实例：`Local\GeminiBridgeDesktopTauriMutex` 互斥锁 + `Local\GeminiBridgeDesktopWakeEvent` 命名事件；第二个实例只发信号并退出，由已有实例主线程通过 Tauri API 恢复窗口，仅在真正最小化时 `unminimize()`，保留最大化状态。
- `tray_menu_action`：隐藏托盘菜单并执行显示主页面 / 记忆管理 / 设置 / 退出。
- 托盘菜单窗口：`tray-menu` label，尺寸 216×203（透明内边距 14px，内部菜单 188px），以托盘图标矩形为锚点定位，失焦或 Esc 自动隐藏。

## 4. 最近版本变更摘要

### v0.5.6（commit `91d070c`）

- 新增 `.github/workflows/release.yml` 自动化构建与 GitHub Release 发布工作流（支持 `v*` 标签自动发布与手动 `workflow_dispatch` 产物上传）。
- 移除侧栏 Tab 鼠标悬浮 tooltip（保留 `aria-label`）。
- 规范化 `README.md`、`src/desktop/README.md` 与 `docs/handover.md`。

### v0.5.5（commit `1b0f2d1`）

- 将 `bridge_request` 与 `paste_to_gemini` 改为 `async fn` + `spawn_blocking`，彻底解除轮询/操作对 UI 主线程的阻塞。
- 新增 `_policyQueues` 与 `_configQueue` 串行队列，修复快速切换权限触发 revision 冲突报错与设置覆盖问题。
- 窗口标题栏改为非阻塞 `PostMessageW`，任意非零位移即拖动；补充 DWM 窗口外描边与标题栏底部分隔描边。
- 托盘菜单宽度收窄至 172px 并紧贴托盘图标右上角；统一 iOS 同心圆角曲率（`内圆角 = 外圆角 - 内边距`）。
- 移除所有顶部气泡提示；完全自动审批与恢复默认询问策略均补齐分段滑块平滑动效；修复 CSP 阻止 GitHub API 检查更新；对调「发布页」与「检查更新」按钮；首页「最近活动」移除更新时间并统一空态/加载态居中卡片尺寸。

### v0.5.4（commit `f4e889a`）

- 全项目安全审查与加固：调整 MCP 中间件顺序并限制请求体缓冲与日志轮转、启用 Tauri CSP、校验 `open_external` 与 `bridge_state_dir`、自更新流式解压上限与 SHA-256 校验、Cookie 同步限额与 Windows ACL、`command_policy` 高风险解释器与 Git 参数拦截、`machine_ops` 子树保护扩展、移除 `config/GeminiBridgeMCPService.xml` Git 跟踪等。

### v0.5.3（commit `a44642b`）

- 标题栏拖动补充光标屏幕坐标 `lParam` 并保证在窗口线程执行，修复拖动不跟手；继续保持可连续拖动。
- 托盘菜单宽度 212 → 188px，弹出位置改为以托盘图标矩形为锚点，任务栏在下方时显示在图标上方。
- tab 切换优化：设置页仅在系统状态变化时重渲染；记忆页移除重复列表渲染但仍刷新数据；分段控件滑块批量测量布局；页面过渡改为 0.18s 轻量透明度动画。

### v0.5.2（commit `162db4a`）

- 标题栏拖动改为 Rust 原生消息，绕开 tao `dragging` 标记，修复系统透明效果下只能拖动第一次。
- 单实例改用命名唤醒事件，由已有实例通过 Tauri API 恢复窗口，修复二次启动后按钮状态错乱。
- 新增自定义 iOS 风格托盘菜单窗口（语义色、20px 连续圆角、主题跟随）。
- 圆角升级为 10 / 14 / 20 / 28px 并启用 `corner-shape: squircle`。
- 首页刷新移到「最近活动」标题右侧，首页与审批页说明小字移到卡片底部脚注。
- 当前项目下拉 212px 与连接器输入框左右对齐，移除勾选图标；更新警告卡片仅文字变色。
- 新建记忆弹窗为滚动条与聚焦光圈预留右侧空间，文本框圆角细滚动条；标题关闭历史记录。
- 试听审批 / 试听完成按钮使用 1.5 行高和自适应高度（最小 32px），修复小缩放倍率下文字底部裁切。

## 5. 构建与发布流程

构建环境（本机）：

- Rust 工具链、Node.js 22+、MSVC Build Tools、Windows SDK。
- `scripts/build-installer.bat` 顶部预置：MSVC `C:\BuildTools\VC\Tools\MSVC\14.44.35207`，SDK `E:\Windows Kits\10\10.0.26100.0`；换机器时按实际路径调整。
- 批处理文件统一使用 CRLF；`build-installer.bat` 注释为纯 ASCII，避免 cmd 编码问题。

构建命令：

```bat
cd /d D:\GithubProject\gemini-bridge-desktop
scripts\build-installer.bat
```

发布前版本同步位置：

- `src/desktop/package.json`
- `src/desktop/src-tauri/Cargo.toml`（Cargo.lock 随构建更新）
- `src/desktop/src-tauri/tauri.conf.json`
- `src/desktop/web/app.js` 中 `system.version`
- `README.md`、`src/desktop/README.md`、`docs/ui-spec.md`、`docs/handover.md`

发布步骤（推荐自动化）：

1. 同步更新版本号（`package.json`、`Cargo.toml`、`tauri.conf.json`、`app.js`）与文档。
2. 提交并推送到 `main`。
3. 单独推送 `v*` 标签（如 `git tag -a v0.5.6 -m "..." && git push origin v0.5.6`）或前往 GitHub Actions 手动运行 **Release Desktop** 工作流。
4. 工作流会在 `windows-latest` 上自动构建 NSIS 安装包与 `gemini-bridge-desktop.exe`，上传为 Artifact 并在 tag 触发时自动创建 GitHub Release。

> 如未看到工作流触发，请检查 GitHub 仓库 `Settings -> Actions -> General` 是否已启用 Actions 并授予 Workflow **Read and write permissions**。

本地备用构建：`scripts\build-installer.bat`。

## 6. 测试与验证

自动化测试脚本位于工作区 `C:\Users\which\WorkBuddy\2026-12-09-23-08-13`（未纳入仓库，Playwright + mock Tauri API，使用 Edge 通道）：

- `tauri_ui_test_040.py`：主流程回归，40/40
- `ui_031_extra.py`：错误态 / 加载态 / 对话框等，23/23
- `ui_040_extra.py`：视觉与响应式等，27/27
- `ui_042_extra.py`：主题、热键、切页等，30/30
- `ui_043_extra.py`：设置卡片、自动审批联动等，20/20
- `ui_050_extra.py`：v0.5.0 标题栏 / 设置 / 记忆弹窗等，21/21
- `ui_051_extra.py`：v0.5.1 细节与交互，17/17
- `ui_052_extra.py`：v0.5.2 六项修复、圆角、弹窗滚动条、托盘菜单，21/21
- `ui_053_extra.py`：v0.5.3 单次渲染、页面过渡、tab 切换耗时，9/9

运行示例（本机 Python 3.14 环境已安装 Playwright）：

```bat
cd /d C:\Users\which\WorkBuddy\2026-12-09-23-08-13
E:\Py314\python.exe ui_053_extra.py
```

Rust 侧检查：

```bat
cd /d D:\GithubProject\gemini-bridge-desktop\src\desktop\src-tauri
cargo check
```

（Git Bash 下需先将 MSVC `link.exe` 目录置于 PATH 前面，或直接通过 `scripts\build-installer.bat` 构建。）

已验证结果：v0.5.3 界面自动化全量通过，安装包与绿色版构建成功并发布到 GitHub Release。真实窗口的视觉效果与系统级托盘 / 拖动行为已由使用者在 Windows 桌面确认；自动化测试主要覆盖前端交互与状态，Windows 原生拖动 / 托盘定位逻辑以代码审查与编译通过为准。

其他验证：

- `scripts\verify.bat`：检查两个 Windows 服务 `RUNNING`、端口 47645 `LISTENING`、`/mcp` 返回 405、OAuth 元数据返回 200。
- 后端偏好中 `autoMemoryAnchor` 默认关闭（`settings.py` 默认 `False`），本机已部署的 `%LOCALAPPDATA%\GeminiBridge\source\Gemini-Bridge-Antigravity\backend\gemini_bridge\settings.py` 与 `preferences.json` 已同步 `autoMemoryAnchor=false`。

## 7. 已知注意事项与排查

- **标题栏拖动**：仅在标题栏空白处按住并移动超过 4px 才触发；按钮区域不参与拖动。若系统开启透明效果，仍使用原生消息直接拖动，不再受 tao 状态标记影响。
- **二次打开程序**：重复启动只唤醒已有实例；如果窗口隐藏 / 最小化 / 最大化，应保留相应状态并切到前台。若发现异常，检查 `show_main`（仅在 `IsIconic` 为真时 `unminimize`）。
- **托盘菜单**：透明窗口依赖系统窗口透明合成；菜单窗口透明区域不响应任务栏点击，位置限制在图标所在显示器工作区内。右键菜单宽度 188px，与主窗口控件宽度 212px 刻意区分。
- **WebView2 初始化**：如遇窗口长时间不显示或 WebView2 初始化挂起，先结束残留进程并确认系统 WebView2 Runtime 正常；此前开发会话出现过环境性挂起，重启系统后可恢复。
- **全局热键**：被占用时自动回退 `Alt + Shift + F9`，可在设置页重新录制；录制失败保留原热键并 toast 提示。
- **自动防失忆**：默认关闭，开启失败会回滚状态。
- **软件更新**：采用「检查更新 + 打开 GitHub Release 下载页」模式，不自动下载安装。
- **配置兼容**：`%LOCALAPPDATA%\GeminiBridgeDesktop\config.json` 字段见 README「配置文件」表；窗口几何非法时会被忽略并回退默认居中。
- **文档同步**：界面 / 交互改动需同步 `docs/ui-spec.md`、`src/desktop/README.md`、根 `README.md` 与本交接文档。

## 8. 当前待办与后续建议

- 当前版本无已知未完成代码待办。
- 可选的后续方向：补充仓库内自动化测试或 CI、将工作区 Playwright 脚本整理进仓库 `tests/`、进一步补充真实 Windows 原生拖动 / 托盘定位的集成测试、根据实际使用反馈继续打磨界面细节。
