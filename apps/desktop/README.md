# Desktop 开发与候选包

### 浏览器中开发 Desktop 界面

在仓库根目录分别运行以下命令，然后访问 `http://127.0.0.1:5173`：

```powershell
.\.venv\Scripts\python.exe -m apps.desktop.backend.dev_server
npm run dev:desktop:web
```

这是仅监听本机的开发模拟：前端使用 Desktop 界面和真实 Desktop 设置 API，数据保存在 `.desktop-dev`，与安装版隔离；Windows 上页面中输入的密钥保存在 Windows 凭据管理器的独立开发命名空间中，重启后仍保留；其他系统仅保存在开发后端内存中。内置供应商仍可读取启动进程中的对应环境变量。原生窗口、系统菜单及 Tauri 私有通道无法在浏览器中验证，需使用真正的 Desktop 验收。请勿将开发服务器暴露到局域网或用于生产。

向量服务优先使用设置中保存的 API Key；未保存时读取 `EMBEDDING_API_KEY`，OpenAI 和 DashScope 还可分别回退到 `OPENAI_API_KEY` 和 `DASHSCOPE_API_KEY`。安装版从启动环境或 Desktop 数据目录中的 `.env` 读取，浏览器开发模式读取启动后端进程的环境变量。修改环境变量或设置后需重启相应后端。

Desktop 与 CLI、Web Server 使用相同的 Agent 核心；Windows 桌面入口使用 Tauri 2 / WebView2 和独立的 Python sidecar。桌面进程通过继承的标准输入输出管道通信，不监听 HTTP 端口。Desktop 默认使用工作空间权限，也可在对话中切换到完全权限；实际操作仍受当前 Windows 用户权限限制，不会因此取得管理员权限。

管道和窗口导航限制用于减少远程访问面，并不构成操作系统沙箱：同一用户账户下的恶意程序、受攻击的桌面进程或不可信工具仍可能影响应用和本机文件。只应配置可信模型服务和工具。

## Windows 构建

需要 Python 3.12、Node.js、Rust 和 Visual Studio C++ 构建工具。先按仓库根目录 README 安装项目依赖，然后：

```powershell
.\.venv\Scripts\python.exe -m pip install pyinstaller==6.22.3
Push-Location apps/desktop
npm ci
powershell -NoProfile -ExecutionPolicy Bypass -File .\build-sidecar.ps1
npm run tauri -- build
Pop-Location
```

构建 sidecar 后，可在 Windows 上使用临时数据和测试密钥验证打包后的凭据读写：

```powershell
$env:LITEHARNESS_TEST_PACKAGED_DESKTOP = '1'
.\.venv\Scripts\python.exe -m unittest tests.test_desktop_packaged_smoke -v
Remove-Item Env:LITEHARNESS_TEST_PACKAGED_DESKTOP
```

NSIS 安装程序输出在 `apps/desktop/src-tauri/target/release/bundle/nsis/`。安装程序依赖 WebView2 Runtime；缺少时需要联网安装。用户数据保存在 `%LOCALAPPDATA%\LiteHarness`，填写的 API Key 保存在当前 Windows 用户的凭据管理器中。DeepSeek、OpenAI 和 DashScope 默认内置，无须添加；也可在“模型供应商”中添加 OpenAI 兼容服务。API Key 选填；内置供应商优先使用保存的 Key，其次依次读取进程环境变量或 `%LOCALAPPDATA%\LiteHarness\.env` 中对应的 `DEEPSEEK_API_KEY`、`OPENAI_API_KEY` 或 `DASHSCOPE_API_KEY`。需要认证的服务在调用前仍需配置有效密钥。“联网搜索”和“向量服务”各有独立设置页面并分别保存，启用后显示对应配置。

向量服务可选择 OpenAI、DashScope、Ollama 或自定义兼容接口。OpenAI 与 DashScope 提供文本向量模型建议及可修改的默认地址；默认选择 1024 维，并在请求中发送维度，旧版固定维度模型则切换为 1536 维。可自定义模型 ID 和地址；自定义模型应按服务商的维度及接口说明配置。更换模型、地址或维度后需重建向量索引。API Key 输入框使用普通文本输入以避免浏览器误判为网站密码，输入时请注意屏幕可见性。

应用自身不要求安装 Python；如果 Agent 的命令或 MCP 服务需要运行 Python 脚本，仍需另外安装 Python 并配置 PATH。浏览器工具及其他 MCP 服务也可能要求额外的运行环境。

这是开发候选包，尚未完成干净系统的安装、升级、卸载验证和代码签名，也未完成设计文档中的所有供应商兼容选项与端到端功能验证。当前桌面传输单次请求上限为 16 MiB；模型级图片、工具、流式兼容配置及连接测试仍待完善。不要把候选包视为正式的 Desktop 2.0 发布版。

内置供应商复用项目的模型目录和协议适配；自定义供应商使用 OpenAI Chat Completions 兼容接口，思考档位按 `reasoning_effort` 发送，不支持自定义请求体映射。选择“无认证”时模型请求不会发送 Authorization 请求头。配置变更需要重启 Desktop。实际外部模型服务、记忆重建、浏览器操作、MCP、升级和卸载尚未做完整端到端验收。
