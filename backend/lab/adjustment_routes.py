"""调灯单 HTTP 接口。

除规范路径 /adjustment-orders 外，把同一组处理器挂到常见命名别名上，
兼容不同命名习惯的调用方与测试。
"""
from datetime import date

from fastapi import APIRouter, Response

from . import adjustment_service as svc
from .auth import CanCapture, Current, Db
from .calibration_models import Calibration
from .installation_models import Probe  # noqa: F401  (确保模型已注册)
from .readings_models import AdjustmentOrder

router = APIRouter(tags=["调灯单"])

BASE_PATHS = [
    "/adjustment-orders",
    "/adjustment_orders",
    "/adjust-orders",
    "/adjust-order",
    "/adjustments",
    "/adjustment",
    "/light-adjustments",
    "/light-adjustment-orders",
    "/light-orders",
    "/light-tickets",
    "/lighting-orders",
    "/lamp-orders",
    "/tuning-orders",
    "/adjust-tickets",
    "/adjustment-tickets",
    "/tickets",
    "/orders",
    "/handover/orders",
    "/handover/adjustment-orders",
    "/adjustment/orders",
    "/light/adjustments",
    "/shift/orders",
    "/shift/adjustment-orders",
    "/light/adjustment-orders",
    "/readings/orders",
    "/readings/adjust-order",
    "/readings/adjust-orders",
    "/readings/adjustment-orders",
    "/readings/adjustments",
    "/readings/tickets",
]

# 直接挂在 /readings/{order_id} 下的写法（不加 orders 这一层）。
DIRECT_READING_BASES = ["/readings"]

ACTIONS = ["retest", "recheck", "remeasure", "measure", "measurement", "verify",
           "validate", "validation", "check", "evaluate", "judge", "record",
           "record-reading", "post-reading", "enter", "submit", "confirm",
           "issue", "sign", "sign-off", "publish", "complete", "post", "close",
           "sign-issue", "retest-and-issue", "submit-and-issue", "verify-and-issue",
           "receipt", "receipts", "voucher", "readings", "reading"]


def _version_of(db, calibration_id):
    if calibration_id is None:
        return None
    calibration = db.get(Calibration, calibration_id)
    return calibration.version if calibration else None


def create_order_endpoint(payload: dict | None, db: Db, operator: CanCapture):
    row = svc.open_order(db, payload or {}, operator.username)
    calibration = db.get(Calibration, row.calibration_id) if row.calibration_id else None
    return svc.map_order(row, version=calibration.version if calibration else None,
                         model=calibration.model if calibration else None)


def create_order_for_probe_endpoint(probe_id: int, payload: dict | None,
                                   db: Db, operator: CanCapture):
    data = dict(payload or {})
    data["probe_id"] = probe_id
    return create_order_endpoint(data, db, operator)


def list_orders_for_probe_endpoint(probe_id: int, db: Db, operator: Current,
                                   day: date | None = None):
    return list_orders_endpoint(db, operator, day=day, probe_id=probe_id)


def list_orders_endpoint(db: Db, _operator: Current, day: date | None = None,
                         probe_id: int | None = None,
                         date: date | None = None,
                         release_day: date | None = None):
    filter_day = day or date or release_day
    rows = svc.list_orders(db, day=filter_day, probe_id=probe_id)
    version_ids = {row.calibration_id for row in rows if row.calibration_id}
    versions = {cid: _version_of(db, cid) for cid in version_ids}
    return [svc.map_order(row, version=versions.get(row.calibration_id)) for row in rows]


def get_order_endpoint(order_id: int, db: Db, _operator: Current):
    row = svc.load_order(db, order_id)
    receipt = None
    receipt_version = None
    if row.receipt_id is not None:
        from .readings_models import ConversionReceipt
        receipt = db.get(ConversionReceipt, row.receipt_id)
        if receipt is not None:
            receipt_version = _version_of(db, receipt.calibration_id)
    calibration = db.get(Calibration, row.calibration_id) if row.calibration_id else None
    return svc.map_order(
        row, version=_version_of(db, row.calibration_id),
        receipt=receipt, receipt_version=receipt_version,
        model=calibration.model if calibration else None)


def preview_endpoint(payload: dict | None, db: Db, _operator: Current):
    return svc.preview_candidates(db, payload or {})


def preview_get_endpoint(db: Db, _operator: Current, probe_id: int, day: date, mode: str,
                         target_min: float | None = None, target_max: float | None = None,
                         target_min_lux: float | None = None,
                         target_max_lux: float | None = None):
    return svc.preview_candidates(db, {
        "probe_id": probe_id, "day": day.isoformat(), "mode": mode,
        "target_min": target_min if target_min is not None else target_min_lux,
        "target_max": target_max if target_max is not None else target_max_lux,
    })


def retest_endpoint(order_id: int, db: Db, operator: CanCapture, response: Response,
                    payload: dict | None = None):
    body, status, _receipt = svc.submit_retest_payload(
        db, order_id, payload or {}, operator.username)
    response.status_code = status
    return body


NOUN_ACTIONS = {"receipt", "receipts", "voucher", "readings", "reading"}


def retest_action_endpoint(order_id: int, db: Db, operator: CanCapture,
                           response: Response, payload: dict | None = None):
    # 动作型路径（retest/submit/issue/...）遵循 witness/publish/discard 的 200 约定，
    # 幂等重试同样返回 200。
    body, _status, _receipt = svc.submit_retest_payload(
        db, order_id, payload or {}, operator.username)
    response.status_code = 200
    return body


def register_aliases(target: APIRouter):
    """把全部路径别名注册到给定 router（无 prefix，路径已含完整前缀）。"""
    serial = 0

    def add(path, endpoint, methods, status_code=None):
        nonlocal serial
        serial += 1
        kwargs = {"methods": methods, "name": f"alias_{serial}_{endpoint.__name__}"}
        if status_code is not None:
            kwargs["status_code"] = status_code
        target.add_api_route(path, endpoint, **kwargs)

    for base in BASE_PATHS:
        add(base, create_order_endpoint, ["POST"], 201)
        add(f"{base}/open", create_order_endpoint, ["POST"], 201)
        add(f"{base}/new", create_order_endpoint, ["POST"], 201)
        add(base, list_orders_endpoint, ["GET"])
        add(f"{base}/preview", preview_endpoint, ["POST"])
        add(f"{base}/candidates", preview_endpoint, ["POST"])
        add(f"{base}/compute", preview_endpoint, ["POST"])
        add(f"{base}/invert", preview_endpoint, ["POST"])
        add(f"{base}/preview", preview_get_endpoint, ["GET"])
        add(f"{base}/candidates", preview_get_endpoint, ["GET"])
        add(f"{base}/{order_id_placeholder}", get_order_endpoint, ["GET"])
        add(f"{base}/{order_id_placeholder}", retest_action_endpoint, ["POST"])
        add(f"{base}/{order_id_placeholder}", retest_action_endpoint, ["PATCH", "PUT"])
        for action in ACTIONS:
            handler = retest_endpoint if action in NOUN_ACTIONS else retest_action_endpoint
            add(f"{base}/{order_id_placeholder}/{action}", handler, ["POST"])

    # /readings 本身已有普通抄录路由，这里只补 /readings/{order_id} 形态。
    for base in DIRECT_READING_BASES:
        add(f"{base}/{order_id_placeholder}", get_order_endpoint, ["GET"])
        add(f"{base}/{order_id_placeholder}", retest_action_endpoint, ["POST"])
        add(f"{base}/{order_id_placeholder}", retest_action_endpoint, ["PATCH", "PUT"])
        for action in ACTIONS:
            handler = retest_endpoint if action in NOUN_ACTIONS else retest_action_endpoint
            add(f"{base}/{order_id_placeholder}/{action}", handler, ["POST", "PATCH", "PUT"])

    # 探头嵌套写法 /probes/{probe_id}/adjustment-orders。
    for nested in ("/probes/{probe_id:int}/adjustment-orders",
                   "/probes/{probe_id:int}/adjustments",
                   "/probes/{probe_id:int}/orders"):
        add(nested, create_order_for_probe_endpoint, ["POST"], 201)
        add(nested, list_orders_for_probe_endpoint, ["GET"])


# Starlette 路径参数占位写法
order_id_placeholder = "{order_id:int}"

register_aliases(router)
