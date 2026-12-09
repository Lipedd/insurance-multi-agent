import asyncio
from app.rag.maintenance import router as knowledge_router, worker as knowledge_worker
import sys

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.middleware.cors import CORSMiddleware

from app.agents.orchestrator import init_insurance_orchestrator
from app.core.config import settings
from app.core.exceptions import ApplicationError
from app.core.logging import configure_logging, get_logger
from app.infra.checkpointer import init_checkpointer, close_checkpointer
from app.rag import init_rag, close_rag
import uvicorn
from contextlib import asynccontextmanager
from app.infra.migrations import migrate
from app.modules.auth.router import router as auth_router
from app.modules.commerce.router import router as commerce_router
from app.modules.product.router import router as product_router
from app.modules.chat_thread.router import router as chat_thread_router
from app.modules.chat.router import router as chat_router
from app.modules.insurance_plan.router import router as insurance_plan_router


# 初始化日志系统
configure_logging(settings.logging.level)
logger = get_logger(__name__)


# 统一管理业务数据库和 Checkpointer 的生命周期
@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info(f"【{settings.app.name}】应用启动中...")
    from app.infra.database import check_database, close_database
    try:
        await check_database()
        await migrate()
        app.state.checkpointer = await init_checkpointer()
        await init_rag()
        from app.rag import _vector_store
        stop_maintenance = asyncio.Event()
        maintenance_task = (asyncio.create_task(knowledge_worker(_vector_store, stop_maintenance))
                            if settings.rag.maintenance_enabled else None)
        app.state.agent = init_insurance_orchestrator(app.state.checkpointer)
        try:
            yield
        finally:
            stop_maintenance.set()
            if maintenance_task:
                await maintenance_task
    finally:
        logger.info("应用关闭中... ")
        try:
            await close_rag()
        finally:
            try:
                await close_checkpointer()
            finally:
                await close_database()

app = FastAPI(
    title=settings.app.name,
    debug=settings.app.debug,
    lifespan=lifespan,
)


@app.exception_handler(ApplicationError)
async def handle_application_error(request: Request, exc: ApplicationError) -> JSONResponse:
    return JSONResponse(
        status_code=exc.status_code,
        content={"code": exc.code, "message": exc.message},
    )


# 创建 app 后注册路由
app.include_router(knowledge_router)
app.include_router(auth_router)
app.include_router(product_router)
app.include_router(commerce_router)
app.include_router(chat_thread_router)
app.include_router(chat_router)
app.include_router(insurance_plan_router)
@app.get("/health", summary="健康检测接口")
async def health_check() -> dict[str, str]:
    logger.info("执行健康检查")
    return {"status": "ok"}


if __name__ == "__main__":
    uvicorn.run(
        "app.main:app",
        host=settings.app.host,
        port=settings.app.port,
        reload=False,
        loop="asyncio:SelectorEventLoop" if sys.platform == "win32" else "auto",
    )
