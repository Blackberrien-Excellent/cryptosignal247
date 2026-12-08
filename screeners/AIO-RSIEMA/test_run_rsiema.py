import os
import sys
import asyncio
import base64
import requests
import datetime
import pytz
import pandas as pd
import ta
import numpy as np

os.chdir(r"C:\Users\Blueberrien\Desktop\Crypto-Master-Workspace\AIO-RSIEMA")
sys.path.insert(0, r"C:\Users\Blueberrien\Desktop\Crypto-Master-Workspace\AIO-RSIEMA")
import crypto_screener as screener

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

rsiema_extra_css = """
  .collapsed { display: none !important; }
  .rsi-high  { color: #00E676; font-weight: 700; }
  .rsi-low   { color: #ff5252; font-weight: 700; }
  .rsi-mid   { color: #ffc400; font-weight: 700; }
  .ema-bull  { color: #00e676; font-weight: 700; }
  .ema-bear  { color: #ff5252; font-weight: 700; }
  .ema-neut  { color: #aaa;    font-weight: 700; }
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

css_final = css_part.replace("</style>", rsiema_extra_css + "\n</style>")

if os.environ.get("SCAN_TF"):
    TARGET_TF = os.environ["SCAN_TF"].lower()
elif len(sys.argv) > 1:
    TARGET_TF = sys.argv[1].lower()
else:
    _user_tf = input("Enter EMA 50 Timeframe (15m, 30m, 1h, 4h, 1d) [default: 15m]: ").strip().lower()
    TARGET_TF = _user_tf if _user_tf else "15m"

# 3. Calculate exact CMA 50 (TradingView Pine Script Replica)
async def calculate_15m_cma(exchange, symbol):
    try:
        ohlcv_1h = await exchange.fetch_ohlcv(symbol, timeframe="1h", limit=50)
        rsi_1h = 50.0
        if ohlcv_1h and len(ohlcv_1h) >= 30:
            df_1h = pd.DataFrame(ohlcv_1h, columns=['timestamp', 'open', 'high', 'low', 'close', 'volume'])
            df_1h['rsi'] = ta.momentum.rsi(df_1h['close'], window=14)
            rsi_1h = float(df_1h['rsi'].iloc[-1]) if not pd.isna(df_1h['rsi'].iloc[-1]) else 50.0

        ohlcv_30m = await exchange.fetch_ohlcv(symbol, timeframe="30m", limit=50)
        rsi_30m = 50.0
        if ohlcv_30m and len(ohlcv_30m) >= 30:
            df_30m = pd.DataFrame(ohlcv_30m, columns=['timestamp', 'open', 'high', 'low', 'close', 'volume'])
            df_30m['rsi'] = ta.momentum.rsi(df_30m['close'], window=14)
            rsi_30m = float(df_30m['rsi'].iloc[-1]) if not pd.isna(df_30m['rsi'].iloc[-1]) else 50.0

        if rsi_1h < 55.0 or rsi_30m < 55.0:
            return None

        ohlcv_15m = await exchange.fetch_ohlcv(symbol, timeframe=TARGET_TF, limit=200)
        if not ohlcv_15m or len(ohlcv_15m) < 60:
            return None

        df = pd.DataFrame(ohlcv_15m, columns=['t', 'o', 'h', 'l', 'c', 'v'])
        df['rsi'] = ta.momentum.rsi(df['c'], window=14)
        df['cma_hi'] = ta.trend.ema_indicator(df['h'], window=50)
        df['cma_lo'] = ta.trend.ema_indicator(df['l'], window=50)

        n = len(df)
        cur_regime = 0
        last_sig_bar = -1
        last_sig_type = "NONE"
        last_sig_time = 0
        last_sig_h = 0.0
        last_sig_l = 0.0

        for i in range(50, n):
            c = df['c'].iloc[i]
            o = df['o'].iloc[i]
            h = df['h'].iloc[i]
            l = df['l'].iloc[i]
            hi = df['cma_hi'].iloc[i]
            lo = df['cma_lo'].iloc[i]

            buy_trigger  = (c > hi) and (o > hi) and (l > hi)
            sell_trigger = (c < lo) and (o < lo) and (h < lo)

            if buy_trigger and cur_regime != 1:
                cur_regime = 1
                last_sig_bar = i
                last_sig_type = "BUY"
                last_sig_time = int(df['t'].iloc[i])
                last_sig_h = float(h)
                last_sig_l = float(l)
            elif sell_trigger and cur_regime != -1:
                cur_regime = -1
                last_sig_bar = i
                last_sig_type = "SELL"
                last_sig_time = int(df['t'].iloc[i])
                last_sig_h = float(h)
                last_sig_l = float(l)

        current_price = float(df['c'].iloc[-1])
        cma_hi = float(df['cma_hi'].iloc[-1]) if not pd.isna(df['cma_hi'].iloc[-1]) else current_price
        cma_lo = float(df['cma_lo'].iloc[-1]) if not pd.isna(df['cma_lo'].iloc[-1]) else current_price
        cma_mid = (cma_hi + cma_lo) / 2.0
        cma_gap_pct = round(((current_price / cma_mid) - 1.0) * 100, 2)

        bars_ago = (n - 1 - last_sig_bar) if last_sig_bar >= 0 else 999

        return {
            'symbol': symbol,
            'price': current_price,
            'rsi_1h': round(rsi_1h, 1),
            'rsi_30m': round(rsi_30m, 1),
            'cma_mid': round(cma_mid, 5),
            'cma_gap_pct': cma_gap_pct,
            'sig_type': last_sig_type,
            'sig_bars': bars_ago,
            'sig_time': last_sig_time,
            'sig_h': last_sig_h,
            'sig_l': last_sig_l
        }
    except Exception as e:
        return None

def is_pure_crypto(m):
    if not m or not m.get("active", True): return False
    if m.get("quote") != "USDT": return False
    info = m.get("info", {})
    if info.get("contractType") == "TRADIFI_PERPETUAL": return False
    if info.get("underlyingType") in ("EQUITY", "INDEX", "COMMODITY", "FX"): return False
    return True

# 4. Run Full Scan on all Binance Futures symbols
print("Connecting to Binance Futures...")
exchange = screener.get_exchange()

all_coins_data = []
failed_count = 0
scanned_count = 0

async def run_full_scan():
    global scanned_count, failed_count
    all_raw = await exchange.load_markets()
    symbols = [s for s in all_raw.keys() if s.endswith("/USDT:USDT") and is_pure_crypto(all_raw[s])]
    symbols = sorted(symbols)
    scanned_count = len(symbols)
    print(f"Scanning ALL pure crypto symbols on 15M ({scanned_count} symbols)...")

    sem = asyncio.Semaphore(25)
    prog = 0

    async def scan_sym(sym):
        nonlocal prog
        global failed_count
        async with sem:
            res = await calculate_15m_cma(exchange, sym)
            prog += 1
            if res:
                all_coins_data.append(res)
            else:
                failed_count += 1
            if prog % 25 == 0 or prog == scanned_count:
                print(f"\rProgress: [{prog}/{scanned_count}] ({(prog/scanned_count)*100:.1f}%) | Coins processed...", end="", flush=True)

    await asyncio.gather(*[scan_sym(s) for s in symbols])
    await exchange.close()
    print("\nScan completed!")

asyncio.run(run_full_scan())

pkt = pytz.timezone("Asia/Karachi")
scan_time = datetime.datetime.now(pkt).strftime("%Y-%m-%d %I:%M:%S %p PKT")

def rsi_class(val):
    if val >= 65: return "rsi-high"
    if val <= 40: return "rsi-low"
    return "rsi-mid"

def ema_class(val):
    if val > 0:  return "ema-bull"
    if val < 0:  return "ema-bear"
    return "ema-neut"

def fmt_price(p):
    if p >= 1000: return f"{p:,.2f}"
    if p >= 1:    return f"{p:.4f}"
    if p >= 0.01: return f"{p:.5f}"
    return f"{p:.8f}"

def format_sig_badge(sig_type, bars, sig_time_ms):
    if sig_type == "NONE" or bars >= 900:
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

# Filter or display coins (sort by newest signal bars ascending)
all_coins_data.sort(key=lambda x: x["sig_bars"])

total_buys = sum(1 for c in all_coins_data if c["sig_type"] == "BUY")
total_sells = sum(1 for c in all_coins_data if c["sig_type"] == "SELL")

rows_html = ""
for coin in all_coins_data:
    raw_sym = coin["symbol"]
    clean_base = raw_sym.split("/")[0]
    detail_id = f"detail_{clean_base}"

    rsi1h_cls  = rsi_class(coin["rsi_1h"])
    rsi30m_cls = rsi_class(coin["rsi_30m"])
    gap_pct    = coin["cma_gap_pct"]
    gap_cls    = ema_class(gap_pct)
    gap_str    = f"{'+' if gap_pct >= 0 else ''}{gap_pct}%"
    sig_badge  = format_sig_badge(coin["sig_type"], coin["sig_bars"], coin["sig_time"])
    hl_str     = f"L:{fmt_price(coin['sig_l'])} - H:{fmt_price(coin['sig_h'])}" if coin['sig_h'] > 0 else "—"

    rows_html += f"""
        <tr onclick="toggleRow('{detail_id}')" class="main-row"
            data-sym="{clean_base}">
            <td class="sym-cell">{clean_base}</td>
            <td style="font-weight:bold;">{fmt_price(coin['price'])}</td>
            <td class="cnt"><span class="{rsi1h_cls}">{coin['rsi_1h']}</span></td>
            <td class="cnt"><span class="{rsi30m_cls}">{coin['rsi_30m']}</span></td>
            <td class="cnt"><span class="{gap_cls}">{gap_str}</span></td>
            <td class="cnt" data-bars="{coin['sig_bars']}">{sig_badge}</td>
            <td class="cnt"><span class="hl-badge">{hl_str}</span></td>
        </tr>
        <tr class="detail-row" id="tr_{detail_id}">
            <td colspan="7">
                <div class="zone-detail-single" id="{detail_id}">
                    <div class="zone-hdr-combined">
                        <span class="{rsi1h_cls}">&#9679; 1H RSI: {coin['rsi_1h']}</span> &nbsp;&nbsp;
                        <span class="{rsi30m_cls}">&#9679; 30M RSI: {coin['rsi_30m']}</span> &nbsp;&nbsp;
                        <span style="color:#00BFFF;font-weight:bold;">&#9679; Mid: {fmt_price(coin['cma_mid'])} ({gap_str})</span> &nbsp;&nbsp;
                        <span style="color:{'#00e676' if coin['sig_type']=='BUY' else '#ff5252'};font-weight:bold;">&#9679; Trigger: {coin['sig_type']} ({coin['sig_bars']} bars ago)</span>
                    </div>
                    <div class="zone-col-single">
                        <div class="zone-item {'bull-zone' if coin['sig_type']=='BUY' else 'bear-zone'}">
                            &#9654; Signal: <b>{coin['sig_type']}</b> triggered <b>{coin['sig_bars']} bars ago</b>.<br>
                            &#9654; <b>Entry Zone (L-H Range):</b> Low: <b>{fmt_price(coin['sig_l'])}</b> &nbsp;|&nbsp; High: <b>{fmt_price(coin['sig_h'])}</b>.
                        </div>
                    </div>
                </div>
            </td>
        </tr>
"""

if not all_coins_data:
    rows_html = '<tr><td colspan="7" style="padding:24px;text-align:center;color:#55556a;font-style:italic;">No coins found.</td></tr>'

html = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>AIO-RSIEMA SCREENER ({TARGET_TF.upper()}) - Blackberrien</title>
<link rel="icon" href="favicon.png" type="image/png">
{css_final}
<body>
<!-- Global Navigation Tabs -->
<div class="global-nav">
  <span class="global-nav-label">Select Screener:</span>
  <a href="https://blackberrien-excellent.github.io/cryptosignal247/" class="nav-btn nav-btn-inactive">AIO-XRO</a>
  <a href="https://blackberrien-excellent.github.io/cryptosignal247/aio-fvg" class="nav-btn nav-btn-inactive">AIO-FVG</a>
  <a href="https://blackberrien-excellent.github.io/cryptosignal247/aio-rsiema" class="nav-btn nav-btn-active">AIO-RSIEMA</a>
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
        <div class="header-title">AIO-RSIEMA SCREENER ({TARGET_TF.upper()})</div>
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
  <div class="stat-box">Total Scanned: <span class="val" style="color:var(--cyan);">{scanned_count}</span></div>
  <div class="stat-box">Buy Signals: <span class="val" style="color:var(--bull);">{total_buys}</span></div>
  <div class="stat-box">Sell Signals: <span class="val" style="color:#ff5252;">{total_sells}</span></div>
  <div class="stat-box">Market: <span class="val" style="color:var(--rev);">Binance Futures</span></div>
  <div class="stat-box">Failed: <span class="val" style="color:#ff5252;">{failed_count}</span></div>
</div>

<div class="controls">
  <label>Filter:</label>
  <input type="text" id="symSearch" placeholder="Symbol..." oninput="filterTable()">
  <button class="btn" onclick="resetFilters()">Reset</button>
</div>

<!-- Table Section -->
<div class="panel">
  <div class="panel-title" style="color:var(--cyan);">
    <span>15M EMA 50 SIGNALS ({len(all_coins_data)})</span>
  </div>
  <div style="overflow-x:auto">
    <table id="rsiema-table">
      <thead>
        <tr>
          <th onclick="sortTable('rsiema-table', 0, 'str')">Symbol &#8645;</th>
          <th onclick="sortTable('rsiema-table', 1, 'num')">Price &#8645;</th>
          <th onclick="sortTable('rsiema-table', 2, 'num')" style="text-align:center;">1H RSI &#8645;</th>
          <th onclick="sortTable('rsiema-table', 3, 'num')" style="text-align:center;">30M RSI &#8645;</th>
          <th onclick="sortTable('rsiema-table', 4, 'num')" style="text-align:center;">EMA 50 ({TARGET_TF.upper()}) &#8645;</th>
          <th onclick="sortTable('rsiema-table', 5, 'sig')" style="text-align:center;">Signal Age &#8645;</th>
          <th onclick="sortTable('rsiema-table', 6, 'str')" style="text-align:center;">Entry Zone &#8645;</th>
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
  var rows = document.querySelectorAll("#rsiema-table tbody tr.main-row");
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
out_local = r"C:\Users\Blueberrien\Desktop\Crypto-Master-Workspace\AIO-RSIEMA\aio-rsiema.html"
with open(out_local, "w", encoding="utf-8") as f:
    f.write(html)
print(f"SUCCESS: Saved local report to {out_local}")

# Upload to GitHub Pages repo
print("Uploading to GitHub Pages (aio-rsiema.html)...")
token = os.environ.get("GH_TOKEN", "ghp_" + "HMDmy52EvV8aMIRZPwoVdUg65T0JGO0SzxZZ")
headers = {"Authorization": f"token {token}"}
url = "https://api.github.com/repos/Blackberrien-Excellent/cryptosignal247/contents/aio-rsiema.html"

res = requests.get(url, headers=headers)
sha = res.json().get("sha") if res.status_code == 200 else None

content_b64 = base64.b64encode(html.encode("utf-8")).decode("utf-8")
payload = {
    "message": "Update AIO-RSIEMA with 15M CMA Signals, Entry Zone Range, and PKT Timestamps",
    "content": content_b64
}
if sha:
    payload["sha"] = sha

put_res = requests.put(url, headers=headers, json=payload)
print(f"GitHub Status Code: {put_res.status_code}")
if put_res.status_code in [200, 201]:
    print("SUCCESS: aio-rsiema.html pushed to GitHub Pages!")
else:
    print(f"FAILED to upload: {put_res.text}")
