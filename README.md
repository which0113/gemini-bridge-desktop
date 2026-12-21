# Gemini Bridge Desktop —— 独立项目

这是 2026-12-21 搭建完成的整套方案的完整副本：本地 MCP 后端、固定域名的 Cloudflare 隧道，以及吸附在 Gemini 官方桌面端上的「灵动岛」伴侣。

所有需要的东西都在这里，仓库中不含任何密钥。

## 目录结构

```
gemini-bridge-desktop/
├── README.md                  本文件
├── src/
│   ├── desktop/               Gemini Bridge Desktop v0.1.0 源码（灵动岛界面）
│   └── backend/               Gemini Bridge Plus v0.1.6-plus.12 整合包
├── config/
│   ├── GeminiBridgeMCPService.xml          当前运行配置（绝对路径，供参考）
│   └── GeminiBridgeMCPService.xml.template 可移植模板（%BASE%）
├── scripts/
│   ├── install-services.bat   安装两个 Windows 服务（需管理员）
│   ├── start-island.bat       启动/停止灵动岛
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
Gemini Bridge Desktop 灵动岛  （src/desktop，可选界面）
```

两个 Windows 服务开机自启、失败自动重启：

| 服务 | 作用 |
|---|---|
| `GeminiBridgeCFService` | cloudflared 隧道，token 位于 `C:\ProgramData\cloudflared\token` |
| `GeminiBridgeMCPService` | Python MCP 后端，端口 47645（WinSW 包装） |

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

### 5. 桌面灵动岛（可选）

```
scripts\start-island.bat
```

它会吸附到 `Gemini.exe` 窗口，窗口失焦时自动隐藏。
它只是界面伴侣——关掉它不影响 MCP 后端和隧道。

## 验证

```
scripts\verify.bat
```

预期结果：两个服务 RUNNING、端口 47645 LISTENING、`/mcp` 返回 405、OAuth 元数据返回 200。

## 注意事项

- 推荐 Python 3.11/3.12；实际测试中 3.14 也可用。
- 对于 Pillow、pywin32 这类大文件，官方 PyPI 源比镜像更稳定。
- 不要把 API token 和隧道 token 放进本仓库。它们分别放在环境变量和
  `C:\ProgramData\cloudflared\token` 中。
- 后端状态（记忆、检查点、审批）位于 `%LOCALAPPDATA%\GeminiBridge`，不在本项目目录。
