"""安全诊断日志：只记录异常类型、堆栈定位和调用方提供的安全上下文。"""
from __future__ import annotations

import logging
import sys
import traceback

LOGGER_NAME = "modelcheckup"


class SafeTracebackFormatter(logging.Formatter):
    def format(self, record):
        exc_info = record.exc_info
        exc_text = record.exc_text
        # 默认 Formatter 会附加异常原文；这里明确移除，防止异常字符串夹带密钥、Cookie、回答或题面。
        record.exc_info = None
        record.exc_text = None
        try:
            text = super().format(record)
        finally:
            record.exc_info = exc_info
            record.exc_text = exc_text
        if exc_info and exc_info[0] is not None:
            frames = "".join(f'  File "{frame.filename}", line {frame.lineno}, in {frame.name}\n' for frame in traceback.extract_tb(exc_info[2])).rstrip()
            text += f"\n{frames}\n{exc_info[0].__name__}: <异常原文已省略>"
        return text


def configure_diagnostics(stream=None):
    """本地服务/Docker 输出到 stderr；免安装版会先把 stderr 定向到轮换日志。"""
    logger = logging.getLogger(LOGGER_NAME)
    logger.setLevel(logging.INFO)
    logger.propagate = False
    if not any(getattr(handler, "_modelcheckup_safe", False) for handler in logger.handlers):
        handler = logging.StreamHandler(stream if stream is not None else sys.stderr)
        handler._modelcheckup_safe = True
        handler.setFormatter(SafeTracebackFormatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
        logger.addHandler(handler)
    return logger


def _safe_value(value):
    text = str(value)
    # 模型名等上下文来自请求，可能带换行或控制字符；转义并限长，防止伪造日志行。
    text = text.replace("\\", "\\\\").replace("\r", "\\r").replace("\n", "\\n").replace("\t", "\\t")
    text = "".join(
        "\\u%04x" % ord(ch) if ord(ch) > 127 and (ord(ch) in (0x0085, 0x2028, 0x2029) or 0x80 <= ord(ch) <= 0x9F or ch in "\u200e\u200f\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069")
        else "\\x%02x" % ord(ch) if ord(ch) < 32 or ord(ch) == 127 else ch for ch in text)
    return text[:200]


def log_internal_error(context: str, error: BaseException, **safe_context):
    details = " ".join(f"{key}={_safe_value(value)}" for key, value in safe_context.items() if value is not None)
    message = f"{context}；异常类型={type(error).__name__}"
    if details:
        message += f"；{details}"
    logging.getLogger(LOGGER_NAME + ".internal").error(message, exc_info=(type(error), error, error.__traceback__))