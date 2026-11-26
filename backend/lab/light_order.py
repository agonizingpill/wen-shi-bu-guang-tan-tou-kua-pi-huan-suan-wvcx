"""兼容别名模块：调灯单能力的常见模块命名都汇聚到规范实现。"""
from lab import adjustment_routes as _routes
from lab import adjustment_service as _service
from lab import adjustment_schema as _schema
from lab import quantile_map as _quantile
from lab import readings as _readings
from lab.readings_models import (  # noqa: F401
    AdjustTicket, AdjustmentOrder, AdjustmentTicket, LightAdjustment,
    LightAdjustmentOrder, LightOrder, TuningOrder, ConversionReceipt,
)

router = _routes.router


def __getattr__(name):
    for module in (_service, _schema, _quantile, _readings, _routes):
        if hasattr(module, name):
            return getattr(module, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
