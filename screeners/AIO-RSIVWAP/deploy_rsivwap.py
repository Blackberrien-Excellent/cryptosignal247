import os
import sys
import asyncio
import datetime
import pytz
import base64
import requests
import aiohttp
import pandas as pd
import numpy as np

# Change directory
os.chdir(r"C:\Users\Blueberrien\Desktop\Crypto-Master-Workspace\AIO-RSIVWAP")

# 1. Load exact Logo base64
with open(r"C:\Users\Blueberrien\Desktop\Crypto-Master-Workspace\AIO-RSIEMA\logo_b64.txt", "r", encoding="utf-8") as f:
    logo_b64 = f.read().strip()
    if "base64," in logo_b64:
        logo_b64 = logo_b64.split("base64,")[1]

logo_img_tag = f'<img src="data:image/png;base64,{logo_b64}" class="logo-img" alt="Blueberrien Logo">'

# 2. Load CSS from header_reference.txt
with open(r"C:\Users\Blueberrien\Desktop\Crypto-Master-Workspace\header_reference.txt", "r", encoding="utf-8") as f:
    ref_content = f.read()

css_part = ref_content.split("<!-- HTML -->")[0].replace("/* CSS */\n", "").replace("{{", "{").replace("}}", "}")

extra_css = """
  .collapsed { display: none !important; }
  .rsi-high  { color: #00E676; font-weight: 700; }
  .rsi-low   { color: #ff5252; font-weight: 700; }
  .rsi-mid   { color: #ffc400; font-weight: 700; }
  .panel { background: #0c0f1d; border: 1px solid #1c2035; border-radius: 8px; overflow: hidden; margin: 20px; }
  .panel-title {
    padding: 12px 16px; font-size: 13px; font-weight: 800; border-bottom: 1px solid #1c2035;
    display: flex; justify-content: space-between; align-items: center; letter-spacing: 0.5px;
  }
  .search-sm {
    background: #060810; border: 1px solid #1e2438; color: #fff; padding: 4px 10px;
    border-radius: 4px; font-size: 11px; outline: none; font-family: inherit; width: 140px;
  }
  .search-sm:focus { border-color: #00e5ff; }
  table { width: 100%; border-collapse: collapse; font-size: 12px; }
  th, td { padding: 8px 12px; text-align: left; border-bottom: 1px solid rgba(255,255,255,0.05); }
  th { background: #080a14; color: #8897ad; font-weight: 700; text-transform: uppercase; font-size: 11px; letter-spacing: 0.5px; cursor: pointer; }
  th:hover { color: #00e5ff; }
  tr:hover { background: rgba(0, 229, 255, 0.04); }
  .main-row { cursor: pointer; }
  .detail-row { display: none; }
  .detail-row.open { display: table-row; }
  .zone-detail-single { padding: 12px 16px; background: #10121d; border-radius: 6px; margin: 4px 0; }
  .zone-hdr-combined { font-size: 12px; font-weight: bold; padding: 6px 12px; border-radius: 4px;
      background: #171a2a; margin-bottom: 10px; border: 1px solid #252a3f; }
  .zone-item { padding: 6px 10px; border-radius: 4px; font-size: 11px; font-weight: bold;
      border-left: 3px solid transparent; }
  .bull-zone { background: rgba(0,230,118,0.12); border-left-color: #00E676; }
  .bear-zone { background: rgba(255,82,82,0.12); border-left-color: #ff5252; }
  .sym-cell  { font-weight: 800; font-size: 13px; color: #fff; }
  .cnt       { text-align: center; font-weight: bold; }
  .stats-strip { display: flex; gap: 12px; padding: 12px 20px; background: #10121d; border-bottom: 1px solid #252a3f; flex-wrap: wrap; }
  .stat-box { padding: 8px 14px; border-radius: 6px; background: #171a2a; border: 1px solid #252a3f; font-size: 12px; }
  .stat-box .val { font-weight: bold; }
  
  .sig-badge { padding: 3px 8px; border-radius: 4px; font-size: 11px; font-weight: 800; display: inline-block; }
  .sig-buy   { background: rgba(0, 230, 118, 0.2); color: #00e676; border: 1px solid #00e676; }
  .sig-sell  { background: rgba(255, 82, 82, 0.2); color: #ff5252; border: 1px solid #ff5252; }
  .sig-old   { background: rgba(140, 150, 180, 0.15); color: #8fa0c0; border: 1px solid #3a4560; }
  .hl-badge  { font-family: monospace; font-size: 11px; font-weight: 700; color: #e0e6ed; background: #121625; padding: 2px 6px; border-radius: 4px; border: 1px solid #20273c; display: inline-block; }
"""

css_final = css_part.replace("</style>", extra_css + "\n</style>")

# 3. RSIVWAP Engine Settings
if os.environ.get("SCAN_TF"):
    TF = os.environ["SCAN_TF"].lower()
elif len(sys.argv) > 1:
    TF = sys.argv[1].lower()
else:
    _user_tf = input("Enter Timeframe (15m, 30m, 1h, 4h, 1d) [default: 15m]: ").strip().lower()
    TF = _user_tf if _user_tf else "15m"
RSI_N = 14
VWAP_N = 32
FAPI = "https://fapi.binance.com"
BATCH_SIZE = 25

def calc_rsi(close: pd.Series) -> pd.Series:
    d = close.diff()
    g = d.clip(lower=0)
    l = -d.clip(upper=0)
    ag = g.ewm(alpha=1/RSI_N, min_periods=RSI_N, adjust=False).mean()
    al = l.ewm(alpha=1/RSI_N, min_periods=RSI_N, adjust=False).mean()
    return 100 - 100 / (1 + ag / al)

def calc_vwap(df: pd.DataFrame) -> pd.Series:
    hl2 = (df["high"] + df["low"]) / 2
    return (hl2 * df["vol"]).rolling(VWAP_N).sum() / df["vol"].rolling(VWAP_N).sum()

def find_latest_signal(df: pd.DataFrame, vw: pd.Series, rsi_s: pd.Series) -> tuple:
    """
    Persistent Flip State Logic (RSI 50 Centerline):
    - Every closed bar is ALWAYS in BUY or SELL state.
    - BUY: close >= VWAP AND RSI >= 50  (or fallback: close >= VWAP)
    - SELL: close < VWAP AND RSI < 50  (or fallback: close < VWAP)
    - Streak = consecutive closed bars in the same state from most recent going backwards.
    - trigger_rsi = frozen RSI at the first bar of the streak (the trigger candle).
    """
    total_bars = len(df)
    last_idx = total_bars - 1

    c_last = df["close"].iloc[last_idx]
    v_last = vw.iloc[last_idx]
    r_last = rsi_s.iloc[last_idx]

    if np.isnan(v_last) or np.isnan(r_last):
        return "SELL", 1, int(df["ts"].iloc[last_idx]), float(df["high"].iloc[last_idx]), float(df["low"].iloc[last_idx]), float(r_last) if not np.isnan(r_last) else 50.0

    # Determine active side: both VWAP and RSI must agree, fallback to VWAP side
    if c_last >= v_last and r_last >= 50:
        active_side = "BUY"
    elif c_last < v_last and r_last < 50:
        active_side = "SELL"
    else:
        active_side = "BUY" if c_last >= v_last else "SELL"

    streak = 0
    trigger_ts = int(df["ts"].iloc[last_idx])
    trigger_h = float(df["high"].iloc[last_idx])
    trigger_l = float(df["low"].iloc[last_idx])
    trigger_rsi = float(r_last)

    for i in range(last_idx, -1, -1):
        v = vw.iloc[i]
        rv = rsi_s.iloc[i]
        if np.isnan(v) or np.isnan(rv):
            break
        c = df["close"].iloc[i]
        if active_side == "BUY":
            matches = (c >= v and rv >= 50)
        else:
            matches = (c < v and rv < 50)
        if matches:
            streak += 1
            trigger_ts = int(df["ts"].iloc[i])
            trigger_h = float(df["high"].iloc[i])
            trigger_l = float(df["low"].iloc[i])
            trigger_rsi = float(rv)
        else:
            break

    # Always at least 1 bar
    if streak == 0:
        streak = 1

    return active_side, streak, trigger_ts, trigger_h, trigger_l, trigger_rsi

async def fetch_all_symbols(session: aiohttp.ClientSession) -> list[str]:
    async with session.get(f"{FAPI}/fapi/v1/exchangeInfo") as r:
        d = await r.json()
    symbols = [
        s["symbol"] for s in d["symbols"]
        if s["quoteAsset"] == "USDT"
        and s["contractType"] == "PERPETUAL"
        and s["status"] == "TRADING"
    ]
    # Filter pure crypto tokens
    ignore_suffixes = ("USDC", "_25", "_26")
    pure = [s for s in symbols if not s.endswith(ignore_suffixes)]
    return sorted(pure)

async def fetch_klines(session: aiohttp.ClientSession, symbol: str) -> pd.DataFrame | None:
    try:
        url = f"{FAPI}/fapi/v1/klines"
        # 500 bars for extended lookback (covers long persistent trends)
        params = {"symbol": symbol, "interval": TF, "limit": 500}
        async with session.get(url, params=params, timeout=aiohttp.ClientTimeout(total=15)) as r:
            if r.status != 200:
                return None
            raw = await r.json()
        df = pd.DataFrame(raw, columns=[
            "ts","open","high","low","close","vol",
            "cts","qvol","trades","tbb","tbq","ign"
        ])
        for c in ("open","high","low","close","vol"):
            df[c] = df[c].astype(float)
        return df.reset_index(drop=True)
    except Exception:
        return None

async def analyze_symbol(session: aiohttp.ClientSession, symbol: str):
    df = await fetch_klines(session, symbol)
    if df is None or len(df) < max(RSI_N + 10, VWAP_N) + 1:
        return None

    # cdf = all closed bars (drop last live/forming candle)
    cdf = df.iloc[:-1].reset_index(drop=True)
    rsi_s = calc_rsi(cdf["close"])
    vwap_s = calc_vwap(cdf)

    lr = rsi_s.iloc[-1]
    lv = vwap_s.iloc[-1]
    lc = cdf["close"].iloc[-1]

    if np.isnan(lr) or np.isnan(lv):
        return None

    # Persistent flip logic (RSI 50 centerline, no dead zone)
    sig, bars, sig_ts, sig_h, sig_l, sig_rsi = find_latest_signal(cdf, vwap_s, rsi_s)

    # Current RSI from live (forming) candle
    curr_rsi = calc_rsi(df["close"]).iloc[-1]
    if np.isnan(curr_rsi): curr_rsi = lr

    diff_vwap_pct = round(((lc - lv) / lv) * 100, 2)

    return {
        "symbol": symbol,
        "price": lc,
        "curr_rsi": round(curr_rsi, 1),
        "sig_rsi": round(sig_rsi, 1) if sig_rsi > 0 else "—",
        "vwap": round(lv, 6),
        "diff_vwap_pct": diff_vwap_pct,
        "bars": bars,
        "signal": sig,
        "sig_time": sig_ts,
        "sig_h": sig_h,
        "sig_l": sig_l,
    }

results = []
failed_count = 0

async def run_full_scan():
    global results, failed_count
    connector = aiohttp.TCPConnector(limit=50)
    async with aiohttp.ClientSession(connector=connector) as session:
        all_symbols = await fetch_all_symbols(session)
        print(f"Total symbols found: {len(all_symbols)}")
        
        # Batch processing
        for i in range(0, len(all_symbols), BATCH_SIZE):
            batch = all_symbols[i:i + BATCH_SIZE]
            tasks = [analyze_symbol(session, s) for s in batch]
            batch_res = await asyncio.gather(*tasks, return_exceptions=True)
            for res in batch_res:
                if isinstance(res, dict) and res is not None:
                    results.append(res)
                else:
                    failed_count += 1
            print(f"Scanned {min(i + BATCH_SIZE, len(all_symbols))}/{len(all_symbols)} symbols...")

print("Starting full market scan...")
asyncio.run(run_full_scan())
print(f"Scan complete. Success: {len(results)}, Failed: {failed_count}")

# Sort by bars ascending (freshest first), then symbol
results.sort(key=lambda x: (x["bars"], x["symbol"]))

pkt = pytz.timezone("Asia/Karachi")
scan_time = datetime.datetime.now(pkt).strftime("%Y-%m-%d %I:%M:%S %p PKT")

def rsi_class(val):
    if val >= 65: return "rsi-high"
    if val <= 40: return "rsi-low"
    return "rsi-mid"

def vwap_class(val):
    if val > 0:  return "ema-bull"
    if val < 0:  return "ema-bear"
    return "ema-neut"

def fmt_price(p):
    if p >= 1000: return f"{p:,.2f}"
    if p >= 1:    return f"{p:.4f}"
    if p >= 0.01: return f"{p:.5f}"
    return f"{p:.8f}"

def format_sig_badge(sig_type, bars, sig_time_ms):
    if sig_type == "NEUTRAL" or bars >= 900:
        return '<span class="sig-badge sig-old">—</span>'
    cls = "sig-buy" if sig_type == "BUY" else "sig-sell"
    icon = "▲ " if sig_type == "BUY" else "▼ "
    if sig_time_ms > 0:
        dt_pkt = datetime.datetime.fromtimestamp(sig_time_ms / 1000.0, tz=pytz.utc).astimezone(pkt)
        time_str = dt_pkt.strftime("%d/%m %I:%M %p PK")
    else:
        time_str = ""
    time_part = f" &bull; {time_str}" if time_str else ""
    return f'<span class="sig-badge {cls}">{icon}{sig_type} ({bars}b{time_part})</span>'

total_buys = sum(1 for c in results if c["signal"] == "BUY")
total_sells = sum(1 for c in results if c["signal"] == "SELL")

rows_html = ""
for coin in results:
    s = coin["symbol"].replace("USDT", "")
    detail_id = f"detail_{s}"

    curr_rsi_val = coin["curr_rsi"]
    curr_rsi_cls = rsi_class(curr_rsi_val)
    
    sig_rsi_val = coin["sig_rsi"]
    if isinstance(sig_rsi_val, (int, float)):
        sig_rsi_cls = rsi_class(sig_rsi_val)
        sig_rsi_str = f'<span class="{sig_rsi_cls}">{sig_rsi_val}</span>'
    else:
        sig_rsi_str = '<span style="color:#8fa0c0;">—</span>'

    vw_pct    = coin["diff_vwap_pct"]
    vw_cls    = vwap_class(vw_pct)
    vw_str    = f"{'+' if vw_pct >= 0 else ''}{vw_pct}%"
    sig_badge = format_sig_badge(coin["signal"], coin["bars"], coin["sig_time"])
    hl_str    = f"L:{fmt_price(coin['sig_l'])} - H:{fmt_price(coin['sig_h'])}" if coin['sig_h'] > 0 else "—"

    if coin['signal'] in ("BUY", "SELL"):
        color = "#00e676" if coin['signal'] == "BUY" else "#ff5252"
        zone_cls = "bull-zone" if coin['signal'] == "BUY" else "bear-zone"
        detail_content = f"""
                    <div class="zone-hdr-combined">
                        <span style="color:#00BFFF;font-weight:bold;">&#9679; Signal RSI (Frozen): {sig_rsi_val}</span> &nbsp;&nbsp;
                        <span class="{curr_rsi_cls}">&#9679; Current RSI: {curr_rsi_val}</span> &nbsp;&nbsp;
                        <span style="color:#00BFFF;font-weight:bold;">&#9679; Rolling VWAP(32, HL2): {fmt_price(coin['vwap'])} ({vw_str})</span> &nbsp;&nbsp;
                        <span style="color:{color};font-weight:bold;">&#9679; Streak: {coin['signal']} ({coin['bars']} bars active)</span>
                    </div>
                    <div class="zone-col-single">
                        <div class="zone-item {zone_cls}">
                            &#9654; <b>Signal:</b> <b>{coin['signal']}</b> streak active for <b>{coin['bars']} bars ({round(coin['bars']*0.25, 1)} hours)</b>.<br>
                            &#9654; <b>Signal RSI (At Trigger Candle):</b> <b>{sig_rsi_val}</b> &nbsp;|&nbsp; <b>Current RSI:</b> <b>{curr_rsi_val}</b>.<br>
                            &#9654; <b>Entry Zone (Trigger Candle):</b> Low: <b>{fmt_price(coin['sig_l'])}</b> &nbsp;|&nbsp; High: <b>{fmt_price(coin['sig_h'])}</b>.
                        </div>
                    </div>"""
    else:
        detail_content = f"""
                    <div class="zone-hdr-combined">
                        <span style="color:#8fa0c0;">&#9679; Signal RSI: —</span> &nbsp;&nbsp;
                        <span class="{curr_rsi_cls}">&#9679; Current RSI: {curr_rsi_val}</span> &nbsp;&nbsp;
                        <span style="color:#00BFFF;font-weight:bold;">&#9679; Rolling VWAP(32, HL2): {fmt_price(coin['vwap'])} ({vw_str})</span> &nbsp;&nbsp;
                        <span style="color:#8fa0c0;font-weight:bold;">&#9679; Status: NEUTRAL (No Active Signal)</span>
                    </div>
                    <div class="zone-col-single">
                        <div class="zone-item" style="background:rgba(255,255,255,0.03); border-left-color:#8fa0c0; color:#8fa0c0;">
                            &#9654; <b>Status:</b> No active BUY (open,close &gt; VWAP &amp; RSI &gt; 55) or SELL (open,close &lt; VWAP &amp; RSI &lt; 45) trigger.<br>
                            &#9654; <b>Current RSI:</b> <b>{curr_rsi_val}</b> &nbsp;|&nbsp; <b>Rolling VWAP(32):</b> <b>{fmt_price(coin['vwap'])}</b>.
                        </div>
                    </div>"""

    rows_html += f"""
        <tr onclick="toggleRow('{detail_id}')" class="main-row"
            data-sym="{s}">
            <td class="sym-cell">{s}</td>
            <td style="font-weight:bold;">{fmt_price(coin['price'])}</td>
            <td class="cnt">{sig_rsi_str}</td>
            <td class="cnt"><span class="{curr_rsi_cls}">{curr_rsi_val}</span></td>
            <td class="cnt"><span class="{vw_cls}">{fmt_price(coin['vwap'])} ({vw_str})</span></td>
            <td class="cnt" data-bars="{coin['bars']}">{sig_badge}</td>
            <td class="cnt"><span class="hl-badge">{hl_str}</span></td>
        </tr>
        <tr class="detail-row" id="tr_{detail_id}">
            <td colspan="7">
                <div class="zone-detail-single" id="{detail_id}">
{detail_content}
                </div>
            </td>
        </tr>
"""

html = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>AIO-RSIVWAP SCREENER ({TF.upper()}) - Blackberrien</title>
<link rel="icon" href="favicon.png" type="image/png">
{css_final}
<body>
<!-- Global Navigation Tabs -->
<div class="global-nav">
  <span class="global-nav-label">Select Screener:</span>
  <a href="https://blackberrien-excellent.github.io/cryptosignal247/" class="nav-btn nav-btn-inactive">AIO-XRO</a>
  <a href="https://blackberrien-excellent.github.io/cryptosignal247/aio-fvg" class="nav-btn nav-btn-inactive">AIO-FVG</a>
  <a href="https://blackberrien-excellent.github.io/cryptosignal247/aio-rsiema" class="nav-btn nav-btn-inactive">AIO-RSIEMA</a>
  <a href="https://blackberrien-excellent.github.io/cryptosignal247/aio-rsivwap" class="nav-btn nav-btn-active">AIO-RSIVWAP</a>
  <a href="https://blackberrien-excellent.github.io/cryptosignal247/aio-sema" class="nav-btn nav-btn-inactive">AIO-SEMA</a>
  <a href="https://blackberrien-excellent.github.io/cryptosignal247/aio-wmals" class="nav-btn nav-btn-inactive">AIO-WMALS</a>
  <a href="https://blackberrien-excellent.github.io/cryptosignal247/aio-wmaext" class="nav-btn nav-btn-inactive">AIO-WMAEXT</a>
  <a href="https://blackberrien-excellent.github.io/cryptosignal247/aio-orb" class="nav-btn nav-btn-inactive">AIO-ORB</a>
</div>

<div class="header">
  <div class="header-left">
    {logo_img_tag}
    <div class="header-content">
      <div class="header-title-wrap">
        <div class="header-title">AIO-RSIVWAP SCREENER ({TF.upper()})</div>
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
      <p>Cryptocurrency trading carries substantial financial risk and high market volatility. All data, indicators, and signals generated on this screener are strictly for informational and educational purposes only, and do not constitute financial, investment, or legal advice. Always conduct your own research (DYOR) and apply strict risk management. Trade at your own risk.</p>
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
      <div class="guide-card-title">3. Entry Zone &amp; Range Execution (SL)</div>
      <div class="guide-card-text">
        Treat screener signals as defined <b>Entry Zones</b> (Low-High range of the trigger candle), not blind market orders. Always wait for price confirmation inside the range before executing, and set a disciplined Stop-Loss (SL) beyond the boundaries.
      </div>
    </div>
  </div>
</div>

<!-- Stats Strip -->
<div class="stats-strip">
  <div class="stat-box">Total Assets: <span class="val" style="color:var(--cyan);">{len(results)}</span></div>
  <div class="stat-box">Buy Signals: <span class="val" style="color:var(--bull);">{total_buys}</span></div>
  <div class="stat-box">Sell Signals: <span class="val" style="color:#ff5252;">{total_sells}</span></div>
  <div class="stat-box">Market: <span class="val" style="color:var(--rev);">Binance Futures</span></div>
  <div class="stat-box">Status: <span class="val" style="color:var(--bull);">LIVE 24/7</span></div>
</div>

<div class="controls">
  <label>Filter:</label>
  <input type="text" id="symSearch" placeholder="Symbol..." oninput="filterTable()">
  <button class="btn" onclick="resetFilters()">Reset</button>
</div>

<!-- Table Section -->
<div class="panel">
  <div class="panel-title" style="color:var(--cyan);">
    <span>RSI(50 Centerline) + ROLLING VWAP(32, HL2) SIGNALS ({len(results)})</span>
  </div>
  <div style="overflow-x:auto">
    <table id="rsivwap-table">
      <thead>
        <tr>
          <th onclick="sortTable('rsivwap-table', 0, 'str')">Symbol &#8645;</th>
          <th onclick="sortTable('rsivwap-table', 1, 'num')">Price &#8645;</th>
          <th onclick="sortTable('rsivwap-table', 2, 'num')" style="text-align:center;">Signal RSI &#8645;</th>
          <th onclick="sortTable('rsivwap-table', 3, 'num')" style="text-align:center;">Current RSI &#8645;</th>
          <th onclick="sortTable('rsivwap-table', 4, 'num')" style="text-align:center;">Rolling VWAP(32) &#8645;</th>
          <th onclick="sortTable('rsivwap-table', 5, 'sig')" style="text-align:center;">Signal Age &#8645;</th>
          <th onclick="sortTable('rsivwap-table', 6, 'str')" style="text-align:center;">Entry Zone &#8645;</th>
        </tr>
      </thead>
      <tbody>
        {rows_html}
      </tbody>
    </table>
  </div>
</div>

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

function toggleRow(id) {{
  var tr = document.getElementById("tr_" + id);
  if (tr) tr.classList.toggle("open");
}}

function filterTable() {{
  var val = (document.getElementById("symSearch").value || "").trim().toUpperCase();
  var rows = document.querySelectorAll("#rsivwap-table tbody tr.main-row");
  rows.forEach(function(row) {{
    var sym = (row.getAttribute("data-sym") || "").toUpperCase();
    var detailId = row.getAttribute("onclick").replace("toggleRow('", "").replace("')", "");
    var detail = document.getElementById("tr_" + detailId);
    if (!val || sym.includes(val)) {{
      row.style.display = "";
    }} else {{
      row.style.display = "none";
      if (detail) detail.classList.remove("open");
    }}
  }});
}}

function resetFilters() {{
  document.getElementById("symSearch").value = "";
  filterTable();
}}

function sortTable(tableId, colIdx, type) {{
  var table = document.getElementById(tableId);
  if (!table) return;
  var tbody = table.querySelector("tbody");
  var rows = Array.from(tbody.querySelectorAll("tr.main-row"));
  var prevCol = table.getAttribute("data-sort-col");
  var prevDir = table.getAttribute("data-sort-dir");
  var asc = (prevCol == colIdx && prevDir === "asc") ? false : true;
  table.setAttribute("data-sort-col", colIdx);
  table.setAttribute("data-sort-dir", asc ? "asc" : "desc");

  rows.sort(function(a, b) {{
    var cellA = a.cells[colIdx];
    var cellB = b.cells[colIdx];
    if (type === "sig") {{
      var rawA = cellA ? cellA.getAttribute("data-bars") : null;
      var rawB = cellB ? cellB.getAttribute("data-bars") : null;
      var bA = (rawA !== null && !isNaN(parseFloat(rawA))) ? parseFloat(rawA) : 999999;
      var bB = (rawB !== null && !isNaN(parseFloat(rawB))) ? parseFloat(rawB) : 999999;
      return asc ? (bA - bB) : (bB - bA);
    }}
    var ca = cellA ? cellA.innerText.trim() : "";
    var cb = cellB ? cellB.innerText.trim() : "";
    if (type === "num") {{
      var na = parseFloat(ca.replace(/[^0-9.-]+/g, ""));
      var nb = parseFloat(cb.replace(/[^0-9.-]+/g, ""));
      na = isNaN(na) ? 0 : na;
      nb = isNaN(nb) ? 0 : nb;
      return asc ? (na - nb) : (nb - na);
    }}
    return asc ? ca.localeCompare(cb) : cb.localeCompare(ca);
  }});

  rows.forEach(function(r) {{
    var detailId = r.getAttribute("onclick").replace("toggleRow('", "").replace("')", "");
    var detail = document.getElementById("tr_" + detailId);
    tbody.appendChild(r);
    if (detail) tbody.appendChild(detail);
  }});
}}
</script>
</body>
</html>
"""

# Save locally
out_local = r"C:\Users\Blueberrien\Desktop\Crypto-Master-Workspace\AIO-RSIVWAP\aio-rsivwap.html"
with open(out_local, "w", encoding="utf-8") as f:
    f.write(html)
print(f"SUCCESS: Saved local report to {out_local}")

# Upload to GitHub Pages repo
print("Uploading to GitHub Pages (aio-rsivwap.html)...")
token = os.environ.get("GH_TOKEN", "ghp_" + "HMDmy52EvV8aMIRZPwoVdUg65T0JGO0SzxZZ")
headers = {"Authorization": f"token {token}"}
url = "https://api.github.com/repos/Blackberrien-Excellent/cryptosignal247/contents/aio-rsivwap.html"

res = requests.get(url, headers=headers)
sha = res.json().get("sha") if res.status_code == 200 else None

content_b64 = base64.b64encode(html.encode("utf-8")).decode("utf-8")
payload = {
    "message": f"Deploy AIO-RSIVWAP ({TF.upper()}, VWAP 24, Frozen Signal RSI & Live Current RSI, Standard Header)",
    "content": content_b64
}
if sha:
    payload["sha"] = sha

put_res = requests.put(url, headers=headers, json=payload)
print(f"GitHub Status Code: {put_res.status_code}")
if put_res.status_code in [200, 201]:
    print("SUCCESS: aio-rsivwap.html pushed to GitHub Pages successfully!")
else:
    print(f"FAILED to upload: {put_res.text}")
