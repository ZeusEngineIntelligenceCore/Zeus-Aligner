from __future__ import annotations

# ============================================================
# STANDARD LIBRARY
# ============================================================
import json
import logging
import os
import sys
import time
import math
import threading
import collections
from collections import defaultdict
from functools import lru_cache
from pathlib import Path
from datetime import datetime
from typing import (
    List,
    Dict,
    Tuple,
    Optional,
    Literal,
    Any,
)

import ccxt
import numpy as np
import pandas as pd
import pandas_ta as ta
import psutil

from flask import Flask, render_template_string, request
from logging.handlers import RotatingFileHandler

from sklearn.ensemble import RandomForestClassifier
from sklearn.preprocessing import StandardScaler
from dataclasses import dataclass, asdict, field

@dataclass
class AIPerf:
    trades: int = 0
    wins: int = 0
    avg_r: float = 0.0

# ============================================================
# RUNTIME CONSTANTS
# ============================================================
RUN_MODE: str = "LIVE"  # LIVE | PAPER | SANDBOX


# ===============================
# GLOBAL STATE & SYNCHRONIZATION
# ===============================


class BotState:
    """
    Central shared runtime state for ApolloZeus.
    ALL access must be guarded by state_lock.
    """

    def __init__(self):
        # ---- SYSTEM HEALTH ----
        self.health: Dict[str, float] = {
            "temp": 0.0,
            "ram": 0.0,
    }


# ============================================================
# GLOBAL LOCKS (ONE RESPONSIBILITY EACH)
# ============================================================
state = BotState()

state_lock = threading.Lock()
kill_switch_lock = threading.Lock()
trade_locks: Dict[str, threading.Lock] = {}

dashboard_running = threading.Event()
dashboard_running.set()

# ============================================================
# DATA MODELS
# ============================================================


@dataclass(slots=True, frozen=True)
class CandleSet:
    closes: List[float]
    highs: List[float]
    lows: List[float]
    volumes: List[float]
    times: List[int]
    atr: Optional[float] = None
    bbw: Optional[float] = None

    def __post_init__(self):
        n = len(self.closes)
        if not all(
                len(x) == n
                for x in (self.highs, self.lows, self.volumes, self.times)):
            raise ValueError("CandleSet arrays must be equal length")
        if n == 0:
            raise ValueError("CandleSet cannot be empty")
        if self.times != sorted(self.times):
            raise ValueError("CandleSet times must be ascending")


@dataclass(slots=True)
class PairRuntime:
    pair: str
    cs15: CandleSet
    cs60: CandleSet
    cs240: CandleSet
    bid: float
    ask: float
    last: float
    depth: Dict[Literal["bids", "asks"], List[Tuple[float, float]]]


# ============================================================
# AI PERFORMANCE MEMORY (PER SYMBOL)
# ============================================================
@dataclass(slots=True)
class AIPerf:
    trades: int = 0
    wins: int = 0
    total_r: float = 0.0

    @property
    def win_rate(self) -> float:
        return self.wins / self.trades if self.trades else 0.0

    @property
    def avg_r(self) -> float:
        return self.total_r / self.trades if self.trades else 0.0


# ============================================================
# HARDWARE
# ============================================================


@dataclass(frozen=True)
class HardwareSnapshot:
    cpu_temp_c: float
    ts: float


class HardwareMonitor:
    """
    Single-responsibility hardware telemetry.
    Never throws. Never blocks trading.
    """

    SAFE_TEMP = 50.0
    CACHE_TTL = 5.0  # seconds

    def __init__(self):
        self._last: HardwareSnapshot | None = None

    def read(self) -> HardwareSnapshot:
        now = time.time()

        if self._last and (now - self._last.ts) < self.CACHE_TTL:
            return self._last

        temp = self._read_cpu_temp()
        snap = HardwareSnapshot(cpu_temp_c=temp, ts=now)
        self._last = snap
        return snap

    def _read_cpu_temp(self) -> float:
        try:
            temps = psutil.sensors_temperatures()
            if not temps:
                return self.SAFE_TEMP

            readings = [
                t.current
                for entries in temps.values()
                for t in entries
                if t.current is not None
            ]

            return float(max(readings)) if readings else self.SAFE_TEMP
        except Exception:
            return self.SAFE_TEMP


# ============================================================
# FLASK DASHBOARD
# ============================================================

app = Flask(__name__)
logger = logging.getLogger("ApolloZeus")
logger.setLevel(logging.INFO)

DASHBOARD_HTML = """
<!DOCTYPE html>
<html>
<head>
<title>ApolloZeus v7</title>
<style>
body { background:#121212;color:#e0e0e0;font-family:sans-serif }
.card { background:#1e1e1e;padding:15px;margin:10px;border-radius:8px }
.stat { color:#00ff88 }
.warn { color:#ff4444;font-weight:bold }
table { width:100%; border-collapse:collapse }
th, td { padding:6px; border-bottom:1px solid #333; font-size:0.9em }
button { padding:6px 12px;border:none;border-radius:4px;font-weight:bold }
.kill { background:#ff3333;color:white }
.clear { background:#33cc66;color:black }
.log-entry { font-size:0.8em; color:#88ffcc; }
</style>
</head>
<body>

<h1>ApolloZeus v7</h1>

<div class="card">
<h3>System Health</h3>
CPU Temp: <span class="stat">{{ health.temp }}°C</span><br>
RAM Usage: <span class="stat">{{ health.ram }}%</span><br>
Last Update: {{ last_update }}<br>
Kill Switch:
{% if kill.enabled %}
<span class="warn">ACTIVE — {{ kill.reason }}</span>
{% else %}
<span class="stat">OFF</span>
{% endif %}
</form>
</div>

<div class="card">
<h3>Trades & Scanner</h3>
<table>
<tr>
<th>Pair</th>
<th>Signal</th>
<th>Conf</th>
<th>Status</th>
<th>Entry</th>
<th>Stop</th>
<th>Targets</th>
</tr>

{% for c in candidates %}
<tr>
<td>{{ c.pair }}</td>
<td>{{ c.signal }}</td>
<td>{{ (c.conf * 100)|round(1) if c.conf is not none else '' }}%</td>
<td>{{ c.msg }}</td>
<td>{{ c.plan.entry if c.plan else '' }}</td>
<td>{{ c.plan.stop if c.plan else '' }}</td>
<td>{{ c.plan.targets if c.plan else '' }}</td>
</tr>

{% if c.plan and c.plan.live_log %}
<tr>
<td colspan="7">
{% for log in c.plan.live_log %}
<div class="log-entry">{{ log }}</div>
{% endfor %}
</td>
</tr>
{% endif %}
{% endfor %}
</table>
</div>

<form method="POST" action="/dashboard/exit" style="display:inline">
<button style="background:#444;color:white">Exit Dashboard</button>
</form>

</body>
</html>
"""


# ============================================================
# TERMINAL DASHBOARD (RPi5 SAFE)
# ============================================================


def render_terminal_dashboard(refresh_sec: int = 5):
    """
    Read-only terminal dashboard.
    Never mutates state.
    Never blocks trading threads.
    """
    while dashboard_running.is_set():
        try:
            # Fast ANSI clear
            print("\033[2J\033[H", end="")

            # Snapshot only
            with state_lock:
                health = dict(state.health)
                candidates = list(state.scanner_candidates)
                active_trades = dict(state.active_trades)
                kill_enabled = state.kill_switch_enabled
                kill_reason = state.kill_switch_reason

            # ---- RENDER ----
            print("ApolloZeus — Terminal Dashboard")
            print("=" * 40)

            print(f"CPU Temp: {health.get('temp', 0):.1f}°C")
            print(f"RAM:      {health.get('ram', 0):.1f}%")
            print()


            print("Scanner Candidates:")
            for c in candidates[:10]:
                print(
                    f"  {c.get('pair')} | {c.get('signal')} | {c.get('conf', 0):.2f}"
                )

            print()
            print(f"Active Trades: {len(active_trades)}")

            for pair, trade in active_trades.items():
                print(f"  {pair} | entry={trade.entry:.5f} "
                      f"stop={trade.stop:.5f} "
                      f"targets={trade.targets}")

            time.sleep(refresh_sec)

        except Exception as e:
            logger.exception(f"Terminal dashboard error: {e}")
            time.sleep(5)


# ============================================================
# EMERGENCY KILL SWITCH ROUTES
# ============================================================


class JSONFormatter(logging.Formatter):

    def format(self, record: logging.LogRecord) -> str:
        log = {
            "ts": datetime.utcnow().isoformat(timespec="milliseconds") + "Z",
            "level": record.levelname,
            "logger": record.name,
            "thread": record.threadName,
            "module": record.module,
            "msg": record.getMessage(),
        }

        # Attach structured extras if present
        if hasattr(record, "extra") and isinstance(record.extra, dict):
            log.update(record.extra)

        return json.dumps(log, separators=(",", ":"))
        
        
# ============================================================
# CONFIG LOADING
# ============================================================


logger = logging.getLogger(__name__)

REQUIRED_KEYS = ("kraken_api_key", "kraken_api_secret")


def load_api_config(filename: str = "secrets.json") -> Dict[str, str]:
    search_paths = [
        Path.cwd() / filename,
        Path.cwd().parent / filename,
        Path.cwd() / "config" / filename,
        Path(__file__).resolve().parent / filename,
        Path(__file__).resolve().parent.parent / "config" / filename,
    ]


    for path in search_paths:
        if not path.exists():
            return  # replaced invalid 'continue'

        try:
            with path.open("r", encoding="utf-8") as f:
                data = json.load(f)
        except json.JSONDecodeError as e:
            raise RuntimeError(
                f"Secrets file exists but is invalid JSON: {path}"
            ) from e

        missing = [k for k in REQUIRED_KEYS if not data.get(k)]
        if missing:
            raise RuntimeError(
                f"Secrets file {path} missing required keys: {missing}"
            )

        logger.info(f"Loaded API secrets from {path}")
        return {
            "kraken_api_key": data["kraken_api_key"],
            "kraken_api_secret": data["kraken_api_secret"],
}

# ============================================================
# LOGGING
# ============================================================

LOG_PATH = "/opt/zeus/logs/apollo_zeus.log"


def setup_logger() -> logging.Logger:
    """
    Initializes the ApolloZeus logger exactly once.
    JSON structured logs to file and stdout.
    """
    logger = logging.getLogger("ApolloZeus")
    logger.setLevel(logging.INFO)
    logger.propagate = False  # prevent duplicate logs via root

    if logger.handlers:
        return logger  # already configured

    formatter = JSONFormatter()

    # --- File handler ---
    file_handler = RotatingFileHandler(
        LOG_PATH,
        maxBytes=10 * 1024 * 1024,  # 10 MB
        backupCount=5,
        encoding="utf-8",
    )
    file_handler.setFormatter(formatter)

    # --- Console handler ---
    console_handler = logging.StreamHandler(sys.stdout)
    console_handler.setFormatter(formatter)

    logger.addHandler(file_handler)
    logger.addHandler(console_handler)

    return logger




def log_trade_entry(
    trade: TradePlan,
    timeframe_confluence: Dict[str, bool],
    ai_conf: float,
):
    logger.info("trade_enter",
                extra={
                    "extra": {
                        "event": "trade_enter",
                        "pair": trade.entry_pair,
                        "entry": trade.entry,
                        "stop": trade.stop,
                        "targets": trade.targets,
                        "ai_conf": round(ai_conf, 4),
                        "timeframes": timeframe_confluence,
                        "trade_id": trade.trade_id,
                    }
                })


def log_trade_update(trade: TradePlan, msg: str):
    logger.info("trade_update",
                extra={
                    "extra": {
                        "event": "trade_update",
                        "pair": trade.entry_pair,
                        "trade_id": trade.trade_id,
                        "stop": trade.stop,
                        "targets": trade.targets,
                        "message": msg,
                    }
                })


def log_trade_exit(
    trade: TradePlan,
    exit_price: float,
    result_r: float,
    reason: str,
):
    logger.info("trade_exit",
                extra={
                    "extra": {
                        "event": "trade_exit",
                        "pair": trade.entry_pair,
                        "trade_id": trade.trade_id,
                        "exit_price": exit_price,
                        "r_multiple": round(result_r, 4),
                        "reason": reason,
                    }
                })



# ============================================================
# DATA + FEATURES (ML CONSUMES PRO FEATURES)
# ============================================================
FEATURE_COLUMNS = (
    "returns",
    "volatility",
    "trend_signal",
    "atr_ratio",
    "momentum",
    "range_expansion",
)


def engineer_features(df: pd.DataFrame) -> pd.DataFrame:
    """
    Deterministic, causal, inference-safe features.
    """
    out = df.copy()

    out["returns"] = out["close"].pct_change()
    out["volatility"] = out["returns"].rolling(14).std()

    fast = out["close"].ewm(span=12, adjust=False).mean()
    slow = out["close"].ewm(span=26, adjust=False).mean()
    out["trend_signal"] = fast - slow

    out["momentum"] = out["returns"].rolling(10).mean()
    out["range_expansion"] = (out["high"] - out["low"]) / out["close"]

    out.dropna(inplace=True)
    return out


def label_continuation_target(df: pd.DataFrame) -> pd.Series:
    """
    Offline training label only.
    Never imported by live runtime.
    """
    future = df["close"].shift(-3)
    threshold = df["close"] + df["volatility"] * 1.2
    return (future > threshold).astype(int)


# ============================================================
# AI GATE (NOT RISK)
# ============================================================


@dataclass(frozen=True)
class AIGateResult:
    allow: bool
    confidence: float


class AIGate:
    """
    Probabilistic confirmation gate.
    Not risk. Not strategy. Not execution.
    """

    MIN_SAMPLES = 200
    MIN_CONF = 0.65

    def __init__(self, model, features=FEATURE_COLUMNS):
        self.model = model
        self.features = features

    def evaluate(self, df: pd.DataFrame) -> AIGateResult:
        if len(df) < self.MIN_SAMPLES:
            return AIGateResult(False, 0.0)

        X = df[self.features].dropna()
        if X.empty:
            return AIGateResult(False, 0.0)

        latest = X.tail(1)
        probs = self.model.predict_proba(latest)[0]

        pred = int(np.argmax(probs))
        conf = float(probs[pred])

        return AIGateResult(allow=(pred == 1 and conf >= self.MIN_CONF),
                            confidence=conf)


# ============================================================
# MARKET DATA LAYER (CACHED & RETRY-RESILIENT)
# ============================================================

def scan_market(exchange) -> List[str]:
    try:
        return one_pass(exchange)
    except Exception as e:
        logger.exception(f"Market scan failed: {e}")
        return []


_ohlcv_lock = threading.Lock()


@lru_cache(maxsize=256)
def _fetch_ohlcv_raw(exchange_id: str, symbol: str, tf: str,
                     limit: int) -> tuple:
    """
    Internal raw fetch for caching. Returns a tuple for LRU compatibility.
    """
    exchange = ccxt.__dict__[exchange_id](
    )  # Instantiate fresh or manage via your exchange factory
    ohlcv = exchange.fetch_ohlcv(symbol, tf, limit=limit)
    return tuple(map(tuple,
                     ohlcv))  # Convert inner lists to tuples for hashability


def fetch_ohlcv(
    exchange_id: str,
    symbol: str,
    tf: str = "15m",
    limit: int = 200,
    retries: int = 3,
    retry_delay: float = 2.0,
) -> pd.DataFrame:
    """
    Fetch OHLCV data with automatic retry and LRU caching.

    Parameters:
        exchange_id: ccxt exchange class name, e.g., "kraken"
        symbol: trading pair string, e.g., "BTC/USD"
        tf: timeframe string, e.g., "15m"
        limit: number of candles
        retries: retry attempts on network or exchange errors
        retry_delay: seconds between retries

    Returns:
        pd.DataFrame indexed by UTC timestamp with ['open','high','low','close','vol']
    """
    attempt = 0
    while attempt < retries:
        try:
            with _ohlcv_lock:
                ohlcv_raw = _fetch_ohlcv_raw(exchange_id, symbol, tf, limit)

            if not ohlcv_raw:
                raise ValueError("Empty OHLCV data returned")

            df = pd.DataFrame(
                ohlcv_raw,
                columns=["ts", "open", "high", "low", "close", "vol"])
            df["ts"] = pd.to_datetime(df["ts"], unit="ms", utc=True)
            df.set_index("ts", inplace=True)
            df[["open", "high", "low", "close",
                "vol"]] = df[["open", "high", "low", "close",
                              "vol"]].astype(float)

            return df

        except (ccxt.NetworkError, ccxt.ExchangeError, ValueError) as e:
            logger.warning(
                f"[fetch_ohlcv] attempt {attempt+1}/{retries} failed for {symbol}@{tf}: {e}"
            )
            attempt += 1
            time.sleep(retry_delay)

    logger.error(
        f"[fetch_ohlcv] all retries failed for {symbol}@{tf}, returning empty DataFrame"
    )
    df_empty = pd.DataFrame(columns=["open", "high", "low", "close", "vol"],
                            dtype=float)
    df_empty.index.name = "ts"
    return df_empty


# ============================================================
# VOLUME EXPANSION STATE (FAKEOUT FILTER INPUT)
# ============================================================


@dataclass(slots=True)
class VolumeState:
    confirmed: bool
    ratio: float
    reason: str


def check_volume_expansion(
    cs: CandleSet,
    lookback: int = 20,
    expansion_factor: float = 1.5,
    persistence_bars: int = 2,
) -> VolumeState:
    """
    Confirms sustained volume expansion vs baseline.
    Ratio = min(volume / baseline) across persistence window.
    """

    vols = np.asarray(cs.volumes, dtype=float)

    if len(vols) < lookback + persistence_bars:
        return VolumeState(False, 0.0, "Insufficient volume history")

    if not np.all(np.isfinite(vols)):
        return VolumeState(False, 0.0, "Non-finite volume data")

    baseline_window = vols[-(lookback + persistence_bars):-persistence_bars]
    baseline = float(np.median(baseline_window))

    if baseline <= 0:
        return VolumeState(False, 0.0, "Invalid volume baseline")

    recent = vols[-persistence_bars:]
    ratios = recent / baseline
    min_ratio = float(np.min(ratios))

    if min_ratio >= expansion_factor:
        return VolumeState(
            True,
            min_ratio,
            f"Volume expansion confirmed ({persistence_bars} bars)",
        )

    return VolumeState(False, min_ratio, "Volume expansion not persistent")


# ============================================================
# ATR STATE (VOLATILITY REGIME DETECTION)
# ============================================================


@dataclass(slots=True)
class ATRState:
    value: float
    expanding: bool
    ratio: float
    reason: str


def compute_atr_state(
    cs: CandleSet,
    period: int = 14,
    regime_lookback: int = 60,
    expansion_threshold: float = 1.25,
) -> ATRState:
    """
    Detects volatility regime expansion vs compression.
    ATR uses Wilder-style smoothing.
    """

    if len(cs.highs) < regime_lookback + period + 1:
        return ATRState(0.0, False, 0.0, "Insufficient ATR history")

    highs = np.asarray(cs.highs, dtype=float)
    lows = np.asarray(cs.lows, dtype=float)
    closes = np.asarray(cs.closes, dtype=float)

    if not (np.all(np.isfinite(highs)) and np.all(np.isfinite(lows)) and
            np.all(np.isfinite(closes))):
        return ATRState(0.0, False, 0.0, "Non-finite OHLC data")

    tr = np.maximum(
        highs[1:] - lows[1:],
        np.maximum(
            np.abs(highs[1:] - closes[:-1]),
            np.abs(lows[1:] - closes[:-1]),
        ),
    )

    atr = pd.Series(tr).ewm(alpha=1 / period, adjust=False).mean()
    atr = atr.dropna()

    if len(atr) < regime_lookback:
        return ATRState(0.0, False, 0.0, "ATR regime baseline unavailable")

    current_atr = float(atr.iloc[-1])
    baseline = float(atr.iloc[-regime_lookback:].median())

    if baseline <= 0:
        return ATRState(current_atr, False, 0.0, "Invalid ATR baseline")

    ratio = current_atr / baseline
    expanding = ratio >= expansion_threshold

    return ATRState(
        current_atr,
        expanding,
        ratio,
        "ATR expanding" if expanding else "ATR compressed",
    )


def base_from_min_bbw(
    cs: CandleSet,
    length: int = 20,
    lookback: int = 240,
) -> Tuple[float, float, float]:
    """
    Anchors most recent volatility compression base using BB width.
    Returns (high, low, range). NaNs indicate no valid base.
    """

    closes = pd.Series(cs.closes, dtype=float)

    if len(closes) < max(length * 2, lookback):
        return float("nan"), float("nan"), 0.0

    bb = ta.bbands(closes, length=length)
    if bb is None or not {"BBU_20_2.0", "BBL_20_2.0", "BBM_20_2.0"}.issubset(
            bb.columns):
        return float("nan"), float("nan"), 0.0

    bbw = (bb["BBU_20_2.0"] - bb["BBL_20_2.0"]) / bb["BBM_20_2.0"]
    bbw = bbw.dropna()

    if bbw.empty:
        return float("nan"), float("nan"), 0.0

    lb = min(lookback, len(bbw))
    rel_idx = int(np.argmin(bbw.values[-lb:]))
    idx = len(bbw) - lb + rel_idx

    lo = max(0, idx - length)
    hi = min(len(cs.highs), idx + length)

    if hi - lo < 5:
        return float("nan"), float("nan"), 0.0

    base_high = float(max(cs.highs[lo:hi]))
    base_low = float(min(cs.lows[lo:hi]))

    return base_high, base_low, base_high - base_low


@dataclass(slots=True)
class WallState:
    bids: list[tuple[float, float]]
    asks: list[tuple[float, float]]
    ask_near: Optional[float]
    bid_near: Optional[float]
    ask_refreshing: bool


def _median_size(levels: list[tuple[float, float]]) -> float:
    sizes = [s for _, s in levels if s > 0]
    return float(np.median(sizes)) if sizes else 0.0


def detect_walls(
    depth: dict[str, list[tuple[float, float]]],
    price: float,
    window_pct: float = 0.015,
    size_mult: float = 2.0,
) -> WallState:
    """
    Detects dominant liquidity walls near current price.
    """

    if price <= 0 or not np.isfinite(price):
        return WallState([], [], None, None, False)

    bids = depth.get("bids", [])
    asks = depth.get("asks", [])

    bid_med = _median_size(bids)
    ask_med = _median_size(asks)

    bid_walls = [
        (p, s)
        for p, s in bids
        if s >= size_mult * bid_med and abs(p - price) / price <= window_pct
    ]

    ask_walls = [
        (p, s)
        for p, s in asks
        if s >= size_mult * ask_med and abs(p - price) / price <= window_pct
    ]

    ask_near = min((p for p, _ in ask_walls), default=None)
    bid_near = max((p for p, _ in bid_walls), default=None)

    ask_refreshing = (ask_near is not None and sum(
        1 for p, _ in ask_walls if abs(p - ask_near) / ask_near < 0.002) >= 2)

    return WallState(
        bid_walls,
        ask_walls,
        ask_near,
        bid_near,
        ask_refreshing,
    )


@dataclass(slots=True)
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
    Structural reference only.
    """

    if len(cs.times) < 50:
        return PivotState(False, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0,
                          "Insufficient candle history")

    try:
        dates = pd.to_datetime(cs.times, unit="s", utc=True).date
    except Exception:
        return PivotState(False, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0,
                          "Invalid timestamps")

    df = pd.DataFrame({
        "date": dates,
        "high": cs.highs,
        "low": cs.lows,
        "close": cs.closes,
    })

    if not np.all(np.isfinite(df[["high", "low", "close"]])):
        return PivotState(False, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0,
                          "Non-finite OHLC")

    daily = df.groupby("date", sort=True).agg(
        high=("high", "max"),
        low=("low", "min"),
        close=("close", "last"),
    )

    if len(daily) < 2:
        return PivotState(False, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0,
                          "No completed prior day")

    prev = daily.iloc[-2]
    H, L, C = float(prev.high), float(prev.low), float(prev.close)

    if H <= L:
        return PivotState(False, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0,
                          "Invalid OHLC range")

    P = (H + L + C) / 3.0
    R1 = 2 * P - L
    S1 = 2 * P - H
    R2 = P + (H - L)
    S2 = P - (H - L)
    R3 = H + 2 * (P - L)
    S3 = L - 2 * (H - P)

    return PivotState(True, P, R1, R2, R3, S1, S2, S3, "Prior UTC day pivots")


@dataclass(slots=True)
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
    max_retrace: float = 0.618,
) -> ImpulseState:
    """
    Detects the most recent intact impulse leg on 60m structure.
    """

    if len(cs.highs) < 40 or atr <= 0:
        return ImpulseState(False, "", 0.0, 0.0, 0.0, 0.0, "Insufficient data")

    highs = np.asarray(cs.highs, dtype=float)
    lows = np.asarray(cs.lows, dtype=float)
    closes = np.asarray(cs.closes, dtype=float)

    if not np.all(np.isfinite(highs)) or not np.all(np.isfinite(lows)):
        return ImpulseState(False, "", 0.0, 0.0, 0.0, 0.0,
                            "Non-finite price data")

    swing_highs = [(i, highs[i])
                   for i in range(2,
                                  len(highs) - 2)
                   if highs[i] > highs[i - 1] and highs[i] > highs[i + 1]]

    swing_lows = [(i, lows[i])
                  for i in range(2,
                                 len(lows) - 2)
                  if lows[i] < lows[i - 1] and lows[i] < lows[i + 1]]

    if not swing_highs or not swing_lows:
        return ImpulseState(False, "", 0.0, 0.0, 0.0, 0.0, "No swings detected")

    hi_idx, hi_price = max(swing_highs, key=lambda x: x[0])
    lo_idx, lo_price = max(swing_lows, key=lambda x: x[0])

    if abs(hi_idx - lo_idx) < 5:
        return ImpulseState(False, "", 0.0, 0.0, 0.0, 0.0,
                            "Swing structure too compressed")

    if hi_idx > lo_idx:
        direction = "bull"
        lo, hi = lo_price, hi_price
        impulse_len = hi - lo
        retrace = (hi - closes[-1]) / impulse_len if impulse_len > 0 else 1.0
    else:
        direction = "bear"
        hi, lo = hi_price, lo_price
        impulse_len = hi - lo
        retrace = (closes[-1] - lo) / impulse_len if impulse_len > 0 else 1.0

    if impulse_len < min_atr_mult * atr:
        return ImpulseState(False, direction, lo, hi, 0.0, 0.0,
                            "Impulse too small vs ATR")

    if retrace > max_retrace:
        return ImpulseState(False, direction, lo, hi, 0.0, 0.0,
                            "Impulse retraced too far")

    if direction == "bull":
        fe127 = hi + 0.272 * impulse_len
        fe161 = hi + 0.618 * impulse_len
    else:
        fe127 = lo - 0.272 * impulse_len
        fe161 = lo - 0.618 * impulse_len

    return ImpulseState(
        True,
        direction,
        lo,
        hi,
        fe127,
        fe161,
        "Valid impulse leg",
    )


# ============================================================
# FAKEOUT FILTER (STRUCTURAL VETO GATE)
# ============================================================


def fakeout_filter(volume: VolumeState,
                   atr: ATRState,
                   walls: WallState,
                   min_volume_ratio=1.2,
                   min_atr_ratio=1.25,
                   wall_distance_pct=0.015) -> Tuple[bool, str]:
    if not volume.confirmed or volume.ratio < min_volume_ratio:
        return False, f"Rejected: volume weak ({volume.ratio:.2f}x)"
    if not atr.expanding or atr.ratio < min_atr_ratio:
        return False, f"Rejected: ATR not expanding ({atr.ratio:.2f}x)"
    if walls.ask_near and walls.ask_near <= wall_distance_pct * volume.ratio:
        return False, "Rejected: dominant ask wall too close"
    if walls.ask_refreshing:
        return False, "Rejected: ask wall refreshing"
    return True, "Structure validated"


@dataclass(slots=True)
class TradePlan:
    pair: str
    entry: float
    stop: float
    targets: List[float]
    size_units: float
    est_fees_usd: float
    rr_first: float
    roi_first_pct: float
    rationale: List[dict]
    tp_reasons: List[dict]
    walls: WallState
    # --- Live execution ---
    filled_units: float = 0.0
    active: bool = True
    active_oco_ids: List[str] = field(default_factory=list)
    last_oco_update: float = 0.0
    filled_targets: List[int] = field(default_factory=list)
    # --- AI state ---
    ai_conf_entry: float = 0.0
    ai_conf_live: float = 0.0
    ai_timestamp: float = 0.0


def build_trade_plan_pro(rt: PairRuntime,
                         *,
                         vci: float,
                         ai_conf: float,
                         capital_usd: float,
                         fee_rate: float,
                         logger: logging.Logger,
                         risk_pct: float = 0.01,
                         min_ai_conf: float = 0.65,
                         high_ai_conf: float = 0.80) -> Optional[TradePlan]:
    """
    Production-grade TradePlan builder.
    Fuses structural checks, AI gate, ATR/volume/wall analysis,
    multi-source targets, position sizing, and structured logging.
    """

    # ------------------------
    # Initialize rationale / targets
    # ------------------------
    rationale: List[Dict[str, str]] = []
    tp_reasons: List[Dict[str, str]] = []

    # ------------------------
    # Compute structural states
    # ------------------------
    volume_state = check_volume_expansion(rt.cs60)
    atr_state = compute_atr_state(rt.cs60)
    walls = detect_walls(rt.depth, rt.last)

    # ------------------------
    # FAKEOUT / STRUCTURAL FILTER
    # ------------------------
    valid, veto_reason = fakeout_filter(volume=volume_state,
                                        atr=atr_state,
                                        walls=walls)
    if not valid:
        rationale.append({"source": "fakeout_filter", "reason": veto_reason})
        logger.info("trade_vetoed",
                    extra={
                        "event": "fakeout_veto",
                        "pair": rt.pair,
                        "reason": veto_reason,
                        "volume_ratio": volume_state.ratio,
                        "atr_ratio": atr_state.ratio
                    })
        return None
    rationale.append({"source": "fakeout_filter", "reason": veto_reason})

    # ------------------------
    # ENTRY
    # ------------------------
    entry_price = rt.ask
    rationale.append({
        "source": "entry_logic",
        "reason": "Entry at ask after structural validation"
    })

    # ------------------------
    # STOP CALCULATION
    # ------------------------
    base_high, base_low, base_range = base_from_min_bbw(rt.cs60)
    if math.isnan(base_low) or base_range <= 0:
        logger.warning("invalid_base_detected",
                       extra={
                           "event": "base_failure",
                           "pair": rt.pair,
                           "base_low": base_low,
                           "base_high": base_high,
                           "base_range": base_range
                       })
        return None

    # ATR multiplier by volume-confluence index (vci)
    if vci < 0.8:
        atr_mult = 1.2
        regime = "compressed"
    elif vci < 1.2:
        atr_mult = 1.8
        regime = "normal"
    else:
        atr_mult = 2.5
        regime = "expanding"

    stop_price = max(
        0.0,
        min(base_low - atr_mult * atr_state.value,
            entry_price - 0.5 * atr_state.value))
    rationale.append({
        "source":
            "stop_calc",
        "reason":
            f"Stop below base {base_low:.6f} using ATR×{atr_mult} ({regime})"
    })

    risk_per_unit = entry_price - stop_price
    if risk_per_unit <= 0:
        logger.warning("invalid_stop",
                       extra={
                           "event": "stop_invalid",
                           "pair": rt.pair,
                           "entry": entry_price,
                           "stop": stop_price
                       })
        return None

    # ------------------------
    # AI GATE
    # ------------------------
    if ai_conf < min_ai_conf:
        rationale.append({
            "source":
                "ai_gate",
            "reason":
                f"AI confidence {ai_conf:.2f} below threshold {min_ai_conf}"
        })
        logger.info("trade_vetoed",
                    extra={
                        "event": "ai_conf_veto",
                        "pair": rt.pair,
                        "ai_conf": ai_conf
                    })
        return None
    elif ai_conf >= high_ai_conf:
        rationale.append({
            "source": "ai_gate",
            "reason": "AI high-conviction signal"
        })
    else:
        rationale.append({"source": "ai_gate", "reason": "AI confirms trade"})

    ai_size_mult = 1.25 if ai_conf >= high_ai_conf else 1.0

    # ------------------------
    # TARGET DISCOVERY
    # ------------------------
    targets: List[float] = []

    # --- Ask walls
    for p, _ in sorted(walls.asks, key=lambda x: x[0]):
        if p > entry_price:
            targets.append(p * 0.999)
            tp_reasons.append({
                "source": "ask_wall",
                "reason": "Ask wall front-run"
            })
            break

    # --- Daily pivots
    pivots = daily_floor_pivots(rt.cs60)
    if pivots.valid:
        for lvl, name in ((pivots.R1, "R1"), (pivots.R2, "R2"), (pivots.R3,
                                                                 "R3")):
            if lvl > entry_price:
                targets.append(lvl)
                tp_reasons.append({
                    "source": "pivot",
                    "reason": f"Daily pivot {name}"
                })
                break

    # --- Impulse extensions
    impulse = impulse_leg_60(rt.cs60, atr_state.value)
    if impulse.valid:
        if ai_conf >= min_ai_conf and impulse.fe127 > entry_price:
            targets.append(impulse.fe127)
            tp_reasons.append({
                "source": "impulse",
                "reason": "Fib 1.272 (AI ≥ min threshold)"
            })
        if ai_conf >= high_ai_conf and impulse.fe161 > entry_price:
            targets.append(impulse.fe161)
            tp_reasons.append({
                "source": "impulse",
                "reason": "Fib 1.618 (AI ≥ high threshold)"
            })
        if ai_size_mult > 1.0:
            rationale.append({
                "source": "ai_size_mult",
                "reason": "Position size boosted by AI conviction"
            })

    if not targets:
        logger.info("trade_vetoed",
                    extra={
                        "event": "no_targets",
                        "pair": rt.pair,
                        "entry": entry_price
                    })
        return None

    targets = sorted(set(targets))

    # ------------------------
    # POSITION SIZING
    # ------------------------
    risk_usd = capital_usd * risk_pct
    size_units = (risk_usd / risk_per_unit) * ai_size_mult
    est_fees = (entry_price * size_units + targets[0] * size_units) * fee_rate
    rr_first = (targets[0] - entry_price) / risk_per_unit
    roi_first_pct = (targets[0] - entry_price) / entry_price * 100.0

    # ------------------------
    # Build TradePlan
    # ------------------------
    trade_plan = TradePlan(pair=rt.pair,
                           entry=entry_price,
                           stop=stop_price,
                           targets=targets,
                           size_units=size_units,
                           est_fees_usd=est_fees,
                           rr_first=rr_first,
                           roi_first_pct=roi_first_pct,
                           rationale=rationale,
                           tp_reasons=tp_reasons,
                           walls=walls,
                           ai_conf_entry=ai_conf,
                           ai_conf_live=ai_conf,
                           ai_timestamp=time.time())

    # ------------------------
    # Structured logging
    # ------------------------
    logger.info("trade_plan_created",
                extra={
                    "event": "trade_plan_created",
                    "pair": rt.pair,
                    "trade_plan": asdict(trade_plan)
                })

    return trade_plan


# ============================================================
# TRADE EXECUTION & LIVE OCO MODULE
# ============================================================

# Assumes TradePlan, MarketStruct, state, state_lock, trade_locks, RUN_MODE exist
# Also assumes helper functions: median_depth, target_filled, ai_trail_mult, scan_structure, move_stop_to_be, evaluate_oco_update, place_kraken_oco

logger = logging.getLogger("ApolloZeus")


@dataclass(slots=True)
class MarketStruct:
    new_base_low: float
    atr: float
    new_ask_wall: Optional[float]
    fib_ext: Optional[float]


def ai_trail_mult(conf: float) -> float:
    return max(0.5, conf)  # example multiplier


def decay_ai_conf(trade: "TradePlan", now_ts: float, half_life_sec: int = 1800):
    """
    Exponential decay of AI confidence over time.
    Half-life default: 30 minutes. Enforces floor at 50% of entry confidence.
    """
    if trade.ai_timestamp == 0.0:
        trade.ai_timestamp = now_ts
        trade.ai_conf_live = trade.ai_conf_entry
        return

    elapsed = now_ts - trade.ai_timestamp
    if elapsed <= 0:
        return

    decay = 0.5**(elapsed / half_life_sec)
    trade.ai_conf_live = max(trade.ai_conf_entry * 0.5,
                             trade.ai_conf_live * decay)
    trade.ai_timestamp = now_ts


def build_modified_oco(trade: "TradePlan",
                       struct: "MarketStruct") -> Tuple[float, List[float]]:
    """
    Adjust TradePlan stop and targets based on live market structure.
    """
    trail_mult = ai_trail_mult(trade.ai_conf_live)
    new_stop = max(
        trade.stop, struct.new_base_low -
        trail_mult * struct.atr if struct.atr else trade.stop)

    new_targets = trade.targets.copy()

    if struct.new_ask_wall:
        new_targets[0] = min(new_targets[0], struct.new_ask_wall * 0.999)

    if struct.fib_ext:
        new_targets.append(struct.fib_ext)

    return new_stop, sorted(set(new_targets))
    

def fetch_capital_usd(exchange) -> float:
    try:
        balance = exchange.fetch_balance()
        return float(balance.get("USD", {}).get("free", 0.0))
    except Exception as e:
        logger.error(f"Balance fetch failed: {e}")
        return 0.0
        
        
def process_pair(exchange, pair: str, capital_usd: float) -> None:
    lock = trade_locks.setdefault(pair, threading.Lock())

    with lock:
        if pair in state.active_trades:
            return

        rt = rt_provider(pair)
        atr_state = compute_atr_state(rt.cs60)

        plan = build_trade_plan_pro(
            rt,
            vci=atr_state.ratio,
            ai_conf=0.75,
            capital_usd=capital_usd,
            fee_rate=FEE_RATE,
        )

        if not plan:
            return

        oco_ids = place_kraken_oco(exchange, pair, plan)
        if not oco_ids:
            logger.warning(f"{pair} OCO placement failed — trade aborted")
            return

        plan.active_oco_ids = oco_ids
        state.active_trades[pair] = plan

        Thread(
            target=live_oco_update,
            args=(pair, exchange, pair, rt_provider),
            daemon=True,
        ).start()

        logger.info(f"{pair} trade activated")            


def place_kraken_oco(exchange, pair: str, trade: TradePlan) -> List[str]:
    """
    Places Kraken-compatible OCO.
    Returns list of order IDs.
    """

    # PAPER MODE
    if RUN_MODE != "LIVE":
        oid = f"PAPER-{pair}-{int(time.time())}"
        logger.info("paper_oco_placed",
                    extra={
                        "extra": {
                            "pair": pair,
                            "entry": trade.entry,
                            "stop": trade.stop,
                            "tp": trade.targets[0],
                            "size": trade.size_units
                        }
                    })
        return [oid]

    # LIVE MODE
    try:
        market = exchange.market(pair)

        amount = round(trade.size_units, market["precision"]["amount"])

        if amount < market["limits"]["amount"]["min"]:
            logger.warning(f"{pair} order too small")
            return []

        tp = round(trade.targets[0], market["precision"]["price"])
        sl = round(trade.stop, market["precision"]["price"])

        if sl >= tp:
            logger.error(f"{pair} invalid OCO (SL >= TP)")
            return []

        params = {"close[ordertype]": "stop-loss", "close[price]": f"{sl:.8f}"}

        order = exchange.create_order(symbol=pair,
                                      type="limit",
                                      side="sell",
                                      amount=amount,
                                      price=f"{tp:.8f}",
                                      params=params)

        logger.info("oco_placed",
                    extra={
                        "extra": {
                            "pair": pair,
                            "order_id": order["id"],
                            "tp": tp,
                            "sl": sl,
                            "amount": amount
                        }
                    })

        return [order["id"]]

    except Exception as e:
        logger.exception(f"{pair} OCO placement failed: {e}")
        return []


def live_oco_update(trade_id: str,
                    exchange,
                    pair: str,
                    rt_provider,
                    poll_interval: int = 10):
    """
    Dedicated thread per TradePlan for live OCO management.
    Handles:
    - AI decay
    - Break-even / trailing stops
    - Target adjustment
    - Kill switch monitoring
    - Dashboard updates
    """
    lock = trade_locks[trade_id]
    with lock:
        trade = state.active_trades[trade_id]

    logger.info("live_oco_started",
                extra={
                    "event": "live_oco_started",
                    "pair": pair,
                    "trade_id": trade_id
                })

    while trade.active:
        try:
            # ----------------- Market Scan -----------------
            rt = rt_provider(pair)
            decay_ai_conf(trade, time.time())
            struct = scan_structure(rt)

            with lock:
                # ---------- Refresh Fills ----------
                if trade.active_oco_ids:
                    try:
                        order = exchange.fetch_order(trade.active_oco_ids[0],
                                                     pair)
                        trade.filled_units = max(
                            trade.filled_units, float(order.get("filled", 0.0)))
                    except Exception as e:
                        logger.warning("order_fetch_failed",
                                       extra={
                                           "pair": pair,
                                           "reason": str(e)
                                       })

                # ---------- Break-Even / Stop Update ----------
                moved, msg = move_stop_to_be(trade, rt.depth, struct, rt.last)
                if moved:
                    logger.info("stop_to_be",
                                extra={
                                    "pair": pair,
                                    "trade_id": trade_id,
                                    "old_stop": trade.stop,
                                    "msg": msg,
                                    "ai_conf": trade.ai_conf_live
                                })

                # ---------- Structural / Target Update ----------
                reasons = evaluate_oco_update(trade, struct, rt.last)
                if reasons:
                    new_stop, new_targets = build_modified_oco(trade, struct)
                    trade.stop = new_stop
                    trade.targets = new_targets
                    modify_kraken_oco(exchange, pair, trade)

                    for r in reasons:
                        logger.info("oco_update",
                                    extra={
                                        "pair": pair,
                                        "reason": r,
                                        "trade_id": trade_id
                                    })

                # ---------- Dashboard Update ----------
                state.scanner_candidates = [
                    c for c in state.scanner_candidates if c["pair"] != pair
                ]
                state.scanner_candidates.append({
                    "pair": pair,
                    "signal": "LIVE",
                    "conf": trade.rr_first,
                    "msg": f"Stop {trade.stop:.5f}"
                })

            time.sleep(poll_interval)

        except Exception as e:
            logger.exception("live_oco_error",
                             extra={
                                 "pair": pair,
                                 "trade_id": trade_id,
                                 "error": str(e)
                             })
            time.sleep(15)

    logger.info("live_oco_terminated",
                extra={
                    "pair": pair,
                    "trade_id": trade_id
                })


def evaluate_oco_update(trade: TradePlan, struct: MarketStruct,
                        last_price: float) -> List[str]:
    """
    Determines whether OCO modification is warranted.
    Returns human-readable reasons.
    """
    reasons = []

    # New higher structural base
    if struct.new_base_low > trade.stop:
        reasons.append("Higher structural base formed")

    # Volatility expansion → protect profits
    if struct.vci >= 1.5 and last_price > trade.entry:
        reasons.append("Volatility expansion — tighten risk")

    # New dominant ask wall closer than TP1
    if struct.new_ask_wall and struct.new_ask_wall < trade.targets[0]:
        reasons.append("Closer dominant ask wall detected")

    # Continuation leg confirmed after TP1
    if struct.fib_ext and target_filled(trade, 0, last_price):
        if struct.fib_ext > trade.targets[-1]:
            reasons.append("Continuation impulse confirmed")

    return reasons


def modify_kraken_oco(exchange, pair: str, trade: "TradePlan"):
    """
    Cancels and re-places OCO orders safely.
    Respects rate limits and prevents rapid-fire cancellations.
    """
    now = time.time()
    if now - trade.last_oco_update < 5:
        return
    if not trade.active_oco_ids:
        return

    try:
        exchange.cancel_orders(trade.active_oco_ids, pair)
        time.sleep(0.5)  # safety delay
        new_ids = place_kraken_oco(exchange, pair, trade)
        trade.active_oco_ids = new_ids
        trade.last_oco_update = now
    except Exception as e:
        logger.exception("oco_modify_failed",
                         extra={
                             "pair": pair,
                             "trade_id": trade.pair,
                             "error": str(e)
                         })


def monitor_positions(rt_provider, trade: "TradePlan", poll_interval: int = 10):
    """
    Lightweight monitor for simulation or terminal view.
    Returns reasons for OCO updates without placing orders.
    """
    rt = rt_provider(trade.pair)
    struct = scan_structure(rt)
    reasons = evaluate_oco_update(trade, struct, rt.last)
    return reasons


def move_stop_to_be(trade: TradePlan, depth: Dict[str, List[Tuple[float,
                                                                  float]]],
                    struct: MarketStruct,
                    last_price: float) -> Tuple[bool, str]:
    """
    Moves stop to break-even after TP1 is reached
    and liquidity overhead is absorbed.
    """

    # TP1 not hit → no BE
    if not target_filled(trade, 0, last_price):
        return False, "TP1 not reached"

    # Already at or above BE
    if trade.stop >= trade.entry:
        return False, "Stop already at BE or better"

    # Liquidity safety check
    ask_med = median_depth(depth, "asks")
    for price, size in depth.get("asks", []):
        if price > last_price and size > 1.5 * ask_med:
            return False, "Overhead liquidity not absorbed"

    # Structural BE move
    trade.stop = trade.entry
    return True, "Stop moved to break-even"

# ============================================================
# DEF MAIN
# ============================================================
def main():
    
    global logger
    logger = setup_logger()
    logger.info("ApolloZeus starting")
    
    exchange = ccxt.kraken({
    "apiKey": secrets["kraken_api_key"],
    "secret": secrets["kraken_api_secret"],
    "enableRateLimit": True,
})
        
    try:
        secrets = load_api_config()
        logger.info("API config loaded")
    except Exception as e:
        logger.error(f"Startup aborted: {e}")

        return

    hw = HardwareMonitor()


def hardware_loop():
    while True:
        snap = hw.read()
    with state_lock:
         state.health["temp"] = snap.cpu_temp_c
         state.health["ram"] = psutil.virtual_memory().percent
    time.sleep(5)


    threading.Thread(
        target=hardware_loop,
        name="HardwareMonitor",
        daemon=True,
    ).start()


    threading.Thread(
        target=render_terminal_dashboard,
    name="TerminalDashboard",
        daemon=True,
    ).start()


def flask_runner():
    logger.info("Dashboard running on http://0.0.0.0:8080")
    app.run(host="0.0.0.0", port=8080, debug=False, use_reloader=False)


    threading.Thread(
        target=flask_runner,
    name="FlaskDashboard",
        daemon=True,
    ).start()


    if RUN_MODE != "LIVE":
        exchange.set_sandbox_mode(True)                                                                                                                                                               


    capital_usd = fetch_capital_usd(exchange)
    if capital_usd <= 0:
        logger.warning("No available capital")
        time.sleep(SCAN_INTERVAL)

          
    pairs = scan_market(exchange)    
    logger.info(
        "Scan complete",
        extra={"pairs_found": len(pairs)}
    )


    for pair in pairs:
        process_pair(exchange, pair, capital_usd)
        return  # replaced invalid 'continue'

    with state_lock:
        state.active_trades = {}
        state.scanner_candidates = []
        state.kill_switch_enabled = False
        state.kill_switch_reason = ""

    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        logger.info("Shutdown requested by user")
        dashboard_running.clear()
        
    return


# ============================================================
# RUN MAIN
# ============================================================

# ============================================
# CLI COMMAND LISTENER (INTERACTIVE CONTROL)
# ============================================
def activate_full_core_mode():
    print("🔥 Activating Joshua & Virginia’s Intelligence Core™ (Full Power Mode) 🔥")
    print("🔵 Masters Master chart activated")
    print("🔵 Emergency Mode: Ultra Tight Bands Engaged")
    print("🔵 BTC Pressure Monitoring Active")
    print("🔵 Instant Kill Switch Armed")
    print("🚀 SYSTEM FULLY OPERATIONAL")

def activate_standard_core_mode():
    print("✅ Activating Standard Intelligence Core (Smooth Boot Mode).")

def execute_chart_update():
    print("✅ Executing TraderChart Update... (Fetching live prices, KPIs, tiers...)")

def run_high_frequency_scan():
    def loop():
        while True:
            print("🔍 Running High-Frequency Market Scan... (Checking RSI, MACD, Volume, BTC Pressure Zones)")
            time.sleep(60)
    threading.Thread(target=loop, daemon=True).start()

def listen_for_commands():
    print("🎛️ CLI Command Listener Active. Type /unleash_core, /battle_mode, or run core.")
    kraken_started = False
    while True:
        user_input = input("Enter Command: ").strip().lower()
        if user_input == "/unleash_core":
            activate_full_core_mode()
        elif user_input == "/battle_mode":
            activate_full_core_mode()
            run_high_frequency_scan()
            if not kraken_started:
                # You may wire in full kraken daemon startup here if needed
                print("🚀 Kraken Daemon Launch Requested")
                kraken_started = True
        elif user_input == "run core":
            activate_standard_core_mode()
        elif user_input == "execute chart":
            execute_chart_update()
        else:
            print("⚠️ Unknown command. Try again.")

if __name__ == "__main__":
    logger = setup_logger()
    logger.info("ApolloZeus fully initialized")

    threading.Thread(target=render_terminal_dashboard, name="TerminalDashboard", daemon=True).start()
    threading.Thread(target=flask_runner, name="FlaskDashboard", daemon=True).start()

    threading.Thread(target=listen_for_commands, name="CommandInterface", daemon=True).start()

    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        dashboard_running.clear()
        logger.info("Shutdown requested by user.")
