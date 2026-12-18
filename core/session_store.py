"""兼容旧导入；唯一实现位于 core.storage.session_store。"""
import sys

from core.storage import session_store as _implementation

sys.modules[__name__] = _implementation