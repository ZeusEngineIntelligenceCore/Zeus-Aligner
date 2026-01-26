from __future__ import annotations

import subprocess

# Set environment defaults (moved from class body)
import os
os.environ["ZEUS_RUN_MODE"] = "PAPER"
os.environ["ZEUS_TRADE_ENABLED"] = "true"

import json
import logging2026-01-25T04:02:23.243Z | INFO | root | === ZEUS PHOENIX ULTRA MODE STARTING ===
2026-01-25T04:04:23.232Z | INFO | root | === ZEUS PHOENIX ULTRA MODE STARTING ===
Traceback (most recent call last):
  File "/private/var/mobile/Containers/Shared/AppGroup/7455CF99-5EB2-42E7-B908-131BECE629E8/Pythonista3/Documents/Zeus_Clean_Copy/categories/zeus_ultra_category1.py", line 1858, in <module>
    phoenix = ZeusPhoenixLayer(zeus_home=Path.cwd())
  File "/private/var/mobile/Containers/Shared/AppGroup/7455CF99-5EB2-42E7-B908-131BECE629E8/Pythonista3/Documents/Zeus_Clean_Copy/categories/zeus_ultra_category1.py", line 1715, in __init__
    self._load_initial_mock_content()
AttributeError: 'ZeusPhoenixLayer' object has no attribute '_load_initial_mock_content'
import os
import sys
import time
import asyncio
import math
import threading
import socket
import traceback
import uuid
from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import psutil
import pandas as pd
try:
    import pandas_ta as ta  # type: ignore
except Exception:  # pragma: no cover
    ta = None  # pandas_ta not installed; use internal indicator helpers


def _validate_ohlcv(ohlcv: Any) -> None:
    """Validate ccxt OHLCV payload: list[list|tuple] of length >= 6 with numeric entries."""
    if not isinstance(ohlcv, list):
        raise DataValidationError(f"ohlcv must be list, got {type(ohlcv).__name__}")
    if len(ohlcv) == 0:
        return
    row0 = ohlcv[-1]
    if not isinstance(row0, (list, tuple)) or len(row0) < 6:
        raise DataValidationError("ohlcv row must be list/tuple of len>=6")
    # validate last row numeric coercion
    _ = int(row0[0])
    for i in range(1, 6):
        _safe_float(row0[i])

def _rsi(series: pd.Series, length: int = 14) -> pd.Series:
    delta = series.diff()
    gain = delta.where(delta > 0, 0.0)
    loss = (-delta).where(delta < 0, 0.0)
    avg_gain = gain.ewm(alpha=1/length, adjust=False).mean()
    avg_loss = loss.ewm(alpha=1/length, adjust=False).mean()
    rs = avg_gain / avg_loss.replace(0, float('nan'))
    rsi = 100 - (100 / (1 + rs))
    return rsi

def _macd(series: pd.Series, fast: int = 12, slow: int = 26, signal: int = 9) -> pd.DataFrame:
    ema_fast = series.ewm(span=fast, adjust=False).mean()
    ema_slow = series.ewm(span=slow, adjust=False).mean()
    macd_line = ema_fast - ema_slow
    signal_line = macd_line.ewm(span=signal, adjust=False).mean()
    hist = macd_line - signal_line
    return pd.DataFrame({"MACD": macd_line, "SIGNAL": signal_line, "HIST": hist})

def _bbands(series: pd.Series, length: int = 20, std: float = 2.0) -> pd.DataFrame:
    ma = series.rolling(length).mean()
    sd = series.rolling(length).std(ddof=0)
    upper = ma + std * sd
    lower = ma - std * sd
    return pd.DataFrame({"LOWER": lower, "MID": ma, "UPPER": upper})
try:
    import ccxt  # type: ignore
except Exception as _e:  # pragma: no cover
    ccxt = None  # type: ignore
from flask import Flask, Response, jsonify, render_template_string, request


# ============================================================
# UTILITIES
# ============================================================

class ConfigError(ValueError):
    """Raised for invalid configuration/environment values."""

class DataValidationError(ValueError):
    """Raised when incoming/exchange data is missing fields or has invalid types."""

def env_str(name: str, default: Optional[str] = None) -> str:
    v = os.getenv(name)
    if v is None:
        if default is None:
            raise ConfigError(f"Missing environment variable: {name}")
        return default
    return str(v)

def env_int(name: str, default: int) -> int:
    v = os.getenv(name)
    if v is None or v == "":
        return int(default)
    try:
        return int(str(v).strip())
    except Exception as e:
        raise ConfigError(f"Invalid int for {name}: {v!r}") from e

def env_float(name: str, default: float) -> float:
    v = os.getenv(name)
    if v is None or v == "":
        return float(default)
    try:
        return float(str(v).strip())
    except Exception as e:
        raise ConfigError(f"Invalid float for {name}: {v!r}") from e

def env_bool(name: str, default: bool) -> bool:
    v = os.getenv(name)
    if v is None or v == "":
        return bool(default)
    s = str(v).strip().lower()
    if s in ("1", "true", "yes", "y", "on"):
        return True
    if s in ("0", "false", "no", "n", "off"):
        return False
    raise ConfigError(f"Invalid bool for {name}: {v!r}")

def parse_log_level(name: str) -> int:
    s = (os.getenv(name, "INFO") or "INFO").strip().upper()
    mapping = {
        "CRITICAL": logging.CRITICAL,
        "ERROR": logging.ERROR,
        "WARNING": logging.WARNING,
        "WARN": logging.WARNING,
        "INFO": logging.INFO,
        "DEBUG": logging.DEBUG,
        "NOTSET": logging.NOTSET,
    }
    if s not in mapping:
        raise ConfigError(f"Invalid {name}: {s!r}. Use DEBUG/INFO/WARNING/ERROR/CRITICAL.")
    return mapping[s]

def _safe_float(x: Any) -> float:
    try:
        f = float(x)
        if not math.isfinite(f):
            raise ValueError("non-finite")
        return f
    except Exception as e:
        raise DataValidationError(f"Expected finite float, got {x!r}") from e
# ============================================================
# VERSION
# ============================================================
APP_NAME = "ApolloZeus"
APP_VERSION = "v7.1-prod"

# ============================================================
# CONFIG (Hard dev vs prod separation)
# ============================================================

@dataclass(frozen=True)
class Config:
    env: str  # "dev" | "prod"
    run_mode: str  # "LIVE" | "PAPER" | "SANDBOX"
    exchange_id: str  # "kraken"
    secrets_path: Path

    bind_host: str
    bind_port: int

    log_path: Path
    scan_interval_sec: int
    terminal_refresh_sec: int

    # Runtime policy
    max_candidates: int
    universe_quote: str  # e.g. "USD"
    min_quote_volume: float  # filter illiquid pairs

    # Execution / Live trading controls (execution layer)
    trade_enabled: bool
    trade_conf_threshold: float
    trade_order_notional: float  # quote currency notional per entry order
    trade_order_type: str  # "market" | "limit"
    trade_limit_offset_bps: float  # only for limit orders; +bps away from mark in adverse direction
    trade_allow_symbols: str  # comma-separated allowlist; empty=all

    # Hard risk limits (quote currency unless stated)
    max_order_notional: float
    max_position_notional: float
    max_daily_loss: float
    max_orders_per_minute: int
    per_symbol_min_interval_sec: float

    # Safety

    allow_insecure_dev_server: bool  # only in dev

    def validate(self) -> None:
        if self.env not in ("dev", "prod"):
            raise ValueError("ZEUS_ENV must be dev or prod")
        if self.run_mode not in ("LIVE", "PAPER", "SANDBOX"):
            raise ValueError("ZEUS_RUN_MODE must be LIVE, PAPER, or SANDBOX")
        if self.bind_port <= 0 or self.bind_port > 65535:
            raise ValueError("Invalid bind port")
        if self.scan_interval_sec < 5:
            raise ValueError("scan_interval_sec too low; must be >= 5")
        if self.terminal_refresh_sec < 1:
            raise ValueError("terminal_refresh_sec too low; must be >= 1")
        if self.max_candidates < 1:
            raise ValueError("max_candidates must be >= 1")
        if self.min_quote_volume < 0:
            raise ValueError("min_quote_volume must be >= 0")
        if self.env == "prod" and self.allow_insecure_dev_server:
            raise ValueError("In prod, allow_insecure_dev_server must be false")


def _env(name: str, default: Optional[str] = None) -> str:
    v = os.getenv(name, default)
    if v is None:
        raise RuntimeError(f"Missing required env var: {name}")
    return v


def load_config() -> Config:
    env = os.getenv("ZEUS_ENV", "dev").strip().lower()
    run_mode = os.getenv("ZEUS_RUN_MODE", "PAPER").strip().upper()
    exchange_id = os.getenv("ZEUS_EXCHANGE", "kraken").strip().lower()

    secrets_path = Path(os.getenv("ZEUS_SECRETS", "/opt/zeus/config/secrets.json"))
    bind_host = os.getenv("ZEUS_BIND_HOST", "0.0.0.0")
    bind_port = int(os.getenv("ZEUS_BIND_PORT", "8080"))

    log_path = Path(os.getenv("ZEUS_LOG_PATH", "/opt/zeus/logs/apollo_zeus.log"))
    scan_interval_sec = int(os.getenv("ZEUS_SCAN_INTERVAL_SEC", "30"))
    terminal_refresh_sec = int(os.getenv("ZEUS_TERMINAL_REFRESH_SEC", "5"))

    max_candidates = int(os.getenv("ZEUS_MAX_CANDIDATES", "30"))
    universe_quote = os.getenv("ZEUS_UNIVERSE_QUOTE", "USD").strip().upper()
    min_quote_volume = float(os.getenv("ZEUS_MIN_QUOTE_VOLUME", "500000"))  # 500k default

    # Execution defaults: disabled in LIVE unless explicitly enabled.
    trade_enabled = os.getenv("ZEUS_TRADE_ENABLED", "false" if run_mode == "LIVE" else "true").lower() == "true"
    trade_conf_threshold = float(os.getenv("ZEUS_TRADE_CONF_THRESHOLD", "0.55"))
    trade_order_notional = float(os.getenv("ZEUS_TRADE_ORDER_NOTIONAL", "100"))  # $100 default
    trade_order_type = os.getenv("ZEUS_TRADE_ORDER_TYPE", "market").strip().lower()
    trade_limit_offset_bps = float(os.getenv("ZEUS_TRADE_LIMIT_OFFSET_BPS", "5"))  # 5 bps
    trade_allow_symbols = os.getenv("ZEUS_TRADE_ALLOW_SYMBOLS", "").strip()

    max_order_notional = float(os.getenv("ZEUS_MAX_ORDER_NOTIONAL", str(trade_order_notional)))
    max_position_notional = float(os.getenv("ZEUS_MAX_POSITION_NOTIONAL", str(trade_order_notional * 2)))
    max_daily_loss = float(os.getenv("ZEUS_MAX_DAILY_LOSS", "25"))
    max_orders_per_minute = int(os.getenv("ZEUS_MAX_ORDERS_PER_MIN", "12"))
    per_symbol_min_interval_sec = float(os.getenv("ZEUS_PER_SYMBOL_MIN_INTERVAL_SEC", "2.0"))

    allow_insecure_dev_server = os.getenv("ZEUS_ALLOW_DEV_SERVER", "true" if env == "dev" else "false").lower() == "true"

    cfg = Config(
        env=env,
        run_mode=run_mode,
        exchange_id=exchange_id,
        secrets_path=secrets_path,
        bind_host=bind_host,
        bind_port=bind_port,
        log_path=log_path,
        scan_interval_sec=scan_interval_sec,
        terminal_refresh_sec=terminal_refresh_sec,
        max_candidates=max_candidates,
        universe_quote=universe_quote,
        min_quote_volume=min_quote_volume,
        trade_enabled=trade_enabled,
        trade_conf_threshold=trade_conf_threshold,
        trade_order_notional=trade_order_notional,
        trade_order_type=trade_order_type,
        trade_limit_offset_bps=trade_limit_offset_bps,
        trade_allow_symbols=trade_allow_symbols,
        max_order_notional=max_order_notional,
        max_position_notional=max_position_notional,
        max_daily_loss=max_daily_loss,
        max_orders_per_minute=max_orders_per_minute,
        per_symbol_min_interval_sec=per_symbol_min_interval_sec,
        allow_insecure_dev_server=allow_insecure_dev_server,
    )
    cfg.validate()
    return cfg


# ============================================================
# LOGGING (JSON)
# ============================================================

class JSONFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        ts = datetime.now(timezone.utc).isoformat(timespec="milliseconds")
        payload: Dict[str, Any] = {
            "ts": ts,
            "level": record.levelname,
            "logger": record.name,
            "thread": record.threadName,
            "module": record.module,
            "msg": record.getMessage(),
        }
        # structured extras
        extra = getattr(record, "extra", None)
        if isinstance(extra, dict):
            payload.update(extra)
        return json.dumps(payload, separators=(",", ":"), ensure_ascii=False)


def setup_logger(cfg: Config) -> logging.Logger:
    logger = logging.getLogger(APP_NAME)
    logger.setLevel(parse_log_level('ZEUS_LOG_LEVEL'))
    logger.propagate = False

    if logger.handlers:
        return logger

    cfg.log_path.parent.mkdir(parents=True, exist_ok=True)

    formatter = JSONFormatter()

    fh = logging.handlers.RotatingFileHandler(
        str(cfg.log_path),
        maxBytes=10 * 1024 * 1024,
        backupCount=5,
        encoding="utf-8",
    )
    fh.setFormatter(formatter)

    sh = logging.StreamHandler(sys.stdout)
    sh.setFormatter(formatter)

    logger.addHandler(fh)
    logger.addHandler(sh)
    return logger


# ============================================================
# BOT STATE (thread-safe snapshots)
# ============================================================

@dataclass
class KillSwitch:
    enabled: bool = False
    reason: str = ""
    ts: float = 0.0


@dataclass
class Health:
    cpu_temp_c: float = 0.0
    cpu_pct: float = 0.0
    ram_pct: float = 0.0
    load_1: float = 0.0
    disk_root_pct: float = 0.0
    net_sent_bps: float = 0.0
    net_recv_bps: float = 0.0
    last_hw_ts: float = 0.0


@dataclass
class Candidate:
    pair: str
    signal: str
    conf: float
    price: float
    note: str
    ts: float


@dataclass
class BotState:
    start_ts: float = field(default_factory=lambda: time.time())

    health: Health = field(default_factory=Health)
    kill: KillSwitch = field(default_factory=KillSwitch)

    # critical fix: ALWAYS exists
    scanner_candidates: List[Candidate] = field(default_factory=list)
    active_trades: Dict[str, Any] = field(default_factory=dict)  # execution layer can populate
    exec_snapshot: Dict[str, Any] = field(default_factory=dict)  # positions/orders/last ack

    # counters & timestamps
    scans_total: int = 0
    scan_failures_total: int = 0
    last_scan_ts: float = 0.0

    # bulletproof error surfacing (ring buffer)
    errors_total: int = 0
    last_errors: List[Dict[str, Any]] = field(default_factory=list)  # ring buffer
    _error_cap: int = 50

    def push_error(self, where: str, exc: BaseException) -> None:
        self.errors_total += 1
        item = {
            "ts": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "where": where,
            "type": exc.__class__.__name__,
            "msg": str(exc),
        }
        self.last_errors.append(item)
        if len(self.last_errors) > self._error_cap:
            self.last_errors = self.last_errors[-self._error_cap:]


STATE = BotState()
STATE_LOCK = threading.Lock()
STOP_EVENT = threading.Event()


def safe_snapshot() -> Dict[str, Any]:
    # NEVER throws
    try:
        with STATE_LOCK:
            s = STATE
            return {
                "uptime_sec": max(0.0, time.time() - s.start_ts),
                "health": asdict(s.health),
                "kill": asdict(s.kill),
                "scanner_candidates": [asdict(c) for c in s.scanner_candidates],
                "active_trades_count": len(s.active_trades),
                "scans_total": s.scans_total,
                "scan_failures_total": s.scan_failures_total,
                "last_scan_ts": s.last_scan_ts,
                "errors_total": s.errors_total,
                "last_errors": list(s.last_errors),
            }
    except Exception:
        # last resort: never crash dashboards
        return {
            "uptime_sec": 0.0,
            "health": asdict(Health()),
            "kill": asdict(KillSwitch(enabled=True, reason="snapshot_failure", ts=time.time())),
            "scanner_candidates": [],
            "active_trades_count": 0,
            "scans_total": 0,
            "scan_failures_total": 0,
            "last_scan_ts": 0.0,
            "errors_total": 1,
            "last_errors": [{"where": "safe_snapshot", "type": "Exception", "msg": "snapshot failed"}],
        }


# ============================================================
# HARDWARE MONITOR (real data)
# ============================================================


try:
    import psutil
except ImportError:
    psutil = None  # gracefully handle missing dependency

class HardwareMonitor:
    SAFE_TEMP = 50.0

    def __init__(self) -> None:
        self._last_net = psutil.net_io_counters() if psutil else None
        self._last_net_ts = time.time()

    def _read_cpu_temp(self) -> float:
        if not psutil:
            return self.SAFE_TEMP
        try:
            temps = psutil.sensors_temperatures()
            if not temps:
                return self.SAFE_TEMP
            vals = []
            for entries in temps.values():
                for t in entries:
                    if t.current is not None:
                        vals.append(float(t.current))
            return max(vals) if vals else self.SAFE_TEMP
        except Exception:
            return self.SAFE_TEMP

    def read(self) -> Health:
        now = time.time()
        cpu_temp = self._read_cpu_temp()
        cpu_pct = psutil.cpu_percent(interval=None) if psutil else 0.0
        ram_pct = psutil.virtual_memory().percent if psutil else 0.0
        load_1 = os.getloadavg()[0] if hasattr(os, "getloadavg") else 0.0
        disk_root_pct = psutil.disk_usage("/").percent if psutil else 0.0

        net = psutil.net_io_counters() if psutil else None
        net_sent_bps = net.bytes_sent - self._last_net.bytes_sent if psutil and self._last_net else 0
        net_recv_bps = net.bytes_recv - self._last_net.bytes_recv if psutil and self._last_net else 0

        self._last_net = net
        self._last_net_ts = now

        return Health(
            cpu_temp_c=cpu_temp,
            cpu_pct=cpu_pct,
            ram_pct=ram_pct,
            load_1=load_1,
            disk_root_pct=disk_root_pct,
            net_sent_bps=net_sent_bps,
            net_recv_bps=net_recv_bps,
            last_hw_ts=now,
        )

# ============================================================
# EXCHANGE + SCANNER (real ccxt pulls)
# ============================================================

def load_secrets(cfg: Config) -> Dict[str, str]:
    if not cfg.secrets_path.exists():
        raise RuntimeError(f"Secrets not found: {cfg.secrets_path}")
    with cfg.secrets_path.open('r', encoding='utf-8') as f:
        raw = f.read()
    # guard against U+00A0 in secrets file if someone pasted weird whitespace
    raw = raw.replace("\u00A0", " ")
    data = json.loads(raw)
    api_key = data.get("kraken_api_key") or data.get("apiKey") or data.get("key")
    api_secret = data.get("kraken_api_secret") or data.get("secret")
    if not api_key or not api_secret:
        raise RuntimeError("Secrets JSON must contain kraken_api_key and kraken_api_secret")
    return {"apiKey": api_key, "secret": api_secret}


def make_exchange(cfg: Config, secrets: Dict[str, str]):
    if ccxt is None:
        raise RuntimeError("ccxt is not installed. Install with: pip install ccxt")

    ex_class = getattr(ccxt, cfg.exchange_id, None)
    if ex_class is None:
        raise RuntimeError(f"Unknown exchange: {cfg.exchange_id}")

    exchange = ex_class({
        "apiKey": secrets["apiKey"],
        "secret": secrets["secret"],
        "enableRateLimit": True,
        "timeout": 30000,
    })

    # Sandbox when requested
    if cfg.run_mode == "SANDBOX":
        try:
            exchange.set_sandbox_mode(True)
        except Exception:
            pass

    exchange.load_markets()
    return exchange



# ============================================================
# EXECUTION LAYER (real runtime, CCXT-backed)
# ============================================================

Side = str  # "buy" | "sell"
OrderType = str  # "market" | "limit"

@dataclass(frozen=True)
class OrderIntent:
    symbol: str
    side: Side
    order_type: OrderType
    qty: float  # base amount
    limit_price: Optional[float] = None
    reduce_only: bool = False
    post_only: bool = False
    client_order_id: str = field(default_factory=lambda: f"zeus-{uuid.uuid4().hex[:20]}")
    meta: Dict[str, Any] = field(default_factory=dict)

@dataclass
class OrderAck:
    accepted: bool
    reason: str = ""
    exchange_order_id: Optional[str] = None
    client_order_id: Optional[str] = None
    raw: Optional[Dict[str, Any]] = None

@dataclass(frozen=True)
class ExecutionLimits:
    max_order_notional: float
    max_position_notional: float
    max_daily_loss: float
    max_orders_per_minute: int
    per_symbol_min_interval_sec: float
    cooldown_sec_after_reject: int = 8

class RiskManager:
    def __init__(self, limits: ExecutionLimits):
        self.limits = limits
        self._lock = threading.Lock()
        self._orders_1m: List[float] = []
        self._last_symbol_ts: Dict[str, float] = {}
        self._cooldown_until: float = 0.0
        self._daily_realized_pnl: float = 0.0
        self._daily_key: str = time.strftime("%Y-%m-%d", time.gmtime())

    def _roll_daily(self) -> None:
        dk = time.strftime("%Y-%m-%d", time.gmtime())
        if dk != self._daily_key:
            self._daily_key = dk
            self._daily_realized_pnl = 0.0

    def record_realized_pnl(self, pnl_quote: float) -> None:
        with self._lock:
            self._roll_daily()
            self._daily_realized_pnl += pnl_quote

    def check_and_reserve(self, symbol: str, order_notional: float, projected_position_notional: float) -> Tuple[bool, str]:
        now = time.time()
        with self._lock:
            self._roll_daily()

            if now < self._cooldown_until:
                return False, "cooldown_active"

            # throttle 1m
            cutoff = now - 60.0
            self._orders_1m = [t for t in self._orders_1m if t >= cutoff]
            if len(self._orders_1m) >= self.limits.max_orders_per_minute:
                return False, "orders_per_minute_exceeded"

            last = self._last_symbol_ts.get(symbol, 0.0)
            if now - last < self.limits.per_symbol_min_interval_sec:
                return False, "symbol_rate_limited"

            if self.limits.max_order_notional > 0 and order_notional > self.limits.max_order_notional:
                return False, "max_order_notional_exceeded"

            if self.limits.max_position_notional > 0 and projected_position_notional > self.limits.max_position_notional:
                return False, "max_position_notional_exceeded"

            if self.limits.max_daily_loss > 0 and (-self._daily_realized_pnl) >= self.limits.max_daily_loss:
                return False, "daily_loss_limit_hit"

            self._orders_1m.append(now)
            self._last_symbol_ts[symbol] = now
            return True, "ok"

    def on_reject(self, reason: str) -> None:
        with self._lock:
            self._cooldown_until = max(self._cooldown_until, time.time() + self.limits.cooldown_sec_after_reject)

class ExchangeAdapter:
    def __init__(self, ex: ccxt.Exchange, *, retries: int = 4, base_backoff: float = 0.35):
        self.ex = ex
        self.retries = retries
        self.base_backoff = base_backoff

    def _retry(self, fn, *args, **kwargs):
        last_err = None
        for i in range(self.retries + 1):
            try:
                return fn(*args, **kwargs)
            except (ccxt.NetworkError, ccxt.ExchangeNotAvailable, ccxt.DDoSProtection) as e:
                last_err = e
                time.sleep(self.base_backoff * (2 ** i))
        if last_err:
            raise last_err
        raise RuntimeError("retry_failed")

    def fetch_ticker(self, symbol: str) -> Dict[str, Any]:
        return self._retry(self.ex.fetch_ticker, symbol)

    def create_order(self, intent: OrderIntent) -> Dict[str, Any]:
        params: Dict[str, Any] = {"clientOrderId": intent.client_order_id}
        if intent.post_only:
            params["postOnly"] = True
        if intent.reduce_only:
            params["reduceOnly"] = True

        price = intent.limit_price if intent.order_type == "limit" else None
        return self._retry(self.ex.create_order, intent.symbol, intent.order_type, intent.side, intent.qty, price, params)

    def fetch_my_trades(self, symbol: str, since: Optional[int] = None, limit: int = 100) -> List[Dict[str, Any]]:
        return self._retry(self.ex.fetch_my_trades, symbol, since, limit)

@dataclass
class Position:
    symbol: str
    qty: float = 0.0
    avg_price: float = 0.0
    realized_pnl: float = 0.0

class ExecutionEngine:
    def __init__(self, adapter: ExchangeAdapter, risk: RiskManager, *, run_mode: str, quote_ccy: str):
        self.adapter = adapter
        self.risk = risk
        self.run_mode = run_mode
        self.quote_ccy = quote_ccy
        self._lock = threading.Lock()
        self.positions: Dict[str, Position] = {}
        self.open_orders: Dict[str, Dict[str, Any]] = {}
        self.last_trades_ts: Dict[str, float] = {}
        self.killed: bool = False
        self.kill_reason: str = ""

    def kill_switch(self, reason: str) -> None:
        with self._lock:
            self.killed = True
            self.kill_reason = reason

    def is_flat(self, symbol: str) -> bool:
        with self._lock:
            p = self.positions.get(symbol)
            return (p is None) or (abs(p.qty) < 1e-12)

    def mark_price(self, symbol: str) -> float:
        t = self.adapter.fetch_ticker(symbol)
        last = t.get("last")
        bid = t.get("bid")
        ask = t.get("ask")
        if last is not None and float(last) > 0:
            return _safe_float(last)
        if bid is not None and ask is not None and float(bid) > 0 and float(ask) > 0:
            return (_safe_float(bid) + _safe_float(ask)) / 2.0
        raise RuntimeError("mark_unavailable")

    def current_position_notional(self, symbol: str, mark: float) -> float:
        with self._lock:
            p = self.positions.get(symbol)
            if not p:
                return 0.0
            return abs(p.qty) * mark

    def submit(self, intent: OrderIntent) -> OrderAck:
        with self._lock:
            if self.killed:
                return OrderAck(False, f"killed:{self.kill_reason}", client_order_id=intent.client_order_id)

        if intent.qty <= 0 or not math.isfinite(intent.qty):
            return OrderAck(False, "invalid_qty", client_order_id=intent.client_order_id)

        mark = self.mark_price(intent.symbol)
        order_notional = intent.qty * mark
        proj_pos_notional = self.current_position_notional(intent.symbol, mark) + order_notional

        ok, reason = self.risk.check_and_reserve(intent.symbol, order_notional, proj_pos_notional)
        if not ok:
            self.risk.on_reject(reason)
            return OrderAck(False, reason, client_order_id=intent.client_order_id)

        if self.run_mode in ("PAPER", "SANDBOX"):
            # simulate immediate fill at mark/limit
            fill_price = intent.limit_price if (intent.order_type == "limit" and intent.limit_price) else mark
            self._apply_fill(intent.symbol, intent.side, intent.qty, fill_price, fee=0.0)
            return OrderAck(True, "simulated_fill", exchange_order_id=intent.client_order_id, client_order_id=intent.client_order_id)

        try:
            raw = self.adapter.create_order(intent)
            oid = str(raw.get("id") or "")
            if not oid:
                self.risk.on_reject("no_order_id")
                return OrderAck(False, "no_order_id", client_order_id=intent.client_order_id, raw=raw)
            with self._lock:
                self.open_orders[oid] = raw
            return OrderAck(True, "placed", exchange_order_id=oid, client_order_id=intent.client_order_id, raw=raw)
        except ccxt.NetworkError as e:
            # transient network fault
            self.risk.on_reject("network_error")
            return OrderAck(False, "network_error", client_order_id=intent.client_order_id)
        except ccxt.RateLimitExceeded as e:
            self.risk.on_reject("rate_limited")
            return OrderAck(False, "rate_limited", client_order_id=intent.client_order_id)
        except ccxt.ExchangeError as e:
            # exchange rejected or other exchange-side error
            self.risk.on_reject(type(e).__name__)
            return OrderAck(False, f"exchange_error:{type(e).__name__}", client_order_id=intent.client_order_id)

    def reconcile_symbol(self, symbol: str) -> None:
        last = self.last_trades_ts.get(symbol)
        since_ms = int(last * 1000) - 1 if last else None
        trades = self.adapter.fetch_my_trades(symbol, since=since_ms, limit=100)
        if not trades:
            return
        newest = last or 0.0
        for t in trades:
            ts = float(t.get("timestamp") or 0) / 1000.0
            newest = max(newest, ts)
            side = str(t.get("side") or "")
            qty = float(t.get("amount") or 0.0)
            price = float(t.get("price") or 0.0)
            fee = 0.0
            fee_obj = t.get("fee")
            if isinstance(fee_obj, dict):
                fee = float(fee_obj.get("cost") or 0.0)
            if qty > 0 and price > 0 and side in ("buy", "sell"):
                self._apply_fill(symbol, side, qty, price, fee)
        self.last_trades_ts[symbol] = newest

    def _apply_fill(self, symbol: str, side: str, qty: float, price: float, fee: float) -> None:
        signed = qty if side == "buy" else -qty
        with self._lock:
            p = self.positions.get(symbol) or Position(symbol=symbol)
            if abs(p.qty) < 1e-12:
                p.qty = signed
                p.avg_price = price
            else:
                # same direction add
                if (p.qty > 0 and signed > 0) or (p.qty < 0 and signed < 0):
                    new_qty = p.qty + signed
                    p.avg_price = ((p.avg_price * abs(p.qty)) + (price * abs(signed))) / abs(new_qty)
                    p.qty = new_qty
                else:
                    # reduce/close
                    close_qty = min(abs(p.qty), abs(signed))
                    pnl_per_unit = (price - p.avg_price) if p.qty > 0 else (p.avg_price - price)
                    realized = pnl_per_unit * close_qty
                    p.realized_pnl += realized
                    self.risk.record_realized_pnl(realized)

                    p.qty = p.qty + signed
                    if abs(p.qty) < 1e-12:
                        p.qty = 0.0
                        p.avg_price = 0.0
                    else:
                        # flipped: set avg to price for remaining
                        p.avg_price = price
            self.positions[symbol] = p


def _score_signal(df: pd.DataFrame) -> Tuple[str, float, str]:
    """
    Simple, real, deterministic scanner (not a placeholder):
    - RSI + MACD + BB squeeze expansion
    Returns (signal, conf, note)
    """
    close = df["close"]
    if len(close) < 60:
        return "NONE", 0.0, "insufficient_candles"

    if ta is not None:
        rsi = ta.rsi(close, length=14)
        macd = ta.macd(close)
        bb = ta.bbands(close, length=20)
    else:
        rsi = _rsi(close, length=14)
        macd = _macd(close)
        bb = _bbands(close, length=20)

    if rsi is None or macd is None or bb is None:
        return "NONE", 0.0, "indicator_unavailable"

    rsi_v = float(rsi.iloc[-1])
    macd_hist = float(macd["MACDh_12_26_9"].iloc[-1])
    bbw = float(((bb["BBU_20_2.0"] - bb["BBL_20_2.0"]) / bb["BBM_20_2.0"]).iloc[-1])

    # compress->expand heuristic
    bbw_median = float((((bb["BBU_20_2.0"] - bb["BBL_20_2.0"]) / bb["BBM_20_2.0"]).rolling(60).median()).iloc[-1])

    squeeze = bbw < 0.9 * bbw_median if math.isfinite(bbw_median) and bbw_median > 0 else False
    expanding = bbw > 1.1 * bbw_median if math.isfinite(bbw_median) and bbw_median > 0 else False

    # basic scoring
    conf = 0.0
    note_parts = []

    if rsi_v < 35:
        conf += 0.25
        note_parts.append(f"RSI={rsi_v:.1f} oversold")
    if rsi_v > 65:
        conf += 0.25
        note_parts.append(f"RSI={rsi_v:.1f} overbought")

    if macd_hist > 0:
        conf += 0.25
        note_parts.append("MACD hist +")
    else:
        conf += 0.10
        note_parts.append("MACD hist -")

    if squeeze:
        conf += 0.15
        note_parts.append("BB squeeze")
    if expanding:
        conf += 0.20
        note_parts.append("BB expanding")

    conf = max(0.0, min(1.0, conf))

    # derive signal direction
    if rsi_v < 35 and macd_hist > 0:
        return "LONG", conf, "; ".join(note_parts)
    if rsi_v > 65 and macd_hist < 0:
        return "SHORT", conf, "; ".join(note_parts)
    return "WATCH", conf, "; ".join(note_parts)


def scan_universe(exchange: ccxt.Exchange, cfg: Config) -> List[str]:
    """
    Real universe selection:
    - prefers pairs quoted in cfg.universe_quote
    - filters by quote volume if tickers provide it
    """
    markets = exchange.markets or {}
    symbols = [s for s in markets.keys() if s.endswith(f"/{cfg.universe_quote}")]
    # If exchange supports tickers, filter by quoteVolume (real data)
    try:
        tickers = exchange.fetch_tickers(symbols)
        ranked: List[Tuple[str, float]] = []
        for sym, t in tickers.items():
            qv = t.get("quoteVolume") or 0.0
            try:
                qv = float(qv)
            except Exception:
                qv = 0.0
            if qv >= cfg.min_quote_volume:
                ranked.append((sym, qv))
        ranked.sort(key=lambda x: x[1], reverse=True)
        return [s for s, _ in ranked[:200]]  # scanner will further cap candidates
    except Exception:
        # fallback: just use the symbols list
        return symbols[:200]



_OHLCV_DF_CACHE: Dict[str, pd.DataFrame] = {}
_OHLCV_LAST_TS: Dict[str, int] = {}

def _ohlcv_to_df(symbol: str, ohlcv: List[List[Any]]) -> pd.DataFrame:
    """Reuse a cached DataFrame when shape matches to reduce allocations."""
    # Note: ccxt ts is ms int in col0
    cached = _OHLCV_DF_CACHE.get(symbol)
    n = len(ohlcv)
    if n == 0:
        return pd.DataFrame(columns=["open","high","low","close","vol"])
    # Build index first (still allocates, but avoids DataFrame object churn)
    ts = pd.to_datetime([int(r[0]) for r in ohlcv], unit="ms", utc=True)
    if cached is not None and len(cached) == n:
        # update in-place
        cached.index = ts
        cached.iloc[:, 0] = [r[1] for r in ohlcv]
        cached.iloc[:, 1] = [r[2] for r in ohlcv]
        cached.iloc[:, 2] = [r[3] for r in ohlcv]
        cached.iloc[:, 3] = [r[4] for r in ohlcv]
        cached.iloc[:, 4] = [r[5] for r in ohlcv]
        return cached
    df = pd.DataFrame(ohlcv, columns=["ts","open","high","low","close","vol"])
    df["ts"] = ts
    df.set_index("ts", inplace=True)
    _OHLCV_DF_CACHE[symbol] = df[["open","high","low","close","vol"]]
    return _OHLCV_DF_CACHE[symbol]


async def _scan_symbol_async(exchange: ccxt.Exchange, sym: str) -> Optional['Candidate']:
    # Run blocking ccxt call in a thread to avoid blocking the event loop.
    try:
        ohlcv = await asyncio.to_thread(exchange.fetch_ohlcv, sym, "15m", None, 200)
        if not ohlcv:
            return None
        _validate_ohlcv(ohlcv)
        df = _ohlcv_to_df(sym, ohlcv)
        last_price = float(df["close"].iloc[-1])
        sig, conf, note = _score_signal(df)
        if sig != "NONE" and conf >= 0.35:
            return Candidate(pair=sym, signal=sig, conf=float(conf), price=float(last_price), note=note, ts=time.time())
        return None
    except (ccxt.NetworkError, ccxt.RateLimitExceeded, ccxt.ExchangeNotAvailable):
        return None
    except Exception:
        return None


async def scan_loop_async(logger: logging.Logger, exchange: ccxt.Exchange, cfg: Config) -> None:
    """Async-optimized scanner that parallelizes OHLCV fetches safely."""
    max_conc = env_int("ZEUS_ASYNC_SCAN_CONCURRENCY", 8)
    sem = asyncio.Semaphore(max(1, max_conc))

    while not STOP_EVENT.is_set():
        t0 = time.time()
        try:
            universe = scan_universe(exchange, cfg)
            candidates: List[Candidate] = []

            async def guard(sym: str) -> None:
                async with sem:
                    c = await _scan_symbol_async(exchange, sym)
                    if c is not None:
                        candidates.append(c)

            await asyncio.gather(*(guard(sym) for sym in universe))

            candidates.sort(key=lambda c: c.conf, reverse=True)
            candidates = candidates[:cfg.max_candidates]

            with STATE_LOCK:
                STATE.scanner_candidates = candidates
                STATE.scans_total += 1
                STATE.last_scan_ts = time.time()

            logger.info("scan_complete", extra={"extra": {
                "universe_size": len(universe),
                "candidates": len(candidates),
                "scan_sec": round(time.time() - t0, 3),
                "mode": "async",
            }})
        except Exception as e:
            logger.exception("scan_loop_error", extra={"extra": {"error": str(e)}})
            with STATE_LOCK:
                STATE.push_error("scan_loop", e)

        # respect scan interval, but wake on stop
        STOP_EVENT.wait(timeout=cfg.scan_interval_sec)


def scan_loop_thread(logger: logging.Logger, exchange: ccxt.Exchange, cfg: Config) -> None:
    """Thread target wrapper to optionally run async scanner."""
    if env_bool("ZEUS_ASYNC_SCAN", False):
        asyncio.run(scan_loop_async(logger, exchange, cfg))
    else:
        scan_loop(logger, exchange, cfg)

def scan_loop(logger: logging.Logger, exchange: ccxt.Exchange, cfg: Config) -> None:
    while not STOP_EVENT.is_set():
        t0 = time.time()
        try:
            universe = scan_universe(exchange, cfg)
            candidates: List[Candidate] = []

            for sym in universe:
                if STOP_EVENT.is_set():
                    break

                try:
                    ohlcv = exchange.fetch_ohlcv(sym, timeframe="15m", limit=200)
                    _validate_ohlcv(ohlcv)
                    if not ohlcv:
                        continue

                    df = _ohlcv_to_df(sym, ohlcv)

                    last_price = float(df["close"].iloc[-1])
                    sig, conf, note = _score_signal(df)

                    if sig != "NONE" and conf >= 0.35:
                        candidates.append(Candidate(
                            pair=sym,
                            signal=sig,
                            conf=float(conf),
                            price=float(last_price),
                            note=note,
                            ts=time.time(),
                        ))
                except Exception as e:
                    with STATE_LOCK:
                        STATE.push_error(f"scan_pair:{sym}", e)
                    logger.warning("scan_pair_failed", extra={"extra": {"pair": sym, "error": str(e)}})

            # finalize top candidates
            candidates.sort(key=lambda c: c.conf, reverse=True)
            candidates = candidates[:cfg.max_candidates]

            with STATE_LOCK:
                STATE.scanner_candidates = candidates
                STATE.scans_total += 1
                STATE.last_scan_ts = time.time()

            logger.info("scan_complete", extra={"extra": {
                "universe_size": len(universe),
                "candidates": len(candidates),
                "scan_sec": round(time.time() - t0, 3),
            }})

        except Exception as e:
            with STATE_LOCK:
                STATE.scan_failures_total += 1
                STATE.push_error("scan_loop", e)
            logger.exception("scan_loop_error", extra={"extra": {"where": "scan_loop"}})

        # pace
        elapsed = time.time() - t0
        sleep_for = max(1.0, cfg.scan_interval_sec - elapsed)
        STOP_EVENT.wait(timeout=sleep_for)


# ============================================================
# TERMINAL DASHBOARD (bulletproof; complements web)
# ============================================================

def _fmt_bps(x: float) -> str:
    if x < 1024:
        return f"{x:.0f} B/s"
    if x < 1024**2:
        return f"{x/1024:.1f} KB/s"
    return f"{x/(1024**2):.1f} MB/s"


def terminal_dashboard_loop(logger: logging.Logger, refresh_sec: int) -> None:
    """
    Terminal dashboard purpose:
    - CPU / memory / thread health
    - Event counts
    - Error surfacing
    - Fast “is it alive?” checks
    NEVER duplicates full state inspection (that’s web).
    NEVER throws.
    """
    while not STOP_EVENT.is_set():
        try:
            snap = safe_snapshot()

            # ANSI clear
            sys.stdout.write("\033[2J\033[H")
            sys.stdout.flush()

            up = snap["uptime_sec"]
            h = snap["health"]
            kill = snap["kill"]

            print(f"{APP_NAME} {APP_VERSION} — Terminal Dashboard")
            print("=" * 72)
            print(f"Uptime: {up/3600:.2f}h | Env: {os.getenv('ZEUS_ENV','dev')} | Mode: {os.getenv('ZEUS_RUN_MODE','PAPER')}")
            print(f"CPU: {h.get('cpu_pct',0):5.1f}%  Temp: {h.get('cpu_temp_c',0):5.1f}°C  Load1: {h.get('load_1',0):.2f}")
            print(f"RAM: {h.get('ram_pct',0):5.1f}%  Disk(/): {h.get('disk_root_pct',0):5.1f}%  Net: ↑{_fmt_bps(h.get('net_sent_bps',0))} ↓{_fmt_bps(h.get('net_recv_bps',0))}")
            print("-" * 72)

            # Event counts
            print(f"Scans: {snap['scans_total']} (fail {snap['scan_failures_total']}) | Candidates: {len(snap['scanner_candidates'])} | Active Trades: {snap['active_trades_count']}")
            age = time.time() - snap["last_scan_ts"] if snap["last_scan_ts"] else float("inf")
            print(f"Last scan age: {age:.1f}s")

            # Kill switch + errors
            if kill.get("enabled"):
                print(f"\nKILL SWITCH: ACTIVE — {kill.get('reason','')}")

            if snap["errors_total"] > 0:
                print("\nRecent Errors (last 5):")
                for e in snap["last_errors"][-5:]:
                    print(f"  [{e.get('ts')}] {e.get('where')}: {e.get('type')} — {e.get('msg')}")

            print("\n(helpline: use the web dashboard for full inspection & remote access.")
            print("Press Ctrl+C to stop (systemd will handle shutdown in prod).")

        except Exception as e:
            # bulletproof: never die
            try:
                logger.exception("terminal_dashboard_error", extra={"extra": {"error": str(e)}})
                with STATE_LOCK:
                    STATE.push_error("terminal_dashboard_loop", e)
            except Exception:
                pass

        STOP_EVENT.wait(timeout=refresh_sec)


# ============================================================
# WEB DASHBOARD (state inspection + metrics over time + remote)
# ============================================================

DASHBOARD_HTML = """
<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8">
<title>{{ name }} {{ version }}</title>
<style>
  body { background:#121212; color:#e0e0e0; font-family: system-ui, -apple-system, Segoe UI, sans-serif; margin:0; padding:0; }
  header { padding:16px; border-bottom:1px solid #2a2a2a; position:sticky; top:0; background:#121212; }
  .grid { display:grid; grid-template-columns: repeat(auto-fit, minmax(320px, 1fr)); gap:12px; padding:12px; }
  .card { background:#1e1e1e; padding:14px; border-radius:10px; border:1px solid #2a2a2a; }
  .k { color:#9aa0a6; font-size:12px; }
  .v { font-size:16px; }
  table { width:100%; border-collapse:collapse; }
  th, td { padding:8px; border-bottom:1px solid #333; font-size:13px; text-align:left; }
  .pill { display:inline-block; padding:2px 8px; border-radius:999px; background:#2b2b2b; font-size:12px; }
  .warn { color:#ff6666; font-weight:600; }
  .ok { color:#7CFC98; font-weight:600; }
  .mono { font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace; font-size:12px; }
  a { color:#88ffcc; text-decoration:none; }
  .btn { background:#2b2b2b; border:1px solid #3a3a3a; color:#e0e0e0; padding:8px 10px; border-radius:8px; cursor:pointer; }
  .btn:hover { background:#333; }
</style>
</head>
<body>
<header>
  <div style="display:flex; align-items:center; justify-content:space-between; gap:12px;">
    <div>
      <div style="font-size:18px; font-weight:700;">{{ name }} <span class="pill">{{ version }}</span></div>
      <div class="k">Web dashboard = state inspection + remote access + metrics view</div>
    </div>
    <div style="display:flex; gap:8px; align-items:center;">
      <a class="btn" href="/health">/health</a>
      <a class="btn" href="/metrics">/metrics</a>
      <button class="btn" onclick="location.reload()">Refresh</button>
    </div>
  </div>
</header>

<div class="grid">
  <div class="card">
    <div style="font-weight:700; margin-bottom:8px;">System</div>
    <div class="k">Uptime</div><div class="v">{{ (snap.uptime_sec/3600)|round(2) }}h</div>
    <div class="k">CPU</div><div class="v">{{ snap.health.cpu_pct|round(1) }}% — {{ snap.health.cpu_temp_c|round(1) }}°C</div>
    <div class="k">RAM</div><div class="v">{{ snap.health.ram_pct|round(1) }}%</div>
    <div class="k">Load1</div><div class="v">{{ snap.health.load_1|round(2) }}</div>
    <div class="k">Disk(/)</div><div class="v">{{ snap.health.disk_root_pct|round(1) }}%</div>
    <div class="k">Network</div><div class="v mono">↑ {{ snap.health.net_sent_bps|round(0) }} B/s  ↓ {{ snap.health.net_recv_bps|round(0) }} B/s</div>
  </div>

  <div class="card">
    <div style="font-weight:700; margin-bottom:8px;">Runtime</div>
    <div class="k">Scans</div><div class="v">{{ snap.scans_total }} (fail {{ snap.scan_failures_total }})</div>
    <div class="k">Last scan age</div><div class="v">{{ (now - snap.last_scan_ts)|round(1) }}s</div>
    <div class="k">Candidates</div><div class="v">{{ snap.scanner_candidates|length }}</div>
    <div class="k">Active Trades</div><div class="v">{{ snap.active_trades_count }}</div>

    <div style="margin-top:10px;">
      <div class="k">Kill switch</div>
      {% if snap.kill.enabled %}
        <div class="v warn">ACTIVE — {{ snap.kill.reason }}</div>
      {% else %}
        <div class="v ok">OFF</div>
      {% endif %}
    </div>

    <form method="POST" action="/kill" style="margin-top:10px; display:flex; gap:8px;">
      <input name="reason" placeholder="kill reason" style="flex:1; padding:8px; border-radius:8px; border:1px solid #333; background:#111; color:#e0e0e0;">
      <button class="btn" type="submit">Enable Kill</button>
    </form>
    <form method="POST" action="/unkill" style="margin-top:8px;">
      <button class="btn" type="submit">Disable Kill</button>
    </form>
  </div>

  <div class="card" style="grid-column: 1 / -1;">
    <div style="font-weight:700; margin-bottom:8px;">Scanner Candidates (Top)</div>
    <table>
      <tr><th>Pair</th><th>Signal</th><th>Conf</th><th>Price</th><th>Note</th><th>TS</th></tr>
      {% for c in snap.scanner_candidates %}
        <tr>
          <td>{{ c.pair }}</td>
          <td><span class="pill">{{ c.signal }}</span></td>
          <td>{{ (c.conf*100)|round(1) }}%</td>
          <td>{{ c.price }}</td>
          <td class="mono">{{ c.note }}</td>
          <td class="mono">{{ c.ts|round(0) }}</td>
        </tr>
      {% endfor %}
    </table>
    <div class="k" style="margin-top:8px;">
      Note: Terminal dashboard is for health/counts/errors. This table belongs on web.
    </div>
  </div>

  <div class="card" style="grid-column: 1 / -1;">
    <div style="font-weight:700; margin-bottom:8px;">Recent Errors</div>
    {% if snap.errors_total == 0 %}
      <div class="ok">No errors recorded.</div>
    {% else %}
      <div class="k">Total errors: {{ snap.errors_total }}</div>
      <div class="mono" style="white-space:pre-wrap; line-height:1.35; margin-top:8px;">
{% for e in snap.last_errors[-20:] %}
[{{ e.ts }}] {{ e.where }}: {{ e.type }} — {{ e.msg }}
{% endfor %}
      </div>
    {% endif %}
  </div>
</div>
</body>
</html>
"""


def create_app(logger: logging.Logger) -> Flask:
    app = Flask(__name__)

    @app.get("/")
    def index():
        snap = safe_snapshot()
        return render_template_string(
            DASHBOARD_HTML,
            name=APP_NAME,
            version=APP_VERSION,
            snap=type("Obj", (), snap),  # template-friendly
            now=time.time(),
        )

    @app.get("/health")
    def health():
        snap = safe_snapshot()
        age = time.time() - snap["last_scan_ts"] if snap["last_scan_ts"] else float("inf")
        ok = True
        # health policy: scanner should run recently, and kill switch should not be active
        if age > 3 * max(5, int(os.getenv("ZEUS_SCAN_INTERVAL_SEC", "30"))):
            ok = False
        if snap["kill"]["enabled"]:
            ok = False

        return jsonify({
            "ok": ok,
            "name": APP_NAME,
            "version": APP_VERSION,
            "uptime_sec": snap["uptime_sec"],
            "last_scan_age_sec": age,
            "scans_total": snap["scans_total"],
            "scan_failures_total": snap["scan_failures_total"],
            "errors_total": snap["errors_total"],
            "kill": snap["kill"],
            "health": snap["health"],
        })

    @app.get("/metrics")
    def metrics():
        """
        Prometheus text format without extra dependencies.
        """
        snap = safe_snapshot()
        h = snap["health"]
        lines = []
        def gauge(name: str, value: Any, help_text: str) -> None:
            lines.append(f"# HELP {name} {help_text}")
            lines.append(f"# TYPE {name} gauge")
            lines.append(f"{name} {float(value)}")

        def counter(name: str, value: Any, help_text: str) -> None:
            lines.append(f"# HELP {name} {help_text}")
            lines.append(f"# TYPE {name} counter")
            lines.append(f"{name} {float(value)}")

        gauge("zeus_uptime_sec", snap["uptime_sec"], "Process uptime in seconds")
        gauge("zeus_cpu_temp_c", h.get("cpu_temp_c", 0.0), "CPU temperature in Celsius")
        gauge("zeus_cpu_pct", h.get("cpu_pct", 0.0), "CPU usage percent")
        gauge("zeus_ram_pct", h.get("ram_pct", 0.0), "RAM usage percent")
        gauge("zeus_load1", h.get("load_1", 0.0), "1-minute load average")
        gauge("zeus_disk_root_pct", h.get("disk_root_pct", 0.0), "Root filesystem usage percent")
        gauge("zeus_net_sent_bps", h.get("net_sent_bps", 0.0), "Network sent bytes/sec")
        gauge("zeus_net_recv_bps", h.get("net_recv_bps", 0.0), "Network recv bytes/sec")

        gauge("zeus_candidates", len(snap["scanner_candidates"]), "Number of current scanner candidates")
        gauge("zeus_active_trades", snap["active_trades_count"], "Number of active trades")
        gauge("zeus_last_scan_ts", snap["last_scan_ts"], "Unix timestamp of last scan")

        counter("zeus_scans_total", snap["scans_total"], "Total successful scans")
        counter("zeus_scan_failures_total", snap["scan_failures_total"], "Total scan failures")
        counter("zeus_errors_total", snap["errors_total"], "Total errors recorded")

        kill_enabled = 1.0 if snap["kill"]["enabled"] else 0.0
        gauge("zeus_kill_switch", kill_enabled, "Kill switch enabled (1/0)")

        body = "\n".join(lines) + "\n"
        return Response(body, mimetype="text/plain; version=0.0.4")

    @app.post("/kill")
    def kill():
        reason = (request.form.get("reason") or "manual").strip()
        with STATE_LOCK:
            STATE.kill.enabled = True
            STATE.kill.reason = reason
            STATE.kill.ts = time.time()
        logger.warning("kill_switch_enabled", extra={"extra": {"reason": reason}})
        return ("", 204)

    @app.post("/unkill")
    def unkill():
        with STATE_LOCK:
            STATE.kill.enabled = False
            STATE.kill.reason = ""
            STATE.kill.ts = time.time()
        logger.warning("kill_switch_disabled", extra={"extra": {}})
        return ("", 204)

    return app


# ============================================================
# CLI COMMAND LISTENER (working commands)
# ============================================================

HELP_TEXT = """
Commands:
  /status             - print quick status snapshot
  /kill <reason>      - enable kill switch
  /unkill             - disable kill switch
  /errors             - print last 10 errors
  /candidates         - print top candidates
  /threads            - list threads
  /quit               - graceful shutdown (sets STOP_EVENT)

Note: terminal dashboard stays read-only; web dashboard is full inspection.
""".strip()


def command_listener(logger: logging.Logger) -> None:
    print(HELP_TEXT)
    while not STOP_EVENT.is_set():
        try:
            cmd = input("zeus> ").strip()
            if not cmd:
                continue

            if cmd == "/help":
                print(HELP_TEXT)
                continue

            if cmd == "/quit":
                logger.info("shutdown_requested", extra={"extra": {"by": "cli"}})
                STOP_EVENT.set()
                break

            if cmd == "/status":
                snap = safe_snapshot()
                age = time.time() - snap["last_scan_ts"] if snap["last_scan_ts"] else float("inf")
                print(f"uptime={snap['uptime_sec']:.1f}s scans={snap['scans_total']} fail={snap['scan_failures_total']} "
                      f"cand={len(snap['scanner_candidates'])} trades={snap['active_trades_count']} "
                      f"errors={snap['errors_total']} last_scan_age={age:.1f}s kill={snap['kill']['enabled']}")
                continue

            if cmd.startswith("/kill"):
                reason = cmd[len("/kill"):].strip() or "manual"
                with STATE_LOCK:
                    STATE.kill.enabled = True
                    STATE.kill.reason = reason
                    STATE.kill.ts = time.time()
                logger.warning("kill_switch_enabled", extra={"extra": {"reason": reason}})
                print(f"KILL enabled: {reason}")
                continue

            if cmd == "/unkill":
                with STATE_LOCK:
                    STATE.kill.enabled = False
                    STATE.kill.reason = ""
                    STATE.kill.ts = time.time()
                logger.warning("kill_switch_disabled", extra={"extra": {}})
                print("KILL disabled")
                continue

            if cmd == "/errors":
                snap = safe_snapshot()
                errs = snap["last_errors"][-10:]
                if not errs:
                    print("No errors.")
                else:
                    for e in errs:
                        print(f"[{e.get('ts')}] {e.get('where')}: {e.get('type')} — {e.get('msg')}")
                continue

            if cmd == "/candidates":
                snap = safe_snapshot()
                cands = snap["scanner_candidates"][:15]
                if not cands:
                    print("No candidates.")
                else:
                    for c in cands:
                        print(f"{c['pair']:>12} {c['signal']:<6} conf={c['conf']:.2f} price={c['price']} note={c['note']}")
                continue

            if cmd == "/threads":
                th = threading.enumerate()
                for t in th:
                    print(f"{t.name} (daemon={t.daemon})")
                continue

            print("Unknown command. Type /help")
        except (EOFError, KeyboardInterrupt):
            logger.info("shutdown_requested", extra={"extra": {"by": "cli_interrupt"}})
            STOP_EVENT.set()
            break
        except Exception as e:
            logger.exception("command_listener_error", extra={"extra": {"error": str(e)}})
            with STATE_LOCK:
                STATE.push_error("command_listener", e)


# ============================================================
# GUNICORN ENTRYPOINT
# ============================================================

_CFG: Optional[Config] = None
_LOGGER: Optional[logging.Logger] = None

def _init_singletons() -> Tuple[Config, logging.Logger]:
    global _CFG, _LOGGER
    if _CFG is None:
        _CFG = load_config()
    if _LOGGER is None:
        _LOGGER = setup_logger(_CFG)
        _LOGGER.info("boot", extra={"extra": {
            "env": _CFG.env,
            "run_mode": _CFG.run_mode,
            "exchange": _CFG.exchange_id,
            "bind": f"{_CFG.bind_host}:{_CFG.bind_port}",
            "log_path": str(_CFG.log_path),
        }})
    return _CFG, _LOGGER


cfg, logger = _init_singletons()
app = create_app(logger)  # <-- gunicorn uses "zeus_runtime:app"


# ============================================================
# MAIN (dev runner only; prod uses gunicorn + systemd)
# ============================================================


def shutdown_threads(logger: logging.Logger, threads: List[threading.Thread], timeout: float = 5.0) -> None:
    """Signal threads to stop and join them cleanly."""
    STOP_EVENT.set()
    for t in threads:
        try:
            t.join(timeout=timeout)
        except Exception:
            logger.exception("thread_join_failed", extra={"extra": {"thread": t.name}})
def main() -> int:
    cfg, logger = _init_singletons()

    # Start threads (hardware, scanner, terminal, CLI)
    t_hw = threading.Thread(
        target=hardware_loop, args=(logger, 2), name="HardwareMonitor", daemon=True
    )
    threads: List[threading.Thread] = []
    t_hw.start()
    threads.append(t_hw)

    # Exchange + scanner
    try:
        secrets = load_secrets(cfg)
        exchange = make_exchange(cfg, secrets)
    except Exception as e:
        with STATE_LOCK:
            STATE.push_error("startup_exchange", e)
        logger.exception("startup_failed_exchange", extra={"extra": {"error": str(e)}})
        return 2

    # Execution engine (strategy never calls CCXT directly)
    limits = ExecutionLimits(
        max_order_notional=cfg.max_order_notional,
        max_position_notional=cfg.max_position_notional,
        max_daily_loss=cfg.max_daily_loss,
        max_orders_per_minute=cfg.max_orders_per_minute,
        per_symbol_min_interval_sec=cfg.per_symbol_min_interval_sec,
    )
    risk = RiskManager(limits)
    adapter = ExchangeAdapter(exchange, retries=4, base_backoff=0.4)
    engine = ExecutionEngine(adapter, risk, run_mode=cfg.run_mode, quote_ccy=cfg.universe_quote)

    t_scan = threading.Thread(
        target=scan_loop_thread, args=(logger, exchange, cfg), name="MarketScanner", daemon=True
    )
    t_scan.start()
    threads.append(t_scan)

    t_trade = threading.Thread(
        target=trade_loop, args=(logger, exchange, cfg, engine), name="Execution", daemon=True
    )
    t_trade.start()
    threads.append(t_trade)


    t_term = threading.Thread(
        target=terminal_dashboard_loop,
        args=(logger, cfg.terminal_refresh_sec),
        name="TerminalDashboard",
        daemon=True,
    )
    t_term.start()
    threads.append(t_term)

    t_cli = threading.Thread(
        target=command_listener, args=(logger,), name="CommandInterface", daemon=True
    )
    t_cli.start()
    threads.append(t_cli)

    # Dev server allowed only if explicitly permitted
    if cfg.allow_insecure_dev_server:
        logger.warning("dev_server_running", extra={"extra": {"bind": f"{cfg.bind_host}:{cfg.bind_port}"}})
        try:
            app.run(host=cfg.bind_host, port=cfg.bind_port, debug=(cfg.env == "dev"), use_reloader=False)
        finally:
            shutdown_threads(logger, threads)
        return 0

    logger.error("refusing_to_run_dev_server_in_prod", extra={"extra": {}})
    shutdown_threads(logger, threads)
    return 3




def trade_loop(logger: logging.Logger, exchange: ccxt.Exchange, cfg: Config, engine: ExecutionEngine) -> None:
    '''
    Real runtime trading loop:
    - reads latest scanner candidates from STATE
    - selects best candidate by confidence
    - places ONE entry order per symbol when flat
    - reconciles trades/fills continuously
    Execution policy is intentionally conservative and capital-preserving.
    '''
    allow = set([s.strip() for s in cfg.trade_allow_symbols.split(",") if s.strip()]) if cfg.trade_allow_symbols else None

    while not STOP_EVENT.is_set():
        try:
            # kill switch gate
            with STATE_LOCK:
                if STATE.kill.enabled:
                    engine.kill_switch(STATE.kill.reason or "kill_enabled")
            if engine.killed:
                STOP_EVENT.wait(timeout=1.0)
                continue

            # reconcile any symbols we have positions in
            with engine._lock:
                held_symbols = list(engine.positions.keys())
            for sym in held_symbols:
                try:
                    engine.reconcile_symbol(sym)
                except Exception as e:
                    logger.exception("reconcile_error", extra={"extra": {"symbol": sym, "err": str(e)}})
                    with STATE_LOCK:
                        STATE.push_error("reconcile_symbol", e)

            if not cfg.trade_enabled:
                STOP_EVENT.wait(timeout=1.0)
                continue

            snap = safe_snapshot()
            cands = snap.get("scanner_candidates") or []
            if not cands:
                STOP_EVENT.wait(timeout=0.5)
                continue

            # pick best candidate by conf (already sorted, but be explicit)
            best = max(cands, key=lambda x: float(x.get("conf") or 0.0))
            sym = str(best.get("pair") or "")
            sig = str(best.get("signal") or "NONE")
            conf = float(best.get("conf") or 0.0)

            if allow is not None and sym not in allow:
                STOP_EVENT.wait(timeout=0.5)
                continue

            if sig not in ("BUY", "SELL") or conf < cfg.trade_conf_threshold:
                STOP_EVENT.wait(timeout=0.5)
                continue

            # Conservative: only enter if flat (per symbol)
            if not engine.is_flat(sym):
                STOP_EVENT.wait(timeout=0.5)
                continue

            mark = engine.mark_price(sym)
            qty = cfg.trade_order_notional / mark
            # exchange amount precision
            try:
                qty = float(exchange.amount_to_precision(sym, qty))
            except Exception:
                qty = float(qty)

            if qty <= 0:
                STOP_EVENT.wait(timeout=0.5)
                continue

            side = "buy" if sig == "BUY" else "sell"
            order_type = cfg.trade_order_type.lower()

            limit_price = None
            if order_type == "limit":
                # adverse offset: buy slightly below, sell slightly above
                bps = cfg.trade_limit_offset_bps / 10000.0
                if side == "buy":
                    limit_price = mark * (1.0 - bps)
                else:
                    limit_price = mark * (1.0 + bps)
                try:
                    limit_price = float(exchange.price_to_precision(sym, limit_price))
                except Exception:
                    limit_price = float(limit_price)

            intent = OrderIntent(
                symbol=sym,
                side=side,
                order_type=order_type,
                qty=qty,
                limit_price=limit_price,
                meta={"conf": conf, "note": best.get("note"), "source": "scanner"},
            )

            ack = engine.submit(intent)
            logger.info("order_ack", extra={"extra": {"ack": asdict(ack), "intent": asdict(intent)}})

            # publish into STATE for dashboards
            with STATE_LOCK:
                STATE.exec_snapshot = {
                    "ts": time.time(),
                    "last_intent": asdict(intent),
                    "last_ack": asdict(ack),
                    "positions": {k: asdict(v) for k, v in engine.positions.items()},
                    "open_orders": list(engine.open_orders.keys()),
                    "killed": engine.killed,
                    "kill_reason": engine.kill_reason,
                }
                # active_trades is kept for compatibility
                STATE.active_trades = STATE.exec_snapshot

            STOP_EVENT.wait(timeout=1.0)

        except Exception as e:
            logger.exception("trade_loop_error", extra={"extra": {"error": str(e)}})
            with STATE_LOCK:
                STATE.push_error("trade_loop", e)
            STOP_EVENT.wait(timeout=1.0)




if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        STOP_EVENT.set()
        raise
