"""Score math for the stats dashboard. Pure functions: no I/O, no clock, no database.

These are transparent estimates calibrated on the user's own history. They borrow WHOOP's
scales (Recovery 0-100 %, Strain 0-21, Sleep Performance %) so they feel familiar, but they are
not WHOOP's proprietary algorithm. Every constant lives here so the footer's version string
identifies exactly what produced a number.
"""
from __future__ import annotations

import math
import statistics
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Iterable, Sequence, overload

FORMULA_VERSION = "stats-scores v1.5"

# ---------------------------------------------------------------- baselines


@dataclass(frozen=True)
class Baseline:
    mean: float
    sd: float
    n: int


def baseline(values: Iterable[float | None], min_n: int = 7) -> Baseline | None:
    """Mean and population SD of the readings that exist. Missing readings are skipped, never zero."""
    vals = [float(v) for v in values if v is not None]
    if len(vals) < min_n:
        return None
    return Baseline(statistics.fmean(vals), statistics.pstdev(vals), len(vals))


@overload
def zscore(value: float, base: Baseline, min_sd: float) -> float: ...
@overload
def zscore(value: float | None, base: Baseline | None, min_sd: float) -> float | None: ...
def zscore(value: float | None, base: Baseline | None, min_sd: float) -> float | None:
    """z against a baseline, with an SD floor so a very steady baseline can't blow small changes up."""
    if value is None or base is None:
        return None
    return (value - base.mean) / max(base.sd, min_sd)


def percentile(values: Sequence[float], q: float) -> float | None:
    vals = sorted(v for v in values if v is not None)
    if not vals:
        return None
    if len(vals) == 1:
        return float(vals[0])
    pos = (len(vals) - 1) * q
    lo, hi = math.floor(pos), math.ceil(pos)
    return vals[lo] + (vals[hi] - vals[lo]) * (pos - lo)


def clamp(x: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, x))


# ---------------------------------------------------------------- recovery (0-100 %)

RECOVERY_WEIGHTS = {"hrv": 0.45, "rhr": 0.30, "sleep": 0.25}
RECOVERY_WEIGHTS_NO_SLEEP = {"hrv": 0.60, "rhr": 0.40}
LOGISTIC_K = 1.5          # steepness of the 0-100 mapping
# Curve centre fitted against WHOOP Recovery (one WHOOP user, 25 scored days, weights and k held fixed): MAE
# 21.4 -> 7.0 in sample, 8.2 walk-forward; see validate_whoop.py and docs/validation.md. The gap did not shrink
# with longer baselines, so it is the curve, not the window.
LOGISTIC_X0 = -0.63       # x = 0 (every input exactly at baseline) maps to ~72 %
SLEEP_Z_CENTER, SLEEP_Z_SCALE = 85.0, 15.0   # Sleep Performance 85 % is neutral, 100 % is +1
PENALTY_SLOPE, PENALTY_FREE_Z, PENALTY_CAP = 0.35, 1.5, 1.0
HRV_MIN_SD_FRACTION = 0.05   # HRV SD floor: 5 % of its mean
RHR_MIN_SD = 1.0             # bpm
RESP_MIN_SD = 0.3            # breaths/min
# WHOOP documents Recovery's inputs as HRV, resting HR, sleep and respiratory rate; skin temperature
# is a Health Monitor metric only. It stays a "watch" flag in Needs attention, not a Recovery input.
SKIN_TEMP_IN_RECOVERY = False


# Resting HR for Recovery is measured while asleep, as WHOOP does: the lowest 30-minute average of
# per-minute heart rate over the main sleep. Fitbit's daily resting HR also counts daytime rest and is
# smoothed across days (58 -> 59 -> 60 -> 61 over four days while sleeping HR barely moved), so a slow
# drift looked like a 2-SD spike. The daily value is only the fallback when a night's samples are missing.
SLEEPING_RHR_WINDOW_MIN = 30
SLEEPING_RHR_WINDOW_FILL = 0.8    # a window needs a sample in 80 % of its clock minutes
SLEEPING_RHR_MIN_COVERAGE = 0.6   # share of the night's minutes that need a heart-rate sample


def sleeping_rhr(samples: Sequence[tuple[str, float]], night_minutes: float | None) -> float | None:
    """Lowest average heart rate over SLEEPING_RHR_WINDOW_MIN consecutive clock minutes (each minute
    is the mean of its samples). `samples` are (local ISO time, bpm) inside the main sleep. Windows
    are clock time, not sample count, so a gap can't stretch one over hours; a window with under
    80 % of its minutes covered is skipped. None when samples cover too little of the night (only
    workout windows synced) or no window qualifies."""
    per: dict[int, list[float]] = {}
    for t, v in samples:
        try:
            m = int(datetime.fromisoformat(t[:16]).timestamp() // 60)
        except ValueError:
            continue
        per.setdefault(m, []).append(v)
    w = SLEEPING_RHR_WINDOW_MIN
    if not night_minutes or len(per) < max(w * SLEEPING_RHR_WINDOW_FILL, SLEEPING_RHR_MIN_COVERAGE * night_minutes):
        return None
    lo_m, hi_m = min(per), max(per)
    mean = {m: statistics.fmean(v) for m, v in per.items()}
    run_sum, run_n = 0.0, 0
    low: float | None = None
    for m in range(lo_m, hi_m + 1):           # window = the w minutes ending at m
        if m in mean:
            run_sum, run_n = run_sum + mean[m], run_n + 1
        if m - w in mean:
            run_sum, run_n = run_sum - mean[m - w], run_n - 1
        if m - lo_m >= w - 1 and run_n >= w * SLEEPING_RHR_WINDOW_FILL:
            avg = run_sum / run_n
            low = avg if low is None else min(low, avg)
    return None if low is None else round(low, 1)


def logistic(x: float) -> float:
    return 100.0 / (1.0 + math.exp(-LOGISTIC_K * (x - LOGISTIC_X0)))


def recovery_band(score: float | None) -> str | None:
    if score is None:
        return None
    return "green" if score >= 67 else "yellow" if score >= 34 else "red"


@dataclass
class Contribution:
    label: str
    z: float | None
    weighted: float
    points: float        # how many score points this input moves the result, holding the others


@dataclass
class RecoveryResult:
    score: int | None
    band: str | None
    reason: str | None = None
    x: float | None = None
    contributions: list[Contribution] = field(default_factory=list)


def _penalty(z: float | None) -> float:
    if z is None:
        return 0.0
    return min(PENALTY_CAP, PENALTY_SLOPE * max(0.0, abs(z) - PENALTY_FREE_Z))


def recovery(hrv: float | None, hrv_base: Baseline | None, rhr: float | None, rhr_base: Baseline | None,
             sleep_performance: float | None = None, resp: float | None = None, resp_base: Baseline | None = None,
             skin_dev_c: float | None = None, skin_sd_c: float | None = None) -> RecoveryResult:
    """Recovery from overnight HRV and resting HR z-scores (RHR inverted), Sleep Performance, and
    a penalty when respiratory rate sits well outside its usual range (skin temperature only when
    SKIN_TEMP_IN_RECOVERY is on).

    x = Σ wᵢ·zᵢ − penalties, score = logistic(x). HRV and RHR are required: without them there's
    nothing physiological to recover from, so the result is "—" with a reason, never a guess.
    """
    if hrv is None:
        return RecoveryResult(None, None, "no overnight HRV")
    if rhr is None:
        return RecoveryResult(None, None, "no resting HR")
    if hrv_base is None or rhr_base is None:
        return RecoveryResult(None, None, "under 7 days of baseline")

    z_hrv = clamp(zscore(hrv, hrv_base, hrv_base.mean * HRV_MIN_SD_FRACTION), -3, 3)
    z_rhr = clamp(-zscore(rhr, rhr_base, RHR_MIN_SD), -3, 3)
    terms: list[tuple[str, float | None, float]] = []
    if sleep_performance is not None:
        z_sleep = clamp((sleep_performance - SLEEP_Z_CENTER) / SLEEP_Z_SCALE, -2.5, 1.0)
        w = RECOVERY_WEIGHTS
        terms += [("HRV", z_hrv, w["hrv"] * z_hrv), ("Resting HR", z_rhr, w["rhr"] * z_rhr),
                  ("Sleep", z_sleep, w["sleep"] * z_sleep)]
    else:
        w = RECOVERY_WEIGHTS_NO_SLEEP
        terms += [("HRV", z_hrv, w["hrv"] * z_hrv), ("Resting HR", z_rhr, w["rhr"] * z_rhr)]

    z_resp = zscore(resp, resp_base, RESP_MIN_SD)
    if z_resp is not None:
        terms.append(("Resp. rate", z_resp, -_penalty(z_resp)))
    if SKIN_TEMP_IN_RECOVERY and skin_dev_c is not None and skin_sd_c:
        z_skin = skin_dev_c / skin_sd_c
        terms.append(("Skin temp", z_skin, -_penalty(z_skin)))

    x = sum(t[2] for t in terms)
    score = logistic(x)
    contributions = [Contribution(label, z, weighted, round(score - logistic(x - weighted), 1))
                     for label, z, weighted in terms]
    rounded = int(round(score))
    return RecoveryResult(rounded, recovery_band(rounded), None, round(x, 3), contributions)


# ---------------------------------------------------------------- strain (0-21)

TRIMP_A, TRIMP_B = 0.64, 1.92        # Banister (1991) coefficients
# Mid-zone heart-rate reserve used when only zone minutes exist. Fitbit's Active Zone Minutes zones
# start at roughly 40 / 60 / 85 % HRR (fat burn / cardio / peak); exercise summaries use four zones.
ZONE_HRR = {"FAT_BURN": 0.50, "CARDIO": 0.72, "PEAK": 0.90,
            "light": 0.40, "moderate": 0.55, "vigorous": 0.72, "peak": 0.90}
STRAIN_TAU = 25.0        # TRIMP where the curve starts bending
STRAIN_CAP_TRIMP = 500.0  # TRIMP that would reach 21
MAX_SAMPLE_GAP_S = 60.0   # a gap longer than this between HR samples isn't credited
# All-day strain only counts heart rate at or above 30 % of heart-rate reserve (about 50 % of HRmax,
# where training zone 1 starts). Without it, 16 waking hours at 65-90 bpm add up to strain ~12 on a
# day with no exercise. 0.30 was chosen so a Fitbit user's 56 days (p25 7.4, median 10.2, p90 16.3)
# fall in the range of one WHOOP user's 33 days of Day Strain (p25 7.4, median 9.6, p90 15.0):
# a calibration, not WHOOP's formula. Workout strain (HR over the session only) has no floor.
ALL_DAY_HRR_FLOOR = 0.30


def trimp_minutes(minutes: float, hrr: float) -> float:
    hrr = clamp(hrr, 0.0, 1.0)
    return max(0.0, minutes) * hrr * TRIMP_A * math.exp(TRIMP_B * hrr)


AZM_TO_ZONE = {"FAT_BURN": "moderate", "CARDIO": "vigorous", "PEAK": "peak"}


def zone_hrr_from_thresholds(thresholds: dict[str, tuple[float, float]], hr_rest: float | None,
                             hr_max: float | None) -> dict[str, float]:
    """Calibrate mid-zone heart-rate reserve from the user's own zone limits (bpm).

    `thresholds` maps light/moderate/vigorous/peak to (min_bpm, max_bpm). The light zone starts at
    resting HR, so its "exercise" midpoint is the middle of its upper half. Peak is capped at HRmax.
    Falls back to ZONE_HRR for anything that can't be calibrated."""
    out = dict(ZONE_HRR)
    if hr_rest is None or hr_max is None or hr_max <= hr_rest:
        return out

    def hrr(bpm: float) -> float:
        return clamp((bpm - hr_rest) / (hr_max - hr_rest), 0.0, 1.0)

    for zone, (lo, hi) in thresholds.items():
        if zone not in ("light", "moderate", "vigorous", "peak") or lo is None or hi is None:
            continue
        hi = min(hi, hr_max)
        if zone == "light":
            lo = (max(lo, hr_rest) + hi) / 2
        if hi > lo:
            out[zone] = round(hrr((lo + hi) / 2), 3)
    for azm, zone in AZM_TO_ZONE.items():
        out[azm] = out[zone]
    return out


def trimp_from_zones(zone_minutes: dict[str, float | None], zone_hrr: dict[str, float] | None = None) -> float | None:
    """Banister TRIMP from minutes per zone. Unknown zone names are ignored; all-missing → None."""
    hrr_map = zone_hrr or ZONE_HRR
    known = {z: m for z, m in zone_minutes.items() if z in hrr_map and m is not None}
    if not known:
        return None
    return sum(trimp_minutes(m, hrr_map[z]) for z, m in known.items())


def trimp_from_samples(samples: Sequence[tuple[float, float]], hr_rest: float | None,
                       hr_max: float | None, hrr_floor: float = 0.0) -> float | None:
    """Banister TRIMP from (seconds, bpm) samples using heart-rate reserve. Each sample is credited
    until the next one, capped at MAX_SAMPLE_GAP_S so dropouts aren't counted as effort; samples below
    `hrr_floor` (a fraction of heart-rate reserve) add nothing."""
    if not samples or hr_rest is None or hr_max is None or hr_max <= hr_rest:
        return None
    pts = sorted(samples)
    total = 0.0
    for (t1, bpm), (t2, _) in zip(pts, pts[1:]):
        dt = min(max(t2 - t1, 0.0), MAX_SAMPLE_GAP_S) / 60.0
        hrr = (bpm - hr_rest) / (hr_max - hr_rest)
        if hrr >= hrr_floor:
            total += trimp_minutes(dt, hrr)
    return total


def strain(trimp: float | None) -> float | None:
    """Logarithmic 0-21 scale: each extra point needs more load than the last."""
    if trimp is None:
        return None
    raw = 21.0 * math.log1p(max(trimp, 0.0) / STRAIN_TAU) / math.log1p(STRAIN_CAP_TRIMP / STRAIN_TAU)
    return round(min(21.0, raw), 1)


STRAIN_BANDS = ((18.0, "All out"), (14.0, "High"), (10.0, "Moderate"), (0.0, "Light"))   # WHOOP's published bands


def strain_band(strain: float | None) -> str | None:
    if strain is None:
        return None
    return next(name for lo, name in STRAIN_BANDS if strain >= lo)


STRAIN_TARGETS = ((4.0, 10.0), (10.0, 14.0), (14.0, 18.0))     # red, yellow, green recovery


def strain_target(recovery_score: float | None, load_zone: str | None = None) -> tuple[float, float] | None:
    """Suggested day-strain range for a recovery level. A load ratio already in "caution" caps a
    green day at the yellow range, and "high" drops any day one band: a green morning doesn't make
    a fourth hard day in a row a good idea."""
    if recovery_score is None:
        return None
    band = 2 if recovery_score >= 67 else 1 if recovery_score >= 34 else 0
    if load_zone == "high":
        band = max(0, band - 1)
    elif load_zone == "caution":
        band = min(band, 1)
    return STRAIN_TARGETS[band]


# ---------------------------------------------------------------- sleep

NEED_DEFAULT_MIN = 480.0
NEED_MIN, NEED_MAX = 420.0, 540.0       # personal baseline need is clamped to 7-9 h
REBOUND_AFTER_MIN = 360.0               # a night after one under 6 h is a rebound: left out of the baseline
DEBT_NIGHTS = 7                         # the debt balance looks back a week
DEBT_DECAY = 0.85                       # each night, older debt fades by 15 %
DEBT_REPAY_RATE = 1.0                   # an hour over need pays back an hour of debt
# WHOOP's need decomposes as ~0.9 x its sleep debt (one WHOOP user, 32 nights, R2 0.91), adding up to ~2 h
DEBT_ADJ_RATE, DEBT_ADJ_CAP = 0.9, 120.0
STRAIN_ADJ_FREE, STRAIN_ADJ_PER_POINT, STRAIN_ADJ_CAP = 10.0, 4.0, 45.0
NAP_CREDIT_CAP = 90.0


def baseline_sleep_need(nights: Sequence[float | None], fixed: float | None = None) -> tuple[float, bool]:
    """Personal need = 75th percentile of recent nights (what you sleep when nothing cuts it short),
    clamped to 7-9 h, leaving out *rebound* nights: a night that follows one under REBOUND_AFTER_MIN
    is the body repaying debt, not its normal need, and with a boom-bust schedule those nights would
    inflate the baseline. `nights` is oldest first; the first one only serves as the night before the
    second. `fixed` (minutes, from "sleep_need" in stats.json) overrides all of it.
    Returns (minutes, calibrated?)."""
    if fixed:
        return clamp(fixed, NEED_MIN, NEED_MAX), True
    nights = list(nights)
    vals = [a for prev, a in zip(nights, nights[1:])
            if a is not None and not (prev is not None and prev < REBOUND_AFTER_MIN)]
    if len(vals) < 7:                           # too few ordinary nights: fall back to all of them
        vals = [a for a in nights[1:] if a is not None]
    if len(vals) < 7:
        return NEED_DEFAULT_MIN, False
    p75 = percentile(vals, 0.75)
    assert p75 is not None                     # 7+ nights
    return clamp(p75, NEED_MIN, NEED_MAX), True


def sleep_debt(nights: Sequence[float | None], base_need: float) -> float:
    """Running sleep-debt balance over the last DEBT_NIGHTS nights, oldest first: each night adds its
    shortfall and a long night pays debt back (surplus × DEBT_REPAY_RATE), the balance never drops
    below zero, and older debt fades by DEBT_DECAY per night. Missing nights change nothing."""
    balance = 0.0
    for a in list(nights)[-DEBT_NIGHTS:]:
        balance *= DEBT_DECAY
        if a is None:
            continue
        diff = base_need - a
        balance = max(0.0, balance + (diff if diff > 0 else diff * DEBT_REPAY_RATE))
    return balance


@dataclass
class SleepNeed:
    total: float
    base: float
    strain_adj: float
    debt_adj: float
    nap_credit: float
    debt: float


def sleep_need(base_need: float, prev_day_strain: float | None, debt: float, nap_minutes: float) -> SleepNeed:
    strain_adj = 0.0 if prev_day_strain is None else clamp(
        (prev_day_strain - STRAIN_ADJ_FREE) * STRAIN_ADJ_PER_POINT, 0.0, STRAIN_ADJ_CAP)
    debt_adj = min(debt * DEBT_ADJ_RATE, DEBT_ADJ_CAP)
    nap_credit = min(max(nap_minutes, 0.0), NAP_CREDIT_CAP)
    total = max(base_need + strain_adj + debt_adj - nap_credit, 300.0)
    return SleepNeed(round(total), round(base_need), round(strain_adj), round(debt_adj), round(nap_credit), round(debt))


def sleep_performance(asleep: float | None, need: float | None) -> int | None:
    if asleep is None or not need:
        return None
    return int(round(min(100.0, 100.0 * asleep / need)))


def efficiency(asleep: float | None, in_bed: float | None) -> int | None:
    if asleep is None or not in_bed:
        return None
    return int(round(min(100.0, 100.0 * asleep / in_bed)))


def clock_offset(minutes_after_midnight: float) -> float:
    """Minutes since 6 pm, so 11 pm and 1 am land next to each other (300 and 420)."""
    return (minutes_after_midnight - 18 * 60) % (24 * 60)


def consistency(onsets: Sequence[float | None], wakes: Sequence[float | None]) -> int | None:
    """100 % = identical bed and wake times every night; an average SD of 2 h scores 0.
    Inputs are minutes after midnight; needs at least 3 nights."""
    pairs = [(clock_offset(o), clock_offset(w)) for o, w in zip(onsets, wakes) if o is not None and w is not None]
    if len(pairs) < 3:
        return None
    sd = (statistics.pstdev(p[0] for p in pairs) + statistics.pstdev(p[1] for p in pairs)) / 2
    return int(round(clamp(100.0 - sd / 1.2, 0.0, 100.0)))


# ---------------------------------------------------------------- training load

ACWR_SWEET = (0.8, 1.3)
ACWR_WARN = 1.5


@dataclass
class LoadRatio:
    ratio: float | None
    acute: float | None
    chronic: float | None
    zone: str
    reason: str | None = None


def acwr(daily_loads: Sequence[float | None]) -> LoadRatio:
    """Acute (last 7 days) ÷ chronic (last 28 days) mean daily load. `daily_loads` is chronological
    and ends today. Days without data are skipped rather than counted as rest."""
    last28 = [v for v in daily_loads[-28:] if v is not None]
    last7 = [v for v in daily_loads[-7:] if v is not None]
    if len(last7) < 4 or len(last28) < 14:
        return LoadRatio(None, None, None, "unknown", "needs 14 of 28 days with data")
    acute, chronic = statistics.fmean(last7), statistics.fmean(last28)
    if chronic <= 0:
        return LoadRatio(None, acute, chronic, "unknown", "no chronic load yet")
    r = acute / chronic
    zone = "low" if r < ACWR_SWEET[0] else "sweet spot" if r <= ACWR_SWEET[1] else "caution" if r <= ACWR_WARN else "high"
    return LoadRatio(round(r, 2), round(acute, 1), round(chronic, 1), zone)


def impact_limit(weekly_minutes: Sequence[float | None], ratio: float = 1.3) -> float | None:
    """Minutes this week can reach before it counts as a spike: ratio × the previous 4 weeks' mean."""
    prev = [p for p in weekly_minutes[-5:-1] if p is not None]
    return round(ratio * statistics.fmean(prev)) if prev else None


def asleep_by(wake_minutes: float, need_minutes: float) -> float:
    """Clock time (minutes after midnight) to fall asleep to get `need` before a fixed wake time."""
    return (wake_minutes - need_minutes) % (24 * 60)


def impact_spikes(weekly_minutes: Sequence[float | None], ratio: float = 1.3, floor: float = 60.0) -> list[bool]:
    """A week is a spike when it's over `ratio`× the mean of the previous 4 weeks with data and
    above `floor` minutes (so 10 → 20 minutes isn't flagged)."""
    out = []
    for i, v in enumerate(weekly_minutes):
        prev = [p for p in weekly_minutes[max(0, i - 4):i] if p is not None]
        out.append(bool(v is not None and prev and v >= floor and v > ratio * statistics.fmean(prev)))
    return out


# ---------------------------------------------------------------- stress (0-3)


def stress_level(hr_values: Sequence[float], hr_rest: float | None, hr_max: float | None,
                 min_samples: int = 20) -> float | None:
    """Daytime HR elevation above resting for one hour of non-exercise samples, on a 0-3 scale:
    0 at resting HR, 3 when the median sits 30 % of heart-rate reserve above rest."""
    if len(hr_values) < min_samples or hr_rest is None or hr_max is None or hr_max <= hr_rest:
        return None
    hrr = (statistics.median(hr_values) - hr_rest) / (hr_max - hr_rest)
    return round(clamp(hrr / 0.10, 0.0, 3.0), 1)


# ---------------------------------------------------------------- body

BULK_PACE = (0.25, 0.5)   # % of body weight per week
PACE_TOLERANCE = 0.05     # within 0.05 %/wk of an edge counts as "at the edge", not off pace
BULK_WINDOW_DAYS = 28     # the lean-bulk corridor starts from where you were 4 weeks ago, and moves with time
CLUSTER_DAYS = 7          # weigh-ins this close together are averaged, so one noisy reading can't set the start


def bulk_anchor(weights: Sequence[tuple[date, float]], end: date) -> tuple[date, float]:
    """Where the lean-bulk corridor starts: your weight BULK_WINDOW_DAYS before `end`.

    Missing a target shouldn't follow you forever, so the start rolls forward. Its weight is
    interpolated between the weigh-ins either side of that day (each the average of the weigh-ins
    within CLUSTER_DAYS of it, to damp water swings). With nothing after it, the last weigh-in
    before it is used as is; with less history than the window, the first weigh-in is the start.
    `weights` is (date, kg), oldest first."""
    start = end - timedelta(days=BULK_WINDOW_DAYS)
    if start <= weights[0][0]:
        return weights[0]
    before = [p for p in weights if p[0] <= start]
    after = [p for p in weights if p[0] > start]
    b_day = before[-1][0]
    b_kg = statistics.fmean(kg for d, kg in before if (b_day - d).days <= CLUSTER_DAYS)
    if not after:
        return start, b_kg
    a_day = after[0][0]
    a_kg = statistics.fmean(kg for d, kg in after if (d - a_day).days <= CLUSTER_DAYS)
    frac = (start - b_day).days / max(1, (a_day - b_day).days)
    return start, b_kg + (a_kg - b_kg) * frac


@dataclass
class WeightTrend:
    kg_per_week: float | None
    pct_per_week: float | None
    status: str
    reason: str | None = None


def weight_trend(points: Sequence[tuple[float, float]], min_span_days: float = 14.0) -> WeightTrend:
    """Least-squares slope through (day_number, kg). Needs 2+ weigh-ins at least two weeks apart."""
    pts = sorted(points)
    if len(pts) < 2:
        return WeightTrend(None, None, "unknown", "needs 2+ weigh-ins")
    span = pts[-1][0] - pts[0][0]
    if span < min_span_days:
        return WeightTrend(None, None, "unknown", "weigh-ins span under 2 weeks")
    mx = statistics.fmean(p[0] for p in pts)
    my = statistics.fmean(p[1] for p in pts)
    slope = sum((x - mx) * (y - my) for x, y in pts) / sum((x - mx) ** 2 for x, _ in pts)
    kg_week = slope * 7
    pct = kg_week / pts[-1][1] * 100
    tol = PACE_TOLERANCE
    if pct < BULK_PACE[0] - tol:
        status = "below pace"
    elif pct < BULK_PACE[0]:
        status = "at the low edge"
    elif pct <= BULK_PACE[1]:
        status = "on pace"
    elif pct <= BULK_PACE[1] + tol:
        status = "at the high edge"
    else:
        status = "above pace"
    return WeightTrend(round(kg_week, 2), round(pct, 2), status)


# ---------------------------------------------------------------- workouts & streaks

GENERIC_TYPES = {None, "", "WORKOUT", "OTHER", "SPORT", "UNKNOWN", "EXERCISE_TYPE_UNSPECIFIED"}
METHOD_RANK = {"ACTIVELY_MEASURED": 3, "MANUAL": 2, "PASSIVELY_MEASURED": 1}


def dedupe_sessions(sessions: Sequence[dict]) -> list[dict]:
    """Drop sessions that overlap a better one by ≥ 50 % of the shorter session.
    Each session needs 'start' and 'end' (comparable, e.g. epoch seconds), and may carry 'type' and
    'method'. Preference: a specific type over a generic one, then the recording method (user-started
    > manual > auto-detected), then the longer session."""
    def rank(s):
        return (s.get("type") not in GENERIC_TYPES, METHOD_RANK.get(s.get("method"), 0), s["end"] - s["start"])

    kept: list[dict] = []
    for s in sorted(sessions, key=rank, reverse=True):
        dur = s["end"] - s["start"]
        clash = False
        for k in kept:
            overlap = min(s["end"], k["end"]) - max(s["start"], k["start"])
            shorter = min(dur, k["end"] - k["start"])
            if overlap > 0 and shorter > 0 and overlap >= 0.5 * shorter:
                clash = True
                break
        if not clash:
            kept.append(s)
    return sorted(kept, key=lambda s: s["start"])


def union_minutes(intervals: Iterable[tuple[float, float]]) -> float:
    """Total minutes covered by (start_s, end_s) intervals, overlaps counted once."""
    total = 0.0
    cur_s: float | None = None
    cur_e: float | None = None
    for s, e in sorted(intervals):
        if cur_e is None or s > cur_e:
            if cur_s is not None and cur_e is not None:
                total += cur_e - cur_s
            cur_s, cur_e = s, e
        else:
            cur_e = max(cur_e, e)
    if cur_s is not None and cur_e is not None:
        total += cur_e - cur_s
    return total / 60.0


@dataclass
class Streak:
    current: int
    best: int


def streak(flags: Sequence[bool | None], today_partial: bool = False) -> Streak:
    """Consecutive True values ending at the latest day (chronological input). A missing day (None)
    breaks a streak. If today is still in progress and not yet met, the streak counts from yesterday."""
    seq = list(flags)
    if today_partial and seq and not seq[-1]:
        seq = seq[:-1]
    current = 0
    for f in reversed(seq):
        if f:
            current += 1
        else:
            break
    best = run = 0
    for f in flags:
        run = run + 1 if f else 0
        best = max(best, run)
    return Streak(current, max(best, current))


# ---------------------------------------------------------------- training zones (5-zone, % of HRmax)

ZONE_PCT = (0.50, 0.60, 0.70, 0.80, 0.90)   # lower bound of zones 1-5 as a fraction of HRmax


def hr_zone(bpm: float, hr_max: float) -> int:
    """0 = below zone 1, else 1-5."""
    f = bpm / hr_max
    z = 0
    for i, lo in enumerate(ZONE_PCT, start=1):
        if f >= lo:
            z = i
    return z


def zone_minutes(samples: Sequence[tuple[float, float]], hr_max: float | None) -> dict[int, float] | None:
    """Minutes in each zone 1-5 from (seconds, bpm) samples. Time below zone 1 counts as zone 1,
    so the split adds up to the whole session. Gaps over MAX_SAMPLE_GAP_S aren't credited."""
    if not samples or not hr_max:
        return None
    pts = sorted(samples)
    out = {z: 0.0 for z in range(1, 6)}
    for (t1, bpm), (t2, _) in zip(pts, pts[1:]):
        dt = min(max(t2 - t1, 0.0), MAX_SAMPLE_GAP_S) / 60.0
        out[max(1, hr_zone(bpm, hr_max))] += dt
    return out if sum(out.values()) > 0 else None


def dominant_zone(minutes: dict[int, float] | None) -> int | None:
    if not minutes:
        return None
    return max(minutes, key=lambda z: (minutes[z], z))


# ---------------------------------------------------------------- muscle freshness (fatigue model)
#
# Each session adds fatigue to the muscles it worked: dose × share (1 for primary muscles, less for
# secondary ones). Fatigue halves every half-life, faster after a green recovery and slower after a
# red one. Freshness = 100 − remaining fatigue. Fitbit doesn't record sets or reps, so the dose comes
# from session duration and heart-rate strain; it is an estimate, and the panel says so.

MUSCLES = ("chest", "shoulders", "lats", "biceps", "triceps", "abs", "quads", "hamstrings", "glutes", "calves")
HALF_LIFE_H = {"chest": 30, "lats": 30, "quads": 30, "hamstrings": 30, "glutes": 30,      # big muscles
               "shoulders": 24, "biceps": 24, "triceps": 24, "abs": 24, "calves": 24}  # small muscles
READY_PCT = 80                      # "ready to train again": a normal session clears in about 2–3 days
SECONDARY_SHARE = 0.5
MINOR_SHARE = 0.25                  # e.g. rear delts on a pull day
DOSE_REF = 70.0                     # fatigue a 60-minute session at strain 8 leaves on its primary muscles
FRESH_WINDOW_H = 7 * 24             # sessions older than this no longer count
LEGS = ("quads", "hamstrings", "glutes", "calves")
IMPACT_SHARE = {"RUNNING": 0.3, "TREADMILL_RUNNING": 0.3, "TRAIL_RUN": 0.35, "SOCCER": 0.35,   # running tires legs
                "PLYOMETRICS": 0.5, "JUMP_ROPE": 0.3}                                         # far less than squats


def split_targets(day_name: str | None) -> dict[str, float]:
    """Muscle → share of the session's fatigue, read from the split day's name."""
    if not day_name:
        return {}
    n = day_name.lower()
    t: dict[str, float] = {}

    def add(muscle: str, share: float) -> None:
        t[muscle] = max(t.get(muscle, 0.0), share)

    if "push" in n or "chest" in n:
        add("chest", 1.0); add("shoulders", SECONDARY_SHARE); add("triceps", SECONDARY_SHARE)  # noqa: E702
    if "pull" in n or "back" in n or "lat" in n:
        add("lats", 1.0); add("biceps", SECONDARY_SHARE); add("shoulders", MINOR_SHARE)       # noqa: E702
    if "leg" in n:
        for mu in ("quads", "hamstrings", "glutes"):
            add(mu, 1.0)
        add("calves", SECONDARY_SHARE)
    if "abs" in n or "core" in n:
        add("abs", 1.0)
    if "arm" in n:
        add("biceps", 1.0); add("triceps", 1.0)                                                # noqa: E702
    if "shoulder" in n:
        add("shoulders", 1.0); add("triceps", SECONDARY_SHARE)                                  # noqa: E702
    return t


def activity_targets(workout_type: str | None) -> dict[str, float]:
    """Runs, soccer and plyometrics load the legs."""
    share = IMPACT_SHARE.get(workout_type or "")
    return {mu: share for mu in LEGS} if share else {}


def split_muscles(day_name: str | None) -> list[str]:
    """The muscles a split day works, primary first."""
    t = split_targets(day_name)
    return sorted(t, key=lambda mu: (-t[mu], MUSCLES.index(mu)))


def session_dose(minutes: float | None, strain: float | None) -> float:
    """Fatigue a session leaves on a primary muscle: grows with duration and strain, with
    diminishing returns, capped at 100."""
    if not minutes:
        return 0.0
    st = strain if strain is not None else 6.0
    return min(100.0, DOSE_REF * math.sqrt(max(minutes, 0.0) / 60.0) * math.sqrt(max(st, 1.0) / 8.0))


def recovery_rate(recovery_score: float | None) -> float:
    """How fast fatigue clears: 1.25× after a green recovery, 0.75× after a red one."""
    if recovery_score is None:
        return 1.0
    return 1.25 if recovery_score >= 67 else 1.0 if recovery_score >= 34 else 0.75


def fatigue_left(dose: float, hours: float, half_life_h: float, rate: float = 1.0) -> float:
    return dose * 0.5 ** (max(hours, 0.0) * rate / half_life_h)


def muscle_freshness(sessions: Sequence[dict], rate: float = 1.0) -> dict[str, int]:
    """sessions: [{"hours": since it ended, "dose": session_dose, "targets": {muscle: share}}].
    Returns freshness 0-100 for every muscle; untouched muscles (none in FRESH_WINDOW_H) are 100."""
    fatigue = {mu: 0.0 for mu in MUSCLES}
    for s in sessions:
        if s["hours"] < 0 or s["hours"] > FRESH_WINDOW_H:
            continue
        for mu, share in s["targets"].items():
            if mu in fatigue:
                fatigue[mu] += fatigue_left(s["dose"] * share, s["hours"], HALF_LIFE_H[mu], rate)
    return {mu: int(max(0, min(100, math.floor(100 - f + 0.5)))) for mu, f in fatigue.items()}


def hours_until_fresh(fresh_pct: int, muscle: str, rate: float = 1.0, target: int = READY_PCT) -> float:
    """Hours until a muscle is back to `target` % if nothing new is done: all its fatigue shares one
    half-life, so the total decays as one exponential. 0 if it's already there."""
    fatigue, allowed = 100.0 - fresh_pct, 100.0 - target
    if fatigue <= allowed:
        return 0.0
    return HALF_LIFE_H[muscle] / max(rate, 1e-6) * math.log2(fatigue / allowed)


def freshness_color(pct: int | None) -> str:
    """State color: 100 neutral gray, 90-99 bright green, 70-89 green, 40-69 amber, under 40 red."""
    if pct is None:
        return "#8e8e93"
    if pct >= 100:
        return "#c7c7cc"
    if pct >= 90:
        return "#34c759"
    if pct >= 70:
        return "#30b350"
    if pct >= 40:
        return "#ffb340"
    return "#ff453a"


def freshness_dots(pct: int) -> int:
    """Filled dots out of 10: one per 10 %, rounded down, so anything under 100 % shows at most 9."""
    return max(0, min(10, int(pct) // 10))


# ---------------------------------------------------------------- sleep score (WHOOP-style)
#
# WHOOP's Sleep Performance (2025) has four components: hours vs. needed, sleep consistency over a
# rolling 4-day window, sleep efficiency, and sleep stress (time in a high-stress state overnight).
# WHOOP doesn't publish the weights; these are ours, with sufficiency weighted most because the
# legacy WHOOP score was sufficiency alone. Bands follow WHOOP's guidance that 90 %+ is the goal
# for optimal recovery: optimal ≥ 90, sufficient 70-89 (70 % of need is WHOOP's "get by" target),
# poor < 70.

SLEEP_SCORE_WEIGHTS = {"sufficiency": 0.50, "efficiency": 0.20, "consistency": 0.15, "stress": 0.15}
SLEEP_CONSISTENCY_NIGHTS = 4
STRESS_PERCENTILE = 0.20          # a 5-min HRV reading below your own 20th percentile = high stress
STRESS_MIN_SAMPLES = 6            # at least 30 minutes of overnight HRV readings
STRESS_MIN_BASELINE = 60          # and a usable baseline (≈ a few nights)


def sleep_stress_pct(night_hrv: Sequence[float], baseline_hrv: Sequence[float]) -> float | None:
    """Share of the night (in %) spent in high physiological stress: overnight 5-minute HRV
    readings below the 20th percentile of the previous 28 nights' readings."""
    night = [v for v in night_hrv if v is not None]
    base = [v for v in baseline_hrv if v is not None]
    if len(night) < STRESS_MIN_SAMPLES or len(base) < STRESS_MIN_BASELINE:
        return None
    cut = percentile(base, STRESS_PERCENTILE)
    assert cut is not None                     # STRESS_MIN_BASELINE samples
    return round(100.0 * sum(1 for v in night if v < cut) / len(night), 1)


def sleep_score_band(score: float | None) -> str | None:
    if score is None:
        return None
    return "optimal" if score >= 90 else "sufficient" if score >= 70 else "poor"


@dataclass
class SleepScore:
    score: int | None
    band: str | None
    components: dict = field(default_factory=dict)   # name -> {"value", "score", "weight"}
    reason: str | None = None


def sleep_score(sufficiency: float | None, efficiency: float | None, consistency: float | None,
                stress_pct: float | None) -> SleepScore:
    """0-100 weighted blend of the four component scores. Each component is already 0-100:
    sufficiency (asleep ÷ need, capped at 100), efficiency (asleep ÷ in bed), consistency (bed/wake
    regularity over 4 nights) and stress (100 − % of the night in high stress). A missing component
    is left out and the others are re-weighted; without sufficiency there is no score."""
    if sufficiency is None:
        return SleepScore(None, None, {}, "no night recorded")
    parts = {"sufficiency": min(100.0, sufficiency), "efficiency": efficiency, "consistency": consistency,
             "stress": None if stress_pct is None else max(0.0, 100.0 - stress_pct)}
    have = {k: v for k, v in parts.items() if v is not None}
    wsum = sum(SLEEP_SCORE_WEIGHTS[k] for k in have)
    score = sum(SLEEP_SCORE_WEIGHTS[k] * v for k, v in have.items()) / wsum
    comps = {k: {"score": None if v is None else round(v), "weight": round(SLEEP_SCORE_WEIGHTS[k] / wsum, 3) if v is not None else 0}
             for k, v in parts.items()}
    comps["stress"]["value"] = stress_pct
    s = int(round(score))
    return SleepScore(s, sleep_score_band(s), comps)


# ---------------------------------------------------------------- lifting: exercises, sets, overload
#
# Each exercise maps to primary muscles (a hard set counts 1 set for them) and secondary muscles
# (½ set), the usual convention for weekly-volume counting. Names are matched loosely (aliases,
# plurals, "db"/"bb" prefixes) so `fitdash lift` can stay quick to type.

EXERCISES: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
    "bench press": (("chest",), ("triceps", "shoulders")),
    "incline bench press": (("chest",), ("shoulders", "triceps")),
    "dumbbell press": (("chest",), ("triceps", "shoulders")),
    "incline dumbbell press": (("chest",), ("shoulders", "triceps")),
    "chest press": (("chest",), ("triceps", "shoulders")),             # machine
    "single arm pushdown": (("triceps",), ()),
    "chest fly": (("chest",), ()),
    "dip": (("chest", "triceps"), ("shoulders",)),
    "push up": (("chest",), ("triceps", "shoulders")),
    "overhead press": (("shoulders",), ("triceps",)),
    "lateral raise": (("shoulders",), ()),
    "rear delt fly": (("shoulders",), ()),
    "face pull": (("shoulders",), ("lats",)),
    "row": (("lats",), ("biceps", "shoulders")),
    "pull up": (("lats",), ("biceps",)),
    "chin up": (("lats", "biceps"), ()),
    "lat pulldown": (("lats",), ("biceps",)),
    "close grip lat pulldown": (("lats",), ("biceps",)),      # separate so its heavier loads don't read as pulldown PRs
    "single arm lat pulldown": (("lats",), ("biceps",)),
    "deadlift": (("hamstrings", "glutes"), ("lats", "quads")),
    "romanian deadlift": (("hamstrings",), ("glutes",)),
    "squat": (("quads", "glutes"), ("hamstrings",)),
    "leg press": (("quads",), ("glutes",)),
    "lunge": (("quads", "glutes"), ("hamstrings",)),
    "leg extension": (("quads",), ()),
    "leg curl": (("hamstrings",), ()),
    "hip thrust": (("glutes",), ("hamstrings",)),
    "calf raise": (("calves",), ()),
    "goblet squat": (("quads", "glutes"), ("hamstrings",)),
    "bulgarian split squat": (("quads", "glutes"), ("hamstrings",)),
    "single leg romanian deadlift": (("hamstrings",), ("glutes",)),
    "single leg extension": (("quads",), ()),
    "single leg curl": (("hamstrings",), ()),
    "seated calf raise": (("calves",), ()),
    "tibialis raise": ((), ()),  # anterior shin is not a tracked muscle; don't credit calves
    "box jump": ((), ()),       # jump sets are not hypertrophy hard sets
    "wide grip row": (("lats",), ("shoulders", "biceps")),
    "single arm row": (("lats",), ("biceps", "shoulders")),
    "lat pullover": (("lats",), ()),
    "back extension": ((), ("glutes", "hamstrings")),          # mostly lower back, which isn't tracked
    "archer pull": (("shoulders",), ("lats",)),                 # cable/band archer pull: rear delts, upper back
    "curl": (("biceps",), ()),
    "single arm cable curl": (("biceps",), ()),
    "incline curl": (("biceps",), ()),
    "preacher curl": (("biceps",), ()),
    "hammer curl": (("biceps",), ()),
    "triceps extension": (("triceps",), ()),
    "triceps pushdown": (("triceps",), ()),
    "skull crusher": (("triceps",), ()),
    "crunch": (("abs",), ()),
    "leg raise": (("abs",), ()),
    "plank": (("abs",), ()),
}
EXERCISE_ALIASES = {
    "bench": "bench press", "incline": "incline bench press", "incline bench": "incline bench press",
    "db press": "dumbbell press", "dbp": "dumbbell press",
    "incline db press": "incline dumbbell press", "incline dbp": "incline dumbbell press",
    "incline db bench": "incline dumbbell press", "incline dumbbell bench press": "incline dumbbell press",
    "machine chest press": "chest press",
    "wide row": "wide grip row", "widegrip row": "wide grip row", "latpulldown": "lat pulldown",
    "lower back extension": "back extension", "hyperextension": "back extension", "back extensions": "back extension",
    "incline bicep curl": "incline curl", "incline biceps curl": "incline curl", "incline db curl": "incline curl",
    "preacher": "preacher curl", "archer row": "archer pull", "machine press": "chest press",
    "decline fly": "chest fly", "decline flye": "chest fly", "incline fly": "chest fly", "cable fly": "chest fly",
    "single hand pushdown": "single arm pushdown", "one arm pushdown": "single arm pushdown",
    "single arm tricep pushdown": "single arm pushdown", "single hand tricep pushdown": "single arm pushdown",
    "single arm triceps pushdown": "single arm pushdown", "single hand triceps pushdown": "single arm pushdown",
    "overhead tricep extension": "triceps extension", "overhead triceps extension": "triceps extension", "db bench": "dumbbell press", "dumbbell bench": "dumbbell press",
    "db bench press": "dumbbell press", "dumbbell bench press": "dumbbell press", "fly": "chest fly", "flye": "chest fly", "pec deck": "chest fly",
    "dips": "dip", "pushup": "push up", "pushups": "push up", "ohp": "overhead press",
    "shoulder press": "overhead press", "military press": "overhead press", "lateral": "lateral raise",
    "laterals": "lateral raise", "side raise": "lateral raise", "rear delt": "rear delt fly",
    "facepull": "face pull", "barbell row": "row", "bent over barbell row": "row", "bent over barbell rows": "row",
    "single arm cable row": "single arm row", "single arm row": "single arm row", "one arm row": "single arm row",
    "single arm cable rows": "single arm row", "single hand cable row": "single arm row", "db row": "single arm row",
    "cable lat pullover": "lat pullover", "pullover": "lat pullover", "straight arm pulldown": "lat pullover",
    "widegrip cable row": "wide grip row", "wide grip cable row": "wide grip row",
    "single hand preacher curl": "preacher curl", "single arm preacher curl": "preacher curl", "cable row": "row", "seated row": "row", "bent over row": "row",
    "closegrip lat pulldown": "close grip lat pulldown", "single hand lat pulldown": "single arm lat pulldown",
    "single hand cable bicep curl": "single arm cable curl", "single arm cable bicep curl": "single arm cable curl",
    "single hand row": "single arm row", "bentover barbell row": "row",
    "bench supported single arm lat pulldown": "single arm lat pulldown", "widearm cable row": "wide grip row",
    "wide arm cable row": "wide grip row", "incline dumbbell curl": "incline curl",
    "pullup": "pull up", "pullups": "pull up", "chinup": "chin up", "chinups": "chin up",
    "pulldown": "lat pulldown", "lat pull": "lat pulldown", "rdl": "romanian deadlift", "dl": "deadlift",
    "back squat": "squat", "front squat": "squat", "lunges": "lunge",
    "split squat": "lunge", "leg ext": "leg extension", "hamstring curl": "leg curl",
    "glute bridge": "hip thrust", "calf": "calf raise", "calves": "calf raise", "bicep curl": "curl",
    "biceps curl": "curl", "curls": "curl", "hammer": "hammer curl", "pushdown": "triceps pushdown",
    "tricep pushdown": "triceps pushdown", "tricep extension": "triceps extension", "overhead extension": "triceps extension",
    "skullcrusher": "skull crusher", "skullcrushers": "skull crusher", "crunches": "crunch", "leg raises": "leg raise",
}


def _known(n: str) -> str | None:
    """Exact name or alias, else its singular ("lateral raises", "flies", "presses")."""
    for plural, single in (("", ""), ("flies", "fly"), ("flyes", "flye"), ("presses", "press"), ("es", "e"), ("s", "")):
        if plural and not n.endswith(plural):
            continue
        cand = n[:-len(plural)] + single if plural else n
        if cand in EXERCISES or cand in EXERCISE_ALIASES:
            return EXERCISE_ALIASES.get(cand, cand)
    return None


def canonical_exercise(name: str) -> str | None:
    """Normalize a typed exercise name to an EXERCISES key, or None if it isn't known. Full names win
    ("db bench" is the dumbbell press, not the bench), then equipment prefixes are dropped
    ("cable lateral raises" → lateral raise)."""
    n = " ".join(name.lower().replace("-", " ").replace("_", " ").split())
    found = _known(n)
    if found:
        return found
    for prefix in ("db ", "bb ", "dumbbell ", "barbell ", "cable ", "machine ", "smith ", "seated ", "standing "):
        if n.startswith(prefix):
            found = _known(n[len(prefix):])
            if found:
                return found
    return None


def exercise_muscles(exercise: str) -> dict[str, float]:
    """Muscle → set credit per hard set (1 primary, ½ secondary)."""
    prim, sec = EXERCISES.get(exercise, ((), ()))
    out = {m: 0.5 for m in sec}
    out.update({m: 1.0 for m in prim})
    return out


def e1rm(weight: float | None, reps: int) -> float | None:
    """Estimated one-rep max (Epley): w × (1 + reps/30). None for bodyweight sets."""
    if not weight or reps <= 0:
        return None
    return weight * (1 + reps / 30.0) if reps > 1 else float(weight)


def weekly_sets(entries: Sequence[dict]) -> dict[str, float]:
    """Hard sets per muscle from lift-log entries ({"exercise", "sets"})."""
    out = {m: 0.0 for m in MUSCLES}
    for e in entries:
        for mu, credit in exercise_muscles(e["exercise"]).items():
            out[mu] += credit * e["sets"]
    return out


MUSCLE_GROUPS = (("push", ("chest", "shoulders", "triceps")), ("pull", ("lats", "biceps")),
                 ("legs", ("quads", "hamstrings", "glutes", "calves")), ("core", ("abs",)))


def session_label(entries: Sequence[dict]) -> str:
    """What a session trained, from its sets: the group with most set credit ("push", "pull", …),
    "arms" when biceps + triceps dominate, or "a + b" when two groups are close."""
    sets = weekly_sets(entries)
    total = sum(sets.values()) or 1
    if (sets["biceps"] + sets["triceps"]) / total >= 0.6:
        return "arms"
    by = sorted(((sum(sets[m] for m in ms), g) for g, ms in MUSCLE_GROUPS), reverse=True)
    if by[1][0] >= 0.35 * total:
        return "{} + {}".format(by[0][1], by[1][1])
    return by[0][1]


def tonnage(entries: Sequence[dict]) -> float:
    """Volume load: sets × reps × kg, bodyweight sets left out."""
    return sum(e["sets"] * e["reps"] * e["kg"] for e in entries if e.get("kg"))


HYPERTROPHY_SETS = (10, 20)     # hard sets per muscle per week: the commonly cited hypertrophy range


def lift_dose(entries: Sequence[dict]) -> dict[str, float]:
    """Fatigue a logged session leaves per muscle, from real sets: 8 effective sets ≈ the dose of a
    typical 60-minute session at strain 8 (DOSE_REF), with diminishing returns, capped at 100."""
    sets = weekly_sets(entries)
    return {mu: min(100.0, DOSE_REF * math.sqrt(s / 8.0)) for mu, s in sets.items() if s > 0}


# ---------------------------------------------------------------- insights: what moves your recovery

@dataclass
class Effect:
    label: str
    diff: float            # mean(outcome | yes) − mean(outcome | no)
    n_yes: int
    n_no: int
    t: float               # Welch's t statistic
    strength: str          # "clear", "likely" or "unclear"


def compare(yes: Sequence[float], no: Sequence[float], label: str, min_n: int = 5) -> Effect | None:
    """Difference in means with Welch's t. With small personal samples this is a hint, not proof:
    'clear' needs |t| ≥ 2.5, 'likely' |t| ≥ 1.7; anything weaker is 'unclear'."""
    a, b = [v for v in yes if v is not None], [v for v in no if v is not None]
    if len(a) < min_n or len(b) < min_n:
        return None
    ma, mb = statistics.fmean(a), statistics.fmean(b)
    va, vb = statistics.variance(a), statistics.variance(b)
    se = math.sqrt(va / len(a) + vb / len(b)) or 1e-9
    t = (ma - mb) / se
    strength = "clear" if abs(t) >= 2.5 else "likely" if abs(t) >= 1.7 else "unclear"
    return Effect(label, round(ma - mb, 1), len(a), len(b), round(t, 2), strength)
