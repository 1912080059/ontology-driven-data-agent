"""兼容旧导入；唯一实现位于 core.storage.plan_cache。"""
import sys

from core.storage import plan_cache as _implementation

sys.modules[__name__] = _implementation