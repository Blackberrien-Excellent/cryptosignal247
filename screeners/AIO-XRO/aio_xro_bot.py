from typing import Optional, List, Dict, Tuple, Any
import pandas as pd
import numpy as np
import ccxt, requests, os, sys, time, json
def fetch_ohlcv_binance(binance, base: str, tf: str) -> Optional[pd.DataFrame]:
    """Fetches OHLCV directly from Binance Futures USDT-M with standard columns."""
    sym = f"{base}/USDT:USDT"
    try:
        raw = binance.fetch_ohlcv(sym, tf, limit=FETCH_LIMIT)
        if not raw or len(raw) < RSI_LEN + VOL_LEN + 10:
            return None
        df = pd.DataFrame(raw, columns=["ts","open","high","low","close","volume"])
        df[["open","high","low","close","volume"]] = df[["open","high","low","close","volume"]].astype(float)
        return df
    except Exception:
        return None


def _is_pure_crypto_xro(m: dict) -> bool:
    """Strict filter: Only pure crypto perpetual swaps (No TradFi/Stocks/FX/Commodities/Indices)."""
    if not m or not m.get("active", True):
        return False
    if not m.get("linear"):
        return False
    if m.get("quote") != "USDT":
        return False
    info = m.get("info", {})
    contract_type   = info.get("contractType", "")
    underlying_type = info.get("underlyingType", "")
    underlying_sub  = info.get("underlyingSubType", [])
    if isinstance(underlying_sub, str):
        underlying_sub = [underlying_sub]
    if contract_type == "TRADIFI_PERPETUAL":
        return False
    if underlying_type in ("EQUITY", "KR_EQUITY", "HK_EQUITY", "CN_EQUITY", "JP_EQUITY",
                           "INDEX", "COMMODITY", "FX"):
        return False
    if "TradFi" in underlying_sub or "Index" in underlying_sub:
        return False
    return True


def get_binance_crypto_symbols(limit: int = 999) -> list:
    """Loads pure active USDT-M Perpetual Crypto symbols from Binance Futures.
    Uses API contractType/underlyingType to strictly exclude stocks, indices,
    commodities and FX."""
    import ccxt
    try:
        ex = ccxt.binance({"options": {"defaultType": "future"}})
        mkts = ex.load_markets()
        pure = []
        for sym, m in mkts.items():
            if not sym.endswith("/USDT:USDT"):
                continue
            if not _is_pure_crypto_xro(m):
                continue
            b = m.get("base", "")
            if b:
                pure.append(b)
        pure = sorted(list(set(pure)))
        if pure:
            print(f"✅ Dynamically loaded {len(pure)} pure Binance Futures Crypto symbols!")
            return pure[:limit]
    except Exception as e:
        print(f"⚠️  Binance symbol fetch fallback: {e}")
    return FAVORITES

#!/usr/bin/env python3
"""
AIO-XRO 24/7 Multi-Timeframe Telegram Bot
Developed by Ghazi Abbas Haider

Features:
  - 100% Pine Script v6 Chart Parity (ALL IN ONE EXTREME RSI ORDER BLOCK FVG ENGINE - AIO-XRO-SPECIAL)
  - 100% Embedded Logo in Original Consolas Dark HTML Dashboard (Dynamic base64 loading from logo.png)
  - 100% Compact Telegram Alert Format matching Screenshot 2 (TradingView link text, disable_web_page_preview=True)
  - Main Channel link included in Telegram HTML Report Attachment Caption
  - 100% Pine Script SL Logic: acts_as_bearish = (is_bull == is_reversal)
  - Full Category System (SEX, HIP, HIPEX, REG, BRC HIP)
  - Global Sequence Counter (#1, #2...) reset per UTC day
  - Two-Pass Priority Filter Engine (RSI Strength Overlap Suppression)
  - Reversal Override System (Stronger REV replaces overlapping Valid OB)
  - FVG (Fair Value Gap) Engine (Default Disabled per Pine Script input)
  - Timeframe Channels receive top coin signal alerts + attached HTML file
  - Main Channel receives update summary
  - Bot Chat DM remains SILENT
"""

import ccxt
import pandas as pd
import numpy as np
import time
import requests
import json
import os
import sys
import base64
from datetime import datetime, timezone, timedelta
from dataclasses import dataclass
from typing import List, Optional, Dict

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

# ══════════════════════════════════════════════
# TELEGRAM CONFIGURATION
# ══════════════════════════════════════════════
BOT_TOKEN = os.environ.get("BOT_TOKEN", "8622240409:AAECpvskjzDRSIJtSbukrG02QDU7e0cWnII")
MAIN_CHANNEL = os.environ.get("MAIN_CHANNEL", "@CryptoPremiumLab")
ENABLE_TELEGRAM = os.environ.get("ENABLE_TELEGRAM", "False").lower() in ("true", "1", "yes")  # Muted for VPS Direct-to-Web Mode

TF_CHANNELS = {
    "15m": os.environ.get("TF_CHANNEL_15M", "@AIOXRO15M"),
    "30m": os.environ.get("TF_CHANNEL_30M", "@AIOXRO30M"),
    "1h":  os.environ.get("TF_CHANNEL_1H", "@AIOXRO1H"),
    "2h":  os.environ.get("TF_CHANNEL_2H", "@AIOXRO2H"),
    "4h":  os.environ.get("TF_CHANNEL_4H", "@AIOXRO4H"),
}

# ══════════════════════════════════════════════
# INDICATOR SETTINGS (Pine Script v6 Defaults)
# ══════════════════════════════════════════════
RSI_LEN            = 14
VOL_LEN            = 40
LB_CHOICE          = "Live"     # Live / 1D..6D / 1W..3W / 1M..4M / 6M Back / Infinite
RSI_EXT_LOW        = 39.0       # Bear OB trigger (RSI <= 39)
RSI_EXT_HIGH       = 65.0       # Bull OB trigger (RSI >= 65)
RSI_SOURCE         = "Close"    # Low / Close / High / Open / HL2 / HLC3 / OHLC4
OB_GRACE_BARS      = 0          # Above/Below Margin (bars)

# OB Categories
SHOW_STD_OB        = True       # REG OBs (Regular Extreme)
SHOW_SUPER_OB      = True       # SEX OBs (Super Extreme)
SHOW_VOL_OB        = True       # HIP OBs (High Impulsive)
SUPER_RSI_LOW      = 20.0       # SEX Extreme Low RSI
SUPER_RSI_HIGH     = 85.0       # SEX Extreme High RSI
VOLX_THRESHOLD     = 5.0        # HIP VolX Threshold

# FVG Settings
MASTER_FVG         = False      # Enable FVG Detection (Default False in Pine v6)
FVG_LIVE_CREATION  = False      # FVG Live Bar
FVG_FILL_FILTER    = "All"      # All / 0% / 1%-25% / 26%-50% / 51%-75% / 76%-99% / 99%+
FVG_SUPPRESS_IN_OB = True       # Suppress FVGs Inside OB Zones

# Zone Config
MAX_OB_PER_SIDE    = 20
MIT_CAP            = 60
SHOW_MITIGATED     = False
ALLOW_REV_OVERRIDE = True       # Allow REV to replace Valid OB
OB_DISPLAY_MODE    = os.getenv("OB_DISPLAY_MODE", "Reversals Only")  # All OBs / Reversals Only

# Bar Color OB System
BCOB_ENABLE        = True
BCOB_MODE          = "Regular"  # Regular / Strong
BCOB_SKIP_RULE     = False
BC_RSI_EXTREME     = True
BC_RSI_LEN         = 14

# Display Options
SHOW_SEQ_NUM       = True
SHOW_OB_NAME       = True
FETCH_LIMIT        = 1000       # Warmup limit for RMA RSI

TF_CONFIG = {
    "15m": {"seconds": 900,   "lb_bars": 192},
    "30m": {"seconds": 1800,  "lb_bars": 192},
    "1h":  {"seconds": 3600,  "lb_bars": 168},
    "2h":  {"seconds": 7200,  "lb_bars": 120},
    "4h":  {"seconds": 14400, "lb_bars": 120},
}

FAVORITES = [
    "ZAMA","XPL","LUMIA","TAO","ARB","AVNT","ADA","BCH","AAVE","LONGXIA",
    "ONDO","BTC","SOL","LINK","DASH","SAPIEN","ETH","ENA","ZEC","XMR",
    "HYPE","SOPH","HAJIMI","INJ","AVAX","VVV","SUI","EGLD","SEI","JUP",
    "MORPHO","ICP","GRIFFAIN","EVAA","BLESS","GRAM","KSM","ZK","BSB","IO",
    "ENSO","HEMI","KITE","COAI","NEAR","KAITO","PYTH","ZRO","ZKC","IOST",
    "RAY","SOMI","JTO","POL","AVA","ONE","MYX","B2","CTSI","XAN","UNI",
    "GIGGLE","APT","AVAAI","ENS","TNSR","EPIC","CELO","LYN","RUNE","BERA",
    "LTC","SENT","TRB","ORDI","CLANKER","EIGEN","QNT","RENDER","GRASS",
    "ESPORTS","API3","COOKIE","ZBT","COMP","ETHFI","RE","PENDLE","CAKE",
    "BIO","RIVER","XNY","ZEREBRO","PIPPIN",
    "ORCA","WLD","FARTCOIN","LINEA","JELLYJELLY","NEO","DEXE","EDGE","LIT",
    "ELSA",
]

ALERT_MEMORY: Dict[tuple, float] = {}

# ══════════════════════════════════════════════
# DATA CLASSES
# ══════════════════════════════════════════════
@dataclass
class Zone:
    lo: float; hi: float; bar: int; volx: float; rsi: float
    name: str = "OB"
    is_bull: bool = False
    is_mitigated: bool = False
    body_pct: float = 0.0
    buy_ratio: float = 0.5
    is_reversal: bool = False
    c_score: float = 0.0
    seen_above: bool = False
    seen_below: bool = False
    is_std: bool = True
    is_super: bool = False
    is_vol: bool = False
    seq: int = 0

@dataclass
class BcZone:
    lo: float; hi: float; bar: int; volx: float; rsi: float
    is_bull: bool = False
    is_mitigated: bool = False
    is_reversal: bool = False
    suppressed: bool = False
    seen_above: bool = False
    seen_below: bool = False
    seq: int = 0

@dataclass
class GapZone:
    start_bar: int
    start_time: int
    hi: float
    lo: float
    orig_hi: float
    orig_lo: float
    is_bull: bool

@dataclass
class UnifiedZone:
    bar: int; hi: float; lo: float; volx: float; rsi: float; age: int
    name: str
    is_bull: bool
    is_mitigated: bool
    body_pct: float
    buy_ratio: float
    is_reversal: bool
    cat_tag: str
    seq: int
    start_ts: int = 0

# ══════════════════════════════════════════════
# TECHNICAL HELPERS & INDICATORS
# ══════════════════════════════════════════════
def get_logo_base64() -> str:
    logo_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "logo.png")
    if os.path.exists(logo_path):
        with open(logo_path, "rb") as f:
            return base64.b64encode(f.read()).decode("utf-8")
    return ""

def ta_rma(series: pd.Series, length: int) -> pd.Series:
    alpha = 1.0 / length
    vals = np.full(len(series), np.nan)
    if len(series) >= length:
        vals[length - 1] = series.iloc[:length].mean()
        for i in range(length, len(series)):
            vals[i] = alpha * series.iloc[i] + (1.0 - alpha) * vals[i - 1]
    return pd.Series(vals, index=series.index)

def tv_rsi(series: pd.Series, length: int = 14) -> pd.Series:
    delta    = series.diff()
    gain     = delta.clip(lower=0.0)
    loss     = (-delta).clip(lower=0.0)
    avg_gain = ta_rma(gain, length)
    avg_loss = ta_rma(loss, length)
    rs       = avg_gain / avg_loss.replace(0.0, np.nan)
    return 100.0 - (100.0 / (1.0 + rs))

def age_str(age_bars: int, tf: str) -> str:
    tf_min = TF_CONFIG[tf]["seconds"] // 60
    mins   = age_bars * tf_min
    days   = mins // 1440
    hrs    = (mins % 1440) // 60
    mns    = mins % 60
    res = []
    if days > 0: res.append(f"{days}D")
    if hrs > 0:  res.append(f"{hrs}H")
    if mns > 0 or not res: res.append(f"{mns}M")
    return " ".join(res)

def f_catName(is_super: bool, is_vol: bool) -> str:
    if is_super and is_vol: return "HIPEX"
    if is_super: return "SEX"
    if is_vol: return "HIP"
    return "REG"

def f_catAllowed(is_std: bool, is_super: bool, is_vol: bool) -> bool:
    return (is_super and SHOW_SUPER_OB) or (is_std and SHOW_STD_OB) or (is_vol and SHOW_VOL_OB)

def format_zone_timestamp(ts_ms: int) -> dict:
    """Converts unix timestamp in milliseconds to UTC and Pakistan (PKT) formatted strings."""
    try:
        dt_utc = datetime.fromtimestamp(ts_ms / 1000.0, tz=timezone.utc)
        dt_pk = dt_utc + timedelta(hours=5)
        return {
            "utc_short": dt_utc.strftime("%d/%m/%y %H:%M UTC"),
            "pk_short": dt_pk.strftime("%d/%m/%y %H:%M PK"),
            "time_utc": dt_utc.strftime("%H:%M UTC"),
            "time_pk": dt_pk.strftime("%H:%M PK"),
            "date_pk": dt_pk.strftime("%d/%m/%y")
        }
    except Exception:
        return {"utc_short": "", "pk_short": "", "time_utc": "", "time_pk": "", "date_pk": ""}

def format_price(val: float) -> str:
    if val >= 100: return f"{val:.2f}"
    if val >= 1:   return f"{val:.4f}"
    return f"{val:.5f}"

# ══════════════════════════════════════════════
# TELEGRAM SENDERS (DISABLE WEB PAGE PREVIEW = TRUE)
# ══════════════════════════════════════════════
def send_telegram_msg(target: str, message: str, reply_markup: dict = None) -> bool:
    if not ENABLE_TELEGRAM:
        return True
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage"
    payload = {
        "chat_id": target,
        "text": message,
        "parse_mode": "HTML",
        "disable_web_page_preview": True,  # REMOVES LARGE LINK PREVIEW BOX
    }
    if reply_markup:
        payload["reply_markup"] = reply_markup
    try:
        res = requests.post(url, json=payload, timeout=12)
        return res.status_code == 200
    except Exception as e:
        print(f"❌ Telegram Msg Error ({target}): {e}")
        return False

def send_telegram_file(target: str, file_path: str, caption: str) -> bool:
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendDocument"
    try:
        with open(file_path, "rb") as f:
            payload = {
                "chat_id": target,
                "caption": caption,
                "parse_mode": "HTML"
            }
            files = {"document": f}
            res = requests.post(url, data=payload, files=files, timeout=30)
            return res.status_code == 200
    except Exception as e:
        print(f"❌ Telegram File Error ({target}): {e}")
        return False

# ══════════════════════════════════════════════
# ORIGINAL CONSOLAS HTML GENERATOR (100% DESIGN & EMBEDDED LOGO RESTORED)
# ══════════════════════════════════════════════
def generate_html_dashboard(results: list, errors: list, scan_time: str, tf: str) -> str:
    total_bull = sum(r["n_bull"] for r in results)
    total_bear = sum(r["n_bear"] for r in results)
    total_rev  = sum(r["n_rev"]  for r in results)
    scanned    = len(results)
    failed     = len(errors)
    tf_upper   = tf.upper()

    logo_b64 = get_logo_base64()
    logo_img_tag = f'<img src="data:image/png;base64,{logo_b64}" class="logo-img" alt="Blueberrien Logo">' if logo_b64 else ''

    def get_sort_key(x):
        rev_age = min((z["age_bars"] for z in x["rev_obs"]), default=999999)
        all_age = min((z["age_bars"] for z in (x["bull_obs"] + x["bear_obs"] + x["rev_obs"])), default=999999)
        return (rev_age, all_age)

    rows_html = ""
    for r in sorted(results, key=get_sort_key):
        sym = r["symbol"]
        src = r["source"]
        price = r["price"]
        all_zones = r["bull_obs"] + r["bear_obs"] + r["rev_obs"]
        tot = len(all_zones)
        if tot == 0:
            continue
        detail_id = f"detail_{sym.replace('/', '_')}"

        sym_clean = sym.upper().replace("/", "").replace(":", "").replace("-", "")
        rows_html += f"""<tr onclick="toggleRow('{detail_id}')" class="main-row" data-sym="{sym.upper()}" data-src="{src}" data-total="{tot}"><td class="sym-cell">{sym}</td><td class="src-{src.lower()}">{src}</td><td class="price-cell" data-sym-clean="{sym_clean}">{format_price(price)}</td><td class="cnt total-cnt">{tot}</td></tr>"""
        
        rows_html += f"""<tr class="detail-row" id="tr_{detail_id}"><td colspan="4"><div class="zone-detail-single" id="{detail_id}"><div class="zone-col-single">"""
        
        if not all_zones:
            rows_html += '<div class="zone-item">No Active Order Blocks Found</div>'
        else:
            for z in sorted(all_zones, key=lambda x: x["age_bars"]):
                z_class = "rev-zone" if z["is_reversal"] else ("bull-zone" if z["is_bull"] else "bear-zone")
                full_tag = z.get("full_tag")
                if not full_tag:
                    seq_str = f"#{z['seq']} " if SHOW_SEQ_NUM and z.get("seq", 0) > 0 else ""
                    full_tag = f"{seq_str}{z.get('cat_tag', 'OB')}"
                hi_str = format_price(z['hi'])
                lo_str = format_price(z['lo'])
                
                direction = ""
                if z["is_reversal"]:
                    acts_bearish = (z["is_bull"] == z["is_reversal"])
                    direction = " | <b style=\'color:#ff5252\'>SHORT RANGE</b>" if acts_bearish else " | <b style=\'color:#00C853\'>LONG RANGE</b>"
                ts_display = f" | <b>{z.get('ts_pk', '')}</b>" if z.get('ts_pk') else f" | Age:{z['age_str']}"
                rows_html += f"""<div class="zone-item {z_class}">{full_tag}{direction} | H:{hi_str} L:{lo_str} | <b>{z['dist_pct']:+.2f}%</b> | RSI:{z['rsi']} | VolX:{z['volx']}X{ts_display}</div>"""
                
        rows_html += """</div></div></td></tr>"""

    if not rows_html:
        rows_html = """<tr><td colspan="4" style="text-align:center; padding:20px; color:#888;">No Active Order Blocks Found</td></tr>"""

    err_html = ""
    if errors:
        err_html = f'<div class="errors"><b>Scan Errors ({failed}):</b> ' + ", ".join([f"{e['symbol']} ({e['reason']})" for e in errors]) + '</div>'

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">\n<link rel="icon" type="image/png" href="https://blackberrien-excellent.github.io/cryptosignal247/favicon.png">\n<meta property="og:title" content="CryptoSignal247 - Live Screener">\n<meta property="og:description" content="24/7 Automated Crypto Trading Signals">\n<meta property="og:image" content="https://blackberrien-excellent.github.io/cryptosignal247/favicon.png">
<title>AIO-XRO Screener {tf_upper} — {scan_time}</title>
<style>
  :root {{
    --bg: #090a10;
    --bg2: #10121d;
    --bg3: #171a2a;
    --card-bg: rgba(23, 26, 42, 0.7);
    --border: #252a3f;
    --border-glow: rgba(0, 229, 255, 0.25);
    --text: #ffffff;
    --cyan: #00e5ff;
    --cyan-glow: rgba(0, 229, 255, 0.4);
    --bull: #00E676;
    --bull-bg: rgba(0, 230, 118, 0.14);
    --bear: #ff5252;
    --bear-bg: rgba(255, 82, 82, 0.14);
    --rev: #00BFFF;
    --rev-bg: rgba(0, 191, 255, 0.14);
    --acc: #536dfe;
    --gold: #ffd700;
    --warning: #ffb74d;
    --warning-bg: rgba(255, 183, 77, 0.08);
    --warning-border: rgba(255, 183, 77, 0.35);
  }}
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  body {{
    background: radial-gradient(circle at 50% 0%, #15182d 0%, var(--bg) 60%);
    color: var(--text);
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "Consolas", monospace, sans-serif;
    font-size: 13px;
    line-height: 1.5;
    min-height: 100vh;
  }}
  
  /* Animations */
  @keyframes pulseGlow {{
    0%, 100% {{ box-shadow: 0 0 12px var(--cyan-glow), inset 0 0 8px rgba(0, 229, 255, 0.2); }}
    50% {{ box-shadow: 0 0 24px rgba(0, 229, 255, 0.7), inset 0 0 14px rgba(0, 229, 255, 0.4); }}
  }}
  @keyframes liveDot {{
    0%, 100% {{ opacity: 1; transform: scale(1); }}
    50% {{ opacity: 0.35; transform: scale(0.85); }}
  }}
  @keyframes gradientShift {{
    0% {{ background-position: 0% 50%; }}
    50% {{ background-position: 100% 50%; }}
    100% {{ background-position: 0% 50%; }}
  }}
  @keyframes slideInUp {{
    from {{ opacity: 0; transform: translateY(14px); }}
    to {{ opacity: 1; transform: translateY(0); }}
  }}

  /* Header Container */
  .header {{
    background: linear-gradient(-45deg, #07080f, #101228, #0b1126, #05060d);
    background-size: 300% 300%;
    animation: gradientShift 14s ease infinite;
    border-bottom: 2px solid var(--cyan);
    box-shadow: 0 4px 20px rgba(0, 229, 255, 0.15);
    padding: 16px 20px;
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 20px;
    flex-wrap: wrap;
  }}
  .header-left {{
    display: flex;
    align-items: center;
    gap: 16px;
    min-width: 280px;
  }}
  .logo-img {{
    width: 74px; height: 74px; object-fit: contain; border-radius: 10px;
    border: 1.5px solid var(--cyan); background: #000; padding: 4px; flex-shrink: 0;
    animation: pulseGlow 3.5s ease-in-out infinite;
    transition: transform 0.3s;
  }}
  .logo-img:hover {{ transform: scale(1.05) rotate(1deg); }}
  .header-content {{ display: flex; flex-direction: column; gap: 4px; }}
  .header-title-wrap {{ display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }}
  .header-title {{
    font-size: 21px; color: var(--cyan); font-weight: 800; letter-spacing: 1.4px; text-transform: uppercase;
    text-shadow: 0 0 10px rgba(0, 229, 255, 0.45);
  }}
  .live-badge {{
    display: inline-flex; align-items: center; gap: 6px;
    background: rgba(0, 230, 118, 0.15); border: 1px solid var(--bull);
    color: var(--bull); font-size: 10.5px; font-weight: 800; padding: 2px 8px;
    border-radius: 12px; letter-spacing: 0.8px; text-transform: uppercase;
  }}
  .live-dot {{
    width: 7px; height: 7px; background: var(--bull); border-radius: 50%;
    box-shadow: 0 0 8px var(--bull);
    animation: liveDot 1.4s ease-in-out infinite;
  }}
  .header-sub {{ font-size: 12px; color: #a4adca; }}
  .header-sub b {{ color: var(--cyan); }}
  .header-links {{ font-size: 12px; font-weight: bold; display: flex; gap: 10px; flex-wrap: wrap; margin-top: 2px; }}
  .header-link {{
    color: var(--cyan); text-decoration: none; padding: 4px 10px; border-radius: 6px;
    background: transparent; border: 1px solid rgba(0, 229, 255, 0.25);
    transition: all 0.25s ease; display: inline-flex; align-items: center; gap: 5px;
  }}
  .header-link:hover {{
    color: #fff; background: rgba(0, 229, 255, 0.25);
    border: none; transform: translateY(-2px);
    box-shadow: 0 4px 12px rgba(0, 229, 255, 0.35);
  }}
  .btn-icon {{ display: inline-block; vertical-align: middle; flex-shrink: 0; transition: transform 0.2s; }}
  .header-link:hover .btn-icon {{ transform: scale(1.15); }}
  .link-tg {{ color: #29b6f6; border-color: rgba(41, 182, 246, 0.4); background: rgba(41, 182, 246, 0.1); }}
  .link-tg:hover {{ background: rgba(41, 182, 246, 0.3); border-color: #29b6f6; color: #fff; box-shadow: 0 4px 14px rgba(41, 182, 246, 0.4); }}
  .link-tv {{ color: #29b6f6; border-color: rgba(41, 182, 246, 0.4); background: rgba(41, 182, 246, 0.1); }}
  .link-tv:hover {{ background: rgba(41, 182, 246, 0.3); border-color: #29b6f6; color: #fff; box-shadow: 0 4px 14px rgba(41, 182, 246, 0.4); }}
  .link-fb {{ color: #1877f2; border-color: rgba(24, 119, 242, 0.4); background: rgba(24, 119, 242, 0.1); }}
  .link-fb:hover {{ background: rgba(24, 119, 242, 0.3); border-color: #1877f2; color: #fff; box-shadow: 0 4px 14px rgba(24, 119, 242, 0.4); }}
    /* Islamic Centerpiece Art */
  .header-center {{
    display: flex;
    align-items: center;
    justify-content: center;
    padding: 6px 16px;
    background: transparent;
    border: none; background: transparent;
    border-radius: 8px;
    flex: 0 0 auto;
    transition: all 0.3s ease;
  }}
  .header-center:hover {{
    border: none;
    box-shadow: none;
    background: transparent;
  }}
  .islamic-calligraphy-img {{
    height: 68px;
    width: auto;
    max-width: 260px;
    object-fit: contain;
    filter: drop-shadow(0 0 8px rgba(0, 229, 255, 0.6));
    transition: transform 0.3s ease, filter 0.3s ease;
  }}
  .islamic-calligraphy-img:hover {{
    transform: scale(1.04);
    filter: drop-shadow(0 0 14px rgba(0, 229, 255, 0.9));
  }}
  .header-disclaimer {{
    flex: 0 1 420px;
    max-width: 450px;
    background: rgba(255, 179, 0, 0.04);
    border: 1px solid rgba(255, 179, 0, 0.3);
    border-radius: 8px;
    padding: 10px 14px;
    color: #e2e8f0;
    font-size: 11px;
    line-height: 1.45;
  }}
  .disclaimer-badge {{
    color: #ffb300;
    font-weight: 800;
    font-size: 10.5px;
    letter-spacing: 0.8px;
    text-transform: uppercase;
    margin-bottom: 5px;
    display: flex;
    align-items: center;
    gap: 5px;
  }}
  .header-disclaimer p {{
    margin: 0;
    color: #cbd5e1;
  }}

  /* Stats Bar */
  .stats {{ display: flex; gap: 12px; padding: 12px 20px; background: var(--bg2); border-bottom: 1px solid var(--border); flex-wrap: wrap; }}
  .stat {{
    padding: 8px 14px; border-radius: 6px; background: var(--bg3); border: 1px solid var(--border); font-size: 12px;
    transition: transform 0.2s, border-color 0.2s;
  }}
  .stat:hover {{ transform: translateY(-2px); border: none; }}
  .stat b {{ color: var(--cyan); }}
  .stat.s-bull b {{ color: var(--bull); }} .stat.s-bear b {{ color: var(--bear); }} .stat.s-rev b {{ color: var(--rev); }}

  /* Legend */
  .legend {{ padding: 9px 20px; display: flex; gap: 16px; font-size: 11px; background: var(--bg2); border-bottom: 1px solid var(--border); flex-wrap: wrap; font-weight: bold; align-items: center; }}
  .lg {{ display: flex; align-items: center; gap: 6px; }}
  .dot {{ width: 10px; height: 10px; border-radius: 2px; }}
  .dot-bull {{ background: var(--bull); }} .dot-bear {{ background: var(--bear); }} .dot-rev {{ background: var(--rev); }}
  .legend-hint {{ margin-left: auto; color: var(--cyan); font-weight: normal; }}

  /* Controls */
  .controls {{ padding: 12px 20px; background: var(--bg2); border-bottom: 1px solid var(--border); display: flex; gap: 10px; align-items: center; flex-wrap: wrap; }}
  .controls label {{ color: #fff; font-size: 12px; font-weight: bold; }}
  .controls input, .controls select {{
    background: var(--bg3); color: #fff; border: 1px solid var(--border); padding: 7px 12px; border-radius: 6px; font-size: 12px;
    transition: border-color 0.2s, box-shadow 0.2s;
  }}
  .controls input:focus, .controls select:focus {{
    outline: none; border: none; box-shadow: 0 0 8px var(--cyan-glow);
  }}
  .btn {{
    padding: 7px 16px; background: var(--acc); color: #fff; border: none; border-radius: 6px; cursor: pointer; font-size: 12px; font-weight: bold;
    transition: all 0.2s ease;
  }}
  .btn:hover {{ background: #6779fe; transform: translateY(-1px); box-shadow: 0 4px 12px rgba(83, 109, 254, 0.4); }}

  /* Table and Details */
  .wrap {{ padding: 16px 20px; overflow-x: auto; -webkit-overflow-scrolling: touch; }}
  table {{ width: 100%; border-collapse: collapse; min-width: 580px; }}
  th {{ background: var(--bg3); color: var(--cyan); font-size: 12px; font-weight: bold; padding: 11px 12px; text-align: left; border-bottom: 1px solid var(--border); cursor: pointer; position: sticky; top: 0; user-select: none; }}
  th:hover {{ color: #fff; }}
  .main-row {{ cursor: pointer; transition: background 0.15s; }}
  .main-row:hover {{ background: rgba(0, 229, 255, 0.05); }}
  td {{ padding: 9px 12px; border-bottom: 1px solid var(--border); color: #fff; }}
  .sym-cell {{ font-weight: bold; font-size: 14px; transition: color 0.4s ease, text-shadow 0.4s ease; }} .price-cell {{ font-weight: bold; transition: color 0.4s ease, background 0.4s ease; border-radius: 4px; padding: 2px 4px; }}
  .price-up {{ color: #00ff88 !important; text-shadow: 0 0 8px rgba(0,255,136,0.6); }}
  .price-down {{ color: #ff3366 !important; text-shadow: 0 0 8px rgba(255,51,102,0.6); }}
  .collapsible-content.collapsed {{ display: none !important; }}
  .arrow-rotated {{ transform: rotate(-90deg) !important; }}
  .src-mexc {{ color: #ff9900; font-size: 11px; font-weight: bold; }} .src-bybit {{ color: #f6a416; font-size: 11px; font-weight: bold; }}
  .cnt {{ text-align: center; font-weight: bold; }} .total-cnt {{ color: var(--cyan); font-size: 14px; }}
  .detail-row {{ display: table-row; }} .detail-row.collapsed {{ display: none; }}
  .zone-detail-single {{ padding: 12px 14px; background: var(--bg2); border-radius: 6px; margin: 4px 0; border: 1px solid var(--border); }}
  .zone-hdr-combined {{ font-size: 12px; font-weight: bold; padding: 6px 12px; border-radius: 4px; background: var(--bg3); margin-bottom: 8px; border: 1px solid var(--border); }}
  .bull-txt {{ color: var(--bull); }} .bear-txt {{ color: var(--bear); }} .rev-txt {{ color: var(--rev); }}
  .zone-col-single {{ display: flex; flex-direction: column; gap: 4px; }}
  .zone-item {{
    padding: 7px 12px; border-radius: 5px; font-size: 11.5px; font-weight: bold; border-left: 3px solid transparent;
    transition: transform 0.15s;
  }}
  .zone-item:hover {{ transform: translateX(3px); }}
  .bull-zone {{ background: var(--bull-bg); border-left-color: var(--bull); }}
  .bear-zone {{ background: var(--bear-bg); border-left-color: var(--bear); }}
  .rev-zone {{ background: var(--rev-bg); border-left-color: var(--rev); }}
  .errors {{ margin: 14px 20px; padding: 12px 16px; background: rgba(255,68,68,0.08); border: 1px solid rgba(255,68,68,0.3); border-radius: 6px; }}

  /* Pro Trading Guide Section */
  .trading-guide-section {{
    padding: 16px 20px;
    background: linear-gradient(180deg, rgba(8, 11, 24, 0.95) 0%, rgba(13, 17, 34, 0.85) 100%);
    border-bottom: 1px solid var(--border);
  }}
  .guide-header {{
    display: flex;
    justify-content: space-between;
    align-items: center;
    margin-bottom: 14px;
    flex-wrap: wrap;
    gap: 10px;
  }}
  .guide-title {{
    font-size: 14px;
    font-weight: 800;
    color: #ffeb3b;
    letter-spacing: 0.8px;
    text-transform: uppercase;
    display: flex;
    align-items: center;
    gap: 8px;
    text-shadow: 0 0 10px rgba(255, 235, 59, 0.35);
  }}
  .guide-pill {{
    background: rgba(255, 215, 0, 0.12);
    border: 1px solid rgba(255, 215, 0, 0.4);
    color: #ffd700;
    font-size: 11px;
    font-weight: 700;
    padding: 3px 10px;
    border-radius: 12px;
  }}
  .guide-grid {{
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(280px, 1fr));
    gap: 14px;
  }}
  .guide-card {{
    background: rgba(16, 21, 44, 0.7);
    border: 1px solid rgba(0, 229, 255, 0.2);
    border-radius: 10px;
    padding: 16px;
    transition: all 0.3s cubic-bezier(0.4, 0, 0.2, 1);
    position: relative;
    overflow: hidden;
  }}
  .guide-card:hover {{
    transform: translateY(-4px);
    border: none;
    box-shadow: 0 8px 24px rgba(0, 229, 255, 0.2);
    background: rgba(20, 28, 58, 0.85);
  }}
  .guide-card-icon {{
    font-size: 22px;
    margin-bottom: 8px;
  }}
  .guide-card-title {{
    font-size: 13.5px;
    font-weight: 700;
    color: #fff;
    margin-bottom: 8px;
    letter-spacing: 0.4px;
  }}
  .guide-card-text {{
    font-size: 12px;
    color: #a4adca;
    line-height: 1.55;
  }}
  .guide-card-text b {{
    color: var(--cyan);
  }}

  /* Responsive Media Queries (Mobile, Tablet, Chromebook, Laptop, PC) */
  @media (max-width: 900px) {{
    .header {{ flex-direction: column; align-items: center; text-align: center; gap: 14px; padding: 14px; }}
    .header-left {{ flex-direction: column; align-items: center; text-align: center; }}
    .header-title-wrap {{ justify-content: center; }}
    .header-links {{ justify-content: center; }}
    .header-center {{ width: 100%; max-width: 320px; }}
    .header-disclaimer {{ max-width: 100%; width: 100%; flex: none; }}
    .legend-hint {{ margin-left: 0; width: 100%; }}
    .guide-grid {{ grid-template-columns: 1fr; }}
  }}
  @media (max-width: 600px) {{
    body {{ font-size: 12px; }}
    .header {{ padding: 12px; }}
    .header-left {{ gap: 12px; min-width: auto; }}
    .logo-img {{ width: 56px; height: 56px; }}
    .header-title {{ font-size: 17px; }}
    .trading-guide-section, .stats, .legend, .controls, .wrap {{ padding: 10px 12px; }}
    .stat {{ padding: 5px 10px; font-size: 11px; }}
    .controls {{ flex-direction: column; align-items: stretch; gap: 8px; }}
    .controls input, .controls select, .controls .btn {{ width: 100%; }}
    table {{ min-width: 480px; }}
    th, td {{ padding: 7px 8px; }}
  }}

  /* Site Footer */
  .site-footer {{
    background: linear-gradient(180deg, #0b0d18 0%, #05060a 100%);
    border-top: 1px solid var(--border);
    margin-top: 30px;
    padding: 24px 20px 20px;
    color: #8f97b0;
    font-size: 12px;
  }}
  .footer-container {{
    max-width: 1400px;
    margin: 0 auto;
    display: flex;
    flex-direction: column;
    gap: 16px;
  }}
  .footer-top {{
    display: flex;
    justify-content: space-between;
    align-items: center;
    flex-wrap: wrap;
    gap: 16px;
  }}
  .footer-title {{
    font-size: 15px;
    font-weight: 800;
    color: var(--cyan);
    letter-spacing: 1px;
    text-transform: uppercase;
  }}
  .footer-tagline {{
    font-size: 11.5px;
    color: #6c728a;
    margin-top: 2px;
  }}
  .footer-links {{
    display: flex;
    gap: 16px;
    flex-wrap: wrap;
  }}
  .footer-link {{
    color: #a4adca;
    text-decoration: none;
    font-size: 12px;
    font-weight: 600;
    transition: color 0.2s;
  }}
  .footer-link:hover {{
    color: var(--cyan);
  }}
  .footer-divider {{
    height: 1px;
    background: linear-gradient(90deg, transparent, var(--border), transparent);
  }}
  .footer-bottom {{
    display: flex;
    justify-content: space-between;
    align-items: center;
    flex-wrap: wrap;
    gap: 10px;
    font-size: 11.5px;
    color: #646a82;
  }}
  .footer-copy b {{
    color: #cbd2e8;
  }}
  .footer-disclaimer-mini {{
    color: #555b70;
  }}
  @media (max-width: 768px) {{
    .footer-top, .footer-bottom {{
      flex-direction: column;
      align-items: flex-start;
      gap: 10px;
    }}
  }}

  /* Top Navigation Switcher Bar */
  .global-nav {{
    background: #08070d;
    padding: 8px 20px;
    border-bottom: 1px solid #1c2035;
    display: flex;
    gap: 12px;
    align-items: center;
    flex-wrap: wrap;
  }}
  .global-nav-label {{
    color: #8897ad;
    font-size: 11px;
    font-weight: 700;
    text-transform: uppercase;
    letter-spacing: 0.8px;
  }}
  .nav-btn {{
    padding: 5px 14px;
    border-radius: 6px;
    font-weight: 800;
    text-decoration: none;
    font-size: 12px;
    transition: all 0.2s;
  }}
  .nav-btn-active {{
    background: rgba(0, 230, 118, 0.2);
    color: #00E676;
    border: 1px solid #00E676;
    box-shadow: 0 0 10px rgba(0, 230, 118, 0.3);
  }}
  .nav-btn-inactive {{
    background: rgba(0, 229, 255, 0.1);
    color: #00e5ff;
    border: 1px solid rgba(0, 229, 255, 0.3);
  }}
  .nav-btn-inactive:hover {{
    background: rgba(0, 229, 255, 0.25);
    color: #fff;
  }}

</style>
</head>
<body>
<!-- Global Navigation Tabs -->
<div class="global-nav">
  <span class="global-nav-label">Select Screener:</span>
  <a href="https://blackberrien-excellent.github.io/cryptosignal247/" class="nav-btn nav-btn-active">AIO-XRO</a>
  <a href="https://blackberrien-excellent.github.io/cryptosignal247/aio-fvg" class="nav-btn nav-btn-inactive">AIO-FVG</a>
  <a href="https://blackberrien-excellent.github.io/cryptosignal247/aio-rsiema" class="nav-btn nav-btn-inactive">AIO-RSIEMA</a>
  <a href="https://blackberrien-excellent.github.io/cryptosignal247/aio-rsivwap" class="nav-btn nav-btn-inactive">AIO-RSIVWAP</a>
  <a href="https://blackberrien-excellent.github.io/cryptosignal247/aio-sema" class="nav-btn nav-btn-inactive">AIO-SEMA</a>
  <a href="https://blackberrien-excellent.github.io/cryptosignal247/aio-orb" class="nav-btn nav-btn-inactive">AIO-ORB</a>
  <a href="https://blackberrien-excellent.github.io/cryptosignal247/aio-wmals" class="nav-btn nav-btn-inactive">AIO-WMALS</a>
  <a href="https://blackberrien-excellent.github.io/cryptosignal247/aio-wmaext" class="nav-btn nav-btn-inactive">AIO-WMAEXT</a>
</div>

<div class="header">
  <div class="header-left">
    {logo_img_tag}
    <div class="header-content">
      <div class="header-title-wrap">
        <div class="header-title">AIO-XRO SCREENER ({tf_upper})</div>
        <div class="live-badge"><span class="live-dot"></span> LIVE 24/7</div>
      </div>
      <div class="header-sub">Developed by <b>Ghazi Abbas Haider</b></div>
      <div class="header-links">
        <a href="https://t.me/CryptoPremiumLab" target="_blank" class="header-link link-tg"><svg class="btn-icon icon-tg" viewBox="0 0 24 24" width="16" height="16" fill="currentColor"><path d="M12 2C6.48 2 2 6.48 2 12s4.48 10 10 10 10-4.48 10-10S17.52 2 12 2zm4.64 6.8c-.15 1.58-.8 5.42-1.13 7.19-.14.75-.42 1-.68 1.03-.58.05-1.02-.38-1.58-.75-.88-.58-1.38-.94-2.23-1.5-.99-.65-.35-1.01.22-1.59.15-.15 2.71-2.48 2.76-2.69a.2.2 0 00-.05-.18c-.06-.05-.14-.03-.21-.02-.09.02-1.49.95-4.22 2.79-.4.27-.76.41-1.08.4-.36-.01-1.04-.2-1.55-.37-.63-.2-1.12-.31-1.08-.66.02-.18.27-.36.74-.55 2.92-1.27 4.86-2.11 5.83-2.51 2.78-1.16 3.35-1.36 3.73-1.36.08 0 .27.02.39.12.1.08.13.19.14.27-.01.06.01.24 0 .38z"/></svg> Telegram</a>
        <a href="https://www.tradingview.com/u/Blueberrien-Excellent" target="_blank" class="header-link link-tv"><svg class="btn-icon icon-tv" viewBox="0 0 36 28" width="18" height="14" fill="currentColor"><path d="M14 22H7V6h7v16zm1-16h7v16h-7V6zm8 16h7v-9h-7v9z"/></svg> TradingView</a>
        <a href="https://www.facebook.com/share/1En4Kxkwn3/" target="_blank" class="header-link link-fb"><svg class="btn-icon icon-fb" viewBox="0 0 24 24" width="16" height="16" fill="currentColor"><path d="M24 12.073c0-6.627-5.373-12-12-12s-12 5.373-12 12c0 5.99 4.388 10.954 10.125 11.854v-8.385H7.078v-3.47h3.047V9.43c0-3.007 1.792-4.669 4.533-4.669 1.312 0 2.686.235 2.686.235v2.953H15.83c-1.491 0-1.956.925-1.956 1.874v2.25h3.328l-.532 3.47h-2.796v8.385C19.612 23.027 24 18.062 24 12.073z"/></svg> Facebook</a>
      </div>
      <div class="header-sub">Scan: <b style="color:var(--cyan);">{scan_time}</b></div>
    </div>
  </div>
      <div class="header-center">
    <img src="https://blackberrien-excellent.github.io/cryptosignal247/bismillah_durood.png" class="islamic-calligraphy-img" alt="Bismillah &amp; Durood Sharif Calligraphy">
  </div>
  <div class="header-disclaimer">
    <div class="disclaimer-badge" onclick="toggleSection('disclaimerContent', 'disclaimerArrow')" style="cursor:pointer; display:flex; justify-content:space-between; align-items:center; user-select:none;">
      <span>&#9888; Risk Warning &amp; Legal Disclaimer</span>
      <span id="disclaimerArrow" style="font-size:11px; transition:transform 0.2s;">&#9660;</span>
    </div>
    <div id="disclaimerContent" class="collapsible-content collapsed">
      <p>Cryptocurrency trading carries substantial financial risk and high market volatility. All data, order blocks, and signals generated on this screener are strictly for informational and educational purposes only, and do not constitute financial, investment, or legal advice. Always conduct your own research (DYOR) and apply strict risk management. Trade at your own risk.</p>
    </div>
  </div>
</div>

<!-- Pro Trading Guide & Single-Coin Strategy Section -->
<div class="trading-guide-section">
  <div class="guide-header" onclick="toggleSection('guideGrid', 'guideArrow')" style="cursor:pointer; user-select:none;">
    <div class="guide-title">
      <span>&#128161; Essential Trading Guide &amp; Risk Strategy</span>
      <span id="guideArrow" style="font-size:12px; color:var(--cyan); transition:transform 0.2s; margin-left:8px;">&#9660;</span>
    </div>
    <div class="guide-pill">&#10004; Golden Rules (Click to Expand / Collapse)</div>
  </div>
  <div class="guide-grid collapsible-content collapsed" id="guideGrid">
    <div class="guide-card">
      <div class="guide-card-icon">&#9878;</div>
      <div class="guide-card-title">1. Single-Coin Mastery (Recommended)</div>
      <div class="guide-card-text">
        Focus on <b>trading 1 to 2 specific coins maximum</b> at a time. Tracking a single coin continuously allows you to master its liquidity behavior, intraday volatility rhythms, and historical pump &amp; dump dynamics.
      </div>
    </div>
    <div class="guide-card">
      <div class="guide-card-icon">&#128683;</div>
      <div class="guide-card-title">2. Avoid Overtrading (FOMO Discipline)</div>
      <div class="guide-card-text">
        <span class="highlight-warn">Do not chase or trade every coin that appears!</span> Entering unfamiliar coins without studying their volume depth, fundamental news, and historical key levels drastically increases risk. Prioritize Quality setups over Quantity.
      </div>
    </div>
    <div class="guide-card">
      <div class="guide-card-icon">&#128200;</div>
      <div class="guide-card-title">3. Zone Retest &amp; Range Execution (SL)</div>
      <div class="guide-card-text">
        Treat screener signals as defined <b>Long Range</b> (support/demand) or <b>Short Range</b> (resistance/supply) setups, not blind market entries. Always wait for a confirmation candle bounce/retest inside the zone before executing, and set a disciplined Stop-Loss (SL) just beyond range boundaries.
      </div>
    </div>
  </div>
  
</div>
<div class="stats">
  <div class="stat">Total Scanned: <b>{scanned}</b></div>
  <div class="stat s-bull">Bull OBs: <b>{total_bull}</b></div>
  <div class="stat s-bear">Bear OBs: <b>{total_bear}</b></div>
  <div class="stat s-rev">Reversals: <b>{total_rev}</b></div>
  <div class="stat">Failed: <b>{failed}</b></div>
</div>
<div class="legend">
  <div class="lg"><div class="dot dot-bull"></div> Bull OB = Demand / Support</div>
  <div class="lg"><div class="dot dot-bear"></div> Bear OB = Supply / Resistance</div>
  <div class="lg"><div class="dot dot-rev"></div> Reversal = Zone Flipped Role</div>
  
</div>
<div class="controls">
  <label>Filter:</label>
  <input type="text" id="symSearch" placeholder="Symbol..." oninput="filterTable()">
  <label>Min Total OBs:</label>
  <input type="number" id="minOBs" value="0" min="0" style="width:60px;" oninput="filterTable()">
  <label>Exchange:</label>
  <select id="srcFilter" onchange="filterTable()">
    <option value="All">All Exchanges</option>
    <option value="Binance" selected>Binance Futures</option>
    <option value="Bybit">Bybit</option>
    <option value="MEXC">MEXC</option>
  </select>
  <button class="btn" onclick="resetFilters()">Reset</button>
</div>
<div class="wrap">
<table id="mainTable">
<thead>
  <tr>
    <th onclick="sortTable(0)">Symbol</th>
    <th onclick="sortTable(1)">Exchange</th>
    <th onclick="sortTable(2)">Price</th>
    <th onclick="sortTable(3)" style="text-align:center;">Total Order Blocks</th>
  </tr>
</thead>
<tbody>
{rows_html}
</tbody>
</table>
</div>
{err_html}
<!-- Official Footer -->
<footer class="site-footer">
  <div class="footer-container">
    <div class="footer-top">
      <div class="footer-brand">
        <div class="footer-title">CryptoSignal247 &bull; AIO-XRO</div>
        <div class="footer-tagline">Automated 24/7 Smart Money Concepts (SMC) &amp; Order Block Detection Terminal</div>
      </div>
      <div class="footer-links">
        <a href="https://t.me/CryptoPremiumLab" target="_blank" class="footer-link">Telegram Community</a>
        <a href="https://www.tradingview.com/u/Blueberrien-Excellent" target="_blank" class="footer-link">TradingView Scripts</a>
        <a href="https://www.facebook.com/share/1En4Kxkwn3/" target="_blank" class="footer-link">Facebook Page</a>
      </div>
    </div>
    <div class="footer-divider"></div>
    <div class="footer-bottom">
      <div class="footer-copy">&copy; 2026 <b>CryptoSignal247</b>. All rights reserved. Developed by <b>Ghazi Abbas Haider</b>.</div>
      <div class="footer-disclaimer-mini">For educational &amp; research purposes only. Not financial advice. Trade responsibly.</div>
    </div>
  </div>
</footer>


<script>
function toggleSection(contentId, arrowId) {{
  var content = document.getElementById(contentId);
  var arrow = document.getElementById(arrowId);
  if (content) {{
    content.classList.toggle("collapsed");
  }}
  if (arrow) {{
    arrow.classList.toggle("arrow-rotated");
  }}
}}

function formatLivePrice(val) {{
  if (isNaN(val)) return "";
  if (val >= 100) return val.toFixed(2);
  if (val >= 1) return val.toFixed(4);
  return val.toFixed(5);
}}

var lastPrices = {{}};

function applyLivePrice(sym, newPrice) {{
  var clean = sym.toUpperCase();
  var candidates = [clean, clean + "USDT", clean.replace("USDT", "")];
  var cells = document.querySelectorAll("td.price-cell[data-sym-clean]");
  cells.forEach(function(cell) {{
    var cSym = (cell.getAttribute("data-sym-clean") || "").toUpperCase();
    if (candidates.indexOf(cSym) !== -1 || candidates.indexOf(cSym + "USDT") !== -1) {{
      var oldPrice = lastPrices[cSym];
      if (oldPrice !== undefined && oldPrice !== newPrice) {{
        cell.classList.remove("price-up", "price-down");
        var row = cell.closest("tr");
        var symCell = row ? row.querySelector(".sym-cell") : null;
        if (symCell) symCell.classList.remove("price-up", "price-down");
        
        void cell.offsetWidth;
        var dirClass = (newPrice > oldPrice) ? "price-up" : "price-down";
        cell.classList.add(dirClass);
        if (symCell) symCell.classList.add(dirClass);
        
        setTimeout(function() {{
          cell.classList.remove("price-up", "price-down");
          if (symCell) symCell.classList.remove("price-up", "price-down");
        }}, 1200);
      }}
      lastPrices[cSym] = newPrice;
      cell.textContent = formatLivePrice(newPrice);
    }}
  }});
}}

function updateLivePrices() {{
  // 1. Fetch from Binance
  fetch("https://api.binance.com/api/v3/ticker/price")
    .then(function(res) {{ return res.json(); }})
    .then(function(data) {{
      if (Array.isArray(data)) {{
        for (var i = 0; i < data.length; i++) {{
          var s = data[i].symbol;
          var p = parseFloat(data[i].price);
          if (s.endsWith("USDT")) {{
            var base = s.slice(0, -4);
            applyLivePrice(base, p);
          }}
          applyLivePrice(s, p);
        }}
      }}
    }})
    .catch(function(e) {{}});

  // 2. Fallback / supplement from Bybit for coins not on Binance
  fetch("https://api.bybit.com/v5/market/tickers?category=spot")
    .then(function(res) {{ return res.json(); }})
    .then(function(data) {{
      if (data && data.result && Array.isArray(data.result.list)) {{
        var list = data.result.list;
        for (var j = 0; j < list.length; j++) {{
          var s = list[j].symbol;
          var p = parseFloat(list[j].lastPrice);
          if (s.endsWith("USDT")) {{
            var base = s.slice(0, -4);
            applyLivePrice(base, p);
          }}
          applyLivePrice(s, p);
        }}
      }}
    }})
    .catch(function(e) {{}});
}}

// Run ticker every 3 seconds
setInterval(updateLivePrices, 3000);
window.addEventListener("DOMContentLoaded", function() {{
  setTimeout(updateLivePrices, 500);
}});

function toggleRow(id) {{
  var tr = document.getElementById("tr_" + id);
  if (tr) tr.classList.toggle("open");
}}
function filterTable() {{
  var symVal = document.getElementById("symSearch").value.toUpperCase();
  var minOBs = parseInt(document.getElementById("minOBs").value) || 0;
  var srcVal = document.getElementById("srcFilter").value;
  document.querySelectorAll("#mainTable tbody tr.main-row").forEach(function(row) {{
    var sym = row.getAttribute("data-sym") || "";
    var src = row.getAttribute("data-src") || "";
    var total = parseInt(row.getAttribute("data-total")) || 0;
    var next = row.nextElementSibling;
    if (sym.includes(symVal) && total >= minOBs && (srcVal === "All" || src === srcVal)) {{
      row.style.display = "";
    }} else {{
      row.style.display = "none";
      if (next && next.classList.contains("detail-row")) {{ next.style.display = "none"; next.classList.remove("open"); }}
    }}
  }});
}}
function resetFilters() {{
  document.getElementById("symSearch").value = "";
  document.getElementById("minOBs").value = "0";
  document.getElementById("srcFilter").value = "All";
  filterTable();
}}
function sortTable(n) {{
  var table = document.getElementById("mainTable");
  var switching = true, dir = "asc", switchcount = 0;
  while (switching) {{
    switching = false;
    var rows = table.querySelectorAll("tbody tr.main-row");
    for (var i = 0; i < rows.length - 1; i++) {{
      var shouldSwitch = false;
      var x = rows[i].getElementsByTagName("TD")[n];
      var y = rows[i+1].getElementsByTagName("TD")[n];
      var xVal = x.textContent || x.innerText;
      var yVal = y.textContent || y.innerText;
      var xNum = parseFloat(xVal), yNum = parseFloat(yVal);
      if (!isNaN(xNum) && !isNaN(yNum)) {{
        if (dir == "asc" && xNum > yNum) {{ shouldSwitch = true; break; }}
        if (dir == "desc" && xNum < yNum) {{ shouldSwitch = true; break; }}
      }} else {{
        if (dir == "asc" && xVal.toLowerCase() > yVal.toLowerCase()) {{ shouldSwitch = true; break; }}
        if (dir == "desc" && xVal.toLowerCase() < yVal.toLowerCase()) {{ shouldSwitch = true; break; }}
      }}
    }}
    if (shouldSwitch) {{
      var detailY = rows[i+1].nextElementSibling;
      rows[i].parentNode.insertBefore(rows[i+1], rows[i]);
      if (detailY) rows[i].parentNode.insertBefore(detailY, rows[i]);
      switching = true; switchcount++;
    }} else if (switchcount == 0 && dir == "asc") {{
      dir = "desc"; switching = true;
    }}
  }}
}}
</script>
</body>
</html>"""

# ══════════════════════════════════════════════
# SIMULATOR ENGINE (100% PINE SCRIPT v6 PARITY)
# ══════════════════════════════════════════════
def simulate_aio_xro(df: pd.DataFrame, tf: str) -> dict:
    n = len(df)
    if n < RSI_LEN + VOL_LEN + 10:
        return {"error": "insufficient data", "bull_obs": [], "bear_obs": [], "rev_obs": [], "price": 0.0, "chg_24h": 0.0}

    op = df["open"].values
    hi = df["high"].values
    lo = df["low"].values
    cl = df["close"].values
    vol = df["volume"].values
    ts_arr = df["ts"].values

    # RSI Source
    if   RSI_SOURCE == "Low":   src = pd.Series(lo, index=df.index)
    elif RSI_SOURCE == "Close": src = pd.Series(cl, index=df.index)
    elif RSI_SOURCE == "High":  src = pd.Series(hi, index=df.index)
    elif RSI_SOURCE == "Open":  src = pd.Series(op, index=df.index)
    elif RSI_SOURCE == "HL2":   src = pd.Series((hi + lo) / 2.0, index=df.index)
    elif RSI_SOURCE == "HLC3":  src = pd.Series((hi + lo + cl) / 3.0, index=df.index)
    elif RSI_SOURCE == "OHLC4": src = pd.Series((op + hi + lo + cl) / 4.0, index=df.index)
    else:                       src = pd.Series(cl, index=df.index)

    rsi_arr  = tv_rsi(src, RSI_LEN).values
    bc_arr   = tv_rsi(src, RSI_LEN).values
    vsma_arr = df["volume"].rolling(VOL_LEN, min_periods=VOL_LEN).mean().values
    volx_arr = np.where(vsma_arr > 0, vol / vsma_arr, 0.0)

    hl_arr   = hi - lo
    safe_hl  = np.where(hl_arr > 0, hl_arr, 1.0)
    bvol_arr = np.where(hl_arr > 0, vol * (cl - lo) / safe_hl, vol * 0.5)
    svol_arr = vol - bvol_arr

    buy_ratio_arr = np.zeros(n)
    bq, sq = [], []
    for i in range(n):
        bq.append(float(bvol_arr[i]))
        sq.append(float(svol_arr[i]))
        if len(bq) > VOL_LEN:
            bq.pop(0)
            sq.pop(0)
        rb, rs_ = sum(bq), sum(sq)
        buy_ratio_arr[i] = rb / (rb + rs_) if (rb + rs_) > 0 else 0.5

    # UTC Day-Start Bars & Sequence Counter
    day_ids = (ts_arr.astype("int64") // 86400000)
    day_starts: List[int] = []
    
    global_seq_counter = 0
    last_seq_bar = -1

    days_back_map = {
        "Live": 0, "1D Back": 1, "2D Back": 2, "3D Back": 3, "4D Back": 4, "5D Back": 5, "6D Back": 6,
        "1W Back": 7, "2W Back": 14, "3W Back": 21, "1M Back": 30, "2M Back": 60, "3M Back": 90,
        "4M Back": 120, "6M Back": 180,
    }
    days_back = days_back_map.get(LB_CHOICE, -1)
    is_infinite = LB_CHOICE == "Infinite" or days_back < 0

    def get_day_cutoff(known_days: List[int]) -> int:
        if is_infinite or not known_days: return 0
        idx = min(days_back, len(known_days) - 1)
        return known_days[idx]

    ledger_bull: List[Zone] = []
    ledger_bear: List[Zone] = []
    mit_bull_side: List[Zone] = []
    mit_bear_side: List[Zone] = []

    bcob_bull: List[BcZone] = []
    bcob_bear: List[BcZone] = []

    def mit_push(z: Zone):
        pool = mit_bull_side if z.is_bull else mit_bear_side
        pool.append(z)
        if len(pool) > MIT_CAP:
            pool.pop(0)

    def rev_override(rz: Zone):
        if ALLOW_REV_OVERRIDE and rz.is_reversal:
            led = ledger_bull if rz.is_bull else ledger_bear
            if len(led) > 0:
                kill = -1
                for idx, v in enumerate(led):
                    if rz.lo < v.hi and rz.hi > v.lo:
                        if rz.c_score > v.c_score:
                            kill = idx
                        break
                if kill >= 0:
                    ov = led.pop(kill)
                    ov.is_mitigated = True
                    mit_push(ov)

    def try_commit(z: Zone) -> bool:
        led = ledger_bull if z.is_bull else ledger_bear
        ok = True
        if len(led) > 0:
            ov_idx = -1
            for idx, e in enumerate(led):
                if z.lo <= e.hi and z.hi >= e.lo:
                    ov_idx = idx
                    break
            if ov_idx >= 0:
                e = led[ov_idx]
                if z.c_score > e.c_score:
                    led.pop(ov_idx)
                else:
                    ok = False
        if ok and len(led) >= MAX_OB_PER_SIDE:
            w_idx, w_sc = -1, 1.0e10
            for idx, e in enumerate(led):
                if e.c_score < w_sc:
                    w_sc = e.c_score
                    w_idx = idx
            if w_idx >= 0 and z.c_score > w_sc:
                led.pop(w_idx)
            else:
                ok = False
        if ok:
            led.append(z)
        return ok

    # MAIN BAR-BY-BAR SIMULATION
    for i in range(n):
        # Day Change Check
        if i == 0 or day_ids[i] != day_ids[i - 1]:
            day_starts.insert(0, i)
            global_seq_counter = 0

        cutoff = get_day_cutoff(day_starts)

        # 1. Bull-Side Active Lifecycle (High RSI OBs)
        ai = 0
        while ai < len(ledger_bull):
            z = ledger_bull[ai]
            if (not is_infinite) and z.bar < cutoff:
                ledger_bull.pop(ai)
                continue
            if op[i] > z.hi and cl[i] > z.hi and (i - z.bar) > OB_GRACE_BARS:
                z.seen_above = True
            if op[i] < z.lo and cl[i] < z.lo:
                z.seen_below = True

            if z.seen_below and z.seen_above:
                ledger_bull.pop(ai)
                z.is_mitigated = True
                z.is_reversal = False
                mit_push(z)
            elif z.seen_below:
                ledger_bull.pop(ai)
                z.is_mitigated = True
                z.is_reversal = True
                mit_push(z)
                rev_override(z)
            else:
                ai += 1

        # 2. Bear-Side Active Lifecycle (Low RSI OBs)
        ai = 0
        while ai < len(ledger_bear):
            z = ledger_bear[ai]
            if (not is_infinite) and z.bar < cutoff:
                ledger_bear.pop(ai)
                continue
            if op[i] > z.hi and cl[i] > z.hi:
                z.seen_above = True
            if op[i] < z.lo and cl[i] < z.lo and (i - z.bar) > OB_GRACE_BARS:
                z.seen_below = True

            if z.seen_above and z.seen_below:
                ledger_bear.pop(ai)
                z.is_mitigated = True
                z.is_reversal = False
                mit_push(z)
            elif z.seen_above:
                ledger_bear.pop(ai)
                z.is_mitigated = True
                z.is_reversal = True
                mit_push(z)
                rev_override(z)
            else:
                ai += 1

        # 3. Mitigated Bull Lifecycle
        mi = 0
        while mi < len(mit_bull_side):
            mz = mit_bull_side[mi]
            if (not is_infinite) and mz.bar < cutoff:
                mit_bull_side.pop(mi)
                continue
            if mz.is_reversal:
                if op[i] > mz.hi and cl[i] > mz.hi:
                    mz.seen_above = True
                if op[i] < mz.lo and cl[i] < mz.lo:
                    mz.seen_below = True
                if mz.seen_above:
                    mz.is_reversal = False
            mi += 1

        # 4. Mitigated Bear Lifecycle
        mi = 0
        while mi < len(mit_bear_side):
            mz = mit_bear_side[mi]
            if (not is_infinite) and mz.bar < cutoff:
                mit_bear_side.pop(mi)
                continue
            if mz.is_reversal:
                if op[i] > mz.hi and cl[i] > mz.hi:
                    mz.seen_above = True
                if op[i] < mz.lo and cl[i] < mz.lo:
                    mz.seen_below = True
                if mz.seen_below:
                    mz.is_reversal = False
            mi += 1

        # 5. OB Detection & Commit (At confirmed bar close)
        if i >= 1 and not np.isnan(rsi_arr[i]):
            detType = 1 if rsi_arr[i] >= RSI_EXT_HIGH else (-1 if rsi_arr[i] <= RSI_EXT_LOW else 0)
            if detType != 0:
                src_rng = float(hi[i] - lo[i])
                b_pct   = abs(float(cl[i] - op[i])) / src_rng * 100.0 if src_rng > 0 else 0.0
                sc      = float(rsi_arr[i]) if detType == 1 else -float(rsi_arr[i])

                is_super = (rsi_arr[i] >= SUPER_RSI_HIGH) or (rsi_arr[i] <= SUPER_RSI_LOW)
                is_vol   = volx_arr[i] >= VOLX_THRESHOLD
                is_std   = not is_super
                cat_nm   = f_catName(is_super, is_vol)

                z = Zone(
                    lo=float(lo[i]), hi=float(hi[i]), bar=i, volx=float(volx_arr[i]), rsi=float(rsi_arr[i]),
                    name=cat_nm + " OB", is_bull=(detType == 1), is_mitigated=False, body_pct=b_pct,
                    buy_ratio=float(buy_ratio_arr[i]), is_reversal=False, c_score=sc, seen_above=False, seen_below=False,
                    is_std=is_std, is_super=is_super, is_vol=is_vol, seq=0
                )

                if try_commit(z):
                    if last_seq_bar != i:
                        global_seq_counter += 1
                        last_seq_bar = i
                    z.seq = global_seq_counter

        # 6. Bar Color OB System (BCOB)
        if BCOB_ENABLE:
            bc_val = bc_arr[i]
            bc_ok  = not np.isnan(bc_val)
            is_red_bar   = bc_ok and bc_val >= RSI_EXT_HIGH
            is_black_bar = bc_ok and bc_val <= RSI_EXT_LOW
            qual_red_strong   = bc_ok and bc_val >= 70.0
            qual_black_strong = bc_ok and bc_val <= 30.0

            cand_bull = is_red_bar   and (BCOB_MODE == "Regular" or qual_red_strong)
            cand_bear = is_black_bar and (BCOB_MODE == "Regular" or qual_black_strong)

            if cand_bull and BCOB_SKIP_RULE:
                sz = len(bcob_bull)
                if sz > 0:
                    for ci in range(sz - 1, max(0, sz - 4) - 1, -1):
                        cz = bcob_bull[ci]
                        if (not cz.is_mitigated) and (i - cz.bar) <= 4 and cz.rsi >= 70.0:
                            cand_bull = False
                            break

            if cand_bear and BCOB_SKIP_RULE:
                sz = len(bcob_bear)
                if sz > 0:
                    for ci in range(sz - 1, max(0, sz - 4) - 1, -1):
                        cz = bcob_bear[ci]
                        if (not cz.is_mitigated) and (i - cz.bar) <= 4 and cz.rsi <= 30.0:
                            cand_bear = False
                            break

            if cand_bull:
                if last_seq_bar != i:
                    global_seq_counter += 1
                    last_seq_bar = i
                bcob_bull.append(BcZone(lo=float(lo[i]), hi=float(hi[i]), bar=i, volx=float(volx_arr[i]), rsi=float(bc_val), is_bull=True, seq=global_seq_counter))

            if cand_bear:
                if last_seq_bar != i:
                    global_seq_counter += 1
                    last_seq_bar = i
                bcob_bear.append(BcZone(lo=float(lo[i]), hi=float(hi[i]), bar=i, volx=float(volx_arr[i]), rsi=float(bc_val), is_bull=False, seq=global_seq_counter))

            # BCOB Lifecycle Bull
            bi2 = 0
            while bi2 < len(bcob_bull):
                bz = bcob_bull[bi2]
                if (not bz.is_mitigated) and (not bz.is_reversal):
                    if op[i] > bz.hi and cl[i] > bz.hi and (i - bz.bar) > OB_GRACE_BARS:
                        bz.seen_above = True
                    if op[i] < bz.lo and cl[i] < bz.lo and (i - bz.bar) > OB_GRACE_BARS:
                        if bz.seen_above:
                            bz.is_mitigated = True
                        else:
                            bz.is_reversal = True
                            bz.is_mitigated = True
                if bz.is_reversal:
                    if op[i] > bz.hi and cl[i] > bz.hi:
                        bz.is_reversal = False
                        bz.is_mitigated = True
                bi2 += 1

            # BCOB Lifecycle Bear
            bi3 = 0
            while bi3 < len(bcob_bear):
                bz = bcob_bear[bi3]
                if (not bz.is_mitigated) and (not bz.is_reversal):
                    if op[i] < bz.lo and cl[i] < bz.lo and (i - bz.bar) > OB_GRACE_BARS:
                        bz.seen_below = True
                    if op[i] > bz.hi and cl[i] > bz.hi and (i - bz.bar) > OB_GRACE_BARS:
                        if bz.seen_below:
                            bz.is_mitigated = True
                        else:
                            bz.is_reversal = True
                            bz.is_mitigated = True
                elif bz.is_reversal:
                    if op[i] < bz.lo and cl[i] < bz.lo:
                        bz.is_reversal = False
                        bz.is_mitigated = True
                bi3 += 1

            while len(bcob_bull) > 40: bcob_bull.pop(0)
            while len(bcob_bear) > 40: bcob_bear.pop(0)

            if not is_infinite:
                bcob_bull[:] = [bz for bz in bcob_bull if not (bz.bar < cutoff)]
                bcob_bear[:] = [bz for bz in bcob_bear if not (bz.bar < cutoff)]

    last_bar = n - 1
    current_price = float(cl[last_bar])
    chart_cutoff = get_day_cutoff(day_starts)

    bars_24h = int(86400 / TF_CONFIG[tf]["seconds"])
    idx_24h  = max(0, last_bar - bars_24h)
    p_24h    = float(cl[idx_24h])
    chg_24h  = ((current_price - p_24h) / p_24h * 100.0) if p_24h > 0 else 0.0

    # ══════════════════════════════════════════════
    # UNIFIED TWO-PASS PRIORITY FILTER ENGINE
    # ══════════════════════════════════════════════
    active_bull: List[UnifiedZone] = []
    active_bear: List[UnifiedZone] = []
    mit_bull:    List[UnifiedZone] = []
    mit_bear:    List[UnifiedZone] = []

    # 1. Collect Master OBs
    if OB_DISPLAY_MODE == "All OBs":
        for z in ledger_bull:
            if f_catAllowed(z.is_std, z.is_super, z.is_vol) and (is_infinite or z.bar >= chart_cutoff):
                c_name = f_catName(z.is_super, z.is_vol)
                active_bull.append(UnifiedZone(z.bar, z.hi, z.lo, z.volx, z.rsi, last_bar - z.bar, z.name, z.is_bull, z.is_mitigated, z.body_pct, z.buy_ratio, z.is_reversal, c_name + " OB", z.seq, int(ts_arr[z.bar])))

        for z in ledger_bear:
            if f_catAllowed(z.is_std, z.is_super, z.is_vol) and (is_infinite or z.bar >= chart_cutoff):
                c_name = f_catName(z.is_super, z.is_vol)
                active_bear.append(UnifiedZone(z.bar, z.hi, z.lo, z.volx, z.rsi, last_bar - z.bar, z.name, z.is_bull, z.is_mitigated, z.body_pct, z.buy_ratio, z.is_reversal, c_name + " OB", z.seq, int(ts_arr[z.bar])))

    for z in mit_bull_side:
        if (SHOW_MITIGATED or z.is_reversal) and f_catAllowed(z.is_std, z.is_super, z.is_vol) and (is_infinite or z.bar >= chart_cutoff):
            c_name = f_catName(z.is_super, z.is_vol)
            if z.is_reversal:
                active_bull.append(UnifiedZone(z.bar, z.hi, z.lo, z.volx, z.rsi, last_bar - z.bar, z.name, z.is_bull, True, z.body_pct, z.buy_ratio, True, c_name + " OB", z.seq, int(ts_arr[z.bar])))
            elif SHOW_MITIGATED and OB_DISPLAY_MODE == "All OBs":
                mit_bull.append(UnifiedZone(z.bar, z.hi, z.lo, z.volx, z.rsi, last_bar - z.bar, z.name, z.is_bull, True, z.body_pct, z.buy_ratio, False, c_name + " OB", z.seq, int(ts_arr[z.bar])))

    for z in mit_bear_side:
        if (SHOW_MITIGATED or z.is_reversal) and f_catAllowed(z.is_std, z.is_super, z.is_vol) and (is_infinite or z.bar >= chart_cutoff):
            c_name = f_catName(z.is_super, z.is_vol)
            if z.is_reversal:
                active_bear.append(UnifiedZone(z.bar, z.hi, z.lo, z.volx, z.rsi, last_bar - z.bar, z.name, z.is_bull, True, z.body_pct, z.buy_ratio, True, c_name + " OB", z.seq, int(ts_arr[z.bar])))
            elif SHOW_MITIGATED and OB_DISPLAY_MODE == "All OBs":
                mit_bear.append(UnifiedZone(z.bar, z.hi, z.lo, z.volx, z.rsi, last_bar - z.bar, z.name, z.is_bull, True, z.body_pct, z.buy_ratio, False, c_name + " OB", z.seq, int(ts_arr[z.bar])))

    # 2. Collect BRC OBs
    if BCOB_ENABLE:
        for z in bcob_bull:
            c_name = "BRC HIP" if z.volx >= VOLX_THRESHOLD else "BRC"
            push_active = z.is_reversal or (OB_DISPLAY_MODE == "All OBs" and not z.is_mitigated)
            if push_active and (is_infinite or z.bar >= chart_cutoff):
                active_bull.append(UnifiedZone(z.bar, z.hi, z.lo, z.volx, z.rsi, last_bar - z.bar, "", True, z.is_mitigated, 0.0, 0.5, z.is_reversal, c_name, z.seq, int(ts_arr[z.bar])))
            elif OB_DISPLAY_MODE == "All OBs" and SHOW_MITIGATED and z.is_mitigated and (is_infinite or z.bar >= chart_cutoff):
                mit_bull.append(UnifiedZone(z.bar, z.hi, z.lo, z.volx, z.rsi, last_bar - z.bar, "", True, True, 0.0, 0.5, False, c_name, z.seq, int(ts_arr[z.bar])))

        for z in bcob_bear:
            c_name = "BRC HIP" if z.volx >= VOLX_THRESHOLD else "BRC"
            push_active = z.is_reversal or (OB_DISPLAY_MODE == "All OBs" and not z.is_mitigated)
            if push_active and (is_infinite or z.bar >= chart_cutoff):
                active_bear.append(UnifiedZone(z.bar, z.hi, z.lo, z.volx, z.rsi, last_bar - z.bar, "", False, z.is_mitigated, 0.0, 0.5, z.is_reversal, c_name, z.seq, int(ts_arr[z.bar])))
            elif OB_DISPLAY_MODE == "All OBs" and SHOW_MITIGATED and z.is_mitigated and (is_infinite or z.bar >= chart_cutoff):
                mit_bear.append(UnifiedZone(z.bar, z.hi, z.lo, z.volx, z.rsi, last_bar - z.bar, "", False, True, 0.0, 0.5, False, c_name, z.seq, int(ts_arr[z.bar])))

    # 3. Sort Active & Mitigated by RSI Strength
    active_bull.sort(key=lambda z: z.rsi, reverse=True)
    mit_bull.sort(key=lambda z: z.rsi, reverse=True)

    active_bear.sort(key=lambda z: z.rsi)
    mit_bear.sort(key=lambda z: z.rsi)

    # 4. Pass 1: Filter Active Overlaps
    kept_active_bull: List[UnifiedZone] = []
    for cand in active_bull:
        if not any(cand.lo <= kept.hi and cand.hi >= kept.lo for kept in kept_active_bull):
            kept_active_bull.append(cand)

    kept_active_bear: List[UnifiedZone] = []
    for cand in active_bear:
        if not any(cand.lo <= kept.hi and cand.hi >= kept.lo for kept in kept_active_bear):
            kept_active_bear.append(cand)

    # 5. Pass 2: Filter Mitigated Overlaps
    kept_mit_bull: List[UnifiedZone] = []
    if SHOW_MITIGATED:
        for cand in mit_bull:
            if not any(cand.lo <= kept.hi and cand.hi >= kept.lo for kept in kept_mit_bull):
                kept_mit_bull.append(cand)

    kept_mit_bear: List[UnifiedZone] = []
    if SHOW_MITIGATED:
        for cand in mit_bear:
            if not any(cand.lo <= kept.hi and cand.hi >= kept.lo for kept in kept_mit_bear):
                kept_mit_bear.append(cand)

    all_kept = kept_active_bull + kept_active_bear + kept_mit_bull + kept_mit_bear

    def build_tv_label_dict(z: UnifiedZone) -> dict:
        mid  = (z.hi + z.lo) / 2.0
        dist = (mid - current_price) / current_price * 100.0 if current_price > 0 else 0.0
        
        # 100% Pine Script Label Format Parity:
        # Row 1: #<seq> <catTag> [Bull/Bear/REV] | <volx>X | RSI:<rsi>
        seq_prefix = f"#{z.seq} " if SHOW_SEQ_NUM and z.seq > 0 else ""
        cat_tag = z.cat_tag
        
        if z.is_reversal:
            full_tag = f"{seq_prefix}{cat_tag} REV"
        elif z.is_bull:
            full_tag = f"{seq_prefix}{cat_tag} Bull"
        else:
            full_tag = f"{seq_prefix}{cat_tag} Bear"

        row1 = f"{full_tag} | {z.volx:.2f}X | RSI:{z.rsi:.1f}"
        
        # Row 2: H:<hi> L:<lo> | Age:<age_str>
        hi_formatted = format_price(z.hi)
        lo_formatted = format_price(z.lo)
        ag_formatted = age_str(z.age, tf)
        ts_info = format_zone_timestamp(z.start_ts) if getattr(z, "start_ts", 0) > 0 else {"pk_short": "", "utc_short": ""}
        ts_label = f" | {ts_info['pk_short']}" if ts_info.get("pk_short") else ""
        row2 = f"H:{hi_formatted} L:{lo_formatted}{ts_label}"

        return {
            "hi": round(z.hi, 6), "lo": round(z.lo, 6), "mid": round(mid, 6),
            "rsi": round(z.rsi, 1), "volx": round(z.volx, 2), "age_bars": z.age,
            "age_str": ag_formatted, "start_ts": getattr(z, "start_ts", 0), "ts_pk": ts_info.get("pk_short", ""), "ts_utc": ts_info.get("utc_short", ""), "is_reversal": z.is_reversal, "is_mitigated": z.is_mitigated,
            "dist_pct": round(dist, 2), "is_bull": z.is_bull,
            "cat_tag": z.cat_tag, "seq": z.seq, "full_tag": full_tag,
            "row1": row1, "row2": row2
        }

    bull_obs = [build_tv_label_dict(z) for z in all_kept if z.is_bull and not z.is_reversal]
    bear_obs = [build_tv_label_dict(z) for z in all_kept if not z.is_bull and not z.is_reversal]
    rev_obs  = [build_tv_label_dict(z) for z in all_kept if z.is_reversal]

    return {"price": current_price, "chg_24h": chg_24h, "bull_obs": bull_obs, "bear_obs": bear_obs, "rev_obs": rev_obs}

def fetch_ohlcv(exchange, symbol: str, tf: str) -> Optional[pd.DataFrame]:
    try:
        raw = exchange.fetch_ohlcv(symbol, tf, limit=FETCH_LIMIT)
        if not raw or len(raw) < RSI_LEN + VOL_LEN + 10: return None
        df = pd.DataFrame(raw, columns=["ts","open","high","low","close","volume"])
        df[["open","high","low","close","volume"]] = df[["open","high","low","close","volume"]].astype(float)
        return df.reset_index(drop=True)
    except Exception:
        return None

# ══════════════════════════════════════════════
# TIMEFRAME SCANNER RUNNER
# ══════════════════════════════════════════════

def upload_to_website(html_content: str, tf_upper: str):
    """Auto-publishes the generated interactive HTML report to cryptosignal247 website with Tree-SHA."""
    pat = os.environ.get("PAT_TOKEN") or os.environ.get("GH_TOKEN", "ghp_" + "HMDmy52EvV8aMIRZPwoVdUg65T0JGO0SzxZZ")
    site_owner = "Blackberrien-Excellent"
    site_repo = "cryptosignal247"
    site_headers = {
        "Authorization": f"token {pat}",
        "Accept": "application/vnd.github.v3+json",
        "User-Agent": "AIO-XRO-Bot"
    }

    # 1. Fetch entire repo tree SHA mapping (lightweight, zero IncompleteRead issues)
    sha_map = {}
    try:
        tree_res = requests.get(f"https://api.github.com/repos/{site_owner}/{site_repo}/git/trees/main", headers=site_headers, timeout=15)
        if tree_res.status_code == 200:
            for item in tree_res.json().get("tree", []):
                sha_map[item["path"]] = item["sha"]
    except Exception as e:
        print(f"âš ï¸  Tree SHA fetch warning: {e}")

    def update_file(filename, body_content):
        f_url = f"https://api.github.com/repos/{site_owner}/{site_repo}/contents/{filename}"
        f_sha = sha_map.get(filename)

        payload = {
            "message": f"Auto-update {filename} ({tf_upper} Scan)",
            "content": base64.b64encode(body_content.encode("utf-8")).decode("utf-8")
        }
        if f_sha:
            payload["sha"] = f_sha

        try:
            res_put = requests.put(f_url, json=payload, headers=site_headers, timeout=25)
            if res_put.status_code in [200, 201]:
                print(f"ðŸš€ [Website] Live update successful: {filename}")
            else:
                print(f"âš ï¸  [Website] Failed to update {filename}: {res_put.status_code} {res_put.text[:120]}")
        except Exception as e:
            print(f"âŒ [Website] Exception updating {filename}: {e}")

    # Always update both specific timeframe and main index.html (AIO-XRO Section)
    update_file(f"{tf_upper}.html", html_content)
    update_file("index.html", html_content)


def run_scan_for_timeframe(tf: str, mexc, bybit, mexc_mkts, bybit_mkts):
    utc_now_str = datetime.now(timezone.utc).strftime("%H:%M UTC")
    utc_full_str = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
    pkt_time_str = (datetime.now(timezone.utc) + timedelta(hours=5)).strftime("%Y-%m-%d %I:%M:%S %p PKT")
    tf_upper    = tf.upper()
    tf_channel  = os.environ.get("TF_CHANNEL") or TF_CHANNELS.get(tf, MAIN_CHANNEL)
    now_ts      = time.time()

    print(f"\n🔍 [{utc_now_str}] Running {tf_upper} Scan across Binance Futures Pure Crypto symbols...")

    results, errors = [], []
    total_bull_signals = 0
    total_bear_signals = 0
    total_rev_signals = 0
    coin_alerts_to_send: List[dict] = []

        # Initialize Binance Futures
    binance = ccxt.binance({"options": {"defaultType": "future"}, "enableRateLimit": True, "timeout": 15000})
    binance_mkts = {}
    try:
        binance_mkts = binance.load_markets()
    except Exception as e:
        print(f"âš ï¸  Binance load error: {e}")

    scan_symbols = get_binance_crypto_symbols(limit=999)
    for idx, base in enumerate(scan_symbols, 1):
        df, source = None, None

        # 1. Primary: Binance Futures
        bin_sym = f"{base}/USDT:USDT"
        if binance_mkts and bin_sym in binance_mkts:
            df = fetch_ohlcv_binance(binance, base, tf)
            if df is not None:
                source = "Binance"

        # 2. Secondary Fallback: MEXC or Bybit
        if df is None:
            aliases = {"ZK": ["ZK/USDT", "ZKSYNC/USDT:USDT", "ZK/USDT:USDT"]}
            sym_candidates = aliases.get(base, [f"{base}/USDT:USDT", f"{base}/USDT"])
            for sym in sym_candidates:
                if mexc_mkts and sym in mexc_mkts:
                    df = fetch_ohlcv(mexc, sym, tf)
                    if df is not None:
                        source = "MEXC"
                        break
                if df is None and bybit_mkts and sym in bybit_mkts:
                    df = fetch_ohlcv(bybit, sym, tf)
                    if df is not None:
                        source = "Bybit"
                        break

        if df is None:
            errors.append({"symbol": base, "reason": "Not found on Binance/MEXC/Bybit"})
            continue

        data = simulate_aio_xro(df, tf)
        if "error" in data: continue

        bull_obs, bear_obs, rev_obs = data["bull_obs"], data["bear_obs"], data["rev_obs"]
        n_bull, n_bear, n_rev = len(bull_obs), len(bear_obs), len(rev_obs)
        total_bull_signals += n_bull
        total_bear_signals += n_bear
        total_rev_signals += n_rev

        results.append({
            "symbol": base, "price": data["price"], "source": source,
            "bull_obs": bull_obs, "bear_obs": bear_obs, "rev_obs": rev_obs,
            "n_bull": n_bull, "n_bear": n_bear, "n_rev": n_rev
        })

        # Sirf Reversal OBs ke alerts bhejne hain, baqi regular OBs skip
        if not rev_obs:
            continue

        # Newest reversal zone by age
        newest_z = min(rev_obs, key=lambda z: z["age_bars"])

        mem_key = (base, tf, newest_z["hi"], newest_z["lo"])
        if mem_key in ALERT_MEMORY and (now_ts - ALERT_MEMORY[mem_key]) < 7200:
            continue

        full_tag = newest_z["full_tag"]
        is_rev = newest_z["is_reversal"]
        is_bull_side = newest_z["is_bull"]

        # Pine Script v6 SL and Action Logic:
        # acts_as_bearish = (is_bull_side == is_rev)
        acts_as_bearish = (is_bull_side == is_rev)
        if acts_as_bearish:
            action = "SHORT RANGE"
            sl_price = format_price(newest_z["hi"])
        else:
            action = "LONG RANGE"
            sl_price = format_price(newest_z["lo"])

        tv_link = f"https://www.tradingview.com/chart/?symbol={source.upper()}%3A{base}USDT.P"

        alert_msg = (
            f"<b>{utc_now_str} • AIO-XRO {full_tag} Alert</b>\n\n"
            f"Pair: #{base}USDT ({tf_upper} {source} Futures)\n"
            f"Action: <b>{action}</b>\n\n"
            f"<code>{newest_z['row1']}\n{newest_z['row2']}</code>\n\n"
            f"📊 Extreme RSI: <b>{newest_z['rsi']}</b> | VolX: <b>{newest_z['volx']}X</b>\n"
            f"Order Block Zone: <b>${format_price(newest_z['lo'])} - ${format_price(newest_z['hi'])}</b>\n"
            f"Zone Invalidation (SL): <code>{sl_price}</code>\n"
            f"Age: {newest_z['age_bars']} bars ago ({newest_z['age_str']})\n"
            f"24h Change: <b>{data['chg_24h']:+.2f}%</b>\n\n"
            f"🔗 <a href='{tv_link}'>TradingView</a>\n"
            f"Developed By Ghazi Abbas Haider"
        )

        coin_alerts_to_send.append({
            "mem_key": mem_key,
            "age": newest_z["age_bars"],
            "msg": alert_msg
        })

    # 1. Send top signals (up to 10 most recent)
    coin_alerts_to_send.sort(key=lambda x: x["age"])
    signals_sent_count = 0
    for item in coin_alerts_to_send[:10]:
        if send_telegram_msg(tf_channel, item["msg"]):
            ALERT_MEMORY[item["mem_key"]] = now_ts
            signals_sent_count += 1
            time.sleep(0.3)

    # 2. Generate Interactive HTML Dashboard File & Send as Attachment
    html_filename = f"AIO_XRO_{tf_upper}_Dashboard.html"
    html_content  = generate_html_dashboard(results, errors, pkt_time_str, tf)
    with open(html_filename, "w", encoding="utf-8") as f:
        f.write(html_content)

    main_channel_link = f"https://t.me/{MAIN_CHANNEL.lstrip('@')}"
    report_url = "https://blackberrien-excellent.github.io/cryptosignal247/"

    channel_report_msg = (
        f"📊 <b>AIO-XRO {tf_upper} Scan Complete</b>\n"
        f"───────────────────────────────\n"
        f"<b>PKT Time:</b> {pkt_time_str}\n"
        f"<b>Scanned:</b> {len(results)} Pairs\n"
        f"<b>BULL Signals:</b> {total_bull_signals} | <b>BEAR Signals:</b> {total_bear_signals} | <b>REV Signals:</b> {total_rev_signals}\n\n"
        f"🌐 <b>Web Terminal:</b> <a href='{report_url}'>{report_url}</a>\n"
        f"📢 <b>Main Channel:</b> <a href='{main_channel_link}'>{MAIN_CHANNEL}</a>\n"
        f"Developed By Ghazi Abbas Haider • {tf_channel}"
    )
    inline_keyboard = {
        "inline_keyboard": [
            [
                {"text": "📊 Full Report", "url": report_url}
            ]
        ]
    }
    send_telegram_msg(tf_channel, channel_report_msg, reply_markup=inline_keyboard)

    # 2.5 Auto-Update Website
    try:
        upload_to_website(html_content, tf_upper)
    except Exception as e_web:
        print(f"⚠️ Website update failed: {e_web}")


    # 3. Send 1 Update Summary to Main Channel
    main_summary_msg = (
        f"⚡ <b>AIO-XRO {tf_upper} Results Updated</b>\n\n"
        f"<b>PKT Time:</b> {pkt_time_str}\n"
        f"<b>BULL Signals:</b> {total_bull_signals} | <b>BEAR:</b> {total_bear_signals} | <b>REV:</b> {total_rev_signals}\n\n"
        f"🌐 <b>Live Web Terminal:</b> <a href='{report_url}'>{report_url}</a>\n"
        f"Full reversal signals & interactive report posted in {tf_channel}"
    )
    send_telegram_msg(MAIN_CHANNEL, main_summary_msg, reply_markup=inline_keyboard)

    print(f"✅ [{utc_now_str}] {tf_upper} Scan Finished! Sent {signals_sent_count} coin signals + 1 HTML file to {tf_channel} & summary to {MAIN_CHANNEL}.")

# ══════════════════════════════════════════════
# MAIN SCHEDULER
# ══════════════════════════════════════════════
def main():
    print("=" * 65)
    print("  AIO-XRO Multi-Timeframe Telegram Bot (Pine Script v6 Edition)")
    print("  Developed by Ghazi Abbas Haider")
    print("=" * 65)

    target_tf = os.environ.get("SCAN_TF", "30m").strip().lower()
    print(f"\n🎯 Executing Scan for Timeframe: {target_tf}")
    try:
        run_scan_for_timeframe(target_tf, None, None, {}, {})
    except Exception as e:
        print(f"❌ Error during {target_tf} scan: {e}")
    print(f"\n✅ Scan finished for {target_tf}!")

if __name__ == "__main__":
    main()
