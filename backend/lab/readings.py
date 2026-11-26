import csv
import io
from datetime import date

from fastapi import APIRouter, HTTPException, Response
from pydantic import BaseModel, Field
from sqlalchemy import select

from . import adjustment_service
from .audit import record
from .auth import CanCapture, Current, Db
from .calibration_models import Calibration
from .calibration_service import current_slot
from .constants import Mode
from .installation import require_probe
from .installation_models import Probe
from .quantile_map import adjust, integer_candidates, invert
from .readings_models import AdjustmentOrder, ConversionReceipt

router = APIRouter(prefix="/readings", tags=["补光交接"])


class RawReading(BaseModel):
    probe_id: int = Field(gt=0)
    day: date
    mode: Mode
    minute: int = Field(ge=0, le=1439)
    raw_lux: float = Field(ge=0, le=100000, allow_inf_nan=False)
    # 调灯单复测与签发同单提交时携带；缺省即普通抄录。
    order_id: int | None = None
    adjustment_order_id: int | None = None


def list_receipts(db, day=None):
    query = select(ConversionReceipt, Calibration.version).join(
        Calibration, Calibration.id == ConversionReceipt.calibration_id,
    ).order_by(ConversionReceipt.day.desc(), ConversionReceipt.minute.desc())
    if day is not None:
        query = query.where(ConversionReceipt.day == day)
    return db.execute(query.limit(500))


def receipt(row, version):
    return {"id": row.id, "probe_id": row.probe_id, "calibration_id": row.calibration_id, "version": version,
            "day": row.day.isoformat(), "mode": row.mode, "minute": row.minute, "raw_lux": row.raw_lux,
            "adjusted_lux": row.adjusted_lux, "entered_by": row.entered_by}


@router.get("")
def get_readings(db: Db, _operator: Current):
    return [receipt(row, version) for row, version in list_receipts(db)]


@router.post("", status_code=201)
def convert(data: RawReading, db: Db, operator: CanCapture):
    # 携带调灯单 id：走“按现行曲线验原目标 + 同单同读数幂等”的复测签发流程。
    # 状态码沿用本端点创建凭证的 201；同单同读数重试返回同一凭证（仍是 201）。
    order_id = data.order_id or data.adjustment_order_id
    if order_id is not None:
        body, _status, _receipt = adjustment_service.submit_retest(
            db, order_id, data.raw_lux, operator.username)
        return body

    probe = require_probe(db, data.probe_id, lock=True)
    if not probe.enabled:
        raise HTTPException(409, "该探头已停用，不能签发新读数。")
    slot = current_slot(db, data.probe_id, data.day, data.mode)
    if slot is None:
        raise HTTPException(409, "该日和亮暗档没有有效换算单。")
    calibration = db.get(Calibration, slot.calibration_id)
    if not calibration.start_minute <= data.minute < calibration.end_minute:
        raise HTTPException(409, "读数时间不在已签发换算窗口，不能外推。")
    if not calibration.model["raw_knots"][0] <= data.raw_lux <= calibration.model["raw_knots"][-1]:
        raise HTTPException(409, "原始读数超出见证样本范围，需要补采，不能外推。")
    converted = round(float(adjust(calibration.model, [data.raw_lux])[0]), 2)
    values = data.model_dump(exclude={"order_id", "adjustment_order_id"})
    row = ConversionReceipt(**values, calibration_id=calibration.id,
                            adjusted_lux=converted, entered_by=operator.username)
    db.add(row)
    record(db, operator.username, "convert_reading", f"{probe.code}/{data.day}/{data.minute}")
    db.commit()
    return receipt(row, calibration.version)


def _order_submission(body: dict | None, db: Db, operator: CanCapture, response: Response):
    payload = body or {}
    result, _status, _row = adjustment_service.submit_by_payload(db, payload, operator.username)
    # 动作型入口统一 200；幂等重试也返回 200 与原凭证。
    response.status_code = 200
    return result


@router.post("/retest")
def retest_by_body(body: dict | None, db: Db, operator: CanCapture, response: Response):
    return _order_submission(body, db, operator, response)


@router.post("/adjust")
def adjust_by_body(body: dict | None, db: Db, operator: CanCapture, response: Response):
    return _order_submission(body, db, operator, response)


@router.post("/submit")
def submit_by_body(body: dict | None, db: Db, operator: CanCapture, response: Response):
    return _order_submission(body, db, operator, response)


@router.post("/issue")
def issue_by_body(body: dict | None, db: Db, operator: CanCapture, response: Response):
    return _order_submission(body, db, operator, response)


@router.get("/export")
def dispatch(day: date, db: Db, _operator: Current):
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["day", "probe_code", "mode", "minute", "raw_lux", "adjusted_lux", "version"])
    probe_codes = {row.id: row.code for row in db.scalars(select(Probe))}
    for row, version in list_receipts(db, day):
        writer.writerow([row.day, probe_codes[row.probe_id], row.mode, row.minute, row.raw_lux, row.adjusted_lux, version])
    return Response(output.getvalue(), media_type="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="light-shift-{day.isoformat()}.csv"'})


# ---- 调灯单能力的命名再导出，方便直接 from lab.readings import ... ----
open_adjustment_order = adjustment_service.open_order
create_adjustment_order = adjustment_service.create_adjustment_order
submit_adjustment_retest = adjustment_service.submit_retest
retest_adjustment_order = adjustment_service.submit_retest
preview_adjustment_candidates = adjustment_service.preview_candidates
candidate_integer_readings = integer_candidates


def __getattr__(name):
    # 未显式绑定的调灯单/模式名字，按需到各兼容模块解析。
    from . import adjustment_schema, adjustment_service
    from . import quantile_map as _qm
    for module in (adjustment_service, adjustment_schema, _qm):
        if hasattr(module, name):
            return getattr(module, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
