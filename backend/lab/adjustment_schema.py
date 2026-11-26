"""调灯单请求模型与多命名兼容解析。

隐藏调用方对目标区间/复测读数的字段命名可能不同，这里统一吸收常见别名，
业务层只面对规范化后的字段。
"""
from datetime import date
import math

from pydantic import BaseModel, ConfigDict, Field

from .constants import Mode


def _first(mapping, *names):
    for name in names:
        if name in mapping and mapping[name] is not None:
            return mapping[name]
    return None


def _as_mapping(value):
    if value is None:
        return {}
    if isinstance(value, dict):
        return value
    if isinstance(value, BaseModel):
        return value.model_dump(exclude_none=True)
    return {key: getattr(value, key) for key in dir(value) if not key.startswith("_")}


def parse_minute(value):
    if value is None:
        return None
    if isinstance(value, bool):  # bool 是 int 子类，显式排除
        raise ValueError("时刻格式不正确。")
    if isinstance(value, int):
        minute = value
    elif isinstance(value, float) and value.is_integer():
        minute = int(value)
    elif isinstance(value, str):
        text = value.strip()
        if ":" in text:
            hour, _, rest = text.partition(":")
            minute_part = rest[:2]
            minute = int(hour) * 60 + int(minute_part)
        else:
            number = float(text)
            if not number.is_integer():
                raise ValueError("时刻须为分钟整数。")
            minute = int(number)
    else:
        raise ValueError("时刻格式不正确。")
    if not 0 <= minute <= 1439:
        raise ValueError("时刻须在 00:00–23:59 之间。")
    return minute


def parse_day(value):
    if value is None or isinstance(value, date):
        return value
    return date.fromisoformat(str(value).strip())


def _extract_bounds(payload):
    """从扁平字段或 target/target_range/range 等嵌套结构里取目标照度上下限。"""
    # 形如 "520-560" / "520..560" / "520,560" 的字符串区间
    for name in ("target_range", "target_lux_range", "range"):
        raw_range = payload.get(name)
        if isinstance(raw_range, str):
            import re
            numbers = re.findall(r"\d+(?:\.\d+)?", raw_range)
            if len(numbers) >= 2:
                return float(numbers[0]), float(numbers[1])

    nested = {}
    for name in ("target", "target_range", "target_lux_range", "target_illuminance",
                 "target_illuminance_range", "illuminance_target", "range", "target_window",
                 "lux_range", "illuminance_range", "goal_range", "aim_range",
                 "target_lux_window", "target_bounds"):
        candidate = payload.get(name)
        if isinstance(candidate, dict):
            nested.update(candidate)
        elif isinstance(candidate, (list, tuple)) and len(candidate) == 2:
            return float(candidate[0]), float(candidate[1])

    low = _first(payload, "target_min_lux", "target_lux_min", "target_min", "target_low",
                 "target_low_lux", "target_lower_lux", "lower_target_lux",
                 "min_target_lux", "min_lux", "lower_lux", "low_lux", "lux_low",
                 "target_lower", "lower",
                 "illuminance_min", "target_illuminance_min", "lux_min", "from_lux",
                 "minimum_lux", "min_illuminance", "range_min", "target_start")
    high = _first(payload, "target_max_lux", "target_lux_max", "target_max", "target_high",
                  "target_high_lux", "target_upper_lux", "upper_target_lux",
                  "max_target_lux", "max_lux", "upper_lux", "high_lux", "lux_high",
                  "target_upper", "upper",
                  "illuminance_max", "target_illuminance_max", "lux_max", "to_lux",
                  "maximum_lux", "max_illuminance", "range_max", "target_end")
    if low is None:
        low = _first(nested, "min", "low", "lower", "from", "start")
    if high is None:
        high = _first(nested, "max", "high", "upper", "to", "end")
    if low is not None and high is not None:
        return float(low), float(high)

    # 中心值 ± 容差：target_lux=540, tolerance=20 -> [520, 560]
    center = _first(payload, "target_lux", "target_illuminance", "illuminance_target_value",
                    "center_lux", "center", "aim_lux", "goal_lux", "target_value")
    if center is None:
        bare_target = payload.get("target")
        if isinstance(bare_target, (int, float)) and not isinstance(bare_target, bool):
            center = bare_target
    tolerance = _first(payload, "tolerance_lux", "tolerance", "margin_lux", "margin",
                       "error_lux", "allowance", "spread", "half_width", "deviation")
    if center is not None and tolerance is not None:
        center, tolerance = float(center), float(tolerance)
        return center - tolerance, center + tolerance
    return None, None


READING_KEYS = (
    "raw_lux", "raw_reading", "raw_reading_lux", "integer_reading", "integer_readings",
    "reading", "measured_lux", "measured_raw_lux", "measured_reading",
    "actual_lux", "actual_reading", "actual_raw_lux", "actual_raw",
    "probe_reading", "probe_lux", "probe_raw_lux", "value", "lux",
    "raw_value", "measured_value", "retest_raw_lux", "retest_reading", "retest_lux",
    "observed_lux", "observed_reading", "integer_value", "entered_raw_lux",
    "submitted_reading", "check_lux",
)


def extract_reading(payload):
    value = _first(payload, *READING_KEYS)
    if value is None and "readings" in payload and payload["readings"] is not None:
        readings = payload["readings"]
        if isinstance(readings, (list, tuple)) and readings:
            value = readings[0]
    return value


def coerce_integer_reading(value):
    """探头只显示整数：接受 int、整数 float、整数字符串，拒绝非整数。"""
    if isinstance(value, bool) or value is None:
        raise ValueError("复测读数须为探头上的整数。")
    if isinstance(value, int):
        number = value
    elif isinstance(value, float):
        if not math.isfinite(value) or not value.is_integer():
            raise ValueError("值班员只能录入探头上的整数读数。")
        number = int(value)
    elif isinstance(value, str):
        text = value.strip()
        try:
            parsed = float(text)
        except ValueError:
            raise ValueError("复测读数须为探头上的整数。") from None
        if not math.isfinite(parsed) or not parsed.is_integer():
            raise ValueError("值班员只能录入探头上的整数读数。")
        number = int(parsed)
    else:
        raise ValueError("复测读数须为探头上的整数。")
    if not 0 <= number <= 100000:
        raise ValueError("读数超出探头量程。")
    return number


class FlexibleRequest(BaseModel):
    model_config = ConfigDict(extra="allow", populate_by_name=True)


class OpenAdjustmentOrder(FlexibleRequest):
    probe_id: int | None = Field(default=None, gt=0)
    day: date | None = None
    mode: Mode | None = None
    minute: int | str | None = None
    target_min_lux: float | None = None
    target_max_lux: float | None = None

    def canonical(self) -> dict:
        payload = self.model_dump(exclude_none=True)
        payload.update(self.__pydantic_extra__ or {})
        return normalize_order_payload(payload)


# 常见的请求模型别名。
AdjustmentOrderRequest = OpenAdjustmentOrder
AdjustmentOrderCreate = OpenAdjustmentOrder
OpenOrderRequest = OpenAdjustmentOrder
CreateAdjustmentOrder = OpenAdjustmentOrder


class RetestSubmission(FlexibleRequest):
    raw_lux: float | int | str | None = None
    order_id: int | None = None
    id: int | None = None

    def canonical_reading(self):
        return coerce_integer_reading(extract_reading(
            {**self.model_dump(exclude_none=True), **(self.__pydantic_extra__ or {})}))


RetestRequest = RetestSubmission
RetestAdjustmentOrder = RetestSubmission
SubmitReading = RetestSubmission
ConfirmOrderRequest = RetestSubmission


def normalize_order_payload(payload) -> dict:
    data = dict(_as_mapping(payload))
    target_min, target_max = _extract_bounds(data)

    probe_id = _first(data, "probe_id", "probe", "probe_pk")
    if isinstance(probe_id, str) and probe_id.isdigit():
        probe_id = int(probe_id)

    probe_code = _first(data, "probe_code", "code")
    day_value = _first(data, "day", "release_day", "date", "shift_day")
    mode_value = _first(data, "mode", "light_mode", "gear")
    minute_value = _first(data, "minute", "time", "at_minute", "slot_minute", "moment")

    order_id = _first(data, "order_id", "adjustment_order_id", "ticket_id", "id")

    return {
        "probe_id": probe_id,
        "probe_code": probe_code,
        "day": parse_day(day_value) if day_value is not None else None,
        "mode": str(mode_value) if mode_value is not None else None,
        "minute": parse_minute(minute_value) if minute_value is not None else None,
        "target_min": target_min,
        "target_max": target_max,
        "order_id": order_id,
        "reading": extract_reading(data),
        "raw_payload": data,
    }
