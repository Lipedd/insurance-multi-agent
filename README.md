# insurance-multi-agent

基于黑马保险多 Agent 项目课程逐步实践的学习仓库。支持 Windows 本地开发，以及 Linux 虚拟机上 Docker Compose 运行完整版前后端；两者复用现有数据库。

本仓库记录真实学习进度；课程提供的前端作为配套使用，后端按章节逐步实现，不代表完整产品已完成。

## 完整版入口（2026-12-08）

- 虚拟机运行后打开 `http://192.168.150.101:8080`；旧版 80 端口项目保留。
- 登录后，首页和顾问页都可以进入“我的方案 / 订单 / 保单”。
- 账号 `demo` 对应原来的用户 1，历史会话和方案保留。首次将教程占位密码初始化为随机密码，凭据只保存在本机 `.runtime/demo-login.txt`，不进入 Git。其他用户可以注册。
- 登录使用密码哈希、短时 JWT、HttpOnly 刷新 Cookie、轮换刷新令牌和可注销的服务端会话；业务按真实用户隔离。
- 方案可查看、编辑；版本校验防止覆盖新修改。已有投保记录的方案保留，不允许直接改写。
- 产品详情与动态试算表单、报价有效期、创建/取消订单、幂等模拟支付、保单列表与详情已接通。金额来自服务端报价，投保状态、订单和保单同一事务提交。
- 只有 3 个产品有教程提供的试算模板，其余使用明确标注的通用演示模板。所有试算、支付和保单均为教学模拟，无真实扣款或保险效力。
- `/knowledge` 为管理员维护页，支持 PDF 上传归档、hash 扫描、持久化任务、失败后重试和移出索引。为了避免两份 PDF 冲突，只有虚拟机 Compose 实例开启维护 worker，本地开发实例只提供聊天检索。
- 重排链路失败后尝试同产品过滤下的 RRF 混合检索。评测脚本及 5 条真实条款回归样本位于 `agent-service/eval`，不将小样本结果当作线上准确率。
- 理赔办理和真实人工客服按本次约定不实现；原有只读理赔咨询保留。

详细启动、配置与验证说明见 [部署说明](deploy/README.md)。

## 当前进度

- 已完成：Python 项目初始化与 uv 依赖管理。
- 已完成：Pydantic Settings 配置加载、统一日志配置。
- 已完成：FastAPI 启动入口、`GET /health` 健康接口。
- 已完成：PostgreSQL 异步连接池、会话工厂与应用生命周期管理。
- 已完成第三章：产品 ORM 模型、响应 Schema、Repository / Service / Router 分层及依赖注入。
- 已完成：产品列表查询，以及按多个险种、最低保费条件和每类数量筛选推荐候选产品。
- 已完成第四章会话管理代码：创建、列表、重命名、删除及统一业务异常处理；使用 Bearer Token 确认当前用户，支持标题校验、归属校验和事务回滚。
- 已完成第六章第 1 节：PostgreSQL Checkpointer、独立 psycopg 连接池、FastAPI 生命周期管理及 Windows 事件循环兼容。Notebook 演示同一会话的记忆保存和读取。
- 已完成第六章第 2 节：保险顾问 Agent 初始化，配置模型、系统提示词和 Checkpointer，启动时创建并保存到 `app.state.agent`。
- 已接入基础对话接口：校验会话归属，调用 Agent，并通过 PostgreSQL Checkpointer 保存和恢复消息。
- 已完成 SSE 流式对话：通过 Agent v3 异步事件流发送文字增量，前端逐段追加显示；流内失败使用 error 事件提示。
- 已完成会话历史管理：读取最新 Agent 状态并返回用户与 AI 的文本消息；删除会话时同时清理全部 Checkpoint 和业务会话记录。
- 已完成保险查询工具：`query_candidate_products` 已注册到 Agent，使用独立 Session 复用 Day03 的候选产品查询 Service，将真实产品转换为 JSON 可序列化数据供模型使用。
- 已完成：RAG、主图与子 Agent 编排、人工确认保存方案，以及本次商城业务补齐。

## 目录

```text
agent-service/
  app/core/       配置与日志
  app/infra/      数据库基础设施
  app/agents/     保险顾问 Agent 的定义与初始化
  app/common/     ORM 统一基类与时间戳混入类
  app/modules/product/  产品查询业务
  app/modules/chat_thread/  会话业务
  app/modules/chat/  基础对话接口
  app/main.py     FastAPI 入口
  notebooks/      学习实验
  .env.example    配置模板
  pyproject.toml  Python 依赖声明
  uv.lock         依赖锁文件
frontend/         课程提供的 React + Ant Design 前端
```

`agent-service/src/agent_service` 是创建项目时生成的初始包，目前应用入口位于 `app/main.py`。

## 本地开发

准备 Python 3.14、uv、Node.js/npm，以及可连接的 PostgreSQL。当前数据库已按教程初始化；部署方式见 deploy/README.md，增量迁移由后端启动时执行。

### 后端

在 `agent-service` 目录执行：

```powershell
Copy-Item .env.example .env
# 编辑 .env，填写自己的数据库连接信息等配置
uv sync
uv run python -m app.main
```

接口文档地址：<http://127.0.0.1:8001/docs>。

当前启动流程会检查业务数据库连接，并初始化 PostgreSQL Checkpointer。两套连接地址均显式使用 `DB_NAME`；Checkpointer 使用独立的 psycopg 连接池，启动时自动创建或升级检查点表，正常关闭时释放连接。PostgreSQL 不可用时后端无法完成启动。

Windows 请使用上面的 `uv run python -m app.main` 启动命令，以启用 psycopg 所需的 `SelectorEventLoop`。学习用 Notebook 位于 `agent-service/notebooks/day06/1.PostgreSQL Checkpointer.ipynb`，按顺序执行，会调用两次配置好的模型。

### 已实现的产品接口

- `GET /api/v1/products`：可按 `category` 查询有效产品，按 ID 升序返回。
- `GET /api/v1/products/candidates`：必传 `categories`，支持重复查询参数传入多个险种；重复险种会去重。`premium_min` 可选，筛选产品最低保费严格小于该值的记录；`limit_per_category` 默认为 5，至少为 1。每个险种按最低保费升序、ID 升序选取，未设置保费筛选时空保费排在最后。

分类取值：`medical`、`critical_illness`、`accident`、`life`。候选产品查询只生成备选名单，尚未涉及 AI 推荐决策。

候选产品接口已连接现有 PostgreSQL 数据完成只读验证，覆盖多分类、数量限制、重复分类、保费边界、参数校验和原列表接口，共 12 项检查。

### 会话接口

`POST /api/v1/chat-threads`，请求头必传 `Authorization: Bearer <access_token>`。请求体示例：`{"title":"保险咨询"}`；传 `{}` 时标题默认为“新会话”。标题去除首尾空格后要求 1～200 个字符。成功返回 HTTP 200，包含 `id`、`title`、`created_at`、`updated_at`。

`GET /api/v1/chat-threads`，请求头同样必传 Bearer Token，无需请求体。返回该用户的会话数组，按更新时间倒序、创建时间倒序排列；无会话时返回 `[]`。

`PATCH /api/v1/chat-threads/{thread_id}`，请求头同样必传 Bearer Token，请求体与创建共用标题 Schema。成功返回 HTTP 200 和更新后的会话信息，包括刷新后的 `updated_at`。

`GET /api/v1/chat-threads/{thread_id}/messages`，请求头同样必传 Bearer Token。先校验归属，再通过 Agent 的 `aget_state()` 恢复最新状态，返回 `thread_id` 和按原顺序排列的 `messages`。仅保留有文本的用户消息与 AI 消息，过滤工具消息；新建且未聊天的会话返回空数组。会话不存在或归属不匹配，沿用项目已有的 HTTP 400 和 `CHAT_THREAD_NOT_FOUND` 错误。

`DELETE /api/v1/chat-threads/{thread_id}`，使用相同用户请求头，无需请求体；校验归属后调用 `adelete_thread()` 清理全部检查点及相关状态，再删除会话元数据。成功返回 HTTP 204 且响应体为空，不影响其他会话。

Checkpointer 和业务事务使用独立连接，不能保证跨两套写入的原子性：检查点清理失败会保留业务会话供重试；若检查点清理已成功但业务提交失败，业务记录可能仍在，而历史已经清空。

重命名和删除同时按会话 ID、用户 ID 查找，会话不存在或归属不匹配统一返回 HTTP 400：`{"code":"CHAT_THREAD_NOT_FOUND","message":"会话不存在或不属于当前用户"}`。格式非法的 UUID、标题或用户请求头返回 422。统一异常处理器只处理 `ApplicationError` 及其子类，意外程序故障仍属于服务器错误。

身份由登录令牌和服务端会话校验，忽略客户端伪造的 `x-user-id`。

在 `agent-service` 目录运行会话集成测试（需要可连接的 PostgreSQL 和已初始化的表）：

```powershell
$env:RUN_DATABASE_TESTS="1"
uv run python -X utf8 -m unittest discover -s tests -v
```

会话测试使用外层事务和保存点，结束后回滚业务测试数据；Agent/Checkpointer 使用测试替身验证过滤、调用和失败分支。17 组会话测试覆盖 CRUD、历史查询、消息过滤、归属校验和删除失败处理；另有 5 组真实 HTTP SSE 测试。已额外连接 PostgreSQL 验证多版本历史恢复、检查点和业务记录完整删除，以及其他会话不受影响。

### SSE 流式对话接口

`POST /api/v1/chat`，请求头必传 Bearer Token，请求体为 `{"thread_id":"已有会话的 UUID","message":"本轮消息"}`。先按会话 ID 和用户 ID 查询 `chat_threads`，不存在或归属不匹配时返回相同的 HTTP 400 JSON，不调用 Agent。校验在普通异步依赖中完成，早于 SSE 响应开始。

成功响应为 `text/event-stream`，`message` 事件携带 JSON 编码的文字片段；正常执行并保存检查点后发送 `done`（数据为 `[DONE]`），然后结束响应。流中途失败时发送 `error` 事件，不发送成功结束标记。前端使用 fetch 读取响应、按 SSE 边界解析并追加文字，遇到 error 显示错误。

相同 `thread_id` 会从 PostgreSQL 恢复历史，调用方只需发送本轮消息。身份由 Bearer Token 确认。可以在前端新建咨询后测试流式对话；刷新页面或切换会话时，前端通过历史接口重新加载用户与 AI 的消息。

### 前端

在 `frontend` 目录执行：

```powershell
Copy-Item .env.example .env.local
npm ci
npm run dev
```

默认访问地址：<http://localhost:5173>。前端通过开发代理访问本地 `8001` 端口；可在“我的方案 / 订单 / 保单”进入完整教学业务流程。

## Day08～Day10

- `agent-service/notebooks/day08`：Collection、Entity、稠密/BM25 检索、过滤、加权融合、RRF、百炼 Cross-Encoder、LangChain-Milvus。
- `agent-service/app/rag`：MinerU 解析、Markdown 整理、父子切分、双库入库和父块检索；`scripts/ingest_rag.py` 是知识库构建入口。
- `agent-service/notebooks/day09`：复用后端实现，查看真实条款的切分与检索结果。
- `agent-service/notebooks/day10`：15 份可运行示例，覆盖 Node、Reducer、并行/条件边、Command、模型调用、记忆、Streaming、工具循环、路由、Runtime Context 和两种子图调用方式。

向量模型统一使用百炼 `text-embedding-v4`（1024 维），稠密检索使用 COSINE；稀疏向量由 Milvus 的 BM25 函数生成，重排使用 `gte-rerank-v2`。Milvus 服务端的 `user.yaml` 需要 `dashscope_apikey` credential；本地 `.env` 中的密钥不会自动传到服务器。参见 [Milvus 官方配置](https://milvus.io/docs/dashscope-ranker.md)。

真实 PDF 放在 `agent-service/data/raw/kb`，文件名须与 `products.clause_name` 一致。在 `agent-service` 中执行：

```powershell
uv run python scripts/ingest_rag.py --all
# 只更新指定产品：
uv run python scripts/ingest_rag.py --product-id 1 2
```

需要 `.env` 中的 `MINERU_TOKEN`、`DEEPSEEK_API_KEY`、`DASHSCOPE_API_KEY` 和数据库配置。`data/parsed` 按 PDF 内容哈希缓存 MinerU 结果和整理后的 Markdown，避免重复上传/解析；`data` 不提交。修改 PDF 后产生新的缓存目录。此脚本由人或产品更新业务显式调用，尚无文件监听或定时任务。

长文档分段整理，版面 HTML 表格先转为文本行；若模型输出疑似截断或遗漏数字，该段保留 MinerU 原文，并保存 `rejected-*.md` 供核对。这是基本完整性检查，不能替代对 OCR 和条款语义的人工质量评估。

父块保存到 PostgreSQL 的 `parent_chunks`，子块保存到 Milvus 的 `insurance_collection`，通过 `parent_id` 关联。更新时先写入新子块，再事务替换该产品的父块，成功后清理旧子块；失败时清理本次暂存子块。两个数据库之间没有分布式事务，中断或清理失败时可能留下孤立子块，检索层会过滤查不到父块的记录。并发更新使用产品级数据库锁，旧子块按旧父块 ID 删除，避免误删另一轮的新版本。

保险顾问新增 `query_product_clause` 工具；按产品过滤 → 两路召回 → 百炼重排 → 子块对应父块去重 → LLM 回答。SSE 同时输出 `message` 和 `additional_info`，后者包含引用编号与条款原文；编号按工具调用区分，避免多产品查询冲突。Day11 已补齐引用持久化和历史恢复，见下文。

兼容当前环境时，项目封装处理了 `langchain-milvus 0.4.0` 首次建库重复传递 timeout 和输出字段过滤意外修改向量字段列表的问题。MinerU 下载适配仅在官方 CDN 遇到 Fake-IP DNS 握手失败时查询真实地址，并保留 Host、TLS SNI 与证书校验，不修改系统代理。

2026-12-06 验证结果：10 份真实 PDF 对应 12 个产品，已入库 1,708 个父块、1,957 个子块；每个父块至少有一个子块，未发现孤立子块或跨产品关联。12 个产品逐个通过真实混合检索与百炼重排；另验证了达尔文12号等待期召回，以及学平险的完整 Agent 工具调用、SSE 文本/来源事件、历史恢复和测试会话清理。Day08 两份、Day09 一份、Day10 十五份 Notebook 均已运行通过；31 项后端测试（含数据库集成测试）通过，前端生产构建通过。

## Day11：主图编排、引用恢复与人工确认

入口为 `app/agents/orchestrator.py`，FastAPI 启动时将 PostgreSQL Checkpointer 交给主图。意图分类结合本轮用户输入、上一工作流和最近可展示的 AI 回复，结果只用于路由，不输出到聊天界面。简单完整寒暄直接固定回复；“好”这种可能表示业务确认的输入不作为寒暄拦截。

- 闲聊子图独立保存计数：连续前三次调用模型，第四次起固定引导回业务；从其他工作流直接返回闲聊时重新计数。路由层直接处理的寒暄不增加子图计数。
- 保险顾问子 Agent 复用产品查询和 RAG 条款工具，新增 `save_insurance_plan`。子图设置 `checkpointer=True`，使用父图保存器维护自己的状态。
- 理赔咨询子 Agent 查询当前用户保单/理赔记录，并使用同一 RAG 工具解释条款。只读查询，不执行理赔审批、赔付或正式报案。
- 转人工节点明确说明尚未接入真实人工渠道，不声称已建立工单；无法分类或分类服务异常时进入兜底节点。

引用存为主 State 的 `additional_info[AI消息ID][引用ID]`，Reducer 返回新字典并合并引用，避免教程 `dict.update()` 返回 None 的问题。工具结果保留在消息历史中；主图在子 Agent 结束后执行 `save_references` 节点，从工具消息归集本轮资料并关联 AI 消息，因此不依赖 SSE 请求结束后的额外数据库更新。多次工具查询会合并，不只保存最后一次。历史接口也兼容从旧 Day09 ToolMessage 恢复引用。前端流结束后重新加载持久化历史，去掉工具调用前的临时说明，刷新前后展示一致。

聊天请求现在必须且只能提供 `message` 或 `decision`：

```json
{"thread_id":"会话UUID","message":"请帮我推荐保险"}
```

```json
{"thread_id":"同一会话UUID","decision":{"action":"approve"}}
```

取消用 `{"action":"reject","reject_reason":"预算太高"}`。保存工具先验证真实在售产品，释放查询连接后 `interrupt()`，前端通过 SSE `interrupt` 展示确认框；刷新后历史接口仍返回待确认方案。同一会话提交 `Command(resume=...)` 恢复，只有 approve 才在事务中保存方案及方案项。ToolRuntime 的用户身份由后端注入，不接受模型提供的用户 ID。方案 ID 由用户、会话和工具调用 ID 确定，同一次工具执行重试不会重复插入。

无待确认任务时提交 decision，或待确认时发送普通消息，返回 409；不属于当前用户的会话仍返回统一的 400。前端待确认时禁用普通消息输入，确认失败会尝试恢复确认框。同会话执行使用 PostgreSQL 事务级 advisory lock 跨进程互斥，流结束或连接关闭后释放；删除也使用相同锁。方案入库和图检查点属于不同事务，稳定方案 ID 用于处理已入库但检查点未提交时的重放。

方案查询接口（使用 Bearer Token）：`GET /api/v1/insurance-plans`、`/insurance-plans/current`、`/insurance-plans/{plan_id}`。保存通过确认工具完成，使用资料中已有的 `insurance_plans`、`insurance_plan_items` 表，不清库或重建业务表。保存方案不代表支付或投保成功。

在本章基础上已补充真实登录、方案管理、报价、订单与模拟投保。真实支付承保、理赔办理和人工客服接入不包含在当前实现中。

2026-12-08：真实模型 + Milvus + PostgreSQL 联调通过路由、两轮引用及历史恢复、重新编译图后读取检查点、方案确认入库/拒绝不入库、待确认状态恢复、越权及重复确认拦截，以及当前用户理赔进度查询。测试会话和测试方案已清理；现有业务数据保留。43 项后端自动化测试全部通过，覆盖真实 HTTP 流式输出、断连、子图记忆、中断恢复、引用合并、数据库事务与方案幂等性；前端生产构建通过，保留原有大分包体积提示。

## 提交约定

- 使用中文提交信息，描述实际完成的功能、修复或学习内容。
- 不提交 `.env`、真实 API Key、依赖目录和运行日志。
- Notebook 提交前清除可能包含配置或密钥的输出。

## 来源说明

本仓库基于黑马相关课程学习实践，配套前端与部分基础代码来自课程资料。课程原文、视频及素材不纳入本仓库；原始资料权利归原作者所有。本仓库未额外授予这些资料的再分发许可。
