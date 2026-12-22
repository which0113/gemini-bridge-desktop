# Gemini Bridge Desktop

本地 MCP 后端、固定域名 Cloudflare 隧道，以及一个基于 **Tauri 2 + WebView2** 的 Windows 桌面伴侣程序（Apple HIG 风格界面，取代早期的灵动岛与 Tkinter 过渡版本）。

仓库不包含任何密钥；`tools/` 下的大体积二进制不入库（见「目录结构」说明）。

## 文档索引

| 文档 | 内容 |
|---|---|
| `README.md`（本文件） | 项目总览、架构、部署、构建与配置说明 |
| `docs/ui-spec.md` | 界面与交互规范（标题栏、布局、色彩、文案、控件与无障碍） |
| `docs/handover.md` | 项目交接文档（当前状态、架构、构建发布、测试与维护注意事项） |
| `src/desktop/README.md` | 桌面端开发文档（目录、命令、运行时行为、自测清单） |
| `src/backend/使用说明（先看我）.md` | 后端整合包使用说明 |

## 核心特性

- **Tauri 2 + WebView2**：Rust 核心，安装包约 1.3 MB；界面运行在系统 WebView2 中，不依赖 Python GUI 环境。
- **五页导航**：首页、审批、记忆、权限、设置；左侧导航带滑动选中指示条。
- **44px 自定义标题栏**：左侧 26px Logo 与应用名，背景与侧栏同色并随主题同步，底部带 1px 柔和分隔描边；空白区域有位移即触发非阻塞原生拖动、双击最大化，最小化/最大化/关闭按钮各自生效。
- **系统托盘常驻**：关闭窗口即最小化到托盘；左键切换窗口显隐，右键在托盘图标右上角紧贴弹出与应用风格一致的自定义菜单（iOS 连续曲率圆角、窗口宽 172px，项目为「显示主页面 / 记忆管理 / 设置 / 退出」）；新审批与关闭到托盘时弹出系统通知。
- **全局热键**：设置页可录制（默认 `Alt + Shift + G`，被占用时自动回退 `Alt + Shift + F9`，`GB_HOTKEY` 环境变量优先）；热键触发「粘贴到 Gemini」。
- **记忆管理**：搜索、记忆/快照/项目包分段切换、新建/编辑/删除、注入当前或新对话、打开记忆文件夹、自动防失忆开关（默认关闭）、压缩存档。
- **权限策略**：完全自动审批开关与按项目逐项权限（允许/询问/禁止）；所有权限写入与配置保存均经串行队列保护，避免快速切换冲突；支持乐观滑动动效。
- **软件更新**：通过 GitHub Releases API 检查更新（CSP 仅放行 `https://api.github.com`），发现新版本时打开下载页由用户手动安装。
- **安全与性能**：启用 Tauri CSP、校验 `open_external` 与 `bridge_state_dir`；`bridge_request` 与 `paste_to_gemini` 均在后台线程异步执行，不阻塞 UI 主线程。
- **单实例与几何记忆**：重复启动通过命名唤醒事件通知已有实例显示窗口（保留最大化/最小化状态）；关闭时保存窗口大小与位置并在下次启动恢复。

## 目录结构

```text
gemini-bridge-desktop/
├── README.md                       项目总览（本文件）
├── docs/
│   └── ui-spec.md                  界面与交互规范
├── src/
│   ├── desktop/                    Gemini Bridge Desktop v0.5.6（Tauri 2 + WebView2）
│   │   ├── package.json            Tauri CLI 脚本
│   │   ├── web/                    无框架前端：index.html / styles.css / app.js / tray-menu.*
│   │   ├── src-tauri/              Rust 核心：窗口、托盘、热键、剪贴板、Native Host 桥
│   │   └── README.md               桌面端开发文档
│   └── backend/                    Gemini Bridge Plus v0.1.6-plus.12 后端整合包
├── .github/workflows/
│   └── release.yml                 GitHub Actions 自动构建与 Release 发布工作流
├── config/
│   └── GeminiBridgeMCPService.xml.template  可移植模板（%BASE%；本机配置已加入 .gitignore）
├── scripts/
│   ├── install-services.bat        安装两个 Windows 服务（需管理员）
│   ├── build-installer.bat         构建发布版并生成 NSIS 安装程序
│   ├── start-app.bat               启动 / 最小化启动 / 停止 / 查看状态 / 重启
│   ├── setup-cloudflare.py         通过 Cloudflare API 配置 DNS 与 ingress
│   └── verify.bat                  检查服务、端口、公网端点
└── tools/                          运行辅助二进制（不入库）
```

`tools/` 下的 `cloudflared.exe` 与 `winsw-x64.exe` 体积超过 GitHub 建议限制，不提交到 git。需要时手动下载：

- cloudflared：<https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-windows-amd64.exe>
- WinSW：<https://github.com/winsw/winsw/releases/download/v2.12.0/WinSW-x64.exe>（重命名为 `winsw-x64.exe`）

已部署环境通常已将它们安装到 `%LOCALAPPDATA%\GeminiBridge\install\bin\cloudflared.exe` 与 `%LOCALAPPDATA%\GeminiBridge\winsw\GeminiBridgeMCPService.exe`，日常运行不依赖仓库内的 `tools/`。

## 系统架构

```text
Gemini 桌面端
   │  @Gemini Bridge（MCP 连接器）
   ▼
https://<你的域名>/mcp
   │  Cloudflare 边缘（CNAME -> <tunnel-id>.cfargotunnel.com）
   ▼
cloudflared.exe（服务：GeminiBridgeCFService）
   │  tunnel ingress：域名 -> http://localhost:47645
   ▼
gemini_bridge.cli serve（服务：GeminiBridgeMCPService）
   │  本地工具：文件、命令、记忆库、浏览器
   ▼
Gemini Bridge Desktop（src/desktop：Tauri 2 + WebView2）
   │  Rust 通过 Native Host（4 字节长度前缀 stdio JSON）调用 control.sqlite3
   ▼
五页界面 + 系统托盘 + 全局热键 + 桌面通知
```

两个 Windows 服务开机自启、失败自动重启：

| 服务 | 作用 |
|---|---|
| `GeminiBridgeCFService` | cloudflared 隧道，token 位于 `C:\ProgramData\cloudflared\token` |
| `GeminiBridgeMCPService` | Python MCP 后端，监听端口 47645（WinSW 包装） |

## 桌面端界面

常规可缩放窗口（默认 880×600，最小 760×540），左侧五页导航，右侧为可滚动卡片列表：

| 页面 | 用途 |
|---|---|
| **首页** | 连接状态、主按钮「粘贴到 Gemini」、当前项目脚注、待审批/近期工具调用/记忆三项统计、待审批预览、最近活动 |
| **审批** | 待确认本机操作卡片：风险徽标、操作与目标路径、允许一次 / 允许全部 / 拒绝 |
| **记忆** | 搜索 + 记忆 / 快照 / 项目包切换、注入当前或新对话、记忆文件夹、自动防失忆开关、更改位置、压缩存档 |
| **权限** | 完全自动审批开关（与自动放行计数、恢复默认询问策略同一区域）与按项目逐项权限；变更权限会自动关闭完全自动审批；标题仅显示「项目权限」 |
| **设置** | 通用（外观、待审批提示音、任务完成提示音、提示音量、自动粘贴到 Gemini）→ 连接（全局热键、连接器名称）→ 项目（当前项目）→ 软件（自动检查更新、版本与更新）→ 关于 |

主要交互约定（完整规范见 `docs/ui-spec.md`）：

- **标题栏**：44px 无边框自绘标题栏，左侧 26px Logo 与应用名，底部 1px 分隔描边，右侧最小化/最大化/关闭；空白区域按下有位移即触发非阻塞原生拖动（`PostMessageW(WM_NCLBUTTONDOWN, HTCAPTION)`），双击切换最大化；关闭即隐藏到托盘。
- **设置页**：
  - 「通用」位于最上方且顺序为：外观（第一行）、待审批时播放提示音、任务完成时播放提示音、提示音量、自动粘贴到 Gemini（最下方）；外观选项为「系统 / 浅色 / 深色」。
  - 「连接」为单张卡片：全局热键在上，连接器名称在下；连接器输入框宽 212px，左边缘与全局热键录制框对齐、右边缘对齐开关，内容居中、超长省略，输入停顿约 0.55 秒或失焦自动保存（Esc 还原，内联提示「已保存」）；卡片底部保留连接器说明小字。
  - 「软件」卡片顶部为自动检查更新，下方为版本信息与「发布页 / 检查更新」（发现新版本时左侧显示「打开下载页」）；发现新版本时仅状态文字变为警告色，卡片不改变底色。
  - 当前项目下拉列表宽 212px，与连接器名称输入框同宽并左右对齐，弹出菜单与触发框左右对齐，不显示勾选图标。
- **文案**：首页主按钮为「粘贴到 Gemini」，设置开关为「自动粘贴到 Gemini」；说明小字统一使用句号，不使用分号或方括号。
- **记忆弹窗**：宽度 440px、布局更紧凑；标题与正文必填（`*` 标记，空值标红并聚焦缺失项）；正文高度约 72px；主按钮文案为「保存」；「所属项目」为下拉列表，默认「全局记忆」，并自动汇总已有项目/记忆所属项目，不显示额外小字；标题输入关闭自动完成/历史记录；正文与路径框聚焦光圈右侧留出滚动条空间，内部滚动条使用圆角细条。
- **记忆列表**：卡片右侧操作顺序为注入、新对话、编辑、删除，删除为红色；底部「压缩存档」说明简洁明了，自动防失忆默认关闭。
- **首页活动**：`最近活动` 标题行右侧放置刷新按钮（不显示更新时间）；刷新时与「暂无最近活动」使用同一居中卡片尺寸与样式。
- **审批空状态**：`没有待审批的操作` 与「打开权限设置」留在卡片内，说明小字放在卡片底部脚注。
- **页面切换**：切换 tab 使用轻量透明度过渡（`0.12s`）且不显示侧栏悬浮 tooltip；`nav-thumb` 仅做 GPU `transform: translate3d(...)` 过渡；所有圆角遵循 iOS 同心曲率（`内圆角 = 外圆角 - 内边距`）。
- **托盘菜单**：右键托盘图标时菜单左下角紧贴图标右上角弹出（独立透明圆角窗口 172×203、与应用一致的语义色与 20px 连续圆角），项目为显示主页面 / 记忆管理 / 设置 / 退出；支持方向键、Esc 关闭，失焦自动隐藏。
- **音量滑块**：沿用 Apple HIG 基线样式——蓝色已填充轨道、22px 白色圆形拇指、悬停/按压缩放与统一焦点环；试听审批 / 试听完成按钮使用 1.5 行高与自适应高度，避免中文底部被裁切。
- **反馈与错误**：已移除所有顶部气泡提示（toast）；记忆读取失败等错误直接在页内状态卡显示中文原因与重试按钮。
- **无障碍**：`Ctrl+1`–`5` 切页、`Ctrl+,` 打开设置、`F5` 刷新、`Esc` 关闭对话框/清空搜索；对话框焦点陷阱与焦点归还；支持减少动态效果与增强对比度。

## 配置文件

桌面端配置位于 `%LOCALAPPDATA%\GeminiBridgeDesktop\config.json`：

| 字段 | 默认值 | 说明 |
|---|---|---|
| `connectorName` | `Gemini Bridge` | 连接器名称，决定粘贴前缀 `@<名称> `，最长 64 字符 |
| `theme` | `auto` | `auto` / `light` / `dark` |
| `soundEnabled` | `true` | 待审批时播放提示音 |
| `taskDoneSound` | `true` | 任务完成时播放提示音 |
| `soundVolume` | `80` | 提示音量（0–100） |
| `autoCheckUpdates` | `true` | 自动检查更新 |
| `hotkeyEnabled` | `true` | 是否注册全局热键 |
| `hotkey` | `Alt+Shift+G` | 全局热键组合（由设置页录制/保存） |
| `pasteDirectlyIntoGemini` | `true` | 自动粘贴到 Gemini；关闭时仅写入剪贴板 |
| `autoApproveAll` | `false` | 完全自动审批 |
| `contextLimitTokens` | `256000` | 上下文上限估算 |
| `bridgeStateDir` | 空 | 后端状态目录，空则使用 `%LOCALAPPDATA%\GeminiBridge` |
| `currentProject` | 空 | 当前项目 ID，空则使用默认项目 |
| `windowGeometry` | 空 | 上次窗口几何，格式 `WxH+X+Y`（物理像素） |

其他状态位置：

- 后端状态（记忆、检查点、审批）：`%LOCALAPPDATA%\GeminiBridge`
- 桌面端 WebView2 数据：`%LOCALAPPDATA%\com.geminibridge.desktop\EBWebView`
- 隧道 token：`C:\ProgramData\cloudflared\token`

以上目录均不在本仓库内。

## 部署与安装

### 1. 部署后端

将 `src/backend/` 解压到 `%LOCALAPPDATA%\GeminiBridge`，运行其中的 `scripts/setup-friend.ps1`（安装目录直接回车使用默认值）。脚本会创建 `install\venv` 并安装后端及 `machine`、`web` 插件。

已有 venv 时可手动安装三个本地包：

```bat
%LOCALAPPDATA%\GeminiBridge\install\venv\Scripts\python.exe -m pip install --no-build-isolation -e <backend>
```

随后执行 `gemini-bridge init` 与 `gemini-bridge install-host`。

### 2. 配置 Cloudflare 隧道

```bat
copy tools\cloudflared.exe %LOCALAPPDATA%\GeminiBridge\install\bin\cloudflared.exe
mkdir C:\ProgramData\cloudflared
copy <token文件> C:\ProgramData\cloudflared\token
```

直接用 API 配置 DNS 与 ingress（token 需具备 `Zone:DNS:Edit` 与 `Cloudflare Tunnel:Edit`）：

```bat
set CF_API_TOKEN=<token>
python scripts\setup-cloudflare.py --account ACCOUNT_ID --zone ZONE_ID --tunnel TUNNEL_ID --host gemini.example.com --port 47645
```

### 3. 安装 Windows 服务（管理员）

```bat
scripts\install-services.bat
```

脚本通过 WinSW 安装 `GeminiBridgeMCPService`，通过 `sc create` 安装 `GeminiBridgeCFService`，两者均设为自动启动。

非默认安装目录时：把 `config\GeminiBridgeMCPService.xml.template` 复制为 `<安装根目录>\winsw\GeminiBridgeMCPService.xml`，替换 `YOUR_DOMAIN`，并将 `tools\winsw-x64.exe` 重命名为 `GeminiBridgeMCPService.exe`。

### 4. 在 Gemini 中配对连接器

Gemini 桌面端：设置 → Connectors → `+ Custom`

- 名称：`Gemini Bridge`
- 地址：`https://<你的域名>/mcp`

使用后端整合包中的 `配对与修复.bat`（选项 1）完成 OAuth 配对；在输入框输入 `@Gemini Bridge` 可看到工具即表示打通。

### 5. 构建并安装桌面端

构建机依赖：Rust 工具链、Node.js 22+、MSVC Build Tools（C++ 工作负载）、Windows SDK。`scripts\build-installer.bat` 顶部预置了 `VCROOT` / `SDKROOT` / `SDKVER`，换机器时按本机路径调整。

```bat
scripts\build-installer.bat
```

脚本执行 `npm install` 与 `npx tauri build`，产物：

- 可执行文件：`src\desktop\src-tauri\target\release\gemini-bridge-desktop.exe`
- 安装包：`src\desktop\src-tauri\target\release\bundle\nsis\Gemini Bridge_0.5.6_x64-setup.exe`

NSIS 安装包按当前用户安装（无需管理员），缺少 WebView2 时自动安装运行时。也可直接运行发布版 exe 免安装使用。

开发调试命令（在 `src\desktop` 下）：

```bat
npm run dev            热重载开发
npm run build          构建发布版与安装包
npm run build:debug    仅构建 debug 可执行文件
```

### 6. 启动桌面端

```bat
scripts\start-app.bat                 启动窗口（已在运行则唤到前台）
scripts\start-app.bat start-minimized 最小化启动（仅驻留托盘）
scripts\start-app.bat status          查看运行状态
scripts\start-app.bat stop            停止进程
scripts\start-app.bat restart         重启
```

安装后可直接运行 `gemini-bridge-desktop.exe --minimized`（适合开机自启）。桌面程序只是界面伴侣，关闭它不影响 MCP 后端与隧道。

## 验证

```bat
scripts\verify.bat
```

预期：两个服务 `RUNNING`、端口 47645 `LISTENING`、`/mcp` 返回 405、OAuth 元数据返回 200。

桌面端内可在「首页」查看连接状态、后端版本与最近活动；完整前端自测项见 `src/desktop/README.md`。

## 维护约定

- 修改界面或交互时同步更新 `docs/ui-spec.md` 与相关 README，保持文档与实现一致；每次发布后同步更新 `docs/handover.md` 中的版本、提交与已知事项。
- 不提交密钥、token、`tools/` 二进制、`src-tauri/target/`、`src-tauri/gen/`、`node_modules/`（已在 `.gitignore` 忽略）。
- `src/desktop/src-tauri/capabilities/default.json` 采用最小权限原则；新增窗口 API 时只追加必要权限。
- 后端推荐 Python 3.11/3.12（Python 3.14 实测可用）；大文件依赖优先使用官方 PyPI 源。

## 注意事项

- 托盘菜单退出项为「退出」；关闭窗口仅隐藏到托盘，保存窗口大小与位置。
- 若全局热键被其他程序占用，会自动回退到 `Alt + Shift + F9`；设置页录制失败会保留原热键并给出提示。
- 自动防失忆默认关闭，开启失败会回滚状态。
- 「软件」区域的更新检查为「检查 + 打开下载页」，不会静默下载安装。
