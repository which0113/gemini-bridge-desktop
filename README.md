# Gemini Bridge Desktop —— 独立项目

这是整套方案的完整副本：本地 MCP 后端、固定域名的 Cloudflare 隧道，以及一个 Apple HIG 风格的桌面伴侣窗口（取代了早期吸附在 Gemini 窗口上的「灵动岛」）。

所有需要的东西都在这里，仓库中不含任何密钥。

## 目录结构

```
gemini-bridge-desktop/
├── README.md                  本文件
├── src/
│   ├── desktop/               Gemini Bridge Desktop v0.2.0 源码（桌面窗口 + 托盘 + 全局热键）
│   └── backend/               Gemini Bridge Plus v0.1.6-plus.12 整合包
├── config/
│   ├── GeminiBridgeMCPService.xml          当前运行配置（绝对路径，供参考）
│   └── GeminiBridgeMCPService.xml.template 可移植模板（%BASE%）
├── scripts/
│   ├── install-services.bat   安装两个 Windows 服务（需管理员）
│   ├── start-app.bat          启动 / 停止 / 查看状态 / 重启桌面程序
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
Gemini Bridge Desktop 桌面窗口  （src/desktop：五页导航 + 系统托盘 + 全局热键）
```

两个 Windows 服务开机自启、失败自动重启：

| 服务 | 作用 |
|---|---|
| `GeminiBridgeCFService` | cloudflared 隧道，token 位于 `C:\ProgramData\cloudflared\token` |
| `GeminiBridgeMCPService` | Python MCP 后端，端口 47645（WinSW 包装） |

## 桌面程序界面

常规可缩放桌面窗口（不再是贴靠悬浮条），左侧边栏五个页面，右侧为可滚动分组卡片：

| 页面 | 用途 |
|---|---|
| **概览** | 连接状态（含错误详情）、醒目主操作「贴 @ 到 Gemini」、待审批/调用/记忆三项统计、待审批预览、最近工具活动 |
| **审批** | 当前全部待确认的本机操作卡片：风险徽标、操作与目标路径、允许一次 / 允许全部 / 拒绝 |
| **记忆** | 搜索 + 记忆 / 快照 / 项目包分段切换、一键注入或新对话注入、打开可视化记忆管理台、自动防失忆开关、更改记忆库位置、/compact 存档 |
| **权限** | 完全自动审批总开关、恢复默认询问策略、按项目逐项设置（只读/写入/回收站/命令/推送/全机读写/内置浏览器）为 允许 / 询问 / 禁止 |
| **设置** | 连接器名称、全局热键开关与注册状态、通用开关、外观（跟随系统/浅色/深色）、提示音量滑块与试听、内置浏览器、软件更新、退出应用 |

交互特性：

- **关闭窗口 = 最小化到系统托盘**，程序继续后台常驻接收审批与热键；从托盘右键「退出 Gemini Bridge」或设置页「退出应用」才彻底退出。
- **全局热键 `Alt + Shift + G`**：任意窗口按下即可把 `@Gemini Bridge ` 自动贴入 Gemini 输入框（设置里可关闭，注册失败会标红提示）。
- **系统托盘**：左键切换窗口显隐；右键菜单（显示窗口、贴 @、打开记忆管理台、打开设置、退出）；新审批到达或关闭到托盘时弹出系统通知气泡。
- **外观**：默认跟随 Windows 浅色 / 深色模式，也可手动切换；整窗按系统 DPI 缩放（150% / 200% 下布局不裁剪）。
- 首次重复启动不会静默无反应——会自动把已打开的窗口唤到前台。
- 配置文件位于 `%LOCALAPPDATA%\GeminiBridgeDesktop\config.json`，PID 文件同目录 `app.pid`。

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

### 5. 启动桌面程序（可选）

```
scripts\start-app.bat           启动窗口
scripts\start-app.bat status    查看是否在运行
scripts\start-app.bat stop      强制停止
scripts\start-app.bat restart   重启
```

也可以直接运行模块（适合开机自启脚本）：

```
%LOCALAPPDATA%\GeminiBridge\install\venv\Scripts\pythonw.exe -m bridge_desktop --minimized
```

桌面程序只是界面伴侣——关掉它不影响 MCP 后端和隧道。

## 验证

```
scripts\verify.bat
```

预期结果：两个服务 RUNNING、端口 47645 LISTENING、`/mcp` 返回 405、OAuth 元数据返回 200。

桌面程序单元测试：

```
src\desktop\tests 所在目录： %LOCALAPPDATA%\GeminiBridge\install\venv\Scripts\python.exe -m unittest discover -s tests
```

## 注意事项

- 推荐 Python 3.11/3.12；实际测试中 3.14 也可用。
- 对于 Pillow、pywin32 这类大文件，官方 PyPI 源比镜像更稳定。
- 不要把 API token 和隧道 token 放进本仓库。它们分别放在环境变量和
  `C:\ProgramData\cloudflared\token` 中。
- 后端状态（记忆、检查点、审批）位于 `%LOCALAPPDATA%\GeminiBridge`，桌面程序配置位于
  `%LOCALAPPDATA%\GeminiBridgeDesktop`，都不在本项目目录。
