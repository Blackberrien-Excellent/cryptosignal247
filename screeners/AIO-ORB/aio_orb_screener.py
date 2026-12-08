import asyncio
import aiohttp
import pandas as pd
import numpy as np
import time
import os
import sys
import webbrowser
from datetime import datetime, timezone
from rich.console import Console
from rich.table import Table
from rich import box

console = Console()

# ==============================================================================
# CONFIGURATION & CONSTANTS
# ==============================================================================
CONCURRENCY_LIMIT = 25
TIMEFRAME = '4h'

# Public Binance Futures REST endpoints (Bypasses US geo-ip block by calling fapi direct)
BASE_URL = "https://fapi.binance.com"

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
REPORTS_DIR = os.path.join(SCRIPT_DIR, "reports")
os.makedirs(REPORTS_DIR, exist_ok=True)

# Load Logo
LOGO_BASE64 = ""
for fname in ["logo_base64.txt", "logo_b64.txt"]:
    fpath = os.path.join(SCRIPT_DIR, fname)
    if os.path.exists(fpath):
        try:
            with open(fpath, "r", encoding="utf-8-sig") as lf:
                LOGO_BASE64 = lf.read().strip()
                if LOGO_BASE64:
                    break
        except Exception:
            pass
if LOGO_BASE64 and not LOGO_BASE64.startswith("data:") and not LOGO_BASE64.startswith("http"):
    LOGO_BASE64 = f"data:image/png;base64,{LOGO_BASE64}"
elif not LOGO_BASE64:
    LOGO_BASE64 = "https://raw.githubusercontent.com/Blackberrien-Excellent/cryptosignal247/main/blackberrien_logo.png"

def calculate_rsi(series, period=14):
    delta = series.diff()
    gain = (delta.where(delta > 0, 0.0))
    loss = (-delta.where(delta < 0, 0.0))
    avg_gain = gain.ewm(alpha=1/period, min_periods=period, adjust=False).mean()
    avg_loss = loss.ewm(alpha=1/period, min_periods=period, adjust=False).mean()
    rs = avg_gain / (avg_loss + 1e-10)
    return 100 - (100 / (1 + rs))

def get_rsi_regime(rsi_val):
    if np.isnan(rsi_val):
        return "N/A", "rsi-neutral"
    if rsi_val < 20:
        return f"{rsi_val:.1f} (Rev Exp)", "rsi-rev"
    elif rsi_val <= 40:
        return f"{rsi_val:.1f} (Bear)", "rsi-bear"
    elif rsi_val <= 50:
        return f"{rsi_val:.1f} (Neutral)", "rsi-neutral"
    elif rsi_val <= 60:
        return f"{rsi_val:.1f} (Bull)", "rsi-bull"
    elif rsi_val <= 80:
        return f"{rsi_val:.1f} (Super Bull)", "rsi-superbull"
    else:
        return f"{rsi_val:.1f} (Exhaust)", "rsi-exhaust"

async def fetch_all_futures_pairs(session):
    """Fetch 100% of all active USDT-M Perpetual Futures pairs sorted by 24h volume directly from fapi."""
    console.print("[bold cyan]🔍 Loading full Binance USDT-M Futures market catalogue...[/bold cyan]")
    
    # 1. Exchange info for perpetuals
    url_info = f"{BASE_URL}/fapi/v1/exchangeInfo"
    url_ticker = f"{BASE_URL}/fapi/v1/ticker/24hr"

    async with session.get(url_info, timeout=aiohttp.ClientTimeout(total=15)) as resp:
        if resp.status != 200:
            console.print(f"[red]Error fetching exchange info: {resp.status}[/red]")
            return []
        data_info = await resp.json()

    # Active pure crypto USDT perpetuals (Strictly excludes TradFi, equities, indices, and commodities)
    active_syms = set(
        s['symbol'] for s in data_info['symbols']
        if s.get('contractType') == 'PERPETUAL'
        and s.get('status') == 'TRADING'
        and s.get('quoteAsset') == 'USDT'
        and s.get('underlyingType') not in ('EQUITY', 'KR_EQUITY', 'HK_EQUITY', 'CN_EQUITY', 'JP_EQUITY', 'INDEX', 'COMMODITY', 'FX')
        and not any(x in str(s.get('underlyingSubType', [])) for x in ['TradFi', 'Index'])
    )

    # 2. 24hr tickers for sorting by quote volume
    async with session.get(url_ticker, timeout=aiohttp.ClientTimeout(total=15)) as resp:
        if resp.status != 200:
            console.print(f"[red]Error fetching 24hr tickers: {resp.status}[/red]")
            return []
        data_tickers = await resp.json()

    futures_pairs = []
    for t in data_tickers:
        sym = t['symbol']
        if sym in active_syms:
            q_vol = float(t.get('quoteVolume', 0))
            last_p = float(t.get('lastPrice', 0))
            if q_vol > 0 and last_p > 0:
                clean_sym = sym.replace('USDT', '')
                futures_pairs.append({
                    'symbol': sym,
                    'clean_sym': clean_sym,
                    'last': last_p,
                    'volume': q_vol
                })

    futures_pairs.sort(key=lambda x: x['volume'], reverse=True)
    console.print(f"[bold green]✓ Loaded {len(futures_pairs)} active USDT-M Perpetual contracts sorted by volume.[/bold green]")
    return futures_pairs

async def fetch_klines(session, symbol, interval="4h", limit=60):
    url = f"{BASE_URL}/fapi/v1/klines"
    params = {"symbol": symbol, "interval": interval, "limit": limit}
    try:
        async with session.get(url, params=params, timeout=aiohttp.ClientTimeout(total=10)) as resp:
            if resp.status == 200:
                return await resp.json()
    except Exception:
        pass
    return None

async def scan_single_pair(semaphore, session, pair_info, progress_state, total_count, all_results):
    symbol = pair_info['symbol']
    clean_sym = pair_info['clean_sym']

    async with semaphore:
        try:
            klines = await fetch_klines(session, symbol, interval=TIMEFRAME, limit=60)
            if klines and len(klines) >= 45:
                df = pd.DataFrame(klines, columns=[
                    'open_time', 'open', 'high', 'low', 'close', 'volume',
                    'close_time', 'qav', 'num_trades', 'taker_base_vol', 'taker_quote_vol', 'ignore'
                ])
                df['datetime'] = pd.to_datetime(df['open_time'], unit='ms', utc=True)
                df['high'] = df['high'].astype(float)
                df['low'] = df['low'].astype(float)
                df['close'] = df['close'].astype(float)
                df['open'] = df['open'].astype(float)
                df['volume'] = df['volume'].astype(float)

                df['rsi'] = calculate_rsi(df['close'], period=14)
                df['vol_sma40'] = df['volume'].rolling(window=40).mean()

                current_price = df['close'].iloc[-1]

                # 00:00 UTC (05:00 AM PKT) reference candle
                now_utc = datetime.now(timezone.utc)
                today_utc_start = datetime(now_utc.year, now_utc.month, now_utc.day, 0, 0, 0, tzinfo=timezone.utc)

                ref_rows = df[df['datetime'] == today_utc_start]
                if ref_rows.empty:
                    hour_zero_candles = df[df['datetime'].dt.hour == 0]
                    if not hour_zero_candles.empty:
                        ref_candle = hour_zero_candles.iloc[-1]
                        day_open_price = ref_candle['open']
                    else:
                        ref_candle = None
                else:
                    ref_candle = ref_rows.iloc[0]
                    day_open_price = ref_candle['open']

                if ref_candle is not None:
                    ref_high = float(ref_candle['high'])
                    ref_low = float(ref_candle['low'])
                    ref_mid = (ref_high + ref_low) / 2.0
                    ref_vol = float(ref_candle['volume'])

                    # Freeze RSI and Vol SMA(40) at the 4H reference candle close
                    ref_rsi = float(ref_candle['rsi']) if not np.isnan(ref_candle['rsi']) else 50.0
                    vol_sma_val = float(ref_candle['vol_sma40']) if not np.isnan(ref_candle['vol_sma40']) else float(df['vol_sma40'].iloc[-1])
                    rvol = (ref_vol / vol_sma_val) if vol_sma_val and vol_sma_val > 0 else 0.0

                    day_change_pct = ((current_price - day_open_price) / day_open_price) * 100.0
                    mid_regime = "Above Mid" if current_price >= ref_mid else "Below Mid"

                    if current_price > ref_high:
                        status_cat = "BULL"
                        status_label = "BULL BREAKOUT"
                        status_tag = "tag-bull"
                    elif current_price < ref_low:
                        status_cat = "BEAR"
                        status_label = "BEAR BREAKDOWN"
                        status_tag = "tag-bear"
                    else:
                        status_cat = "INSIDE"
                        if current_price >= ref_mid:
                            status_label = "INSIDE (Upper Mid)"
                            status_tag = "tag-upper"
                        else:
                            status_label = "INSIDE (Lower Mid)"
                            status_tag = "tag-lower"

                    rsi_label, rsi_cls = get_rsi_regime(ref_rsi)

                    res = {
                        "symbol": clean_sym,
                        "full_symbol": symbol,
                        "price": current_price,
                        "day_change": day_change_pct,
                        "range_high": ref_high,
                        "range_low": ref_low,
                        "range_mid": ref_mid,
                        "mid_regime": mid_regime,
                        "rsi_val": ref_rsi,
                        "rsi_label": rsi_label,
                        "rsi_cls": rsi_cls,
                        "vol": ref_vol,
                        "vol_sma": vol_sma_val,
                        "rvol": rvol,
                        "status_cat": status_cat,
                        "status_label": status_label,
                        "status_tag": status_tag,
                        "volume_24h": pair_info['volume']
                    }
                    all_results.append(res)
        except Exception:
            pass
        finally:
            progress_state['done'] += 1
            idx = progress_state['done']
            pct = (idx / total_count) * 100
            
            bar_len = 28
            filled = int(bar_len * idx // total_count)
            bar = "█" * filled + "░" * (bar_len - filled)
            
            sys.stdout.write(f"\r  ⚡ Scanning 4H ORB: |{bar}| [{idx}/{total_count}] ({pct:.1f}%) | Matched: {len(all_results)} | Workers: {CONCURRENCY_LIMIT} ")
            sys.stdout.flush()

def generate_html_report(data, filename):
    now_utc_str = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
    now_pkt_str = datetime.now().strftime("%Y-%m-%d %I:%M:%S %p PKT")
    total_pairs = len(data)
    bull_count = sum(1 for x in data if x['status_cat'] == "BULL")
    bear_count = sum(1 for x in data if x['status_cat'] == "BEAR")
    inside_count = sum(1 for x in data if x['status_cat'] == "INSIDE")

    rows_html = ""
    for item in data:
        chg = item['day_change']
        chg_cls = "text-bull" if chg >= 0 else "text-bear"
        chg_sign = "+" if chg >= 0 else ""
        mid_cls = "text-bull" if item['mid_regime'] == "Above Mid" else "text-bear"
        mid_arr = "▲" if item['mid_regime'] == "Above Mid" else "▼"

        fmt = lambda p: f"{p:.4f}" if p < 10 else f"{p:.2f}"

        rows_html += f"""
        <tr class="main-row" data-sym="{item['symbol']}" data-status="{item['status_cat']}">
            <td class="sym-cell"><strong>{item['symbol']}</strong> <span style="font-size:10px; color:#5c6b8c;">USDT</span></td>
            <td class="price-cell" data-sym-clean="{item['symbol']}">{fmt(item['price'])}</td>
            <td class="{chg_cls} fw-bold" style="text-align:right;">{chg_sign}{chg:.2f}%</td>
            <td class="text-bull" style="text-align:right;">{fmt(item['range_high'])}</td>
            <td class="text-bear" style="text-align:right;">{fmt(item['range_low'])}</td>
            <td style="color:#00e5ff; text-align:right;">{fmt(item['range_mid'])}</td>
            <td class="{mid_cls}" style="text-align:center;">{mid_arr} {item['mid_regime']}</td>
            <td style="text-align:center;"><span class="rsi-badge {item['rsi_cls']}">{item['rsi_label']}</span></td>
            <td style="text-align:right; font-weight:600; color:#ffd700;">{item['rvol']:.2f}x</td>
            <td style="text-align:center;"><span class="status-badge {item['status_tag']}">{item['status_label']}</span></td>
        </tr>
        """

    html_template = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<link rel="icon" type="image/png" href="https://blackberrien-excellent.github.io/cryptosignal247/favicon.png">
<meta property="og:title" content="CryptoSignal247 - AIO-ORB Live Screener">
<meta property="og:description" content="All-In-One Opening Range Breakout / Breakdown Screener (05:00 - 09:00 AM PKT)">
<title>AIO-ORB Screener (5AM - 9AM PKT) — {now_utc_str}</title>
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

  /* Top Navigation Switcher Bar */
  .global-nav {{
    background: #06070d;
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
  .nav-btn-inactive {{
    background: rgba(0, 229, 255, 0.1);
    color: #00e5ff;
    border: 1px solid rgba(0, 229, 255, 0.3);
  }}
  .nav-btn-inactive:hover {{
    background: rgba(0, 229, 255, 0.25);
    color: #fff;
  }}
  .nav-btn-active {{
    background: rgba(0, 230, 118, 0.2);
    color: #00E676;
    border: 1px solid #00E676;
    box-shadow: 0 0 10px rgba(0, 230, 118, 0.3);
  }}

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
    width: 7px; height: 7px; border-radius: 50%; background: var(--bull);
    box-shadow: 0 0 8px var(--bull); animation: liveDot 1.4s ease-in-out infinite;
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
  .header-link:hover .btn-icon {{ transform: scale(1.15); }}
  .header-center {{
    display: flex;
    align-items: center;
    justify-content: center;
    padding: 6px 16px;
    background: transparent;
    border: none;
    border-radius: 8px;
    flex: 0 0 auto;
    transition: all 0.3s ease;
  }}
  .header-center:hover {{
    border: none;
    box-shadow: none;
    background: transparent;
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
  .header-disclaimer p {{
    margin: 0;
    color: #cbd5e1;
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
  .islamic-calligraphy-img {{
    height: 68px;
    width: auto;
    max-width: 260px;
    object-fit: contain;
    filter: drop-shadow(0 0 8px rgba(0, 229, 255, 0.6));
    transition: transform 0.3s ease, filter 0.3s ease;
  }}
  .collapsible-content {{ display: block; }}
  .collapsible-content.collapsed {{ display: none; }}
  .arrow-rotated {{ transform: rotate(-90deg) !important; }}

  .trading-guide-section {{
    margin: 12px 20px 0 20px;
    background: linear-gradient(135deg, rgba(20, 23, 38, 0.9), rgba(11, 14, 26, 0.95));
    border: 1px solid var(--border); border-radius: 8px; padding: 12px 16px;
  }}
  .guide-header {{
    display: flex; justify-content: space-between; align-items: center;
  }}
  .guide-title {{
    color: var(--cyan); font-weight: 700; font-size: 13px; text-transform: uppercase; letter-spacing: 0.8px;
    display: flex; align-items: center;
  }}
  .guide-pill {{
    background: rgba(0, 229, 255, 0.12); border: 1px solid var(--cyan); color: var(--cyan);
    font-size: 10.5px; padding: 2px 8px; border-radius: 10px; font-weight: 600;
  }}
  .guide-grid {{
    display: grid; grid-template-columns: repeat(auto-fit, minmax(260px, 1fr)); gap: 12px; margin-top: 10px;
  }}
  .guide-card {{
    background: rgba(14, 16, 27, 0.7); border: 1px solid #1f2438; border-radius: 6px; padding: 10px 12px;
  }}
  .guide-card-title {{ font-size: 12px; font-weight: 700; color: #ffd700; margin-bottom: 4px; }}
  .guide-card-text {{ font-size: 11.5px; color: #a4b3c6; line-height: 1.4; }}

  .stats {{
    display: flex; gap: 10px; padding: 12px 20px; flex-wrap: wrap; background: #0c0e18; border-bottom: 1px solid #191c2c;
  }}
  .stat {{
    background: var(--bg2); border: 1px solid var(--border); border-radius: 6px;
    padding: 6px 14px; font-size: 12px; color: #9aa8be;
  }}
  .stat b {{ font-size: 14px; margin-left: 4px; }}
  .s-bull {{ border-color: rgba(0, 230, 118, 0.35); color: #fff; }}
  .s-bull b {{ color: var(--bull); }}
  .s-bear {{ border-color: rgba(255, 82, 82, 0.35); color: #fff; }}
  .s-bear b {{ color: var(--bear); }}
  .s-inside {{ border-color: rgba(255, 183, 77, 0.35); color: #fff; }}
  .s-inside b {{ color: var(--warning); }}

  .legend {{
    display: flex; gap: 16px; padding: 8px 20px; font-size: 11.5px; color: #8897ad; flex-wrap: wrap;
    background: #090a12; border-bottom: 1px solid #161928; align-items: center;
  }}
  .lg {{ display: flex; align-items: center; gap: 6px; }}
  .dot {{ width: 9px; height: 9px; border-radius: 50%; }}
  .dot-bull {{ background: var(--bull); box-shadow: 0 0 6px var(--bull); }}
  .dot-bear {{ background: var(--bear); box-shadow: 0 0 6px var(--bear); }}
  .dot-upper {{ background: #38bdf8; box-shadow: 0 0 6px #38bdf8; }}
  .dot-lower {{ background: #fbbf24; box-shadow: 0 0 6px #fbbf24; }}

  .controls {{
    display: flex; gap: 12px; padding: 12px 20px; align-items: center; flex-wrap: wrap;
    background: #0d0f1b; border-bottom: 1px solid var(--border);
  }}
  .controls label {{ font-size: 12px; font-weight: 600; color: #9aa8be; }}
  .controls input, .controls select {{
    background: #141726; border: 1px solid var(--border); color: #fff;
    padding: 6px 10px; border-radius: 6px; font-size: 12px; outline: none;
    font-family: inherit;
  }}
  .controls input:focus, .controls select:focus {{ border-color: var(--cyan); }}
  .btn {{
    background: rgba(0, 229, 255, 0.14); border: 1px solid var(--cyan); color: var(--cyan);
    padding: 6px 14px; border-radius: 6px; font-weight: 700; font-size: 12px; cursor: pointer;
    transition: all 0.2s;
  }}
  .btn:hover {{ background: var(--cyan); color: #000; }}

  .wrap {{ padding: 16px 20px; overflow-x: auto; }}
  table {{
    width: 100%; border-collapse: separate; border-spacing: 0;
    background: var(--card-bg); border: 1px solid var(--border); border-radius: 8px;
    overflow: hidden;
  }}
  th {{
    background: var(--bg3); color: var(--cyan); font-size: 12px; font-weight: bold;
    padding: 11px 12px; text-align: left; border-bottom: 1px solid var(--border);
    cursor: pointer; position: sticky; top: 0; user-select: none;
  }}
  th:hover {{ background: #1b1f35; color: #fff; }}
  td {{
    padding: 9px 12px; border-bottom: 1px solid var(--border); color: #fff; font-size: 13px;
  }}
  tr.main-row:hover td {{
    background: rgba(0, 229, 255, 0.05);
  }}
  .sym-cell {{ font-weight: bold; font-size: 14px; color: #ffffff; letter-spacing: 0.5px; transition: color 0.4s ease, text-shadow 0.4s ease; }}
  .price-cell {{ font-weight: 700; font-size: 13px; color: #ffffff; text-align: right; transition: color 0.4s ease, text-shadow 0.4s ease; border-radius: 4px; padding: 2px 4px; }}
  .text-bull {{ color: var(--bull) !important; font-weight: 700; }}
  .text-bear {{ color: var(--bear) !important; font-weight: 700; }}

  .status-badge {{
    display: inline-block; padding: 4px 10px; border-radius: 4px; font-size: 11.5px; font-weight: 800;
    letter-spacing: 0.5px; text-transform: uppercase;
  }}
  .tag-bull {{ background: var(--bull-bg); border: 1px solid var(--bull); color: var(--bull); }}
  .tag-bear {{ background: var(--bear-bg); border: 1px solid var(--bear); color: var(--bear); }}
  .tag-upper {{ background: rgba(56, 189, 248, 0.15); border: 1px solid #38bdf8; color: #38bdf8; }}
  .tag-lower {{ background: rgba(251, 191, 36, 0.15); border: 1px solid #fbbf24; color: #fbbf24; }}

  .rsi-badge {{
    display: inline-block; padding: 3px 8px; border-radius: 4px; font-size: 11.5px; font-weight: 700;
  }}
  .rsi-superbull {{ background: rgba(5, 150, 105, 0.25); border: 1px solid #10b981; color: #34d399; }}
  .rsi-bull {{ background: rgba(16, 185, 129, 0.18); border: 1px solid #10b981; color: #6ee7b7; }}
  .rsi-neutral {{ background: rgba(107, 114, 128, 0.2); border: 1px solid #6b7280; color: #d1d5db; }}
  .rsi-bear {{ background: rgba(220, 38, 38, 0.22); border: 1px solid #ef4444; color: #f87171; }}
  .rsi-rev {{ background: rgba(147, 51, 234, 0.25); border: 1px solid #a855f7; color: #c084fc; font-weight:800; }}
  .rsi-exhaust {{ background: rgba(234, 179, 8, 0.25); border: 1px solid #eab308; color: #fde047; font-weight:800; }}

  .price-up {{ color: #00ff88 !important; text-shadow: 0 0 10px rgba(0,255,136,0.7); }}
  .price-down {{ color: #ff3366 !important; text-shadow: 0 0 10px rgba(255,51,102,0.7); }}
</style>
</head>
<body>

<!-- Global Navigation Tabs -->
<div class="global-nav">
  <span class="global-nav-label">Select Screener:</span>
  <a href="https://blackberrien-excellent.github.io/cryptosignal247/" class="nav-btn nav-btn-inactive">AIO-XRO</a>
  <a href="https://blackberrien-excellent.github.io/cryptosignal247/aio-fvg" class="nav-btn nav-btn-inactive">AIO-FVG</a>
  <a href="https://blackberrien-excellent.github.io/cryptosignal247/aio-rsiema" class="nav-btn nav-btn-inactive">AIO-RSIEMA</a>
  <a href="https://blackberrien-excellent.github.io/cryptosignal247/aio-rsivwap" class="nav-btn nav-btn-inactive">AIO-RSIVWAP</a>
  <a href="https://blackberrien-excellent.github.io/cryptosignal247/aio-sema" class="nav-btn nav-btn-inactive">AIO-SEMA</a>
  <a href="https://blackberrien-excellent.github.io/cryptosignal247/aio-orb" class="nav-btn nav-btn-active">AIO-ORB</a>
  <a href="https://blackberrien-excellent.github.io/cryptosignal247/aio-wmals" class="nav-btn nav-btn-inactive">AIO-WMALS</a>
  <a href="https://blackberrien-excellent.github.io/cryptosignal247/aio-wmaext" class="nav-btn nav-btn-inactive">AIO-WMAEXT</a>
</div>

<div class="header">
  <div class="header-left">
    <img src="{LOGO_BASE64}" class="logo-img" alt="Blueberrien Logo">
    <div class="header-content">
      <div class="header-title-wrap">
        <div class="header-title">AIO-ORB SCREENER</div>
        <div class="live-badge"><span class="live-dot"></span> LIVE 24/7</div>
      </div>
      <div class="header-sub">Developed by <b>Ghazi Abbas Haider</b></div>
      <div class="header-links">
        <a href="https://t.me/CryptoPremiumLab" target="_blank" class="header-link link-tg"><svg class="btn-icon icon-tg" viewBox="0 0 24 24" width="16" height="16" fill="currentColor"><path d="M12 2C6.48 2 2 6.48 2 12s4.48 10 10 10 10-4.48 10-10S17.52 2 12 2zm4.64 6.8c-.15 1.58-.8 5.42-1.13 7.19-.14.75-.42 1-.68 1.03-.58.05-1.02-.38-1.58-.75-.88-.58-1.38-.94-2.23-1.5-.99-.65-.35-1.01.22-1.59.15-.15 2.71-2.48 2.76-2.69a.2.2 0 00-.05-.18c-.06-.05-.14-.03-.21-.02-.09.02-1.49.95-4.22 2.79-.4.27-.76.41-1.08.4-.36-.01-1.04-.2-1.55-.37-.63-.2-1.12-.31-1.08-.66.02-.18.27-.36.74-.55 2.92-1.27 4.86-2.11 5.83-2.51 2.78-1.16 3.35-1.36 3.73-1.36.08 0 .27.02.39.12.1.08.13.19.14.27-.01.06.01.24 0 .38z"/></svg> Telegram</a>
        <a href="https://www.tradingview.com/u/Blueberrien-Excellent" target="_blank" class="header-link link-tv"><svg class="btn-icon icon-tv" viewBox="0 0 36 28" width="18" height="14" fill="currentColor"><path d="M14 22H7V6h7v16zm1-16h7v16h-7V6zm8 16h7v-9h-7v9z"/></svg> TradingView</a>
        <a href="https://www.facebook.com/share/1En4Kxkwn3/" target="_blank" class="header-link link-fb"><svg class="btn-icon icon-fb" viewBox="0 0 24 24" width="16" height="16" fill="currentColor"><path d="M24 12.073c0-6.627-5.373-12-12-12s-12 5.373-12 12c0 5.99 4.388 10.954 10.125 11.854v-8.385H7.078v-3.47h3.047V9.43c0-3.007 1.792-4.669 4.533-4.669 1.312 0 2.686.235 2.686.235v2.953H15.83c-1.491 0-1.956.925-1.956 1.874v2.25h3.328l-.532 3.47h-2.796v8.385C19.612 23.027 24 18.062 24 12.073z"/></svg> Facebook</a>
      </div>
      <div class="header-sub">Scan: <b style="color:var(--cyan);">{now_pkt_str}</b></div>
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
      <p>Cryptocurrency trading carries substantial financial risk and high market volatility. All data, opening range breakouts, and signals generated on this screener are strictly for informational and educational purposes only, and do not constitute financial, investment, or legal advice. Always conduct your own research (DYOR) and apply strict risk management. Trade at your own risk.</p>
    </div>
  </div>
</div>

<div class="trading-guide-section">
  <div class="guide-header" onclick="toggleSection('guideGrid', 'guideArrow')" style="cursor:pointer; user-select:none;">
    <div class="guide-title">
      <span>&#128161; AIO-ORB Execution Rules &amp; RSI Regimes</span>
      <span id="guideArrow" style="font-size:12px; color:var(--cyan); transition:transform 0.2s; margin-left:8px;">&#9660;</span>
    </div>
    <div class="guide-pill">&#10004; Golden Strategy Rules (Click to Expand / Collapse)</div>
  </div>
  <div class="guide-grid collapsible-content collapsed" id="guideGrid">
    <div class="guide-card">
      <div class="guide-card-title">&#128337; 1. Opening Range (05:00 - 09:00 PKT)</div>
      <div class="guide-card-text">
        Day's 1st 4H candle establishes the session boundary. <b>Range High</b> acts as critical Resistance, <b>Range Low</b> as Support, and <b>Mid (50%)</b> is the Equilibrium point.
      </div>
    </div>
    <div class="guide-card">
      <div class="guide-card-title">&#128202; 2. RSI Regime Matrix</div>
      <div class="guide-card-text">
        <b>&lt; 20:</b> Reversal Expected | <b>20-40:</b> Bearish | <b>40-50:</b> Neutral | <b>50-60:</b> Bullish Regime | <b>60-80:</b> Super Bullish | <b>81-100:</b> Exhaust Regime.
      </div>
    </div>
    <div class="guide-card">
      <div class="guide-card-title">&#9878; 3. Mid Equilibrium Rule</div>
      <div class="guide-card-text">
        Price trading <b>Above Mid</b> is structurally in Bullish Regime. Price trading <b>Below Mid</b> is in Bearish Regime. Breakouts backed by <b>RVOL &gt; 1.2x</b> offer highest probability.
      </div>
    </div>
  </div>
</div>

<div class="stats">
  <div class="stat">Total Scanned: <b>{total_pairs}</b></div>
  <div class="stat s-bull">Bull Breakouts (&gt; High): <b>{bull_count}</b></div>
  <div class="stat s-bear">Bear Breakdowns (&lt; Low): <b>{bear_count}</b></div>
  <div class="stat s-inside">Inside Range: <b>{inside_count}</b></div>
</div>

<div class="legend">
  <div class="lg"><div class="dot dot-bull"></div> Bull Breakout = Price &gt; Range High</div>
  <div class="lg"><div class="dot dot-bear"></div> Bear Breakdown = Price &lt; Range Low</div>
  <div class="lg"><div class="dot dot-upper"></div> Inside Upper = Inside Range &amp; Above Mid</div>
  <div class="lg"><div class="dot dot-lower"></div> Inside Lower = Inside Range &amp; Below Mid</div>
</div>

<div class="controls">
  <label>Search Symbol:</label>
  <input type="text" id="symSearch" placeholder="e.g. BTC, SOL, ETH..." oninput="filterTable()">
  
  <label>Status Trigger:</label>
  <select id="statusFilter" onchange="filterTable()">
    <option value="All">All Triggers</option>
    <option value="BULL">Bull Breakouts Only</option>
    <option value="BEAR">Bear Breakdowns Only</option>
    <option value="INSIDE">Inside Range Only</option>
  </select>

  <label>Sort By:</label>
  <select id="sortSelect" onchange="applyCustomSort()">
    <option value="default">Default (Triggers &amp; Volume)</option>
    <option value="changeDesc">1D Change % (High to Low)</option>
    <option value="changeAsc">1D Change % (Low to High)</option>
    <option value="rvolDesc">Relative Volume (RVOL High to Low)</option>
    <option value="rsiDesc">RSI (High to Low)</option>
  </select>

  <button class="btn" onclick="resetFilters()">Reset Filters</button>
</div>

<div class="wrap">
  <table id="mainTable">
    <thead>
      <tr>
        <th onclick="sortTable(0)">Symbol</th>
        <th onclick="sortTable(1)" style="text-align:right;">Current Price</th>
        <th onclick="sortTable(2)" style="text-align:right;">1D Change %</th>
        <th onclick="sortTable(3)" style="text-align:right;">Range High</th>
        <th onclick="sortTable(4)" style="text-align:right;">Range Low</th>
        <th onclick="sortTable(5)" style="text-align:right;">Range Mid</th>
        <th onclick="sortTable(6)" style="text-align:center;">Mid Regime</th>
        <th onclick="sortTable(7)" style="text-align:center;">RSI (4H) Regime</th>
        <th onclick="sortTable(8)" style="text-align:right;">RVOL</th>
        <th onclick="sortTable(9)" style="text-align:center;">ORB Status</th>
      </tr>
    </thead>
    <tbody id="tableBody">
      {rows_html}
    </tbody>
  </table>
</div>

<script>
function toggleSection(contentId, arrowId) {{
  var content = document.getElementById(contentId);
  var arrow = document.getElementById(arrowId);
  if (content) content.classList.toggle("collapsed");
  if (arrow) arrow.classList.toggle("arrow-rotated");
}}

function filterTable() {{
  var symInput = document.getElementById("symSearch").value.toUpperCase().trim();
  var statusInput = document.getElementById("statusFilter").value;
  var rows = document.querySelectorAll("#tableBody tr.main-row");

  rows.forEach(function(row) {{
    var sym = row.getAttribute("data-sym") || "";
    var status = row.getAttribute("data-status") || "";

    var matchSym = !symInput || sym.indexOf(symInput) !== -1;
    var matchStatus = (statusInput === "All") || (status === statusInput);

    if (matchSym && matchStatus) {{
      row.style.display = "";
    }} else {{
      row.style.display = "none";
    }}
  }});
}}

function resetFilters() {{
  document.getElementById("symSearch").value = "";
  document.getElementById("statusFilter").value = "All";
  document.getElementById("sortSelect").value = "default";
  filterTable();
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
  // 1. Fetch from Binance Futures Tickers
  fetch("https://fapi.binance.com/fapi/v1/ticker/price")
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
    .catch(function(e) {{
      // Fallback to Spot if FAPI is restricted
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
        }}).catch(function(err) {{}});
    }});
}}

// Live WebSocket Price Ticker from Binance Futures
function setupLiveWebSocket() {{
  try {{
    var ws = new WebSocket("wss://fstream.binance.com/ws/!miniTicker@arr");
    ws.onmessage = function(event) {{
      var tickers = JSON.parse(event.data);
      if (!Array.isArray(tickers)) return;

      tickers.forEach(function(t) {{
        var fullSym = t.s;
        if (!fullSym.endsWith("USDT")) return;
        var cleanSym = fullSym.replace("USDT", "");
        var newPrice = parseFloat(t.c);
        applyLivePrice(cleanSym, newPrice);
      }});
    }};
    ws.onerror = function() {{ console.log("WS error"); }};
    ws.onclose = function() {{ setTimeout(setupLiveWebSocket, 5000); }};
  }} catch(e) {{
    console.error(e);
  }}
}}

// Run WebSocket + HTTP Poller every 3s (identical to AIO-XRO)
setupLiveWebSocket();
setInterval(updateLivePrices, 3000);
window.addEventListener("DOMContentLoaded", function() {{
  setTimeout(updateLivePrices, 500);
}});

var sortDirections = {{}};
function sortTable(colIndex) {{
  var table = document.getElementById("mainTable");
  var tbody = document.getElementById("tableBody");
  var rows = Array.from(tbody.querySelectorAll("tr.main-row"));
  
  var dir = sortDirections[colIndex] === "asc" ? "desc" : "asc";
  sortDirections[colIndex] = dir;

  rows.sort(function(a, b) {{
    var aCell = a.children[colIndex].textContent.trim();
    var bCell = b.children[colIndex].textContent.trim();

    var aNum = parseFloat(aCell.replace(/[^0-9.-]+/g, ""));
    var bNum = parseFloat(bCell.replace(/[^0-9.-]+/g, ""));

    if (!isNaN(aNum) && !isNaN(bNum)) {{
      return dir === "asc" ? aNum - bNum : bNum - aNum;
    }}
    return dir === "asc" ? aCell.localeCompare(bCell) : bCell.localeCompare(aCell);
  }});

  rows.forEach(function(row) {{ tbody.appendChild(row); }});
}}

function applyCustomSort() {{
  var mode = document.getElementById("sortSelect").value;
  if (mode === "changeDesc") sortTable(2);
  else if (mode === "changeAsc") sortTable(2);
  else if (mode === "rvolDesc") sortTable(8);
  else if (mode === "rsiDesc") sortTable(7);
}}
</script>
</body>
</html>
    """

    with open(filename, "w", encoding="utf-8") as f:
        f.write(html_template)
    return os.path.abspath(filename)

async def run_scan():
    start_time = time.time()
    
    connector = aiohttp.TCPConnector(limit=CONCURRENCY_LIMIT)
    async with aiohttp.ClientSession(connector=connector) as session:
        futures_pairs = await fetch_all_futures_pairs(session)
        total_count = len(futures_pairs)
        semaphore = asyncio.Semaphore(CONCURRENCY_LIMIT)

        console.print(f"[bold yellow]⚡ Scanning all {total_count} pairs concurrently (Workers: {CONCURRENCY_LIMIT})...[/bold yellow]\n")

        all_results = []
        progress_state = {'done': 0}

        tasks = [
            scan_single_pair(semaphore, session, p, progress_state, total_count, all_results) 
            for p in futures_pairs
        ]
        await asyncio.gather(*tasks)

        elapsed = time.time() - start_time
        print()
        console.print(f"\n[bold green]✓ Completed scan of {len(all_results)} pairs in {elapsed:.1f}s![/bold green]")

        valid_results = all_results

        # Sort: Breakouts first, then Breakdowns, then Inside by 24h volume
        valid_results.sort(
            key=lambda x: (
                0 if x['status_cat'] == "BULL" else (1 if x['status_cat'] == "BEAR" else 2),
                -x['volume_24h']
            )
        )

        # 1. Generate Latest Report
        latest_report_file = os.path.join(SCRIPT_DIR, "aio_orb_latest_report.html")
        generate_html_report(valid_results, latest_report_file)

        # 2. Archive to reports folder
        timestamp_str = datetime.now().strftime("%Y%m%d_%H%M%S")
        archive_report_file = os.path.join(REPORTS_DIR, f"aio_orb_report_{timestamp_str}.html")
        generate_html_report(valid_results, archive_report_file)

        # 3. Save CSV
        df_export = pd.DataFrame(valid_results)
        cols_to_drop = [c for c in ['status_tag', 'rsi_cls'] if c in df_export.columns]
        if cols_to_drop:
            df_export = df_export.drop(columns=cols_to_drop)
        csv_file = os.path.join(SCRIPT_DIR, "aio_orb_results.csv")
        df_export.to_csv(csv_file, index=False)

        console.print(f"\n[bold green]📊 Reports successfully created:[/bold green]")
        console.print(f"👉 [underline cyan]{latest_report_file}[/underline cyan]")
        console.print(f"👉 [underline cyan]{csv_file}[/underline cyan]")

        # 4. Auto-deploy to GitHub Pages (aio-orb.html)
        try:
            import sys as _sys
            _sys.path.insert(0, os.path.dirname(SCRIPT_DIR))
            from github_deploy import deploy_to_github
            console.print("[bold cyan]Deploying to GitHub Pages (aio-orb.html)...[/bold cyan]")
            deploy_to_github(latest_report_file, "aio-orb.html", "Auto-update AIO-ORB screener results")
        except Exception as _e:
            console.print(f"[yellow]⚠ GitHub deploy skipped: {_e}[/yellow]")

if __name__ == "__main__":
    if sys.platform == 'win32':
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    asyncio.run(run_scan())
