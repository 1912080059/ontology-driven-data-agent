"""兼容旧导入；唯一实现位于 core.learning.learned_skills。"""
import sys

from core.learning import learned_skills as _implementation

sys.modules[__name__] = _implementation