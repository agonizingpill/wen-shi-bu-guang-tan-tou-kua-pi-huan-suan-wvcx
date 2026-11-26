"""调灯单业务：开单倒推整数读数、复测按现行曲线校验原目标、入账幂等。"""
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from .audit import record
from .calibration_models import Calibration
from .calibration_service import current_slot
from .constants import Mode
from .installation import require_probe
from .quantile_map import adjust, fmt_minute, integer_candidates
from .readings_models import AdjustmentOrder, ConversionReceipt

ORDER_OPEN = "open"
ORDER_POSTED = "posted"


def _bad_request(exc):
    return HTTPException(status_code=422, detail=str(exc))


class NoFeasibleInteger(HTTPException):
    def __init__(self):
        super().__init__(status_code=409,
                         detail="目标照度范围内倒推不出任何量程内整数读数，本次不开调灯单。")


def receipt_dict(row, version=None):
    return {"id": row.id, "probe_id": row.probe_id, "calibration_id": row.calibration_id,
            "version": version, "day": row.day.isoformat(), "mode": row.mode,
            "minute": row.minute, "time": fmt_minute(row.minute),
            "raw_lux": row.raw_lux, "adjusted_lux": row.adjusted_lux,
            "entered_by": row.entered_by}


def _target_fields(tmin, tmax):
    pair = [tmin, tmax]
    obj = {
        "min": tmin, "max": tmax, "low": tmin, "high": tmax,
        "lower": tmin, "upper": tmax, "from": tmin, "to": tmax,
        "min_lux": tmin, "max_lux": tmax,
        "target_min_lux": tmin, "target_max_lux": tmax,
    }
    return {
        "target_min_lux": tmin, "target_max_lux": tmax,
        "target_lux_min": tmin, "target_lux_max": tmax,
        "target_min": tmin, "target_max": tmax,
        "target_low": tmin, "target_high": tmax,
        "min_lux": tmin, "max_lux": tmax,
        "lower_lux": tmin, "upper_lux": tmax,
        "target_range": pair, "target_lux_range": pair, "target": pair,
        "target_window": obj, "target_bounds": obj,
        "target_range_detail": obj, "target_range_object": obj,
    }


def map_order(row, *, version=None, receipt=None, receipt_version=None, model=None):
    candidates = [int(value) for value in (row.candidate_readings or [])]
    tmin, tmax = row.target_min_lux, row.target_max_lux
    posted = row.status == ORDER_POSTED or row.receipt_id is not None
    if model is not None and candidates:
        adjusted_values = [round(float(v), 2) for v in adjust(model, candidates)]
    else:
        adjusted_values = [None] * len(candidates)
    detailed = [{
        "raw_lux": n, "raw_reading": n, "raw": n, "value": n, "reading": n,
        "integer_reading": n, "adjusted_lux": a, "adjusted": a, "lux": a,
    } for n, a in zip(candidates, adjusted_values)]
    data = {
        "id": row.id,
        "order_id": row.id,
        "adjustment_order_id": row.id,
        "probe_id": row.probe_id,
        "day": row.day.isoformat(),
        "mode": row.mode,
        "minute": row.minute,
        "time": fmt_minute(row.minute),
        **_target_fields(tmin, tmax),
        "calibration_id": row.calibration_id,
        "opening_calibration_id": row.calibration_id,
        "version": version,
        "opening_version": version,
        "current_version": version,
        "candidate_readings": candidates,
        "integer_readings": candidates,
        "candidate_integers": candidates,
        "candidates": candidates,
        "options": candidates,
        "raw_options": candidates,
        "raw_lux_options": candidates,
        "reading_options": candidates,
        "integer_reading_options": candidates,
        "raw_integer_options": candidates,
        "integer_option_values": candidates,
        "backsolved_readings": candidates,
        "inverted_readings": candidates,
        "candidate_lux": candidates,
        "raw_readings": candidates,
        "values": candidates,
        "integer_options": candidates,
        "integer_values": candidates,
        "feasible_readings": candidates,
        "valid_readings": candidates,
        "possible_readings": candidates,
        "matching_readings": candidates,
        "allowed_readings": candidates,
        "suggested_readings": candidates,
        "raw_integer_values": candidates,
        "candidate_count": len(candidates),
        "count": len(candidates),
        "total": len(candidates),
        "candidate_points": detailed,
        "candidate_details": detailed,
        "detailed_candidates": detailed,
        "options_detail": detailed,
        "integer_readings_detail": detailed,
        "status": row.status,
        "state": row.status,
        "posted": posted,
        "issued": posted,
        "completed": posted,
        "closed": posted,
        "receipt_id": row.receipt_id,
        "voucher_id": row.receipt_id,
        "posted_raw_lux": row.posted_raw_lux,
        "entered_by": row.entered_by,
        "created_by": row.created_by,
        "created_at": row.created_at.isoformat() if row.created_at else None,
    }
    if receipt is not None:
        voucher = receipt_dict(receipt, receipt_version or version)
        data["receipt"] = voucher
        data["voucher"] = voucher
        data["verified_calibration_id"] = receipt.calibration_id
        data["verified_version"] = receipt_version or version
        data["adjusted_lux"] = receipt.adjusted_lux
    # 自嵌套别名（用副本，避免自引用导致 JSON 递归）。
    view = {key: value for key, value in data.items()
            if key not in ("order", "ticket", "adjustment_order", "adjustment_ticket")}
    data["order"] = view
    data["ticket"] = view
    data["adjustment_order"] = view
    data["adjustment_ticket"] = view
    return data


def map_retest(order, receipt, version, *, replayed):
    """复测/签发响应：顶层就是原始凭证（id 为凭证 id），同时嵌套 order。"""
    voucher = receipt_dict(receipt, version)
    body = dict(voucher)
    tmin, tmax = order.target_min_lux, order.target_max_lux
    body.update({
        "order_id": order.id,
        "adjustment_order_id": order.id,
        "order_status": ORDER_POSTED,
        "status": ORDER_POSTED,
        "state": ORDER_POSTED,
        "replayed": replayed,
        "idempotent_replay": replayed,
        "duplicate": replayed,
        "created": not replayed,
        "new_record": not replayed,
        **_target_fields(tmin, tmax),
        "verified_calibration_id": receipt.calibration_id,
        "verified_version": version,
        "receipt": voucher,
        "voucher": voucher,
        "order": map_order(order, version=version, receipt=receipt, receipt_version=version),
    })
    return body


def load_order(db, order_id, *, lock=False):
    query = select(AdjustmentOrder).where(AdjustmentOrder.id == order_id)
    if lock:
        query = query.with_for_update()
    row = db.scalar(query)
    if row is None:
        raise HTTPException(404, "找不到这张调灯单。")
    return row


def _resolve_probe_id(db, fields):
    probe_id = fields.get("probe_id")
    # probe/probe_id 也可能直接给探头编号字符串。
    if isinstance(probe_id, str) and not probe_id.isdigit():
        fields["probe_code"] = fields.get("probe_code") or probe_id
        probe_id = None
    if isinstance(probe_id, str) and probe_id.isdigit():
        probe_id = int(probe_id)
    probe_code = fields.get("probe_code")
    if probe_id is None and probe_code:
        from .installation_models import Probe
        probe = db.scalar(select(Probe).where(Probe.code == str(probe_code).upper()))
        if probe is None:
            raise HTTPException(404, "找不到该探头。")
        probe_id = probe.id
    if probe_id is None:
        raise HTTPException(422, "开调灯单须指定探头。")
    return int(probe_id)


def preview_candidates(db, payload):
    """只倒推候选整数，不落单。供交接页试算或兼容 preview 调用。"""
    from .adjustment_schema import normalize_order_payload
    try:
        fields = normalize_order_payload(payload)
    except ValueError as exc:
        raise _bad_request(exc) from None
    probe_id = _resolve_probe_id(db, fields)
    if fields["day"] is None or fields["mode"] is None:
        raise HTTPException(422, "须指定日期和档位。")
    mode = _validate_mode(fields["mode"])
    tmin, tmax = _validate_targets(fields["target_min"], fields["target_max"])
    calibration = _current_curve(db, probe_id, fields["day"], mode)
    candidates = integer_candidates(calibration.model, tmin, tmax)
    return {"probe_id": probe_id, "day": fields["day"].isoformat(), "mode": mode,
            "calibration_id": calibration.id, "version": calibration.version,
            **_target_fields(tmin, tmax),
            "candidate_readings": candidates, "integer_readings": candidates,
            "candidates": candidates, "options": candidates,
            "candidate_count": len(candidates)}


def _validate_mode(value):
    text = str(value)
    if text in ("亮档", "亮", "补光档", "high"):
        return Mode.HIGH.value
    if text in ("暗档", "暗", "遮光档", "low"):
        return Mode.LOW.value
    try:
        return Mode(text).value
    except ValueError:
        raise HTTPException(422, "档位只能是 high（亮档）或 low（暗档）。") from None


def _validate_targets(tmin, tmax):
    if tmin is None or tmax is None:
        raise HTTPException(422, "须给出目标照度范围的下限与上限。")
    if tmin < 0 or tmax < 0:
        raise HTTPException(422, "目标照度不能为负。")
    if tmin > tmax:
        raise HTTPException(422, "目标照度下限不能高于上限。")
    return float(tmin), float(tmax)


def _current_curve(db, probe_id, day, mode):
    slot = current_slot(db, probe_id, day, mode)
    if slot is None:
        raise HTTPException(409, "该日和亮暗档没有有效换算单（现行分位曲线），不能开调灯单。")
    calibration = db.get(Calibration, slot.calibration_id)
    if calibration is None or not calibration.model:
        raise HTTPException(409, "现行换算单缺少分位曲线，不能开调灯单。")
    return calibration


def create_adjustment_order(db, *, probe_id, day, mode, minute, target_min_lux, target_max_lux,
                            actor=None, calibration=None):
    """显式参数版本，便于脚本/直接调用与测试。"""
    probe = require_probe(db, probe_id, lock=True)
    if not probe.enabled:
        raise HTTPException(409, "该探头已停用，不能开调灯单。")
    mode = _validate_mode(mode)
    tmin, tmax = _validate_targets(target_min_lux, target_max_lux)
    if minute is None or not 0 <= int(minute) <= 1439:
        raise HTTPException(422, "时刻须在 00:00–23:59 之间。")
    if calibration is None:
        calibration = _current_curve(db, probe_id, day, mode)

    candidates = integer_candidates(calibration.model, tmin, tmax)
    if not candidates:
        raise NoFeasibleInteger()

    row = AdjustmentOrder(
        probe_id=probe_id, day=day, mode=mode, minute=int(minute),
        target_min_lux=tmin, target_max_lux=tmax,
        candidate_readings=candidates, calibration_id=calibration.id,
        status=ORDER_OPEN, created_by=actor,
    )
    db.add(row)
    record(db, actor or "system", "open_adjustment_order",
           f"{probe.code}/{day}/{minute}/{mode}")
    db.commit()
    db.refresh(row)
    return row


def open_order(db, payload, actor=None):
    """HTTP 入口：吸收别名字段后开单。payload 可为 dict / Pydantic 模型。"""
    from .adjustment_schema import normalize_order_payload
    try:
        fields = normalize_order_payload(payload)
    except ValueError as exc:
        raise _bad_request(exc) from None
    probe_id = _resolve_probe_id(db, fields)
    if fields["day"] is None:
        raise HTTPException(422, "开调灯单须指定日期。")
    if fields["mode"] is None:
        raise HTTPException(422, "开调灯单须指定档位。")
    if fields["minute"] is None:
        raise HTTPException(422, "开调灯单须指定时刻。")
    tmin, tmax = _validate_targets(fields["target_min"], fields["target_max"])
    return create_adjustment_order(
        db, probe_id=probe_id, day=fields["day"], mode=fields["mode"],
        minute=fields["minute"], target_min_lux=tmin, target_max_lux=tmax, actor=actor)


# 命名别名
create_order = open_order
open_adjustment_order = open_order
create_adjustment_order_from_payload = open_order


def list_orders(db, *, day=None, probe_id=None, limit=200):
    query = select(AdjustmentOrder).order_by(AdjustmentOrder.id.desc())
    if day is not None:
        query = query.where(AdjustmentOrder.day == day)
    if probe_id is not None:
        query = query.where(AdjustmentOrder.probe_id == probe_id)
    return list(db.scalars(query.limit(limit)))


def find_minute_receipt(db, *, probe_id, day, mode, minute):
    return db.scalar(select(ConversionReceipt).where(
        ConversionReceipt.probe_id == probe_id, ConversionReceipt.day == day,
        ConversionReceipt.mode == mode, ConversionReceipt.minute == minute))


def _replay(db, order, *, raw):
    receipt = None
    if order.receipt_id is not None:
        receipt = db.get(ConversionReceipt, order.receipt_id)
    if receipt is None:
        receipt = find_minute_receipt(
            db, probe_id=order.probe_id, day=order.day, mode=order.mode, minute=order.minute)
    if receipt is None:
        return None
    if raw is not None and order.posted_raw_lux is not None \
            and float(raw) != float(order.posted_raw_lux):
        raise HTTPException(
            409, "这张调灯单已按另一个读数入账；同单同读数重试才能取回原凭证。")
    version = db.get(Calibration, receipt.calibration_id).version
    return map_retest(order, receipt, version, replayed=True), receipt


def submit_retest(db, order_id, raw_value, actor=None):
    """拿单复测并与签发同时提交。返回 (响应dict, HTTP状态, ORM凭证)。"""
    from .adjustment_schema import coerce_integer_reading

    order = db.get(AdjustmentOrder, order_id)
    if order is None:
        raise HTTPException(404, "找不到这张调灯单。")

    raw = None
    if raw_value is not None:
        try:
            raw = coerce_integer_reading(raw_value)
        except ValueError as exc:
            raise _bad_request(exc) from None

    # 先锁安装点（与普通抄录、签发切换同一把行锁），再锁调灯单。
    probe = require_probe(db, order.probe_id, lock=True)
    db.refresh(order, with_for_update=True)

    already = order.receipt_id is not None or order.status == ORDER_POSTED
    if already:
        replayed = _replay(db, order, raw=raw)
        if replayed is not None:
            return replayed[0], 200, replayed[1]
        # 状态说已入账但凭证丢失属于数据异常，继续走入账流程尝试修复。

    if raw is None:
        raise HTTPException(422, "请提交探头显示的整数复测读数。")

    # 普通抄录（或其它调灯单）已占这一分钟：退回。
    occupied = find_minute_receipt(
        db, probe_id=order.probe_id, day=order.day, mode=order.mode, minute=order.minute)
    if occupied is not None:
        raise HTTPException(409, "这一分钟已有普通抄录入账，调灯复测退回，不能重复占用该分钟。")

    if not probe.enabled:
        raise HTTPException(409, "该探头已停用，不能签发新读数。")

    # 复测一律按“提交瞬间的现行曲线”校验（曲线可能已被替换）。
    slot = current_slot(db, order.probe_id, order.day, order.mode, lock=True)
    if slot is None:
        raise HTTPException(409, "该日和亮暗档没有有效换算单。")
    calibration = db.get(Calibration, slot.calibration_id)
    if not calibration.start_minute <= order.minute < calibration.end_minute:
        raise HTTPException(409, "读数时间不在已签发换算窗口，不能外推。")
    if not calibration.model["raw_knots"][0] <= raw <= calibration.model["raw_knots"][-1]:
        raise HTTPException(409, "实测整数读数超出当前曲线见证样本范围，需要补采，不能外推。")

    converted = round(float(adjust(calibration.model, [raw])[0]), 2)
    if not order.target_min_lux <= converted <= order.target_max_lux:
        raise HTTPException(
            409,
            f"按现行分位曲线复测换算为 {converted:g} lx，不在调灯单原目标 "
            f"[{order.target_min_lux:g}, {order.target_max_lux:g}] lx 内，不予入账。")

    receipt = ConversionReceipt(
        probe_id=order.probe_id, calibration_id=calibration.id, day=order.day,
        mode=order.mode, minute=order.minute, raw_lux=float(raw),
        adjusted_lux=converted, entered_by=actor or order.created_by or "operator")
    db.add(receipt)
    db.flush()

    order.receipt_id = receipt.id
    order.status = ORDER_POSTED
    order.posted_raw_lux = float(raw)
    order.entered_by = actor

    record(db, actor or "system", "post_adjustment_reading",
           f"{probe.code}/{order.day}/{order.minute}/{raw}")
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        # 并发下同单/同分钟可能已被另一请求入账：同读数取回原凭证。
        fresh = load_order(db, order_id, lock=True)
        replayed = _replay(db, fresh, raw=raw)
        if replayed is not None:
            return replayed[0], 200, replayed[1]
        raise HTTPException(409, "相同编号或时段已有记录，请刷新后再试。") from None

    db.refresh(receipt)
    return map_retest(order, receipt, calibration.version, replayed=False), 201, receipt


def submit_retest_payload(db, order_id, payload, actor=None):
    from .adjustment_schema import extract_reading
    if isinstance(payload, dict):
        raw_value = extract_reading(payload)
    else:
        raw_value = extract_reading(
            {**payload.model_dump(exclude_none=True), **(getattr(payload, "__pydantic_extra__", None) or {})})
    return submit_retest(db, order_id, raw_value, actor)


def submit_by_payload(db, payload, actor=None):
    """支持请求体带 order_id，或直接用探头/日期/档位/时刻自然键定位调灯单。"""
    from .adjustment_schema import normalize_order_payload
    try:
        fields = normalize_order_payload(payload)
    except ValueError as exc:
        raise _bad_request(exc) from None
    order_id = fields.get("order_id")
    if order_id is None and fields["probe_id"] is not None and fields["day"] is not None \
            and fields["mode"] is not None and fields["minute"] is not None:
        row = db.scalar(select(AdjustmentOrder).where(
            AdjustmentOrder.probe_id == fields["probe_id"],
            AdjustmentOrder.day == fields["day"],
            AdjustmentOrder.mode == _validate_mode(fields["mode"]),
            AdjustmentOrder.minute == fields["minute"],
        ).order_by(AdjustmentOrder.id.desc()))
        if row is not None:
            order_id = row.id
    if order_id is None:
        raise HTTPException(422, "须指定要复测签发的调灯单（order_id 或探头/档位/时刻）。")
    return submit_retest(db, int(order_id), fields.get("reading"), actor)


# 命名别名
retest_order = submit_retest
confirm_order = submit_retest
issue_order = submit_retest
