# 完整版运行说明

## 当前虚拟机

地址 `192.168.150.101`，完整版页面使用 **8080** 端口，部署目录 `/root/insurance-mall`。
之前第二章的 80 / 8000 端口演示项目保留。数据库继续使用 `/root/deploy` 下已有的 PostgreSQL、Milvus、etcd、MinIO，未清库、未替换数据卷。

前后端容器设置了 `restart: unless-stopped`；启动虚拟机后会随 Docker 恢复。主动 `docker compose stop` 后需要手动 `start`。

```sh
cd /root/insurance-mall
docker compose -f compose.yaml -f compose.prebuilt.yaml up -d
```

首轮构建已使用 Windows 上的前端产物，降低 2 GB 虚拟机的构建内存消耗。Nginx 固定为本机内核验证可运行的 1.26.3-alpine；实际对外生产部署应升级受支持的宿主系统后重新选择维护中的镜像。

## 后续更新

一般环境用 `docker compose up -d --build`，会从源码构建前端。当前资源有限的虚拟机使用：

1. Windows 在 `frontend` 下运行 `npm run build`。
2. 同步源码、`frontend/dist`、配置模板到 `/root/insurance-mall`，不覆盖已有 `.env` 和 `agent-service/data`。
3. 在虚拟机运行 `docker compose -f compose.yaml -f compose.prebuilt.yaml up -d --build`。

`deploy/start.sh` 可以先启动已有 `/root/deploy/docker-compose.yml` 的基础服务，再构建并启动完整应用。它依赖已初始化的教程数据库，不是对空服务器安装所有软件的脚本。

## 配置与数据

复制 `agent-service/.env.example` 配置真实连接与模型密钥。`JWT_SECRET` 必须是至少32字符的随机密钥；可用 `python -c "import secrets; print(secrets.token_urlsafe(48))"` 生成。不要提交 `.env`。

Compose 覆盖 `DB_HOST=hm-postgres`、`MILVUS_HOST=hm-milvus`，连接外部网络 `deploy_insurance-net`。因此复用原数据容器，无需重新导入 SQL。后端启动时只执行 `app/infra/migrations.py` 中的幂等增量迁移。

PDF、解析缓存和归档挂载到 `/app/data`。容器以 UID 10001 运行，宿主目录需允许该用户写入。业务数据仍在 PostgreSQL 数据卷；向量在现有 Milvus 数据卷。不要用 `down -v` 清除基础设施数据卷。

`ADMIN_USER_IDS=[1]` 指定维护账号。只在拥有权威 PDF 目录的实例开启 `RAG_MAINTENANCE_ENABLED=true`，当前 Compose 自动设置，本地 Windows 默认关闭。维护任务由数据库持久化、单个 worker 执行，退出中断的任务会重新排队。扫描由管理员手动发起，避免无意触发付费解析。首次扫描会给旧索引补建 hash 清单，可能重新处理未登记的产品。

移出索引只移除父子块，不删除原 PDF；再次扫描或重建可恢复。若在宿主目录删除 PDF，下一次扫描会将该产品排入清理任务。上传新 PDF 会把旧 PDF 按 hash 归档。

## 登录与使用

`demo` 是原用户 1，保留全部已有会话与方案。教程 SQL 中原密码是无效占位值，初始化脚本只替换该占位值，不重置已有有效密码：

```powershell
uv run python -m scripts.bootstrap_demo --output ../.runtime/demo-login.txt
```

本机已经初始化，密码在 `.runtime/demo-login.txt`。新用户可直接注册；不同用户的会话、方案、报价、订单和保单相互隔离。JWT 短时有效，刷新令牌保存在 HttpOnly、SameSite=Strict Cookie 中并轮换。HTTPS 部署时配置 `COOKIE_SECURE=true`。

首页 → 我的方案 → 试算 → 创建订单 → 模拟支付 → 我的保单。也可以直接从产品详情试算。模拟支付不调用支付平台，保单统一带 `DEMO` 标识，不产生真实保障。

## 验证

```powershell
cd agent-service
$env:RUN_DATABASE_TESTS="1"
uv run python -X utf8 -m unittest discover -s tests -v
uv run python -m scripts.evaluate_rag --k 5
cd ../frontend
npm run build
```

数据库测试使用外层事务回滚。检索回归会调用百炼，样本来自当前父块，条款变化后应重新核对标注。`eval/latest.json` 记录 Hit@5、MRR@5、延迟和产品隔离情况；这5条样本仅用于回归，不代表真实业务准确率。

已验证浏览器注册 → 试算 → 创建订单 → 模拟支付 → 保单列表，接口测试包含越权、伪造请求头、失效/重复报价、取消订单、重复支付、方案版本冲突，以及跨连接会话锁。

2026-12-08 验收：51 项后端自动化测试通过，前端构建通过；浏览器实际验证了方案编辑、模拟投保及保单查看，HTTP 局域网部署入口也正常。容器内真实模型与 RAG 调用返回文字流和引用，历史恢复保留引用；两个并发支付请求仅生成一份保单。产品 6 的维护任务使用既有解析缓存完成重建，产生 289 个父块、328 个子块。临时测试账号、订单、保单和会话已清理，原有用户数据保留。Docker 已启用开机启动，前后端均为 healthy，并设置 unless-stopped。
