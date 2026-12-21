# Gemini Bridge Desktop

面向 **Google Gemini 官方 Windows 桌面端（`Gemini.exe`）** 的独立桌面伴侣，当前版本 **`v0.2.0`**（MIT License）。

> 衍生自 [SDAS123F/Gemini-Bridge](https://github.com/SDAS123F/Gemini-Bridge)，其本地 MCP 桥接架构源自 [Sword-New-New/Gemini-Bridge](https://github.com/Sword-New-New/Gemini-Bridge)。与浏览器扩展版独立维护，共用同一套本机 MCP 后端与记忆库。与 Google / Gemini 官方无隶属关系。

## v0.2.0 更新：灵动岛 → 常规桌面窗口

早期吸附在 Gemini 窗口上的悬浮「灵动岛」已移除，重构为 Apple HIG 风格的常规可缩放桌面窗口：

- **左侧边栏五页导航**：概览 / 审批 / 记忆 / 权限 / 设置，右侧分组卡片内容区。
- **概览**：连接状态（报错直接显示原因）、醒目主操作「贴 @ 到 Gemini」、待审批/调用/记忆三项统计、待审批预览、最近工具活动。
- **审批**：待确认的本机操作卡片（风险徽标、操作与目标、允许一次 / 允许全部 / 拒绝）。
- **记忆**：搜索 + 记忆 / 快照 / 项目包分段切换、一键注入、打开可视化记忆管理台、自动防失忆开关。
- **权限**：完全自动审批开关、恢复默认询问策略、按项目逐项设置允许 / 询问 / 禁止。
- **设置**：连接器名称、全局热键、通用开关、外观（跟随系统/浅色/深色）、音量、内置浏览器、软件更新、退出。
- **窗口行为**：关闭窗口最小化到系统托盘后台常驻；托盘右键菜单与气泡通知；支持 `--minimized` 静默启动。
- **高 DPI / 双主题**：整窗随系统 DPI 缩放，浅色与深色使用语义化色板（正文对比度 ≥ 4.5:1）。
- **全局热键**：`Alt + Shift + G` 将 `@Gemini Bridge ` 贴入 Gemini 输入框（设置页显示注册状态）。
- **零侵入**：不注入、不修改 `Gemini.exe`，仅调用官方快捷键（`Shift+Esc` 聚焦输入框、`Ctrl+Shift+O` 新对话）+ `Ctrl+V`。

## 启动

```bat
python -m bridge_desktop           :: 普通启动（显示窗口）
python -m bridge_desktop --minimized :: 启动后直接最小化到托盘
```

日常请使用项目根目录的 `scripts/start-app.bat [start|stop|status|restart]`。

命令行参数：

| 参数 | 说明 |
|---|---|
| `--version` | 显示版本 |
| `--state-dir PATH` | 指定本机 Gemini Bridge 状态目录（默认自动识别） |
| `--minimized` | 启动后隐藏到托盘 |
| `--no-hooks` | 禁用系统托盘与全局热键（调试用） |

## 配置与文件

- 配置：`%LOCALAPPDATA%\GeminiBridgeDesktop\config.json`（旧版灵动岛字段会被自动忽略）
- PID 文件：`%LOCALAPPDATA%\GeminiBridgeDesktop\app.pid`
- 后端状态（记忆、检查点、审批、项目策略）：`%LOCALAPPDATA%\GeminiBridge`（由本机 MCP 服务持有）

## 测试

```powershell
python -m unittest discover -s tests -p "test_*.py" -v
```
