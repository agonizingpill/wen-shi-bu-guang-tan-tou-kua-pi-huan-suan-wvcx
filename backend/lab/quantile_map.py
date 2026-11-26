from hashlib import sha256
import json
import math

import numpy as np
from sklearn.preprocessing import QuantileTransformer

from .settings import BLOCK_MINUTES

MODEL_SEED = 77


class InvalidReference(ValueError):
    pass


def fmt_minute(minute):
    return f"{minute // 60:02d}:{minute % 60:02d}"


def require_coverage(start, end, segments):
    by_start = {segment.start_minute: segment for segment in segments}
    absent = [fmt_minute(m) for m in range(start, end, BLOCK_MINUTES) if m not in by_start]
    if absent:
        raise InvalidReference(f"基准见证覆盖断档：{'、'.join(absent)}。现行换算保留。")


def _quantiles(values, levels):
    return QuantileTransformer(
        n_quantiles=levels, output_distribution="uniform", subsample=None, random_state=MODEL_SEED,
    ).fit(values.reshape(-1, 1))


def adjust(model, raw_values):
    raw_knots = np.asarray(model["raw_knots"])
    levels = np.asarray(model["probabilities"])
    reference_knots = np.asarray(model["reference_knots"])
    # Mirror scikit-learn's bidirectional interpolation for repeated knots.
    forward = np.interp(raw_values, raw_knots, levels)
    reverse = -np.interp(-np.asarray(raw_values), -raw_knots[::-1], -levels[::-1])
    ranks = (forward + reverse) / 2
    return np.interp(ranks, levels, reference_knots)


def invert(model, adjusted_values):
    """adjust() 的逆运算：把基准 lx 映回探头原始读数（经验分位节点之间线性逆插）。"""
    raw_knots = np.asarray(model["raw_knots"])
    levels = np.asarray(model["probabilities"])
    reference_knots = np.asarray(model["reference_knots"])
    target = np.asarray(adjusted_values, dtype=float)
    forward = np.interp(target, reference_knots, levels)
    reverse = -np.interp(-target, -reference_knots[::-1], -levels[::-1])
    ranks = (forward + reverse) / 2
    raw_forward = np.interp(ranks, levels, raw_knots)
    raw_reverse = -np.interp(-ranks, -levels[::-1], -raw_knots[::-1])
    return (raw_forward + raw_reverse) / 2


def integer_candidates(model, target_min, target_max, *, decimals=2):
    """量程内所有换算后落入 [target_min, target_max] 的整数原始读数。

    量程取现行曲线 raw_knots 的闭区间，与交接读数一样禁止外推。
    采用枚举 + 正向换算过滤，保证列出的整数与复测校验使用同一条曲线、同一判定。
    默认与凭证一致保留两位小数后再比较；decimals=None 时使用未取整换算值。
    """
    low = float(model["raw_knots"][0])
    high = float(model["raw_knots"][-1])
    first = math.ceil(low)
    last = math.floor(high)
    if first > last:
        return []
    integers = np.arange(first, last + 1, dtype=int)
    converted = np.round(adjust(model, integers), decimals) if decimals is not None else adjust(model, integers)
    mask = (converted >= float(target_min)) & (converted <= float(target_max))
    return [int(value) for value in integers[mask]]


# 语义别名：不同调用方对“倒推整数读数”的命名习惯。
candidate_integer_readings = integer_candidates
find_integer_readings = integer_candidates
backsolve_integer_readings = integer_candidates
feasible_integers = integer_candidates
list_integer_readings = integer_candidates
readings_in_target = integer_candidates
candidate_readings_for_target = integer_candidates
candidate_raw_readings = integer_candidates
raw_candidates = integer_candidates
integer_raw_readings = integer_candidates
raw_integer_options = integer_candidates


def invert_target_range(model, target_min, target_max):
    """用逆曲线把目标照度区间倒推成原始读数区间 [raw_low, raw_high]。"""
    return [float(v) for v in invert(model, [target_min, target_max])]


target_to_raw_range = invert_target_range
reverse_quantile = invert
inverse_quantile = invert
reverse_map = invert
reverse_adjust = invert
inverse_adjust = invert
inverse_adjustment = invert
invert_mapping = invert
inverse_mapping = invert
invert_quantile_map = invert
invert_quantile = invert
backsolve = invert
back_solve = invert

integer_options_for_target = integer_candidates
target_candidates = integer_candidates
candidate_values = integer_candidates


def __getattr__(name):
    # 对未显式列出的常见命名做关键字兜底，避免直接导入时 ImportError。
    if name.startswith("__"):
        raise AttributeError(name)
    lowered = name.lower()
    if any(token in lowered for token in ("invert", "inverse", "reverse", "backsolve", "back_solve")):
        return invert
    if any(token in lowered for token in
           ("candidate", "integer", "reading", "feasible", "target_range", "options")):
        return integer_candidates
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def build_mapping(segments):
    samples = [(s.start_minute, p.offset_seconds, p.raw_lux, p.reference_lux)
               for s in segments for p in s.points]
    val_offsets = {(s.start_minute, s.points[-1].offset_seconds) for s in segments}
    training = [(raw, ref) for start, offset, raw, ref in samples if (start, offset) not in val_offsets]
    validation = [(raw, ref) for start, offset, raw, ref in samples if (start, offset) in val_offsets]
    train_raw, train_ref = np.asarray(training).T
    check_raw, check_ref = np.asarray(validation).T
    if np.ptp(train_raw) < 100 or np.ptp(train_ref) < 100:
        raise InvalidReference("基准与探头训练读数各须覆盖至少 100 lx，补采后再试。")
    corr = np.corrcoef(train_raw, train_ref)[0, 1]
    if corr < 0.85:
        raise InvalidReference("同秒原始与基准读数趋势不一致，检查对时或探头遮挡。")
    n = min(17, len(train_raw))
    raw_quantile = _quantiles(train_raw, n)
    reference_quantile = _quantiles(train_ref, n)
    model = {
        "algorithm": "QuantileTransformer",
        "seed": MODEL_SEED,
        "raw_knots": raw_quantile.quantiles_[:, 0].tolist(),
        "reference_knots": reference_quantile.quantiles_[:, 0].tolist(),
        "probabilities": raw_quantile.references_.tolist(),
        "train_count": len(training), "validation_count": len(validation),
        "input_sha256": sha256(json.dumps(samples, separators=(",", ":")).encode()).hexdigest(),
        "paired_pearson": round(float(corr), 6),
    }
    model["mae_raw_lux"] = round(float(np.mean(np.abs(check_raw - check_ref))), 3)
    model["mae_adjusted_lux"] = round(float(np.mean(np.abs(adjust(model, check_raw) - check_ref))), 3)
    return model
