from __future__ import annotations

from typing import Optional, Set
from dataclasses import dataclass, field
from threading import Thread
from typing import List, Dict, Tuple

@dataclass
class CandleSet:
    closes: List[float]
    highs: List[float]
    lows: List[float]
    volumes: List[float]
    times: List[int]
    atr: Optional[float] = None
    bbw: Optional[float] = None

@dataclass
class PairRuntime:
    pair: str
    cs15: CandleSet
    cs60: CandleSet
    cs240: CandleSet
    bid: float
    ask: float
    last: float
    depth: Dict[str, List[Tuple[float, float]]]

# ============================================================
# STANDARD LIBRARY
# ============================================================
import os
import sys
import time
import json
import math
import logging
import threading
from pathlib import Path
from datetime import datetime


# ============================================================
# THIRD-PARTY (RPi5)
# ============================================================
import ccxt
import psutil
import pandas as pd
import numpy as np
import pandas_ta as ta
from flask import Flask, jsonify, render_template_string
from sklearn.ensemble import RandomForestClassifier
from sklearn.preprocessing import StandardScaler
from logging.handlers import RotatingFileHandler
from collections import defaultdict

state_lock = threading.Lock()

# ============================================================
# AI PERFORMANCE MEMORY (PER SYMBOL)
# ============================================================
@dataclass
class AIPerf:
    trades: int = 0
    wins: int = 0
    total_r: float = 0.0

ai_perf: Dict[str, AIPerf] = {}
ai_perf_lock = threading.Lock()


# ============================================================
# GLOBAL STATE (Dashboard)
# 
class BotState:
    def __init__(self):
        self.health: Dict[str, float] = {}
        state.scanner_candidates: Dict[str, float] = {}
        self.active_trades: Dict[str, TradePlan] = {}
        self.trade_locks: Dict[str, threading.Lock] = {}
        self.trade_lock = threading.Lock()
        self.last_update: str = ""

state = BotState()

# ============================================================
# FLASK DASHBOARD
# ============================================================
app = Flask(__name__)
logger = logging.getLogger("ApolloZeus")
logger.setLevel(logging.INFO)

DASHBOARD_HTML = """<!DOCTYPE html>
<html>
<head>
<title>ApolloZeus v7</title>
<style>
body { background:#121212;color:#e0e0e0;font-family:sans-serif }
.card { background:#1e1e1e;padding:15px;margin:10px;border-radius:8px }
.stat { color:#00ff88 }
table { width:100%; border-collapse:collapse }
th, td { padding:4px; border-bottom:1px solid #333 }
.log-entry { font-size:0.85em; color:#88ffcc; }
</style>
</head>
<body>
<h1>ApolloZeus v7</h1>
<div class="card">
<h3>System Health</h3>
CPU Temp: <span class="stat">{{ health.temp }}°C</span><br>
RAM: <span class="stat">{{ health.ram }}%</span><br>
Last Update: {{ last_update }}
</div>

<div class="card">
<h3>Trades</h3>
<table>
<tr><th>Pair</th><th>Signal</th><th>Conf</th><th>Status</th><th>Entry</th><th>Stop</th><th>Targets</th></tr>
{% for c in candidates %}
<tr>
<td>{{ c.pair }}</td>
<td>{{ c.signal }}</td>
<td>{{ (c.conf*100)|round(1) }}%</td>
<td>{{ c.msg }}</td>
<td>{{ c.plan.entry if c.plan else '' }}</td>
<td>{{ c.plan.stop if c.plan else '' }}</td>
<td>{{ c.plan.targets if c.plan else '' }}</td>
</tr>
<tr>
<td colspan="7">
{% if c.plan %}
<div>
{% for log in c.plan.live_log %}
<div class="log-entry">{{ log }}</div>
{% endfor %}
</div>
{% endif %}
</td>
</tr>
{% endfor %}
</table>
</div>
</body>
</html>"""

@app.route("/")
def dashboard():
    with state_lock:
        return render_template_string(
            DASHBOARD_HTML,
            candidates=state.scanner_candidates,
            active_trades=state.active_trades.values(),
            health=state.health,
   
            last_update=state.last_update
        )


# ============================================================
# LOGGING
# ============================================================
def setup_logger() -> logging.Logger:
    logger = logging.getLogger("ApolloZeus")
    logger.setLevel(logging.INFO)

    handler = RotatingFileHandler(
        "/opt/zeus/apollo_zeus.log",
        maxBytes=5 * 1024 * 1024,
        backupCount=3
    )
    fmt = logging.Formatter("[%(asctime)s] %(levelname)s | %(message)s")
    handler.setFormatter(fmt)

    if not logger.handlers:
        logger.addHandler(handler)
        logger.addHandler(logging.StreamHandler(sys.stdout))
    return logger

logger = setup_logger()


def log_trade_entry(trade: TradePlan, timeframe_confluence: Dict[str, bool], ai_conf: float):
    """
    Log why a trade was entered, including multi-timeframe confirmation.
    """
    conf_msg = ", ".join([f"{tf}:{'✔' if confirmed else '✖'}" for tf, confirmed in timeframe_confluence.items()])
    logger.info(
        f"TRADE ENTERED {trade.entry_pair} | Entry: {trade.entry:.8f} | Stop: {trade.stop:.8f} | "
        f"Targets: {[f'{t:.8f}' for t in trade.targets]} | AI Conf: {ai_conf*100:.1f}% | TF Confluence: {conf_msg}"
    )

def log_trade_update(trade: TradePlan, msg: str):
    """
    Log live OCO update for a trade.
    """
    logger.info(
        f"TRADE UPDATE {trade.entry_pair} | Stop: {trade.stop:.8f} | Targets: {[f'{t:.8f}' for t in trade.targets]} | Msg: {msg}"
    )

# ============================================================
# CONFIG LOADING
# ============================================================
def load_api_config(filename="config.json") -> Dict[str, str]:
    paths = [
        Path.cwd() / filename,
        Path.cwd().parent / filename,
        Path.cwd() / "config" / filename
    ]
    for p in paths:
        if p.exists():
            with open(p) as f:
                data = json.load(f)
            for k in ("kraken_api_key", "kraken_api_secret"):
                if k not in data:
                    raise ValueError(f"Missing {k}")
            return data
    raise FileNotFoundError("config.json not found")

# ============================================================
# HARDWARE
# ============================================================
def get_cpu_temp() -> float:
    """
    Returns the highest detected CPU temperature in °C.
    Portable across x86, ARM, containers.
    """
    try:
        temps = psutil.sensors_temperatures()
        if not temps:
            return 50.0

        readings = []
        for entries in temps.values():
            for t in entries:
                if t.current is not None:
                    readings.append(t.current)

        return float(max(readings)) if readings else 50.0
    except Exception:
        return 50.0
# ============================================================
# DATA + FEATURES (ML CONSUMES PRO FEATURES)
# ============================================================
FEATURE_COLS = ["returns", "volatility", "trend_signal"]

def engineer_features(df: pd.DataFrame) -> pd.DataFrame:
    """
    Feature engineering for AI gating.
    Deterministic, leak-safe, continuation-aligned.
    """
    df = df.copy()

    df["returns"] = df["close"].pct_change()
    df["volatility"] = df["returns"].rolling(14).std()
    df["fast"] = df["close"].ewm(span=12, adjust=False).mean()
    df["slow"] = df["close"].ewm(span=26, adjust=False).mean()
    df["trend_signal"] = df["fast"] - df["slow"]

    # Continuation-aware target (not noise)
    df["target"] = (
        df["close"].shift(-3) >
        df["close"] + df["volatility"] * 1.2
    ).astype(int)

    df.dropna(inplace=True)
    return df
# ============================================================
# AI GATE (NOT RISK)
# ============================================================

AI_MODELS = {}
AI_SCALERS = {}

def run_ai_gate(df: pd.DataFrame, model=None) -> Tuple[int, float]:
    if len(df) < 200:
        return 0, 0.0

    features = [
        "returns",
        "volatility",
        "trend_signal",
        "atr_ratio",
        "momentum",
        "range_expansion",
    ]

    df = df.dropna()
    X = df[features]
    y = df["target"]

    if model is None:
        model = RandomForestClassifier(
            n_estimators=300,
            max_depth=6,
            min_samples_leaf=50,
            n_jobs=-1,
            random_state=42
        )
        model.fit(X[:-50], y[:-50])

    latest = X.tail(1)
    pred = model.predict(latest)[0]
    conf = model.predict_proba(latest)[0][pred]

    return int(pred), float(conf)


# ============================================================
# VOLUME EXPANSION STATE (FAKEOUT FILTER INPUT)
# ============================================================

@dataclass
class VolumeState:
    confirmed: bool
    ratio: float
    reason: str


def check_volume_expansion(
    cs: CandleSet,
    lookback: int = 20,
    expansion_factor: float = 1.5,
    persistence_bars: int = 2
) -> VolumeState:
    """
    Confirms real participation, not single-candle noise.
    """

    vols = np.array(cs.volumes)

    if len(vols) < lookback + persistence_bars:
        return VolumeState(False, 0.0, "Insufficient volume history")

    recent = vols[-(lookback + persistence_bars):]
    baseline = np.median(recent[:-persistence_bars])
    latest = recent[-persistence_bars:]

    if baseline <= 0:
        return VolumeState(False, 0.0, "Invalid volume baseline")

    ratios = latest / baseline
    min_ratio = float(np.min(ratios))

    if min_ratio >= expansion_factor:
        return VolumeState(
            True,
            min_ratio,
            f"Volume expansion confirmed ({persistence_bars} bars)"
        )

    return VolumeState(
        False,
        min_ratio,
        "Volume expansion not persistent"
    )
    

# ============================================================
# ATR STATE (VOLATILITY REGIME DETECTION)
# ============================================================

@dataclass
class ATRState:
    value: float
    expanding: bool
    ratio: float
    reason: str


def compute_atr_state(
    cs: CandleSet,
    period: int = 14,
    regime_lookback: int = 60,
    expansion_threshold: float = 1.25
) -> ATRState:
    """
    Detects volatility regime expansion vs compression.
    """

    if len(cs.highs) < regime_lookback + period:
        return ATRState(0.0, False, 0.0, "Insufficient ATR history")

    highs = np.array(cs.highs)
    lows = np.array(cs.lows)
    closes = np.array(cs.closes)

    tr = np.maximum(
        highs[1:] - lows[1:],
        np.maximum(
            np.abs(highs[1:] - closes[:-1]),
            np.abs(lows[1:] - closes[:-1])
        )
    )

    atr = pd.Series(tr).rolling(period).mean()
    atr.dropna(inplace=True)

    if len(atr) < regime_lookback:
        return ATRState(0.0, False, 0.0, "ATR regime baseline unavailable")

    current_atr = float(atr.iloc[-1])
    regime_baseline = float(atr.iloc[-regime_lookback:].median())

    if regime_baseline <= 0:
        return ATRState(current_atr, False, 0.0, "Invalid ATR baseline")

    ratio = current_atr / regime_baseline
    expanding = ratio >= expansion_threshold

    return ATRState(
        value=current_atr,
        expanding=expanding,
        ratio=ratio,
        reason="ATR expanding" if expanding else "ATR compressed"
    )

def base_from_min_bbw(
    cs: CandleSet,
    length: int = 20,
    lookback: int = 240
) -> Tuple[float, float, float]:
    """
    Detects the most recent structural base formed during volatility compression.
    Uses Bollinger Band Width contraction to anchor structure.
    """

    if len(cs.closes) < length + 50:
        return float("nan"), float("nan"), 0.0

    closes = pd.Series(cs.closes)
    highs = cs.highs
    lows = cs.lows

    bb = ta.bbands(closes, length=length)
    if bb is None or "BBU_20_2.0" not in bb:
        return float("nan"), float("nan"), 0.0

    bbw = (bb["BBU_20_2.0"] - bb["BBL_20_2.0"]) / bb["BBM_20_2.0"]
    bbw = bbw.dropna()

    if len(bbw) < lookback:
        lookback = len(bbw)

    # Find tightest volatility coil
    idx_pos = int(bbw[-lookback:].idxmin())
    lo = max(0, idx_pos - length)
    hi = min(len(highs), idx_pos + length)

    if hi - lo < 5:
        return float("nan"), float("nan"), 0.0

    base_high = max(highs[lo:hi])
    base_low = min(lows[lo:hi])
    base_range = base_high - base_low

    return base_high, base_low, base_range


@dataclass
class WallState:
    bids: List[Tuple[float, float]]
    asks: List[Tuple[float, float]]
    ask_near: float | None
    bid_near: float | None
    ask_refreshing: bool
    

def detect_walls(
    depth: Dict[str, List[Tuple[float, float]]],
    price: float,
    window_pct: float = 0.015,
    size_mult: float = 2.0
) -> WallState:
    """
    Detects dominant bid/ask liquidity walls near current price.
    Walls are defined as size anomalies relative to median depth.
    """

    bids = depth.get("bids", [])
    asks = depth.get("asks", [])

    bid_med = median_depth(depth, "bids")
    ask_med = median_depth(depth, "asks")

    bid_walls = []
    ask_walls = []

    for p, s in bids:
        if bid_med > 0 and s >= size_mult * bid_med:
            if abs(p - price) / price <= window_pct:
                bid_walls.append((p, s))

    for p, s in asks:
        if ask_med > 0 and s >= size_mult * ask_med:
            if abs(p - price) / price <= window_pct:
                ask_walls.append((p, s))

    ask_near = min((p for p, _ in ask_walls), default=None)
    bid_near = max((p for p, _ in bid_walls), default=None)

    # Ask refreshing = repeated dominant liquidity above price
    ask_refreshing = (
        ask_near is not None and
        any(p <= ask_near * 1.002 for p, _ in ask_walls)
    )

    return WallState(
    bids=bid_walls,
    asks=ask_walls,
    ask_near=ask_near,
    bid_near=bid_near,
    ask_refreshing=ask_refreshing
)


@dataclass
class PivotState:
    valid: bool
    P: float
    R1: float
    R2: float
    R3: float
    S1: float
    S2: float
    S3: float
    reason: str


def daily_floor_pivots(cs: CandleSet) -> PivotState:
    """
    Computes classic daily floor pivots from the PRIOR completed UTC day.
    Designed for structural confluence, not indicators.
    """
    
    # Assumes cs.times are UTC timestamps

    if len(cs.times) < 50:
        return PivotState(False, 0, 0, 0, 0, 0, 0, 0, "Insufficient candle history")

    # Convert timestamps to UTC dates
    dates = pd.to_datetime(cs.times, unit="s").date
    df = pd.DataFrame({
        "date": dates,
        "high": cs.highs,
        "low": cs.lows,
        "close": cs.closes,
    })

    # Group by UTC day
    daily = df.groupby("date").agg({
        "high": "max",
        "low": "min",
        "close": "last"
    })

    if len(daily) < 2:
        return PivotState(False, 0, 0, 0, 0, 0, 0, 0, "No completed prior day")

    prev = daily.iloc[-2]

    H, L, C = prev.high, prev.low, prev.close
    if H <= L:
        return PivotState(False, 0, 0, 0, 0, 0, 0, 0, "Invalid OHLC range")

    P = (H + L + C) / 3.0
    R1 = 2 * P - L
    S1 = 2 * P - H
    R2 = P + (H - L)
    S2 = P - (H - L)
    R3 = H + 2 * (P - L)
    S3 = L - 2 * (H - P)

    return PivotState(
        valid=True,
        P=P,
        R1=R1,
        R2=R2,
        R3=R3,
        S1=S1,
        S2=S2,
        S3=S3,
        reason="Prior UTC day pivots"
    )
    

@dataclass
class ImpulseState:
    valid: bool
    direction: str
    low: float
    high: float
    fe127: float
    fe161: float
    reason: str


def impulse_leg_60(
    cs: CandleSet,
    atr: float,
    min_atr_mult: float = 1.2,
    max_retrace: float = 0.618
) -> ImpulseState:
    """
    Detects the most recent VALID impulse leg on 60m structure.
    Fib extensions are only returned if the impulse is intact.
    """

    if len(cs.highs) < 30 or atr <= 0:
        return ImpulseState(False, "", 0, 0, 0, 0, "Insufficient data")

    highs = np.array(cs.highs)
    lows = np.array(cs.lows)
    closes = np.array(cs.closes)

    # Simple fractal swing detection
    swing_highs = []
    swing_lows = []

    for i in range(2, len(highs) - 2):
        if highs[i] > highs[i-1] and highs[i] > highs[i+1]:
            swing_highs.append((i, highs[i]))
        if lows[i] < lows[i-1] and lows[i] < lows[i+1]:
            swing_lows.append((i, lows[i]))

    if not swing_highs or not swing_lows:
        return ImpulseState(False, "", 0, 0, 0, 0, "No swings detected")

    last_high_idx, last_high = max(swing_highs, key=lambda x: x[0])
    last_low_idx, last_low = max(swing_lows, key=lambda x: x[0])

    if abs(last_high_idx - last_low_idx) < 3:
        return ImpulseState(False, "", 0, 0, 0, 0, "Swings too close / noisy")

    # Determine most recent impulse
        last_high_idx, last_high = max(swing_highs, key=lambda x: x[0])
        last_low_idx, last_low = max(swing_lows, key=lambda x: x[0])
        
    if abs(last_high_idx - last_low_idx) < 3:
        return ImpulseState(False, "", 0, 0, 0, 0, "Swings too close / noisy")

    if last_low_idx < last_high_idx:
        direction = "bull"
        lo, hi = last_low, last_high
        impulse_len = hi - lo
        retrace = (hi - closes[-1]) / impulse_len if impulse_len > 0 else 1
    else:
        direction = "bear"
        hi, lo = last_high, last_low
        impulse_len = hi - lo
        retrace = (closes[-1] - lo) / impulse_len if impulse_len > 0 else 1

    if impulse_len < min_atr_mult * atr:
        return ImpulseState(False, direction, lo, hi, 0, 0, "Impulse too small vs ATR")

    if retrace > max_retrace:
        return ImpulseState(False, direction, lo, hi, 0, 0, "Impulse already retraced")

    # Fib extensions
    if direction == "bull":
        fe127 = hi + 0.272 * impulse_len
        fe161 = hi + 0.618 * impulse_len
    else:
        fe127 = lo - 0.272 * impulse_len
        fe161 = lo - 0.618 * impulse_len

    return ImpulseState(
        valid=True,
        direction=direction,
        low=lo,
        high=hi,
        fe127=fe127,
        fe161=fe161,
        reason="Valid impulse leg"
    )


# ============================================================
# FAKEOUT FILTER (STRUCTURAL VETO GATE)
# ============================================================

def fakeout_filter(
    volume: VolumeState,
    atr: ATRState,
    walls: WallState,
) -> Tuple[bool, str]:
    """
    Structural fakeout detection gate.
    Returns (valid, reason). Never mutates state.
    """

    # --- Volume participation ---
    if not volume.confirmed:
        return False, f"Rejected: volume weak ({volume.ratio:.2f}x)"

    # --- Volatility regime ---
    if not atr.expanding:
        return False, f"Rejected: ATR not expanding ({atr.ratio:.2f}x)"

    # --- Liquidity absorption ---
    if walls.ask_refreshing:
        return False, "Rejected: ask wall refreshing (absorption detected)"

    # --- Structural sanity ---
    if walls.ask_near is not None:
        # Allow walls, but not directly overhead
        return False, "Rejected: dominant ask wall overhead"

    return True, "Structure validated"


@dataclass
class TradePlan:
    pair: str
    entry: float
    stop: float
    targets: List[float]
    size_units: float
    
    est_fees_usd: float
    rr_first: float
    roi_first_pct: float

    rationale: List[str]
    tp_reasons: List[str]
    walls: WallState

    # --- Live execution state ---
    filled_units: float = 0.0
    active: bool = True
    active_oco_ids: List[str] = field(default_factory=list)
    last_oco_update: float = 0.0
    filled_targets: List[int] = field(default_factory=list)
    
    # --- AI LIVE STATE (ADD HERE) ---
    ai_conf_entry: float
    ai_conf_live: float
    ai_timestamp: float


def build_trade_plan_pro(
    rt: PairRuntime,
    *,
    vci: float,
    ai_conf: float,
    capital_usd: float,
    fee_rate: float,
) -> Optional[TradePlan]:

    last = rt.last
    bid, ask = rt.bid, rt.ask

    rationale: List[str] = []
    tp_reasons: List[str] = []

    # ---------- STATE COMPUTATION ----------
    volume_state = check_volume_expansion(rt.cs60)
    atr_state = compute_atr_state(rt.cs60)
    walls = detect_walls(rt.depth, last)

    # ---------- FAKEOUT FILTER ----------
    valid, veto_reason = fakeout_filter(
        volume=volume_state,
        atr=atr_state,
        walls=walls
    )

    if not valid:
        logger.info(f"{rt.pair} vetoed: {veto_reason}")
        return None

    rationale.append(veto_reason)

    # ---------- ENTRY ----------
    entry = ask
    rationale.append("Entry at ask after structural validation")

    # ---------- STRUCTURAL BASE / STOP ----------
    base_high, base_low, base_range = base_from_min_bbw(rt.cs60)
    if math.isnan(base_low):
        return None

    if vci < 0.8:
        atr_mult = 1.2
        regime = "compressed"
    elif vci < 1.2:
        atr_mult = 1.8
        regime = "normal"
    else:
        atr_mult = 2.5
        regime = "expanding"

    stop = base_low - atr_mult * atr_state.value
    stop = min(stop, entry - 0.5 * atr_state.value)

    rationale.append(
        f"Stop below base {base_low:.6f} using ATR×{atr_mult} ({regime})"
    )

    risk_per_unit = entry - stop
    if risk_per_unit <= 0:
        return None
        
    # ---------- AI CONFIRMATION & SIZING MODIFIER ----------

    if ai_conf < 0.65:
        rationale.append("AI confidence below minimum threshold")
        return None

    if ai_conf >= 0.80:
        rationale.append("AI high-conviction signal")
    elif ai_conf >= 0.70:
        rationale.append("AI confirms trade")
        
    # ---------- TARGET DISCOVERY ----------
    targets: List[float] = []

    # Ask walls
    for p, _ in sorted(walls.asks, key=lambda x: x[0]):
        if p > entry:
            targets.append(p * 0.999)
            tp_reasons.append("Ask wall front-run")
            break

    # Daily pivots
    pivots = daily_floor_pivots(rt.cs60)
    if pivots.valid:
        for lvl, name in ((pivots.R1, "R1"), (pivots.R2, "R2"), (pivots.R3, "R3")):
            if lvl > entry:
                targets.append(lvl)
                tp_reasons.append(f"Daily pivot {name}")
                break

    # Impulse extensions
    impulse = impulse_leg_60(rt.cs60, atr_state.value)
    if impulse.valid:
        if ai_conf >= 0.65 and impulse.fe127 > entry:
            targets.append(impulse.fe127)
            tp_reasons.append("Fib 1.272 (AI ≥ 65%)")
        if ai_conf >= 0.80 and impulse.fe161 > entry:
            targets.append(impulse.fe161)
            tp_reasons.append("Fib 1.618 (AI ≥ 80%)")
        if ai_size_mult > 1.0:
            rationale.append("Position size boosted by AI conviction")

    if not targets:
        return None

    targets = sorted(set(targets))

    # ---------- POSITION SIZING ----------
    
    risk_usd = capital_usd * 0.01

    ai_size_mult = 1.25 if ai_conf >= 0.80 else 1.0
    size_units = (risk_usd / risk_per_unit) * ai_size_mult

    est_fees = (entry * size_units + targets[0] * size_units) * fee_rate

    rr_first = (targets[0] - entry) / risk_per_unit
    roi_first_pct = (targets[0] - entry) / entry * 100.0

    return TradePlan(
        pair=rt.pair,
        entry=entry,
        stop=stop,
        targets=targets,
        size_units=size_units,
        est_fees_usd=est_fees,
        rr_first=rr_first,
        roi_first_pct=roi_first_pct,
        rationale=rationale,
        tp_reasons=tp_reasons,
        walls={"asks": walls.asks, "bids": walls.bids},
        ai_conf_entry=ai_conf,
        ai_conf_live=ai_conf,
        ai_timestamp=time.time()

    )
    
    
def median_depth(depth: Dict[str, List[Tuple[float, float]]], side: str = "asks") -> float:
    """
    Returns the median volume of the orderbook on a given side.
    
    depth: live orderbook dictionary (keys: 'bids', 'asks')
    side: 'bids' or 'asks'
    """
    orders = depth.get(side, [])
    if not orders:
        return 0.0

    volumes = [size for price, size in orders]
    return float(np.median(volumes))
    
    
def target_filled(trade: TradePlan, idx: int, last_price: float) -> bool:
    if idx in trade.filled_targets:
        return True

    if last_price >= trade.targets[idx]:
        trade.filled_targets.append(idx)
        return True

    return False
    
    
def decay_ai_conf(trade: TradePlan, now_ts: float, half_life_sec: int = 1800):
    """
    Exponential decay of AI confidence over time.
    Half-life default: 30 minutes.
    """
    # First call initialization
    if trade.ai_timestamp == 0.0:
        trade.ai_timestamp = now_ts
        trade.ai_conf_live = trade.ai_conf_entry
        return

    elapsed = now_ts - trade.ai_timestamp
    if elapsed <= 0:
        return

    decay = 0.5 ** (elapsed / half_life_sec)
    trade.ai_conf_live *= decay
    trade.ai_timestamp = now_ts
    trail_mult = ai_trail_mult(trade.ai_conf_live)
    
def ai_trail_mult(ai_conf: float) -> float:
    """
    Higher confidence = looser trailing.
    Lower confidence = tighter protection.
    """
    if ai_conf >= 0.85:
        return 0.75
    if ai_conf >= 0.70:
        return 0.50
    return 0.35
    
    
def scan_structure(rt: PairRuntime) -> MarketStruct:
    atr_state = compute_atr_state(rt.cs60)
    vci = atr_state.ratio

    base_high, base_low, _ = base_from_min_bbw(rt.cs60)

    walls = detect_walls(rt.depth, rt.last)

    impulse = impulse_leg_60(rt.cs60, atr_state.value)
    fib_ext = impulse.fe161 if impulse.valid else None

    return MarketStruct(
        new_base_low=base_low,
        vci=vci,
        atr=atr_state.value,
        fib_ext=fib_ext,
        new_ask_wall=walls.ask_near
    )
    
    
@dataclass
class MarketStruct:
    """
    Live market state abstraction for OCO logic.
    """
    new_base_low: float
    vci: float
    atr: float = 0.0
    fib_ext: Optional[float] = None
    new_ask_wall: Optional[float] = None

def move_stop_to_be(
    trade: TradePlan,
    depth: Dict[str, List[Tuple[float, float]]],
    struct: MarketStruct,
    last_price: float
) -> Tuple[bool, str]:
    """
    Move stop to break-even (BE) when safe:
    - Ensures first TP milestone reached
    - Checks liquidity absorption at dominant walls
    - Updates TradePlan.stop safely
    """

    # 1️⃣ Check if first TP milestone is filled
    if not target_filled(trade, 0, last_price=last_price):
        return False, "No TP milestone reached"

    # 2️⃣ Evaluate dominant ask walls for liquidity absorption
    ask_volumes = depth.get("asks", [])
    if ask_volumes:
        median_ask = median_depth(depth, "asks")
        max_ask = max(size for price, size in ask_volumes)
        if max_ask > 1.5 * median_ask:
            return False, "Ask wall too strong, liquidity not absorbed"

    # 3️⃣ Move stop to break-even
    trade.stop = max(trade.stop, trade.entry)
    
    # 4️⃣ Optional: tighten stop based on structural base or ATR
    if struct.new_base_low and struct.atr:
        safe_stop = struct.new_base_low - trail_mult * struct.atr
        if safe_stop > trade.stop:
            trade.stop = safe_stop

    return True, "Stop moved to BE safely"
    
    
def evaluate_oco_update(trade: TradePlan, struct: MarketStruct, last_price: float) -> List[str]:
    reasons = []

    # --- STOP LOGIC ---
    if struct.new_base_low > trade.stop:
        reasons.append("Higher structural base formed")

    if struct.vci > 1.5:
        reasons.append("Volatility expansion — protect gains")

    # --- TARGET LOGIC ---
    if struct.new_ask_wall and struct.new_ask_wall < trade.targets[0]:
        reasons.append("Closer dominant ask wall")

    if struct.fib_ext > trade.targets[-1] and target_filled(trade, 0, last_price):
        reasons.append("Continuation leg confirmed")

    return reasons
    
    
def build_modified_oco(trade: TradePlan, struct: MarketStruct) -> Tuple[float, List[float]]:
    """
    Adjusts an existing TradePlan using live market state.
    Updates stop and targets based on new structure.
    """
    # Adjust stop conservatively
    new_stop = max(
    trade.stop,
    struct.new_base_low - ai_trail_mult(trade.ai_conf_live) * struct.atr
)

    # Copy and adjust targets
    new_targets = trade.targets.copy()
    if struct.new_ask_wall:
        new_targets[0] = struct.new_ask_wall * 0.999

    if struct.fib_ext:
        new_targets.append(struct.fib_ext)

    return new_stop, sorted(set(new_targets))

 
def place_kraken_oco(exchange, pair: str, trade: TradePlan) -> List[str]:
    """
    Places a Kraken-style OCO with:
    - One-trade-per-pair enforcement
    - Minimum size enforcement
    - Precision handling
    - Partial fill awareness
    """

    # ---------- ONE TRADE PER PAIR ----------
    active_trades: Dict[str, TradePlan]  # key = pair
    logger.warning(f"[{pair}] Trade already active — refusing duplicate placement")
    return []

    # ---------- MARKET METADATA ----------
    market = exchange.market(pair)

    min_size = market["limits"]["amount"]["min"]
    amt_prec = market["precision"]["amount"]
    price_prec = market["precision"]["price"]

    # ---------- SIZE ENFORCEMENT ----------
    amount = round(float(trade.size_units), amt_prec)

    if amount < min_size:
        logger.info(
            f"[{pair}] Order skipped — size {amount} < min {min_size}"
        )
        return []

    # ---------- PRICE ENFORCEMENT ----------
    tp_price = round(float(trade.targets[0]), price_prec)
    sl_price = round(float(trade.stop), price_prec)

    if sl_price >= tp_price:
        logger.error(f"[{pair}] Invalid OCO prices (SL >= TP)")
        return []

    # ---------- OCO PARAMS ----------
    params = {
        "close[ordertype]": "stop-loss",
        "close[price]": f"{sl_price:.{price_prec}f}",
    }

    # ---------- PLACE ORDER ----------
    try:
        order = exchange.create_order(
            symbol=pair,
            type="limit",
            side="sell",
            amount=amount,
            price=f"{tp_price:.{price_prec}f}",
            params=params,
        )
    except Exception as e:
        logger.exception(f"[{pair}] OCO placement failed: {e}")
        return []

    order_id = order["id"]

    # ---------- REGISTER TRADE ----------
    trade.active_oco_ids = [order_id]
    active_trades[pair] = trade

    # ---------- INITIAL FILL SNAPSHOT ----------
    filled = float(order.get("filled", 0.0))
    trade.filled_units = filled

    logger.info(
        f"[{pair}] OCO placed | size={amount} filled={filled} "
        f"TP={tp_price} SL={sl_price}"
    )

    return [order_id]
 
    
def live_oco_update(
    trade_id: str,
    exchange,
    pair: str,
    rt_provider,
    poll_interval: int = 10
):
    """
    Dedicated thread per TradePlan.
    Safely manages BE, trailing stop, and target updates.
    """

    lock = trade_locks[trade_id]
    trade = active_trades[trade_id]

    logger.info(f"[{pair}] Live OCO thread started")

    while trade.active:
        
        rt = rt_provider(pair)
        
        decay_ai_conf(trade, time.time())
        
        struct = scan_structure(rt)
        
        # BE logic
        move_stop_to_be(...)

        # Trailing stop logic
        safe_stop = struct.new_base_low - trail_mult *     struct.atr
        trade.stop = max(trade.stop, safe_stop)

        # OCO update if changed

        with lock:
            # ---------- REFRESH FILL STATE ----------
            if trade.active_oco_ids:
                order = exchange.fetch_order(trade.active_oco_ids[0], pair)
                trade.filled_units = max(
                trade.filled_units,
                float(order.get("filled", 0.0))
            )
                
              

            # ---------- BREAK EVEN LOGIC ----------
            moved, msg = move_stop_to_be(
                trade=trade,
                depth=rt.depth,
                struct=struct,
                last_price=rt.last
            )
            if moved:
                logger.info(f"[{pair}] {msg}")

                # --- STRUCTURAL UPDATE LOGIC ---
                reasons = evaluate_oco_update(trade, struct, rt.last)
                if reasons:
                    new_stop, new_targets = build_modified_oco(trade, struct)
                    trade.stop = new_stop
                    trade.targets = new_targets

                    modify_kraken_oco(
                        exchange,
                        pair,
                        trade.active_oco_ids,
                        trade
                    )

                    for r in reasons:
                        logger.info(f"[{pair}] OCO update: {r}")

                # --- DASHBOARD UPDATE ---
                state.candidates = [
                    c for c in state.candidates if c["pair"] != pair
                ]
                state.candidates.append({
                    "pair": pair,
                    "signal": "LIVE",
                    "conf": trade.rr_first,
                    "msg": f"Stop {trade.stop:.5f}"
                })

            time.sleep(poll_interval)


            logger.exception(f"[{pair}] Live OCO error: {e}")
            time.sleep(15)

            logger.info(f"[{pair}] Live OCO thread terminated")


def modify_kraken_oco(exchange, pair: str, trade: TradePlan):
    now = time.time()

    # Prevent rapid-fire cancels
    if now - trade.last_oco_update < 5:
        return

    if not trade.active_oco_ids:
        return

    # 1️⃣ Cancel existing orders
    exchange.cancel_orders(trade.active_oco_ids, pair)

    # 2️⃣ Small safety delay
    time.sleep(0.5)

    # 3️⃣ Re-place
    new_ids = place_kraken_oco(exchange, pair, trade)

    trade.active_oco_ids = new_ids
    trade.last_oco_update = now


def build_target_ladder(pivots, fibs, walls):
    targets = []

    if walls.ask_near:
        targets.append(("TP1", walls.ask_near, "Orderbook resistance"))

    if pivots.R2:
        targets.append(("TP2", pivots.R2, "Daily R2"))

    if fibs.fe161:
        targets.append(("TP3", fibs.fe161, "Fib 1.618 extension"))

    return targets
    

def monitor_positions(rt, plan, position_state):
    updated_structure = scan_structure_only(rt)
    return evaluate_oco_update(plan, updated_structure, position_state)  


# ============================================================
# MARKET DATA
# ============================================================
def fetch_ohlcv(exchange, symbol, tf="15m", limit=200) -> pd.DataFrame:
    ohlcv = exchange.fetch_ohlcv(symbol, tf, limit=limit)
    df = pd.DataFrame(
        ohlcv,
        columns=["ts","open","high","low","close","vol"]
    )
    df["ts"] = pd.to_datetime(df["ts"], unit="ms")
    df.set_index("ts", inplace=True)
    return df.astype(float)

def one_pass(exchange):
    # -------------------------
    # System safety
    # -------------------------
    temp = get_cpu_temp()
    if temp > 82:
        logger.warning(f"Thermal throttle: {temp}°C")
        time.sleep(60)
        return []

    candidates = []

    with state_lock:
        state.health = {
            "temp": round(temp, 1),
            "ram": psutil.virtual_memory().percent
        }
        state.last_update = datetime.utcnow().strftime("%H:%M:%S")
        state.candidates.clear()

    markets = [
        s for s in exchange.symbols
        if s.endswith("/USD") and "USD/USD" not in s
    ]

    for sym in markets:
        try:
            # -------------------------
            # Data fetch
            # -------------------------
            df60 = fetch_ohlcv(exchange, sym, "60m")
            df60 = engineer_features(df60)

            signal, conf = run_ai_gate(df60)

            entry = {
                "pair": sym,
                "signal": "WAIT",
                "conf": conf,
                "msg": "No signal"
            }

            if signal == 1 and conf >= 0.70:
                entry["signal"] = "BUY"
                entry["msg"] = "AI confirmed — structural scan pending"
                candidates.append(sym)

            with state_lock:
                state.candidates.append(entry)

        except Exception as e:
            logger.error(f"{sym} scan failed: {e}")

    return candidates

# ============================================================
# ENTRY POINT
# ============================================================
def main():
    cfg = load_api_config()
    exchange = ccxt.kraken({
        "apiKey": cfg["kraken_api_key"],
        "secret": cfg["kraken_api_secret"],
        "enableRateLimit": True
    })

    # -------------------------
    # Runtime provider
    # -------------------------
def rt_provider(pair: str) -> PairRuntime:
        
    def fetch_pair_runtime(exchange, pair) -> PairRuntime:
        ...
        return fetch_pair_runtime(exchange, pair)

    # -------------------------
    # Start dashboard
    # -------------------------
    Thread(
        target=lambda: app.run(
            host="0.0.0.0",
            port=5000,
            debug=False,
            use_reloader=False
        ),
        daemon=True
    ).start()

    logger.info("ApolloZeus v7 — LIVE")

    # -------------------------
    # Main control loop
    # -------------------------
    while True:
      
    
        try:
            # 1️⃣ Scan market
            candidates = one_pass(exchange)

            # 2️⃣ Fetch current capital
            balance = exchange.fetch_balance()
            capital_usd = balance["USD"]["free"]

            # 3️⃣ Build trade plans
            for pair in candidates:
                with trade_lock:
                    active_trades: Dict[str, TradePlan]  # key = pair
                continue  # already live

                rt = rt_provider(pair)

                plan = build_trade_plan_pro(
                    rt,
                    vci=compute_atr_state(rt.cs60).ratio,
                    ai_conf=0.75,  # already gated upstream
                    capital_usd=capital_usd,
                    fee_rate=0.002
                )

                if not plan:
                    continue

                with trade_lock:
                    active_trades[pair] = plan
                    trade_locks[pair] = threading.Lock()

                # 4️⃣ Spawn live OCO manager
                Thread(
                    target=live_oco_update,
                    args=(pair, exchange, pair, rt_provider),
                    daemon=True
                ).start()

                logger.info(f"{pair} trade activated")

            time.sleep(60)

        except Exception as e:
            logger.exception("Main loop failure: {e}")
            time.sleep(15)
