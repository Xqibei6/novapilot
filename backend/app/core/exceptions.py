from fastapi import Request
from fastapi.responses import JSONResponse
from openai import APIConnectionError, APITimeoutError, APIStatusError


class AppError(Exception):
    def __init__(self, message: str, status_code: int = 400, code: str = "BAD_REQUEST"):
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.code = code


def provider_error(exc: Exception, service: str) -> AppError:
    """Never forward provider exception bodies, headers or credentials to the browser."""
    status = exc.status_code if isinstance(exc, APIStatusError) else None
    if isinstance(exc, APITimeoutError):
        reason = "请求超时，请重试或调整 LLM_TIMEOUT"
    elif isinstance(exc, APIConnectionError):
        reason = "连接失败，请检查网络和服务地址"
    elif status in {401, 403}:
        reason = "鉴权失败，请检查 API Key 和模型权限"
    elif status == 429:
        reason = "请求受限，请检查额度或稍后重试"
    elif status == 402:
        reason = "账户额度不足，请检查余额"
    elif status in {400, 404, 422}:
        reason = "请求被拒绝，请检查模型名称、输入长度及服务地址"
    else:
        reason = "服务异常，请稍后重试"
    return AppError(f"{service}{reason}", status_code=502, code="PROVIDER_ERROR")


async def app_error_handler(_: Request, exc: AppError) -> JSONResponse:
    return JSONResponse(
        status_code=exc.status_code,
        content={"error": {"code": exc.code, "message": exc.message}},
    )
