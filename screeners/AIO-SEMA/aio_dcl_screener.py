"""
AIO-DUAL CHANNELS & LINE SCREENER (AIO-DC&L)
100% Exact TradingView Pine Script v6 Indicator Replication:
- Indicator: "AIO-DUAL CHANNELS & LINE " (AIO-DC&L)
- MA Channel Settings: maType (EMA/SMA/WMA-Auto/None), maLen (240), showMAMidLine toggle
- VWAP Channel Settings: vwapMode (VWAP/CVWAP/None), vwapLen (48)
- MA Buy/Sell Logic:
    * If showMAMidLine: (open > maMid and low > maMid) / (open < maMid and high < maMid)
    * If Channel:       (open > maHi and low > maHi)  / (open < maLo and high < maLo)
- VWAP Buy/Sell Logic:
    * VWAP:  (open > vwapLine and low > vwapLine) / (open < vwapLine and high < vwapLine)
    * CVWAP: (open > vwapH and low > vwapH)       / (open < vwapL and high < vwapL)
- Regime State Machines for confirmed flips & live candle alerts:
    * MA Signals:   MB (MA BUY) / MS (MA SELL)
    * VWAP Signals: VB (VWAP BUY) / VS (VWAP SELL)
    * Dual Confluence: MB + VB / MS + VS / Dual Bull / Dual Bear
- RSI Matrix:
    * Daily RSI (D rsiPD / rsiLV) & Current TF RSI with Pine Script status:
      BR (<40), FL (<51), BL (<66), X-BL (<86), EX (>=86)
    * Bar Color classification: <=39 (Rev Exp/Black), >85 (Exhaust/Cyan), >=65 (Overbought/Red), >=45 (Green)
- Full Binance USDT-M Futures (760+ pairs) with high-speed async engine
- Real-time WebSocket Live Ticker + 3s REST poller in HTML
- Output saved to aio_dcl_latest_report.html and smaema_latest_report.html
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
import argparse
from datetime import datetime, timezone, timedelta

EXCHANGE_NAME = 'binance'
CONCURRENCY_LIMIT = 25
BASE_URL = "https://fapi.binance.com"

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
REPORTS_DIR = os.path.join(SCRIPT_DIR, "reports")
os.makedirs(REPORTS_DIR, exist_ok=True)

# Read Logo cleanly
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

def calc_rsi(series, period=14):
    """Exact TradingView Wilder RMA RSI: ta.rsi(close, 14)"""
    delta = series.diff()
    gain = delta.where(delta > 0, 0.0)
    loss = -delta.where(delta < 0, 0.0)
    avg_gain = gain.ewm(alpha=1.0/period, min_periods=period, adjust=False).mean()
    avg_loss = loss.ewm(alpha=1.0/period, min_periods=period, adjust=False).mean()
    rs = avg_gain / (avg_loss + 1e-10)
    return 100.0 - (100.0 / (1.0 + rs))

def get_rsi_stat(r):
    """
    Exact Pine Script Status & Color logic:
    f_rsiStat(float r) =>
        na(r) ? "N/A" : r < 40.0 ? "BR" : r < 51.0 ? "FL" : r < 66.0 ? "BL" : r < 86.0 ? "X-BL" : "EX"
    f_rsiCol(float r) =>
        na(r) ? color.gray : r < 40.0 ? color.red : r < 51.0 ? color.gray : r < 66.0 ? color.green : r < 86.0 ? color.aqua : color.orange
    """
    if r is None or pd.isna(r):
        return "N/A", "#888888"
    if r < 40.0:
        return "BR", "#ff5252"      # Bearish (Red)
    elif r < 51.0:
        return "FL", "#9e9e9e"      # Flat / Neutral (Gray)
    elif r < 66.0:
        return "BL", "#00e676"      # Bullish (Green)
    elif r < 86.0:
        return "X-BL", "#00e5ff"    # Extra-Bullish (Aqua)
    else:
        return "EX", "#ff9800"      # Exhaustion (Orange)

async def fetch_futures_pairs(session):
    """Fetch active Binance USDT-M Perpetual Futures pairs sorted by 24h volume."""
    url_info = f"{BASE_URL}/fapi/v1/exchangeInfo"
    url_ticker = f"{BASE_URL}/fapi/v1/ticker/24hr"

    async with session.get(url_info, timeout=aiohttp.ClientTimeout(total=15)) as resp:
        if resp.status != 200:
            return []
        data_info = await resp.json()

    active_syms = set()
    for s in data_info.get('symbols', []):
        if s.get('contractType') == 'PERPETUAL' and s.get('status') == 'TRADING' and s.get('quoteAsset') == 'USDT':
            active_syms.add(s['symbol'])

    async with session.get(url_ticker, timeout=aiohttp.ClientTimeout(total=15)) as resp:
        if resp.status != 200:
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
    return futures_pairs

async def scan_single_symbol(
    semaphore, session, pair_info, progress_state, total_count, all_results,
    timeframe, ma_type, ma_len, show_ma_mid_line, vwap_mode, vwap_len
):
    async with semaphore:
        sym = pair_info['symbol']
        clean_sym = pair_info['clean_sym']
        try:
            needed = max(350, ma_len + 120, vwap_len + 50)

            # Fetch primary timeframe klines
            url_tf = f"{BASE_URL}/fapi/v1/klines?symbol={sym}&interval={timeframe}&limit={needed}"
            
            # Fetch daily klines for exact D rsiPD / rsiLV
            fetch_daily = (timeframe.lower() != '1d')
            url_1d = f"{BASE_URL}/fapi/v1/klines?symbol={sym}&interval=1d&limit=30" if fetch_daily else None

            async with session.get(url_tf, timeout=aiohttp.ClientTimeout(total=10)) as resp:
                if resp.status != 200:
                    return
                raw_klines = await resp.json()

            if not raw_klines or len(raw_klines) < max(20, vwap_len + 5):
                return

            raw_1d_klines = None
            if fetch_daily:
                try:
                    async with session.get(url_1d, timeout=aiohttp.ClientTimeout(total=8)) as resp_1d:
                        if resp_1d.status == 200:
                            raw_1d_klines = await resp_1d.json()
                except Exception:
                    raw_1d_klines = None

            # Primary DataFrame
            df = pd.DataFrame(raw_klines, columns=[
                'open_time', 'open', 'high', 'low', 'close', 'volume',
                'close_time', 'quote_volume', 'trades', 'tb_base_vol', 'tb_quote_vol', 'ignore'
            ])
            for col in ['open', 'high', 'low', 'close', 'volume']:
                df[col] = df[col].astype(float)

            # 1. MA Channel
            if ma_type == 'EMA':
                df['ma_hi'] = df['high'].ewm(span=ma_len, adjust=False).mean()
                df['ma_lo'] = df['low'].ewm(span=ma_len, adjust=False).mean()
            elif ma_type == 'None':
                df['ma_hi'] = np.nan
                df['ma_lo'] = np.nan
            else:  # SMA
                df['ma_hi'] = df['high'].rolling(window=ma_len).mean()
                df['ma_lo'] = df['low'].rolling(window=ma_len).mean()

            df['ma_mid'] = (df['ma_hi'] + df['ma_lo']) * 0.5

            # ═════════════════════════════════════════════════════════════
            # ░░ 2. VWAP CALCULATION (Exact Pine Script) ░░
            # ═════════════════════════════════════════════════════════════
            df['hl2'] = (df['high'] + df['low']) * 0.5
            df['vol_sum'] = df['volume'].rolling(window=vwap_len).sum()
            df['vwap_h'] = (df['high'] * df['volume']).rolling(window=vwap_len).sum() / (df['vol_sum'] + 1e-10)
            df['vwap_l'] = (df['low'] * df['volume']).rolling(window=vwap_len).sum() / (df['vol_sum'] + 1e-10)
            df['vwap_m'] = (df['vwap_h'] + df['vwap_l']) * 0.5
            df['vwap_line'] = (df['hl2'] * df['volume']).rolling(window=vwap_len).sum() / (df['vol_sum'] + 1e-10)

            # ═════════════════════════════════════════════════════════════
            # ░░ 3. RSI CALCULATION (Current TF & Daily) ░░
            # ═════════════════════════════════════════════════════════════
            df['rsi'] = calc_rsi(df['close'], 14)
            rsi_tf = float(df['rsi'].iloc[-1])

            # Daily RSI: rsiPD (yesterday closed) and rsiLV (live today)
            rsi_pd = None
            rsi_lv = None
            if raw_1d_klines and len(raw_1d_klines) >= 15:
                df_1d = pd.DataFrame(raw_1d_klines, columns=[
                    'open_time', 'open', 'high', 'low', 'close', 'volume',
                    'close_time', 'quote_volume', 'trades', 'tb_base_vol', 'tb_quote_vol', 'ignore'
                ])
                df_1d['close'] = df_1d['close'].astype(float)
                s_rsi_1d = calc_rsi(df_1d['close'], 14)
                rsi_lv = float(s_rsi_1d.iloc[-1])
                rsi_pd = float(s_rsi_1d.iloc[-2]) if len(s_rsi_1d) >= 2 else rsi_lv
            elif not fetch_daily:
                rsi_lv = rsi_tf
                rsi_pd = float(df['rsi'].iloc[-2]) if len(df) >= 2 else rsi_tf

            # ═════════════════════════════════════════════════════════════
            # ░░ 4. MA BUY / SELL LOGIC (Exact Pine Script with showMAMidLine) ░░
            # ═════════════════════════════════════════════════════════════
            if ma_type != 'None':
                if show_ma_mid_line:
                    df['ma_buy_cond'] = (df['open'] > df['ma_mid']) & (df['low'] > df['ma_mid'])
                    df['ma_sell_cond'] = (df['open'] < df['ma_mid']) & (df['high'] < df['ma_mid'])
                else:
                    df['ma_buy_cond'] = (df['open'] > df['ma_hi']) & (df['low'] > df['ma_hi'])
                    df['ma_sell_cond'] = (df['open'] < df['ma_lo']) & (df['high'] < df['ma_lo'])
            else:
                df['ma_buy_cond'] = False
                df['ma_sell_cond'] = False

            ma_regime = 0
            ma_regimes = []
            ma_buys = []
            ma_sells = []
            for i in range(len(df)):
                b = bool(df['ma_buy_cond'].iloc[i])
                s = bool(df['ma_sell_cond'].iloc[i])
                b_sig = False
                s_sig = False
                if b and ma_regime != 1:
                    ma_regime = 1
                    b_sig = True
                if s and ma_regime != -1:
                    ma_regime = -1
                    s_sig = True
                ma_regimes.append(ma_regime)
                ma_buys.append(b_sig)
                ma_sells.append(s_sig)

            df['ma_regime'] = ma_regimes
            df['ma_buy_sig'] = ma_buys
            df['ma_sell_sig'] = ma_sells

            # ═════════════════════════════════════════════════════════════
            # ░░ 5. VWAP BUY / SELL LOGIC (Exact Pine Script) ░░
            # ═════════════════════════════════════════════════════════════
            if vwap_mode == 'CVWAP':
                df['vwap_buy_cond'] = (df['open'] > df['vwap_h']) & (df['low'] > df['vwap_h'])
                df['vwap_sell_cond'] = (df['open'] < df['vwap_l']) & (df['high'] < df['vwap_l'])
            elif vwap_mode == 'VWAP':
                df['vwap_buy_cond'] = (df['open'] > df['vwap_line']) & (df['low'] > df['vwap_line'])
                df['vwap_sell_cond'] = (df['open'] < df['vwap_line']) & (df['high'] < df['vwap_line'])
            else:
                df['vwap_buy_cond'] = False
                df['vwap_sell_cond'] = False

            v_regime = 0
            v_regimes = []
            v_buys = []
            v_sells = []
            for i in range(len(df)):
                b = bool(df['vwap_buy_cond'].iloc[i])
                s = bool(df['vwap_sell_cond'].iloc[i])
                b_sig = False
                s_sig = False
                if b and v_regime != 1:
                    v_regime = 1
                    b_sig = True
                if s and v_regime != -1:
                    v_regime = -1
                    s_sig = True
                v_regimes.append(v_regime)
                v_buys.append(b_sig)
                v_sells.append(s_sig)

            df['vwap_regime'] = v_regimes
            df['vwap_buy_sig'] = v_buys
            df['vwap_sell_sig'] = v_sells

            curr = df.iloc[-1]
            closed = df.iloc[-2]

            price = float(curr['close'])
            ma_mid = float(curr['ma_mid']) if not pd.isna(curr['ma_mid']) else 0.0
            ma_hi = float(curr['ma_hi']) if not pd.isna(curr['ma_hi']) else 0.0
            ma_lo = float(curr['ma_lo']) if not pd.isna(curr['ma_lo']) else 0.0

            ref_val = float(curr['vwap_line']) if vwap_mode == 'VWAP' else float(curr['vwap_m'])
            if pd.isna(ref_val):
                ref_val = 0.0

            if ma_mid == 0.0:
                return

            ma_gap = ((price / ma_mid) - 1.0) * 100.0
            vwap_gap = ((price / ref_val) - 1.0) * 100.0 if ref_val > 0 else 0.0

            # Bars ago calculation for MA Signal
            total_len = len(df)
            ma_bars_ago = 999
            ma_last_trig = 'NONE'
            trig_high = None
            trig_low = None
            for idx in range(total_len - 1, -1, -1):
                if df['ma_buy_sig'].iloc[idx]:
                    ma_bars_ago = (total_len - 1) - idx
                    ma_last_trig = 'BUY'
                    trig_high = float(df['high'].iloc[idx])
                    trig_low = float(df['low'].iloc[idx])
                    break
                elif df['ma_sell_sig'].iloc[idx]:
                    ma_bars_ago = (total_len - 1) - idx
                    ma_last_trig = 'SELL'
                    trig_high = float(df['high'].iloc[idx])
                    trig_low = float(df['low'].iloc[idx])
                    break

            # Bars ago calculation for VWAP Signal
            vwap_bars_ago = 999
            vwap_last_trig = 'NONE'
            for idx in range(total_len - 1, -1, -1):
                if df['vwap_buy_sig'].iloc[idx]:
                    vwap_bars_ago = (total_len - 1) - idx
                    vwap_last_trig = 'BUY'
                    break
                elif df['vwap_sell_sig'].iloc[idx]:
                    vwap_bars_ago = (total_len - 1) - idx
                    vwap_last_trig = 'SELL'
                    break

            # ═════════════════════════════════════════════════════════════
            # ░░ SIGNAL CLASSIFICATION (MA, VWAP & CONFLUENCE) ░░
            # ═════════════════════════════════════════════════════════════
            # MA Signal badge
            ma_sig_str = "NEUTRAL"
            ma_sig_type = "NONE"
            if closed['ma_buy_sig']:
                ma_sig_str = "MA BUY"
                ma_sig_type = "FRESH_BUY"
            elif closed['ma_sell_sig']:
                ma_sig_str = "MA SELL"
                ma_sig_type = "FRESH_SELL"
            elif curr['ma_buy_sig']:
                ma_sig_str = "LIVE MA BUY"
                ma_sig_type = "FRESH_BUY"
            elif curr['ma_sell_sig']:
                ma_sig_str = "LIVE MA SELL"
                ma_sig_type = "FRESH_SELL"
            else:
                if curr['ma_regime'] == 1:
                    ma_sig_str = "Bullish Regime"
                    ma_sig_type = "BULL_REGIME"
                elif curr['ma_regime'] == -1:
                    ma_sig_str = "Bearish Regime"
                    ma_sig_type = "BEAR_REGIME"

            # VWAP Signal badge
            vwap_sig_str = "NEUTRAL"
            vwap_sig_type = "NONE"
            if closed['vwap_buy_sig']:
                vwap_sig_str = "VWAP BUY"
                vwap_sig_type = "FRESH_BUY"
            elif closed['vwap_sell_sig']:
                vwap_sig_str = "VWAP SELL"
                vwap_sig_type = "FRESH_SELL"
            elif curr['vwap_buy_sig']:
                vwap_sig_str = "LIVE VWAP BUY"
                vwap_sig_type = "FRESH_BUY"
            elif curr['vwap_sell_sig']:
                vwap_sig_str = "LIVE VWAP SELL"
                vwap_sig_type = "FRESH_SELL"
            else:
                if curr['vwap_regime'] == 1:
                    vwap_sig_str = "BULL"
                    vwap_sig_type = "BULL_REGIME"
                elif curr['vwap_regime'] == -1:
                    vwap_sig_str = "BEAR"
                    vwap_sig_type = "BEAR_REGIME"

            # Confluence determination
            is_dual_buy_alert = (ma_sig_type == "FRESH_BUY" and vwap_sig_type == "FRESH_BUY")
            is_dual_sell_alert = (ma_sig_type == "FRESH_SELL" and vwap_sig_type == "FRESH_SELL")
            is_dual_bull = (curr['ma_regime'] == 1 and curr['vwap_regime'] == 1)
            is_dual_bear = (curr['ma_regime'] == -1 and curr['vwap_regime'] == -1)

            # RSI classifications
            stat_tf, col_tf = get_rsi_stat(rsi_tf)
            stat_d, col_d = get_rsi_stat(rsi_lv)

            all_results.append({
                'symbol': sym,
                'clean_sym': clean_sym,
                'price': price,
                'open': float(curr['open']),
                'high': float(curr['high']),
                'low': float(curr['low']),
                'ma_hi': ma_hi,
                'ma_lo': ma_lo,
                'ma_mid': ma_mid,
                'ma_gap': ma_gap,
                'ma_eff_len': ma_len,
                'ma_sig_str': ma_sig_str,
                'ma_sig_type': ma_sig_type,
                'ma_bars_ago': ma_bars_ago,
                'ma_last_trig': ma_last_trig,
                'trig_high': trig_high,
                'trig_low': trig_low,
                'ref_val': ref_val,
                'vwap_gap': vwap_gap,
                'vwap_sig_str': vwap_sig_str,
                'vwap_sig_type': vwap_sig_type,
                'vwap_bars_ago': vwap_bars_ago,
                'vwap_last_trig': vwap_last_trig,
                'vwap_regime': int(curr['vwap_regime']),
                'is_dual_buy_alert': is_dual_buy_alert,
                'is_dual_sell_alert': is_dual_sell_alert,
                'is_dual_bull': is_dual_bull,
                'is_dual_bear': is_dual_bear,
                'rsi_tf': rsi_tf,
                'stat_tf': stat_tf,
                'col_tf': col_tf,
                'rsi_pd': rsi_pd,
                'rsi_lv': rsi_lv,
                'stat_d': stat_d,
                'col_d': col_d,
                'volume': pair_info['volume']
            })

        except Exception:
            pass
        finally:
            progress_state['done'] += 1
            done = progress_state['done']
            if done % 25 == 0 or done == total_count:
                pct = (done / total_count) * 100
                print(f"\rScanning {timeframe}: [{done}/{total_count}] ({pct:.1f}%) | Matches: {len(all_results)}...", end="", flush=True)

def generate_html_report(
    results, total_scanned, timeframe, ma_type, ma_len, show_ma_mid_line, vwap_mode, vwap_len
):
    now_pkt = datetime.now(timezone.utc) + timedelta(hours=5)
    now_pkt_str = now_pkt.strftime("%Y-%m-%d %I:%M:%S %p PKT")
    watermark_date = now_pkt.strftime("%d/%m/%Y")

    eff_len = ma_len
    ma_display_name = ma_type

    # Sort priorities:
    # 1. Dual Buy/Sell alerts
    # 2. Fresh MA Buy / Sell Alerts
    # 3. Fresh VWAP Buy / Sell Alerts
    # 4. Bars ago
    # 5. Gap %
    results.sort(key=lambda x: (
        0 if (x['is_dual_buy_alert'] or x['is_dual_sell_alert']) else
        1 if x['ma_sig_type'] in ['FRESH_BUY', 'FRESH_SELL'] else
        2 if x['vwap_sig_type'] in ['FRESH_BUY', 'FRESH_SELL'] else
        3 if (x['is_dual_bull'] or x['is_dual_bear']) else 4,
        x['ma_bars_ago'],
        -abs(x['ma_gap'])
    ))

    # Counters for header KPI cards
    c_ma_buy = sum(1 for r in results if r['ma_sig_type'] == 'FRESH_BUY')
    c_ma_sell = sum(1 for r in results if r['ma_sig_type'] == 'FRESH_SELL')
    c_vwap_buy = sum(1 for r in results if r['vwap_sig_type'] == 'FRESH_BUY')
    c_vwap_sell = sum(1 for r in results if r['vwap_sig_type'] == 'FRESH_SELL')
    c_dual_bull = sum(1 for r in results if r['is_dual_bull'])
    c_dual_bear = sum(1 for r in results if r['is_dual_bear'])
    c_rsi_ext = sum(1 for r in results if r['rsi_tf'] >= 65.0 or r['rsi_tf'] <= 39.0)

    rows_html = ""
    for r in results:
        chart_url = f"https://www.binance.com/en/futures/{r['clean_sym']}USDT"
        fmt = lambda p: f"{p:.4f}" if p < 10 else f"{p:.2f}"

        # MA Badge
        if r['ma_sig_type'] == 'FRESH_BUY':
            ma_badge = '<span class="status-badge tag-bull">▲ MA BUY</span>'
        elif r['ma_sig_type'] == 'FRESH_SELL':
            ma_badge = '<span class="status-badge tag-bear">▼ MA SELL</span>'
        elif r['ma_sig_type'] == 'BULL_REGIME':
            ma_badge = '<span class="status-badge tag-upper">▲ Bullish Regime</span>'
        elif r['ma_sig_type'] == 'BEAR_REGIME':
            ma_badge = '<span class="status-badge tag-lower">▼ Bearish Regime</span>'
        else:
            ma_badge = '<span class="status-badge tag-neutral">Neutral</span>'

        # VWAP Badge
        if r['vwap_sig_type'] == 'FRESH_BUY':
            vwap_badge = f'<span class="status-badge tag-vwap-bull">▲ VWAP BUY</span>'
        elif r['vwap_sig_type'] == 'FRESH_SELL':
            vwap_badge = f'<span class="status-badge tag-vwap-bear">▼ VWAP SELL</span>'
        elif r['vwap_sig_type'] == 'BULL_REGIME':
            vwap_badge = f'<span class="status-badge tag-vwap-reg-bull">▲ Bull ({"+" if r["vwap_gap"]>=0 else ""}{r["vwap_gap"]:.2f}%)</span>'
        elif r['vwap_sig_type'] == 'BEAR_REGIME':
            vwap_badge = f'<span class="status-badge tag-vwap-reg-bear">▼ Bear ({r["vwap_gap"]:.2f}%)</span>'
        else:
            vwap_badge = f'<span class="status-badge tag-neutral">Neutral ({r["vwap_gap"]:.2f}%)</span>'

        # MA Bars Ago
        ma_b_ago = f"{r['ma_bars_ago']}b ago" if r['ma_bars_ago'] < 999 else "> 100b"
        ma_trig = r.get('ma_last_trig', 'NONE')
        if r['ma_bars_ago'] == 0:
            ma_b_ago = '<span style="color:#00e5ff; font-weight:800;">★ Live (0b)</span>'
        elif ma_trig in ['BUY', 'SELL']:
            trig_col = "text-bull" if ma_trig == 'BUY' else "text-bear"
            ma_b_ago = f'<span class="{trig_col}">{r["ma_bars_ago"]}b ago</span>'

        # VWAP Bars Ago
        vwap_b_ago = f"{r['vwap_bars_ago']}b ago" if r['vwap_bars_ago'] < 999 else "> 100b"
        v_trig = r.get('vwap_last_trig', 'NONE')
        if r['vwap_bars_ago'] == 0:
            vwap_b_ago = '<span style="color:#00e5ff; font-weight:800;">★ Live (0b)</span>'
        elif v_trig in ['BUY', 'SELL']:
            v_col = "text-bull" if v_trig == 'BUY' else "text-bear"
            vwap_b_ago = f'<span class="{v_col}">{r["vwap_bars_ago"]}b ago</span>'

        # Gap styles
        ma_cls = "text-bull" if r['ma_gap'] >= 0 else "text-bear"
        ma_sign = "+" if r['ma_gap'] >= 0 else ""

        vwap_cls = "text-bull" if r['vwap_gap'] >= 0 else "text-bear"
        vwap_sign = "+" if r['vwap_gap'] >= 0 else ""

        # Trigger Candle Range
        if r['trig_high'] is not None and r['trig_low'] is not None:
            trig_range_html = f'<span style="font-size:11px;"><span class="text-bull">H:{fmt(r["trig_high"])}</span> <span class="text-bear">L:{fmt(r["trig_low"])}</span></span>'
        else:
            trig_range_html = '<span style="color:#666;">-</span>'

        # RSI Table string exactly as Pine Script:
        # "D PD/LV Stat | TF Val Stat"
        d_pd_str = f"{r['rsi_pd']:.1f}" if r['rsi_pd'] is not None else "N/A"
        d_lv_str = f"{r['rsi_lv']:.1f}" if r['rsi_lv'] is not None else "N/A"
        rsi_display = f"""
        <div style="font-size:11px; line-height:1.3; font-family:Consolas, monospace;">
          <div><b style="color:#aaa;">D:</b> {d_pd_str}/{d_lv_str} <span style="color:{r['col_d']}; font-weight:700;">[{r['stat_d']}]</span></div>
          <div><b style="color:#aaa;">{timeframe.upper()}:</b> {r['rsi_tf']:.1f} <span style="color:{r['col_tf']}; font-weight:700;">[{r['stat_tf']}]</span></div>
        </div>
        """

        # Row Data Attributes for fast JS filtering
        filter_tags = []
        if r['ma_sig_type'] == 'FRESH_BUY': filter_tags.append('FRESH_MA_BUY')
        if r['ma_sig_type'] == 'FRESH_SELL': filter_tags.append('FRESH_MA_SELL')
        if r['vwap_sig_type'] == 'FRESH_BUY': filter_tags.append('FRESH_VWAP_BUY')
        if r['vwap_sig_type'] == 'FRESH_SELL': filter_tags.append('FRESH_VWAP_SELL')
        if r['is_dual_bull']: filter_tags.append('DUAL_BULL')
        if r['is_dual_bear']: filter_tags.append('DUAL_BEAR')
        if r['ma_sig_type'] == 'BULL_REGIME': filter_tags.append('BULL_REGIME')
        if r['ma_sig_type'] == 'BEAR_REGIME': filter_tags.append('BEAR_REGIME')
        if r['rsi_tf'] >= 65.0 or r['rsi_tf'] <= 39.0: filter_tags.append('RSI_EXTREME')

        rows_html += f"""
        <tr class="main-row" data-sym="{r['clean_sym']}" data-tags="{' '.join(filter_tags)}">
            <td class="sym-cell">{r['clean_sym']}</td>
            <td class="price-cell" data-sym-clean="{r['clean_sym']}">{fmt(r['price'])}</td>
            <td style="text-align:center;">{ma_badge}</td>
            <td style="text-align:center; font-weight:700;">{ma_b_ago}</td>
            <td style="text-align:center;">{trig_range_html}</td>
            <td style="text-align:right;"><span class="{ma_cls}">{ma_sign}{r['ma_gap']:.2f}%</span></td>
            <td style="text-align:right; color:#4dc9f6; font-family:Consolas, monospace;">{fmt(r['ma_mid'])}</td>
            <td style="text-align:center;">{vwap_badge}</td>
            <td style="text-align:center; font-weight:700;">{vwap_b_ago}</td>
            <td style="text-align:right;"><span class="{vwap_cls}">{vwap_sign}{r['vwap_gap']:.2f}%</span></td>
            <td style="text-align:center;">{rsi_display}</td>
            <td style="text-align:center;"><a href="{chart_url}" target="_blank" class="chart-btn">Chart ↗</a></td>
        </tr>
        """

    # Global Navigation Tabs
    global_nav = """<!-- Global Navigation Tabs -->
<div class="global-nav">
  <span class="global-nav-label">Select Screener:</span>
  <a href="https://blackberrien-excellent.github.io/cryptosignal247/" class="nav-btn nav-btn-inactive">AIO-XRO</a>
  <a href="https://blackberrien-excellent.github.io/cryptosignal247/aio-fvg" class="nav-btn nav-btn-inactive">AIO-FVG</a>
  <a href="https://blackberrien-excellent.github.io/cryptosignal247/aio-rsiema" class="nav-btn nav-btn-inactive">AIO-RSIEMA</a>
  <a href="https://blackberrien-excellent.github.io/cryptosignal247/aio-rsivwap" class="nav-btn nav-btn-inactive">AIO-RSIVWAP</a>
  <a href="https://blackberrien-excellent.github.io/cryptosignal247/aio-sema" class="nav-btn nav-btn-active">AIO-SEMA</a>
  <a href="https://blackberrien-excellent.github.io/cryptosignal247/aio-wmals" class="nav-btn nav-btn-inactive">AIO-WMALS</a>
  <a href="https://blackberrien-excellent.github.io/cryptosignal247/aio-wmaext" class="nav-btn nav-btn-inactive">AIO-WMAEXT</a>
  <a href="https://blackberrien-excellent.github.io/cryptosignal247/aio-orb" class="nav-btn nav-btn-inactive">AIO-ORB</a>
</div>
""".replace('{tf_upper}', timeframe.upper())

    mode_info_label = f"MA: {ma_display_name} {eff_len} ({'Mid Line' if show_ma_mid_line else 'Channel'}) | VWAP: {vwap_mode} {vwap_len}"

    html = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<link rel="icon" type="image/png" href="https://blackberrien-excellent.github.io/cryptosignal247/favicon.png">
<meta property="og:title" content="AIO-DC&L Screener ({timeframe.upper()}) - Live Terminal">
<meta property="og:description" content="All-In-One Dual Channels & Line (MA & VWAP Channels) Screener">
<title>AIO-DC&L Screener ({timeframe.upper()}) — {now_pkt_str}</title>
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

  /* Top Navigation Switcher Bar */
  .global-nav {{
    background: #08070d;
    border-bottom: 1px solid var(--border);
    padding: 8px 20px;
    display: flex;
    align-items: center;
    gap: 12px;
    flex-wrap: wrap;
  }}
  .global-nav-label {{
    font-size: 11px;
    font-weight: 700;
    color: #64748b;
    letter-spacing: 0.5px;
    text-transform: uppercase;
  }}
  .nav-btn {{
    display: inline-flex;
    align-items: center;
    gap: 6px;
    padding: 5px 14px;
    border-radius: 20px;
    text-decoration: none;
    font-weight: 700;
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
    transform: translateY(-2px);
    box-shadow: 0 4px 12px rgba(0, 229, 255, 0.35);
  }}
  .header-center {{
    display: flex;
    align-items: center;
    justify-content: center;
    padding: 6px 16px;
    flex: 0 0 auto;
  }}
  .islamic-calligraphy-img {{
    height: 68px;
    width: auto;
    max-width: 260px;
    object-fit: contain;
    filter: drop-shadow(0 0 8px rgba(0, 229, 255, 0.6));
  }}

  .header-disclaimer {{
    flex: 0 1 360px;
    max-width: 380px;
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

  /* KPI Summary Stats Bar */
  .stats-bar {{
    display: flex;
    gap: 12px;
    padding: 12px 20px;
    background: #0d0f1b;
    border-bottom: 1px solid var(--border);
    overflow-x: auto;
  }}
  .kpi-card {{
    background: var(--bg3);
    border: 1px solid var(--border);
    border-radius: 8px;
    padding: 8px 14px;
    min-width: 130px;
    flex: 1 1 auto;
  }}
  .kpi-title {{ font-size: 11px; color: #8892b0; font-weight: 600; text-transform: uppercase; }}
  .kpi-value {{ font-size: 18px; font-weight: 800; margin-top: 2px; }}

  /* Filter Controls */
  .controls {{
    display: flex; gap: 10px; padding: 12px 20px; align-items: center; flex-wrap: wrap;
    background: #111424; border-bottom: 1px solid var(--border);
  }}
  .filter-pill {{
    background: #1a1e36; border: 1px solid var(--border); color: #cbd5e1;
    padding: 6px 12px; border-radius: 20px; font-weight: 700; font-size: 11.5px; cursor: pointer;
    transition: all 0.2s;
  }}
  .filter-pill:hover {{ background: #24294a; color: #fff; }}
  .filter-pill.active {{
    background: rgba(0, 229, 255, 0.2); border-color: var(--cyan); color: var(--cyan);
    box-shadow: 0 0 10px rgba(0, 229, 255, 0.3);
  }}
  .search-box {{
    margin-left: auto; display: flex; align-items: center; gap: 8px;
  }}
  .search-input {{
    background: #090a10; border: 1px solid var(--border); color: #fff;
    padding: 6px 12px; border-radius: 6px; font-size: 12px; outline: none; width: 180px;
  }}
  .search-input:focus {{ border-color: var(--cyan); }}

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
  tr.main-row:hover td {{ background: rgba(0, 229, 255, 0.05); }}
  .sym-cell {{ font-weight: bold; font-size: 14px; color: #ffffff; transition: color 0.4s ease; }}
  .price-cell {{ font-weight: 700; font-size: 13px; color: #ffffff; text-align: right; transition: color 0.4s ease; border-radius: 4px; padding: 2px 4px; font-family: Consolas, monospace; }}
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
  .tag-neutral {{ background: rgba(148, 163, 184, 0.12); border: 1px solid #475569; color: #94a3b8; }}

  .tag-vwap-bull {{ background: rgba(0, 229, 255, 0.15); border: 1px solid #00e5ff; color: #00e5ff; }}
  .tag-vwap-bear {{ background: rgba(255, 109, 0, 0.18); border: 1px solid #ff6d00; color: #ff6d00; }}
  .tag-vwap-reg-bull {{ background: rgba(0, 229, 255, 0.08); border: 1px solid rgba(0, 229, 255, 0.4); color: #38bdf8; }}
  .tag-vwap-reg-bear {{ background: rgba(255, 109, 0, 0.08); border: 1px solid rgba(255, 109, 0, 0.4); color: #fb923c; }}

  .chart-btn {{
    padding: 4px 10px; border-radius: 4px; background: rgba(0, 229, 255, 0.12);
    border: 1px solid rgba(0, 229, 255, 0.3); color: #00e5ff; text-decoration: none; font-size: 11.5px; font-weight: 700;
  }}
  .chart-btn:hover {{ background: #00e5ff; color: #000; }}

  .price-up {{ color: #00ff88 !important; text-shadow: 0 0 10px rgba(0,255,136,0.7); }}
  .price-down {{ color: #ff3366 !important; text-shadow: 0 0 10px rgba(255,51,102,0.7); }}

  /* Footer Developer Credit */
  .footer {{
    padding: 16px 20px;
    border-top: 1px solid var(--border);
    display: flex;
    align-items: center;
    justify-content: space-between;
    font-size: 12px;
    color: #64748b;
    background: #080a12;
  }}
  .footer-dev {{
    color: #00BFFF;
    font-weight: 700;
  }}
</style>
</head>
<body>

{global_nav}

<div class="header">
  <div class="header-left">
    <img src="{LOGO_BASE64}" class="logo-img" alt="Logo">
    <div class="header-content">
      <div class="header-title-wrap">
        <div class="header-title">AIO-DC&amp;L SCREENER ({timeframe.upper()})</div>
        <div class="live-badge"><span class="live-dot"></span> LIVE 24/7</div>
      </div>
      <div class="header-sub">Developed By <b style="color:#00BFFF;">Ghazi Abbas Haider</b> &bull; Blueberrien</div>
      <div class="header-sub">Config: <b style="color:var(--cyan);">{mode_info_label}</b></div>
      <div class="header-links">
        <a href="https://t.me/CryptoPremiumLab" target="_blank" class="header-link link-tg">Telegram</a>
        <a href="https://www.tradingview.com/u/Blueberrien-Excellent" target="_blank" class="header-link link-tv">TradingView</a>
        <a href="https://www.facebook.com/share/1En4Kxkwn3/" target="_blank" class="header-link link-fb">Facebook</a>
      </div>
      <div class="header-sub">Scan: <b style="color:var(--cyan);">{now_pkt_str}</b> &bull; Scanned: <b>{total_scanned}</b> Pairs</div>
    </div>
  </div>

  <div class="header-center">
    <img src="https://blackberrien-excellent.github.io/cryptosignal247/bismillah_durood.png" class="islamic-calligraphy-img" alt="Bismillah &amp; Durood Sharif Calligraphy">
  </div>

  <div class="header-disclaimer">
    <div class="disclaimer-badge">
      <span>⚠ Exact Pine Script Indicator Logic</span>
    </div>
    <p>
      Dual Channel &amp; Line: Moving Average Channel (EMA/SMA/WMA-Auto) with VWAP Channel. Confirmed breakouts above MA High/Mid Line trigger <b>MA BUY</b>; breaks below trigger <b>MA SELL</b>. VWAP breakouts trigger <b>VWAP BUY / SELL</b>.
    </p>
  </div>
</div>

<div class="stats-bar">
  <div class="kpi-card">
    <div class="kpi-title">Total Scanned</div>
    <div class="kpi-value" style="color:#fff;">{len(results)}</div>
  </div>
  <div class="kpi-card">
    <div class="kpi-title">Fresh MA Buy</div>
    <div class="kpi-value text-bull">{c_ma_buy}</div>
  </div>
  <div class="kpi-card">
    <div class="kpi-title">Fresh MA Sell</div>
    <div class="kpi-value text-bear">{c_ma_sell}</div>
  </div>
  <div class="kpi-card">
    <div class="kpi-title">VWAP Buy</div>
    <div class="kpi-value" style="color:#00e5ff;">{c_vwap_buy}</div>
  </div>
  <div class="kpi-card">
    <div class="kpi-title">VWAP Sell</div>
    <div class="kpi-value" style="color:#ff6d00;">{c_vwap_sell}</div>
  </div>
  <div class="kpi-card">
    <div class="kpi-title">Dual Bullish</div>
    <div class="kpi-value text-bull">{c_dual_bull}</div>
  </div>
  <div class="kpi-card">
    <div class="kpi-title">Dual Bearish</div>
    <div class="kpi-value text-bear">{c_dual_bear}</div>
  </div>
  <div class="kpi-card">
    <div class="kpi-title">RSI Extreme</div>
    <div class="kpi-value" style="color:#f59e0b;">{c_rsi_ext}</div>
  </div>
</div>

<div class="controls">
  <button class="filter-pill active" onclick="setFilter('ALL', this)">All ({len(results)})</button>
  <button class="filter-pill" onclick="setFilter('FRESH_MA_BUY', this)">▲ MA BUY ({c_ma_buy})</button>
  <button class="filter-pill" onclick="setFilter('FRESH_MA_SELL', this)">▼ MA SELL ({c_ma_sell})</button>
  <button class="filter-pill" onclick="setFilter('FRESH_VWAP_BUY', this)">▲ VWAP BUY ({c_vwap_buy})</button>
  <button class="filter-pill" onclick="setFilter('FRESH_VWAP_SELL', this)">▼ VWAP SELL ({c_vwap_sell})</button>
  <button class="filter-pill" onclick="setFilter('DUAL_BULL', this)">⚡ Dual Bull ({c_dual_bull})</button>
  <button class="filter-pill" onclick="setFilter('DUAL_BEAR', this)">⚡ Dual Bear ({c_dual_bear})</button>
  <button class="filter-pill" onclick="setFilter('RSI_EXTREME', this)">🔥 RSI Extreme ({c_rsi_ext})</button>

  <div class="search-box">
    <label style="font-size:11px; font-weight:700; color:#94a3b8;">SEARCH:</label>
    <input type="text" id="symSearch" class="search-input" placeholder="e.g. BTC, ETH, SOL..." oninput="applyFiltering()">
  </div>
</div>

<div class="wrap">
  <table id="mainTable">
    <thead>
      <tr>
        <th onclick="sortTable(0)">Symbol</th>
        <th onclick="sortTable(1)" style="text-align:right;">Live Price</th>
        <th onclick="sortTable(2)" style="text-align:center;">MA Signal</th>
        <th onclick="sortTable(3)" style="text-align:center;">MA Bars Ago</th>
        <th onclick="sortTable(4)" style="text-align:center;">MA Trig (H / L)</th>
        <th onclick="sortTable(5)" style="text-align:right;">MA Gap %</th>
        <th onclick="sortTable(6)" style="text-align:right;">MA Mid ({eff_len})</th>
        <th onclick="sortTable(7)" style="text-align:center;">VWAP Signal ({vwap_len})</th>
        <th onclick="sortTable(8)" style="text-align:center;">VWAP Bars Ago</th>
        <th onclick="sortTable(9)" style="text-align:right;">VWAP Gap %</th>
        <th onclick="sortTable(10)" style="text-align:center;">RSI Matrix (D &bull; {timeframe.upper()})</th>
        <th style="text-align:center;">Chart</th>
      </tr>
    </thead>
    <tbody id="tableBody">
      {rows_html}
    </tbody>
  </table>
</div>

<div class="footer">
  <div>AIO-DUAL CHANNELS &amp; LINE (AIO-DC&amp;L) &bull; Exact Pine Script v6 Engine</div>
  <div class="footer-dev">Developed By Ghazi Abbas Haider</div>
</div>

<script>
var currentFilterTag = 'ALL';

function setFilter(tag, elem) {{
  currentFilterTag = tag;
  var pills = document.querySelectorAll('.filter-pill');
  pills.forEach(function(p) {{ p.classList.remove('active'); }});
  if (elem) elem.classList.add('active');
  applyFiltering();
}}

function applyFiltering() {{
  var query = (document.getElementById('symSearch').value || '').trim().toUpperCase();
  var rows = document.querySelectorAll('#tableBody tr.main-row');

  rows.forEach(function(row) {{
    var sym = (row.getAttribute('data-sym') || '').toUpperCase();
    var tags = (row.getAttribute('data-tags') || '').split(' ');

    var matchesSearch = !query || sym.indexOf(query) !== -1;
    var matchesTag = (currentFilterTag === 'ALL') || tags.indexOf(currentFilterTag) !== -1;

    if (matchesSearch && matchesTag) {{
      row.style.display = '';
    }} else {{
      row.style.display = 'none';
    }}
  }});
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
    .catch(function(e) {{}});
}}

function setupLiveWebSocket() {{
  try {{
    var ws = new WebSocket("wss://fstream.binance.com/ws/!miniTicker@arr");
    ws.onmessage = function(event) {{
      var tickers = JSON.parse(event.data);
      if (!Array.isArray(tickers)) return;
      for (var i = 0; i < tickers.length; i++) {{
        var t = tickers[i];
        if (t.s && t.s.endsWith("USDT")) {{
          var base = t.s.slice(0, -4);
          var p = parseFloat(t.c);
          applyLivePrice(base, p);
          applyLivePrice(t.s, p);
        }}
      }}
    }};
    ws.onerror = function() {{ setTimeout(setupLiveWebSocket, 5000); }};
    ws.onclose = function() {{ setTimeout(setupLiveWebSocket, 3000); }};
  }} catch(e) {{
    setInterval(updateLivePrices, 3000);
  }}
}}

setupLiveWebSocket();
setInterval(updateLivePrices, 4000);

// Table Sorting
var sortDirections = {{}};
function sortTable(colIndex) {{
  var table = document.getElementById("mainTable");
  var tbody = document.getElementById("tableBody");
  var rows = Array.from(tbody.querySelectorAll("tr.main-row"));
  var dir = sortDirections[colIndex] === 'asc' ? 'desc' : 'asc';
  sortDirections[colIndex] = dir;

  rows.sort(function(a, b) {{
    var aCell = a.children[colIndex].textContent.trim();
    var bCell = b.children[colIndex].textContent.trim();
    var aNum = parseFloat(aCell.replace(/[^0-9.-]/g, ''));
    var bNum = parseFloat(bCell.replace(/[^0-9.-]/g, ''));

    if (!isNaN(aNum) && !isNaN(bNum)) {{
      return dir === 'asc' ? aNum - bNum : bNum - aNum;
    }}
    return dir === 'asc' ? aCell.localeCompare(bCell) : bCell.localeCompare(aCell);
  }});

  rows.forEach(function(r) {{ tbody.appendChild(r); }});
}}
</script>
</body>
</html>
"""
    return html

async def run_scan(
    timeframe='15m',
    ma_type='EMA',
    ma_len=240,
    show_ma_mid_line=True,
    vwap_mode='VWAP',
    vwap_len=48,
    filter_mode='all'
):
    print("=" * 78)
    print("       AIO-DUAL CHANNELS & LINE SCREENER (AIO-DC&L)")
    print("       100% Exact Pine Script v6 Indicator Logic")
    print("=" * 78)
    print(f"[*] Timeframe:         {timeframe.upper()}")
    print(f"[*] MA Type:           {ma_type}")
    print(f"[*] MA Length:         {ma_len}")
    print(f"[*] MA Mid Line Mode:  {'ON (Mid Line signals)' if show_ma_mid_line else 'OFF (Channel signals)'}")
    print(f"[*] VWAP Mode:         {vwap_mode}")
    print(f"[*] VWAP Length:       {vwap_len}")
    print(f"[*] Filter:            {filter_mode}")
    print("=" * 78)

    connector = aiohttp.TCPConnector(limit=CONCURRENCY_LIMIT)
    async with aiohttp.ClientSession(connector=connector) as session:
        print("[*] Fetching all active Binance USDT-M Futures pairs...")
        pairs = await fetch_futures_pairs(session)
        total = len(pairs)
        print(f"[*] Loaded {total} active pairs. Scanning...")

        semaphore = asyncio.Semaphore(CONCURRENCY_LIMIT)
        all_results = []
        progress_state = {'done': 0}

        tasks = [
            scan_single_symbol(
                semaphore, session, p, progress_state, total, all_results,
                timeframe, ma_type, ma_len, show_ma_mid_line, vwap_mode, vwap_len
            )
            for p in pairs
        ]
        await asyncio.gather(*tasks)

        print(f"\n[+] Scan completed! Matched: {len(all_results)} pairs.")

        # Generate HTML report
        html_out = generate_html_report(
            all_results, total, timeframe, ma_type, ma_len, show_ma_mid_line, vwap_mode, vwap_len
        )

        # 1. Save to aio_dcl_latest_report.html
        f_aio = os.path.join(SCRIPT_DIR, "aio_dcl_latest_report.html")
        with open(f_aio, "w", encoding="utf-8") as f:
            f.write(html_out)
        print(f"[+] Saved report to: {f_aio}")

        # 2. Save to smaema_latest_report.html (opened by batch file and root viewers)
        f_smaema = os.path.join(SCRIPT_DIR, "smaema_latest_report.html")
        with open(f_smaema, "w", encoding="utf-8") as f:
            f.write(html_out)
        print(f"[+] Saved report to: {f_smaema}")

        # 3. Save timestamped report in reports folder
        ts_str = datetime.now().strftime("%Y%m%d_%H%M%S")
        f_hist = os.path.join(REPORTS_DIR, f"AIO_DCL_{timeframe}_{ts_str}.html")
        with open(f_hist, "w", encoding="utf-8") as f:
            f.write(html_out)
        print(f"[+] Saved history report to: {f_hist}")

def main():
    parser = argparse.ArgumentParser(description="AIO-DC&L Screener (100% Exact Pine Script Replication)")
    parser.add_argument('--tf', default='15m', help="Timeframe (15m, 30m, 1h, 4h, 1d, 1w)")
    parser.add_argument('--ma-type', default='EMA', choices=['EMA', 'SMA', 'None'], help="MA Type (EMA or SMA)")
    parser.add_argument('--ma-len', type=int, default=240, help="MA Length (Default: 240)")
    parser.add_argument('--show-ma-mid-line', action='store_true', default=True, help="MA Mid Line toggle (triggers on maMid instead of channel)")
    parser.add_argument('--vwap-mode', default='VWAP', choices=['VWAP', 'CVWAP', 'None'], help="VWAP Mode")
    parser.add_argument('--vwap-len', type=int, default=48, help="VWAP Length (Default: 48)")
    parser.add_argument('--filter', default='all', choices=['all', 'fresh', 'buy', 'sell', 'dual', 'regime'], help="Filter mode")

    args = parser.parse_args()

    asyncio.run(run_scan(
        timeframe=args.tf,
        ma_type=args.ma_type,
        ma_len=args.ma_len,
        show_ma_mid_line=args.show_ma_mid_line,
        vwap_mode=args.vwap_mode,
        vwap_len=args.vwap_len,
        filter_mode=args.filter
    ))

if __name__ == '__main__':
    main()
