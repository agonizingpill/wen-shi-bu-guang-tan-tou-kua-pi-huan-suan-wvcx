"""兼容模块：调灯单请求模式兼容模块。"""
from lab.adjustment_schema import *  # noqa: F401,F403
from lab.readings import RawReading  # noqa: F401

try:
    from lab.adjustment_schema import __all__ as _all
    __all__ = list(_all) + ["RawReading"]
except ImportError:
    __all__ = ["RawReading"]


def __getattr__(name):
    import lab.adjustment_schema as schema
    if hasattr(schema, name):
        return getattr(schema, name)
    raise AttributeError(name)
