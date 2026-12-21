# Gemini Bridge Desktop —— 独立项目

这是整套方案的完整副本：本地 MCP 后端、固定域名的 Cloudflare 隧道，以及一个基于 **Tauri 2 + WebView2** 的 Apple HIG 风格桌面伴侣程序（取代了早期吸附在 Gemini 窗口上的「灵动岛」和过渡期使用的 Tkinter 窗口）。

所有需要的东西都在这里，仓库中不含任何密钥。

## 目录结构

```
gemini-bridge-desktop/
├── README.md                  本文件
├── src/
│   ├── desktop/               Gemini Bridge Desktop v0.4.3（Tauri 2：Rust 核心 + 原生 WebView2 前端）
│   │   ├── package.json       Tauri CLI 脚本（npm run build）
│   │   ├── web/               前端：index.html / styles.css / app.js（无框架，调用 Tauri 注入的 window.__TAURI__）
│   │   └── src-tauri/         Rust 核心：窗口、托盘、全局热键、剪贴板、Native Host 桥、配置持久化
│   └── backend/               Gemini Bridge Plus v0.1.6-plus.12 整合包
├── config/
│   ├── GeminiBridgeMCPService.xml          当前运行配置（绝对路径，供参考）
│   └── GeminiBridgeMCPService.xml.template 可移植模板（%BASE%）
├── scripts/
│   ├── install-services.bat   安装两个 Windows 服务（需管理员）
│   ├── build-installer.bat    构建发布版并生成 NSIS 安装程序
│   ├── start-app.bat          启动 / 最小化启动 / 停止 / 查看状态 / 重启桌面程序
│   ├── setup-cloudflare.py    通过 Cloudflare API 配置 DNS 与 ingress
│   └── verify.bat             检查服务、端口、公网端点
├── tools/
│   ├── cloudflared.exe        Cloudflare 隧道客户端（单文件，不入库，见下方说明）
│   ├── winsw-x64.exe          Python 后端的 Windows 服务包装器（不入库）
│   └── cloudflared.log        运行日志示例
└── docs/
```

> **tools/ 下的两个 exe 没有提交到 git**（cloudflared.exe 53MB、winsw-x64.exe 18MB，超出 GitHub 建议体积）。需要时手动下载放到 `tools/`：
> - cloudflared.exe：<https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-windows-amd64.exe>
> - winsw-x64.exe：<https://github.com/winsw/winsw/releases/download/v2.12.0/WinSW-x64.exe>（下载后改名为 `winsw-x64.exe`）
>
> 已安装环境里这两份已经在 `%LOCALAPPDATA%\GeminiBridge\install\bin\cloudflared.exe` 和 `%LOCALAPPDATA%\GeminiBridge\winsw\GeminiBridgeMCPService.exe`，日常运行不依赖 `tools/`。

## 架构

```
Gemini 桌面端
   |  @Gemini Bridge  （MCP 连接器）
   v
https://<你的域名>/mcp
   |  Cloudflare 边缘  （CNAME -> <tunnel-id>.cfargotunnel.com）
   v
cloudflared.exe  （服务：GeminiBridgeCFService）
   |  tunnel ingress：域名 -> http://localhost:47645
   v
gemini_bridge.cli serve  （服务：GeminiBridgeMCPService）
   |  本地工具：文件、命令、记忆库、浏览器
   v
Gemini Bridge Desktop 桌面程序（src/desktop：Tauri 2 + WebView2）
   |  Rust 后端通过 Native Host（4 字节长度前缀的 stdio JSON）调用 control.sqlite3 / 后端 CLI
   v
五页导航 + 系统托盘 + 全局热键 + 桌面通知
```

两个 Windows 服务开机自启、失败自动重启：

| 服务 | 作用 |
|---|---|
| `GeminiBridgeCFService` | cloudflared 隧道，token 位于 `C:\ProgramData\cloudflared\token` |
| `GeminiBridgeMCPService` | Python MCP 后端，端口 47645（WinSW 包装） |

## 桌面程序（Tauri 2 + WebView2）

选择 Tauri 2 而不是 Electron/Tkinter 的原因：安装包只带一个几 MB 的 Rust 可执行文件，界面直接使用系统自带的 WebView2（Windows 10/11 默认已安装），可以自由做出精确的圆角、阴影、动画与完整的 Apple HIG 视觉体系，同时不依赖 Python GUI 环境。

### 界面

常规可缩放桌面窗口，左侧边栏五个页面，右侧为可滚动分组卡片：

| 页面 | 用途 |
|---|---|
| **首页** | 连接状态、醒目主操作「贴 @ 到 Gemini」、当前项目脚注、待审批/调用/记忆三项统计、待审批预览、最近工具活动 |
| **审批** | 当前全部待确认的本机操作卡片：风险徽标、操作与目标路径、允许一次 / 允许全部 / 拒绝 |
| **记忆** | 搜索 + 记忆 / 快照 / 项目包分段切换、一键注入或新对话注入、打开可视化记忆管理台、自动防失忆开关、更改记忆库位置、/compact 存档 |
| **权限** | 完全自动审批总开关（无底色，与「本次运行已自动放行 N 次 / 恢复默认询问策略」同一行）与按项目逐项权限（只读/写入/回收站/命令/推送/全机读写/内置浏览器）；开启完全自动审批后，修改任意项目权限会自动关闭它 |
| **设置** | 连接器名称（独立卡片，输入停顿或失焦后自动保存，无需保存按钮，说明小字置于卡片底部）、全局热键录制与开关（独立卡片）、当前项目（选择已登记项目或用文件夹添加）、通用开关、外观、提示音量与试听、软件更新、退出应用。iOS 设置风格：极简列表 + 分组脚注 |

交互特性：

- **关闭窗口 = 最小化到系统托盘**，程序继续后台常驻接收审批与热键；从托盘右键「退出 Gemini Bridge」或设置页「退出应用」才彻底退出。
- **全局热键录制**：默认 `Alt + Shift + G`；点击设置页的快捷键控件后直接按下组合键即可录制（Esc 取消，失败自动保留原热键），字体与普通输入一致；默认热键被占用时自动回退 `Alt + Shift + F9`；也可用 `GB_HOTKEY` 环境变量锁定。
- **当前项目**：可在设置页切换已登记项目，或选择本机文件夹添加项目；选择会持久化到 `currentProject`，并同步首页脚注与权限页默认项目。
- **自动防失忆默认关闭**：后端默认值改为 `false`，避免切换失败影响会话；开启后失败会回滚并提示。
- **系统托盘**：左键切换窗口显隐；右键菜单为「显示主页面 / 记忆管理 / 设置 / 退出」；新审批到达或关闭到托盘时弹出系统通知。
- **键盘可访问性**：`Ctrl+1`–`Ctrl+5` 切换页面、`Ctrl+,` 打开设置、`F5` 刷新、`Esc` 退出搜索/关闭对话框；对话框内焦点循环、关闭后焦点归还触发按钮；分段控件支持方向键切换；统一的键盘焦点环。
- **内联状态与友好错误**：记忆页首次加载显示「正在读取记忆…」，读取失败时在页面内给出中文原因与「重试」按钮（不暴露原始英文异常）；已有数据刷新失败时保留旧数据并显示可重试的错误条；连接建立前显示「正在连接」而不是误报未连接。
- **提示与反馈**：提示条固定在窗口顶部并相对整个软件水平居中，只保留文字与语义色；仅需要反馈的动作（刷新/重新连接、保存、注入、删除、热键录制、添加项目、失败等）才弹提示，开关/主题/音量/权限切换等自解释操作不打扰；音量滑块拇指点击时内环收缩，不缩放整个球体；说明小字统一使用句号，不使用分号或间隔点。
- **无障碍偏好**：遵循系统「减少动态效果」与「增强对比度」设置；所有常见控件都有可见焦点与可读标签。
- **外观**：默认跟随 Windows 浅色 / 深色模式，也可手动切换；原生标题栏同步应用主题；统一行高，避免中文字符底部被裁切。
- **连续曲率圆角**：采用 CSS `corner-shape: squircle` 还原 iOS 式连续曲率（旧内核自动回退为普通圆角），半径统一为 10 / 14 / 22 px；主内容面板四角与卡片一致为 14px 连续圆角。
- **自适应窗口**：窗口可从 640×480 自由缩放；窄窗口侧栏自动收为图标栏，页面卡片/表单/按钮自动换行；记忆编辑对话框限高并内部滚动、操作按钮固定可见，文本框不再可拖拽拉伸。
- **流畅动效**：左侧 tab 选中滑块 0.28s 位移、页面切换淡入、记忆页签滑块 + 列表淡入、自定义 iOS 弹出选择器、滑块已填充轨道与小球回弹；页签/策略/开关切换不整页重建，轮询不重建导航。
- **单实例**：重复启动不会出现多个窗口，而是把已有窗口唤到前台。
- **窗口尺寸**：默认以 880×600 打开（最小 760×540），窄屏自动收为图标栏，对话框限高并内部滚动；关闭时保存大小与位置，下次启动恢复（自动钳制到最小尺寸）。
- **原生标题栏**：背景色与侧栏（tab 区）一致，随浅色/深色/跟随系统同步；侧栏不再重复显示 Logo 与品牌名称，连接状态固定在侧栏底部（图标栏下仅显示状态点）。
- **软件更新**：检查更新真实调用 GitHub Releases API，发现新版本时打开下载页手动安装（不做静默安装）。
- 首次启动不弹窗打扰（窗口初始隐藏，由托盘或再次启动唤出）；支持 `--minimized` 以最小化方式启动。

### 配置文件

`%LOCALAPPDATA%\GeminiBridgeDesktop\config.json`：

| 字段 | 说明 |
|---|---|
| `connectorName` | 连接器名称，默认 `Gemini Bridge`，决定贴入内容 `@<名称> ` |
| `theme` | `system` / `light` / `dark` |
| `soundEnabled` / `soundVolume` / `taskDoneSound` | 提示音相关 |
| `hotkeyEnabled` | 是否注册全局热键 |
| `pasteDirectlyIntoGemini` | 贴 @ 时是否直接送入 Gemini 窗口 |
| `autoApproveAll` | 完全自动审批 |
| `contextLimitTokens` | 上下文上限估算 |
| `bridgeStateDir` | 后端状态目录（默认 `%LOCALAPPDATA%\GeminiBridge`） |
| `windowGeometry` | 上次窗口几何 `WxH+X+Y` |

## 从零安装

### 1. 后端

把 `src/backend/` 解压到 `%LOCALAPPDATA%\GeminiBridge`，运行其中的
`scripts/setup-friend.ps1`（提示安装目录时直接回车用默认值）。
脚本会创建 `install\venv`，并安装后端及 `machine`、`web` 两个插件。

如果已有 venv，可直接用 `pip install -e` 安装三个本地包：

```
%LOCALAPPDATA%\GeminiBridge\install\venv\Scripts\python.exe -m pip install --no-build-isolation -e <backend>
```

然后执行 `gemini-bridge init` 和 `gemini-bridge install-host`。

### 2. Cloudflare 隧道

安装隧道程序，并把 token 放到服务使用的路径：

```
copy tools\cloudflared.exe  %LOCALAPPDATA%\GeminiBridge\install\bin\cloudflared.exe
mkdir C:\ProgramData\cloudflared
copy <你的token文件>  C:\ProgramData\cloudflared\token
```

不用网页控制台、直接创建/更新 DNS 记录和 ingress 规则：

```
set CF_API_TOKEN=<具有 Zone:DNS:Edit + Cloudflare Tunnel:Edit 权限的token>
python scripts\setup-cloudflare.py --account ACCOUNT_ID --zone ZONE_ID --tunnel TUNNEL_ID --host gemini.example.com --port 47645
```

### 3. Windows 服务（管理员）

```
scripts\install-services.bat
```

该脚本用 WinSW 安装 `GeminiBridgeMCPService`（使用 `config\GeminiBridgeMCPService.xml`），
用 `sc create` 安装 `GeminiBridgeCFService`，两者都设为 Automatic。

如果装到了非默认目录，把 `config/GeminiBridgeMCPService.xml.template`
复制到 `<安装根目录>\winsw\GeminiBridgeMCPService.xml`，替换 `YOUR_DOMAIN`，
并把 `tools\winsw-x64.exe` 在该目录下改名为 `GeminiBridgeMCPService.exe`。

### 4. 在 Gemini 里配对连接器

Gemini 桌面端：设置 → Connectors → `+ Custom`

- 名称：`Gemini Bridge`
- 地址：`https://<你的域名>/mcp`

用后端整合包里的 `配对与修复.bat`（选 1）完成 OAuth 配对码。
之后在输入框输入 `@Gemini Bridge` 能看到工具即表示打通。

### 5. 构建并安装桌面程序

构建机需要：Rust 工具链、Node.js 22+、MSVC Build Tools（C++ 工作负载）与 Windows SDK。
`scripts\build-installer.bat` 顶部已写好本机的 `VCROOT` / `SDKROOT` / `SDKVER`，换机器时按需修改：

```
scripts\build-installer.bat
```

脚本会执行 `npm install` 与 `npx tauri build`，产物为：

- 可执行文件：`src\desktop\src-tauri\target\release\gemini-bridge-desktop.exe`
- 安装包：`src\desktop\src-tauri\target\release\bundle\nsis\Gemini Bridge_0.4.3_x64-setup.exe`

安装包按当前用户安装（无需管理员），自动安装 WebView2 运行时（若缺失）。也可以直接运行 `src\desktop\src-tauri\target\release\gemini-bridge-desktop.exe` 免安装使用。

开发调试：

```
cd src\desktop
npm run dev             # 热重载开发
npm run build           # 构建发布版 + 安装包
```

### 6. 启动桌面程序

```
scripts\start-app.bat               启动窗口（已在运行则唤到前台）
scripts\start-app.bat start-minimized  最小化启动（不显示窗口，仅托盘）
scripts\start-app.bat status        查看是否在运行
scripts\start-app.bat stop          强制停止
scripts\start-app.bat restart       重启
```

也可以直接运行安装后的 `gemini-bridge-desktop.exe --minimized`（适合开机自启）。
桌面程序只是界面伴侣——关掉它不影响 MCP 后端和隧道。

## 验证

```
scripts\verify.bat
```

预期结果：两个服务 RUNNING、端口 47645 LISTENING、`/mcp` 返回 405、OAuth 元数据返回 200。

桌面程序可执行文件存在与会话连通性可在程序「概览」页直接查看（连接状态、后端版本、活动记录）。

## 注意事项

- 后端推荐 Python 3.11/3.12；实际测试中 3.14 也可用。
- 对于 Pillow、pywin32 这类大文件，官方 PyPI 源比镜像更稳定。
- 不要把 API token 和隧道 token 放进本仓库。它们分别放在环境变量和
  `C:\ProgramData\cloudflared\token` 中。
- 后端状态（记忆、检查点、审批）位于 `%LOCALAPPDATA%\GeminiBridge`，桌面程序配置位于
  `%LOCALAPPDATA%\GeminiBridgeDesktop`，都不在本项目目录。
- `src-tauri/target/`、`src-tauri/gen/`、`node_modules/` 已在 `.gitignore` 中忽略，不会进入仓库。
