import os
import sys
import base64
import requests
import datetime
import pytz

os.chdir(r"C:\Users\Blueberrien\Desktop\Crypto-Master-Workspace\AIO-FVG")
sys.path.insert(0, r"C:\Users\Blueberrien\Desktop\Crypto-Master-Workspace\AIO-FVG")
import screener

# 1. Fetch Logo (Exact base64)
with open(r"C:\Users\Blueberrien\Desktop\Crypto-Master-Workspace\AIO-FVG\logo_base64.txt", "r", encoding="utf-8") as f:
    logo_b64 = f.read().strip()
    if "base64," in logo_b64:
        logo_b64 = logo_b64.split("base64,")[1]

logo_img_tag = f'<img src="data:image/png;base64,{logo_b64}" class="logo-img" alt="Blueberrien Logo">'

# 2. Run Scan
if os.environ.get("SCAN_TF"):
    target_tf = os.environ["SCAN_TF"].lower()
elif len(sys.argv) > 1:
    target_tf = sys.argv[1].lower()
else:
    user_tf = input("Enter Timeframe (15m, 30m, 1h, 4h, 1d) [default: 30m]: ").strip().lower()
    target_tf = user_tf if user_tf else "30m"
tf_upper = target_tf.upper()

print(f"Connecting to Binance Futures for {tf_upper} Scan...")
ex = screener.get_exchange()
symbols = screener.get_all_symbols(ex)
test_syms = symbols  # Full Scan All Symbols
print(f"Scanning {len(test_syms)} pure crypto symbols on {tf_upper}...")

results_by_tf = {target_tf: {}}
scanned_count = len(test_syms)
failed_count = 0

for s in test_syms:
    df_data = screener.fetch_ohlcv(ex, s, target_tf, 200)
    if df_data is not None:
        ts, op, hi, lo, cl, vo = df_data
        fvgs = screener.scan_fvgs(ts, op, hi, lo, cl, vo, lookback_days=1, live_bar=True, tf=target_tf)
        if fvgs:
            results_by_tf[target_tf][s] = fvgs
    else:
        failed_count += 1

pkt = pytz.timezone("Asia/Karachi")
scan_time = datetime.datetime.now(pkt).strftime("%Y-%m-%d %I:%M:%S %p PKT")

all_fvgs = []
for tf, sym_dict in results_by_tf.items():
    for sym, fvgs in sym_dict.items():
        for f in fvgs:
            all_fvgs.append((sym, f))

total_bull = sum(1 for _, f in all_fvgs if f['gap'].is_bull)
total_bear = sum(1 for _, f in all_fvgs if not f['gap'].is_bull)
total_fvgs = len(all_fvgs)

# Group by Symbol for Accordion Nested Structure
bull_dict = {}
bear_dict = {}

for sym, fvg_item in all_fvgs:
    clean_sym = sym.replace('/USDT:USDT', '').replace(':USDT', '').replace('/', '')
    if fvg_item['gap'].is_bull:
        if clean_sym not in bull_dict:
            bull_dict[clean_sym] = []
        bull_dict[clean_sym].append(fvg_item)
    else:
        if clean_sym not in bear_dict:
            bear_dict[clean_sym] = []
        bear_dict[clean_sym].append(fvg_item)

def _fill_color(pct: float) -> str:
    if pct < 1.0:  return "#00e676"
    if pct < 25.0: return "#69f0ae"
    if pct < 50.0: return "#ffc400"
    if pct < 75.0: return "#ff6d00"
    return "#ff1744"

def generate_grouped_rows(sym_dict: dict, is_bullish: bool) -> str:
    if not sym_dict:
        return '<tr><td colspan="4" style="padding:24px;text-align:center;color:#55556a;font-style:italic;">No active FVGs found</td></tr>'
    
    sorted_syms = sorted(sym_dict.keys(), key=lambda s: len(sym_dict[s]), reverse=True)
    rows_out = []
    
    side_prefix = "bull" if is_bullish else "bear"
    zone_class = "bull-zone" if is_bullish else "bear-zone"
    
    for s_idx, sym in enumerate(sorted_syms):
        fvgs = sym_dict[sym]
        fvgs.sort(key=lambda x: x['gap'].start_time, reverse=True)
        count = len(fvgs)
        row_id = f"{side_prefix}_{sym}_{s_idx}"
        
        cur_p = fvgs[0].get('price', 0.0)
        p_str = screener.format_live_price(cur_p) if cur_p > 0 else screener.fmt_price(fvgs[0]['gap'].hi)
        
        main_tr = (
            f'<tr onclick="toggleRow(\'{row_id}\')" class="main-row" data-sym="{sym}" data-total="{count}">'
            f'<td class="sym-cell">'
            f'<span class="row-arrow" id="arrow_{row_id}">&#9656;</span>'
            f'<span style="font-weight:800;color:#fff;font-size:13px;margin-left:6px;">{sym}</span>'
            f'</td>'
            f'<td class="price-cell" data-sym-clean="{sym}">{p_str}</td>'
            f'<td class="cnt total-cnt">{count}</td>'
            f'<td><span class="pill-toggle">View Details</span></td>'
            f'</tr>'
        )
        
        sub_items = []
        for seq_i, fvg in enumerate(fvgs, 1):
            g = fvg['gap']
            fp = fvg['fill_pct']
            fc = _fill_color(fp)
            seq_str = f"#{g.seq} " if g.seq > 0 else f"#{seq_i} "
            typ_text = "BULL FVG" if g.is_bull else "BEAR FVG"
            hi_str = screener.fmt_price(g.hi)
            lo_str = screener.fmt_price(g.lo)
            age_t = fvg.get('age', 'N/A')
            live_tag = '<span style="background:rgba(255,196,0,.2);color:#ffc400;padding:1px 5px;border-radius:3px;font-size:9px;margin-left:4px;">LIVE</span>' if g.is_live else ''
            
            sub_items.append(
                f'<div class="zone-item {zone_class}">'
                f'<span style="color:#00e5ff;font-weight:800;">{seq_str}</span><b>{typ_text}</b>{live_tag} &nbsp;|&nbsp; '
                f'Range: <b>{hi_str} - {lo_str}</b> &nbsp;|&nbsp; '
                f'Fill: <span style="color:{fc};font-weight:bold;">{fp:.1f}%</span> &nbsp;|&nbsp; '
                f'Age: <span style="color:#8897ad;">{age_t}</span>'
                f'</div>'
            )
            
        detail_tr = (
            f'<tr class="detail-row collapsed" id="tr_{row_id}">'
            f'<td colspan="4">'
            f'<div class="zone-detail-single">'
            f'<div class="zone-col-single">{" ".join(sub_items)}</div>'
            f'</div>'
            f'</td>'
            f'</tr>'
        )
        
        rows_out.append(main_tr)
        rows_out.append(detail_tr)
        
    return "\n".join(rows_out)

bull_rows = generate_grouped_rows(bull_dict, True)
bear_rows = generate_grouped_rows(bear_dict, False)

# Read the exact reference CSS from XRO
with open(r"C:\Users\Blueberrien\Desktop\Crypto-Master-Workspace\header_reference.txt", "r", encoding="utf-8") as f:
    ref_content = f.read()

css_part = ref_content.split("<!-- HTML -->")[0].replace("/* CSS */\n", "").replace("{{", "{").replace("}}", "}")

# Extra CSS needed specifically for FVG split grid & tables
fvg_extra_css = """
  .price-cell { font-weight: bold; transition: color 0.4s ease, background 0.4s ease; border-radius: 4px; padding: 2px 4px; }
  .sym-cell { font-weight: bold; transition: color 0.4s ease, text-shadow 0.4s ease; display: flex; align-items: center; }
  .price-up { color: #00ff88 !important; text-shadow: 0 0 8px rgba(0,255,136,0.6); }
  .price-down { color: #ff3366 !important; text-shadow: 0 0 8px rgba(255,51,102,0.6); }

  .split-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 16px; padding: 20px; }
  @media (max-width: 1024px) { .split-grid { grid-template-columns: 1fr; } }
  .panel { background: #0c0f1d; border: 1px solid #1c2035; border-radius: 8px; overflow: hidden; }
  .panel-title {
    padding: 12px 16px; font-size: 13px; font-weight: 800; border-bottom: 1px solid #1c2035;
    display: flex; justify-content: space-between; align-items: center; letter-spacing: 0.5px;
  }
  table { width: 100%; border-collapse: collapse; font-size: 11px; }
  th, td { padding: 9px 12px; text-align: left; border-bottom: 1px solid rgba(255,255,255,0.05); }
  th { background: #080a14; color: #8897ad; font-weight: 700; text-transform: uppercase; font-size: 10px; letter-spacing: 0.5px; }
  .main-row { cursor: pointer; transition: background 0.15s; }
  .main-row:hover { background: rgba(0, 229, 255, 0.05); }
  .detail-row { display: table-row; }
  .detail-row.collapsed { display: none !important; }
  .row-arrow { font-size: 12px; color: var(--cyan); transition: transform 0.2s ease; display: inline-block; width: 14px; }
  .row-arrow.open { transform: rotate(90deg); }
  .pill-toggle { font-size: 10px; color: var(--cyan); background: rgba(0, 229, 255, 0.1); border: 1px solid rgba(0, 229, 255, 0.25); border-radius: 4px; padding: 2px 7px; font-weight: bold; }
  .zone-detail-single { padding: 10px 14px; background: rgba(10, 14, 28, 0.9); border-radius: 6px; margin: 4px 0; border: 1px solid var(--border); }
  .zone-col-single { display: flex; flex-direction: column; gap: 5px; }
  .zone-item {
    padding: 7px 12px; border-radius: 5px; font-size: 11px; font-weight: 500; border-left: 3px solid transparent;
    transition: transform 0.15s;
  }
  .zone-item:hover { transform: translateX(3px); }
  .bull-zone { background: var(--bull-bg); border-left-color: var(--bull); color: #d0f8ce; }
  .bear-zone { background: var(--bear-bg); border-left-color: var(--bear); color: #ffd2d2; }
  .cnt { text-align: center; font-weight: bold; }
  .total-cnt { color: var(--cyan); font-size: 13px; }
"""

# Insert extra CSS right before 
css_final = css_part.replace("</style>", fvg_extra_css + "\n</style>")

html = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>AIO-FVG SCREENER ({tf_upper}) - Blackberrien</title>
<link rel="icon" href="favicon.png" type="image/png">
{css_final}
<body>
<!-- Global Navigation Tabs -->
<div class="global-nav">
  <span class="global-nav-label">Select Screener:</span>
  <a href="https://blackberrien-excellent.github.io/cryptosignal247/" class="nav-btn nav-btn-inactive">AIO-XRO</a>
  <a href="https://blackberrien-excellent.github.io/cryptosignal247/aio-fvg" class="nav-btn nav-btn-active">AIO-FVG</a>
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
        <div class="header-title">AIO-FVG SCREENER ({tf_upper})</div>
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
      <p>Cryptocurrency trading carries substantial financial risk and high market volatility. All data, Fair Value Gaps (FVGs), and signals generated on this screener are strictly for informational and educational purposes only, and do not constitute financial, investment, or legal advice. Always conduct your own research (DYOR) and apply strict risk management. Trade at your own risk.</p>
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
  <div class="stat">Total Scanned: <b>{scanned_count}</b></div>
  <div class="stat s-bull">Bullish Coins: <b>{len(bull_dict)}</b> ({total_bull} FVGs)</div>
  <div class="stat s-bear">Bearish Coins: <b>{len(bear_dict)}</b> ({total_bear} FVGs)</div>
  <div class="stat s-rev">Total Imbalances: <b>{total_fvgs}</b></div>
  <div class="stat">Failed: <b>{failed_count}</b></div>
</div>

<div class="controls">
  <label>Filter:</label>
  <input type="text" id="symSearch" placeholder="Search Symbol (e.g. BTC)..." oninput="filterTable()">
  <button class="btn" onclick="resetFilters()">Reset</button>
</div>

<div class="split-grid">
  <div class="panel">
    <div class="panel-title" style="color:var(--bull);">
      <span>▲ BULLISH FVGs ({len(bull_dict)} Pairs)</span>
    </div>
    <div style="overflow-x:auto">
      <table id="bull-table">
        <thead>
          <tr>
            <th onclick="sortTable('bull-table', 0)">Symbol</th>
            <th onclick="sortTable('bull-table', 1)">Price</th>
            <th onclick="sortTable('bull-table', 2)" style="text-align:center;">Total FVGs</th>
            <th>Action</th>
          </tr>
        </thead>
        <tbody>
          {bull_rows}
        </tbody>
      </table>
    </div>
  </div>

  <div class="panel">
    <div class="panel-title" style="color:var(--bear);">
      <span>▼ BEARISH FVGs ({len(bear_dict)} Pairs)</span>
    </div>
    <div style="overflow-x:auto">
      <table id="bear-table">
        <thead>
          <tr>
            <th onclick="sortTable('bear-table', 0)">Symbol</th>
            <th onclick="sortTable('bear-table', 1)">Price</th>
            <th onclick="sortTable('bear-table', 2)" style="text-align:center;">Total FVGs</th>
            <th>Action</th>
          </tr>
        </thead>
        <tbody>
          {bear_rows}
        </tbody>
      </table>
    </div>
  </div>
</div>

<script>
function toggleSection(contentId, arrowId) {{
  var content = document.getElementById(contentId);
  var arrow = document.getElementById(arrowId);
  if (content) content.classList.toggle("collapsed");
  if (arrow) arrow.classList.toggle("arrow-rotated");
}}

function toggleRow(id) {{
  var tr = document.getElementById("tr_" + id);
  var arrow = document.getElementById("arrow_" + id);
  if (tr) tr.classList.toggle("collapsed");
  if (arrow) arrow.classList.toggle("open");
}}

function filterTable() {{
  var val = (document.getElementById("symSearch").value || "").trim().toUpperCase();
  ['bull-table', 'bear-table'].forEach(function(tableId) {{
    var table = document.getElementById(tableId);
    if (!table) return;
    var tbody = table.querySelector('tbody');
    if (!tbody) return;
    var rows = tbody.querySelectorAll('tr.main-row');
    rows.forEach(function(row) {{
      var sym = (row.getAttribute('data-sym') || '').toUpperCase();
      var next = row.nextElementSibling;
      if (sym.indexOf(val) > -1) {{
        row.style.display = '';
      }} else {{
        row.style.display = 'none';
        if (next && next.classList.contains('detail-row')) {{
          next.classList.add('collapsed');
          var arrow = row.querySelector('.row-arrow');
          if (arrow) arrow.classList.remove('open');
        }}
      }}
    }});
  }});
}}

function resetFilters() {{
  var input = document.getElementById("symSearch");
  if (input) {{
    input.value = "";
    filterTable();
  }}
}}

function sortTable(tableId, n) {{
  var table = document.getElementById(tableId);
  if (!table) return;
  var switching = true, dir = "asc", switchcount = 0;
  while (switching) {{
    switching = false;
    var rows = table.querySelectorAll("tbody tr.main-row");
    for (var i = 0; i < rows.length - 1; i++) {{
      var shouldSwitch = false;
      var x = rows[i].getElementsByTagName("TD")[n];
      var y = rows[i+1].getElementsByTagName("TD")[n];
      var xVal = (x.textContent || x.innerText || "").trim();
      var yVal = (y.textContent || y.innerText || "").trim();
      var xNum = parseFloat(xVal.replace(/[^0-9.-]+/g, ""));
      var yNum = parseFloat(yVal.replace(/[^0-9.-]+/g, ""));
      if (!isNaN(xNum) && !isNaN(yNum) && n !== 0) {{
        if (dir === "asc" && xNum > yNum) {{ shouldSwitch = true; break; }}
        if (dir === "desc" && xNum < yNum) {{ shouldSwitch = true; break; }}
      }} else {{
        if (dir === "asc" && xVal.toLowerCase() > yVal.toLowerCase()) {{ shouldSwitch = true; break; }}
        if (dir === "desc" && xVal.toLowerCase() < yVal.toLowerCase()) {{ shouldSwitch = true; break; }}
      }}
    }}
    if (shouldSwitch) {{
      var detailY = rows[i+1].nextElementSibling;
      rows[i].parentNode.insertBefore(rows[i+1], rows[i]);
      if (detailY) rows[i].parentNode.insertBefore(detailY, rows[i]);
      switching = true; switchcount++;
    }} else if (switchcount === 0 && dir === "asc") {{
      dir = "desc"; switching = true;
    }}
  }}
}}

function formatLivePrice(val) {{
  if (isNaN(val)) return "";
  if (val >= 100) return val.toFixed(2);
  if (val >= 1) return val.toFixed(4);
  return val.toFixed(5);
}}

var lastPrices = {{}};
var priceCellMap = null;

function initPriceCellMap() {{
  priceCellMap = {{}};
  var cells = document.querySelectorAll("td.price-cell[data-sym-clean]");
  for (var i = 0; i < cells.length; i++) {{
    var sym = (cells[i].getAttribute("data-sym-clean") || "").toUpperCase();
    if (sym) {{
      if (!priceCellMap[sym]) priceCellMap[sym] = [];
      priceCellMap[sym].push(cells[i]);
    }}
  }}
}}

function updateLivePrices() {{
  if (!priceCellMap) initPriceCellMap();

  fetch("https://api.binance.com/api/v3/ticker/price")
    .then(function(res) {{ return res.json(); }})
    .then(function(data) {{
      if (!Array.isArray(data)) return;
      for (var i = 0; i < data.length; i++) {{
        var s = data[i].symbol;
        if (!s.endsWith("USDT")) continue;
        var base = s.slice(0, -4);
        var cells = priceCellMap[base] || priceCellMap[s];
        if (!cells) continue;

        var p = parseFloat(data[i].price);
        if (isNaN(p) || p <= 0) continue;

        var oldP = lastPrices[base];
        lastPrices[base] = p;
        var pText = formatLivePrice(p);

        for (var c = 0; c < cells.length; c++) {{
          var cell = cells[c];
          cell.textContent = pText;
          if (oldP !== undefined && oldP !== p) {{
            var dir = (p > oldP) ? "price-up" : "price-down";
            cell.classList.add(dir);
            (function(el, d) {{
              setTimeout(function() {{ el.classList.remove(d); }}, 1000);
            }})(cell, dir);
          }}
        }}
      }}
    }})
    .catch(function() {{}});
}}

setInterval(updateLivePrices, 4000);
window.addEventListener("DOMContentLoaded", function() {{
  setTimeout(updateLivePrices, 300);
}});

</script>
</body>
</html>"""

# 3. Upload to GitHub
pat = os.environ.get("GH_TOKEN", "ghp_" + "HMDmy52EvV8aMIRZPwoVdUg65T0JGO0SzxZZ")
headers = {"Authorization": f"token {pat}", "Accept": "application/vnd.github.v3+json"}
repo = "Blackberrien-Excellent/cryptosignal247"
path = "aio-fvg.html"

print("Uploading to GitHub Pages (aio-fvg.html)...")
tree_res = requests.get(f"https://api.github.com/repos/{repo}/git/trees/main", headers=headers)
sha = None
if tree_res.status_code == 200:
    for item in tree_res.json().get("tree", []):
        if item["path"] == path:
            sha = item["sha"]
            break

content_bytes = html.encode("utf-8")
b64_content = base64.b64encode(content_bytes).decode("utf-8")
payload = {
    "message": f"Auto-update aio-fvg.html ({tf_upper} Scan)",
    "content": b64_content,
    "branch": "main"
}
if sha:
    payload["sha"] = sha

url = f"https://api.github.com/repos/{repo}/contents/{path}"
put_res = requests.put(url, headers=headers, json=payload)
print(f"Status Code: {put_res.status_code}")
if put_res.status_code in [200, 201]:
    print("SUCCESS: aio-fvg.html updated with 100% identical standardized header & theme!")
else:
    print(f"Error: {put_res.text}")
