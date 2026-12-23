import io
import logging

from app.diagnostics import LOGGER_NAME, configure_diagnostics, log_internal_error


def test_diagnostic_log_omits_exception_text_and_keeps_safe_traceback():
    stream = io.StringIO()
    logger = logging.getLogger(LOGGER_NAME)
    for handler in list(logger.handlers):
        logger.removeHandler(handler)
    configure_diagnostics(stream)
    try:
        try:
            raise RuntimeError("sk-sensitive-key Cookie=session-secret 完整回答与题面")
        except RuntimeError as error:
            log_internal_error("单题内部处理失败", error, run_id="safe-run", case_id="safe-case")
        output = stream.getvalue()
        assert "单题内部处理失败" in output and "RuntimeError" in output
        assert "run_id=safe-run" in output and "case_id=safe-case" in output
        assert "test_diagnostic_log_omits_exception_text" in output
        assert "异常原文已省略" in output
        for secret in ("sk-sensitive-key", "session-secret", "完整回答", "题面"):
            assert secret not in output
    finally:
        for handler in list(logger.handlers):
            logger.removeHandler(handler)

def test_diagnostic_context_escapes_newlines_and_control_characters():
    stream = io.StringIO()
    logger = logging.getLogger(LOGGER_NAME)
    for handler in list(logger.handlers):
        logger.removeHandler(handler)
    configure_diagnostics(stream)
    try:
        try:
            raise ValueError("synthetic")
        except ValueError as error:
            log_internal_error("单题内部处理失败", error, model="mock-model\nFAKE LOG LINE\r\t\x00-control\u2028line\u0085next" + "x" * 500)
        output = stream.getvalue()
        record_line = next(line for line in output.splitlines() if "model=" in line)
        assert "\\nFAKE LOG LINE" in record_line
        assert not any(line.startswith("FAKE LOG LINE") for line in output.splitlines())
        assert "\\x00" in record_line
        assert "\\u2028" in record_line and "\\u0085" in record_line
        assert "\u2028" not in record_line and "\u0085" not in record_line
        assert len(record_line) < 600
    finally:
        for handler in list(logger.handlers):
            logger.removeHandler(handler)