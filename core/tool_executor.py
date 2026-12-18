"""兼容旧导入；唯一实现位于 core.tools.tool_executor。"""
import sys

from core.tools import tool_executor as _implementation

sys.modules[__name__] = _implementation