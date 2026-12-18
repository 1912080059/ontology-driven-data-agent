"""兼容旧导入；唯一实现位于 core.learning.experience。"""
import sys

from core.learning import experience as _implementation

# 共享模块身份，避免配置、缓存和 monkeypatch 在新旧入口之间分裂。
sys.modules[__name__] = _implementation