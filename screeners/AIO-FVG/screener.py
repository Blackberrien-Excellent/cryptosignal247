#!/usr/bin/env python3
"""
fvg_screener.py  —  AIO FVG ENGINE & MULTI-TIMEFRAME (MTF) SCREENER v2.0
- Interactive Startup CLI Menu (Timeframe, Lookback, Scope, MTF mode)
- Pure Crypto USDT-M Futures Scanner (Filters out TradFi, Stocks, Commodities, Indices)
- Single Timeframe & Multi-Timeframe (MTF: 1D + 1H + 15M) Confluence Detection
- Live Animated Terminal UI with Rich Live Matrix
- Comprehensive Interactive Dark Mode HTML Report with Tabs & Confluence Filter
"""

import math
import os
import sys
import time
import webbrowser
from datetime import datetime, timezone
from pathlib import Path

try:
    import ccxt
    import numpy as np
    from rich.console import Console
    from rich.progress import (
        Progress, SpinnerColumn, BarColumn,
        TextColumn, MofNCompleteColumn,
        TaskProgressColumn, TimeRemainingColumn,
    )
    from rich.panel import Panel
    from rich.table import Table
    from rich.align import Align
    from rich.prompt import Prompt, Confirm
    from rich.text import Text
    from rich.live import Live
    from rich import box as rbox
except ImportError as e:
    print(f"\n[ERROR] Missing dependency: {e}")
    print("Run  install.bat  first, then try again.\n")
    sys.exit(1)

console = Console()

# ══════════════════════════════════════════════════════════════
#  DEFAULTS & CONSTANTS
# ══════════════════════════════════════════════════════════════
EXCLUDED_SYMBOLS = {
    "NFLX/USDT:USDT", "SNDK/USDT:USDT", "BAC/USDT:USDT", "CEG/USDT:USDT",
    "IBKR/USDT:USDT", "MDT/USDT:USDT", "EIDO/USDT:USDT", "EQT/USDT:USDT",
    "STM/USDT:USDT", "ABBV/USDT:USDT", "NU/USDT:USDT", "FRHC/USDT:USDT",
    "XAUT/USDT:USDT", "PAXG/USDT:USDT"
}

CANDLES_FETCH = 500
VOL_LEN = 40
RSI_LEN = 14
RATE_SLEEP = 0.08

LOOKBACK_MAP = {
    "Live": 0, "1D": 1, "2D": 2, "3D": 3, "4D": 4, "5D": 5, "6D": 6,
    "1W": 7, "2W": 14, "3W": 21, "1M": 30, "2M": 60, "3M": 90,
    "Infinite": 999_999,
}


class GapZone:
    __slots__ = (
        'start_bar', 'start_time', 'start_day_ts',
        'hi', 'lo', 'orig_hi', 'orig_lo', 'is_bull', 'is_live', 'tf', 'seq'
    )

    def __init__(self, start_bar, start_time, start_day_ts,
                 hi, lo, orig_hi, orig_lo, is_bull, is_live=False, tf="1d", seq=0):
        self.start_bar    = start_bar
        self.start_time   = start_time
        self.start_day_ts = start_day_ts
        self.hi           = hi
        self.lo           = lo
        self.orig_hi      = orig_hi
        self.orig_lo      = orig_lo
        self.is_bull      = is_bull
        self.is_live      = is_live
        self.tf           = tf
        self.seq          = seq

    @property
    def fill_pct(self):
        orig_range = self.orig_hi - self.orig_lo
        if orig_range <= 0:
            return 0.0
        return (1.0 - (self.hi - self.lo) / orig_range) * 100.0


def utc_day_ts(ts_ms: float) -> int:
    dt = datetime.fromtimestamp(ts_ms / 1000.0, tz=timezone.utc)
    return int(dt.replace(hour=0, minute=0, second=0, microsecond=0).timestamp() * 1000)


def age_str(start_ms: float) -> str:
    total_min = (time.time() * 1000 - start_ms) / 60_000.0
    d = int(total_min / 1440.0)
    h = int(total_min % 1440.0 / 60.0)
    m = int(total_min % 60.0)
    if d > 0:
        return f"{d}d {h}h"
    if h > 0:
        return f"{h}h {m}m"
    return f"{m}m"


def fmt_price(p: float) -> str:
    if p >= 1_000:  return f"{p:,.2f}"
    if p >= 1:      return f"{p:.4f}"
    if p >= 0.01:   return f"{p:.5f}"
    return f"{p:.8f}"


def format_live_price(val: float) -> str:
    if val >= 100: return f"{val:.2f}"
    if val >= 1:   return f"{val:.4f}"
    return f"{val:.5f}"


def calc_rsi(closes: np.ndarray, length: int = 14) -> np.ndarray:
    n = len(closes)
    out = np.full(n, np.nan, dtype=np.float64)
    if n < length + 1:
        return out
    d = np.diff(closes)
    ag = float(np.mean(np.maximum(d[:length], 0.0)))
    al = float(np.mean(np.maximum(-d[:length], 0.0)))
    for i in range(length, n - 1):
        g = max(float(d[i]), 0.0)
        l_ = max(float(-d[i]), 0.0)
        ag = (ag * (length - 1) + g) / length
        al = (al * (length - 1) + l_) / length
        out[i + 1] = 100.0 if al == 0.0 else 100.0 - 100.0 / (1.0 + ag / al)
    return out


def scan_fvgs(ts, op, hi, lo, cl, vo,
              lookback_days: int = 1,
              live_bar: bool = True,
              tf: str = "1d") -> list[dict]:
    n = len(cl)
    if n < 3:
        return []

    rsi_arr = calc_rsi(cl, RSI_LEN)
    vol_sma = np.array([
        np.mean(vo[max(0, i - VOL_LEN + 1):i + 1]) if i >= VOL_LEN - 1 else np.nan
        for i in range(n)
    ], dtype=np.float64)

    active: list[GapZone] = []
    cur_day_ts = utc_day_ts(time.time() * 1000)
    day_ids = (ts.astype("int64") // 86400000)
    fvg_seq_counter = 0

    for i in range(2, n):
        # Day Changed reset (same as Pine Script: if dayChanged fvgSeqCounter := 0)
        if i == 2 or day_ids[i] != day_ids[i - 1]:
            fvg_seq_counter = 0

        is_live_bar = live_bar and (i == n - 1)

        j = len(active) - 1
        while j >= 0:
            g = active[j]
            if g.is_bull:
                if lo[i] < g.hi:
                    if lo[i] <= g.lo:
                        active.pop(j)
                    else:
                        g.hi = min(g.hi, lo[i])
            else:
                if hi[i] > g.lo:
                    if hi[i] >= g.hi:
                        active.pop(j)
                    else:
                        g.lo = max(g.lo, hi[i])
            j -= 1

        if (i < n - 1) or live_bar:
            tgt = i - 1
            day_ts = utc_day_ts(float(ts[tgt]))
            bull = lo[i] > hi[i - 2]
            bear = hi[i] < lo[i - 2]

            if bull:
                if not any(g.start_bar == tgt and g.is_bull for g in active):
                    fvg_seq_counter += 1
                    active.append(GapZone(
                        tgt, float(ts[tgt]), day_ts,
                        lo[i], hi[i - 2],
                        lo[i], hi[i - 2],
                        True, is_live_bar, tf,
                        seq=fvg_seq_counter
                    ))

            if bear:
                if not any(g.start_bar == tgt and not g.is_bull for g in active):
                    fvg_seq_counter += 1
                    active.append(GapZone(
                        tgt, float(ts[tgt]), day_ts,
                        lo[i - 2], hi[i],
                        lo[i - 2], hi[i],
                        False, is_live_bar, tf,
                        seq=fvg_seq_counter
                    ))

    if lookback_days < 999_999:
        active = [
            g for g in active
            if math.floor((cur_day_ts - g.start_day_ts) / 86_400_000) <= lookback_days
        ]

    results = []
    cur_price = float(cl[-1]) if n > 0 else 0.0
    for g in active:
        b = g.start_bar
        vs = float(vol_sma[b])
        volx = vo[b] / vs if (not np.isnan(vs) and vs > 0.0) else 0.0
        rsi_ = float(rsi_arr[b]) if not np.isnan(rsi_arr[b]) else 0.0
        results.append({
            'gap': g,
            'vol_x': volx,
            'rsi': rsi_,
            'age': age_str(g.start_time),
            'start_time': g.start_time,
            'fill_pct': g.fill_pct,
            'tf': tf,
            'price': cur_price
        })

    results.sort(key=lambda x: x['gap'].start_time, reverse=True)
    return results


def get_exchange() -> ccxt.Exchange:
    ex = ccxt.binanceusdm({
        'enableRateLimit': True,
        'options': {'defaultType': 'future'}
    })
    ex.load_markets()
    return ex


def is_crypto_market(m: dict) -> bool:
    """Strict filter: Only pure crypto perpetual swaps (No TradFi / Stocks / FX / Commodities)."""
    if not m:
        return False
    if not m.get('active', True):
        return False
    if not m.get('swap'):
        return False
    if m.get('quote') != 'USDT':
        return False
    if m.get('linear') is False:
        return False

    info = m.get('info', {})
    contract_type = info.get('contractType', '')
    underlying_type = info.get('underlyingType', '')
    underlying_sub = info.get('underlyingSubType', [])
    if isinstance(underlying_sub, str):
        underlying_sub = [underlying_sub]

    if contract_type == 'TRADIFI_PERPETUAL':
        return False
    if underlying_type in ('EQUITY', 'KR_EQUITY', 'HK_EQUITY', 'CN_EQUITY', 'INDEX', 'COMMODITY', 'FX'):
        return False
    if 'TradFi' in underlying_sub or 'Index' in underlying_sub:
        return False

    return True


def get_all_symbols(ex: ccxt.Exchange) -> list[str]:
    symbols = []
    for sym, m in ex.markets.items():
        if not is_crypto_market(m):
            continue
        if sym in EXCLUDED_SYMBOLS:
            continue
        symbols.append(sym)
    symbols.sort()
    return symbols


def get_top_symbols(ex: ccxt.Exchange, n: int = 100) -> list[str]:
    tickers = ex.fetch_tickers()
    pairs = []
    for sym, t in tickers.items():
        if not sym.endswith('/USDT:USDT') or sym in EXCLUDED_SYMBOLS:
            continue
        m = ex.market(sym) if sym in ex.markets else None
        if not is_crypto_market(m):
            continue
        pairs.append((sym, t.get('quoteVolume') or 0.0))

    pairs.sort(key=lambda x: x[1], reverse=True)
    return [p[0] for p in pairs[:n]]


def fetch_ohlcv(ex: ccxt.Exchange, symbol: str, tf: str, limit: int):
    try:
        bars = ex.fetch_ohlcv(symbol, tf, limit=limit)
    except Exception:
        return None
    if not bars or len(bars) < 5:
        return None
    bars = [b for b in bars if all(v is not None for v in b)]
    if len(bars) < 5:
        return None
    arr = np.array(bars, dtype=np.float64)
    return arr[:, 0], arr[:, 1], arr[:, 2], arr[:, 3], arr[:, 4], arr[:, 5]


# ══════════════════════════════════════════════════════════════
#  HTML REPORT GENERATOR (WITH MTF MATRIX & TABS)
# ══════════════════════════════════════════════════════════════
def _fill_color(pct: float) -> str:
    if pct < 1.0:  return "#00e676"
    if pct < 25.0: return "#69f0ae"
    if pct < 50.0: return "#ffc400"
    if pct < 75.0: return "#ff6d00"
    return "#ff1744"


def _build_fvg_rows(items: list[tuple[str, dict]]) -> str:
    if not items:
        return ('<tr><td colspan="7" style="padding:24px;text-align:center;'
                'color:#55556a;font-style:italic;font-size:13px">'
                'No FVGs found with selected filters</td></tr>')

    rows = []
    for seq_idx, (sym, fvg) in enumerate(items, 1):
        g = fvg['gap']
        fp = fvg['fill_pct']
        fc = _fill_color(fp)
        s = sym.replace('/USDT:USDT', '')
        sym_clean = s.upper().replace('/', '').replace(':', '').replace('-', '')
        tc = '#00e676' if g.is_bull else '#ff1744'
        typ = '▲ BULL' if g.is_bull else '▼ BEAR'
        seq_str = f"#{g.seq} " if g.seq > 0 else ""
        seq_tag = f'<span style="color:#00e5ff;font-weight:800;font-size:11px;margin-right:4px">{seq_str}</span>' if seq_str else ''
        live_badge = (
            '<span style="margin-left:5px;padding:2px 6px;border-radius:4px;'
            'background:rgba(255,196,0,.18);color:#ffc400;'
            'font-size:9px;font-weight:700">LIVE</span>'
            if g.is_live else ''
        )
        cur_p = fvg.get('price', 0.0)
        p_str = format_live_price(cur_p) if cur_p > 0 else fmt_price(g.hi)
        start_ms = fvg.get('start_time', g.start_time)
        rows.append(
            f'<tr>'
            f'<td class="sym-cell" style="font-weight:800;font-size:13px">{s}{live_badge}</td>'
            f'<td class="price-cell" data-sym-clean="{sym_clean}" style="font-weight:bold;font-size:13px;">{p_str}</td>'
            f'<td style="color:{tc};font-weight:700">{seq_tag}{typ}</td>'
            f'<td>{fmt_price(g.hi)}</td>'
            f'<td>{fmt_price(g.lo)}</td>'
            f'<td style="color:{fc};font-weight:700">{fp:.1f}%</td>'
            f'<td data-age-ms="{start_ms}" style="color:#7f7fa8;font-size:11px;font-weight:600">{fvg["age"]}</td>'
            f'</tr>'
        )
    return '\n'.join(rows)


def generate_html_report(results_by_tf: dict[str, dict[str, list]],
                         scan_time: str,
                         total_symbols: int,
                         lookback_str: str,
                         is_mtf: bool) -> str:
    # Flatten items
    all_fvgs = []
    for tf, sym_dict in results_by_tf.items():
        for sym, fvgs in sym_dict.items():
            for fvg in fvgs:
                all_fvgs.append((sym, fvg))

    total_bull = sum(1 for _, f in all_fvgs if f['gap'].is_bull)
    total_bear = sum(1 for _, f in all_fvgs if not f['gap'].is_bull)
    total_count = len(all_fvgs)

    # Unique symbols with FVGs
    sym_with_fvg = set()
    for tf, sym_dict in results_by_tf.items():
        sym_with_fvg.update(sym_dict.keys())

    # Build MTF Matrix Rows if MTF
    mtf_rows = []
    if is_mtf:
        # Determine alignment for each symbol
        all_active_syms = sorted(list(sym_with_fvg))
        for sym in all_active_syms:
            s_short = sym.replace('/USDT:USDT', '')
            tf_data = {}
            for tf in ['1d', '1h', '15m']:
                f_list = results_by_tf.get(tf, {}).get(sym, [])
                bull_c = sum(1 for x in f_list if x['gap'].is_bull)
                bear_c = len(f_list) - bull_c
                if bull_c > 0 and bear_c == 0:
                    tf_data[tf] = ('BULL', f'<span class="pill pill-bull">▲ Bull ({bull_c})</span>')
                elif bear_c > 0 and bull_c == 0:
                    tf_data[tf] = ('BEAR', f'<span class="pill pill-bear">▼ Bear ({bear_c})</span>')
                elif bull_c > 0 and bear_c > 0:
                    tf_data[tf] = ('MIXED', f'<span class="pill pill-mixed">▲{bull_c} ▼{bear_c}</span>')
                else:
                    tf_data[tf] = ('NONE', '<span class="pill pill-none">—</span>')

            # Confluence check
            tfs_bias = [tf_data[t][0] for t in ['1d', '1h', '15m']]
            if tfs_bias[0] == 'BULL' and tfs_bias[1] == 'BULL' and tfs_bias[2] == 'BULL':
                conf = '<span class="badge-triple-bull">🔥 3x BULL CONFLUENCE</span>'
                row_cls = "row-conf-bull"
            elif tfs_bias[0] == 'BEAR' and tfs_bias[1] == 'BEAR' and tfs_bias[2] == 'BEAR':
                conf = '<span class="badge-triple-bear">⚡ 3x BEAR CONFLUENCE</span>'
                row_cls = "row-conf-bear"
            elif tfs_bias[0] in ('BULL', 'BEAR') and tfs_bias[0] == tfs_bias[1]:
                conf = f'<span class="badge-partial">1D+1H {tfs_bias[0]}</span>'
                row_cls = ""
            else:
                conf = '<span style="color:#55556a;font-size:11px">Neutral / Mixed</span>'
                row_cls = ""

            mtf_rows.append(
                f'<tr class="{row_cls}">'
                f'<td style="font-weight:800;color:#fff;font-size:14px">{s_short}</td>'
                f'<td>{tf_data["1d"][1]}</td>'
                f'<td>{tf_data["1h"][1]}</td>'
                f'<td>{tf_data["15m"][1]}</td>'
                f'<td>{conf}</td>'
                f'</tr>'
            )

    mtf_table_html = '\n'.join(mtf_rows) if mtf_rows else '<tr><td colspan="5" style="text-align:center;padding:24px;color:#555">No MTF confluence found.</td></tr>'

    # Build TF Tables
    tf_tabs_content = ""
    for tf_key, sym_dict in results_by_tf.items():
        tf_items = []
        for sym, fvgs in sym_dict.items():
            for f in fvgs:
                tf_items.append((sym, f))
        tf_items.sort(key=lambda x: x[1]['gap'].start_time, reverse=True)

        bull_items = [x for x in tf_items if x[1]['gap'].is_bull]
        bear_items = [x for x in tf_items if not x[1]['gap'].is_bull]

        table_id_bull = f"table-{tf_key}-bull"
        table_id_bear = f"table-{tf_key}-bear"
        search_id_bull = f"search-{tf_key}-bull"
        search_id_bear = f"search-{tf_key}-bear"

        tf_tabs_content += f"""
        <div id="tab-{tf_key}" class="tab-content {'active' if tf_key == list(results_by_tf.keys())[0] and not is_mtf else ''}">
            <div class="split-grid">
                <div>
                    <div class="sh">
                        <span class="st" style="color:#00e676">▲ BULLISH FVGs ({len(bull_items)})</span>
                        <input type="text" id="{search_id_bull}" class="search-input-sm" placeholder="Filter symbol..." onkeyup="filterTable('{search_id_bull}', '{table_id_bull}')">
                    </div>
                    <div class="tw">
                        <table id="{table_id_bull}">
                            <thead>
                                <tr>
                                    <th onclick="sortTable('{table_id_bull}', 0, 'str')">Symbol ⇅</th>
                                    <th onclick="sortTable('{table_id_bull}', 1, 'num')">Price ⇅</th>
                                    <th onclick="sortTable('{table_id_bull}', 2, 'str')">Type ⇅</th>
                                    <th onclick="sortTable('{table_id_bull}', 3, 'num')">Hi (Live) ⇅</th>
                                    <th onclick="sortTable('{table_id_bull}', 4, 'num')">Lo (Live) ⇅</th>
                                    <th onclick="sortTable('{table_id_bull}', 5, 'num')">Fill % ⇅</th>
                                    <th onclick="sortTable('{table_id_bull}', 6, 'num')">Vol ⇅</th>
                                    <th onclick="sortTable('{table_id_bull}', 7, 'num')">RSI ⇅</th>
                                    <th onclick="sortTable('{table_id_bull}', 8, 'str')">Age ⇅</th>
                                </tr>
                            </thead>
                            <tbody>{_build_fvg_rows(bull_items)}</tbody>
                        </table>
                    </div>
                </div>
                <div>
                    <div class="sh">
                        <span class="st" style="color:#ff1744">▼ BEARISH FVGs ({len(bear_items)})</span>
                        <input type="text" id="{search_id_bear}" class="search-input-sm" placeholder="Filter symbol..." onkeyup="filterTable('{search_id_bear}', '{table_id_bear}')">
                    </div>
                    <div class="tw">
                        <table id="{table_id_bear}">
                            <thead>
                                <tr>
                                    <th onclick="sortTable('{table_id_bear}', 0, 'str')">Symbol ⇅</th>
                                    <th onclick="sortTable('{table_id_bear}', 1, 'num')">Price ⇅</th>
                                    <th onclick="sortTable('{table_id_bear}', 2, 'str')">Type ⇅</th>
                                    <th onclick="sortTable('{table_id_bear}', 3, 'num')">Hi (Live) ⇅</th>
                                    <th onclick="sortTable('{table_id_bear}', 4, 'num')">Lo (Live) ⇅</th>
                                    <th onclick="sortTable('{table_id_bear}', 5, 'num')">Fill % ⇅</th>
                                    <th onclick="sortTable('{table_id_bear}', 6, 'num')">Vol ⇅</th>
                                    <th onclick="sortTable('{table_id_bear}', 7, 'num')">RSI ⇅</th>
                                    <th onclick="sortTable('{table_id_bear}', 8, 'str')">Age ⇅</th>
                                </tr>
                            </thead>
                            <tbody>{_build_fvg_rows(bear_items)}</tbody>
                        </table>
                    </div>
                </div>
            </div>
        </div>
        """

    tab_buttons = []
    if is_mtf:
        tab_buttons.append('<button class="tab-btn active" onclick="openTab(event, \'tab-mtf\')">⚡ MTF Confluence Matrix</button>')
    for tf_key in results_by_tf.keys():
        act = "active" if not is_mtf and tf_key == list(results_by_tf.keys())[0] else ""
        tab_buttons.append(f'<button class="tab-btn {act}" onclick="openTab(event, \'tab-{tf_key}\')">{tf_key.upper()} Setups</button>')

    tab_buttons_html = "\n".join(tab_buttons)

    mtf_section = ""
    if is_mtf:
        mtf_section = f"""<div id="tab-mtf" class="tab-content active">
<div class="sh">
    <span class="st" style="color:#00d2ff">⚡ Multi-Timeframe Alignment (1D + 1H + 15M)</span>
    <input type="text" id="mtf-search" class="search-input" placeholder="Quick search symbol (e.g. BTC)..." onkeyup="filterTable('mtf-search', 'mtf-table')">
</div>
<div class="tw"><table id="mtf-table"><thead><tr>
    <th onclick="sortTable('mtf-table', 0, 'str')">Symbol ⇅</th>
    <th>1D Daily</th>
    <th>1H Hourly</th>
    <th>15M Intra</th>
    <th onclick="sortTable('mtf-table', 4, 'str')">Confluence Signal ⇅</th>
</tr></thead><tbody>
{mtf_table_html}
</tbody></table></div>
</div>"""

    mode_badge = "MULTI-TIMEFRAME (1D + 1H + 15M)" if is_mtf else "SINGLE TIMEFRAME"

    html = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>AIO FVG Engine — Developed By Ghazi Abbas Haider</title>
<style>
*{{box-sizing:border-box;margin:0;padding:0}}
body{{background:#0a0a12;color:#d0d0e2;font-family:'Segoe UI',-apple-system,BlinkMacSystemFont,Roboto,sans-serif;min-height:100vh}}
header{{background:linear-gradient(135deg,#0c0e24 0%,#12183a 45%,#090a16 100%);border-bottom:1px solid #23274e;padding:26px 40px;position:relative;overflow:hidden}}
header::before{{content:'';position:absolute;top:0;left:0;right:0;height:2px;background:linear-gradient(90deg,#00d2ff,#7f00ff,#00e676)}}
.brand-box{{display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:16px}}
.h1{{font-size:26px;font-weight:900;letter-spacing:2px;color:#fff;display:flex;align-items:center;gap:12px;flex-wrap:wrap}}
.h1 span{{background:linear-gradient(90deg,#00e5ff,#4facfe);-webkit-background-clip:text;-webkit-text-fill-color:transparent}}
.developer-tag{{display:inline-flex;align-items:center;gap:6px;padding:4px 12px;border-radius:20px;background:rgba(127,0,255,0.18);border:1px solid rgba(168,85,247,0.45);color:#d8b4fe;font-size:11px;font-weight:800;letter-spacing:1px;text-transform:uppercase}}
.developer-tag::before{{content:'✦';color:#c084fc}}
.badge-mode{{font-size:11px;padding:4px 10px;border-radius:20px;background:rgba(0,210,255,0.15);color:#00d2ff;border:1px solid rgba(0,210,255,0.3);letter-spacing:1px}}
.hm{{margin-top:14px;font-size:12px;color:#6f7194;display:flex;gap:20px;flex-wrap:wrap}}
.hm b{{color:#b6b8dc}}

.stats{{display:flex;gap:16px;padding:20px 40px;background:#0d0e19;border-bottom:1px solid #1f213b;flex-wrap:wrap}}
.sc{{background:#131525;border:1px solid #232644;border-radius:12px;padding:14px 22px;min-width:150px;box-shadow:0 4px 14px rgba(0,0,0,0.25)}}
.scv{{font-size:30px;font-weight:800;line-height:1.1}}
.scl{{font-size:10px;color:#6f7194;margin-top:5px;text-transform:uppercase;letter-spacing:1.5px}}

.tab-nav{{display:flex;gap:10px;padding:20px 40px 0;background:#0a0a12;border-bottom:1px solid #222543}}
.tab-btn{{background:#141628;border:1px solid #262947;color:#8f92b7;padding:12px 24px;border-top-left-radius:8px;border-top-right-radius:8px;font-weight:700;font-size:13px;cursor:pointer;transition:all 0.2s}}
.tab-btn:hover{{color:#fff;background:#1b1e38}}
.tab-btn.active{{color:#fff;background:#20254c;border-bottom-color:#20254c;border-top:2px solid #00d2ff}}

.tab-content{{display:none;padding:26px 40px}}
.tab-content.active{{display:block}}

.sh{{padding-bottom:12px;margin-bottom:14px;border-bottom:1px solid #222543;display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:10px}}
.st{{font-size:15px;font-weight:800;letter-spacing:0.5px}}

.tw{{overflow-x:auto;background:#101222;border:1px solid #20233f;border-radius:10px;margin-bottom:30px}}
table{{width:100%;border-collapse:collapse;font-size:12.5px;text-align:left}}
thead tr{{background:#15182e}}
th{{padding:11px 14px;color:#7e82ad;font-weight:700;font-size:10px;text-transform:uppercase;letter-spacing:1px;border-bottom:1px solid #242749;white-space:nowrap;cursor:pointer;user-select:none;transition:color .15s}}
th:hover{{color:#00d2ff}}
tbody tr{{border-bottom:1px solid rgba(36,39,73,0.5);transition:background 0.12s}}
tbody tr:hover{{background:#181b36}}
td{{padding:10px 14px;white-space:nowrap}}

.pill{{padding:3px 8px;border-radius:4px;font-size:11px;font-weight:700}}
.pill-bull{{background:rgba(0,230,118,0.12);color:#00e676;border:1px solid rgba(0,230,118,0.3)}}
.pill-bear{{background:rgba(255,23,68,0.12);color:#ff1744;border:1px solid rgba(255,23,68,0.3)}}
.pill-mixed{{background:rgba(255,196,0,0.12);color:#ffc400;border:1px solid rgba(255,196,0,0.3)}}
.pill-none{{color:#434668}}

.badge-triple-bull{{padding:4px 10px;border-radius:6px;background:rgba(0,230,118,0.22);color:#00e676;font-weight:800;font-size:11px;border:1px solid #00e676;display:inline-block}}
.badge-triple-bear{{padding:4px 10px;border-radius:6px;background:rgba(255,23,68,0.22);color:#ff1744;font-weight:800;font-size:11px;border:1px solid #ff1744;display:inline-block}}
.badge-partial{{padding:4px 9px;border-radius:6px;background:rgba(58,123,213,0.15);color:#70a5ff;font-size:11px;font-weight:700}}

.row-conf-bull{{background:rgba(0,230,118,0.04)}}
.row-conf-bear{{background:rgba(255,23,68,0.04)}}

.search-input{{background:#121426;border:1px solid #25284a;color:#fff;padding:8px 14px;border-radius:8px;font-size:12.5px;outline:none;width:240px;transition:border-color .2s}}
.search-input:focus{{border-color:#00d2ff}}
.search-input-sm{{background:#121426;border:1px solid #25284a;color:#fff;padding:6px 12px;border-radius:6px;font-size:12px;outline:none;width:180px;transition:border-color .2s}}
.search-input-sm:focus{{border-color:#00d2ff}}

.split-grid{{display:grid;grid-template-columns:1fr;gap:24px}}
@media (min-width: 1400px){{
    .split-grid{{grid-template-columns:1fr 1fr}}
}}

footer{{padding:20px 40px;border-top:1px solid #222543;color:#686b95;font-size:11px;text-align:center;background:#0d0e19;display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:10px}}
footer b{{color:#9d9fc9}}
</style>
<script>
function openTab(evt, tabId) {{
    var contents = document.getElementsByClassName("tab-content");
    for (var i = 0; i < contents.length; i++) {{
        contents[i].classList.remove("active");
    }}
    var buttons = document.getElementsByClassName("tab-btn");
    for (var i = 0; i < buttons.length; i++) {{
        buttons[i].classList.remove("active");
    }}
    document.getElementById(tabId).classList.add("active");
    evt.currentTarget.classList.add("active");
}}

function filterTable(inputId, tableId) {{
    var input = document.getElementById(inputId);
    var filter = input.value.toUpperCase();
    var table = document.getElementById(tableId);
    var tr = table.getElementsByTagName("tr");
    for (var i = 1; i < tr.length; i++) {{
        var td = tr[i].getElementsByTagName("td")[0];
        if (td) {{
            var txt = td.textContent || td.innerText;
            tr[i].style.display = txt.toUpperCase().indexOf(filter) > -1 ? "" : "none";
        }}
    }}
}}

var sortOrders = {{}};
function sortTable(tableId, colIdx, type) {{
    var table = document.getElementById(tableId);
    var tbody = table.tBodies[0];
    var rows = Array.from(tbody.querySelectorAll("tr"));
    if (rows.length <= 1) return;

    var key = tableId + "_" + colIdx;
    sortOrders[key] = !sortOrders[key];
    var asc = sortOrders[key];

    rows.sort(function(a, b) {{
        var aCell = a.children[colIdx];
        var bCell = b.children[colIdx];
        if (!aCell || !bCell) return 0;
        var aVal = (aCell.textContent || aCell.innerText).trim();
        var bVal = (bCell.textContent || bCell.innerText).trim();

        if (type === 'num') {{
            var aNum = parseFloat(aVal.replace(/[^0-9.-]/g, '')) || 0;
            var bNum = parseFloat(bVal.replace(/[^0-9.-]/g, '')) || 0;
            return asc ? aNum - bNum : bNum - aNum;
        }} else {{
            return asc ? aVal.localeCompare(bVal) : bVal.localeCompare(aVal);
        }}
    }});

    rows.forEach(function(row) {{ tbody.appendChild(row); }});
}}
</script>
</head>
<body>

<header>
  <div class="brand-box">
    <div class="h1">
      <span>AIO FVG ENGINE</span>
      <span class="developer-tag">Designed & Developed by Ghazi Abbas Haider</span>
      <span class="badge-mode">{mode_badge}</span>
      <span class="badge-mode" style="color:#00e676;border-color:rgba(0,230,118,0.3);background:rgba(0,230,118,0.1)">100% CRYPTO ONLY</span>
    </div>
  </div>
  <div class="hm">
    <span>Scan Engine: <b>AIO FVG Engine v2.0</b></span>
    <span>Scan Time: <b>{scan_time} UTC</b></span>
    <span>Lookback: <b>{lookback_str}</b></span>
    <span>Scope: <b>{total_symbols} Crypto Perpetuals</b></span>
    <span>Exchange: <b>Binance USDT-M Futures</b></span>
  </div>
</header>

<div class="stats">
  <div class="sc">
    <div class="scv" style="color:#ffc400">{total_count}</div>
    <div class="scl">Total Active FVGs</div>
  </div>
  <div class="sc">
    <div class="scv" style="color:#00e676">{total_bull}</div>
    <div class="scl">Bullish FVGs</div>
  </div>
  <div class="sc">
    <div class="scv" style="color:#ff1744">{total_bear}</div>
    <div class="scl">Bearish FVGs</div>
  </div>
  <div class="sc">
    <div class="scv" style="color:#00d2ff">{len(sym_with_fvg)}</div>
    <div class="scl">Pairs with Active FVG</div>
  </div>
</div>

<div class="tab-nav">
  {tab_buttons_html}
</div>

{mtf_section}

{tf_tabs_content}

<footer>
  <span>✦ AIO FVG ENGINE &bull; Proprietary SMC Liquidity Radar</span>
  <span>System Architect: <b>Ghazi Abbas Haider</b> &bull; Generated at {scan_time} UTC</span>
</footer>
</body>
</html>"""
    return html


# ══════════════════════════════════════════════════════════════
#  INTERACTIVE STARTUP CLI MENU
# ══════════════════════════════════════════════════════════════
def prompt_user_config() -> dict:
    console.clear()
    console.print(Panel(
        Align.center(
            "[bold cyan]✦ AIO FVG ENGINE — Developed By Ghazi Abbas Haider ✦[/bold cyan]\n"
            "[dim white]Binance USDT-M Futures • Multi-Timeframe • SMC Liquidity Imbalance[/dim white]"
        ),
        box=rbox.DOUBLE_EDGE,
        border_style="cyan",
        padding=(1, 4)
    ))

    console.print("[bold yellow]1. SCAN MODE SELECTION:[/bold yellow]")
    console.print("   [cyan][1][/cyan] [bold]Multi-Timeframe (MTF)[/bold] -> Scan 1D + 1H + 15M simultaneously with 3x Confluence")
    console.print("   [cyan][2][/cyan] [bold]Single Timeframe[/bold]      -> Custom specific timeframe (15m, 1h, 4h, 1d, etc.)\n")
    mode_choice = Prompt.ask("   Select Mode", choices=["1", "2"], default="1")
    is_mtf = (mode_choice == "1")

    if is_mtf:
        tfs = ["1d", "1h", "15m"]
        console.print(f"\n   [green]✓[/green] MTF Mode active: Scanning [[bold cyan]{', '.join(tfs).upper()}[/bold cyan]]")
    else:
        console.print("\n[bold yellow]2. TIMEFRAME:[/bold yellow]")
        console.print("   Available: 5m, 15m, 30m, 1h, 2h, 4h, 1d, 1w")
        single_tf = Prompt.ask("   Enter Timeframe", default="30m").lower()
        tfs = [single_tf]

    console.print("\n[bold yellow]3. LOOKBACK WINDOW:[/bold yellow]")
    console.print("   [cyan][1][/cyan] 1D (Past 24 Hours)       [cyan][2][/cyan] 3D (Past 3 Days)")
    console.print("   [cyan][3][/cyan] 1W (Past 7 Days - Rec)   [cyan][4][/cyan] 2W (Past 14 Days)")
    console.print("   [cyan][5][/cyan] 1M (Past 30 Days)        [cyan][6][/cyan] Infinite (All candles)\n")
    lb_choice = Prompt.ask("   Select Lookback", choices=["1", "2", "3", "4", "5", "6"], default="3")
    lb_map = {"1": ("1D", 1), "2": ("3D", 3), "3": ("1W", 7), "4": ("2W", 14), "5": ("1M", 30), "6": ("Infinite", 999_999)}
    lookback_str, lookback_days = lb_map[lb_choice]

    console.print("\n[bold yellow]4. SCOPE & SYMBOLS:[/bold yellow]")
    console.print("   [cyan][1][/cyan] All Pure Crypto Pairs (~520+ Active Perpetuals, TradFi excluded)")
    console.print("   [cyan][2][/cyan] Top 100 Highest Volume Crypto Pairs (Faster Scan)")
    console.print("   [cyan][3][/cyan] Top 50 Highest Volume Crypto Pairs (Quick Test)\n")
    scope_choice = Prompt.ask("   Select Scope", choices=["1", "2", "3"], default="1")
    if scope_choice == "1":
        scan_all = True
        top_n = 500
    elif scope_choice == "2":
        scan_all = False
        top_n = 100
    else:
        scan_all = False
        top_n = 50

    live_bar = Confirm.ask("\n[bold yellow]5. Include Live (Forming) Candle FVG?[/bold yellow]", default=True)

    console.print("\n[bold green]Configuration Complete! Launching Scanner Engine...[/bold green]\n")
    time.sleep(0.8)

    return {
        "is_mtf": is_mtf,
        "tfs": tfs,
        "lookback_str": lookback_str,
        "lookback_days": lookback_days,
        "scan_all": scan_all,
        "top_n": top_n,
        "live_bar": live_bar
    }


# ══════════════════════════════════════════════════════════════
#  MAIN RUN ENGINE WITH ANIMATED LIVE DASHBOARD
# ══════════════════════════════════════════════════════════════
def run():
    cfg = prompt_user_config()
    is_mtf = cfg["is_mtf"]
    tfs = cfg["tfs"]
    lookback_str = cfg["lookback_str"]
    lookback_days = cfg["lookback_days"]
    scan_all = cfg["scan_all"]
    top_n = cfg["top_n"]
    live_bar = cfg["live_bar"]

    with console.status("[bold cyan]Connecting to Binance USDT-M Futures & Filtering Crypto Pairs...", spinner="dots12"):
        try:
            ex = get_exchange()
        except Exception as e:
            console.print(f"[red]✗ Connection failed:[/red] {e}")
            sys.exit(1)

        if scan_all:
            symbols = get_all_symbols(ex)
        else:
            symbols = get_top_symbols(ex, top_n)

    console.print(Panel(
        f"[green]✓[/green] Connected: [bold white]Binance Futures[/bold white] | "
        f"Filtered Symbols: [bold cyan]{len(symbols)} Pure Crypto Pairs[/bold cyan] (TradFi/Stocks Blocked) | "
        f"Timeframes: [bold yellow]{', '.join(tfs).upper()}[/bold yellow] | "
        f"Lookback: [bold magenta]{lookback_str}[/bold magenta]",
        border_style="green",
        box=rbox.ROUNDED
    ))
    console.print()

    # Results container: {tf: {sym: [fvgs]}}
    results_by_tf: dict[str, dict[str, list]] = {tf: {} for tf in tfs}
    errors = []
    confluence_history: list[str] = []

    # Dynamic metrics
    metrics = {
        "scanned": 0,
        "bull": 0,
        "bear": 0,
        "confluences": 0,
        "last_symbol": "...",
        "last_hit": "None"
    }

    # Pulse waves for visual sci-fi cyber animation
    pulse_frames = [
        "⠋ [bold cyan]SCANNING LIQUIDITY ENGINE[/bold cyan] ⠋",
        "⠙ [bold blue]QUANTUM FVG RADAR ACTIVE[/bold blue] ⠙",
        "⠹ [bold magenta]ANALYZING ORDER FLOW MATRIX[/bold magenta] ⠹",
        "⠸ [bold green]TRACKING SMART MONEY IMBALANCE[/bold green] ⠸",
        "⠼ [bold yellow]MTF 1D•1H•15M CONFLUENCE RADAR[/bold yellow] ⠼",
        "⠴ [bold cyan]AIO FVG ENGINE — GHAZI ABBAS HAIDER[/bold cyan] ⠴",
    ]

    prog = Progress(
        SpinnerColumn(spinner_name="dots12", style="bold cyan"),
        TextColumn("[bold cyan]{task.description:<16}"),
        BarColumn(bar_width=32, style="dim blue", complete_style="bold cyan"),
        TaskProgressColumn(),
        MofNCompleteColumn(),
        TimeRemainingColumn(compact=True),
        console=console,
    )
    main_task = prog.add_task("[bold white]Scanning Crypto Market...", total=len(symbols))

    def make_live_dashboard(frame_idx: int):
        # 1. Header Panel with branding
        pulse_text = pulse_frames[frame_idx % len(pulse_frames)]
        header = Panel(
            Align.center(
                "[bold cyan]✦ AIO FVG ENGINE — Developed By Ghazi Abbas Haider ✦[/bold cyan]\n"
                f"{pulse_text}\n"
                f"[dim]Mode: [bold white]{'MTF (1D + 1H + 15M)' if is_mtf else tfs[0].upper()}[/bold white]  •  "
                f"Lookback: [bold yellow]{lookback_str}[/bold yellow]  •  "
                f"Scope: [bold green]{len(symbols)} Crypto Pairs (TradFi Filtered)[/bold green][/dim]"
            ),
            border_style="cyan",
            box=rbox.ROUNDED,
            padding=(0, 2)
        )

        # 2. Real-time Metrics Table
        stats_table = Table(box=rbox.SIMPLE_HEAD, expand=True)
        stats_table.add_column("Scanned Progress", justify="center", style="bold white")
        stats_table.add_column("Active Asset", justify="center", style="bold cyan")
        stats_table.add_column("Bullish FVGs", justify="center", style="bold green")
        stats_table.add_column("Bearish FVGs", justify="center", style="bold red")
        if is_mtf:
            stats_table.add_column("3x Confluences", justify="center", style="bold yellow")
        stats_table.add_column("Latest Signal Activity", justify="left", style="white")

        row = [
            f"[bold cyan]{metrics['scanned']}[/bold cyan] / {len(symbols)}",
            f"[bold white on blue] {metrics['last_symbol']} [/bold white on blue]",
            f"[bold green]▲ {metrics['bull']}[/bold green]",
            f"[bold red]▼ {metrics['bear']}[/bold red]",
        ]
        if is_mtf:
            row.append(f"[bold yellow]⚡ {metrics['confluences']}[/bold yellow]")
        row.append(metrics['last_hit'])
        stats_table.add_row(*row)

        # 3. Signals Activity Log / Stream Panel
        recent = confluence_history[-10:] if confluence_history else ["[dim italic]Scanning order books for SMC Imbalance & 3x Confluences...[/dim italic]"]
        radar_panel = Panel(
            "\n".join(recent),
            title="[bold yellow]⚡ LIVE CONFLUENCE RADAR & SIGNAL FEED[/bold yellow]",
            title_align="left",
            border_style="blue",
            box=rbox.ROUNDED,
            padding=(0, 2)
        )

        # 4. Progress bar panel
        progress_panel = Panel(
            prog,
            title="[bold cyan]PROGRESS ENGINE[/bold cyan]",
            title_align="left",
            border_style="dim cyan",
            box=rbox.ROUNDED,
            padding=(0, 1)
        )

        layout = Table.grid(expand=True)
        layout.add_row(header)
        layout.add_row(stats_table)
        layout.add_row(radar_panel)
        layout.add_row(progress_panel)
        return layout

    frame_counter = 0

    with Live(make_live_dashboard(0), console=console, refresh_per_second=10) as live:
        for sym in symbols:
            short = sym.replace('/USDT:USDT', '')
            metrics["last_symbol"] = short
            prog.update(main_task, description=f"[bold cyan]{short:<14}")

            sym_tf_hits = {}
            for tf in tfs:
                data = fetch_ohlcv(ex, sym, tf, CANDLES_FETCH)
                if data is not None:
                    ts, op, hi, lo, cl, vo = data
                    fvgs = scan_fvgs(ts, op, hi, lo, cl, vo, lookback_days, live_bar, tf)
                    if fvgs:
                        results_by_tf[tf][sym] = fvgs
                        sym_tf_hits[tf] = fvgs
                        b = sum(1 for f in fvgs if f['gap'].is_bull)
                        r = len(fvgs) - b
                        metrics["bull"] += b
                        metrics["bear"] += r
                frame_counter += 1
                live.update(make_live_dashboard(frame_counter))
                time.sleep(RATE_SLEEP)

            # Check 3x Confluence live if MTF
            if is_mtf and all(tf in sym_tf_hits for tf in ["1d", "1h", "15m"]):
                is_all_bull = all(any(f['gap'].is_bull for f in sym_tf_hits[t]) for t in ["1d", "1h", "15m"])
                is_all_bear = all(any(not f['gap'].is_bull for f in sym_tf_hits[t]) for t in ["1d", "1h", "15m"])
                if is_all_bull:
                    metrics["confluences"] += 1
                    msg = f"[bold green]★ 3x BULL CONFLUENCE FOUND:[/bold green] [bold white]{short:<12}[/bold white] [dim green](1D ▲ | 1H ▲ | 15M ▲)[/dim green]"
                    confluence_history.append(msg)
                    metrics["last_hit"] = f"[bold green]{short} 3x BULL[/bold green]"
                elif is_all_bear:
                    metrics["confluences"] += 1
                    msg = f"[bold red]★ 3x BEAR CONFLUENCE FOUND:[/bold red] [bold white]{short:<12}[/bold white] [dim red](1D ▼ | 1H ▼ | 15M ▼)[/dim red]"
                    confluence_history.append(msg)
                    metrics["last_hit"] = f"[bold red]{short} 3x BEAR[/bold red]"
            elif sym_tf_hits:
                hits_summary = []
                for tf, fv in sym_tf_hits.items():
                    b = sum(1 for f in fv if f['gap'].is_bull)
                    r = len(fv) - b
                    sub = []
                    if b: sub.append(f"[green]▲{b}[/green]")
                    if r: sub.append(f"[red]▼{r}[/red]")
                    hits_summary.append(f"[dim]{tf.upper()}:[/dim]{''.join(sub)}")
                metrics["last_hit"] = f"[white]{short}[/white] {' '.join(hits_summary)}"

            metrics["scanned"] += 1
            prog.advance(main_task)
            frame_counter += 1
            live.update(make_live_dashboard(frame_counter))

    console.print()


    # Generate HTML Report
    scan_time = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    html_path = Path(__file__).parent.resolve() / f"fvg_pro_report_{stamp}.html"

    with console.status("[bold cyan]Rendering Professional Dark-Mode HTML Report...", spinner="dots12"):
        html_content = generate_html_report(results_by_tf, scan_time, len(symbols), lookback_str, is_mtf)
        html_path.write_text(html_content, encoding='utf-8')

    # -------------------------------------------------------------------------
    # Save Most Recent FVG Coins to TXT Files (For all scanned Timeframes)
    # -------------------------------------------------------------------------
    for cur_tf in tfs:
        tf_data = results_by_tf.get(cur_tf, {})
        recent_tf_list = []
        for sym, fvgs in tf_data.items():
            if fvgs:
                # fvgs is already sorted by start_time descending; [0] is the most recent
                recent_tf_list.append((sym, fvgs[0]))

        # Sort coins by most recent FVG start time descending
        recent_tf_list.sort(key=lambda x: x[1]['gap'].start_time, reverse=True)

        if not recent_tf_list:
            continue

        tf_tag = cur_tf.upper()
        txt_watchlist_path = Path(__file__).parent.resolve() / f"fvg_{cur_tf}_recent_{stamp}.txt"
        txt_detailed_path = Path(__file__).parent.resolve() / f"fvg_{cur_tf}_detailed_{stamp}.txt"
        latest_txt_path = Path(__file__).parent.resolve() / f"latest_{cur_tf}_fvg_watchlist.txt"

        # 1. TradingView Watchlist Format (clean symbol list for direct import)
        tv_lines = []
        for sym, f_item in recent_tf_list:
            clean = sym.replace('/USDT:USDT', '').replace(':USDT', '').replace('/', '')
            tv_lines.append(f"BINANCE:{clean}.P")
        txt_watchlist_path.write_text("\n".join(tv_lines), encoding='utf-8')
        latest_txt_path.write_text("\n".join(tv_lines), encoding='utf-8')

        # 2. Detailed Readable Text File (Symbol, Type, Age, FVG Low/High, Fill %)
        det_lines = [
            "=" * 85,
            f"       MOST RECENT {tf_tag} FVG COINS LIST - {scan_time} UTC",
            f"       Total Coins with Active {tf_tag} FVG: {len(recent_tf_list)}",
            "=" * 85,
            f"{'COIN':<15} | {'TYPE':<10} | {'AGE':<10} | {'FVG RANGE (LOW - HIGH)':<28} | {'FILL %':<8}",
            "-" * 85
        ]
        for sym, f_item in recent_tf_list:
            clean = sym.replace('/USDT:USDT', '').replace(':USDT', '').replace('/', '')
            g = f_item['gap']
            typ = "BULLISH" if g.is_bull else "BEARISH"
            age = f_item.get('age', 'N/A')
            fill = f"{f_item.get('fill_pct', 0.0):.1f}%"
            rng = f"{fmt_price(g.lo)} - {fmt_price(g.hi)}"
            det_lines.append(f"{clean:<15} | {typ:<10} | {age:<10} | {rng:<28} | {fill:<8}")
        txt_detailed_path.write_text("\n".join(det_lines), encoding='utf-8')

        console.print(f"  [{tf_tag} FVG] Watchlist: [bold yellow]{txt_watchlist_path.name}[/bold yellow] ({len(recent_tf_list)} coins) | Latest: [bold green]{latest_txt_path.name}[/bold green]")

    console.print(f"[bold green]✓ SCAN FINISHED SUCCESSFULLY![/bold green]")
    console.print(f"  HTML Report saved at: [bold cyan]{html_path}[/bold cyan]")

    # ── Auto-deploy to GitHub Pages ──
    try:
        import sys as _sys
        _sys.path.insert(0, str(Path(__file__).parent.parent))
        from github_deploy import deploy_to_github
        console.print("[bold cyan]Deploying to GitHub Pages...[/bold cyan]")
        deploy_to_github(str(html_path), "aio-fvg.html", "Auto-update AIO-FVG scan results")
    except Exception as _e:
        console.print(f"[yellow]⚠ GitHub deploy skipped: {_e}[/yellow]")

    try:
        webbrowser.open(html_path.as_uri())
        console.print("[dim]  ✓ Opened in default web browser.[/dim]\n")
    except Exception:
        pass


if __name__ == "__main__":
    try:
        run()
    except KeyboardInterrupt:
        console.print("\n[yellow]Scan interrupted by user.[/yellow]\n")
        sys.exit(0)
