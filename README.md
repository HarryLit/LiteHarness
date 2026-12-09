# LiteHarness

一个基于 Python、LangChain 和 LangGraph 的 AI Agent，支持网页与命令行交互、图片输入、会话持久化、工具调用、文件编辑与代码运行。架构与后续功能规划见[开发路线](docs/开发路线.md)。

## 仓库结构

| 目录 | 职责 |
| --- | --- |
| `apps/cli` | 现在的 Python 命令行应用 |
| `apps/api` | FastAPI 接口、任务执行与会话管理 |
| `apps/web` | React、TypeScript 和 Vite 聊天页面 |
| `packages/agent-core` | 供 CLI 和 FastAPI 共用的 Python 包，使用 `src` 布局 |

Web 应用通过 HTTP 调用 API。CLI 和 API 都直接导入 Python 核心包。根目录的 `.env` 供 Python 应用读取。

## 启动 Web 应用

先按下方安装命令准备 Python 环境与 `.env`。前端建议使用 Node.js 24。在项目根目录安装前端依赖。

```powershell
npm.cmd ci
```

打开两个终端，分别启动后端与前端。

```powershell
# 终端一，FastAPI
.\.venv\Scripts\python.exe -m uvicorn apps.api.main:app --host 127.0.0.1 --port 8000

# 终端二，React 开发页面
npm.cmd run dev:web
```

访问 `http://127.0.0.1:5173`。开发页面将 `/api` 代理到本机的 8000 端口。模型密钥由后端读取，浏览器接收聊天内容与执行事件。

页面支持新建与切换对话、流式回答、思考内容展开、工具参数与结果查看、多图片选择与粘贴，以及停止任务。图片支持 PNG、JPEG、WebP、GIF，每张大小上限 10 MB。所选模型需要支持图片输入及所需的工具调用能力。

输入框会随内容增高，支持批量选择、拖拽和粘贴多张图片，继续添加会追加到列表，每张均可单独预览或移除。模型名称显示在输入框下方，图片达到大小上限时才提示。文字草稿按会话保存在当前浏览器，附件在当前页面内随草稿切换，刷新后需重新选择图片。发送失败时恢复文字与全部附件，重新发送由用户明确触发。消息的“编辑后发送”会将文字和全部图片载入输入框，修改后作为新消息发送。

点击输入框下方的模型名称打开选择弹窗：选择 OpenAI、DeepSeek 或阿里云百炼后，直接展示该提供商的模型列表。思考强度使用封装的原生滑块，圆角轨道高 26px、圆形滑块直径 30px；拖动连续跟手，松开后以动画吸附到最近档位，仅在右侧显示大写的选中档位，模型默认档位标注「默认」，不再单列默认档位。各型号默认值及官方来源维护在 `providers.yaml` 的 `thinking_default` / `thinking_default_source`；首次使用和旧 `auto` 选择落到实际默认值，已保存的有效档位保持不变。支持思考预算的模型可改为自定义 Token 数，不支持推理设置的模型不展示滑块。点击「应用」后用于下一次发送，当前任务继续使用原配置。选择按当前浏览器的会话保存，刷新后恢复；不会改写 `.env` 或影响其他会话。

模型目录维护在 `providers.yaml` 的 `providers.<provider>.models`，包括显示名、图片能力、接口协议、思考参数及兼容别名。当前预置 13 个常用型号：OpenAI 的 GPT-6.2 Sol/Astra、GPT-6.1 Terra、GPT-4.1；DeepSeek Flash/V4 Pro；百炼的 Qwen4 Max、Qwen3.8 Max/Flash、Qwen Plus/Flash、Qwen3 VL Plus、Qwen Max。是否可实际调用仍取决于账号权限和所用地域。

切换提供商时，后端分别读取 `OPENAI_API_KEY`、`DEEPSEEK_API_KEY`、`DASHSCOPE_API_KEY`，支持在 `.env` 或系统环境变量中配置。原 `.env` 的通用 `MODEL_API_KEY` 和 `MODEL_BASE_URL` 只用于原提供商，不随切换发送给其他提供商。密钥不会返回前端。未配置密钥的提供商仍可浏览型号，应用按钮会提示配置。

流式回复只在阅读位置接近底部时跟随。上翻历史或展开工具详情会暂停跟随，可用“回到最新”继续阅读新内容。回复、代码、工具参数和结果分别提供复制操作。Markdown 支持表格和任务列表，外部链接在新标签页打开。

侧栏提供标题搜索、日期分组、重命名与折叠，当前会话可导出消息正文、图片和工具结果为 Markdown。切换会话会保留正在生成的内容和未发送草稿，不同会话可独立执行任务。`Ctrl/⌘ + K` 聚焦会话搜索，`Ctrl/⌘ + Shift + O` 新建对话，`Escape` 关闭弹窗并恢复焦点。

交互设计参考了 [assistant-ui 的视口与自动滚动机制](https://www.assistant-ui.com/docs/primitives/thread)、[LibreChat 的消息操作](https://www.librechat.ai/docs/features/message_actions)和 [Open WebUI 的输入组件](https://github.com/open-webui/open-webui/blob/main/src/lib/components/chat/MessageInput.svelte)。

会话信息保存到 `data/threads.sqlite`，LangGraph 状态保存到 `data/checkpoints.sqlite`。刷新页面只加载历史，重启后端后可继续原会话。重启时尚未结束的任务会标记为中断，后续请求会修复未配对的工具消息。单个会话同时执行一个任务，当前后端按单进程方式运行。

Web 后端在等待模型时每约 50 ms 检查停止标记，无需等新 token 或完整响应；迟到的响应不会更新检查点或启动工具。停止会结束本轮等待，服务商侧计算和在途 HTTP 请求仍可能继续，直到返回或触发客户端超时。在 `.env` 中用 `MODEL_MAX_CONCURRENT_REQUESTS` 设置本进程最大在途模型请求数，默认 4，按本机资源与服务商额度调整，重启后生效。已取消但未返回的请求仍占名额；名额满时明确报错，不无限排队。关闭后端时会等待这些请求退出。已开始的工具调用仍由自身超时控制。关闭页面或断开聊天响应流会请求停止任务，已完成的工具操作保留实际结果。

当前单进程的所有执行图共用一个 `SqliteSaver`，其内部锁串行化检查点读写；会话元数据使用独立的锁，检查点连接的锁等待超时为 30 秒。不要通过多个独立 saver 包装同一个连接，部署多进程前需要重新设计运行状态协调。

CLI 和 Web 后端默认发送完整上下文，不按固定轮数或字符数静默裁剪。超过 20000 字符的工具结果保存到 `workspace/.tool-results/`，上下文保留预览和绝对路径，Agent 可用 `read_file` 按需读取；Web 历史归档保留完整工具结果。

新上传图片保存在 `data/attachments/`，检查点只保存附件 URL，调用模型前才读取并编码。首次升级时，从各会话最新检查点迁移历史记录及已有 base64 图片；图片迁移成功后仅保留转换后的检查点。模型请求日志仍保留实际请求体，可能包含图片 base64。

聊天展示记录独立保存在 `data/history.sqlite`，历史接口默认每页 50 条，页面可加载更早消息，导出包含完整归档。任务结束及升级归档后，每个会话最多保留 3 个执行检查点，清理对应旧写入记录；SQLite 可复用释放的页，不保证数据库文件立即缩小。模型执行及用量查询仍读取当前执行上下文，主动摘要可以缩短它。

## Skills、任务进度与 MCP

复杂任务可使用 `update_task_plan` 建立步骤清单，页面按执行轮次显示待处理、进行中、已完成和未完成；简单问题不强制建清单。状态来自模型显式更新与工具验证，不估算百分比。清单保存在 `data/threads.sqlite` 的 runs 表，刷新及摘要后仍可查看；停止、失败或后端重启时，尚未确认的步骤标记为未完成。CLI 同样打印计划更新。

`skills/<id>/SKILL.md` 使用 YAML frontmatter 的 `name`、`description` 和 Markdown 正文描述方法。启动时加载目录快照，仅向模型提供名称与简介，模型按需调用 `read_skill`。示例包括修复脚本、调查库并保存示例。单项上限 32 KiB，最多扫描 50 项，禁止越界路径；更新后重启。Skill 不会自动执行代码或增加权限。

本地 MCP 为可选功能。将模板复制为本地配置后重启 CLI/后端：

```powershell
Copy-Item mcp.example.json mcp.json
```

模板使用当前 Python 解释器运行 `examples/mcp_documents_server.py`，提供列出本地文档标题的只读工具。`mcp.json` 不纳入 Git。配置支持 command、argv args、cwd、timeout_seconds、显式 env 和 env_from 环境变量白名单；`${PYTHON}` 是当前解释器的受控占位符，其他参数不经过 shell 展开。最多 8 个 stdio 服务、每服务最多 100 个工具/20 页。

使用官方 MCP SDK 2.3.0 与 LangChain StructuredTool 适配，保留并校验参数 JSON Schema，工具名附服务前缀与稳定哈希。每次发现或调用启动独立会话，退出回收进程；**不保持跨调用的服务状态**。超时/停止通过协作取消退出，允许额外的 SDK 有界清理时间；不自动重试。服务发现失败不影响本地工具，修复配置后重启。协议只接入工具文字与结构化 JSON，其他类型明确提示不支持，不自动读取资源。远程 HTTP/OAuth 尚未实现。

Web 的「设置 → Skills」支持新增、编辑、启用/停用和删除任务方法；「设置 → MCP」支持管理本地服务命令、逐行参数、工作目录、超时和环境变量，并查看当前加载状态及工具列表。保存写入本地文件，页面会提示重启后端生效；CLI 也需重新启动。停用 Skill 使用目录中的 `.disabled` 标记，内容继续保留。删除 Skill 只删除 `SKILL.md` 和停用标记，其余辅助文件保留。MCP 配置保存时不会启动服务，工具发现发生在后端下次启动时。

`GET /api/capabilities` 提供 Skill 目录、发现错误和 MCP 启动发现状态，不返回命令、参数或环境值。MCP stderr 保存在 `data/mcp.stderr.log`，可能包含服务自己的诊断内容，仅供本地检查。完整设计和审查记录见[联合实施方案](docs/阶段7-8联合实施方案.md)。

## 项目与会话归属

侧栏只分“项目”和“对话”，不按日期分组。“对话”按更新时间列出所有会话（包括项目内会话）；“项目”点击文件夹名称展开，不显示额外箭头，右侧三点菜单提供重命名、编辑与打开目录。创建/编辑使用独立的项目名称和源文件夹面板，不包含记忆模式选项。可添加多个文件夹，第一个默认是主要文件夹；点击“设为主要”将选中项移到第一位，顺序持久化保存。移除绑定不删除磁盘内容。

本机访问可用原生文件夹选择器（`POST /api/folders/pick`），项目菜单“在资源管理器中打开”只打开主要文件夹；原生窗口不可用时转为网页目录。远程访问显示“打开文件目录”，并在创建/编辑时输入服务器上的绝对路径，不会在后端弹出原生选择窗口。网页目录模块 `apps/api/project_files.py` / `ProjectFiles.tsx` 支持切换项目根目录、子目录浏览、UTF-8 文本预览（上限 256 KB）和文件下载，只访问项目绑定目录，拒绝越界路径和链接；列表每次最多显示 1000 项。

`GET /api/files/environment` 结合连接来源地址、后端本机网卡地址、浏览器 Host/Origin/Referer 和代理转发头判断本机/远程，无法确认时按远程处理；原生操作接口在后端再次校验。开发代理已开启来源转发；部署反向代理时也须正确转发真实客户端地址与浏览器访问 Host。仅靠 HTTP 无法绝对区分 SSH 端口转发等把远程伪装成本机的情形，因此本机菜单也保留“打开文件目录”，此类访问应选择网页目录。

侧栏顶部右侧的搜索图标或 `Ctrl+K`（macOS 为 `⌘K`）打开磨砂全局搜索弹窗，背景使用 100px 模糊。当前类别为“对话”，跨所有项目搜索标题与用户/助手正文；空查询展示最近对话，支持上下键选择、Enter 打开、Esc 关闭。

文件操作位置按以下规则确定：

- 默认项目（固定 ID：`default`）：使用现有 `workspace/`，所有对话均归属某个项目。
- 项目未绑定本地文件夹：自动创建 `project-workspaces/<项目ID>/`，与默认 workspace 分开。
- 项目绑定文件夹：使用绑定的一个或多个目录，默认相对路径基于第一个文件夹。

输入框下方可选择新对话的项目，紧凑展示文件夹名称或数量，不显示悬浮提示；项目选择不显示边框与背景，未绑定文件夹（工作目录为 `project-workspaces/<项目ID>`）时不展示该 ID。首次请求被接受后，后端持久化文件夹快照并锁定项目（失败、取消也锁定），移除原会话右键“调整项目”入口。项目后续修改只影响尚未交互的对话，已有对话继续使用自己的文件夹快照；旧会话在升级时补齐快照。

系统提示词列出项目 ID、名称、允许文件夹及输出位置规则。`write_file` 和 `replace_text` 必须传入 `folder`，明确选择允许的根目录；读取、搜索及写入工具验证解析后的真实路径，拒绝 `..`、越界绝对路径及链接越界。长工具结果保存在对应工作文件夹的 `.tool-results/`。文件夹不存在时提示错误，不回退到其他项目目录。

`run_command` 校验 cwd 在允许目录内，并通过系统指令要求命令及子进程遵守同一范围。此校验不是操作系统沙箱，任意脚本和第三方 MCP 服务仍以宿主权限运行；不能宣称具备进程级文件访问隔离。作用域模式不提供可绕过 Windows 路径校验的 WSL 工具。

项目、会话和运行记录保存在 `data/threads.sqlite`，稳定的 `project_id` 不受改名影响。运行记录保留启动时项目 ID；历史未归属会话及运行记录在升级时迁入默认项目，保留原工作目录快照和聊天内容。项目记忆与全局记忆按范围隔离，CLI `--project-id <项目ID>` 使用同样的文件夹规则，项目已绑定目录时优先于 `--workspace`。当前不提供项目删除。

## 上下文管理与长期记忆

输入框下方左侧显示「已使用 xx tok / xx tok」，入口和弹窗的用量统一以 K（千）、M（百万）缩写显示，精确整数保留用于计算和设置编辑。数值为输入上下文估算，窗口未知时显示「未配置」。点击打开上下文管理弹窗，点击外部、再次点击入口或按 ESC 关闭，提供：

- 消息数、图片数、输入 token 估算、工具定义开销、输出预留，以及服务商已返回的最近一次实际用量。文本按通用规则估算，图片暂按每张 1024 token 估算，不等同于服务商的实际计费。
- 最近 20 次对话模型请求（包括工具循环）的实际输入、输出、缓存命中、未命中与命中率，按请求对应的厂商和模型展示。支持 OpenAI Chat Completions / Responses、DeepSeek、通义千问的响应字段；支持的厂商启用流式用量返回。缓存未返回显示「未返回」，与命中 0 区分；历史未记录的数据无法补算。统计随聊天归档保存，主动摘要与重启后仍可查看；命中缓存不会减少上下文占用。只有模型实际返回统计时才能获知命中情况。
- 当前 3 家供应商的 13 个模型均已在 `providers.yaml` 写入官方 `context_window`、`max_output_tokens`、来源链接与核验日期。新会话也显示用量和窗口。窗口默认模型最大值，通过滑块调节：4k = 4096 token，最低 8k，每档 4k，末尾不足 4k 并入前一档，最后一档精确到官方上限；后端同步校验。按提供商和模型保存，旧的任意窗口会对齐最近档位，旧空窗口回退到官方上限。
- 输出预留默认模型最大输出，使用最低 4k、4k 步长的滑块调低；「恢复模型默认」恢复最大窗口与最大输出预留。已有显式保存的预留继续保留，超过新上限时限制到上限。窗口小于等于输出预留时，预留自动下调为窗口减 4k；输出滑块仅提供低于当前窗口的档位，后端及旧设置读取也执行相同约束。预留只用于估算，不修改实际生成参数，也不自动裁剪上下文。Qwen4 Max 的最大值按思考模式计入思考与输出，非思考模式限制见配置说明。自定义且未录入限制的模型仍需要补充配置。
- 「生成摘要预览」调用所选模型，保留目标、路径、来源和未完成事项；点击「应用此摘要」后替换旧轮次，保留最近一个完整用户轮次及配对工具结果。原始记录仍可查看和导出。继续聊天会让旧预览失效，运行中不能摘要。

点击侧栏底部「设置」或聊天顶部的设置图标，进入独立的「设置 → 长期记忆」页面（`#/settings`），无需先创建会话。页面支持开关、搜索、添加、编辑与确认删除记忆，显示更新时间。刷新会保留设置页，返回对话保留当前会话和草稿，手机侧栏也提供入口。

长期记忆使用 **Mem0 OSS 2.2.1**。设置页只有一个开关。开启后同时支持按要求保存和从新对话主动收集。关闭后停止聊天中的记忆读写，取消未开始的候选，已有内容仍可管理。

在聊天中说「请记住：代码示例优先使用 Python」「把代码语言偏好改为 Java」「忘记代码语言偏好」，主模型根据本轮原话选择记忆操作，后端检查证据和作用域后执行。设置页按事实、原话或 Mem0 记忆 ID 搜索，也可展开查看来源。

主聊天模型按本轮用户要求调用记忆工具。新增直接交给 Mem0（`infer=False`），普通聊天不额外调用意图判断模型。自动模式允许主模型提交原文候选，本轮成功结束后由后台提取。全局与各项目分别保存，设置页显示分类和来源。手动添加时可以选择多个项目；不选项目时保存为全局。编辑时可增删关联项目。

当前应用是单机单用户。全局与各项目映射成不同的 Mem0 实体，写入、提取、搜索和按 ID 管理均检查范围。核心记忆在每轮开始时按 ID 加载，普通聊天无需记忆向量检索。设置页手动输入的记忆直接进入核心层。聊天工具保存的一般记忆由助手按需调用 `search_memory`，项目会话只查全局与本项目，默认项目只查全局。当前要求优先，同一事项优先采用本项目约定。参见[核心记忆升降规则](docs/核心记忆升降规则.md)。

正文与向量保存在 `data/mem0/qdrant/`，Mem0 历史在 `data/mem0/history.sqlite`；`data/memory.sqlite` 保存模式、任务、ID 引用和来源关联。首次使用迁移旧偏好前生成 `data/memory.pre-mem0.sqlite`，逐项核对后移除旧活动正文，不长期双写。备份需覆盖整组数据。更换向量模型/维度会被阻止，需先导出并迁移。

提取和路由默认复用 `MODEL_PROVIDER`、`MODEL_NAME`、`MODEL_API_KEY`、`MODEL_BASE_URL` 和 `MODEL_THINKING`，仍可通过 `MEMORY_LLM_*` 单独覆盖连接。记忆与资料库共用 `EMBEDDING_*`。设置 `EMBEDDING_PROVIDER=ollama` 可连接本机已运行的 Ollama，默认模型为 `bge-m3`。也可选择 `openai`、`dashscope` 或 `custom`，完整参数见 `.env.example`。DeepSeek 可以用来聊天，但其官方 API 不提供 Embedding。

旧的 `MEMORY_EMBEDDING_*`、`LIBRARY_EMBEDDING_*` 需要迁移到同一组 `EMBEDDING_*`。全留空时，资料库使用本地 BM25，Mem0 暂不可用。切换向量模型并重启后，分别在资料库和「设置 → 长期记忆」更新索引。记忆索引更新会保留记忆 ID 和原有内容，成功后才切换到新索引。选用远程向量接口时，记忆和资料片段会发送到该接口。CLI 经 `MEMORY_SERVICE_URL` 共享 Web 后端，避免两个进程打开同一个本地 Qdrant 目录。

任务状态显示待处理、处理中、完成、失败与需核对。超时或崩溃后的不确定写入不会盲目重放；“核对结果”只读取实际记录。遗忘会先隐藏条目、等待在途操作并取消同范围较早的待处理自动任务，再删除核实；每个收集任务使用独立的 SDK 内部消息范围，防止旧内部消息被再次提取。遗忘长期记忆不等于删除聊天、摘要、Mem0 历史、日志或备份。详细边界见[记忆系统完善方案](docs/记忆系统完善方案.md)。

CLI 提供 `/context` 查看用量、`/memories` 列出偏好、`/compact` 生成摘要预览、`/compact-apply` 应用；应用前把原上下文保存到工作目录的 `.history/`。CLI 窗口未知时只显示用量估算。

生产构建可直接由 FastAPI 提供页面，构建完成后重启后端并访问 `http://127.0.0.1:8000`。

```powershell
npm.cmd run build
```

主要接口如下。

| 接口 | 功能 |
| --- | --- |
| `GET /api/search/threads?q=...` | 跨项目搜索对话标题和聊天正文，空查询返回最近对话 |
| `GET/POST /api/projects`、`PATCH /api/projects/{project_id}` | 项目列表、新建与编辑（name、folders） |
| `GET /api/threads?project_id=...` | 筛选指定项目；默认项目 ID 为 default，省略返回全部 |
| `GET /api/health` | 后端状态和当前模型 |
| `GET /api/models` | 提供商、模型、思考选项及默认选择，不返回密钥 |
| `POST /api/threads` | 新建会话，可传 JSON `{"project_id":"..."}`，省略或 null 归属默认项目 |
| `GET /api/threads` | 会话列表与任务状态 |
| `PATCH /api/threads/{thread_id}` | 可更新 title 或 project_id；仅首次交互前可更新 project_id，null 归属默认项目 |
| `GET /api/threads/{thread_id}/messages?limit=50&before=...` | 历史分页，返回 `next_before`，每页最多 200 条 |
| `GET /api/threads/{thread_id}/export` | 完整历史归档 |
| `GET /api/threads/{thread_id}/context?provider=...&model=...` | 所选模型上下文用量 |
| `PUT /api/context/settings` | 保存按模型区分的窗口和输出预留 |
| `POST /api/threads/{thread_id}/summary/preview` | 生成摘要预览，正文包含 provider、model、thinking |
| `POST /api/threads/{thread_id}/summary/apply` | 使用预览 token 应用摘要 |
| `GET /api/memories`、`PUT /api/memories/{key}`、`DELETE /api/memories/{key}` | 查询、保存、删除偏好；可传查询参数 project_id，省略为全局 |
| `GET /api/memory/settings`、`PUT /api/memory/settings` | 读取、保存长期记忆开关，正文为 `{"enabled": true}` |
| `GET /api/memory/status` | 查看记忆开关和任务状态 |
| `POST /api/memory/jobs/{id}/reconcile` | 对账不确定写入，只读核实，不重放新增 |
| `POST /api/memory/jobs/{id}/retry-delete` | 用户明确重试未核实的删除，不重放新增 |
| `GET /api/memory/recall` | 带范围与预算的相关记忆检索 |
| `POST /api/memory/requests`、`POST /api/memory/finish` | CLI 提交明确操作与本轮结束通知，共享后端记忆服务 |
| `POST /api/chat` | 提交 FormData，接收逐行 JSON 事件 |
| `POST /api/runs/{run_id}/cancel` | 停止指定任务 |

`POST /api/chat` 接收 `thread_id`、`message` 和可选的多值 `images` 文件字段（每张图片用 `FormData.append("images", file)` 追加），继续兼容旧的单图 `image` 字段。响应事件包括 `start`、`delta`、`message`、`tool_start`、`tool_end`，以及终止事件 `done`、`cancelled` 或 `error`。

可选字段 `model_provider`、`model_name`、`model_thinking` 指定本次任务的模型配置，不传时沿用后端默认值。后端校验型号、思考档位和图片能力，创建任务时固定模型实例。当前会话已有图片时，文字模型会给出切换模型或新建文字对话的提示。

## 联网搜索与网页阅读

在根目录的 `.env` 填入 `BOCHA_API_KEY`，或在启动 Python 进程的环境中设置同名变量。两处都有值时，启动环境优先。重启 CLI 或 FastAPI 后，可以发送「联网查找 Python 官方安装文档，附上来源链接」来试用。没有配置密钥时，其他工具和聊天仍可使用。

`read_webpage(url)` 使用 HTTPX 与 Beautiful Soup 提取普通 HTML 的标题及正文，返回请求 URL、实际来源 URL、正文长度与截断状态。默认返回 20000 字符，使用 `next_start_char` 继续读取，单次最多 50000 字符。响应解压后最多 2 MiB，单次网络操作超时 15 秒，最多跟随 5 次重定向；HTTP 失败、超时、非 HTML、空正文等通过工具错误回传，Agent 可尝试其他来源。该工具不需要博查 Key，不执行 JavaScript，不支持登录页面或 PDF 解析。

验收任务：「查找 HTTPX 的官方安装方法，实际阅读官方网页，把安装步骤和来源链接保存为 Markdown。」需要详细核实时先搜索再阅读正文，不能仅依据搜索摘要声称已经核实。

分发时只带空白的 `.env.example`，由用户填入自己的 Key。如果要给用户开箱即用的共享额度，由远程服务持有博查 Key，应用登录后调用该服务，由服务做限流和额度管理。[博查 Web Search 接口文档](https://docs.bocha.cn/api/web-search.md)

## 自动化验证

在项目根目录执行 Python 测试和前端构建。

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
npm.cmd run build
```

浏览器测试会启动独立的测试 API 与前端，使用模拟模型、真实 Agent 图与临时 SQLite 数据验证消息、工具、图片、刷新恢复、停止和手机布局。

```powershell
npm.cmd run test --workspace apps/web
```

Windows 默认使用已安装的 Microsoft Edge。其他系统先运行 `npm exec --workspace apps/web -- playwright install chromium` 安装测试浏览器，在 macOS/Linux 中使用 `npm` 替代 `npm.cmd`。

## 在 Windows PowerShell 中启动 CLI

在项目根目录执行以下命令。安装使用锁定的第三方依赖，并以可编辑模式安装本地核心包。

```powershell
if (-not (Test-Path -LiteralPath .venv)) { python -m venv .venv }
.\.venv\Scripts\python.exe -m pip install -r requirements-lock.txt -r requirements.txt
if (-not (Test-Path -LiteralPath .env)) {
    Copy-Item -LiteralPath .env.example -Destination .env
}
```

编辑 `.env`，填写 `MODEL_PROVIDER`。例如设置 `MODEL_PROVIDER=deepseek` 后，会自动使用 DeepSeek 的默认地址和模型。`MODEL_NAME` 可以留空，也可以填写你要使用的模型 ID 来覆盖默认模型。

密钥依次取自 `.env` 的 `MODEL_API_KEY`、系统的 `MODEL_API_KEY`、所选服务商的专属密钥变量（系统环境变量优先于 `.env`）。OpenAI 使用 `OPENAI_API_KEY`，DeepSeek 使用 `DEEPSEEK_API_KEY`，DashScope 使用 `DASHSCOPE_API_KEY`。自定义接口留空 `MODEL_PROVIDER` 时，使用 `MODEL_API_KEY`。

服务商配置维护在 [providers.yaml](packages/agent-core/src/liteharness/providers.yaml)，内置 `openai`、`deepseek` 和 `dashscope`。适配器在 [provider_adapter.py](packages/agent-core/src/liteharness/provider_adapter.py) 中将支持的字段转换为 `ChatOpenAI` 参数。

DashScope 默认使用北京地域的共享端点。要接入其他地域或专属端点，可填写 `MODEL_BASE_URL` 覆盖默认地址。自定义 OpenAI 兼容接口可以留空 `MODEL_PROVIDER`，直接填写 `MODEL_BASE_URL` 和 `MODEL_NAME`。服务商和基础地址都留空时，交由 SDK 选择地址，模型名仍需填写。

CLI 用 `.env` 中的 `MODEL_THINKING` 设置思考档位，Web 可在模型弹窗中选择。留空或 `auto` 使用模型级 `thinking.default`。模型级映射优先于提供商通用映射，模型名称未列入目录时继续使用提供商通用映射。系统中的同名环境变量优先于 `.env`。

| 型号 | 前端思考选项（另含默认） | 实际参数 |
| --- | --- | --- |
| GPT-6.2 Sol/Astra | low、medium、high、xhigh、max | Responses API 的 reasoning.effort |
| GPT-6.1 Terra | none、low、medium、high、xhigh、max | Responses API 的 reasoning.effort |
| GPT-4.1、Qwen Max | 仅默认 | 不发送思考参数 |
| DeepSeek Flash/V4 Pro | none、low、high、max | thinking.type 与 reasoning_effort |
| Qwen4 Max | none、low、high、xhigh | enable_thinking 与 reasoning_effort |
| Qwen3.8 Max/Flash | none、low、medium、xhigh | enable_thinking 与 reasoning_effort |
| Qwen Plus/Flash、Qwen3 VL Plus | none、minimal、low、medium、high、xhigh、max | enable_thinking 与 thinking_budget |

百炼预算型模型的档位是本项目对 token 预算的映射：minimal/low/medium/high/xhigh 对应 512/1024/4096/8192/16384，max 只开启思考并使用模型默认预算。它们不是服务商的原生 reasoning_effort 档位。支持原生 effort 的型号仅显示其实际档位，不同时发送 thinking_budget。DeepSeek 当前项目默认关闭思考，可在弹窗中选择具体强度开启。

CLI 的兼容别名维护在模型级 `thinking_aliases` 中，例如 DeepSeek 的 medium/xhigh 映射到 high。前端仅展示原生档位或明确标识的预算档位。OpenAI 当前 GPT-6 系列工具调用使用 Responses API；第三方服务仍使用 Chat Completions。非标准参数通过 extra_body 传递。

参数配置核对于 2026-12-02，来源为 [OpenAI 模型指南](https://developers.openai.com/api/docs/guides/latest-model)、[OpenAI 推理说明](https://developers.openai.com/api/docs/guides/reasoning)、[GPT-6.1 Terra](https://developers.openai.com/api/docs/models/gpt-6.1-terra)、[DeepSeek 模型列表](https://api-docs.deepseek.com/quick_start/pricing/)、[DeepSeek 思考模式](https://api-docs.deepseek.com/guides/thinking_mode/)和[百炼 Chat Completions 参数](https://help.aliyun.com/en/model-studio/qwen-api-via-openai-chat-completions)。来源与核对日期同时记录在 YAML 中。

CLI 实时显示服务商返回的思考文字或推理摘要，用 `<thinking>...</thinking>` 包围，在闭合标签后换行显示正式回答。服务商没有返回思考文字时直接显示回答。思考字段也可在响应日志中查看。

参数说明见 [OpenAI 推理文档](https://developers.openai.com/api/docs/guides/reasoning)、[DeepSeek 思考模式](https://api-docs.deepseek.com/guides/thinking_mode/) 和 [DashScope 深度思考](https://help.aliyun.com/zh/model-studio/deep-thinking)。

```powershell
.\.venv\Scripts\python.exe .\apps\cli\main.py
```

当前进程内支持多轮会话。输入 `/new` 清空当前会话历史，输入 `/exit` 退出。

CLI 的聊天循环位于 [main.py](apps/cli/main.py)。模型文字片段随到随显示，完整执行成功后将本轮消息加入当前进程的会话历史。

## Agent 执行流程

CLI 和 Web 后端统一运行 LangGraph 图，流程为 `model → tools → model`，模型无需工具时结束。`MessagesState` 追加模型与工具消息，完整历史保存在当前会话中。`/new` 清空 CLI 历史。工具的参数错误和执行异常会作为工具结果返回模型。

```powershell
# 启动 Agent
.\.venv\Scripts\python.exe .\apps\cli\main.py

# 调整每轮图执行步数上限，默认 20
.\.venv\Scripts\python.exe .\apps\cli\main.py --max-steps 10
```

输入“现在几点？再帮我计算 123 加 456”，观察真实的工具调用参数、结果以及模型后续回答。再输入“先算 123 加 456，再把结果加 789”，观察后一次调用使用前一次计算的结果。普通问候可以直接回答。`Ctrl+C` 退出程序。每轮达到图步数上限时会停止本轮，可以继续输入新任务。失败和中断的本轮消息会被舍弃。

当前采用同步执行。模型请求正在等待网络时，`Ctrl+C` 可能需要等待当前请求返回或触发超时后退出。

`--max-steps` 按图执行步骤计数，模型节点和工具节点各占一步。

[graph.py](packages/agent-core/src/liteharness/graph.py) 提供统一的 `create_agent_graph` 工厂，CLI 和 Web 后端复用同一组[工具定义](packages/agent-core/src/liteharness/tools/__init__.py)。节点完成与工具事件同时写入当前启动日志目录中的 `agent.log`。

在项目根目录运行本地验证，测试使用模拟模型 HTTP 响应并执行真实工具。

测试脚本位于 `tests/test_agent.py`，覆盖 LangGraph 执行流程的工具调用、分片参数、多轮与新会话、错误恢复、步数上限、流式思考与回答、中断，以及 API 和工具日志内容。测试使用临时目录和测试密钥，可离线重复运行。

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

## 文件与编程工具

CLI 和 Web 后端共用以下工具，模型可根据任务组合调用。

用户询问当前位置时，`get_approximate_location_by_ip` 通过 [GeoJS](https://www.geojs.io/docs/v1/endpoints/geo/) 免费 HTTPS 接口估算城市、省份、国家和时区，无需配置密钥。CLI 和本机 Web 使用网络出口，远程 Web 使用后端识别到的客户端公网 IP。反向代理部署需由受信任的代理转发客户端地址，并在 Uvicorn 配置 `--forwarded-allow-ips` 为代理地址。远程请求只有内网地址时，助手会询问城市。查询时 GeoJS 会收到用于定位的公网 IP，返回给助手和会话的是粗略位置，VPN 和代理可能影响结果。

| 工具 | 能力 |
| --- | --- |
| `list_directory` | 列出目录直属文件与子目录 |
| `read_file` | 读取 UTF-8 文本，支持行号范围，默认最多 200 行和 20000 字符 |
| `write_file` | 创建或覆盖 UTF-8 文件，自动创建父目录 |
| `replace_text` | 精确替换文本，检查匹配数量，默认要求出现一次 |
| `search_text` | 递归搜索字面关键词，返回文件、行号和匹配行 |
| `run_command` | 运行命令，返回退出码、stdout、stderr、超时与截断标记 |

相对路径以 `workspace/` 为基准，工具也接受绝对路径。CLI 启动时会告诉模型实际工作目录。可通过启动参数选择其他目录。

启动时会列出操作系统、启动 CLI 的 Shell、检测到的 Shell 程序、推荐 Shell、Python 解释器与版本、进程当前目录及工具工作目录。同一份信息会加入系统提示词，并在 `/new` 后继续提供给模型。启动 Shell 通过父进程链识别，检测不到时标记为“未检测到”，并根据操作系统与检测到的程序推荐 Shell。PATH 检测表示找到了对应程序，具体版本和执行能力可通过命令工具进一步查询。

```powershell
.\.venv\Scripts\python.exe .\apps\cli\main.py --workspace .\workspace\practice --max-steps 30
```

命令使用参数列表，例如 `["python", "main.py"]`，其中 `python/python3` 自动使用当前虚拟环境的解释器。需要 PowerShell 语法时，使用 `["powershell", "-NoProfile", "-Command", "命令"]`。Python 子进程使用 UTF-8 输出。默认超时 30 秒，可按次设置 `timeout_seconds`。过长的 stdout 和 stderr 各保留头尾最多 8000 字节。

Windows 超时清理使用 `taskkill` 结束进程树，若系统权限阻止该操作，则退回结束直接启动的进程。文件写入先保存到同目录临时文件，成功后替换目标。文本替换会保留现有换行符，匹配数量不符合预期时返回错误。

可以尝试“创建一份 CSV，写 Python 脚本按类别汇总成 JSON，运行脚本并读取 JSON 检查结果”，以及“读取并运行 broken.py，根据实际报错修复，然后再次运行确认”。任务生成的工作文件保存在 `workspace/` 下，该目录已加入 Git 忽略列表。

`tests/test_file_and_command_tools.py` 验证文件读写、替换、搜索、命令退出码、中文输出、长输出截断和超时子进程清理，并通过 Agent 运行生成汇总脚本及修复脚本的完整流程。进程树清理测试需要运行环境允许结束自身创建的子进程。

## WSL 命令工具

Windows 检测到 `wsl.exe` 时，会注册 `run_wsl_command`，并在启动环境提示中告诉模型如何使用。它在指定 Linux 发行版中执行参数列表形式的命令，支持 `distribution`、Linux 路径形式的 `cwd` 和 `timeout_seconds`。

默认发行版选择 `Ubuntu`，默认 Linux 工作目录是 `~`。工具显式传入发行版名称，可以通过 `distribution` 覆盖为其他已安装的发行版，例如 `RockyLinux`。

例如让 Agent “使用 WSL 的 Ubuntu，在 `/mnt/f/github/LiteHarness/workspace` 执行 `uname -s` 和 `python3 --version`”，对应的工具参数如下。

```json
{
  "command": ["bash", "-lc", "uname -s; python3 --version"],
  "distribution": "Ubuntu",
  "cwd": "/mnt/f/github/LiteHarness/workspace",
  "timeout_seconds": 30
}
```

WSL 中的 Python 使用该发行版自己的环境。Linux 端使用 GNU `timeout` 管理命令执行时间，Windows 侧额外保留 5 秒供启动和清理。返回字段与 `run_command` 一致，并包含发行版名称及 Windows 工作目录 `host_cwd`。Linux 超时退出码 124、137 按超时处理。WSL 的 UTF-16 诊断信息会自动解码。

工具接入和参数映射通过 `tests/test_wsl.py` 离线验证。实际运行需要安装相应的 WSL 发行版及 GNU `timeout`。WSL 命令格式参见 [Microsoft 官方说明](https://learn.microsoft.com/en-us/windows/wsl/basic-commands)。

## LLM 请求日志

CLI 每次启动会在仓库根目录创建一个日志目录，例如 `api_logs/20261201_1554591234/`。一次 HTTP 调用对应 `001_req.json` 和 `002_res.json`，下次调用从 `003_req.json` 继续。终端仍实时显示流式文字，响应日志在流结束后保存合并后的 JSON。在 `.env` 中设置 `API_LOG_SSE=true` 可以改为保存原始 SSE。若连接失败且服务端没有返回 HTTP 响应，只会有请求文件。

请求文件包含发送给模型的对话内容，日志只记录 HTTP 正文。`api_logs/` 已加入 Git 忽略列表。


### 会话累计用量与模型请求账本

上下文弹窗的缓存命中率按当前会话全部模型请求累计：`累计命中 token / 累计输入 token`。包含普通回复、工具循环、SDK 实际重试和摘要预览调用。缺少缓存字段时界面按未命中计算，后台 `cached_tokens=NULL`、`cache_status=unknown`，区别于厂商明确返回零。输入或输出用量也缺失时，不虚构计数，页面提示累计值不完整。

`data/model_requests.sqlite` 保存两类数据：`session_usage` 是每会话的持久累计状态，读取只做主键查询；`model_requests` 保存每次实际 HTTP 尝试的明细。请求新增或用量修正时，通过同一事务更新该记录和会话计数差值，重复更新不会重复累计，不在每次查看时扫描请求表求和。停止等待后后台返回的用量继续归属原会话，重启将尚未完成的请求标记为中断。删除会话同步删除账本，并阻止迟到响应重新创建已删除会话的数据。

每条 HTTP 记录保留调用关联、供应商、模型、时间、状态、URL、HTTP 方法、请求/响应头，以及完整请求正文、原始响应字节与解码后的正文。流式响应保留原始 SSE，压缩响应同时保留压缩字节；日志合并是否成功不影响保存与用量提取。认证头和 Cookie 使用脱敏占位符，不重复保存凭据。没有响应或只收到部分流时明确记录缺失/未完整状态，不伪造完整报文。测试注入等非 HTTP 模型按 `capture_source=model` 保存模型层参数/结果，不能冒充原始 HTTP 报文。

旧会话仅一次性迁移已归档用量，标记 `historical_incomplete`；旧数据没有保存的原始报文与调用无法补齐。会话累计不会因摘要、分页或检查点清理而清零。弹窗每 1.2 秒读取轻量累计接口；明细仅在需要追溯时查询：

- `GET /api/threads/{thread_id}/usage`：会话累计状态。
- `GET /api/threads/{thread_id}/model-requests?offset=0&limit=20`：分页请求目录，不加载正文。
- `GET /api/threads/{thread_id}/model-requests/{request_id}`：该次完整明细；正文字段以 Base64 无损返回。

累计状态用于会话缓存统计，输入框旁的上下文用量仍表示当前上下文容量占用，两者独立。

成功应用上下文压缩后，聊天时间线会新增「compact 已经压缩」记录；点击可查看该次实际应用的摘要。每次压缩保留独立记录，刷新、重启和后续压缩不会覆盖旧摘要；只生成预览不会新增记录。记录参与聊天归档与导出，不作为额外用户/助手消息发送给模型。
