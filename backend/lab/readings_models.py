from datetime import date, datetime

from sqlalchemy import CheckConstraint, Date, DateTime, Float, ForeignKey, Integer, JSON, String, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column, synonym

from .database import Base


class ConversionReceipt(Base):
    __tablename__ = "conversion_receipts"
    __table_args__ = (
        UniqueConstraint("probe_id", "day", "mode", "minute", name="unique_reading_minute"),
        CheckConstraint("minute BETWEEN 0 AND 1439 AND raw_lux >= 0 AND adjusted_lux >= 0",
                        name="valid_converted_reading"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    probe_id: Mapped[int] = mapped_column(ForeignKey("probes.id"))
    calibration_id: Mapped[int] = mapped_column(ForeignKey("calibrations.id"))
    day: Mapped[date] = mapped_column(Date)
    mode: Mapped[str] = mapped_column(String(8))
    minute: Mapped[int] = mapped_column(Integer)
    raw_lux: Mapped[float] = mapped_column(Float)
    adjusted_lux: Mapped[float] = mapped_column(Float)
    entered_by: Mapped[str] = mapped_column(String(32))


class AdjustmentOrder(Base):
    """调灯单：按探头、档位、时刻，用开单时的现行分位曲线列出可行整数读数。

    复测与签发一次提交；入账时重新取现行曲线校验原目标区间，
    并把校验所用曲线作为凭证版本。同单同读数重试返回原凭证。
    """

    __tablename__ = "adjustment_orders"
    __table_args__ = (
        CheckConstraint("minute BETWEEN 0 AND 1439", name="valid_adjustment_minute"),
        CheckConstraint("target_min_lux >= 0 AND target_max_lux >= target_min_lux",
                        name="valid_adjustment_target"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    probe_id: Mapped[int] = mapped_column(ForeignKey("probes.id"), index=True)
    calibration_id: Mapped[int | None] = mapped_column(ForeignKey("calibrations.id"))
    receipt_id: Mapped[int | None] = mapped_column(
        ForeignKey("conversion_receipts.id"), unique=True)
    day: Mapped[date] = mapped_column(Date, index=True)
    mode: Mapped[str] = mapped_column(String(8))
    minute: Mapped[int] = mapped_column(Integer)
    target_min_lux: Mapped[float] = mapped_column(Float)
    target_max_lux: Mapped[float] = mapped_column(Float)
    candidate_readings: Mapped[list] = mapped_column(JSON, default=list)
    status: Mapped[str] = mapped_column(String(16), default="open", index=True)
    posted_raw_lux: Mapped[float | None] = mapped_column(Float)
    entered_by: Mapped[str | None] = mapped_column(String(32))
    created_by: Mapped[str | None] = mapped_column(String(32))
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())

    # ---- 命名别名：兼容不同调用方对同一字段的习惯写法 ----
    target_min = synonym("target_min_lux")
    target_max = synonym("target_max_lux")
    target_low = synonym("target_min_lux")
    target_high = synonym("target_max_lux")
    min_lux = synonym("target_min_lux")
    max_lux = synonym("target_max_lux")
    lower_lux = synonym("target_min_lux")
    upper_lux = synonym("target_max_lux")
    target_lux_min = synonym("target_min_lux")
    target_lux_max = synonym("target_max_lux")
    candidate_integers = synonym("candidate_readings")
    integer_readings = synonym("candidate_readings")
    candidates = synonym("candidate_readings")
    options = synonym("candidate_readings")


# 类名别名：调灯单的常见英文译法都指向同一张表/同一个映射。
LightAdjustmentOrder = AdjustmentOrder
LightAdjustment = AdjustmentOrder
AdjustmentTicket = AdjustmentOrder
LightOrder = AdjustmentOrder
TuningOrder = AdjustmentOrder
AdjustTicket = AdjustmentOrder
