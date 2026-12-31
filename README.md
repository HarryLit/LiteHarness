# LiteHarness

LiteHarness 是一个面向个人的轻量级 AI Agent 框架，可以用来聊天、查询资料和处理本地文件。

[官网](https://liteharness.com/) · [在线体验](https://chat.liteharness.com/agent-liteharness-web/)

## 主要功能

- **对话与项目**：提供 Web 和 CLI 入口，支持用斜杠命令操作对话。Web 支持图片输入、流式回复和按项目管理会话与工作目录。
- **工具与任务**：支持联网搜索、网页阅读、读写文件和执行命令。复杂任务可委派给使用同一套工具的子 Agent，支持 Skills 和 MCP，可选启用浏览器与 Windows 桌面操作。
- **资料库**：上传文档后，Agent 可按项目范围检索原文片段并给出引用。配置向量服务后支持关键词与语义混合检索。
- **上下文与记忆**：支持查看 Token 用量、压缩会话上下文，以及按全局或项目管理长期记忆。

### 功能截图

![项目对话与任务进度](docs/screenshots/chat.png)

<details>
<summary>查看资料库与长期记忆截图</summary>

![资料库文件列表与检索结果](docs/screenshots/library.png)

![长期记忆设置与已保存的记忆](docs/screenshots/memory.png)

</details>

## 安装依赖

准备 Python 3.12 或更高版本，前端建议使用 Node.js 24。在项目根目录用 PowerShell 执行以下命令。

```powershell
if (-not (Test-Path .venv)) { python -m venv .venv }
.\.venv\Scripts\python.exe -m pip install -r requirements-lock.txt -r requirements.txt
npm ci
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
```

在 `.env` 中设置 `MODEL_PROVIDER`（`deepseek`、`openai` 或 `dashscope`），并填写 `MODEL_API_KEY` 或在系统环境变量中设置所选服务商的密钥。`MODEL_NAME` 留空时使用服务商的默认模型。

## 启动开发

在项目根目录打开两个终端，分别启动后端和前端。

```powershell
# 终端一
.\.venv\Scripts\python.exe -m uvicorn apps.api.main:app --host 127.0.0.1 --port 8000

# 终端二
npm run dev:web
```

启动后打开 [Web 开发页面](http://127.0.0.1:5173)。

远程 Web 创建或编辑项目时，点击「添加文件夹」可浏览后端主机的目录。默认开放 LiteHarness 的 `workspace`。如需浏览更多位置，在后端 `.env` 中将 `HOST_FILE_PICKER_ROOTS` 设为绝对路径的 JSON 数组，然后重启后端。例如 WSL 可填写 `["/mnt/f/projects"]`，Windows 可填写 `["F:/projects"]`。这些目录的文件名和子目录对能访问此 Web 服务的用户可见。

Web 和 Desktop 输入框下方可切换工具权限，任务执行中的后续工具检查会使用当前模式。默认「工作空间」会询问外部文件写入和命令执行。Desktop、本机浏览器和已登录的远程操作员可以审批及切换为「完全权限」。

审批可选「拒绝」「允许本次」或「始终允许」。选择「始终允许」后，授权在当前对话内跨轮次生效，后端重启后清空。同类文件操作需匹配目录和操作类型。命令在同一启动目录和执行方式下按首词归类。例如 `git status` 和 `git diff` 共享 `git` 授权，该授权覆盖任意子命令和参数。可可靠拆分的 CMD 和 Bash 复合命令会逐条匹配，无法可靠解析的 Shell 调用按完整命令和参数匹配。弹窗会列出本次授权范围。

远程审批需要为 Web 配置 HTTPS，并在后端 `.env` 设置 `LITEHARNESS_REMOTE_PASSWORD` 后重启。浏览器登录用户名是 `operator`。如通过反向代理终止 TLS，应保留公网请求的 Host，并通过受信任的代理传递 HTTPS 协议。系统桌面或浏览器控制仍依赖后端主机的对应环境。

在隔离的测试实例可设置 `LITEHARNESS_REMOTE_APPROVAL_TEST_MODE=1` 并重启，允许远程通过 HTTP 免登录审批。远程「完全权限」只在正常认证模式下开放。测试开关默认关闭。

后端运行期间，刷新或关闭网页后任务会继续。重新进入对话可接着查看输出，点击「停止任务」可取消本轮。见 [Web 任务与流式重连方案](docs/Web任务与流式重连方案.md)。

在 Web 或 Desktop 中，点击历史提问旁的「修改提问」，可带上此前的消息和原提问图片，在新对话中发送修改后的提问。原对话仍可从侧栏打开。

也可以启动命令行入口。

```powershell
.\.venv\Scripts\python.exe .\apps\cli\main.py
```

CLI、Web 和 Desktop 默认每轮最多执行 200 个 Agent 步骤。CLI 可通过 `--max-steps` 覆盖默认值。

## Skills 与 MCP

- 在设置的 **Skills** 中可导入 `SKILL.md` 或完整的 Skill 文件夹。导入会读取文件中的 `name` 和 `description`，并保留一同上传的脚本和资源。助手可通过 `read_skill` 读取随附的文本资源。也可以选择手动编写。
- 在设置的 **MCP** 中可粘贴或读取服务提供的 JSON，支持 `mcpServers`、`servers` 和单服务配置。也可以手动配置本地 stdio 的启动命令、参数、工作目录和环境变量，或 Streamable HTTP 的 URL 和请求头。HTTP 请求头可用 `${MCP_API_KEY}` 引用后端环境变量。配置保存后重启后端生效。
- Web 中导入 Skill 和管理 MCP 需要本机访问，或通过 HTTPS 登录远程操作员。Desktop 可直接在应用设置中操作。

## 构建部署包

在 Windows 仓库根目录运行 `powershell -NoProfile -ExecutionPolicy Bypass -File scripts/build_release.ps1`。输出在 `dist/release`，包括核心 wheel、API wheel、Web 静态归档和依赖锁文件。

Windows Desktop 是与 CLI、Web Server 分开的入口，使用 Tauri 和 WebView2；开发候选包的构建方式和当前限制见 [Desktop 构建说明](apps/desktop/README.md)。

在 Linux 或 WSL 的虚拟环境安装 wheel 和依赖锁文件，将 Web 归档解压到独立目录。启动 `python -m uvicorn apps.api.main:app` 时，设置 `LITEHARNESS_STATE_DIR` 指向保存 `.env`、数据、工作区、Skills 和自定义命令的目录，设置 `LITEHARNESS_WEB_DIR` 指向解压后的 Web 目录。

## 斜杠命令

在 CLI 提示符或 Web 聊天输入框中输入命令。Web 输入 `/` 可查看补全候选。

| 命令          | 可用入口 | 用途                               |
| ------------- | -------- | ---------------------------------- |
| `/help`     | CLI、Web | 查看可用命令                       |
| `/new`      | CLI、Web | 在当前项目新建对话                 |
| `/context`  | CLI、Web | 查看上下文用量                     |
| `/compact`  | CLI、Web | 直接压缩并应用摘要，保留原聊天记录 |
| `/memories` | CLI      | 查看长期记忆                       |
| `/exit`     | CLI      | 退出命令行                         |

CLI 和 Web 都支持 `commands/` 目录下的自定义 Markdown 命令。格式见[斜杠命令技术文档](docs/阶段10-11技术实现.md#自定义-markdown-命令)。

## 可选的本机操作

- 在 `.env` 设置 `LITEHARNESS_BROWSER_ENABLED=1`，重启后端或重新启动 CLI。完成 `npm ci` 后，Windows 使用本机 Microsoft Edge。其他系统可执行 `npx playwright install chromium`。每次运行使用独立浏览器会话。
- Windows 上设置 `LITEHARNESS_DESKTOP_ENABLED=1` 后，可使用支持图片输入的模型操作前台窗口。派发任务后把目标应用切到前台，将鼠标移到屏幕左上角可阻止下一次桌面操作。截图会作为模型输入发送。
