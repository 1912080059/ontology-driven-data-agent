import logging
import pathlib
from datetime import datetime

_PROJECT_ROOT = pathlib.Path(__file__).parents[2]
_LOG_DIR = _PROJECT_ROOT / "logs"

_logger_instance: logging.Logger | None = None


def setup_logger(name: str = "agent") -> logging.Logger:
    """
    初始化 Agent 日志，使用固定文件名避免 uvicorn reload 时产生大量日志文件。
    重复调用返回同一 logger 实例（单例）。
    """
    global _logger_instance
    if _logger_instance is not None:
        return _logger_instance

    _LOG_DIR.mkdir(exist_ok=True)
    # 固定文件名，避免每次 reload 创建新文件触发 uvicorn 再次 reload
    log_file = _LOG_DIR / "agent.log"

    logger = logging.getLogger(name)
    logger.setLevel(logging.DEBUG)

    if not logger.handlers:
        fh = logging.FileHandler(log_file, encoding="utf-8")
        fh.setLevel(logging.DEBUG)
        fmt = logging.Formatter(
            "%(asctime)s [%(levelname)-5s] [%(name)s] %(message)s",
            datefmt="%Y-%m-%d %H:%M:%S",
        )
        fh.setFormatter(fmt)
        logger.addHandler(fh)

    _logger_instance = logger
    return logger
