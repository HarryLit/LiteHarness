# LiteHarness

LiteHarness is a lightweight personal AI agent framework for chatting, searching information, and working with local files.

[Official website](https://liteharness.com/) · [Live demo](https://chat.liteharness.com/agent-liteharness-web/)

## Features

- **Conversations and projects:** Use the Web interface or CLI, with slash commands for conversation actions. The Web interface supports image input, streaming responses, and project-based sessions and working directories.
- **Tools and tasks:** Search the web, read web pages, read and write files, and run commands. Delegate complex tasks to sub-agents that use the same tools. Skills and MCP are supported; browser and Windows desktop control can be enabled separately.
- **Knowledge library:** Upload documents for the agent to retrieve and cite passages within a project. Configure an embedding service to enable hybrid keyword and semantic search.
- **Context and memory:** View token usage, compact conversation context, and manage long-term memories globally or by project.

### Screenshots

![Project conversation and task progress](docs/screenshots/chat.png)

<details>
<summary>View knowledge library and long-term memory screenshots</summary>

![Knowledge library files and search results](docs/screenshots/library.png)

![Long-term memory settings and saved memories](docs/screenshots/memory.png)

</details>

## Install dependencies

Use Python 3.12 or later. Node.js 24 is recommended for the frontend. Run the following commands in PowerShell from the repository root:

```powershell
if (-not (Test-Path .venv)) { python -m venv .venv }
.\.venv\Scripts\python.exe -m pip install -r requirements-lock.txt -r requirements.txt
npm ci
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
```

Set `MODEL_PROVIDER` in `.env` to `deepseek`, `openai`, or `dashscope`. Set `MODEL_API_KEY` or provide the selected provider's key through a system environment variable. Leave `MODEL_NAME` empty to use the provider's default model.

## Start development servers

Open two terminals in the repository root and start the backend and frontend separately:

```powershell
# Terminal 1: backend
.\.venv\Scripts\python.exe -m uvicorn apps.api.main:app --host 127.0.0.1 --port 8000

# Terminal 2: frontend
npm run dev:web
```

Then open the [Web development page](http://127.0.0.1:5173).

When creating or editing a project from a remote Web client, use **Add folder** to browse directories on the backend host. LiteHarness exposes its `workspace` by default. To browse additional locations, set `HOST_FILE_PICKER_ROOTS` in the backend `.env` to a JSON array of absolute paths and restart the backend. For example, use `["/mnt/f/projects"]` on WSL or `["F:/projects"]` on Windows. File names and subdirectories in these locations are visible to users who can access the Web service.

Use the selector below the chat input in Web or Desktop to change tool permissions. Changing modes during a run applies to subsequent tool checks. The default **Workspace** mode asks for approval before writes outside the workspace and command execution. Desktop users, local browser users, and authenticated remote operators can approve requests and switch to **Full access**.

You can deny a request, allow it once, or choose **Always allow** for the current conversation. File operations must match the directory and operation type. Commands are grouped by their first word within the same working directory and execution mode. For example, `git status` and `git diff` share the `git` approval, which covers any subcommand and arguments. CMD and Bash compound commands are checked command by command when they can be split reliably. Shell invocations that cannot be parsed reliably require an exact match. The dialog shows the scope of the grant. Conversation approvals apply across turns and expire when the backend restarts.

Remote approvals require HTTPS and `LITEHARNESS_REMOTE_PASSWORD` in the backend `.env`. Restart the backend after setting the password. The browser login username is `operator`. If TLS terminates at a reverse proxy, preserve the public request's Host and pass the HTTPS protocol through a trusted proxy. Desktop and browser control depend on the backend host environment.

For an isolated test instance, set `LITEHARNESS_REMOTE_APPROVAL_TEST_MODE=1` and restart to allow unauthenticated remote approvals over HTTP. Remote **Full access** is available only with normal authentication. The test switch is off by default.

While the backend is running, tasks continue after the page is refreshed or closed. Return to the conversation to resume viewing the output, or select **Stop task** to cancel the current run. See the [Web task and streaming reconnection design](docs/Web任务与流式重连方案.md) (Chinese).

In Web or Desktop, use **Edit question** next to a previous prompt to send the revision in a new conversation with the preceding messages and the prompt's original images. The original conversation remains available in the sidebar.

To start the CLI instead:

```powershell
.\.venv\Scripts\python.exe .\apps\cli\main.py
```

The CLI, Web, and Desktop default to a limit of 200 agent steps per turn. Use `--max-steps` to override the CLI limit.

## Skills and MCP

- In **Skills** settings, import a `SKILL.md` file or an entire Skill folder. LiteHarness reads the file's `name` and `description` and keeps bundled scripts and resources. The assistant can read bundled text resources with `read_skill`. Manual authoring is also available.
- In **MCP** settings, paste or open the server's JSON configuration. You can use a `mcpServers` or `servers` map, or a single server object. For manual setup, stdio uses a command, arguments, working directory, and environment variables. Streamable HTTP uses a URL and optional request headers. Header values can reference backend environment variables such as `${MCP_API_KEY}`. Restart the backend to load the saved configuration.
- Importing Skills and managing MCP in Web require local access or an authenticated remote operator over HTTPS. In Desktop, use the app settings.

## Build a deployment package

From the repository root on Windows, run `powershell -NoProfile -ExecutionPolicy Bypass -File scripts/build_release.ps1`. The output is written to `dist/release` and includes the core and API wheels, Web static archive, and dependency lock file.

Windows Desktop uses Tauri and WebView2 and has its own entry point alongside the CLI and Web Server. See the [Desktop build instructions](apps/desktop/README.md) for how to build a development candidate and for its current limitations.

On Linux or WSL, install the wheels and locked dependencies in a virtual environment and extract the Web archive into a separate directory. When starting `python -m uvicorn apps.api.main:app`, set `LITEHARNESS_STATE_DIR` to the directory containing `.env`, data, workspaces, skills, and custom commands. Set `LITEHARNESS_WEB_DIR` to the extracted Web directory.

## Slash commands

Enter commands at the CLI prompt or in the Web chat input. In the Web interface, enter `/` to see completion suggestions.

| Command | Available in | Purpose |
| --- | --- | --- |
| `/help` | CLI, Web | Show available commands |
| `/new` | CLI, Web | Start a conversation in the current project |
| `/context` | CLI, Web | Show context usage |
| `/compact` | CLI, Web | Compact and apply a summary while retaining the original chat history |
| `/memories` | CLI | View long-term memories |
| `/exit` | CLI | Exit the CLI |

Both the CLI and Web interface support custom Markdown commands in the `commands/` directory. See the [slash command technical documentation](docs/阶段10-11技术实现.md#自定义-markdown-命令) (Chinese) for the format.

## Optional host controls

- Set `LITEHARNESS_BROWSER_ENABLED=1` in `.env`, then restart the backend or CLI. After `npm ci`, Windows uses the installed Microsoft Edge. On other systems, run `npx playwright install chromium`. Each run uses a separate browser session.
- On Windows, set `LITEHARNESS_DESKTOP_ENABLED=1` to let a vision-capable model operate the foreground window. After starting a task, bring the target application to the foreground. Move the mouse to the upper-left corner of the screen to stop the next desktop action. Screenshots are sent as model input.
