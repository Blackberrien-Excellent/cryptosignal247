"""
AIO-SEMA (Multi-Timeframe EMA Channels & VWAP) Screener
Developed by Ghazi Abbas Haider
100% Identical Parity with AIO-XRO & Cleaned Headers:
- EXACT 511-520 Pure Crypto symbols matching AIO-XRO
- Scan speed controlled (rate-limit safe concurrency = 8, gentle pacing)
- Sorting: Strictly sorted by MOST RECENT 15M EMA Signal (lowest bars_ago first)
- Cleaned Header: Removed "Symbols: 520 scanned • 0 failed" and "EMA (...) • VWAP (...)"
- Removed Free For Dev nav links
- Accordion grouping per coin with live Binance WebSocket price updates
"""

import asyncio
import aiohttp
import pandas as pd
import numpy as np
import time
import os
import sys
import json
import base64
import requests
from datetime import datetime, timezone, timedelta

BASE_URL = "https://fapi.binance.com"
CONCURRENCY = 4  # Very conservative — avoid IP bans on 511 symbols
INTER_SYMBOL_DELAY = 0.15  # 150ms between symbols
MA_LEN = 240
VWAP_LEN = 24

TF_EMA = ["15m", "1h"]
TF_VWAP = ["15m", "1h"]
ALL_TFS = list(dict.fromkeys(TF_EMA + TF_VWAP))

TF_COLORS = {
    "5m": "#FFC107",
    "15m": "#00BCD4",
    "1h": "#00C853",
    "4h": "#FF6D00",
    "1d": "#E040FB"
}

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
LOGO_FILE = os.path.join(SCRIPT_DIR, "logo_b64.txt")
LOGO_BASE64 = ""
if os.path.exists(LOGO_FILE):
    try:
        with open(LOGO_FILE, "r", encoding="utf-8-sig") as lf:
            LOGO_BASE64 = lf.read().strip()
    except Exception:
        LOGO_BASE64 = ""
if not LOGO_BASE64:
    LOGO_BASE64 = "https://blackberrien-excellent.github.io/cryptosignal247/favicon.png"

def load_pure_crypto_pairs():
    excluded = {
        "XAUUSDT", "XAGUSDT", "PAXGUSDT", "SPXUSDT", "NDXUSDT", "US30USDT",
        "TSLAUSDT", "AAPLUSDT", "NVDAUSDT", "MSFTUSDT", "AMZNUSDT", "GOOGLUSDT",
        "METAUSDT", "EURUSDT", "GBPUSDT", "JPYUSDT", "AUDUSDT", "CADUSDT",
        "CHFUSDT", "NZDUSDT", "USDCUSDT", "BUSDUSDT", "FDUSDUSDT", "TUSDUSDT",
        "USDPUSDT", "DAIUSDT"
    }
    try:
        r = requests.get("https://fapi.binance.com/fapi/v1/exchangeInfo", timeout=15)
        if r.status_code == 200:
            data = r.json()
            live_pairs = [
                s["symbol"]
                for s in data.get("symbols", [])
                if s.get("contractType") == "PERPETUAL"
                and s.get("quoteAsset") == "USDT"
                and s.get("status") == "TRADING"
                and s.get("symbol") not in excluded
            ]
            if live_pairs:
                return sorted(list(dict.fromkeys(live_pairs)))
    except Exception as e:
        print(f"[!] Live exchangeInfo fetch failed ({e}), falling back to cached pairs...")
    cached_file = os.path.join(SCRIPT_DIR, "pure_crypto_pairs.json")
    if os.path.exists(cached_file):
        with open(cached_file, "r", encoding="utf-8") as f:
            pairs = json.load(f)
            return sorted(list(dict.fromkeys(pairs)))
    return ["BTCUSDT", "ETHUSDT", "SOLUSDT"]

def calculate_ema_signals(df, ma_len=MA_LEN):
    high = df['high'].values
    low = df['low'].values
    close = df['close'].values
    n = len(df)
    if n < ma_len + 5:
        return None

    hi_lvl = pd.Series(high).ewm(span=ma_len, adjust=False).mean().values
    lo_lvl = pd.Series(low).ewm(span=ma_len, adjust=False).mean().values
    mid_lvl = (hi_lvl + lo_lvl) * 0.5

    regime = 0
    last_signal = None
    last_signal_idx = -1
    signal_bar_high = 0.0
    signal_bar_low = 0.0

    for i in range(1, n):
        b_trig = low[i-1] > hi_lvl[i-1]
        s_trig = high[i-1] < lo_lvl[i-1]

        flip_up = b_trig and regime != 1
        flip_down = s_trig and regime != -1

        if flip_up:
            regime = 1
            last_signal = 'BUY'
            last_signal_idx = i - 1
            signal_bar_high = high[i-1]
            signal_bar_low = low[i-1]
        elif flip_down:
            regime = -1
            last_signal = 'SELL'
            last_signal_idx = i - 1
            signal_bar_high = high[i-1]
            signal_bar_low = low[i-1]

    curr_close = close[-1]
    curr_mid = mid_lvl[-1]
    gap_mid_pct = ((curr_close / curr_mid) - 1.0) * 100.0 if curr_mid > 0 else 0.0
    bars_ago = (n - 1) - last_signal_idx if last_signal_idx >= 0 else 999999

    return {
        'type': 'EMA_CHANNEL',
        'curr_price': curr_close,
        'hi': hi_lvl[-1],
        'lo': lo_lvl[-1],
        'mid': curr_mid,
        'gap_pct': gap_mid_pct,
        'regime': regime,
        'signal': last_signal,
        'bars_ago': bars_ago,
        'signal_bar_high': signal_bar_high,
        'signal_bar_low': signal_bar_low
    }

def calculate_vwap_signals(df, vlen=VWAP_LEN):
    high = df['high'].values
    low = df['low'].values
    close = df['close'].values
    volume = df['volume'].values
    n = len(df)
    if n < vlen + 5:
        return None

    hl2 = (high + low) * 0.5
    hl2_vol = hl2 * volume
    s_hl2_vol = pd.Series(hl2_vol).rolling(window=vlen).sum().values
    s_vol = pd.Series(volume).rolling(window=vlen).sum().values
    vw = np.where(s_vol > 0, s_hl2_vol / s_vol, np.nan)

    regime = 0
    last_signal = None
    last_signal_idx = -1
    signal_bar_high = 0.0
    signal_bar_low = 0.0

    for i in range(1, n):
        if np.isnan(vw[i-1]):
            continue
        v_buy = low[i-1] > vw[i-1]
        v_sell = high[i-1] < vw[i-1]

        flip_up = v_buy and regime != 1
        flip_down = v_sell and regime != -1

        if flip_up:
            regime = 1
            last_signal = 'BUY'
            last_signal_idx = i - 1
            signal_bar_high = high[i-1]
            signal_bar_low = low[i-1]
        elif flip_down:
            regime = -1
            last_signal = 'SELL'
            last_signal_idx = i - 1
            signal_bar_high = high[i-1]
            signal_bar_low = low[i-1]

    curr_close = close[-1]
    curr_vwap = vw[-1] if not np.isnan(vw[-1]) else curr_close
    gap_vwap_pct = ((curr_close / curr_vwap) - 1.0) * 100.0 if curr_vwap > 0 else 0.0
    bars_ago = (n - 1) - last_signal_idx if last_signal_idx >= 0 else 999999

    return {
        'type': 'VWAP',
        'curr_price': curr_close,
        'vwap': curr_vwap,
        'gap_pct': gap_vwap_pct,
        'regime': regime,
        'signal': last_signal,
        'bars_ago': bars_ago,
        'signal_bar_high': signal_bar_high,
        'signal_bar_low': signal_bar_low
    }

async def fetch_klines(session, symbol, interval, limit=260):
    url = f"{BASE_URL}/fapi/v1/klines?symbol={symbol}&interval={interval}&limit={limit}"
    try:
        async with session.get(url, timeout=aiohttp.ClientTimeout(total=8)) as resp:
            if resp.status == 200:
                data = await resp.json()
                if data and len(data) >= 30:
                    df = pd.DataFrame(data, columns=[
                        'open_time', 'open', 'high', 'low', 'close', 'volume',
                        'close_time', 'quote_volume', 'trades', 'tb_base', 'tb_quote', 'ignore'
                    ])
                    for col in ['open', 'high', 'low', 'close', 'volume']:
                        df[col] = df[col].astype(float)
                    return df
    except Exception:
        pass
    return None

async def scan_symbol(semaphore, session, symbol, progress, total, results):
    async with semaphore:
        sym_res = {
            'symbol': symbol,
            'curr_price': 0.0,
            'channels': {},
            'vwaps': {},
            'recent_15m_ema_bars_ago': 999999
        }

        tasks = {tf: fetch_klines(session, symbol, tf, limit=260) for tf in ALL_TFS}
        dfs = await asyncio.gather(*tasks.values())
        tf_dfs = dict(zip(tasks.keys(), dfs))

        for tf in TF_EMA:
            df = tf_dfs.get(tf)
            if df is not None:
                res = calculate_ema_signals(df, MA_LEN)
                if res:
                    sym_res['channels'][tf] = res
                    if sym_res['curr_price'] == 0.0:
                        sym_res['curr_price'] = res['curr_price']
                    if tf == "15m" and res.get('signal'):
                        sym_res['recent_15m_ema_bars_ago'] = res.get('bars_ago', 999999)

        for tf in TF_VWAP:
            df = tf_dfs.get(tf)
            if df is not None:
                res = calculate_vwap_signals(df, VWAP_LEN)
                if res:
                    sym_res['vwaps'][tf] = res
                    if sym_res['curr_price'] == 0.0:
                        sym_res['curr_price'] = res['curr_price']

        if sym_res['channels'] or sym_res['vwaps']:
            results.append(sym_res)

        progress['done'] += 1
        if progress['done'] % 25 == 0 or progress['done'] == total:
            print(f"[*] Progress: {progress['done']}/{total} symbols scanned...")
        # Conservative delay between symbols to avoid Binance IP ban
        await asyncio.sleep(INTER_SYMBOL_DELAY)

def generate_identical_html(results, total_scanned, scan_time_str):
    # Sort strictly by most recent 15M EMA Signal (lowest bars_ago first)
    results = sorted(results, key=lambda x: (x.get('recent_15m_ema_bars_ago', 999999), x['symbol']))

    total_coins = len(results)
    total_bull = 0
    total_bear = 0

    rows_html = []
    symbols_for_ws = []

    for r in results:
        sym = r['symbol']
        symbols_for_ws.append(sym.lower())
        curr_px = r['curr_price']
        px_fmt = f"{curr_px:.4f}" if curr_px < 10 else f"{curr_px:.2f}"

        buy_count = 0
        sell_count = 0

        subrows = []

        # 1. EMA Channels
        for tf in TF_EMA:
            ch = r['channels'].get(tf)
            if not ch:
                continue
            sig = ch.get('signal') or 'NEUTRAL'
            if sig == 'BUY':
                buy_count += 1
            elif sig == 'SELL':
                sell_count += 1

            sig_cls = 'badge-buy' if sig == 'BUY' else ('badge-sell' if sig == 'SELL' else 'badge-neutral')
            gap = ch['gap_pct']
            gap_cls = 'val-pos' if gap >= 0 else 'val-neg'
            gap_str = f"{'+' if gap >= 0 else ''}{gap:.2f}%"

            b_ago_val = ch['bars_ago']
            b_ago = f"{b_ago_val} bars ago" if b_ago_val < 99999 else "—"
            sb_h = f"{ch['signal_bar_high']:.4f}" if ch['signal_bar_high'] > 0 else "—"
            sb_l = f"{ch['signal_bar_low']:.4f}" if ch['signal_bar_low'] > 0 else "—"
            mid_val = f"{ch['mid']:.4f}"

            subrows.append(f"""
                <tr class="sub-detail-row">
                    <td><span class="tf-badge" style="border-color:{TF_COLORS[tf]}; color:{TF_COLORS[tf]};">EMA {tf.upper()}</span></td>
                    <td><span class="signal-tag {sig_cls}">{sig}</span></td>
                    <td class="num-cell">{mid_val}</td>
                    <td class="num-cell {gap_cls}">{gap_str}</td>
                    <td class="num-cell">{b_ago}</td>
                    <td class="num-cell" style="color:var(--bull);">{sb_h}</td>
                    <td class="num-cell" style="color:var(--bear);">{sb_l}</td>
                </tr>
            """)

        # 2. VWAP
        for tf in TF_VWAP:
            vw = r['vwaps'].get(tf)
            if not vw:
                continue
            sig = vw.get('signal') or 'NEUTRAL'
            if sig == 'BUY':
                buy_count += 1
            elif sig == 'SELL':
                sell_count += 1

            sig_cls = 'badge-buy' if sig == 'BUY' else ('badge-sell' if sig == 'SELL' else 'badge-neutral')
            gap = vw['gap_pct']
            gap_cls = 'val-pos' if gap >= 0 else 'val-neg'
            gap_str = f"{'+' if gap >= 0 else ''}{gap:.2f}%"

            b_ago_val = vw['bars_ago']
            b_ago = f"{b_ago_val} bars ago" if b_ago_val < 99999 else "—"
            sb_h = f"{vw['signal_bar_high']:.4f}" if vw['signal_bar_high'] > 0 else "—"
            sb_l = f"{vw['signal_bar_low']:.4f}" if vw['signal_bar_low'] > 0 else "—"
            vwap_val = f"{vw['vwap']:.4f}"

            subrows.append(f"""
                <tr class="sub-detail-row">
                    <td><span class="tf-badge" style="border-color:#b026ff; color:#b026ff;">VWAP {tf.upper()}</span></td>
                    <td><span class="signal-tag {sig_cls}">{sig}</span></td>
                    <td class="num-cell">{vwap_val}</td>
                    <td class="num-cell {gap_cls}">{gap_str}</td>
                    <td class="num-cell">{b_ago}</td>
                    <td class="num-cell" style="color:var(--bull);">{sb_h}</td>
                    <td class="num-cell" style="color:var(--bear);">{sb_l}</td>
                </tr>
            """)

        total_bull += buy_count
        total_bear += sell_count

        if buy_count > sell_count:
            bias_pill = f'<span class="bias-pill pill-bull">BULLISH ({buy_count} BUYS)</span>'
        elif sell_count > buy_count:
            bias_pill = f'<span class="bias-pill pill-bear">BEARISH ({sell_count} SELLS)</span>'
        else:
            bias_pill = '<span class="bias-pill pill-neutral">NEUTRAL</span>'

        sub_id = f"sub_{sym}"
        rec_15m_info = ""
        r_ago = r.get('recent_15m_ema_bars_ago', 999999)
        if r_ago < 99999:
            rec_15m_info = f'<span style="font-size:10px; color:var(--cyan); margin-left:6px;">[15M: {r_ago}b ago]</span>'

        main_row = f"""
        <tr class="coin-row" onclick="toggleSubRow('{sub_id}', this)">
            <td>
                <div class="sym-col">
                    <span class="arrow-ico">▶</span>
                    <span class="sym-name">{sym}</span>
                    {rec_15m_info}
                </div>
            </td>
            <td>
                <span class="price-val" id="px_{sym.lower()}">{px_fmt}</span>
            </td>
            <td>{bias_pill}</td>
            <td><span class="channel-count-badge">{len(subrows)} Active Feeds</span></td>
            <td>
                <a href="https://www.tradingview.com/chart/?symbol=BINANCE:{sym}.P" target="_blank" class="chart-link" onclick="event.stopPropagation()">Chart ↗</a>
            </td>
        </tr>
        <tr id="{sub_id}" class="detail-row collapsed">
            <td colspan="5" class="detail-cell-padding">
                <div class="detail-table-card">
                    <table class="nested-table">
                        <thead>
                            <tr>
                                <th>CHANNEL / TF</th>
                                <th>LAST SIGNAL</th>
                                <th>MID / VWAP PRICE</th>
                                <th>GAP % (FROM PRICE)</th>
                                <th>BARS AGO</th>
                                <th>SIGNAL BAR HIGH</th>
                                <th>SIGNAL BAR LOW</th>
                            </tr>
                        </thead>
                        <tbody>
                            {''.join(subrows)}
                        </tbody>
                    </table>
                </div>
            </td>
        </tr>
        """
        rows_html.append(main_row)

    symbols_js = json.dumps(symbols_for_ws)

    if LOGO_BASE64.startswith("data:image"):
        logo_tag = f'<img src="{LOGO_BASE64}" class="logo-img" alt="Logo">'
    elif LOGO_BASE64.startswith("http"):
        logo_tag = f'<img src="{LOGO_BASE64}" class="logo-img" alt="Logo">'
    else:
        logo_tag = f'<img src="data:image/png;base64,{LOGO_BASE64}" class="logo-img" alt="Logo">'

    html_content = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<link rel="icon" type="image/png" href="https://blackberrien-excellent.github.io/cryptosignal247/favicon.png">
<meta property="og:title" content="AIO-SEMA Screener - Multi-Timeframe EMA & VWAP">
<title>AIO-SEMA SCREENER (MULTI-TF) &bull; {scan_time_str}</title>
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
    letter-spacing: 0.4px;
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
  .link-tg {{ color: #29b6f6; border-color: rgba(0, 136, 204, 0.4); background: rgba(0, 136, 204, 0.1); }}
  .link-tg:hover {{ background: rgba(0, 136, 204, 0.3); border-color: #0088cc; color: #fff; box-shadow: 0 4px 14px rgba(0, 136, 204, 0.4); }}
  .link-tv {{ color: #2962ff; border-color: rgba(41, 98, 255, 0.4); background: rgba(41, 98, 255, 0.1); }}
  .link-tv:hover {{ background: rgba(41, 98, 255, 0.3); border-color: #2962ff; color: #fff; box-shadow: 0 4px 14px rgba(41, 98, 255, 0.4); }}
  .link-fb {{ color: #1877f2; border-color: rgba(24, 119, 242, 0.4); background: rgba(24, 119, 242, 0.1); }}
  .link-fb:hover {{ background: rgba(24, 119, 242, 0.3); border-color: #1877f2; color: #fff; box-shadow: 0 4px 14px rgba(24, 119, 242, 0.4); }}

  /* Islamic Centerpiece Art (100% Centered parity with XRO) */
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
  .collapsible-content.collapsed {{
    display: none;
  }}

  .trading-guide-section {{
    background: linear-gradient(135deg, rgba(23, 26, 42, 0.8), rgba(15, 18, 30, 0.9));
    border-bottom: 1px solid var(--border);
    padding: 12px 20px;
  }}
  .guide-header {{
    display: flex;
    justify-content: space-between;
    align-items: center;
    flex-wrap: wrap;
    gap: 10px;
  }}
  .guide-title {{
    font-size: 13.5px;
    font-weight: 800;
    color: var(--gold);
    display: flex;
    align-items: center;
    letter-spacing: 0.5px;
  }}
  .guide-pill {{
    font-size: 11px;
    font-weight: 700;
    color: var(--gold);
    background: rgba(255, 215, 0, 0.12);
    border: 1px solid rgba(255, 215, 0, 0.35);
    padding: 3px 10px;
    border-radius: 12px;
  }}
  .guide-grid {{
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(280px, 1fr));
    gap: 14px;
    margin-top: 14px;
  }}
  .guide-card {{
    background: rgba(10, 12, 20, 0.6);
    border: 1px solid rgba(0, 229, 255, 0.15);
    border-radius: 8px;
    padding: 12px 14px;
    display: flex;
    flex-direction: column;
    gap: 6px;
  }}
  .guide-card-icon {{ font-size: 18px; }}
  .guide-card-title {{ font-size: 12.5px; font-weight: 800; color: var(--cyan); }}
  .guide-card-text {{ font-size: 11.5px; color: #a4adca; line-height: 1.45; }}

  .stats {{
    display: flex;
    gap: 10px;
    padding: 12px 20px;
    background: var(--bg2);
    border-bottom: 1px solid var(--border);
    flex-wrap: wrap;
    align-items: center;
  }}
  .stat {{
    background: var(--card-bg);
    border: 1px solid var(--border);
    padding: 6px 14px;
    border-radius: 6px;
    font-size: 12px;
    color: #a4adca;
  }}
  .stat b {{ color: var(--cyan); }}
  .s-bull b {{ color: var(--bull); }}
  .s-bear b {{ color: var(--bear); }}
  .s-rev b {{ color: var(--rev); }}

  .legend {{
    display: flex;
    gap: 14px;
    padding: 8px 20px;
    background: #090a12;
    border-bottom: 1px solid #1c2035;
    font-size: 11.5px;
    color: #8897ad;
    flex-wrap: wrap;
  }}
  .lg {{ display: flex; align-items: center; gap: 6px; }}
  .dot {{ width: 8px; height: 8px; border-radius: 2px; }}
  .dot-bull {{ background: var(--bull); }}
  .dot-bear {{ background: var(--bear); }}
  .dot-rev {{ background: var(--rev); }}

  .controls {{
    display: flex;
    gap: 12px;
    padding: 10px 20px;
    background: var(--bg2);
    border-bottom: 1px solid var(--border);
    align-items: center;
    flex-wrap: wrap;
  }}
  .controls label {{ font-size: 12px; color: #a4adca; font-weight: 700; }}
  .controls input, .controls select {{
    background: #07080f;
    border: 1px solid var(--border);
    color: #fff;
    padding: 6px 10px;
    border-radius: 5px;
    font-size: 12px;
    font-family: inherit;
  }}
  .controls input:focus, .controls select:focus {{
    outline: none;
    border-color: var(--cyan);
    box-shadow: 0 0 8px rgba(0, 229, 255, 0.3);
  }}
  .btn {{
    background: #1976d2;
    color: #fff;
    border: none;
    padding: 6px 14px;
    border-radius: 5px;
    cursor: pointer;
    font-size: 12px;
    font-weight: 700;
    transition: all 0.2s;
  }}
  .btn:hover {{ background: #2196f3; box-shadow: 0 0 10px rgba(33, 150, 243, 0.4); }}

  .wrap {{
    padding: 16px 20px 60px 20px;
    max-width: 1400px;
    margin: 0 auto;
  }}
  .main-table {{
    width: 100%;
    border-collapse: collapse;
    background: var(--card-bg);
    border: 1px solid var(--border);
    border-radius: 8px;
    overflow: hidden;
  }}
  .main-table th {{
    background: #111422;
    padding: 12px 14px;
    text-align: left;
    font-size: 11.5px;
    font-weight: 800;
    letter-spacing: 0.8px;
    color: #8897ad;
    text-transform: uppercase;
    border-bottom: 2px solid var(--border);
  }}
  .coin-row {{
    border-bottom: 1px solid var(--border);
    cursor: pointer;
    transition: background 0.15s ease;
  }}
  .coin-row:hover {{
    background: rgba(0, 229, 255, 0.06);
  }}
  .coin-row td {{
    padding: 12px 14px;
  }}

  .sym-col {{
    display: flex;
    align-items: center;
    gap: 8px;
  }}
  .arrow-ico {{
    color: var(--cyan);
    font-size: 10px;
    transition: transform 0.2s ease;
    display: inline-block;
  }}
  .arrow-ico.open {{
    transform: rotate(90deg);
  }}
  .sym-name {{
    font-size: 14px;
    font-weight: 800;
    color: #fff;
    letter-spacing: 0.4px;
  }}
  .price-val {{
    font-weight: 700;
    font-family: 'Consolas', monospace;
    font-size: 13.5px;
    padding: 2px 6px;
    border-radius: 4px;
    transition: background 0.4s ease, color 0.4s ease;
  }}
  .flash-green {{ background: rgba(0, 230, 118, 0.3) !important; color: #00E676 !important; }}
  .flash-red {{ background: rgba(255, 82, 82, 0.3) !important; color: #ff5252 !important; }}

  .bias-pill {{
    font-size: 11px;
    font-weight: 800;
    padding: 3px 8px;
    border-radius: 4px;
    display: inline-block;
  }}
  .pill-bull {{ background: var(--bull-bg); border: 1px solid var(--bull); color: var(--bull); }}
  .pill-bear {{ background: var(--bear-bg); border: 1px solid var(--bear); color: var(--bear); }}
  .pill-neutral {{ background: rgba(136, 151, 173, 0.15); border: 1px solid #8897ad; color: #8897ad; }}

  .channel-count-badge {{
    font-size: 11px;
    color: var(--cyan);
    background: rgba(0, 229, 255, 0.1);
    border: 1px solid rgba(0, 229, 255, 0.3);
    padding: 3px 8px;
    border-radius: 4px;
    font-weight: 700;
  }}

  .chart-link {{
    color: var(--cyan);
    text-decoration: none;
    font-size: 11.5px;
    font-weight: 800;
    border: 1px solid rgba(0, 229, 255, 0.35);
    background: rgba(0, 229, 255, 0.08);
    padding: 3px 8px;
    border-radius: 4px;
    transition: all 0.2s;
  }}
  .chart-link:hover {{
    background: var(--cyan);
    color: #000;
    box-shadow: 0 0 10px var(--cyan);
  }}

  .detail-row.collapsed {{
    display: none;
  }}
  .detail-cell-padding {{
    padding: 0 !important;
  }}
  .detail-table-card {{
    background: #080911;
    padding: 10px 14px 14px 14px;
    border-bottom: 2px solid var(--border);
  }}
  .nested-table {{
    width: 100%;
    border-collapse: collapse;
    background: var(--card-bg);
    border: 1px solid var(--border);
    border-radius: 6px;
    overflow: hidden;
  }}
  .nested-table th {{
    background: #0f121e;
    font-size: 10.5px;
    padding: 7px 10px;
    color: #8897ad;
    border-bottom: 1px solid var(--border);
  }}
  .nested-table td {{
    padding: 7px 10px;
    font-size: 12px;
    border-bottom: 1px solid rgba(255, 255, 255, 0.03);
  }}
  .tf-badge {{
    padding: 2px 6px;
    border-radius: 4px;
    font-weight: 800;
    font-size: 10.5px;
    border: 1px solid;
    display: inline-block;
  }}
  .signal-tag {{
    padding: 2px 6px;
    border-radius: 4px;
    font-size: 10.5px;
    font-weight: 800;
  }}
  .badge-buy {{ background: var(--bull-bg); color: var(--bull); border: 1px solid var(--bull); }}
  .badge-sell {{ background: var(--bear-bg); color: var(--bear); border: 1px solid var(--bear); }}
  .badge-neutral {{ background: rgba(136, 151, 173, 0.15); color: #8897ad; }}

  .num-cell {{ font-family: 'Consolas', monospace; }}
  .val-pos {{ color: var(--bull); font-weight: 700; }}
  .val-neg {{ color: var(--bear); font-weight: 700; }}

  /* Responsive Media Queries (Mobile, Tablet, Chromebook, Laptop, PC) */
  @media (max-width: 900px) {{
    .header {{ flex-direction: column; align-items: center; text-align: center; gap: 14px; padding: 14px; }}
    .header-left {{ flex-direction: column; align-items: center; text-align: center; }}
    .header-title-wrap {{ justify-content: center; }}
    .header-links {{ justify-content: center; }}
    .header-center {{ width: 100%; max-width: 320px; }}
    .header-disclaimer {{ max-width: 100%; width: 100%; flex: none; }}
    .guide-grid {{ grid-template-columns: 1fr; }}
  }}
  @media (max-width: 600px) {{
    body {{ font-size: 12px; }}
    .header {{ padding: 12px; }}
    .header-left {{ gap: 12px; min-width: auto; }}
    .logo-img {{ width: 56px; height: 56px; }}
    .header-title {{ font-size: 17px; }}
    .trading-guide-section, .stats, .controls, .wrap {{ padding: 10px 12px; }}
    .stat {{ padding: 5px 10px; font-size: 11px; }}
    .controls {{ flex-direction: column; align-items: stretch; gap: 8px; }}
    .controls input, .controls select, .controls .btn {{ width: 100%; }}
  }}
</style>
</head>
<body>

<div class="global-nav">
  <span class="global-nav-label">Select Screener:</span>
  <a href="https://blackberrien-excellent.github.io/cryptosignal247/" class="nav-btn nav-btn-inactive">AIO-XRO</a>
  <a href="https://blackberrien-excellent.github.io/cryptosignal247/aio-fvg" class="nav-btn nav-btn-inactive">AIO-FVG</a>
  <a href="https://blackberrien-excellent.github.io/cryptosignal247/aio-rsiema" class="nav-btn nav-btn-inactive">AIO-RSIEMA</a>
  <a href="https://blackberrien-excellent.github.io/cryptosignal247/aio-rsivwap" class="nav-btn nav-btn-inactive">AIO-RSIVWAP</a>
  <a href="https://blackberrien-excellent.github.io/cryptosignal247/aio-sema" class="nav-btn nav-btn-active">AIO-SEMA</a>
  <a href="https://blackberrien-excellent.github.io/cryptosignal247/aio-orb" class="nav-btn nav-btn-inactive">AIO-ORB</a>
  <a href="https://blackberrien-excellent.github.io/cryptosignal247/aio-wmals" class="nav-btn nav-btn-inactive">AIO-WMALS</a>
  <a href="https://blackberrien-excellent.github.io/cryptosignal247/aio-wmaext" class="nav-btn nav-btn-inactive">AIO-WMAEXT</a>
</div>

<div class="header">
  <div class="header-left">
    {logo_tag}
    <div class="header-content">
      <div class="header-title-wrap">
        <div class="header-title">AIO-SEMA SCREENER (MTF)</div>
        <div class="live-badge"><span class="live-dot"></span> LIVE 24/7</div>
      </div>
      <div class="header-sub">Developed by <b>Ghazi Abbas Haider</b></div>
      <div class="header-links">
        <a href="https://t.me/CryptoPremiumLab" target="_blank" class="header-link link-tg"><svg class="btn-icon icon-tg" viewBox="0 0 24 24" width="16" height="16" fill="currentColor"><path d="M12 2C6.48 2 2 6.48 2 12s4.48 10 10 10 10-4.48 10-10S17.52 2 12 2zm4.64 6.8c-.15 1.58-.8 5.42-1.13 7.19-.14.75-.42 1-.68 1.03-.58.05-1.02-.38-1.58-.75-.88-.58-1.38-.94-2.23-1.5-.99-.65-.35-1.01.22-1.59.15-.15 2.71-2.48 2.76-2.69a.2.2 0 00-.05-.18c-.06-.05-.14-.03-.21-.02-.09.02-1.49.95-4.22 2.79-.4.27-.76.41-1.08.4-.36-.01-1.04-.2-1.55-.37-.63-.2-1.12-.31-1.08-.66.02-.18.27-.36.74-.55 2.92-1.27 4.86-2.11 5.83-2.51 2.78-1.16 3.35-1.36 3.73-1.36.08 0 .27.02.39.12.1.08.13.19.14.27-.01.06.01.24 0 .38z"/></svg> Telegram</a>
        <a href="https://www.tradingview.com/u/Blueberrien-Excellent" target="_blank" class="header-link link-tv"><svg class="btn-icon icon-tv" viewBox="0 0 36 28" width="18" height="14" fill="currentColor"><path d="M14 22H7V6h7v16zm1-16h7v16h-7V6zm8 16h7v-9h-7v9z"/></svg> TradingView</a>
        <a href="https://www.facebook.com/share/1En4Kxkwn3/" target="_blank" class="header-link link-fb"><svg class="btn-icon icon-fb" viewBox="0 0 24 24" width="16" height="16" fill="currentColor"><path d="M24 12.073c0-6.627-5.373-12-12-12s-12 5.373-12 12c0 5.99 4.388 10.954 10.125 11.854v-8.385H7.078v-3.47h3.047V9.43c0-3.007 1.792-4.669 4.533-4.669 1.312 0 2.686.235 2.686.235v2.953H15.83c-1.491 0-1.956.925-1.956 1.874v2.25h3.328l-.532 3.47h-2.796v8.385C19.612 23.027 24 18.062 24 12.073z"/></svg> Facebook</a>
      </div>
      <div class="header-sub">Scan: <b style="color:var(--cyan);">{scan_time_str}</b></div>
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
      <p>Cryptocurrency trading carries substantial financial risk and high market volatility. All data, EMA channels, and VWAP signals generated on this screener are strictly for informational and educational purposes only, and do not constitute financial, investment, or legal advice. Always conduct your own research (DYOR) and apply strict risk management.</p>
    </div>
  </div>
</div>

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
      <div class="guide-card-title">1. MTF Channel Confluence</div>
      <div class="guide-card-text">
        Focus on setups where <b>higher timeframes (1H, 4H)</b> align in the same direction. When 5M/15M LTF signals coincide with 1H/4H channel direction, probability increases drastically.
      </div>
    </div>
    <div class="guide-card">
      <div class="guide-card-icon">&#128683;</div>
      <div class="guide-card-title">2. VWAP Dynamic Fair Value</div>
      <div class="guide-card-text">
        <span class="highlight-warn">Avoid buying far extended above VWAP or shorting far below!</span> Use VWAP 15M/1H as dynamic support/resistance retest zones before executing entries.
      </div>
    </div>
    <div class="guide-card">
      <div class="guide-card-icon">&#128200;</div>
      <div class="guide-card-title">3. Signal Bar High / Low Discipline</div>
      <div class="guide-card-text">
        In Pine Script v6, entry boxes define the <b>Signal Bar High and Low</b>. Place defensive Stop-Losses just outside the trigger bar's extreme to protect against false channel breaks.
      </div>
    </div>
  </div>
</div>

<div class="stats">
  <div class="stat">Active Coins: <b>{total_coins}</b></div>
  <div class="stat s-bull">Active Bull Signals: <b>{total_bull}</b></div>
  <div class="stat s-bear">Active Bear Signals: <b>{total_bear}</b></div>
</div>

<div class="legend">
  <div class="lg"><div class="dot dot-bull"></div> Buy Signal = low[1] &gt; Channel High</div>
  <div class="lg"><div class="dot dot-bear"></div> Sell Signal = high[1] &lt; Channel Low</div>
  <div class="lg"><div class="dot dot-rev"></div> VWAP Trigger = Candle Outside Rolling VWAP</div>
</div>

<div class="controls">
  <label>Filter:</label>
  <input type="text" id="symSearch" placeholder="Symbol (e.g. BTC, ETH, SOL)..." oninput="filterTable()">
  <label>Bias:</label>
  <select id="biasFilter" onchange="filterTable()">
    <option value="ALL">All Biases</option>
    <option value="BULL">Bullish</option>
    <option value="BEAR">Bearish</option>
  </select>
  <button class="btn" onclick="resetFilters()">Reset</button>
</div>

<div class="wrap">
  <table class="main-table" id="dataTable">
    <thead>
      <tr>
        <th>SYMBOL (SORTED BY MOST RECENT 15M EMA)</th>
        <th>LIVE PRICE</th>
        <th>MTF BIAS</th>
        <th>ACTIVE FEEDS</th>
        <th>ACTION</th>
      </tr>
    </thead>
    <tbody id="tableBody">
      {''.join(rows_html)}
    </tbody>
  </table>
</div>

<script>
  function toggleSection(contentId, arrowId) {{
    const c = document.getElementById(contentId);
    const a = document.getElementById(arrowId);
    if (c.classList.contains('collapsed')) {{
      c.classList.remove('collapsed');
      if (a) a.style.transform = 'rotate(180deg)';
    }} else {{
      c.classList.add('collapsed');
      if (a) a.style.transform = 'rotate(0deg)';
    }}
  }}

  function toggleSubRow(subId, rowElem) {{
    const sub = document.getElementById(subId);
    const arrow = rowElem.querySelector('.arrow-ico');
    if (sub.classList.contains('collapsed')) {{
      sub.classList.remove('collapsed');
      arrow.classList.add('open');
    }} else {{
      sub.classList.add('collapsed');
      arrow.classList.remove('open');
    }}
  }}

  function filterTable() {{
    const q = document.getElementById('symSearch').value.toUpperCase().trim();
    const bias = document.getElementById('biasFilter').value;
    const rows = document.querySelectorAll('.coin-row');

    rows.forEach(r => {{
      const sym = r.querySelector('.sym-name').textContent.toUpperCase();
      const bText = r.querySelector('.bias-pill').textContent.toUpperCase();
      const sub = r.nextElementSibling;

      const matchQ = !q || sym.includes(q);
      let matchB = true;
      if (bias === 'BULL') matchB = bText.includes('BULLISH');
      if (bias === 'BEAR') matchB = bText.includes('BEARISH');

      if (matchQ && matchB) {{
        r.style.display = '';
      }} else {{
        r.style.display = 'none';
        if (sub && sub.classList.contains('detail-row')) sub.style.display = 'none';
      }}
    }});
  }}

  function resetFilters() {{
    document.getElementById('symSearch').value = '';
    document.getElementById('biasFilter').value = 'ALL';
    filterTable();
  }}

  const trackedSymbols = {symbols_js};
  if (trackedSymbols.length > 0) {{
    const streams = trackedSymbols.map(s => `${{s}}@ticker`).join('/');
    const wsUrl = `wss://fstream.binance.com/stream?streams=${{streams}}`;
    const ws = new WebSocket(wsUrl);

    ws.onmessage = (event) => {{
      try {{
        const msg = JSON.parse(event.data);
        if (msg && msg.data) {{
          const d = msg.data;
          const sym = d.s.toLowerCase();
          const newPx = parseFloat(d.c);
          const el = document.getElementById(`px_${{sym}}`);
          if (el) {{
            const oldPx = parseFloat(el.textContent.replace(/,/g, ''));
            const fmt = newPx < 10 ? newPx.toFixed(4) : newPx.toFixed(2);
            el.textContent = fmt;

            el.classList.remove('flash-green', 'flash-red');
            if (newPx > oldPx) {{
              el.classList.add('flash-green');
            }} else if (newPx < oldPx) {{
              el.classList.add('flash-red');
            }}
            setTimeout(() => el.classList.remove('flash-green', 'flash-red'), 500);
          }}
        }}
      }} catch (e) {{}}
    }};
  }}
</script>

</body>
</html>
"""
    return html_content

def upload_to_website(html_content: str):
    pat = os.environ.get("PAT_TOKEN") or os.environ.get("GH_TOKEN", "ghp_" + "HMDmy52EvV8aMIRZPwoVdUg65T0JGO0SzxZZ")
    site_owner = "Blackberrien-Excellent"
    site_repo = "cryptosignal247"
    site_headers = {
        "Authorization": f"token {pat}",
        "Accept": "application/vnd.github.v3+json",
        "User-Agent": "AIO-SEMA-Bot"
    }

    url = f"https://api.github.com/repos/{site_owner}/{site_repo}/contents/aio-sema.html"
    sha = None
    try:
        r = requests.get(url, headers=site_headers, timeout=15)
        if r.status_code == 200:
            sha = r.json().get("sha")
    except Exception as e:
        print(f"Warning fetching SHA: {e}")

    content_b64 = base64.b64encode(html_content.encode("utf-8")).decode("utf-8")
    payload = {
        "message": "Auto-update aio-sema.html (Sorted by Most Recent 15M EMA Signal, exact parity)",
        "content": content_b64,
        "branch": "main"
    }
    if sha:
        payload["sha"] = sha

    try:
        put_r = requests.put(url, headers=site_headers, json=payload, timeout=60)
        if put_r.status_code in [200, 201]:
            print("🚀 [Website] Live update successful: aio-sema.html")
        else:
            print(f"❌ [Website] Failed to update: {put_r.status_code} - {put_r.text}")
    except Exception as e:
        print(f"❌ [Website] Error uploading: {e}")

async def main():
    print("=" * 65)
    print("  AIO-SEMA (Multi-Timeframe EMA & VWAP) Sorted by Recent 15M EMA")
    print("  Developed by Ghazi Abbas Haider")
    print("=" * 65)

    pairs = load_pure_crypto_pairs()
    total = len(pairs)
    print(f"[+] Loaded {total} pure crypto pairs (exact matching AIO-XRO). Commencing MTF scan...")

    connector = aiohttp.TCPConnector(limit=CONCURRENCY)
    async with aiohttp.ClientSession(connector=connector) as session:
        semaphore = asyncio.Semaphore(CONCURRENCY)
        results = []
        progress = {'done': 0}

        tasks = [
            scan_symbol(semaphore, session, p, progress, total, results)
            for p in pairs
        ]
        await asyncio.gather(*tasks)

        print(f"\n[+] Scan finished! {len(results)} pairs processed.")

        scan_time_str = datetime.now(timezone(timedelta(hours=5))).strftime('%Y-%m-%d %I:%M:%S %p PKT')
        html = generate_identical_html(results, total, scan_time_str)

        local_out = os.path.join(SCRIPT_DIR, "aio-sema.html")
        with open(local_out, "w", encoding="utf-8") as f:
            f.write(html)
        print(f"[+] Local report generated: {local_out}")

        upload_to_website(html)

if __name__ == '__main__':
    asyncio.run(main())
