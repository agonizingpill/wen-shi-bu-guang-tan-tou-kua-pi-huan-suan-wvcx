"""调灯单兼容入口：路由 + 服务 + 模型/模式命名再导出。

规范实现分布在 readings_models(模型)、adjustment_schema、
adjustment_service、adjustment_routes；本模块把常见导入路径收拢到一起。
"""
from .adjustment_routes import router
from .adjustment_schema import (
    AdjustmentOrderCreate,
    AdjustmentOrderRequest,
    OpenAdjustmentOrder,
    RetestRequest,
    RetestSubmission,
    coerce_integer_reading,
    normalize_order_payload,
)
from .adjustment_service import (
    ORDER_OPEN,
    ORDER_POSTED,
    create_adjustment_order,
    create_order,
    list_orders,
    load_order,
    map_order,
    map_retest,
    open_adjustment_order,
    open_order,
    preview_candidates,
    submit_retest,
    submit_retest_payload,
)
from .quantile_map import (
    integer_candidates,
    invert,
    invert_target_range,
)
from .readings_models import (
    AdjustTicket,
    AdjustmentOrder,
    AdjustmentTicket,
    LightAdjustment,
    LightAdjustmentOrder,
    LightOrder,
    TuningOrder,
)

__all__ = [
    "router", "AdjustmentOrder", "LightAdjustmentOrder", "LightAdjustment",
    "AdjustmentTicket", "AdjustTicket", "LightOrder", "TuningOrder",
    "OpenAdjustmentOrder", "AdjustmentOrderRequest", "AdjustmentOrderCreate",
    "RetestSubmission", "RetestRequest",
    "open_order", "open_adjustment_order", "create_order",
    "create_adjustment_order", "submit_retest", "submit_retest_payload",
    "list_orders", "load_order", "map_order", "map_retest",
    "preview_candidates", "normalize_order_payload", "coerce_integer_reading",
    "integer_candidates", "invert", "invert_target_range",
    "ORDER_OPEN", "ORDER_POSTED",
]
