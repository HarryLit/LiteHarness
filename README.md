# LiteHarness

LiteHarness 是一个面向个人的轻量级 AI Agent 框架，可以用来聊天、查询资料和处理本地文件。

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

Web 输入框下方可切换工具权限。默认「工作空间」会询问外部文件写入和命令执行。只有从回环连接通过 `localhost` 或 `127.0.0.1` 访问才可选「完全权限」。本地文件和命令工具可直接执行，刷新页面后恢复默认。

后端运行期间，刷新或关闭网页后任务会继续。重新进入对话可接着查看输出，点击「停止任务」可取消本轮。见 [Web 任务与流式重连方案](docs/Web任务与流式重连方案.md)。

也可以启动命令行入口。

```powershell
.\.venv\Scripts\python.exe .\apps\cli\main.py
```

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
