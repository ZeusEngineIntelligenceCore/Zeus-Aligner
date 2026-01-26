# ======================================================================
# file: zeus_kraken_pro_scanner.py
# purpose: Kraken USD scanner/trader (ex-stables) with structure-based exits
# exits from: daily floor pivots, structural resistances, measured move (base),
# Fibonacci extensions (last impulse), and nearest ask wall. No %-of-entry TPs.
# runtime: Python 3.9+
# ======================================================================

from __future__ import annotations

import argparse
import base64
import hashlib
import hmac
import math
import os
import json
import json as _json
import os as _os
import sys
import time
import urllib.parse
import urllib.request
import random
import warnings
from dataclasses import dataclass
from datetime import datetime, timezone
from statistics import mean, pstdev
from typing import Any, Dict, Iterable, List, Literal, Mapping, Optional, Sequence, Tuple

# ----------------------------- Logging --------------------------------


class Logger:
    """Minimal stdout logger; levels: DEBUG < INFO < WARN < ERROR."""
    LEVELS = {"DEBUG": 10, "INFO": 20, "WARN": 30, "ERROR": 40}

    def __init__(self, level: str = "INFO") -> None:
        self.level = self.LEVELS.get(level.upper(), 20)

    def _log(self, lvl: int, msg: str) -> None:
        if lvl >= self.level:
            ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            print(f"[{ts}] {msg}")

    def debug(self, msg: str) -> None:
        self._log(10, f"DEBUG  | {msg}")

    def info(self, msg: str) -> None:
        self._log(20, f"INFO   | {msg}")

    def warn(self, msg: str) -> None:
        self._log(30, f"WARN   | {msg}")

    def error(self, msg: str) -> None:
        self._log(40, f"ERROR  | {msg}")


# (Removed unused/broken _Secrets/_load_secrets helpers; use load_secrets() below.)

try:
    import requests  # type: ignore
    # Pythonista can ship requests/urllib3 combos that emit RequestDependencyWarning.
    # Default to urllib unless explicitly enabled.
    if os.getenv('USE_REQUESTS', '').strip() not in ('1', 'true', 'TRUE', 'yes', 'YES'):
        requests = None
    else:
        try:
            from requests.exceptions import RequestException  # noqa: F401
            from requests.packages.urllib3.exceptions import InsecureRequestWarning  # noqa: F401
        except Exception:
            pass
        with warnings.catch_warnings():
            warnings.simplefilter('ignore')
except Exception:
    requests = None


class KrakenAPIError(RuntimeError):
    """Raised when Kraken returns an error or malformed payload."""


def _kraken_result(resp: Mapping[str, Any]) -> Mapping[str, Any]:
    if not isinstance(resp, Mapping):
        raise KrakenAPIError(
            f"Malformed response (not a mapping): {type(resp)!r}")
    errors = resp.get("error")
    if errors:
        raise KrakenAPIError(f"Kraken API error: {errors}")
    result = resp.get("result")
    if not isinstance(result, Mapping):
        raise KrakenAPIError("Malformed response: missing/invalid 'result'")
    return result


class HTTP:
    """HTTP with retries/backoff. Uses requests if available, else urllib."""

    def __init__(self,
                 base: str,
                 timeout: float = 12.0,
                 retries: int = 3,
                 backoff: float = 0.75,
                 logger: Optional[Logger] = None) -> None:
        self.base = base.rstrip("/")
        self.timeout = timeout
        self.retries = max(0, retries)
        self.backoff = max(0.05, backoff)
        self.logger = logger or Logger()
        self._session = requests.Session() if requests else None

    def get(self,
            path: str,
            params: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        url = f"{self.base}/{path.lstrip('/')}"
        params = params or {}
        query = urllib.parse.urlencode(params, doseq=True)
        full_url = f"{url}?{query}" if query else url
        attempt = 0
        last_err: Optional[Exception] = None
        while attempt <= self.retries:
            try:
                if self._session:
                    r = self._session.get(url,
                                          params=params,
                                          timeout=self.timeout)
                    r.raise_for_status()
                    data = r.json()
                else:
                    with urllib.request.urlopen(full_url,
                                                timeout=self.timeout) as resp:
                        data = _json.loads(resp.read().decode("utf-8"))
                return _kraken_result(data)  # raises if error-present
            except Exception as e:
                last_err = e
                if attempt >= self.retries:
                    break
                time.sleep(self.backoff * (attempt + 1))
                attempt += 1
        raise RuntimeError(f"HTTP GET failed for {full_url}: {last_err}")

    def post(self, path: str, headers: Dict[str, str],
             data: Dict[str, Any]) -> Dict[str, Any]:
        url = f"{self.base}/{path.lstrip('/')}"
        payload = urllib.parse.urlencode(data).encode("utf-8")
        attempt = 0
        last_err: Optional[Exception] = None
        while attempt <= self.retries:
            try:
                if self._session:
                    r = self._session.post(url,
                                           headers=headers,
                                           data=payload,
                                           timeout=self.timeout)
                    r.raise_for_status()
                    data = r.json()
                else:
                    req = urllib.request.Request(url,
                                                 data=payload,
                                                 headers=headers,
                                                 method="POST")
                    with urllib.request.urlopen(req,
                                                timeout=self.timeout) as resp:
                        data = _json.loads(resp.read().decode("utf-8"))
                return _kraken_result(data)
            except Exception as e:
                last_err = e
                if attempt >= self.retries:
                    break
                time.sleep(self.backoff * (attempt + 1))
                attempt += 1
        raise RuntimeError(f"HTTP POST failed for {url}: {last_err}")


# --------------------------- Constants --------------------------------

PUB_BASE = "https://api.kraken.com/0/public"
PRV_BASE = "https://api.kraken.com/0/private"

STABLE_BASES = {
    "USD", "USDT", "USDC", "DAI", "TUSD", "GUSD", "USDP", "BUSD", "EURS",
    "EURT", "PYUSD", "UST", "USDS", "USDD"
}
FIAT_BASES = {"USD", "EUR", "GBP", "JPY", "CHF", "AUD", "CAD"}

TF_1, TF_5, TF_15, TF_60, TF_240, TF_1440 = 1, 5, 15, 60, 240, 1440
TOP_N = int(os.getenv("TOP_N", "10"))
TAKER_FEE = float(os.getenv("FEE", "0.0026"))
CAPITAL_PER_TRADE = float(os.getenv("CAPITAL", "500.0"))
HTTP_TIMEOUT = float(os.getenv("HTTP_TIMEOUT", "12"))
HTTP_RETRIES = int(os.getenv("HTTP_RETRIES", "3"))
HTTP_BACKOFF = float(os.getenv("HTTP_BACKOFF", "0.75"))
SECOND_PASS_INTERVAL_S = int(os.getenv("SECOND_PASS_INTERVAL", "600"))

# --------------------------- Utilities --------------------------------


def clamp(x: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, x))


def round_down_to_tick(price: float, tick: float) -> float:
    return price if tick <= 0 else math.floor(price / tick) * tick


def round_up_to_tick(price: float, tick: float) -> float:
    return price if tick <= 0 else math.ceil(price / tick) * tick


def safe_mean(vals: List[float]) -> float:
    return mean(vals) if vals else 0.0


# --------------------------- Secrets Loader ----------------------------


def load_secrets(path: Optional[str], logger: Logger) -> Optional[Dict[str, str]]:
    """Load Kraken API credentials.

    Accepts either:
      A) top-level keys: {"api_key": "...", "api_secret": "..."}
      B) nested keys:    {"kraken": {"api_key": "...", "api_secret": "..."}}

    If `path` is None, returns None (auth disabled).
    """
    if not path:
        logger.info("Auth disabled (no --secrets/--secrets-path); proceeding without private API.")
        return None
    try:
        with open(path, "r", encoding="utf-8") as f:
            obj = json.load(f)

        if not isinstance(obj, dict):
            logger.warn("secrets.json is not a JSON object; proceeding without auth.")
            return None

        kr = obj.get("kraken") if isinstance(obj.get("kraken"), dict) else obj

        key = kr.get("api_key") if isinstance(kr, dict) else None
        sec = kr.get("api_secret") if isinstance(kr, dict) else None

        if isinstance(key, str) and key.strip() and isinstance(sec, str) and sec.strip():
            logger.info("secrets.json: api_key/api_secret loaded.")
            return {"api_key": key.strip(), "api_secret": sec.strip()}

        logger.info("secrets.json present but missing api_key/api_secret keys (top-level or under 'kraken').")
        return None

    except FileNotFoundError:
        logger.info("secrets.json not found; proceeding without auth.")
        return None
    except Exception as e:
        logger.warn(f"secrets.json read error: {e}")
        return None


# --------------------------- Kraken API (Public) ----------------------



@dataclass
class PairInfo:
    pair_key: str
    altname: str
    wsname: str
    base: str
    quote: str
    base_display: str
    quote_display: str
    tick_size: float
    lot_size: float
    ordermin: float


class KrakenPublic:
    """Thin public API client over HTTP helper."""

    def __init__(self, http: HTTP, logger: Logger) -> None:
        self.http = http
        self.logger = logger

    def asset_pairs(self) -> Dict[str, Any]:
        return self.http.get("AssetPairs")

    def ticker(self, pair_altname: str) -> Dict[str, Any]:
        return self.http.get("Ticker", {"pair": pair_altname})

    def ohlc(self,
             pair_altname: str,
             interval: int = 5,
             since: Optional[int] = None) -> Dict[str, Any]:
        params: Dict[str, Any] = {"pair": pair_altname, "interval": interval}
        if since is not None:
            params["since"] = since
        return self.http.get("OHLC", params)

    def depth(self, pair_altname: str, count: int = 50) -> Dict[str, Any]:
        return self.http.get("Depth", {"pair": pair_altname, "count": count})

    def list_usd_pairs(self) -> List[PairInfo]:
        res = self.asset_pairs()
        pairs: List[PairInfo] = []
        for key, meta in res.items():
            try:
                altname = meta.get("altname") or key
                wsname = meta.get("wsname") or altname
                base = meta.get("base", "")
                quote = meta.get("quote", "")
                base_disp = wsname.split(
                    "/")[0] if "/" in wsname else altname[:-3]
                quote_disp = wsname.split(
                    "/")[1] if "/" in wsname else altname[-3:]
                if quote_disp != "USD":
                    continue
                if base_disp in STABLE_BASES or base_disp in FIAT_BASES:
                    continue
                pair_dec = int(meta.get("pair_decimals", 5))
                lot_dec = int(meta.get("lot_decimals", 8))
                tick = 10**(-pair_dec)
                lot = 10**(-lot_dec)
                ordermin = float(meta.get("ordermin", lot))
                pairs.append(
                    PairInfo(pair_key=key,
                             altname=altname,
                             wsname=wsname,
                             base=base,
                             quote=quote,
                             base_display=base_disp,
                             quote_display=quote_disp,
                             tick_size=tick,
                             lot_size=lot,
                             ordermin=ordermin))
            except Exception:
                continue
        return pairs


# --------------------------- Kraken API (Private) ---------------------


class KrakenPrivate:
    """Private API client with HMAC signing."""

    def __init__(self, http: HTTP, api_key: str, api_secret_b64: str,
                 logger: Logger) -> None:
        self.http = http
        self.api_key = api_key
        self.api_secret = base64.b64decode(api_secret_b64)
        self.logger = logger

    def _sign(self, path: str, data: Dict[str, Any]) -> Dict[str, str]:
        nonce = str(int(time.time() * 1000))
        data["nonce"] = nonce
        postdata = urllib.parse.urlencode(data).encode()
        message = (path.encode() +
                   hashlib.sha256(nonce.encode() + postdata).digest())
        sig = hmac.new(self.api_secret, message, hashlib.sha512)
        signature = base64.b64encode(sig.digest()).decode()
        return {
            "API-Key": self.api_key,
            "API-Sign": signature,
            "Content-Type": "application/x-www-form-urlencoded"
        }

    def _post(self, method: str, data: Dict[str, Any]) -> Dict[str, Any]:
        path = f"/0/private/{method}"
        headers = self._sign(path, data)
        return self.http.post(path, headers=headers, data=data)

    def balance(self) -> Dict[str, float]:
        res = self._post("Balance", {})
        return {k: float(v) for k, v in res.items()}

    def open_orders(self) -> Dict[str, Any]:
        return self._post("OpenOrders", {})

    def add_order(self, **data: Any) -> Dict[str, Any]:
        return self._post("AddOrder", data)

    def cancel_order(self, txid: str) -> Dict[str, Any]:
        return self._post("CancelOrder", {"txid": txid})


# --------------------------- Indicators --------------------------------


def sma(series: List[float], length: int) -> List[float]:
    out: List[float] = []
    s = 0.0
    for i, v in enumerate(series):
        s += v
        if i >= length:
            s -= series[i - length]
        out.append(s / length if i >= length - 1 else float("nan"))
    return out


def ema(series: List[float], length: int) -> List[float]:
    out: List[float] = []
    if length <= 0:
        return [float("nan")] * len(series)
    k = 2.0 / (length + 1.0)
    e = None
    for i, v in enumerate(series):
        e = v if i == 0 else (v - e) * k + e
        out.append(e)
    return out


def rsi(closes: List[float], length: int = 14) -> List[float]:
    gains: List[float] = [0.0]
    losses: List[float] = [0.0]
    for i in range(1, len(closes)):
        chg = closes[i] - closes[i - 1]
        gains.append(max(0.0, chg))
        losses.append(max(0.0, -chg))
    ag = ema(gains, length)
    al = ema(losses, length)
    out: List[float] = []
    for g, l in zip(ag, al):
        out.append(100.0 if l == 0 else 100.0 - (100.0 / (1.0 + g / l)))
    return out


def true_range(highs: List[float], lows: List[float],
               closes: List[float]) -> List[float]:
    trs: List[float] = []
    for i in range(len(closes)):
        if i == 0:
            trs.append(highs[i] - lows[i])
        else:
            trs.append(
                max(highs[i] - lows[i], abs(highs[i] - closes[i - 1]),
                    abs(lows[i] - closes[i - 1])))
    return trs


def atr(highs: List[float],
        lows: List[float],
        closes: List[float],
        length: int = 14) -> List[float]:
    return ema(true_range(highs, lows, closes), length)


def bb(
    closes: List[float],
    length: int = 20,
    stdevs: float = 2.0
) -> Tuple[List[float], List[float], List[float], List[float]]:
    mid = sma(closes, length)
    devs: List[float] = []
    for i in range(len(closes)):
        if i < length - 1:
            devs.append(float("nan"))
            continue
        window = closes[i - length + 1:i + 1]
        devs.append(pstdev(window))
    upper = [(m + stdevs * d)
             if not math.isnan(m) and not math.isnan(d) else float("nan")
             for m, d in zip(mid, devs)]
    lower = [(m - stdevs * d)
             if not math.isnan(m) and not math.isnan(d) else float("nan")
             for m, d in zip(mid, devs)]
    width = [((u - l) / m) if (m and not math.isnan(m) and not math.isnan(u) and
                               not math.isnan(l) and m != 0) else float("nan")
             for u, l, m in zip(upper, lower, mid)]
    return upper, mid, lower, width


def donchian(highs: List[float],
             lows: List[float],
             length: int = 20) -> Tuple[List[float], List[float]]:
    up: List[float] = []
    dn: List[float] = []
    for i in range(len(highs)):
        if i < length - 1:
            up.append(float("nan"))
            dn.append(float("nan"))
            continue
        up.append(max(highs[i - length + 1:i + 1]))
        dn.append(min(lows[i - length + 1:i + 1]))
    return up, dn


def adx(highs: List[float],
        lows: List[float],
        closes: List[float],
        length: int = 14) -> List[float]:
    plus_dm: List[float] = [0.0]
    minus_dm: List[float] = [0.0]
    tr = true_range(highs, lows, closes)
    for i in range(1, len(highs)):
        up_move = highs[i] - highs[i - 1]
        down_move = lows[i - 1] - lows[i]
        plus_dm.append(up_move if (
            up_move > down_move and up_move > 0) else 0.0)
        minus_dm.append(down_move if (
            down_move > up_move and down_move > 0) else 0.0)
    atr_vals = ema(tr, length)
    plus_di: List[float] = []
    minus_di: List[float] = []
    for pdm, mdm, a in zip(ema(plus_dm, length), ema(minus_dm, length),
                           atr_vals):
        if a == 0:
            plus_di.append(0.0)
            minus_di.append(0.0)
        else:
            plus_di.append(100.0 * pdm / a)
            minus_di.append(100.0 * mdm / a)
    dx: List[float] = []
    for p, m in zip(plus_di, minus_di):
        denom = p + m
        dx.append(0.0 if denom == 0 else 100.0 * abs(p - m) / denom)
    return ema(dx, length)


# ---------------------- Data Structures -------------------------------


@dataclass
class CandleSet:
    closes: List[float]
    highs: List[float]
    lows: List[float]
    volumes: List[float]
    times: List[int]


@dataclass
class TradePlan:
    entry: float
    stop: float
    targets: List[float]
    size_units: float
    est_fees_usd: float
    rr_first: float
    roi_first_pct: float
    rationale: List[str]
    walls: Dict[str, List[Tuple[float, float]]]
    tp_reasons: List[str]


@dataclass
class PairRuntime:
    pair: "PairInfo"
    cs15: CandleSet
    cs60: CandleSet
    cs240: CandleSet
    bid: float
    ask: float
    last: float
    depth: Dict[str, List[Tuple[float, float]]]


# ---------------------- Structure Math (targets) ----------------------


def _utc_midnight(ts: int) -> int:
    dt = datetime.utcfromtimestamp(ts).replace(hour=0,
                                               minute=0,
                                               second=0,
                                               microsecond=0,
                                               tzinfo=timezone.utc)
    return int(dt.timestamp())


def previous_utc_day_ohlc(cs60: CandleSet) -> Tuple[float, float, float]:
    if not cs60.times:
        return (float("nan"), float("nan"), float("nan"))
    last_mid = _utc_midnight(cs60.times[-1])
    prev_start = last_mid - 86400
    idxs = [i for i, t in enumerate(cs60.times) if prev_start <= t < last_mid]
    if not idxs:
        return (float("nan"), float("nan"), float("nan"))
    highs = [cs60.highs[i] for i in idxs]
    lows = [cs60.lows[i] for i in idxs]
    closes = [cs60.closes[i] for i in idxs]
    H = max(highs)
    L = min(lows)
    C = closes[-1]
    return (H, L, C)


def daily_floor_pivots(cs60: CandleSet) -> Tuple[float, float, float, float]:
    H, L, C = previous_utc_day_ohlc(cs60)
    if any(math.isnan(x) for x in (H, L, C)):
        return (float("inf"), float("inf"), float("inf"), float("inf"))
    P = (H + L + C) / 3.0
    R1 = 2 * P - L
    R2 = P + (H - L)
    R3 = H + 2 * (P - L)
    return (P, R1, R2, R3)


def fractal_swing_highs(highs: List[float],
                        window: int = 5) -> List[Tuple[int, float]]:
    out: List[Tuple[int, float]] = []
    for i in range(window, len(highs) - window):
        if highs[i] == max(highs[i - window:i + window + 1]):
            out.append((i, highs[i]))
    return out


def base_from_min_bbw(cs60: CandleSet) -> Tuple[float, float, float]:
    _, _, _, width = bb(cs60.closes, 20, 2.0)
    look = min(240, len(width))
    if look < 21:
        return (float("nan"), float("nan"), 0.0)
    idx_candidates = [
        (i, w) for i, w in enumerate(width[-look:]) if not math.isnan(w)
    ]
    if not idx_candidates:
        return (float("nan"), float("nan"), 0.0)
    idx_min_rel, _ = min(idx_candidates, key=lambda x: x[1])
    i = len(width) - look + idx_min_rel
    lo = max(0, i - 20)
    hi = min(len(cs60.highs), i + 20)
    if hi - lo < 5:
        return (float("nan"), float("nan"), 0.0)
    base_high = max(cs60.highs[lo:hi])
    base_low = min(cs60.lows[lo:hi])
    return (base_high, base_low, base_high - base_low)


def impulse_leg_60(cs60: CandleSet) -> Tuple[float, float, float, float]:
    swings = fractal_swing_highs(cs60.highs, 5)
    if len(swings) < 2:
        return (float("nan"), float("nan"), float("nan"), float("nan"))
    i_last, h_last = swings[-1]
    if i_last <= 0:
        return (float("nan"), float("nan"), float("nan"), float("nan"))
    l_slice = cs60.lows[:i_last + 1]
    if not l_slice:
        return (float("nan"), float("nan"), float("nan"), float("nan"))
    l_last = min(l_slice)
    leg = h_last - l_last
    if leg <= 0:
        return (float("nan"), float("nan"), float("nan"), float("nan"))
    fe127 = h_last + 0.272 * leg
    fe161 = h_last + 0.618 * leg
    return (l_last, h_last, fe127, fe161)


def detect_walls(depth: Dict[str, List[Tuple[float, float]]],
                 price: float,
                 pct: float = 0.01) -> Dict[str, List[Tuple[float, float]]]:
    out: Dict[str, List[Tuple[float, float]]] = {"bids": [], "asks": []}
    for side in ("bids", "asks"):
        levels = depth.get(side, [])
        if not levels:
            continue
        sizes = [s for _, s in levels]
        if not sizes:
            continue
        med = sorted(sizes)[len(sizes) // 2] if sizes else 0.0
        for p, s in levels:
            if med <= 0:
                continue
            rel = abs(p - price) / price
            if rel <= pct and s >= 2.0 * med:
                out[side].append((p, s))
    return out


# ---------------------- Fetch/parse helpers ---------------------------


def parse_ohlc_rows(rows: List[List[Any]]) -> CandleSet:
    times = [int(r[0]) for r in rows]
    highs = [float(r[2]) for r in rows]
    lows = [float(r[3]) for r in rows]
    closes = [float(r[4]) for r in rows]
    vols = [float(r[6]) for r in rows]
    return CandleSet(closes=closes,
                     highs=highs,
                     lows=lows,
                     volumes=vols,
                     times=times)


# ---------------------- Target Selection + Plan -----------------------


def build_plan_with_structure(pair: PairInfo, ask_price: float, cs15: CandleSet,
                              cs60: CandleSet, cs240: CandleSet,
                              depth: Dict[str, List[Tuple[float, float]]],
                              capital: float, fee: float) -> TradePlan:
    """
    Builds entry/stop/targets purely from structure; no % targets.
    Why: avoids arbitrary TPs; aligns to market structure + liquidity walls.
    """
    don_up_15, _ = donchian(cs15.highs, cs15.lows, 20)
    dc_high_15 = don_up_15[-1] if not math.isnan(
        don_up_15[-1]) else cs15.highs[-1]
    entry_raw = max(ask_price, dc_high_15 + 0.5 * pair.tick_size)
    entry = round_up_to_tick(entry_raw, pair.tick_size)

    base_high, base_low, base_range = base_from_min_bbw(cs60)
    if math.isnan(base_low):
        base_low = min(cs60.lows[-20:])
    stop = round_down_to_tick(base_low - 1.0 * pair.tick_size, pair.tick_size)

    P, R1, R2, R3 = daily_floor_pivots(cs60)

    resist: List[float] = []
    for cs in (cs15, cs60, cs240):
        swings = fractal_swing_highs(cs.highs, 5)
        resist.extend([h for _, h in swings if h > entry])
        up, _ = donchian(cs.highs, cs.lows, 20)
        if not math.isnan(up[-1]) and up[-1] > entry:
            resist.append(up[-1])
    resist_sorted = sorted(
        set(round_up_to_tick(r, pair.tick_size) for r in resist))

    l_last, h_last, fe127, fe161 = impulse_leg_60(cs60)

    walls = detect_walls(depth, ask_price, 0.01)
    ask_walls = sorted(walls.get("asks", []), key=lambda x: x[0])
    wall1 = ask_walls[0][0] if ask_walls else float("inf")

    cand1 = [
        x for x in
        [R1, (resist_sorted[0] if resist_sorted else float("inf")), wall1]
        if math.isfinite(x) and x > entry
    ]
    cand2 = [
        x for x in [
            R2, (resist_sorted[1] if len(resist_sorted) > 1 else float("inf")
                ), (entry +
                    base_range) if base_range > 0 else float("inf"), fe127
        ] if math.isfinite(x) and x > entry
    ]
    cand3 = [
        x for x in [
            R3, (resist_sorted[2] if len(resist_sorted) > 2 else float("inf")
                ), fe161
        ] if math.isfinite(x) and x > entry
    ]

    if not cand1:
        cand1 = [entry + 2 * pair.tick_size]
    if not cand2:
        cand2 = [
            max(cand1[0] + 2 * pair.tick_size,
                entry + max(base_range, 3 * pair.tick_size))
        ]
    if not cand3:
        cand3 = [
            max(cand2[0] + 2 * pair.tick_size,
                entry + 2 * max(base_range, 3 * pair.tick_size))
        ]

    tp1 = round_down_to_tick(min(cand1) - 1.0 * pair.tick_size, pair.tick_size)
    tp2 = round_down_to_tick(
        min(x for x in cand2 if x > tp1) - 1.0 * pair.tick_size, pair.tick_size)
    tp3 = round_down_to_tick(
        min(x for x in cand3 if x > tp2) - 1.0 * pair.tick_size, pair.tick_size)

    raw_units = max(capital / entry, pair.ordermin)
    steps = math.floor(raw_units / pair.lot_size)
    size_units = max(pair.lot_size, steps * pair.lot_size)

    notional_entry = size_units * entry
    notional_exit = size_units * tp1
    est_fees = (notional_entry + notional_exit) * fee

    def binding_reason(target_plus_tick: float,
                       candidates: List[Tuple[float, str]]) -> str:
        finite = [(v, name)
                  for v, name in candidates
                  if math.isfinite(v) and v > entry]
        if not finite:
            return "fallback"
        v, name = min(finite, key=lambda z: z[0])
        return f"{name}@{v:.8f}"

    tp_reasons = []
    tp_reasons.append(
        binding_reason(
            tp1 + pair.tick_size,
            [(R1, "R1"),
             (resist_sorted[0] if resist_sorted else float("inf"), "STRUCT1"),
             (wall1, "WALL1")]))
    tp_reasons.append(
        binding_reason(
            tp2 + pair.tick_size,
            [(R2, "R2"),
             (resist_sorted[1] if len(resist_sorted) > 1 else float("inf"),
              "STRUCT2"),
             ((entry + base_range) if base_range > 0 else float("inf"),
              "MEASURED"), (fe127, "FE1.272")]))
    tp_reasons.append(
        binding_reason(
            tp3 + pair.tick_size,
            [(R3, "R3"),
             (resist_sorted[2] if len(resist_sorted) > 2 else float("inf"),
              "STRUCT3"), (fe161, "FE1.618")]))

    return TradePlan(
        entry=entry,
        stop=stop,
        targets=[tp1, tp2, tp3],
        size_units=size_units,
        est_fees_usd=est_fees,
        rr_first=((tp1 - entry) / (entry - stop) if (entry > stop) else 0.0),
        roi_first_pct=((tp1 - entry) / entry - 2 * fee) * 100.0,
        rationale=[
            f"entry=max(ask,{dc_high_15:.8f}+0.5*tick)",
            f"stop=base_low({base_low:.8f})-1*tick",
            f"base_range={base_range:.8f}",
            f"pivots(R1,R2,R3)=({R1:.8f},{R2:.8f},{R3:.8f})",
            f"impulse(lo,hi,FE1.272,FE1.618)=({l_last:.8f},{h_last:.8f},{fe127:.8f},{fe161:.8f})"
        ],
        walls=walls,
        tp_reasons=tp_reasons)


# ---------------------- Optional Strategy: VCI/ATR --------------------

# VCI/ATR strategy knobs (simple & self-contained)
VCI_MAX = 0.55
ATR_FAST = 20
ATR_SLOW = 100
STOP_ATR_MULT = 0.75
TP1_ATR_MULT = 1.272
TP2_ATR_MULT = 2.618
RISK_PCT = 0.01  # 1% of capital_usd per trade


def _last_atr(cs: CandleSet, length: int) -> float:
    a = atr(cs.highs, cs.lows, cs.closes, length)
    return float(a[-1]) if a else 0.0


def _round_units_to_lot(pair: PairInfo, units: float) -> float:
    if pair.lot_size <= 0:
        return units
    steps = math.floor(units / pair.lot_size)
    return max(pair.lot_size, steps * pair.lot_size)


def _position_size_by_risk(capital_usd: float, entry: float, stop: float) -> float:
    risk_per_unit = abs(entry - stop)
    if risk_per_unit <= 0:
        return 0.0
    usd_risk = capital_usd * RISK_PCT
    return usd_risk / risk_per_unit


def build_plan_vci(pair: PairInfo, cs15: CandleSet, cs60: CandleSet,
                   capital_usd: float, fee: float) -> Optional[TradePlan]:
    """VCI (ATR fast/slow compression) plan.

    Entry: last 15m close
    Stop/TPs: ATR_fast based multiples
    Position size: risk-based (RISK_PCT of capital)
    """
    if len(cs60.closes) < (ATR_SLOW + 2) or len(cs15.closes) < 2:
        return None

    atr_fast = _last_atr(cs60, ATR_FAST)
    atr_slow = _last_atr(cs60, ATR_SLOW)
    if atr_fast <= 0 or atr_slow <= 0:
        return None

    compression = atr_fast / atr_slow
    if compression > VCI_MAX:
        return None

    entry = float(cs15.closes[-1])
    stop = entry - STOP_ATR_MULT * atr_fast
    tp1 = entry + TP1_ATR_MULT * atr_fast
    tp2 = entry + TP2_ATR_MULT * atr_fast

    # Round to Kraken increments
    entry = round_down_to_tick(entry, pair.tick_size)
    stop = round_down_to_tick(stop, pair.tick_size)
    tp1 = round_down_to_tick(tp1, pair.tick_size)
    tp2 = round_down_to_tick(tp2, pair.tick_size)

    units = _position_size_by_risk(capital_usd, entry, stop)
    units = _round_units_to_lot(pair, units)
    if units < pair.ordermin:
        return None

    notional_entry = units * entry
    notional_exit1 = units * tp1
    est_fees = (notional_entry + notional_exit1) * fee

    rr_first = (tp1 - entry) / (entry - stop) if (entry - stop) > 0 else 0.0
    roi_first_pct = ((tp1 - entry) / entry - 2 * fee) * 100.0 if entry > 0 else 0.0

    rationale = [
        f"VCI compression={compression:.3f} (fast={ATR_FAST}, slow={ATR_SLOW}, max={VCI_MAX})",
        f"ATR_fast={atr_fast:.10f} (1h candles)",
        f"risk sizing={RISK_PCT*100:.2f}% of capital",
    ]
    tp_reasons = ["TP1=FE1.272*ATR_fast", "TP2=FE2.618*ATR_fast", "TP3=TP2"]

    return TradePlan(
        entry=entry,
        stop=stop,
        targets=[tp1, tp2, tp2],
        size_units=units,
        est_fees_usd=est_fees,
        rr_first=rr_first,
        roi_first_pct=roi_first_pct,
        rationale=rationale,
        walls={"bids": [], "asks": []},
        tp_reasons=tp_reasons,
    )


def entry_payload(pair: PairInfo, plan: TradePlan, post_only: bool,
                  validate: bool) -> Dict[str, Any]:
    """Payload for AddOrder entry + attached SL. Why: centralizes flags."""
    data: Dict[str, Any] = {
        "pair": pair.altname,
        "type": "buy",
        "ordertype": "limit",
        "volume": f"{plan.size_units:.10f}",
        "price": f"{plan.entry:.10f}",
        "timeinforce": "GTC",
        "close[ordertype]": "stop-loss",
        "close[price]": f"{plan.stop:.10f}",
        "validate": bool(validate),
    }
    if post_only:
        data["oflags"] = "post"
    return data


def tp_payloads(pair: PairInfo, plan: TradePlan, thirds: bool,
                validate: bool) -> List[Dict[str, Any]]:
    vols = [plan.size_units / 3.0] * 3 if thirds else [plan.size_units]
    prices = plan.targets if thirds else [plan.targets[0]]
    payloads: List[Dict[str, Any]] = []
    for v, p in zip(vols, prices):
        steps = math.floor(v / pair.lot_size)
        v_adj = max(pair.lot_size, steps * pair.lot_size)
        payloads.append({
            "pair": pair.altname,
            "type": "sell",
            "ordertype": "limit",
            "volume": f"{v_adj:.10f}",
            "price": f"{p:.10f}",
            "timeinforce": "GTC",
            "reduce_only": True,
            "validate": bool(validate),
        })
    return payloads


# ---------------------- Guard (rate limit + retries) -------------------


@dataclass
class TokenBucket:
    rate_per_sec: float
    capacity: float
    tokens: float = 0.0
    last_ts: float = 0.0

    def __post_init__(self) -> None:
        self.tokens = self.capacity
        self.last_ts = time.monotonic()

    def acquire(self, cost: float = 1.0) -> None:
        while True:
            now = time.monotonic()
            elapsed = now - self.last_ts
            self.last_ts = now
            self.tokens = min(self.capacity,
                              self.tokens + elapsed * self.rate_per_sec)
            if self.tokens >= cost:
                self.tokens -= cost
                return
            needed = cost - self.tokens
            sleep_s = max(needed / max(self.rate_per_sec, 1e-9), 0.01)
            time.sleep(sleep_s)


@dataclass
class RetryPolicy:
    max_attempts: int = 6
    base_delay_s: float = 0.25
    max_delay_s: float = 8.0
    jitter_ratio: float = 0.25


def _is_rate_limit_error(exc: BaseException) -> bool:
    msg = str(exc).lower()
    return ("rate limit" in msg) or ("too many requests"
                                     in msg) or ("eapi:rate limit exceeded"
                                                 in msg) or ("429" in msg)


def _is_transient_network_error(exc: BaseException) -> bool:
    msg = str(exc).lower()
    return any(m in msg
               for m in ("timed out", "timeout", "temporarily unavailable",
                         "connection reset", "connection aborted",
                         "connection refused", "bad gateway",
                         "service unavailable", "gateway timeout"))


def _sleep_with_jitter(delay_s: float, jitter_ratio: float) -> None:
    jitter = delay_s * jitter_ratio
    time.sleep(max(0.0, delay_s + random.uniform(-jitter, jitter)))


class KrakenGuard:
    """Adds token-bucket limiting + backoff/jitter retries around client calls."""

    def __init__(self,
                 *,
                 limiter: TokenBucket,
                 policy: Optional[RetryPolicy] = None) -> None:
        self._limiter = limiter
        self._policy = policy or RetryPolicy()

    def call(self, fn, *, cost: float = 1.0):
        delay = self._policy.base_delay_s
        for attempt in range(1, self._policy.max_attempts + 1):
            self._limiter.acquire(cost=cost)
            try:
                return fn()
            except Exception as exc:
                retryable = _is_rate_limit_error(
                    exc) or _is_transient_network_error(exc)
                if not retryable or attempt >= self._policy.max_attempts:
                    raise
                if _is_rate_limit_error(exc):
                    delay = max(delay, 1.0)
                _sleep_with_jitter(delay, self._policy.jitter_ratio)
                delay = min(delay * 2.0, self._policy.max_delay_s)
        raise RuntimeError("Retry loop exhausted unexpectedly")


def make_default_guard() -> KrakenGuard:
    return KrakenGuard(limiter=TokenBucket(rate_per_sec=0.9, capacity=3.0),
                       policy=RetryPolicy(max_attempts=6,
                                          base_delay_s=0.25,
                                          max_delay_s=8.0,
                                          jitter_ratio=0.25))


# Guarded fetchers (reuse public client, but thru guard)


def g_ticker(guard: KrakenGuard, kpub: KrakenPublic,
             pair_altname: str) -> Tuple[float, float, float]:
    resp = guard.call(lambda: kpub.ticker(pair_altname), cost=1.0)
    info = resp.get(pair_altname)
    if not isinstance(info, Mapping):
        raise KrakenAPIError(
            f"Ticker payload missing pair key {pair_altname!r}")
    bid = float(info["b"][0])
    ask = float(info["a"][0])
    last = float(info["c"][0])
    return bid, ask, last


def g_depth(guard: KrakenGuard,
            kpub: KrakenPublic,
            pair_altname: str,
            *,
            count: int = 80) -> Dict[str, List[Tuple[float, float]]]:
    resp = guard.call(lambda: kpub.depth(pair_altname, count), cost=2.0)
    book = resp.get(pair_altname)
    if not isinstance(book, Mapping):
        raise KrakenAPIError(f"Depth payload missing pair key {pair_altname!r}")
    bids = [
        (float(pr), float(sz)) for pr, sz, *_ in (book.get("bids", []) or [])
    ]
    asks = [
        (float(pr), float(sz)) for pr, sz, *_ in (book.get("asks", []) or [])
    ]
    return {"bids": bids, "asks": asks}


def g_ohlc(guard: KrakenGuard, kpub: KrakenPublic, pair_altname: str, *,
           interval: int) -> CandleSet:
    resp = guard.call(lambda: kpub.ohlc(pair_altname, interval=interval),
                      cost=3.0)
    rows = resp.get(pair_altname)
    if rows is None:
        raise KrakenAPIError(f"OHLC payload missing pair key {pair_altname!r}")
    return parse_ohlc_rows(rows)


# ---------------------- Orchestration ---------------------------------


class Runner:
    """Scan → rank → select; then build plans; optional order placement."""

    def __init__(self, top_n: int, capital: float, fee: float,
                 logger: Logger) -> None:
        self.top_n = top_n
        self.capital = capital
        self.fee = fee
        self.logger = logger

    def first_pass(self, kpub: KrakenPublic,
                   pairs: List[PairInfo]) -> List[PairRuntime]:
        ranked: List[Tuple[PairInfo, float]] = []
        cache: Dict[str, PairRuntime] = {}
        for p in pairs:
            try:
                o15 = kpub.ohlc(p.altname, interval=TF_15)
                cs15 = parse_ohlc_rows(o15[p.altname])
                o60 = kpub.ohlc(p.altname, interval=TF_60)
                cs60 = parse_ohlc_rows(o60[p.altname])
                tk = kpub.ticker(p.altname)
                info = tk[p.altname]
                last = float(info["c"][0])
                bid = float(info["b"][0])
                ask = float(info["a"][0])
                depth_raw = kpub.depth(p.altname, 80)
                book = depth_raw[p.altname]
                bids = [(float(pr), float(sz))
                        for pr, sz, *_ in book.get("bids", [])]
                asks = [(float(pr), float(sz))
                        for pr, sz, *_ in book.get("asks", [])]
                depth = {"bids": bids, "asks": asks}
                a15 = atr(cs15.highs, cs15.lows, cs15.closes, 14)[-1]
                liq = safe_mean([
                    c * v for c, v in zip(cs15.closes[-60:], cs15.volumes[-60:])
                ]) if len(cs15.closes) >= 10 else 0.0
                score = (a15 / last if last > 0 else 0.0) * math.log1p(liq)
                ranked.append((p, score))
                cache[p.altname] = PairRuntime(
                    pair=p,
                    cs15=cs15,
                    cs60=cs60,
                    cs240=parse_ohlc_rows(
                        kpub.ohlc(p.altname, interval=TF_240)[p.altname]),
                    bid=bid,
                    ask=ask,
                    last=last,
                    depth=depth)
            except Exception as e:
                self.logger.warn(f"First-pass skip {p.altname}: {e}")
        ranked.sort(key=lambda x: x[1], reverse=True)
        return [
            cache[p.altname]
            for p, _ in ranked[:self.top_n]
            if p.altname in cache
        ]

    def _format_plan_lines(self, pr: PairRuntime, plan: TradePlan) -> List[str]:
        lines = []
        lines.append(
            f"{pr.pair.wsname}  last={pr.last:.8f}  bid={pr.bid:.8f}  ask={pr.ask:.8f}"
        )
        lines.append(
            f"ENTRY={plan.entry:.8f}  STOP={plan.stop:.8f}  TPs=[{plan.targets[0]:.8f}, {plan.targets[1]:.8f}, {plan.targets[2]:.8f}]  size={plan.size_units:.10f}"
        )
        lines.append(
            f"RR(first)={plan.rr_first:.3f}  ROI1%≈{plan.roi_first_pct:.2f}  estFees≈${plan.est_fees_usd:.2f}"
        )
        lines.append("TP reasons: " + " | ".join(plan.tp_reasons))
        if plan.walls.get("asks"):
            w = ", ".join(f"{p:.8f}x{s:.2f}" for p, s in plan.walls["asks"][:4])
        else:
            w = "(none)"
        lines.append(f"Ask walls: {w}")
        lines.extend("- " + r for r in plan.tp_reasons)
        return lines

    def deep_and_print(self,
                       kpub: KrakenPublic,
                       kprv: Optional[KrakenPrivate],
                       rts: List[PairRuntime],
                       place: bool,
                       place_tp: bool,
                       live: bool,
                       min_conf: Optional[float],
                       post_only: bool,
                       strategy: Literal["structure", "vci"] = "structure") -> None:
        """Refresh data (optionally live), build plans, print, and place orders if requested. Why: single pass for CLI."""
        guard = make_default_guard()
        for rt in rts:
            try:
                if live:
                    bid, ask, last = g_ticker(guard, kpub, rt.pair.altname)
                    depth = g_depth(guard, kpub, rt.pair.altname, count=80)
                    cs15 = g_ohlc(guard, kpub, rt.pair.altname, interval=TF_15)
                    cs60 = g_ohlc(guard, kpub, rt.pair.altname, interval=TF_60)
                    cs240 = g_ohlc(guard,
                                   kpub,
                                   rt.pair.altname,
                                   interval=TF_240)
                else:
                    bid, ask, last = rt.bid, rt.ask, rt.last
                    depth, cs15, cs60, cs240 = rt.depth, rt.cs15, rt.cs60, rt.cs240

                pr_live = PairRuntime(pair=rt.pair,
                                      cs15=cs15,
                                      cs60=cs60,
                                      cs240=cs240,
                                      bid=bid,
                                      ask=ask,
                                      last=last,
                                      depth=depth)

                if strategy == "vci":
                    plan = build_plan_vci(pair=pr_live.pair,
                                          cs15=cs15,
                                          cs60=cs60,
                                          capital_usd=self.capital,
                                          fee=self.fee)
                    if plan is None:
                        self.logger.debug(f"VCI: no setup for {pr_live.pair.wsname}")
                        continue
                else:
                    plan = build_plan_with_structure(pair=pr_live.pair,
                                                     ask_price=ask,
                                                     cs15=cs15,
                                                     cs60=cs60,
                                                     cs240=cs240,
                                                     depth=depth,
                                                     capital=self.capital,
                                                     fee=self.fee)

                for line in self._format_plan_lines(pr_live, plan):
                    print(line)

                if place and kprv is not None:
                    validate = not live
                    ep = entry_payload(pr_live.pair,
                                       plan,
                                       post_only=post_only,
                                       validate=validate)
                    try:
                        res_e = kprv.add_order(**ep)
                        txs = res_e.get("txid") or res_e.get("descr", {})
                        self.logger.info(
                            f"Entry placed ({'validate' if validate else 'live'}): {txs}"
                        )
                    except Exception as e:
                        self.logger.error(f"Entry add failed: {e}")

                    if place_tp:
                        for tp in tp_payloads(pr_live.pair,
                                              plan,
                                              thirds=True,
                                              validate=validate):
                            try:
                                res_t = kprv.add_order(**tp)
                                txs = res_t.get("txid") or res_t.get(
                                    "descr", {})
                                self.logger.info(
                                    f"TP placed ({'validate' if validate else 'live'}): {txs}"
                                )
                            except Exception as e:
                                self.logger.error(f"TP add failed: {e}")

                print("-" * 112)
            except Exception as e:
                self.logger.warn(f"Deep-pass skip {rt.pair.altname}: {e}")


# ---------------------- CLI -------------------------------------------


def build_cli() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description=
        "Kraken USD scanner/trader (ex-stables) with structure-based exits.")
    p.add_argument("--capital",
                   type=float,
                   default=CAPITAL_PER_TRADE,
                   help="Capital per trade in USD.")
    p.add_argument("--fee",
                   type=float,
                   default=TAKER_FEE,
                   help="Fee as decimal, e.g. 0.0026.")
    p.add_argument("--top-n",
                   type=int,
                   default=TOP_N,
                   help="Top-N selection from first pass.")
    p.add_argument("--verbose",
                   type=str,
                   default="INFO",
                   choices=["DEBUG", "INFO", "WARN", "ERROR"])
    p.add_argument("--symbols",
                   type=str,
                   default=None,
                   help="Comma-separated filter of Kraken altnames.")
    p.add_argument("--place-orders",
                   action="store_true",
                   help="Place ENTRY+SL (validate unless --live).")
    p.add_argument("--place-tp",
                   action="store_true",
                   help="Also place laddered TPs (equal thirds).")
    p.add_argument("--live",
                   action="store_true",
                   help="Live orders; omit for validate-only.")
    p.add_argument("--post-only",
                   action="store_true",
                   help="Post-only entry to avoid taker fees.")
    p.add_argument(
        "--strategy",
        type=str,
        default="structure",
        choices=["structure", "vci"],
        help="Plan builder to use: 'structure' (default) or 'vci' (ATR compression).",
    )
    p.add_argument("--min-confidence",
                   type=float,
                   default=None,
                   help="Reserved; not used in structure TPs.")
    p.add_argument("--secrets",
                   action="store_true",
                   help="Enable loading secrets.json from default locations")

    p.add_argument("--secrets-path",
                   type=str,
                   default="secrets.json",
                   help="Explicit path to secrets.json")
    p.add_argument("--mode",
                   choices=["pro", "sync"],
                   default="pro",
                   help="Run mode: 'pro' = structured scanner/trader (default), 'sync' = iOS-style multi-TF scorer")
    return p


def parse_symbols_filter(s: Optional[str]) -> Optional[List[str]]:
    if not s:
        return None
    return [x.strip().upper() for x in s.split(",") if x.strip()]


def main(argv: Optional[List[str]] = None) -> None:
    args = build_cli().parse_args(argv)
    logger = Logger(args.verbose)
    # Mode switch: keep both scanners in a single file.
    if getattr(args, 'mode', 'pro') == 'sync':
        sync_main()
        return

    http_pub = HTTP(PUB_BASE,
                    timeout=HTTP_TIMEOUT,
                    retries=HTTP_RETRIES,
                    backoff=HTTP_BACKOFF,
                    logger=logger)
    kpub = KrakenPublic(http_pub, logger)
    kprv: Optional[KrakenPrivate] = None
    secrets = load_secrets(args.secrets_path if args.secrets else None, logger)
    if secrets:
        http_prv = HTTP(PRV_BASE,
                        timeout=HTTP_TIMEOUT,
                        retries=HTTP_RETRIES,
                        backoff=HTTP_BACKOFF,
                        logger=logger)
        kprv = KrakenPrivate(http_prv, secrets["api_key"],
                             secrets["api_secret"], logger)

    pairs = kpub.list_usd_pairs()
    only = parse_symbols_filter(args.symbols)
    if only:
        pairs = [
            p for p in pairs if p.altname.upper() in only or
            p.wsname.replace("/", "").upper() in only
        ]
        logger.info(f"Filter → {len(pairs)} pairs.")
    logger.info(f"Scanning {len(pairs)} USD pairs (ex-stables/fiat base).")

    runner = Runner(top_n=args.top_n,
                    capital=args.capital,
                    fee=args.fee,
                    logger=logger)
    selected_runtimes = runner.first_pass(kpub, pairs)
    print("#" * 112)
    print("Selected (first pass):")
    print("#" * 112)
    for rt in selected_runtimes:
        print(f"- {rt.pair.wsname}")
    print("#" * 112)

    if args.place_orders:
        logger.info(f"Looping every {SECOND_PASS_INTERVAL_S}s. Ctrl-C to exit.")
        try:
            while True:
                time.sleep(SECOND_PASS_INTERVAL_S)
                runner.deep_and_print(kpub,
                                      kprv,
                                      selected_runtimes,
                                      place=args.place_orders,
                                      place_tp=args.place_tp,
                                      live=args.live,
                                      min_conf=args.min_confidence,
                                      post_only=args.post_only,
                                      strategy=args.strategy)
        except KeyboardInterrupt:
            logger.info("Manual shutdown.")





# ======================================================================
# SYNC SCANNER (embedded from zeus_sync_kraken_scanner_v4)
# ======================================================================

# ============================================================
# File: ios/zeus_sync_kraken_scanner.py
# Platform: Pythonista for iOS (CPython 3.x)
# Deps: built-in + requests (available on Pythonista); pytest only for tests.
# ============================================================
import sys as _sys
import time as _time
import json as _json
import threading as _threading
import statistics as _stats
import os as _os
import base64 as _b64
import hmac as _hmac
import hashlib as _hashlib
import math as _math

from dataclasses import dataclass as _dataclass, field as _field
from typing import Any as _Any, Dict as _Dict, List as _List, Optional as _Optional, Tuple as _Tuple

try:
    import requests as _requests
except Exception:
    _requests = None
import urllib.request as _ulrq
import urllib.parse as _urlp

_STABLE_BASES = {"USD", "USDT", "USDC", "DAI", "TUSD", "GUSD", "USDP", "BUSD", "EURS", "EURT"}

# ---------- Secrets loading ----------

@_dataclass
class _Secrets:
    kraken_key: _Optional[str] = None
    kraken_secret: _Optional[str] = None
    telegram_token: _Optional[str] = None
    telegram_chat_id: _Optional[str] = None

    @property
    def has_kraken(self) -> bool:
        return bool(self.kraken_key and self.kraken_secret)


def _load_secrets(paths: _Optional[_List[str]] = None) -> _Secrets:
    """Load 'secrets.json' in the style shown by the user; fall back to env vars.
    Why: single source of truth for credentials, and works on iOS (Pythonista) or desktop."""
    if paths is None:
        script_dir = _os.path.dirname(_os.path.abspath(__file__)) if "__file__" in globals() else _os.getcwd()
        py_docs = _os.path.expanduser("~/Documents")
        paths = [
            _os.path.join(_os.getcwd(), "secrets.json"),
            _os.path.join(script_dir, "secrets.json"),
            _os.path.join(py_docs, "secrets.json"),
        ]

    data: _Dict[str, _Any] = {}
    for p in paths:
        try:
            if _os.path.isfile(p):
                with open(p, "r", encoding="utf-8") as f:
                    data = _json.load(f)
                break
        except Exception:
            data = {}

    kr = data.get("kraken", {}) if isinstance(data, dict) else {}
    tg = data.get("telegram", {}) if isinstance(data, dict) else {}

    key = _os.getenv("KRAKEN_API_KEY", kr.get("api_key") or kr.get("key"))
    sec = _os.getenv("KRAKEN_API_SECRET", kr.get("api_secret") or kr.get("secret"))

    return _Secrets(
        kraken_key=key,
        kraken_secret=sec,
        telegram_token=tg.get("bot_token"),
        telegram_chat_id=tg.get("chat_id"),
    )

# ---------- Config ----------

@_dataclass
class _Risk:
    name: str
    entry_buffer: float
    stop_atr_mult: float
    tp_multipliers: _Tuple[float, float]
    score_weights: _Tuple[float, float, float]


_RPRESETS = {
    "aggressive":   _Risk("aggressive",   1.0005, 0.15, (1.7, 2.5), (0.55, 0.30, 0.15)),
    "moderate":     _Risk("moderate",     1.0010, 0.25, (2.0, 3.0), (0.50, 0.30, 0.20)),
    "conservative": _Risk("conservative", 1.0015, 0.40, (2.5, 3.5), (0.45, 0.35, 0.20)),
}

@_dataclass
class _Cfg:
    base_url: str = "https://api.kraken.com/0/public"
    private_url: str = "https://api.kraken.com/0/private"
    intervals: _List[int] = _field(default_factory=lambda: [5, 15, 60, 240, 1440])
    ohlc_lookback: int = 500
    depth_levels: int = 100
    top_daytrade: int = 10
    top_scalp: int = 8
    deep_loop_secs: int = 600
    rate_limit_per_sec: float = 1.2
    timeout: float = 15.0
    max_retries: int = 4
    backoff_base: float = 0.75
    verbose: bool = True
    json_snapshots: bool = True
    json_path: str = "kraken_scan_snapshots.jsonl"
    max_pairs: _Optional[int] = None
    threads: int = 8
    risk_preset: str = "moderate"


CFG2 = _Cfg()

def _now(): return _time.strftime("%Y-%m-%d %H:%M:%S", _time.localtime())
def _clamp(v, lo, hi): return max(lo, min(hi, v))
def _pct(a, b): return 0.0 if b == 0 else 100.0 * (a - b) / b
def _safe_std(seq):
    if not seq or len(seq) < 2: return 0.0
    try:
        return _stats.stdev(seq)
    except Exception:
        return 0.0
def _last(values, default=0.0): return values[-1] if values else default
def _gm_time(ts): return _time.gmtime(int(ts))  # UTC
def _day_key(ts): 
    t = _gm_time(ts); return (t.tm_year, t.tm_yday)

# ---------- HTTP (public + private) ----------

class _Rate:
    def __init__(self, mps: float):
        self.iv = 1.0 / mps
        self._lock = _threading.Lock()
        self._next = 0.0

    def wait(self):
        with self._lock:
            now = _time.monotonic()
            if now < self._next:
                _time.sleep(self._next - now)
            self._next = _time.monotonic() + self.iv


class _Http:
    def __init__(self, base_public: str, api_key: _Optional[str] = None, api_secret: _Optional[str] = None,
                 base_private: _Optional[str] = None):
        self.base = base_public.rstrip("/")
        self.base_priv = (base_private or CFG2.private_url).rstrip("/")
        self.rl = _Rate(CFG2.rate_limit_per_sec)
        self.api_key = api_key
        self.api_secret = api_secret

    def get(self, path: str, params: _Optional[_Dict[str, _Any]] = None) -> _Dict[str, _Any]:
        url = f"{self.base}{path}"
        qs = ("?" + _urlp.urlencode(params)) if params else ""
        full = url + qs
        last = None
        for a in range(1, CFG2.max_retries + 1):
            self.rl.wait()
            try:
                if _requests:
                    r = _requests.get(full, timeout=CFG2.timeout)
                    if r.status_code >= 500:
                        raise RuntimeError(f"HTTP {r.status_code}")
                    data = r.json()
                else:
                    with _ulrq.urlopen(full, timeout=CFG2.timeout) as rr:
                        data = _json.loads(rr.read().decode("utf-8"))
                if isinstance(data, dict) and data.get("error"):
                    txt = ";".join(data["error"])
                    if "EAPI:Rate limit" in txt or "temporar" in txt.lower():
                        raise RuntimeError(txt)
                    raise ValueError(f"Kraken API error: {txt}")
                return data
            except Exception as e:
                last = e
                if a < CFG2.max_retries:
                    _time.sleep(CFG2.backoff_base * (2 ** (a - 1)))
                else:
                    raise RuntimeError(f"GET failed {full}: {e}") from e
        raise last  # pragma: no cover

    def post_private(self, method: str, data: _Optional[_Dict[str, _Any]] = None) -> _Dict[str, _Any]:
        """Kraken private request signing."""
        if not (self.api_key and self.api_secret):
            raise RuntimeError("Kraken API key/secret not loaded. Provide secrets.json or env vars.")

        data = dict(data or {})
        nonce = str(int(_time.time() * 1000))
        data["nonce"] = nonce

        postdata = _urlp.urlencode(data)
        uri_path = f"/0/private/{method}"
        encoded = (nonce + postdata).encode()
        sha256 = _hashlib.sha256(encoded).digest()
        message = uri_path.encode() + sha256
        secret = _b64.b64decode(self.api_secret)
        sig = _b64.b64encode(_hmac.new(secret, message, _hashlib.sha512).digest()).decode()

        url = f"{self.base_priv}/{method}"
        headers = {
            "API-Key": self.api_key,
            "API-Sign": sig,
            "User-Agent": "ZeusKrakenScanner/Pythonista"
        }

        last = None
        for a in range(1, CFG2.max_retries + 1):
            self.rl.wait()
            try:
                if _requests:
                    r = _requests.post(url, headers=headers, data=postdata, timeout=CFG2.timeout)
                    if r.status_code >= 500:
                        raise RuntimeError(f"HTTP {r.status_code}")
                    data = r.json()
                else:
                    req = _ulrq.Request(url, data=postdata.encode(), headers=headers, method="POST")
                    with _ulrq.urlopen(req, timeout=CFG2.timeout) as rr:
                        data = _json.loads(rr.read().decode("utf-8"))
                if isinstance(data, dict) and data.get("error"):
                    txt = ";".join(data["error"])
                    if "EAPI:Rate limit" in txt or "temporar" in txt.lower():
                        raise RuntimeError(txt)
                    raise ValueError(f"Kraken API error: {txt}")
                return data
            except Exception as e:
                last = e
                if a < CFG2.max_retries:
                    _time.sleep(CFG2.backoff_base * (2 ** (a - 1)))
                else:
                    raise RuntimeError(f"POST failed {url}: {e}") from e
        raise last  # pragma: no cover

# ---------- Indicators ----------

def _rolling(seq, n):
    if n <= 0 or n > len(seq): return []
    out = []
    buf = []
    for x in seq:
        buf.append(x)
        if len(buf) > n: buf.pop(0)
        if len(buf) == n: out.append(buf[:])
    return out

def _sma(v, n):
    if n <= 0 or len(v) < n: return []
    out = []
    s = sum(v[:n]); out.append(s / n)
    for i in range(n, len(v)):
        s += v[i] - v[i - n]; out.append(s / n)
    return out

def _ema(v, n):
    if n <= 0 or len(v) < n: return []
    k = 2.0 / (n + 1.0); out = []
    m = sum(v[:n]) / n; out.append(m)
    for x in v[n:]:
        m = x * k + m * (1.0 - k); out.append(m)
    return out

def _rsi(v, n=14):
    if len(v) < n + 1: return []
    g = []; l = []
    for i in range(1, n + 1):
        d = v[i] - v[i - 1]; g.append(max(0.0, d)); l.append(max(0.0, -d))
    ag = sum(g) / n; al = sum(l) / n; rsis = []
    for i in range(n + 1, len(v)):
        d = v[i] - v[i - 1]; gain = max(0.0, d); loss = max(0.0, -d)
        ag = (ag * (n - 1) + gain) / n; al = (al * (n - 1) + loss) / n
        rs = float("inf") if al == 0 else ag / al
        rsis.append(100.0 - (100.0 / (1.0 + rs)))
    return rsis

def _tr(h, l, c):
    out = []
    for i in range(len(c)):
        if i == 0: out.append(h[i] - l[i])
        else: out.append(max(h[i] - l[i], abs(h[i] - c[i - 1]), abs(l[i] - c[i - 1])))
    return out

def _atr(h, l, c, n=14):
    trs = _tr(h, l, c)
    if len(trs) < n: return []
    first = sum(trs[:n]) / n; out = [first]
    for t in trs[n:]:
        prev = out[-1]; out.append((prev * (n - 1) + t) / n)
    return out

def _macd(v, fast=12, slow=26, sig=9):
    if len(v) < slow + sig: return [], [], []
    ef = _ema(v, fast); es = _ema(v, slow)
    if not ef or not es: return [], [], []
    L = min(len(ef), len(es)); ef = ef[-L:]; es = es[-L:]
    line = [a - b for a, b in zip(ef, es)]
    signal = _ema(line, sig)
    if not signal: return [], [], []
    line = line[-len(signal):]
    hist = [a - b for a, b in zip(line, signal)]
    return line, signal, hist

def _boll(v, n=20, k=2.0):
    if len(v) < n: return [], [], []
    mids = _sma(v, n); m, u, l = [], [], []
    for i, win in enumerate(_rolling(v, n)):
        sd = _safe_std(win); mid = mids[i]; m.append(mid); u.append(mid + k * sd); l.append(mid - k * sd)
    return m, u, l

def _kelt(h, l, c, n_ma=20, a_mult=1.5):
    if len(c) < n_ma: return [], [], []
    basis = _ema(c, n_ma); atrs = _atr(h, l, c, n_ma)
    L = min(len(basis), len(atrs)); basis, atrs = basis[-L:], atrs[-L:]
    up = [b + a_mult * a for b, a in zip(basis, atrs)]; lo = [b - a_mult * a for b, a in zip(basis, atrs)]
    return basis, up, lo

def _don(h, l, n=20):
    if len(h) < n: return [], []
    highs = [max(win) for win in _rolling(h, n)]
    lows = [min(win) for win in _rolling(l, n)]
    return highs, lows

def _adx(h, l, c, n=14):
    if len(c) < n + 1: return []
    dmp, dmm, trl = [], [], []
    for i in range(1, len(c)):
        up = h[i] - h[i - 1]; dn = l[i - 1] - l[i]
        dmp.append(up if (up > dn and up > 0) else 0.0)
        dmm.append(dn if (dn > up and dn > 0) else 0.0)
        trl.append(max(h[i] - l[i], abs(h[i] - c[i - 1]), abs(l[i] - c[i - 1])))
    def sm(series, n):
        if len(series) < n: return []
        first = sum(series[:n]); out = [first]
        for v in series[n:]: out.append(out[-1] - (out[-1] / n) + v)
        return out
    trn = sm(trl, n); dpp = sm(dmp, n); dmmn = sm(dmm, n)
    if not trn or not dpp or not dmmn: return []
    dip = [100.0 * (dp / tr) if tr else 0.0 for dp, tr in zip(dpp, trn)]
    dim = [100.0 * (dm / tr) if tr else 0.0 for dm, tr in zip(dmmn, trn)]
    dx = [100.0 * abs(p - m) / (p + m) if (p + m) else 0.0 for p, m in zip(dip, dim)]
    if len(dx) < n: return []
    out = []; first = sum(dx[:n]) / n; out.append(first)
    for v in dx[n:]: out.append((out[-1] * (n - 1) + v) / n)
    return out

def _lrs(v, n, use_log=False):
    if len(v) < n: return []
    x = list(range(n)); xm = sum(x) / n; denom = sum((xi - xm) ** 2 for xi in x) or 1.0; out = []
    for i in range(n, len(v) + 1):
        seg = v[i - n:i]
        y = [(_math.log(max(1e-12, z)) if use_log else z) for z in seg]
        ym = sum(y) / n
        num = sum((xi - xm) * (yi - ym) for xi, yi in zip(x, y))
        out.append(num / denom)
    return out

def _percent_rank(series: _List[float], window: int) -> float:
    """Return percentile rank of last element within last 'window' points [0..1]."""
    if not series: return 0.5
    w = series[-window:] if len(series) >= window else series[:]
    x = w[-1]
    count = sum(1 for v in w if v <= x)
    return count / max(1, len(w))

# ---------- Models ----------

@_dataclass
class _Pair: api_name: str; wsname: str; base: str; quote: str

@_dataclass
class _TF:
    interval: int
    times: _List[int]
    closes: _List[float]
    highs: _List[float]
    lows: _List[float]
    volumes: _List[float]
    vwaps: _List[float]

@_dataclass
class _Feat:
    interval: int
    ema20: float; ema50: float; ema200: float
    rsi14: float; macdh: float; macd_slope: float; adx14: float
    atrpct: float; atrpct_pr: float
    squeeze: float; squeeze_pr: float
    nearres: float
    slope_log: float
    rvol: float
    ma_stack: float
    vwap_pos: float

@_dataclass
class _Scores: pair: _Pair; tf: _Dict[int, _Feat]; pre: float; day: float; scalp: float; liq: float

@_dataclass
class _Deep:
    pair: _Pair; last: float; atr: float; entry: float; stop: float; tp1: float; tp2: float; rr1: float; rr2: float; roi: float; conf: float; reason: str
    walls: _Dict[str, _List[_Tuple[float, float, float]]]; timelines: str; perf: float

# ---------- Kraken wrappers ----------

def _discover(http: _Http) -> _List[_Pair]:
    data = http.get("/AssetPairs"); res = data.get("result", {}); out = []
    for api, meta in res.items():
        ws = meta.get("wsname") or meta.get("altname") or api
        if "/" not in ws: continue
        b, q = ws.split("/", 1)
        if q.upper() != "USD": continue
        if b.upper() in _STABLE_BASES: continue
        out.append(_Pair(api, ws, b.upper(), q.upper()))
    if CFG2.max_pairs: out = out[:CFG2.max_pairs]
    print(f"[{_now()}] Discovered {len(out)} USD pairs (ex-stables)."); return out

def _ohlc(http: _Http, api_name: str, interval: int) -> _List[_List[_Any]]:
    data = http.get("/OHLC", {"pair": api_name, "interval": interval})
    res = data.get("result", {})
    for k, v in res.items():
        if isinstance(v, list): return v[-CFG2.ohlc_lookback:]
    return []

def _depth(http: _Http, api_name: str, count: int) -> _Dict[str, _Any]:
    data = http.get("/Depth", {"pair": api_name, "count": count})
    res = data.get("result", {})
    for k, v in res.items():
        if isinstance(v, dict): return v
    return {"bids": [], "asks": []}

def _frame(http: _Http, p: _Pair, intervals: _List[int]) -> _Dict[int, _TF]:
    out = {}
    for iv in intervals:
        rows = _ohlc(http, p.api_name, iv)
        t, c, h, l, v, w = [], [], [], [], [], []
        for r in rows:
            try:
                # Kraken: [time, open, high, low, close, vwap, volume, count]
                t.append(int(r[0])); h.append(float(r[2])); l.append(float(r[3])); c.append(float(r[4])); w.append(float(r[5])); v.append(float(r[6]))
            except Exception:
                pass
        out[iv] = _TF(iv, t[-CFG2.ohlc_lookback:], c[-CFG2.ohlc_lookback:], h[-CFG2.ohlc_lookback:], l[-CFG2.ohlc_lookback:], v[-CFG2.ohlc_lookback:], w[-CFG2.ohlc_lookback:])
    return out

# ---------- Feature building ----------

def _session_vwap(times: _List[int], bar_vwaps: _List[float], vols: _List[float]) -> float:
    """Anchored session VWAP for the UTC day of the last bar using per-bar VWAP×Vol."""
    if not times or not bar_vwaps or not vols: return _last(bar_vwaps)
    last_key = _day_key(times[-1])
    num = 0.0; den = 0.0
    for i in range(len(times) - 1, -1, -1):
        if _day_key(times[i]) != last_key: break
        vi = vols[i]; wi = bar_vwaps[i]
        num += wi * vi; den += vi
    return num / den if den > 0 else _last(bar_vwaps)

def _feat(tf: _TF) -> _Optional[_Feat]:
    t, c, h, l, v, w = tf.times, tf.closes, tf.highs, tf.lows, tf.volumes, tf.vwaps
    if len(c) < 220: return None

    ema20 = _ema(c, 20); ema50 = _ema(c, 50); ema200 = _ema(c, 200)
    rsi = _rsi(c, 14)
    _, _, hist = _macd(c); adx = _adx(h, l, c)
    atr = _atr(h, l, c, 14)

    last_close = c[-1]; last_atr = _last(atr)
    atrpct_series = [(a / p) * 100.0 if p else 0.0 for a, p in zip(atr[-len(c):], c[-len(atr):])] if atr else []
    atrpct = (last_atr / last_close) * 100.0 if last_atr and last_close else 0.0
    atrpct_pr = _percent_rank(atrpct_series, 180) if atrpct_series else 0.5

    # Squeeze series from BB width vs KC width
    m_b, bu, bl = _boll(c, 20, 2.0); m_k, ku, kl = _kelt(h, l, c, 20, 1.5)
    squeeze_ratio, squeeze_pr = 999.0, 0.0
    if bu and bl and ku and kl:
        L = min(len(bu), len(bl), len(ku), len(kl))
        bbw = [u - d for u, d in zip(bu[-L:], bl[-L:])]
        kw = [(u - d) if (u - d) != 0 else 1e-9 for u, d in zip(ku[-L:], kl[-L:])]
        ratios = [max(b/k, 0.0) for b, k in zip(bbw, kw)]
        squeeze_ratio = ratios[-1]
        # Low BBW => low percentile; invert so 1.0 = tight
        squeeze_pr = 1.0 - _percent_rank(bbw, min(120, len(bbw))) if bbw else 0.0

    # Near resistance in ATR units
    donh, _ = _don(h, l, 20); near = 0.0
    if donh and last_atr:
        hi = donh[-1]
        gap_atr = (hi - last_close) / max(1e-9, last_atr)
        near = _clamp(1.0 - _clamp(gap_atr, 0.0, 1.5) / 1.5, 0.0, 1.0)

    # RVOL: adjacent windows
    look = 20
    if len(v) >= 2 * look:
        recent = sum(v[-look:]) / look
        prior = (sum(v[-2 * look:-look]) / look) or 1e-9
        rvol = recent / prior
    else:
        rvol = 1.0

    # Log-price slope (scale-robust)
    slope_log = _last(_lrs(c, 50, use_log=True))

    # EMA stack score
    e20, e50, e200 = _last(ema20), _last(ema50), _last(ema200)
    hits = 0
    hits += 1 if last_close >= e20 else 0
    hits += 1 if e20 >= e50 else 0
    hits += 1 if e50 >= e200 else 0
    hits += 1 if last_close >= e200 else 0
    ma_stack = hits / 4.0

    # VWAP position using anchored session vwap (UTC day)
    session_vwap = _session_vwap(t, w, v)
    vwap_pos = 1.0 if last_close >= session_vwap else 0.0

    # MACD slope over last 5 points (rising momentum)
    macd_slope = 0.0
    if hist and len(hist) >= 6:
        macd_slope = hist[-1] - hist[-6]

    return _Feat(
        tf.interval,
        e20, e50, e200,
        _last(rsi), _last(hist), macd_slope, _last(adx),
        atrpct, atrpct_pr,
        squeeze_ratio, squeeze_pr,
        near,
        slope_log,
        rvol,
        ma_stack,
        vwap_pos
    )

def _z(v, lo, hi): return 0.0 if hi == lo else _clamp((v - lo) / (hi - lo), 0.0, 1.0)

# ---------- Scoring ----------

def _score_pre(tf: _Dict[int, _Feat], rp: _Risk) -> float:
    t60, t240 = tf.get(60), tf.get(240)
    if not t60 or not t240: return 0.0
    s = 0.0
    # Tight squeeze (percentile) on 1h/4h
    s += (t60.squeeze_pr * 0.22 + t240.squeeze_pr * 0.22)
    # Near breakout (ATR-normalized)
    s += (t60.nearres * 0.18 + t240.nearres * 0.18)
    # Positive log drift
    s += _z(t60.slope_log, -0.004, 0.015) * 0.10 + _z(t240.slope_log, -0.004, 0.015) * 0.10
    # MACD hist level + slope
    s += _z(t60.macdh, -0.10, 0.25) * 0.06 + _z(t240.macdh, -0.10, 0.25) * 0.06
    s += _z(t60.macd_slope, -0.05, 0.10) * 0.04 + _z(t240.macd_slope, -0.05, 0.10) * 0.04
    # Structure
    s += (t60.ma_stack * 0.04 + t240.ma_stack * 0.04)
    if rp.name == "conservative": s *= 0.92
    return _clamp(s * 100.0, 0.0, 100.0)

def _score_day(tf: _Dict[int, _Feat], rp: _Risk) -> float:
    t5, t15, t60 = tf.get(5), tf.get(15), tf.get(60)
    if not (t5 and t15 and t60): return 0.0
    s = 0.0

    def bias(t: _Feat):
        b = 0.0
        b += 0.5 if t.rsi14 >= 52 else 0.0
        b += 0.5 if t.ma_stack >= 0.75 else 0.0
        return b

    s += (bias(t5) + bias(t15) + bias(t60)) / 3.0 * 38.0

    for t in (t5, t15, t60):
        s += (1.0 - abs((t.adx14 - 27.5) / 17.5)) * 9.0
        s += _z(t.macdh, -0.10, 0.30) * 6.0
        s += t.atrpct_pr * 6.0  # regime-aware volatility
        s += (t.vwap_pos * 3.0)

    if rp.name == "aggressive": s *= 1.03
    if rp.name == "conservative": s *= 0.97
    return _clamp(s, 0.0, 100.0)

def _score_scalp(tf: _Dict[int, _Feat]) -> float:
    t5, t15 = tf.get(5), tf.get(15)
    if not (t5 and t15): return 0.0
    s = 0.0
    for t in (t5, t15):
        s += (1.0 - abs((t.atrpct - 1.0) / 0.9)) * 22.0
        s += _z(t.rvol, 0.8, 1.8) * 12.0
        s += (t.vwap_pos * 6.0)
        s += (1.0 - abs((t.rsi14 - 50.0) / 25.0)) * 6.0
        s += _z(t.slope_log, -0.004, 0.015) * 4.0
    return _clamp(s, 0.0, 100.0)

# ---------- Aggregation ----------

def _compute_scores(p: _Pair, frames: _Dict[int, _TF], rp: _Risk) -> _Scores:
    feats: _Dict[int, _Feat] = {}
    for iv, fr in frames.items():
        f = _feat(fr)
        if f: feats[iv] = f

    # Dollar-liquidity on 60m: mean(VWAP*Vol) last 24 bars
    liq = 0.0
    t60 = frames.get(60)
    if t60 and t60.vwaps and t60.volumes:
        n = min(24, len(t60.vwaps))
        pv = [t60.vwaps[-i] * t60.volumes[-i] for i in range(1, n + 1)]
        liq = sum(pv) / n if pv else 0.0

    pre = _score_pre(feats, rp); day = _score_day(feats, rp); sc = _score_scalp(feats)
    return _Scores(p, feats, pre, day, sc, liq)

# ---------- Orderbook ----------

def _walls(depth: _Dict[str, _Any]):
    out = {"bids": [], "asks": []}
    for side in ("bids", "asks"):
        levels = depth.get(side, [])
        parsed = [(float(p), float(v)) for p, v, *_ in levels]
        total = sum(v for _, v in parsed) or 1.0
        rows = []; cum = 0.0
        for p, v in parsed:
            cum += v; rows.append((p, v, cum / total))
        out[side] = sorted(rows, key=lambda x: x[1], reverse=True)[:3]
    return out

def _ob_imbalance(depth: _Dict[str, _Any]) -> float:
    """Orderbook imbalance in [-1..1]: (bid_vol - ask_vol) / (bid_vol + ask_vol)."""
    try:
        bv = sum(float(v[1]) for v in depth.get("bids", []))
        av = sum(float(v[1]) for v in depth.get("asks", []))
        tot = bv + av
        return (bv - av) / tot if tot > 0 else 0.0
    except Exception:
        return 0.0

# ---------- Deep analysis ----------

def _deep_from_frames(p: _Pair, frames: _Dict[int, _TF], depth: _Dict[str, _Any], base: _Tuple[float, float, float], rp: _Risk) -> _Optional[_Deep]:
    t60 = frames.get(60); t240 = frames.get(240)
    if not (t60 and t240) or not t60.closes: return None

    last = t60.closes[-1]
    a = _atr(t60.highs, t60.lows, t60.closes, 14); at = _last(a) or 1e-9
    dh, dl = _don(t60.highs, t60.lows, 20); br = dh[-1] if dh else last * 1.01
    entry = max(last, br * rp.entry_buffer)

    sl_anchor = dl[-1] if dl else last * 0.98
    stop = min(sl_anchor - rp.stop_atr_mult * at, last - 0.5 * at)  # avoid pathological above-last-low
    risk = entry - stop if entry > stop else max(0.002 * last, 0.5 * at)

    tp1 = entry + rp.tp_multipliers[0] * risk; tp2 = entry + rp.tp_multipliers[1] * risk
    rr1 = (tp1 - entry) / risk if risk else 0.0; rr2 = (tp2 - entry) / risk if risk else 0.0
    roi = _pct(tp1, entry)

    feats: _Dict[int, _Feat] = {}
    for k in (5, 15, 60, 240):
        if k in frames:
            f = _feat(frames[k])
            if f: feats[k] = f

    # Confidence: RSI/MACD/ADX + structure + anchored VWAP + orderbook imbalance
    conf = 0.0
    for f in feats.values():
        conf += (1.0 if f.rsi14 >= 52 else 0.0)
        conf += (1.0 if f.macdh >= 0 else 0.0)
        conf += (1.0 - abs((f.adx14 - 26.0) / 30.0))
        conf += f.ma_stack * 0.8
        conf += f.vwap_pos * 0.4
        conf += _z(f.macd_slope, -0.05, 0.10) * 0.6
    conf /= max(1.0, len(feats) * 4.6)
    obi = _ob_imbalance(depth)
    conf = _clamp((conf + _z(obi, -0.25, 0.25) * 0.15) * 100.0, 0.0, 100.0)

    reasons = []
    if dh and last >= 0.98 * dh[-1]: reasons.append("price near 20-high")
    _, _, h240 = _macd(t240.closes)
    if _last(h240) > 0: reasons.append("positive MACD hist (4h)")
    f60 = _feat(t60)
    if f60 and f60.squeeze < 1.0: reasons.append("volatility squeeze")
    if f60 and 20 <= f60.adx14 <= 35: reasons.append("trend strength sweet-spot")
    if f60 and f60.ma_stack >= 0.75: reasons.append("bullish EMA stack")
    if f60 and f60.vwap_pos >= 1.0: reasons.append("above anchored VWAP")
    if abs(obi) >= 0.1: reasons.append("orderbook imbalance " + ("bids>asks" if obi > 0 else "asks>bids"))
    if not reasons: reasons.append("balanced setup")

    wy = rp.score_weights
    perf = _clamp(wy[0] * base[1] + wy[1] * base[0] + wy[2] * base[2], 0.0, 100.0)
    return _Deep(p, last, at, entry, stop, tp1, tp2, rr1, rr2, roi, conf, ", ".join(reasons), _walls(depth), "Scalp: 30–120m | Intraday: 2–8h | Swing: 1–3d", perf)

# ---------- Printing & snapshots ----------

def _print_header(t): print("\n" + "=" * 112 + f"\n{t} @ {_now()}\n" + "=" * 112)

def _print_scores(s: _Scores):
    tf = s.tf; fmt = lambda v: f"{v:6.2f}"
    print(f"{s.pair.wsname:<14} | PRE:{fmt(s.pre)} DAY:{fmt(s.day)} SCP:{fmt(s.scalp)} | LIQ≈{s.liq:,.0f}")
    for iv in sorted(tf):
        f = tf[iv]
        print(
            f"  [{iv:>4}m] RSI14={f.rsi14:5.1f} MACDh={f.macdh:6.4f} dMACD5={f.macd_slope:6.4f} "
            f"ADX14={f.adx14:5.1f} ATR%={f.atrpct:4.2f} ATR%pr={f.atrpct_pr:4.2f} "
            f"SQ={f.squeeze:4.2f} SQpr={f.squeeze_pr:4.2f} NearRes={f.nearres:4.2f} "
            f"RVOL={f.rvol:4.2f} logSlope={f.slope_log:.6f} MAstk={f.ma_stack:4.2f} VWAP={int(f.vwap_pos)}"
        )

def _print_deep(d: _Deep):
    print(f"{d.pair.wsname:<14} | Last={d.last:.8f} ATR={d.atr:.8f} Entry={d.entry:.8f} SL={d.stop:.8f} TP1={d.tp1:.8f} TP2={d.tp2:.8f} "
          f"RR1={d.rr1:.2f} RR2={d.rr2:.2f} ROI%~{d.roi:5.2f} Conf={d.conf:5.1f} Perf={d.perf:5.1f}")
    print(f"  Reasoning: {d.reason}")
    for side in ("bids", "asks"):
        rows = d.walls.get(side, [])
        txt = "; ".join([f"{side[:-1].upper()}@{p:.8f} size={v:.4f} cum={sh * 100:.1f}%" for p, v, sh in rows])
        print(f"  Walls[{side}]: {txt or 'n/a'}")
    print(f"  Timelines: {d.timelines}")

def _snap(kind: str, payload: _Dict[str, _Any]):
    if not CFG2.json_snapshots: return
    try:
        line = _json.dumps({"ts": _now(), "kind": kind, "data": payload}, separators=(",", ":"), ensure_ascii=False)
        with open(CFG2.json_path, "a", encoding="utf-8") as f: f.write(line + "\n")
    except Exception:
        pass

# ---------- Pipeline ----------

def _first_pass(http: _Http, pairs: _List[_Pair], rp: _Risk):
    _print_header("FIRST PASS: Concurrent-ish fetch via threads")
    from concurrent.futures import ThreadPoolExecutor, as_completed

    def worker(p: _Pair):
        frames = _frame(http, p, CFG2.intervals)
        s = _compute_scores(p, frames, rp); _print_scores(s); return s

    res = []
    with ThreadPoolExecutor(max_workers=CFG2.threads) as ex:
        futs = [ex.submit(worker, p) for p in pairs]
        for fu in as_completed(futs):
            try:
                res.append(fu.result())
            except Exception as e:
                print(f"  WARN worker: {e}")
    pre_sorted = sorted(res, key=lambda x: x.pre, reverse=True)
    day_sorted = sorted(res, key=lambda x: x.day, reverse=True)[:CFG2.top_daytrade]
    scalp_sorted = sorted(res, key=lambda x: x.scalp, reverse=True)[:CFG2.top_scalp]
    pre_candidates = [r for r in pre_sorted if r.pre >= 60.0][:CFG2.top_daytrade]
    _print_header("SHORTLISTS")
    print("— Pre-Breakout candidates:")
    for r in pre_candidates: print(f"   {r.pair.wsname:<12} PRE={r.pre:5.1f}")
    print("\n— Top Day-Trading (Top 10):")
    for r in day_sorted: print(f"   {r.pair.wsname:<12} DAY={r.day:5.1f}")
    print("\n— Scalping candidates:")
    for r in scalp_sorted: print(f"   {r.pair.wsname:<12} SCP={r.scalp:5.1f}")
    _snap("first_pass", {
        "pre": [(r.pair.wsname, r.pre) for r in pre_candidates],
        "day": [(r.pair.wsname, r.day) for r in day_sorted],
        "scalp": [(r.pair.wsname, r.scalp) for r in scalp_sorted],
    })
    return pre_candidates, day_sorted, scalp_sorted

def _deep_pass(http: _Http, selected: _List[_Scores], title: str, rp: _Risk):
    _print_header(title); out = []
    for s in selected:
        try:
            frames = _frame(http, s.pair, CFG2.intervals); depth = _depth(http, s.pair.api_name, CFG2.depth_levels)
            d = _deep_from_frames(s.pair, frames, depth, (s.pre, s.day, s.scalp), rp)
            if d: _print_deep(d); out.append(d)
        except Exception as e:
            print(f"  WARN deep {s.pair.wsname}: {e}")
    _snap("deep_pass", {"pairs": [d.pair.wsname for d in out], "analyses": [d.__dict__ for d in out]})
    return out

# ---------- Main ----------

def sync_main():
    print("\n=== ZEUS SYNC KRAKEN SCANNER (Pythonista iOS) ===")

    secrets = _load_secrets()
    if secrets.has_kraken:
        print("[secrets] Kraken API key loaded from secrets.json/env.")
    else:
        print("[secrets] No Kraken API key/secret found. Public endpoints only.")

    rp = _RPRESETS.get(CFG2.risk_preset, _RPRESETS["moderate"])
    http = _Http(CFG2.base_url, api_key=secrets.kraken_key, api_secret=secrets.kraken_secret, base_private=CFG2.private_url)

    _print_header("DISCOVERY: Kraken USD pairs (excluding stablecoin bases)")
    pairs = _discover(http)
    if not pairs:
        print("No USD pairs. Exiting."); return

    pre, day, scalp = _first_pass(http, pairs, rp)
    winners = {s.pair.api_name: s for s in (pre + day + scalp)}
    if not winners:
        print("No winners. Exiting."); return

    _deep_pass(http, list(winners.values()), "DEEP PASS (Round 1)", rp)
    _print_header(f"ENTERING PERIODIC DEEP PASS LOOP (every {CFG2.deep_loop_secs}s)")
    try:
        while True:
            for i in range(CFG2.deep_loop_secs, 0, -1):
                print(f"\rNext deep pass in {i}s ...  (Ctrl+C to exit)", end=""); _time.sleep(1)
            print(); _deep_pass(http, list(winners.values()), "DEEP PASS (Periodic)", rp)
    except KeyboardInterrupt:
        print("\nGraceful shutdown. Bye.")
    finally:
        print(f"[{_now()}] Finished.")


if __name__ == "__main__":
    main()
