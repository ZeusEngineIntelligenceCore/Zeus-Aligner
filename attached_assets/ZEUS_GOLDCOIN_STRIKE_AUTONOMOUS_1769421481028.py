#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
ZEUS_GOLDCOIN_STRIKE_AUTONOMOUS — Full autonomous Kraken scanner/trader
- Scans ALL Kraken USD pairs in batched/parallel mode (public API)
- Filters to "Goldcoin" high-ROI early breakout candidates (stealth + surge + scenarios)
- Optional manual override: --only=COIN (e.g., --only=OP) to pin a single base
- Cognitive Core printouts with scenarios, numeric ladder targets, and absolute-time forecasts
- Autotrade with your Kraken API keys: market buy, stop-loss, 5x reduce-only TPs, confirm-add, trailing
- Alerts: Telegram / IFTTT SMS webhook / Email / Pushover
- Modes: --runs=1 | --runs=2 | --runs=loop
- Cycle manager keeps trades alive for days while the setup persists

USAGE EXAMPLES
--------------
# One pass auto-scan (hands-off trading ON by default)
python ZEUS_GOLDCOIN_STRIKE_AUTONOMOUS.py --runs=1

# Continuous auto-scan/trade
python ZEUS_GOLDCOIN_STRIKE_AUTONOMOUS.py --runs=loop

# Force a single coin (still uses all intelligence/printouts)
python ZEUS_GOLDCOIN_STRIKE_AUTONOMOUS.py --runs=loop --only=OP
"""

# ===================== HARD SWITCHES =====================
RUN_TRADING        = True      # Autonomous ON (set False to simulate without sending orders)
DRY_RUN            = False     # True = don't hit private endpoints (for dry test)

BASE_QUOTE         = "USD"
USD_PER_STARTER    = 25.0      # initial position size per name
MAX_STARTERS       = 3         # max starters per loop
SECTOR_CAP         = 2         # no more than N per sector

# Profit-first gates (tune to be stricter/looser)
MIN_VOL_USD_24H    = 1_500_000 # volume gate
MIN_PRICE_USD      = 0.02
MIN_RANGE_AMP_24   = 0.05      # 5% 24-candle range
GC_THRESHOLD       = 0.72      # Goldcoin score
SG_THRESHOLD       = 0.70      # Surge score
SCENARIO_THRESHOLD = 0.65
SUPPRESS_DELTA     = 0.05      # re-alert threshold for repeats

# Ladder curve (exact numeric targets are entry * multiplier)
LADDER_MULTS       = [1.08, 1.15, 1.25, 1.40, 1.60]
LADDER_WEIGHTS     = [0.22, 0.22, 0.20, 0.18, 0.18]

# Timeline windows (minutes) that get compressed for stronger signals
WINDOWS_MIN = {
    "initial_breakout": (10, 30),
    "major_leg":        (60, 120),
    "bilateral":        (240, 300),
    "second_leg":       (420, 540)
}

SLEEP_SECONDS       = 120
TIMEZONE_LABEL      = "Local"

# Speed/robustness
MAX_WORKERS         = 12
HTTP_TIMEOUT_SEC    = 8
RETRY               = 2
TICKER_BATCH_SIZE   = 50
HEARTBEAT_EVERY     = 5

# ===================== ALERT CHANNELS =====================
# (Fill what you use; leave the rest None)
TELEGRAM_BOT_TOKEN = None
TELEGRAM_CHAT_ID   = None

IFTTT_SMS_URL      = None      # full webhook URL for a trigger event
SMTP_HOST          = None
SMTP_PORT          = 465
SMTP_USER          = None
SMTP_PASS          = None
EMAIL_TO           = None

PUSHOVER_USER      = None
PUSHOVER_TOKEN     = None

# ===================== KRAKEN KEYS =====================
# NOTE: Paste your real keys here OR set environment variables KRAKEN_API_KEY / KRAKEN_API_SECRET.
# We cannot retrieve your keys from chat; this file is ready but needs your actual strings to trade.
import os
KRAKEN_API_KEY     = os.getenv("KRAKEN_API_KEY", "PUT_YOUR_API_KEY_HERE").strip()
KRAKEN_API_SECRET  = os.getenv("KRAKEN_API_SECRET", "PUT_YOUR_BASE64_SECRET_HERE").strip()  # base64 string from Kraken

# ===================== IMPORTS =====================
import sys, time, json, math, base64, hashlib, hmac, smtplib, ssl, random, concurrent.futures
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any, Dict, List, Tuple, Optional
import requests
from email.mime.text import MIMEText

HERE        = Path(__file__).resolve().parent if "__file__" in globals() else Path(os.getcwd()).resolve()
STATEF      = HERE / "zeus_state.json"
TICKET_DIR  = HERE / "zeus_tickets"
TICKET_DIR.mkdir(exist_ok=True)

def now_ts():      return int(time.time())
def fmt_time(t):   return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(t))
def add_min(t, m): return t + int(m*60)
def log(m):        print(f"[{time.strftime('%H:%M:%S')}] {m}")
def chunks(lst, n): n=max(1,int(n)); return [lst[i:i+n] for i in range(0,len(lst),n)]
def clamp01(x):    return max(0.0, min(1.0, x))

# ===================== STATE =====================
def load_state():
    try: return json.loads(STATEF.read_text())
    except: return {"last_alerts":{}, "universe":{}, "positions":{}, "orders":{}, "journal":[], "reentries":{}}
def save_state(st):
    try: STATEF.write_text(json.dumps(st, indent=2, sort_keys=True))
    except: pass
STATE = load_state()

# ===================== PUBLIC/PRIVATE API =====================
PUB = "https://api.kraken.com/0/public"
PRV = "https://api.kraken.com/0/private"
ALIASES = {"RNDR":"RENDER","XBT":"BTC","DOGE":"XDG"}
EXCLUDE_BASES = {"USDT","USDC","USD","EUR","GBP","DAI","TUSD","UST","FDUSD","USDP"}
FORCED_BASES = set()        # populated from --only flag
RESOLVED_PAIRS = {}

def k_public(path, params=None, timeout=None):
    params = params or {}
    r = requests.get(f"{PUB}/{path}", params=params, timeout=timeout or HTTP_TIMEOUT_SEC)
    r.raise_for_status()
    j = r.json()
    if j.get("error"): raise RuntimeError(j["error"])
    return j["result"]

def resolve_pair_for_base(base: str) -> str:
    if base in RESOLVED_PAIRS:
        return RESOLVED_PAIRS[base]
    try:
        res = k_public("AssetPairs")
        target_ws = f"{base}/{BASE_QUOTE}"
        for code, meta in res.items():
            if meta.get("wsname","").upper() == target_ws:
                RESOLVED_PAIRS[base] = code; return code
        for code, meta in res.items():
            ws = meta.get("wsname","").upper()
            if ws.endswith(f"/{BASE_QUOTE}") and ws.split("/")[0] == base:
                RESOLVED_PAIRS[base] = code; return code
    except Exception:
        pass
    guess = f"{base}{BASE_QUOTE}"
    RESOLVED_PAIRS[base] = guess
    return guess

def kpair(base):
    base = ALIASES.get(base, base)
    if FORCED_BASES and base in FORCED_BASES:
        return resolve_pair_for_base(base)
    return f"{base}{BASE_QUOTE}"

def batch_ticker(pairs):
    out = {}
    for chunk in chunks(pairs, TICKER_BATCH_SIZE):
        q = ",".join(chunk)
        ok = False
        for _ in range(RETRY+1):
            try:
                res = k_public("Ticker", {"pair": q})
                for k,o in res.items():
                    try: out[k] = {"last": float(o["c"][0]), "vol24": float(o["v"][1])}
                    except: pass
                ok = True; break
            except Exception:
                time.sleep(0.2)
        if not ok: pass
    return out

def ohlc_4h(pair):
    for _ in range(RETRY+1):
        try:
            res = k_public("OHLC", {"pair": pair, "interval":240})
            arr = list(res.values())[0]
            out=[]
            for r in arr:
                try: out.append((int(r[0]), float(r[2]), float(r[3]), float(r[4]), float(r[6])))
                except: pass
            return out
        except Exception:
            time.sleep(0.2)
    return []

# ===================== INDICATORS =====================
def ema(values, period):
    if not values: return []
    k=2/(period+1.0); out=[]; e=values[0]
    for i,v in enumerate(values):
        e=v if i==0 else v*k + e*(1-k); out.append(e)
    return out

def rsi(values, period=14):
    if len(values)<period+1: return [50.0]*len(values)
    gains=[0.0]; losses=[0.0]
    for i in range(1,len(values)):
        d=values[i]-values[i-1]
        gains.append(max(0.0,d)); losses.append(max(0.0,-d))
    ag=sum(gains[1:period+1])/period
    al=sum(losses[1:period+1])/period
    rsis=[50.0]*period
    for i in range(period+1,len(values)):
        ag=(ag*(period-1)+gains[i])/period
        al=(al*(period-1)+losses[i])/period
        rs=float('inf') if al==0 else ag/al
        rsis.append(100.0 - (100.0/(1.0+rs)))
    while len(rsis)<len(values): rsis.insert(0,50.0)
    return rsis

def macd(values, fast=12, slow=26, signal=9):
    if not values: return [],[],[]
    m=[a-b for a,b in zip(ema(values,fast), ema(values,slow))]
    s=ema(m, signal); h=[a-b for a,b in zip(m,s)]
    return m,s,h

# ===================== DETECTORS =====================
def ema_compression(prices):
    if len(prices)<30: return 1.0
    e9,e20 = ema(prices,9), ema(prices,20)
    recent=list(zip(e9[-15:], e20[-15:], prices[-15:]))
    diffs=[abs(a-b)/p if p>0 else 1.0 for a,b,p in recent]
    return sum(diffs)/len(diffs)

def goldcoin_score(ohlc):
    if len(ohlc)<40: return 0.0, {}
    closes=[c for (_,_,_,c,_) in ohlc]; vols=[v for *_,v in ohlc]
    r=rsi(closes,14); _,_,hist=macd(closes)
    comp=ema_compression(closes)
    n=min(len(vols),30)
    if n>=10:
        w=vols[-n:]; m=sum(w)/n; var=sum((x-m)*(x-m) for x in w)/n; flat_cv=(math.sqrt(var)/m) if m>0 else 1.0
    else:
        flat_cv=1.0
    r_recent=r[-8:]; r_coil=1.0-(abs(sum(r_recent)/len(r_recent)-50.0)/50.0)
    comp_score=clamp01((0.25-comp)/0.25)
    flat_score=clamp01((0.60-flat_cv)/0.60)
    momentum=0.0
    if len(hist)>=6:
        prev=sum(hist[-12:-6]); cur=sum(hist[-6:])
        momentum=clamp01((cur-prev)/(abs(prev)+1e-6))
    score = 0.35*r_coil + 0.35*comp_score + 0.20*flat_score + 0.10*momentum
    return clamp01(score), {"rsi_last": round(r[-1],2),"ema_compression": round(comp,4),"flat_cv": round(flat_cv,3),"momentum": round(momentum,3)}

def surge_score(ohlc):
    if len(ohlc)<40: return 0.0, {}
    highs=[h for (_,h,_,_,_) in ohlc]; lows=[l for (_,_,l,_,_) in ohlc]
    closes=[c for (_,_,_,c,_) in ohlc]; vols=[v for *_,v in ohlc]
    _,_,hist = macd(closes)
    recent_high=max(highs[-24:]); recent_low=min(lows[-24:])
    breakout = 1.0 if closes[-1] > recent_high*0.998 else 0.0
    w=vols[-24:]; med=sorted(w)[len(w)//2] if w else 0.0
    vspike = 0.0 if med<=0 else min(2.0, vols[-1]/med)/2.0
    macd_up = 1.0 if len(hist)>=3 and (hist[-1] > hist[-2] > hist[-3]) else 0.0
    squeeze = clamp01(0.5 - ema_compression(closes))
    score = 0.45*breakout + 0.25*vspike + 0.20*macd_up + 0.10*squeeze
    return clamp01(score), {"breakout":breakout,"vspike":round(vspike,3),"macd_up":macd_up,"squeeze":round(squeeze,3),
                            "range_amp": round((recent_high-recent_low)/max(1e-9,recent_low),3) }

def scenario_scores(ohlc):
    closes=[c for (_,_,_,c,_) in ohlc]; highs=[h for (_,h,_,_,_) in ohlc]; lows=[l for (_,_,l,_,_) in ohlc]; vols=[v for *_,v in ohlc]
    comp = ema_compression(closes); r = rsi(closes,14); _,_,hist = macd(closes)
    recent_high=max(highs[-20:]); recent_low=min(lows[-20:])
    last=closes[-1]
    def slope_up(x): return len(x)>=3 and (x[-1]>x[-2]>x[-3])
    macd_up = 1.0 if slope_up(hist) else 0.0
    coil   = max(0.0, 1.0 - min(1.0, comp/0.02)) * (1.0 - min(1.0, abs(r[-1]-50)/25))
    squeeze= max(0.0, 1.0 - min(1.0, comp/0.02)) * (1.0 if last>recent_high*0.998 else 0.0) * macd_up
    leg = max(1e-9, recent_high - recent_low); pull = (recent_high - last)/leg
    v_med = sorted(vols[-12:])[len(vols[-12:])//2] if len(vols)>=12 else 0.0
    retrace_ok = 1.0 if (0.18 <= pull <= 0.4 and (vols[-1] < v_med)) else 0.0
    br_retest = retrace_ok * (1.0 if last>ema(closes,20)[-1] else 0.0)
    e20,e50,e100 = ema(closes,20), ema(closes,50), ema(closes,100)
    trend = 1.0 if (e20 and e50 and e100 and e20[-1]>e50[-1]>e100[-1] and last>=e20[-1]*0.997 and macd_up) else 0.0
    return {"COIL_LOAD": round(coil,2), "SQUEEZE_POP": round(squeeze,2),
            "BREAKOUT_RETEST": round(br_retest,2), "TREND_CONT": round(trend,2)}

# ===================== FILTER =====================
def pass_matter(base, ohlc, tkr):
    if not tkr: return False, {}
    last=tkr["last"]; vol24=tkr["vol24"]; vol_usd=last*vol24
    if base in EXCLUDE_BASES: return False, {}
    if last < MIN_PRICE_USD: return False, {}
    if len(ohlc)<26: return False, {}
    highs=[h for (_,h,_,_,_) in ohlc]; lows=[l for (_,_,l,_,_) in ohlc]
    recent_high=max(highs[-24:]); recent_low=min(lows[-24:])
    range_amp=(recent_high-recent_low)/max(1e-9,recent_low)
    if vol_usd < MIN_VOL_USD_24H: return False, {}
    if range_amp < MIN_RANGE_AMP_24: return False, {}
    return True, {"vol_usd":vol_usd, "range_amp":range_amp}

# ===================== FUTURECAST + LADDERS =====================
def ladder_plan(entry_price, qty):
    return [{"target": round(entry_price*m,8), "qty": round(qty*w,8)} for m,w in zip(LADDER_MULTS, LADDER_WEIGHTS)]

def futurecast_windows(gc, sg):
    s = max(gc, sg)
    def scale(win):
        a,b=win; factor = 0.6 + 0.8*(s)  # stronger signal → earlier windows
        return int(a/factor), int(b/factor)
    return {"initial_breakout": scale(WINDOWS_MIN["initial_breakout"]),
            "major_leg":        scale(WINDOWS_MIN["major_leg"]),
            "bilateral":        scale(WINDOWS_MIN["bilateral"]),
            "second_leg":       scale(WINDOWS_MIN["second_leg"])}

# ===================== SECTORS =====================
SECTOR_TAGS = {"AI":{"OCEAN","FET","RENDER","RNDR","AGIX","INJ"},
               "L2":{"OP","ARB","MATIC","POL"},
               "DeFi":{"INJ","UNI","AAVE","CRV","SUSHI"},
               "Infra":{"ATOM","DOT","KSM","TIA","PYTH"}}
def sector_of(base):
    for k,v in SECTOR_TAGS.items():
        if base in v: return k
    return "Misc"

# ===================== ALERTS =====================
class Alerts:
    def __init__(self):
        self.tg_token=TELEGRAM_BOT_TOKEN; self.tg_chat=TELEGRAM_CHAT_ID
        self.ifttt=IFTTT_SMS_URL
        self.smtp_host=SMTP_HOST; self.smtp_port=int(SMTP_PORT or 465)
        self.smtp_user=SMTP_USER; self.smtp_pass=SMTP_PASS; self.email=EMAIL_TO
        self.p_user=PUSHOVER_USER; self.p_token=PUSHOVER_TOKEN
    def enabled(self):
        return any([(self.tg_token and self.tg_chat), self.ifttt,
                    (self.smtp_host and self.smtp_user and self.smtp_pass and self.email),
                    (self.p_user and self.p_token)])
    def send(self, title, body):
        out={}
        if self.tg_token and self.tg_chat:
            try: out["telegram"]=requests.post(f"https://api.telegram.org/bot{self.tg_token}/sendMessage",
                           json={"chat_id":self.tg_chat,"text":f"{title}\n\n{body}"}, timeout=15).ok
            except: out["telegram"]=False
        if self.ifttt:
            try: out["sms"]=requests.post(self.ifttt, json={"value1":title,"value2":body}, timeout=15).ok
            except: out["sms"]=False
        if self.smtp_host and self.smtp_user and self.smtp_pass and self.email:
            try:
                msg=MIMEText(body); msg["Subject"]=title; msg["From"]=self.smtp_user; msg["To"]=self.email
                ctx=ssl.create_default_context()
                with smtplib.SMTP_SSL(self.smtp_host, self.smtp_port, context=ctx, timeout=15) as s:
                    s.login(self.smtp_user, self.smtp_pass); s.sendmail(self.smtp_user,[self.email], msg.as_string())
                out["email"]=True
            except: out["email"]=False
        if self.p_user and self.p_token:
            try: out["pushover"]=requests.post("https://api.pushover.net/1/messages.json",
                           data={"token":self.p_token,"user":self.p_user,"title":title,"message":body}, timeout=15).ok
            except: out["pushover"]=False
        return out
ALERTS = Alerts()

def send_alert(title, body):
    if ALERTS.enabled():
        sent = ALERTS.send(title, body); log(f"Alerts: {sent}")
    else:
        log("Alerts disabled (no secrets set).")

# ===================== PRIVATE (ORDERS) =====================
def _kraken_sign(path, data, secret_b64):
    postdata = "&".join([f"{k}={data[k]}" for k in sorted(data.keys())])
    message  = (data["nonce"] + postdata).encode()
    sha256   = hashlib.sha256(message).digest()
    mac      = hmac.new(base64.b64decode(secret_b64), path.encode()+sha256, hashlib.sha512)
    return base64.b64encode(mac.digest()).decode()

def k_private(endpoint, payload):
    if DRY_RUN or not RUN_TRADING:
        return {"error":[], "result":{"dry_run":True, "endpoint":endpoint, "payload":payload}}
    if not KRAKEN_API_KEY or not KRAKEN_API_SECRET or "PUT_YOUR_" in KRAKEN_API_KEY or "PUT_YOUR_" in KRAKEN_API_SECRET:
        return {"error":["EAuth:Missing API keys"], "result":{}}
    payload=dict(payload); payload["nonce"]=str(int(time.time()*1000))
    path=f"/0/private/{endpoint}"
    headers={"API-Key":KRAKEN_API_KEY,"API-Sign":_kraken_sign(path, payload, KRAKEN_API_SECRET),
             "Content-Type":"application/x-www-form-urlencoded"}
    r = requests.post(PRV+f"/{endpoint}", data=payload, headers=headers, timeout=20)
    try: return r.json()
    except: return {"error":["EAPI:Bad JSON"], "result":{}}

def place_market_buy(pair, volume):
    return k_private("AddOrder", {"pair":pair,"type":"buy","ordertype":"market","volume":str(volume),"reduce_only":False})
def place_stop_loss(pair, volume, stop_price):
    return k_private("AddOrder", {"pair":pair,"type":"sell","ordertype":"stop-loss","price":str(stop_price),"volume":str(volume),"reduce_only":True})
def place_take_profit(pair, volume, target_price):
    return k_private("AddOrder", {"pair":pair,"type":"sell","ordertype":"limit","price":str(target_price),"volume":str(volume),"reduce_only":True})

# ===================== SCAN (Batched + Parallel) =====================
def print_snapshot(res):
    if not res: log("No symbols passed MATTER+GC/SG+SCENARIO gates."); return
    log("TOP (coins that matter):")
    for r in res[:8]:
        print(f"{r['base']:>8}  Rank={r['rank']:.3f}  P={r['price']:.6f}  GC={r['gc']:.2f}  SG={r['sg']:.2f}  volUSD≈{int(r['volusd']):,}  rng24={r['range']:.2%}  Scenario={r['best_scn']}[{r['best_val']:.2f}]  Sector={r['sector']}")

def scan_once(bases: List[str]):
    pairs = [kpair(b) for b in bases]
    tmap  = batch_ticker(pairs)

    prelim=[]
    for b in bases:
        p = kpair(b); t = tmap.get(p)
        if not t: continue
        last=t["last"]; volusd=last*t["vol24"]
        if last >= MIN_PRICE_USD and volusd >= MIN_VOL_USD_24H:
            prelim.append((b,p,t))
    total=len(prelim)
    if total==0:
        log("No symbols passed Ticker gates (price/vol)."); return []

    log(f"Pre-filtered by Ticker → {total} candidates. Fetching OHLC in parallel (x{MAX_WORKERS})…")
    survivors=[]; started=time.time(); hb=started; fetched=0

    def fetch(pair): return pair, ohlc_4h(pair)

    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as ex:
        futs={ex.submit(fetch,p):(b,p,t) for (b,p,t) in prelim}
        for fut in as_completed(futs):
            b,p,t = futs[fut]; fetched+=1
            now=time.time()
            if now-hb >= HEARTBEAT_EVERY:
                log(f"… OHLC {fetched}/{total} fetched"); hb=now
            try: _, o = fut.result()
            except Exception: o=[]
            if not o: continue

            ok, meta = pass_matter(b, o, t)
            if not ok: continue

            closes=[c for (_,_,_,c,_) in o]; price=closes[-1]
            gc,gdet = goldcoin_score(o); sg,sdet = surge_score(o)
            if gc<GC_THRESHOLD and sg<SG_THRESHOLD: continue
            sc = scenario_scores(o)
            best_scn, best_val = max(sc.items(), key=lambda kv: kv[1])
            if best_val < SCENARIO_THRESHOLD: continue

            score = 0.55*gc + 0.45*sg
            rank  = 0.35*score + 0.25*best_val + 0.20*min(1.0, meta["vol_usd"]/5_000_000) \
                    + 0.15*min(1.0, sdet.get("range_amp",0.1)/0.12) + 0.05*(0.1 if sector_of(b) in ("AI","L2") else 0.0)

            survivors.append({"base":b,"pair":p,"price":price,"gc":round(gc,3),"sg":round(sg,3),
                              "g":gdet,"s":sdet,"scenarios":sc,"best_scn":best_scn,"best_val":best_val,
                              "score":round(score,3),"rank":round(rank,3),"volusd":meta["vol_usd"],
                              "range":meta["range_amp"],"sector":sector_of(b)})
    log(f"Scan: {fetched}/{total} OHLC fetched → {len(survivors)} matter-coins.")
    return sorted(survivors, key=lambda r:(-r["rank"], -r["volusd"], -r["range"]))

def pick_starters(res):
    picks=[]; sector_count={}
    for r in res:
        s=r["sector"]
        if sector_count.get(s,0) >= SECTOR_CAP: continue
        picks.append(r); sector_count[s]=sector_count.get(s,0)+1
        if len(picks)>=MAX_STARTERS: break
    return picks

# ===================== ACTION & MANAGEMENT =====================
def futurecast_block(now, gc, sg):
    fw=futurecast_windows(gc,sg)
    def win_to_str(win): a,b=win; return f"{fmt_time(add_min(now,a))} – {fmt_time(add_min(now,b))}"
    return {"initial":win_to_str(fw["initial_breakout"]),"major":win_to_str(fw["major_leg"]),
            "bilat":win_to_str(fw["bilateral"]), "second":win_to_str(fw["second_leg"])}

def coin_block(now, r, action):
    base=r["base"]; price=r["price"]; gc=r["gc"]; sg=r["sg"]; scn=r["best_scn"]; scv=r["best_val"]
    why=[]
    if r["g"]["ema_compression"]<=0.02: why.append("EMA compression")
    if r["g"]["flat_cv"]<=0.8:           why.append("Flat vol")
    if r["s"]["breakout"]>=1.0:          why.append("Range breakout")
    if r["s"]["vspike"]>0.6:             why.append("Vol spike")
    if r["s"]["macd_up"]>=1.0:           why.append("MACD up")
    if not why: why.append("Setup OK")

    # entry/stop heuristics by scenario
    if scn=="COIL_LOAD":
        entry_lo=round(price*0.99,6); entry_hi=round(price*1.00,6); stop=round(price*0.937,6); confirm_add=(round(price*1.026,6), round(price*1.036,6))
    elif scn=="SQUEEZE_POP":
        entry_lo=round(price*0.992,6); entry_hi=round(price*1.004,6); stop=round(price*0.94,6);  confirm_add=(round(price*1.028,6), round(price*1.038,6))
    elif scn=="BREAKOUT_RETEST":
        entry_lo=round(price*0.99,6);  entry_hi=round(price*1.00,6); stop=round(price*0.942,6); confirm_add=None
    else:
        entry_lo=round(price*0.995,6); entry_hi=round(price*1.005,6); stop=round(price*0.95,6);  confirm_add=(round(price*1.02,6), round(price*1.03,6))

    qty=max(0.0001, USD_PER_STARTER/price)
    ladd=ladder_plan(price, qty)
    fcast=futurecast_block(now, gc, sg)

    print("")
    print(f"=== {base}/{BASE_QUOTE} — {scn} [{scv:.2f}] — Rank {r['rank']:.2f} — Sector {r['sector']} ===")
    print(f"Price: {price:.6f}   volUSD≈{int(r['volusd']):,}   rng24={r['range']:.2%}   GC={gc:.2f}  SG={sg:.2f}")
    print(f"CCI WHY: {'; '.join(why)}")
    print(f"Action: {action}")
    if action=="BID":  print(f"Entry (limit): {entry_lo}  size≈{qty:.6f}")
    elif action=="WAIT": print(f"Entry (conditional): {entry_lo} – {entry_hi}  size≈{qty:.6f}")
    else:               print(f"Entry (now): {entry_lo} – {entry_hi}  size≈{qty:.6f}")
    if confirm_add:     print(f"Add on confirm: {confirm_add[0]} – {confirm_add[1]}")
    print(f"Hard stop: {stop}")
    print("Ladders:")
    for i,ln in enumerate(ladd,1): print(f"  TP{i}: {ln['target']:.6f}  qty {ln['qty']:.6f}")
    print("Futurecast:")
    print(f"  Initial: {fcast['initial']} ({TIMEZONE_LABEL})")
    print(f"  Major:   {fcast['major']} ({TIMEZONE_LABEL})")
    print(f"  Bilat:   {fcast['bilat']} ({TIMEZONE_LABEL})")
    print(f"  Second:  {fcast['second']} ({TIMEZONE_LABEL})")

    ticket={"ts":fmt_time(now),"base":base,"pair":r["pair"],"scenario":scn,"rank":r["rank"],
            "entry":{"lo":entry_lo,"hi":entry_hi,"qty":round(qty,6)},"stop":stop,
            "add":{"lo":confirm_add[0],"hi":confirm_add[1]} if confirm_add else None,
            "ladders":ladd,"futurecast":fcast}
    (TICKET_DIR / f"ticket_{base}_{now_ts()}.json").write_text(json.dumps(ticket, indent=2))

    return {"qty":qty,"stop":stop,"ladders":ladd,"confirm_add":confirm_add}

def act_on_pick(now:int, r:Dict[str,Any]):
    base=r["base"]; pair=r["pair"]; price=r["price"]; scn=r["best_scn"]
    action="BUY" if scn in ("SQUEEZE_POP","TREND_CONT") else ("BID" if scn=="COIL_LOAD" else "WAIT")
    plan=coin_block(now, r, action)

    if action=="WAIT":
        send_alert("ZEUS WAIT", f"{base}: scenario {scn} needs confirm; no order.")
        return

    volume=plan["qty"]
    if action=="BID":
        # Use market for reliability; if you insist on resting limit, change ordetype + add price
        if DRY_RUN or not RUN_TRADING:
            log(f"[DRY BID] {base}/{BASE_QUOTE} {volume:.6f} @ market-emulated")
            buy_res={"result":{"txid":["DRYBID"]}, "error":[]}
        else:
            buy_res = place_market_buy(pair, volume)
    else:
        if DRY_RUN or not RUN_TRADING:
            log(f"[DRY BUY] {base}/{BASE_QUOTE} {volume:.6f} @ market")
            buy_res={"result":{"txid":["DRYBUY"]}, "error":[]}
        else:
            buy_res = place_market_buy(pair, volume)

    txid = (buy_res.get("result",{}).get("txid") or ["?"])[0]
    stop = plan["stop"]
    sl_res = place_stop_loss(pair, volume, stop)
    tp_results=[place_take_profit(pair, ln["qty"], ln["target"]) for ln in plan["ladders"]]

    STATE["positions"][base] = {
        "open": True, "entry": price, "qty": volume, "stop": stop, "tp": plan["ladders"],
        "tx": txid, "pair": pair, "scenario": scn, "sector": r["sector"],
        "gc": r["gc"], "sg": r["sg"], "rank": r["rank"], "ts": now,
        "tp_filled": [False]*len(plan["ladders"]), "trailing": False, "adds_armed": plan["confirm_add"]
    }
    save_state(STATE)

    body = f"{base} ENTERED\nqty={volume:.6f}  stop={stop}\n" + \
           "\n".join([f"TP{i+1}: {ln['target']:.6f} × {ln['qty']:.6f}" for i,ln in enumerate(plan['ladders'])])
    send_alert(f"ZEUS LIVE: {base} entered", body)

def manage_trails_adds_reentry():
    for base, pos in list(STATE["positions"].items()):
        if not pos.get("open"): continue
        pair=pos["pair"]; t=ticker(pair)
        if not t: continue
        last=t["last"]

        # TP approx detection
        for i,tp in enumerate(pos["tp"]):
            if (not pos["tp_filled"][i]) and last >= tp["target"]*0.998:
                pos["tp_filled"][i]=True
                send_alert("ZEUS TP", f"{base} TP{i+1} likely hit ~{tp['target']:.6f}")

        # Activate trailing after TP1
        if not pos["trailing"] and pos["tp_filled"][0]:
            pos["trailing"]=True
            send_alert("ZEUS TRAIL", f"{base} trail activated (EMA20 proxy)")

        # Simple trailing: ratchet stop up near 7% below last (proxy for 1h EMA20)
        if pos["trailing"]:
            new_stop=max(pos["stop"], round(last*0.93,6))
            if new_stop > pos["stop"]:
                pos["stop"]=new_stop
                place_stop_loss(pair, pos["qty"], new_stop)
                send_alert("ZEUS STOP MOVE", f"{base} new stop {new_stop:.6f}")

        # Confirm-add logic
        addz=pos.get("adds_armed")
        if addz:
            lo,hi=addz
            if lo <= last <= hi:
                add_qty=max(0.0001, USD_PER_STARTER/last)
                if DRY_RUN or not RUN_TRADING:
                    log(f"[DRY ADD] {base} {add_qty:.6f} @ {last}")
                else:
                    place_market_buy(pair, add_qty)
                send_alert("ZEUS ADD", f"{base} add filled ~{last:.6f} qty {add_qty:.6f}")
                pos["adds_armed"]=None  # one add for safety

        save_state(STATE)

def ticker(pair):
    try:
        res=k_public("Ticker", {"pair":pair})
        k=list(res.keys())[0]; o=res[k]
        return {"last":float(o["c"][0]), "vol24":float(o["v"][1])}
    except: return None

# ===================== CYCLE =====================
def print_snapshot(res):
    if not res: log("No symbols passed MATTER+GC/SG+SCENARIO gates."); return
    log("TOP (coins that matter):")
    for r in res[:8]:
        print(f"{r['base']:>8}  Rank={r['rank']:.3f}  P={r['price']:.6f}  GC={r['gc']:.2f}  SG={r['sg']:.2f}  volUSD≈{int(r['volusd']):,}  rng24={r['range']:.2%}  Scenario={r['best_scn']}[{r['best_val']:.2f}]  Sector={r['sector']}")

def discover_universe():
    try:
        res=k_public("AssetPairs"); bases=set()
        for k,v in res.items():
            ws=v.get("wsname","")
            if not ws or f"/{BASE_QUOTE}" not in ws: continue
            base=ws.split("/")[0].upper(); base=ALIASES.get(base, base)
            if base not in EXCLUDE_BASES: bases.add(base)
        bases=sorted(bases)
        STATE["universe"]={"bases":bases,"ts":now_ts()}; save_state(STATE)
        return bases
    except Exception as e:
        log(f"⚠️ Discovery failed: {e}. Using cache/default.")
        bases = STATE.get("universe",{}).get("bases") or ["BTC","ETH","SOL","OP","ARB","INJ","OCEAN","FET","RENDER","XLM"]
        return sorted(set(bases))

def print_only_target(res, target):
    return [r for r in res if r["base"] == target]

def run_cycle(i:int, bases: List[str], target: Optional[str]):
    t0=time.time()
    log(f"UNIVERSE → {len(bases)} USD pairs")
    res=scan_once(bases)
    if target:
        res=print_only_target(res, target)
    print_snapshot(res)

    if not res:
        log(f"Cycle {i} done in {time.time()-t0:.1f}s (no actionable)."); return

    picks=pick_starters(res)
    now=now_ts()

    acted=0
    for r in picks:
        key=r["base"]
        last = STATE["last_alerts"].get(key, {})
        changed = (abs(last.get("gc",0)-r["gc"])>=SUPPRESS_DELTA or
                   abs(last.get("sg",0)-r["sg"])>=SUPPRESS_DELTA or
                   key not in STATE["last_alerts"])
        if not changed: continue
        STATE["last_alerts"][key]={"gc":r["gc"],"sg":r["sg"],"ts":now}
        act_on_pick(now, r)
        acted+=1
        if acted>=MAX_STARTERS: break

    save_state(STATE)
    manage_trails_adds_reentry()
    log(f"Cycle {i} done in {time.time()-t0:.1f}s (printed only the good stuff).")

# ===================== CLI =====================
def parse_args(argv):
    args={"runs":"loop","only":None}
    for a in argv:
        if a.startswith("--runs="): args["runs"]=a.split("=",1)[1].strip().lower()
        if a.startswith("--only="): args["only"]=a.split("=",1)[1].strip().upper()
    return args

def main():
    args=parse_args(sys.argv[1:])
    target = args["only"] or None
    if target: FORCED_BASES.add(target)
    bases = discover_universe()

    mode=args["runs"]
    if mode=="1":
        run_cycle(1, bases, target)
    elif mode=="2":
        run_cycle(1, bases, target); time.sleep(SLEEP_SECONDS); run_cycle(2, bases, target)
    else:
        i=1
        while True:
            run_cycle(i, bases, target); i+=1; time.sleep(SLEEP_SECONDS)

if __name__=="__main__":
    main()
