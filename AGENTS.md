# LiteHarness 开发指南

LiteHarness 是面向个人的 AI Agent 框架。修改前先确认需求涉及 Web、API、CLI 或共享核心，按功能所在层维护代码。

## 代码位置

- `apps/web` 是 React、TypeScript 和 Vite 前端，负责聊天、项目、资料库和设置页面。
- `apps/api` 是 FastAPI 后端，负责会话、任务执行、数据持久化和前端接口。
- `apps/cli` 是 Python 命令行入口。`packages/agent-core/src/liteharness` 提供 Web 后端和 CLI 共用的模型适配、工具、记忆与检索逻辑。
- `tests` 是 Python 测试，`apps/web/tests` 是 Playwright 测试，`docs` 保存设计与开发说明。

## 本地开发

使用 Python 3.12 或更高版本，前端建议使用 Node.js 24。在仓库根目录用 PowerShell 安装依赖。

```powershell
if (-not (Test-Path .venv)) { python -m venv .venv }
.\.venv\Scripts\python.exe -m pip install -r requirements-lock.txt -r requirements.txt
npm.cmd ci
```

首次启动时参考 `.env.example` 配置 `.env`，保留已有本地配置。分别在两个终端启动后端和前端。

```powershell
# 后端，端口 8000
.\.venv\Scripts\python.exe -m uvicorn apps.api.main:app --host 127.0.0.1 --port 8000

# 前端，端口 5173，/api 代理到后端
npm.cmd run dev:web
```

## 通用开发约定

- 改动前查看 `git status --short`、相关实现和测试。保留工作区已有改动，避免顺手格式化、重命名或重构无关代码。
- 延续相邻代码的命名和组织方式，优先复用现有接口和工具。只有现有方案无法满足需求时才引入新依赖或抽象。依赖变更时同步更新对应锁文件。
- 修复缺陷时先定位触发条件，从实际入口验证修复。现有测试无法覆盖该缺陷时，补充能复现它的回归用例。失败应给出可定位的错误信息，避免静默忽略异常。
- 修改公开接口、配置默认值或持久化结构时，检查现有调用方和旧数据。用户操作或配置方式发生变化时，同步更新对应文档或示例配置。
- 交付前检查最终差异和临时产物，说明实际执行的验证及未验证的内容。提交时按独立功能拆分，每个提交聚焦一个可单独审查的变更。

## 修改与验证

- 通用行为优先在共享核心实现。修改接口时核对 API 响应、前端类型及相关调用方。修改项目、记忆或资料库时，核对项目与全局范围、旧数据迁移和持久化行为。
- 按改动范围运行验证。后端测试用下面的 Python 命令。前端改动可以在仓库根目录构建，涉及页面交互时再运行相应的 Playwright 用例。

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
npm.cmd run build
# 以资料库为例，按实际改动替换测试文件名
npm.cmd test --workspace apps/web -- library.spec.ts
```

- Windows 上运行 Playwright 前需安装 Microsoft Edge。Playwright 会启动独立的本地测试服务，使用演示数据和端口 8001、5174。需要测试配置或外部服务时，优先使用模拟响应和合成数据。
- 凭据放在本机环境变量或 `.env`，示例配置只放空值或占位值。`.env`、本地 `mcp.json`、`data/`、`api_logs/`、`workspace/` 和 `project-workspaces/` 中的运行数据留在本地。公开截图使用演示数据。
- 日常开发走 `dev-cli`，发布分支是 `main`。用户要求发布时按功能 squash 合入 `main`，然后将 `main` 合回 `dev-cli`。旧开发历史保存在 `archive/dev-cli`。
