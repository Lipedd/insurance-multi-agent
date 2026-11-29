# insurance-multi-agent

基于黑马保险多 Agent 项目课程逐步实践的学习仓库。当前采用 Windows 本地开发前后端、Linux 虚拟机运行数据库等中间件的方式。

本仓库记录真实学习进度；课程提供的前端作为配套使用，后端按章节逐步实现，不代表完整产品已完成。

## 当前进度

- 已完成：Python 项目初始化与 uv 依赖管理。
- 已完成：Pydantic Settings 配置加载、统一日志配置。
- 已完成：FastAPI 启动入口、`GET /health` 健康接口。
- 已完成：PostgreSQL 异步连接池、会话工厂与应用生命周期管理。
- 已完成第三章：产品 ORM 模型、响应 Schema、Repository / Service / Router 分层及依赖注入。
- 已完成：产品列表查询，以及按多个险种、最低保费条件和每类数量筛选推荐候选产品。
- 已完成第四章会话管理代码：创建、列表、重命名、删除及统一业务异常处理；使用 `x-user-id` 请求头模拟当前用户，支持标题校验、归属校验和事务回滚。
- 后续计划：保险咨询 Agent、RAG 与多 Agent 流程。

## 目录

```text
agent-service/
  app/core/       配置与日志
  app/infra/      数据库基础设施
  app/common/     ORM 统一基类与时间戳混入类
  app/modules/product/  产品查询业务
  app/modules/chat_thread/  会话业务
  app/main.py     FastAPI 入口
  notebooks/      学习实验
  .env.example    配置模板
  pyproject.toml  Python 依赖声明
  uv.lock         依赖锁文件
frontend/         课程提供的 React + Ant Design 前端
```

`agent-service/src/agent_service` 是创建项目时生成的初始包，目前应用入口位于 `app/main.py`。

## 本地开发

准备 Python 3.14、uv、Node.js/npm，以及可连接的 PostgreSQL。数据库初始化脚本与虚拟机部署配置暂未纳入本仓库。

### 后端

在 `agent-service` 目录执行：

```powershell
Copy-Item .env.example .env
# 编辑 .env，填写自己的数据库连接信息等配置
uv sync
uv run python -m app.main
```

接口文档地址：<http://127.0.0.1:8001/docs>。

当前启动流程会检查数据库连接，PostgreSQL 不可用时后端无法完成启动。当前 `DatabaseSettings.url` 尚未显式拼入 `DB_NAME`；用户名和库名不同时，需要先修正该连接地址配置，不能假定它会连接到预期库。

### 已实现的产品接口

- `GET /api/v1/products`：可按 `category` 查询有效产品，按 ID 升序返回。
- `GET /api/v1/products/candidates`：必传 `categories`，支持重复查询参数传入多个险种；重复险种会去重。`premium_min` 可选，筛选产品最低保费严格小于该值的记录；`limit_per_category` 默认为 5，至少为 1。每个险种按最低保费升序、ID 升序选取，未设置保费筛选时空保费排在最后。

分类取值：`medical`、`critical_illness`、`accident`、`life`。候选产品查询只生成备选名单，尚未涉及 AI 推荐决策。

候选产品接口已连接现有 PostgreSQL 数据完成只读验证，覆盖多分类、数量限制、重复分类、保费边界、参数校验和原列表接口，共 12 项检查。

### 会话接口

`POST /api/v1/chat-threads`，请求头必传 `x-user-id`（正整数，开发时使用 `1`）。请求体示例：`{"title":"保险咨询"}`；传 `{}` 时标题默认为“新会话”。标题去除首尾空格后要求 1～200 个字符。成功返回 HTTP 200，包含 `id`、`title`、`created_at`、`updated_at`。

`GET /api/v1/chat-threads`，请求头同样必传 `x-user-id`，无需请求体。返回该用户的会话数组，按更新时间倒序、创建时间倒序排列；无会话时返回 `[]`。

`PATCH /api/v1/chat-threads/{thread_id}`，请求头同样必传 `x-user-id`，请求体与创建共用标题 Schema。成功返回 HTTP 200 和更新后的会话信息，包括刷新后的 `updated_at`。

`DELETE /api/v1/chat-threads/{thread_id}`，使用相同用户请求头，无需请求体；成功返回 HTTP 204 且响应体为空。当前仅删除会话元数据，尚未接入 LangGraph 状态清理。

重命名和删除同时按会话 ID、用户 ID 查找，会话不存在或归属不匹配统一返回 HTTP 400：`{"code":"CHAT_THREAD_NOT_FOUND","message":"会话不存在或不属于当前用户"}`。格式非法的 UUID、标题或用户请求头返回 422。统一异常处理器只处理 `ApplicationError` 及其子类，意外程序故障仍属于服务器错误。

目前请求头仅用于模拟身份，并非真实登录认证。

在 `agent-service` 目录运行会话集成测试（需要可连接的 PostgreSQL 和已初始化的表）：

```powershell
$env:RUN_DATABASE_TESTS="1"
uv run python -X utf8 -m unittest discover -s tests -v
```

测试使用外层事务和保存点，结束后回滚测试数据。13 组测试覆盖标题规则、用户归属、列表排序与隔离、空列表、创建后重新查询、重命名与时间刷新、删除与重复删除、统一错误响应、增改删异常回滚以及原接口回归。

### 前端

在 `frontend` 目录执行：

```powershell
Copy-Item .env.example .env.local
npm ci
npm run dev
```

默认访问地址：<http://localhost:5173>。前端通过开发代理访问本地 `8001` 端口；尚未实现的业务接口会导致对应页面暂时无法加载数据。

## 提交约定

- 使用中文提交信息，描述实际完成的功能、修复或学习内容。
- 不提交 `.env`、真实 API Key、依赖目录和运行日志。
- Notebook 提交前清除可能包含配置或密钥的输出。

## 来源说明

本仓库基于黑马相关课程学习实践，配套前端与部分基础代码来自课程资料。课程原文、视频及素材不纳入本仓库；原始资料权利归原作者所有。本仓库未额外授予这些资料的再分发许可。
