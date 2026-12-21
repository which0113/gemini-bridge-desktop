# Gemini Bridge Desktop（Tauri 2 + WebView2）

Apple HIG 风格的 Windows 桌面伴侣：五页导航（概览 / 审批 / 记忆 / 权限 / 设置）、系统托盘、全局热键贴 `@连接器`、桌面通知。
Rust 核心通过 Native Host 协议与 `GeminiBridgeMCPService` 后端通信，前端为无框架的原生 HTML/CSS/JS，运行在系统 WebView2 中。

## 目录

```
desktop/
├── package.json            Tauri CLI 脚本
├── web/
│   ├── index.html          页面骨架
│   ├── styles.css          Apple HIG 语义色板（浅/深）、卡片、分段控件、开关、对话框等
│   └── app.js              状态管理、Tauri 命令调用、五页渲染、轮询、快捷键
└── src-tauri/
    ├── Cargo.toml
    ├── tauri.conf.json     窗口、bundle（NSIS）、图标
    ├── capabilities/       窗口权限
    ├── icons/              应用图标（32/128/256/ico）
    └── src/
        ├── main.rs
        └── lib.rs          Native Host 桥、热键（含回退）、剪贴板/粘贴、托盘、窗口几何、单实例
```

## 常用命令

```
npm install               # 安装 @tauri-apps/cli
npm run dev               # 开发调试
npm run build             # 发布版 + NSIS 安装包（当前用户安装）
npm run build:debug       # 仅构建 debug 可执行文件
```

构建需要 MSVC C++ 工具链与 Windows SDK；项目根目录的 `scripts\build-installer.bat` 会自动配置好环境再调用 `npx tauri build`。

产物：

- `src-tauri/target/release/gemini-bridge-desktop.exe`
- `src-tauri/target/release/bundle/nsis/Gemini Bridge_0.4.3_x64-setup.exe`

## 运行时行为

- 配置：`%LOCALAPPDATA%\GeminiBridgeDesktop\config.json`
- 启动参数：`--minimized` 不显示主窗口，仅驻留托盘
- 单实例：命名互斥锁 + 查找已有窗口并唤到前台
- 全局热键：可在设置页配置（默认 `Alt + Shift + G`；被占用时自动回退 `Alt + Shift + F9`；`GB_HOTKEY` 环境变量优先/锁定）
- 关闭窗口：保存几何（`WxH+X+Y`，物理像素）并隐藏到托盘；托盘「退出」才真正结束进程并清理贴 @ 辅助进程
- 原生标题栏：随配置的浅色 / 深色 / 跟随系统同步 `set_theme`
- 响应式：默认 880×600，最小 760×540，窄窗口侧栏收为图标栏，卡片/表单自动换行；编辑对话框限高滚动、文本框不可拖拽
- 侧栏：不重复显示 Logo / 名称，连接状态置于侧栏底部
- 设置：连接器名称与全局热键拆分为独立卡片；连接器名称输入停顿或失焦自动保存，说明小字置于卡片底部
- 圆角：半径 10 / 14 / 22，CSS `corner-shape: squircle` 连续曲率（旧内核自动回退圆角）
- 动效：页面进入淡入、左侧 tab 滑块平移、分段滑块平移、列表淡入、自定义弹出选择器、滑块填充轨道与拇指内环收缩；遵循 `prefers-reduced-motion`
- 前端快捷键：`Ctrl+1`–`5` 切页、`Ctrl+,` 设置、`F5` 刷新、`Esc` 退出搜索/关闭对话框

## 自测清单（已通过真实 Tauri + WebView2 端到端验证）

- 五页渲染与刷新；真实后端只读连接（服务状态、项目、策略 revision）
- 审批：允许一次 / 允许全部 / 拒绝；权限矩阵与完全自动审批
- 记忆：搜索、分段切换、新建/编辑/删除、标签归一化、防失忆、更改位置、`/compact` 存档
- 设置：主题跟随系统/浅/深、音量与试听、连接器名称自动保存、热键录制与开关、软件更新检查、退出
- 热键与粘贴：剪贴板写入 `@<名称> `、Shift+Esc 唤起 Gemini 输入框、Alt+Shift+F9 回退
- 托盘：左键显隐、右键菜单、关闭到托盘保存几何、窗口几何恢复、单实例唤前台
- 通知、拾取目录（异步、不阻塞 WebView）、路径校验
