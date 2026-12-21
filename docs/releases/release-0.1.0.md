# LiteHarness 0.1.0 — 首个预览版

LiteHarness 是一个面向个人的 AI Agent 框架，支持通过对话使用工具、管理项目和资料，并结合长期记忆处理任务。

这是 LiteHarness 的首个预览版，提供 Windows Desktop 安装程序，同时支持 Web Server 和 CLI 运行方式。

## 主要功能

- **智能对话**：支持模型对话、图片输入和多轮任务执行。
- **工具调用**：支持联网搜索、文件操作和命令执行，并展示任务进度。
- **项目管理**：按项目组织对话和工作空间，支持对话置顶。
- **资料库与长期记忆**：管理资料和记忆，为任务提供相关上下文。
- **模型服务**：内置 DeepSeek、OpenAI 和 DashScope，Desktop 支持添加 OpenAI 兼容的自定义供应商。
- **Desktop 设置**：支持配置模型、博查搜索和向量服务，API Key 可使用 Windows 凭据管理器或环境变量。
- **权限控制**：默认使用工作空间权限，可按需切换到完全权限。

## 下载安装

在 Release 的 **Assets** 中下载 `LiteHarness Desktop_0.1.0_x64-setup.exe`，运行安装程序并按提示完成安装。

Desktop 客户端需要 Windows x64 和 WebView2 Runtime。应用本身无需单独安装 Python；如果使用的命令或 MCP 服务依赖 Python 或其他运行环境，仍需自行安装。

## 开始使用

1. 启动 LiteHarness Desktop。
2. 选择模型供应商，并根据需要配置 API Key 或对应的环境变量。
3. 创建对话，描述任务并开始使用。
4. 如需联网搜索或向量服务，可在设置页面分别配置。

Desktop 应用数据保存在 `%LOCALAPPDATA%\LiteHarness`。模型与服务设置修改后需要重启 Desktop。

## 预览版说明

这是首个预览版。Desktop 尚未完成干净系统上的安装、升级和卸载验证，也尚未进行代码签名；部分供应商兼容选项与端到端功能仍在完善中。

Web Server 和 CLI 的运行方式请参阅项目 README。
