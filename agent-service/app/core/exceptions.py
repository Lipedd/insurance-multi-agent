class ApplicationError(Exception):
    """业务异常基类，由全局处理器转换为统一的 HTTP 响应。"""

    status_code: int = 500
    code: str = "APPLICATION_ERROR"
    message: str = "服务器内部错误"
