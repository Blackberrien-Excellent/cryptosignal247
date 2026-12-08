import os
import sys
import asyncio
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

# 3. Calculate exact 15M CMA 50 (TradingView Pine Script Replica)
async def calculate_15m_cma(exchange, symbol):
    """
    Exact Pine Script CMA Engine:
    - Timeframe: 15m
    - Indicator: CMA 50 (ta.ema(high, 50) & ta.ema(low, 50))
    - Buy Trigger: close > hi and open > hi and low > hi
    - Sell Trigger: close < lo and open < lo and high < lo
    - Regime flip state tracking
    - Captures: Signal Type, Bars Ago, Signal Candle High, Signal Candle Low, Signal Time
    """
    try:
        # 1H Candles for 1H RSI
        ohlcv_1h = await exchange.fetch_ohlcv(symbol, timeframe="1h", limit=50)
        rsi_1h = 50.0
        if ohlcv_1h and len(ohlcv_1h) >= 30:
            df_1h = pd.DataFrame(ohlcv_1h, columns=['timestamp', 'open', 'high', 'low', 'close', 'volume'])
            df_1h['rsi'] = ta.momentum.rsi(df_1h['close'], window=14)
            rsi_1h = float(df_1h['rsi'].iloc[-1]) if not pd.isna(df_1h['rsi'].iloc[-1]) else 50.0

        # Fetch 200 candles for 15M (matching TradingView)
        ohlcv_15m = await exchange.fetch_ohlcv(symbol, timeframe="15m", limit=200)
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
        rsi_15m = float(df['rsi'].iloc[-1]) if not pd.isna(df['rsi'].iloc[-1]) else 0.0
        cma_hi = float(df['cma_hi'].iloc[-1]) if not pd.isna(df['cma_hi'].iloc[-1]) else current_price
        cma_lo = float(df['cma_lo'].iloc[-1]) if not pd.isna(df['cma_lo'].iloc[-1]) else current_price
        cma_mid = (cma_hi + cma_lo) / 2.0
        cma_gap_pct = round(((current_price / cma_mid) - 1.0) * 100, 2)

        bars_ago = (n - 1 - last_sig_bar) if last_sig_bar >= 0 else 999

        return {
            'symbol': symbol,
            'price': current_price,
            'rsi_1h': round(rsi_1h, 1),
            'rsi_15m': round(rsi_15m, 1),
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

# 4. Run Scan on 10 Coins
print("Connecting to Binance Futures...")
exchange = screener.get_exchange()

test_coins_data = []

async def run_10_coins_test():
    all_raw = await exchange.load_markets()
    symbols = [s for s in all_raw.keys() if s.endswith("/USDT:USDT") and is_pure_crypto(all_raw[s])]
    symbols = sorted(symbols)[:10]
    print(f"Scanning 10 test symbols on 15M CMA: {[s.replace('/USDT:USDT','') for s in symbols]}")

    sem = asyncio.Semaphore(5)
    async def scan_sym(sym):
        async with sem:
            res = await calculate_15m_cma(exchange, sym)
            if res:
                test_coins_data.append(res)
                print(f"  [COIN] {sym.replace(':USDT',''):14} | Signal: {res['sig_type']} ({res['sig_bars']}b ago) | Sig Candle H:{res['sig_h']} L:{res['sig_l']}")

    await asyncio.gather(*[scan_sym(s) for s in symbols])
    await exchange.close()

asyncio.run(run_10_coins_test())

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
        pkt = pytz.timezone("Asia/Karachi")
        dt_pkt = datetime.datetime.fromtimestamp(sig_time_ms / 1000.0, tz=pytz.utc).astimezone(pkt)
        time_str = dt_pkt.strftime("%d/%m %I:%M %p PK")
    else:
        time_str = ""
    time_part = f" &bull; {time_str}" if time_str else ""
    return f'<span class="sig-badge {cls}">{icon}{sig_type} ({bars}b{time_part})</span>'

rows_html = ""
for coin in test_coins_data:
    raw_sym = coin["symbol"]
    clean_base = raw_sym.split("/")[0]
    detail_id = f"detail_{clean_base}"

    rsi1h_cls  = rsi_class(coin["rsi_1h"])
    rsi15m_cls = rsi_class(coin["rsi_15m"])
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
            <td class="cnt"><span class="{rsi15m_cls}">{coin['rsi_15m']}</span></td>
            <td class="cnt"><span class="{gap_cls}">{gap_str}</span></td>
            <td class="cnt" data-bars="{coin['sig_bars']}">{sig_badge}</td>
            <td class="cnt"><span class="hl-badge">{hl_str}</span></td>
        </tr>
        <tr class="detail-row" id="tr_{detail_id}">
            <td colspan="7">
                <div class="zone-detail-single" id="{detail_id}">
                    <div class="zone-hdr-combined">
                        <span class="{rsi1h_cls}">&#9679; 1H RSI: {coin['rsi_1h']}</span> &nbsp;&nbsp;
                        <span class="{rsi15m_cls}">&#9679; 15M RSI: {coin['rsi_15m']}</span> &nbsp;&nbsp;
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

if not test_coins_data:
    rows_html = '<tr><td colspan="7" style="padding:24px;text-align:center;color:#55556a;font-style:italic;">No coins matched.</td></tr>'

html = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>AIO-RSIEMA SCREENER (15M CMA PREVIEW) - Blackberrien</title>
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
  <a href="https://blackberrien-excellent.github.io/cryptosignal247/aio-wmals" class="nav-btn nav-btn-inactive">AIO-WMALS</a>
  <a href="https://blackberrien-excellent.github.io/cryptosignal247/aio-wmaext" class="nav-btn nav-btn-inactive">AIO-WMAEXT</a>
  <a href="https://blackberrien-excellent.github.io/cryptosignal247/aio-orb" class="nav-btn nav-btn-inactive">AIO-ORB</a>
</div>

<div class="header">
  <div class="header-left">
    {logo_img_tag}
    <div class="header-content">
      <div class="header-title-wrap">
        <div class="header-title">AIO-RSIEMA SCREENER (15M CMA PREVIEW)</div>
        <div class="live-badge" style="background:rgba(255,196,0,0.15); border-color:#ffc400; color:#ffc400;"><span class="live-dot" style="background:#ffc400;"></span> 10-COIN TEST</div>
      </div>
      <div class="header-sub">Developed by <b>Ghazi Abbas Haider</b></div>
      <div class="header-sub">Scan: <b style="color:var(--cyan);">{scan_time}</b> &bull; Symbols: {len(test_coins_data)} scanned</div>
    </div>
  </div>
  <div class="header-center">
    <img src="https://blackberrien-excellent.github.io/cryptosignal247/bismillah_durood.png" class="islamic-calligraphy-img" alt="Bismillah &amp; Durood Sharif Calligraphy">
  </div>
</div>

<!-- Stats Strip -->
<div class="stats-strip">
  <div class="stat-box">Total Tested: <span class="val" style="color:var(--cyan);">{len(test_coins_data)}</span></div>
  <div class="stat-box">Timeframe: <span class="val" style="color:var(--bull);">15M (Exact TradingView CMA 50)</span></div>
  <div class="stat-box">New Feature: <span class="val" style="color:#00e5ff;">Signal Candle High/Low Single Column</span></div>
  <div class="stat-box">Status: <span class="val" style="color:#ffc400;">Local Review (Not Uploaded)</span></div>
</div>

<!-- Table Section -->
<div class="panel">
  <div class="panel-title" style="color:var(--cyan);">
    <span>15M CMA 50 WITH SIGNAL AGE &amp; TRIGGER CANDLE H/L ({len(test_coins_data)})</span>
  </div>
  <div style="overflow-x:auto">
    <table id="rsiema-table">
      <thead>
        <tr>
          <th onclick="sortTable('rsiema-table', 0, 'str')">Symbol &#8645;</th>
          <th onclick="sortTable('rsiema-table', 1, 'num')">Price &#8645;</th>
          <th onclick="sortTable('rsiema-table', 2, 'num')" style="text-align:center;">1H RSI &#8645;</th>
          <th onclick="sortTable('rsiema-table', 3, 'num')" style="text-align:center;">15M RSI &#8645;</th>
          <th onclick="sortTable('rsiema-table', 4, 'num')" style="text-align:center;">EMA 50 (15M) &#8645;</th>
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
function toggleRow(id) {{
  var tr = document.getElementById("tr_" + id);
  if (tr) tr.classList.toggle("open");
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
      var bA = parseFloat(cellA ? cellA.getAttribute("data-bars") : 999) || 999;
      var bB = parseFloat(cellB ? cellB.getAttribute("data-bars") : 999) || 999;
      return asc ? bA - bB : bB - bA;
    }}
    var ca = cellA ? cellA.innerText.trim() : "";
    var cb = cellB ? cellB.innerText.trim() : "";
    if (type === "num") {{
      var na = parseFloat(ca.replace(/[^0-9.-]+/g, "")) || 0;
      var nb = parseFloat(cb.replace(/[^0-9.-]+/g, "")) || 0;
      return asc ? na - nb : nb - na;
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

# Save strictly locally for manual review (Do NOT upload to website)
out_path = r"C:\Users\Blueberrien\Desktop\Crypto-Master-Workspace\AIO-RSIEMA\test_rsiema_preview.html"
with open(out_path, "w", encoding="utf-8") as f:
    f.write(html)

print(f"\nSUCCESS: Test HTML generated strictly for local review at:\n{out_path}")
print("WEBSITE UPLOAD WAS SKIPPED AS REQUESTED.")
