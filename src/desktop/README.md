# Gemini Bridge Desktop（Tauri 2 + WebView2）

Apple HIG 风格的 Windows 桌面伴侣：五页导航（首页 / 审批 / 记忆 / 权限 / 设置）、44px 自定义标题栏、系统托盘、可配置全局热键、桌面通知。

Rust 核心通过 Native Host 协议（4 字节长度前缀 stdio JSON）与 `GeminiBridgeMCPService` 后端通信；前端为无框架的原生 HTML/CSS/JS，运行在系统 WebView2 中。界面与交互规范见 [`../../docs/ui-spec.md`](../../docs/ui-spec.md)。

## 技术栈

| 层 | 实现 |
|---|---|
| 桌面外壳 | Tauri 2（`tauri` 2.13、`tauri-build` 2） |
| 插件 | `global-shortcut`、`notification`、`dialog`、Tauri 内置托盘与窗口 API |
| 核心逻辑 | Rust（`src-tauri/src/lib.rs`）：Native Host 桥、Win32 窗口探测/剪贴板/粘贴、单实例、托盘、配置 |
| 前端 | 原生 HTML/CSS/JS（`web/`，无打包器、无框架），通过 `window.__TAURI__` 调用命令 |
| 安装包 | NSIS（当前用户安装，检测并安装 WebView2 运行时） |

## 目录结构

```text
desktop/
├── package.json                Tauri CLI 脚本与版本
├── package-lock.json
├── .gitignore
├── LICENSE
├── README.md                   本文件
├── web/
│   ├── index.html              页面骨架（自定义标题栏、侧栏、主面板、对话框、提示条）
│   ├── tray-menu.html          自定义托盘菜单窗口（透明无边框、窗口 216×214px）
│   ├── tray-menu.js            托盘菜单主题跟随、键盘导航与 tray_menu_action 调用
│   ├── styles.css              Apple HIG 语义色板（浅/深/自动）、布局、控件、动效与无障碍样式
│   └── app.js                  状态管理、Tauri 调用、五页渲染、轮询、事件与快捷键
└── src-tauri/
    ├── Cargo.toml
    ├── Cargo.lock
    ├── build.rs
    ├── tauri.conf.json         窗口（无边框+阴影）、bundle（NSIS）、图标
    ├── capabilities/
    │   ├── default.json        主窗口最小权限集合（5 项窗口权限）
    │   └── tray.json           托盘菜单窗口最小权限集合（仅 core:default）
    ├── icons/                  应用图标（32/128/128@2x/256/ico）
    └── src/
        ├── main.rs
        └── lib.rs              配置、Native Host 桥、热键（含回退）、托盘、剪贴板/粘贴、窗口几何、单实例
```

## 构建与运行

环境要求：Rust 工具链、Node.js 22+、MSVC Build Tools（C++ 工作负载）、Windows SDK。

```bat
cd src\desktop
npm install                安装 @tauri-apps/cli
npm run dev                热重载开发
npm run build              发布版 + NSIS 安装包
npm run build:debug        仅构建 debug 可执行文件
```

根目录脚本 `scripts\build-installer.bat` 会通过 `vswhere.exe` 与常见目录自动探测 MSVC / Windows SDK 环境后再执行构建（也支持 `GB_VCROOT` / `GB_SDKROOT` / `GB_SDKVER` 覆盖）。

产物：

- 可执行文件：`src-tauri/target/release/gemini-bridge-desktop.exe`
- 安装包：`src-tauri/target/release/bundle/nsis/Gemini Bridge_0.7.0_x64-setup.exe`

运行与调试（仓库根目录）：

```bat
scripts\start-app.bat [start | start-minimized | stop | status | restart]
```

`target/`、`gen/` 与 `node_modules/` 已在 `.gitignore` 中忽略。

## 运行时行为

- **窗口**：默认 880×600，最小 760×540；`decorations: false` + 自绘 44px 标题栏，`shadow: true` 保留系统阴影，并通过 DWM `DWMWA_WINDOW_CORNER_PREFERENCE = ROUND` 保留 Windows 11 圆角。
- **标题栏**：左侧显示 26px 蓝色 G Logo 与「Gemini Bridge」；底部带 1px 分隔描边；右侧最小化 / 最大化（还原）/ 关闭；空白区域按下并移动超过 4px 触发拖动，双击调用 `toggleMaximize()` 最大化。拖动通过 Rust 命令 `start_window_drag` 在窗口线程执行 `ReleaseCapture()` + 非阻塞 `PostMessageW(WM_NCLBUTTONDOWN, HTCAPTION, 光标坐标 lParam)`。关闭调用窗口 `close()`，由 Rust 侧拦截并隐藏到托盘。
- **侧栏**：五个页面；不显示 Logo 与品牌名称；连接状态固定在侧栏底部（图标栏模式下仅显示状态圆点）。
- **配置**：`%LOCALAPPDATA%\GeminiBridgeDesktop\config.json`（字段与默认值见根目录 README）。
- **启动参数**：`--minimized` 隐藏主窗口、仅驻留托盘；正常启动显示主窗口。
- **单实例**：命名互斥锁 `Local\GeminiBridgeDesktopTauriMutex` + 命名唤醒事件 `Local\GeminiBridgeDesktopWakeEvent`；第二个实例只发信号，由第一个实例在主线程通过 Tauri API 恢复/显示窗口（仅在真正最小化时 unminimize，保留最大化状态，避免窗口状态不同步导致按钮失效）。
- **系统托盘**：左键切换窗口显隐（最小化时恢复显示而非隐藏）；右键在托盘图标位置弹出自定义托盘菜单窗口（`tray-menu.html`，透明无边框、216×214px、复用 `styles.css` 语义色与 20px 连续圆角；项目为「显示主页面 / 记忆管理 / 设置 / 退出」，失焦隐藏，支持方向键与 Esc）。关闭到托盘后保持后台轮询，确保新审批通知、审批提示音与任务完成音正常工作。
- **全局热键**：默认关闭（`hotkeyEnabled: false`），快捷键 `Alt+Shift+G`；设置页可录制修改并按配置注册，注册失败时保留原热键；默认热键被占用时自动回退 `Alt+Shift+F9`；`GB_HOTKEY` 环境变量可锁定热键。
- **关闭与几何**：关闭窗口时保存非最大化状态的窗口几何（`WxH±X±Y`，物理像素，支持副屏负坐标）并隐藏到托盘；下次启动按当前可用显示器工作区恢复并钳制到最小尺寸；托盘「退出」或设置页「退出应用」才真正退出并清理辅助进程。
- **粘贴到 Gemini 与 Goal 自动续跑**：常规粘贴写入剪贴板并唤起 Gemini 输入框（始终校验 `GetForegroundWindow() == hwnd` 后再发送 `Shift+Esc` / `Ctrl+Shift+O` / `Ctrl+V`），设置项「自动打开 Gemini」关闭时仅写入剪贴板；Goal 自动续跑、安全休息弹窗关闭与「Gemini 运行命令」处理均由 `GeminiBridgeMCPService` 托管的 Session-1 守护进程（`gb_watcher.py` + `gemini_uia.py` 常驻 UIA Worker）独立执行，桌面端仅同步偏好至 `preferences.json` 并在首页展示状态。
- **主题**：`auto` / `light` / `dark`；原生窗口主题与界面语义色板同步。
- **软件更新**：启动后（若开启自动检查）与手动点击时请求 `https://api.github.com/repos/which0113/gemini-bridge-desktop/releases/latest`，发现新版本时打开下载页。

## 界面与交互要点

- **界面风格**：Apple HIG 风格，圆角采用 10 / 12 / 14 / 20 / 28px 同心圆角层级并通过 `@supports (corner-shape: squircle)` 启用连续曲率；侧栏与主区顶距统一 `18px`，使左侧首个 Tab、主标题与顶栏操作按钮三点垂直中线精确对齐；全站卡片左右内边距统一 `20px`、列表类卡片上下 `2px`，按钮组间距 `10px`、工具栏 `12px`、块级下边距 `16px`。
- **标题栏与侧栏**：标题栏高 44px，与侧栏同色，三个窗口按钮各 46×44px（不提供手动收起侧栏按钮）；左下角连接状态圆点中心对齐上方 Tab 图标中心、文字左边缘对齐图标右边缘，窄于 780px 图标栏模式下仅显示圆点。
- **设置页顺序**：通用（外观第一行、待审批提示音、任务完成提示音、提示音量、Goal 模式与无障碍模式、自动打开 Gemini）→ 连接（单卡片：全局热键在上、连接器名称在下，`152 + 10 + 50 = 212px` 精确对齐）→ 软件（自动检查更新在卡片顶部，下方更新行按钮垂直居中）→ 关于。
- **自定义下拉菜单**：最大高度 `185px`（最多同时显示 5 项，超出内部滚动），按钮与选项单行不换行、超长省略并附 `title` 完整名称提示。
- **软件更新**：发现新版本时仅「版本与更新」状态文字变为警告色，卡片保持默认表面底色，不追加警告底色；右侧「发布页 / 检查更新」与左侧两行文字垂直居中对齐。
- **连接器名称**：输入框宽 212px，左边缘与全局热键录制框对齐，内容居中、超长省略（完整值写到 `title`）；输入停顿约 0.55s 或失焦自动保存，`Esc` 还原，成功内联显示「已保存」；无保存按钮。
- **记忆页与编辑弹窗**：顶栏按钮为「新建记忆」（主按钮）在左、「记忆文件夹」（次按钮）在右；工具栏为搜索框（高 `34px`）在左、分段控件（记忆 / 快照 / 项目包，高 `34px`）在右；编辑弹窗 440px 宽，标题与正文必填并标 `*`，空值标红、提示并聚焦缺失项；正文与关联文件路径使用 `.textarea-wrap` 外框容器承接圆角与聚焦光圈，滚动条内缩不裁切边框（正文内高 `72px`、路径内高 `38px` 单行无空滚动条）；按钮文案为「保存」；「所属项目」为自定义下拉列表，默认「全局记忆」，自动汇总已有项目/记忆所属项目且无小字说明；标题输入关闭自动完成/历史记录。
- **音量滑块**：填充轨道 + 22px 白色圆形拇指；悬停/按压轻微缩放，无额外弹跳或内环动画。
- **权限**：标题仅显示「项目权限」；完全自动审批开启时，修改任意项目权限会自动关闭它并持久化；点击当前已选值不会误触发。
- **记忆列表**：操作顺序为 注入 / 新对话 / 编辑 / 删除（间距 `10px`），删除按钮标红；「压缩存档」按钮发送 `/compact` 指令。
- **按钮排版**：按钮采用 1.5 行高与 `height: auto` + `min-height`，放大字体/缩放时高度自动撑开，避免中文文字底部被裁切。
- **托盘菜单**：右键托盘图标时由 Rust 以图标矩形为锚点（而非光标）计算弹出位置，靠近托盘弹出 216×214 透明窗口（内部菜单 188px 宽），四角 20px 圆角；点击项调用 `tray_menu_action` 隐藏菜单并执行显示主页面 / 记忆管理 / 设置 / 退出。
- **页面切换**：切换 tab 使用 0.12s 轻量透明度过渡（无位移）；进入设置页仅在系统状态变化时刷新，进入记忆页不重复渲染列表；`initSegs` 批量测量所有分段滑块再一次写入，减少布局抖动与卡顿。
- **无全局 Toast 与默认右键菜单**：桌面端全软件不弹出顶部 Toast 提示（错误状态改由就近内联错误条或控件反馈呈现），并全局禁用 WebView2 默认右键菜单。

## 键盘与可访问性

- `Ctrl+1`–`5` 切换页面、`Ctrl+,` 打开设置、`F5` 立即刷新、`Esc` 关闭对话框/退出搜索。
- 对话框 `role="dialog"`、`aria-modal`、焦点陷阱与关闭后焦点归还；分段控件支持方向键；切换控件使用 `role="switch"`/`aria-checked`。
- 统一焦点环；支持 `prefers-reduced-motion`、`prefers-contrast: more` 与深色模式。

## 自测清单

已覆盖并在每次界面改动后回归验证：

- 五页渲染与导航、轮询刷新、错误态/加载态、自定义弹出选择器、分段控件键盘与滑块动画、tab 切换单次渲染与 0.18s 轻量过渡。
- 标题栏：44px 高度、按住移动阈值拖动（Rust `start_window_drag` 原生实时拖动）、快速点击不误触拖动、双击最大化、最小化/最大化（还原图标同步）/关闭 API 调用。
- 设置：区域顺序、卡片合并与热键/连接器顺序、连接器输入居中/右对齐/省略与自动保存、Esc 还原、音量滑块与试听、主题切换、热键录制与失败恢复、当前项目切换与添加项目、项目下拉无勾选、更新警告无底色。
- 记忆：搜索、分段切换、新建/编辑/删除、必填校验、所属项目下拉与自动汇总、注入当前/新对话、自动防失忆失败回滚、压缩存档、标题关闭历史记录、弹窗聚焦光圈右侧不被滚动条裁切。
- 权限：完全自动审批联动关闭、策略保存与失败回滚、项目切换持久化。
- 粘贴与热键：`@<连接器名> ` 前缀、自动粘贴开关、剪贴板、热键回退。
- 圆角与间距：10/12/14/20/28px 同心连续曲率圆角（`@supports (corner-shape: squircle)`，卡片 20px / 按钮 14px / 主面板 20px），按钮组 `10px`、工具栏 `12px`、块级下边距 `16px`，全软件无 Toast，下拉框最多 5 项。
- 托盘/窗口：自定义托盘菜单四项文案与 188px 宽度、亮暗主题跟随、动作回调与 Esc 关闭、关闭到托盘、窗口几何保存与恢复、单实例唤前台、通知、异步目录选择。
- 响应式：760×540 至 1280+ 宽度无横向溢出，图标栏模式与弹窗限高滚动。

## 常见问题

- **首次安装后无法启动或界面空白**：确认系统已安装 Microsoft Edge WebView2 Runtime（安装程序会自动检测并安装）。
- **热键不生效**：可能被其他程序占用，应用会自动回退到 `Alt+Shift+F9`；也可在设置页重新录制或通过 `GB_HOTKEY` 指定。
- **构建失败**：确认 `scripts\build-installer.bat` 中的 MSVC / Windows SDK 路径与本机一致，且命令行能定位到 MSVC 的 `link.exe`（需优先于 Git Bash 的 `/usr/bin/link`）。
- **窗口关闭后找不到程序**：关闭按钮仅隐藏到系统托盘，请点击托盘图标或托盘菜单「显示主页面」。
- **自定义标题栏拖动无效**：确认点击的是标题栏空白区域而非按钮，并按下后产生位移；拖动由自定义命令 `start_window_drag` 发送非阻塞原生消息。
