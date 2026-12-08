#!/usr/bin/env python3
"""
Binance USDT-M Futures Screener
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
Criteria   : RSI(14) > 50 → BUY  |  RSI(14) < 50 → SELL
             + Rolling VWAP(24, HL2)
Valid bar  : Open AND Close BOTH above VWAP = BUY bar
             Open AND Close BOTH below VWAP = SELL bar
Bars Elapsed: Consecutive valid closed bars (1B = freshest)
HTML       : Saved to script folder, sorted by Bars Elapsed ASC
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
Requires   : pip install aiohttp rich pandas numpy
"""

from __future__ import annotations
import asyncio
import sys
from datetime import datetime, timezone
from math import ceil
from pathlib import Path

try:
    import aiohttp
    import pandas as pd
    import numpy as np
    from rich.console import Console
    from rich.table import Table
    from rich.live import Live
    from rich import box
except ImportError as e:
    print(f"Missing dependency: {e}")
    print("Run: pip install aiohttp rich pandas numpy")
    sys.exit(1)

# ━━━━━━━━━━━━━━━━━━━━━━━━ CONFIG ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
FAPI    = "https://fapi.binance.com"
TF      = "15m"
RSI_N   = 14
VWAP_N  = 24
BATCH   = 25
LIMIT   = 150   # bars fetched per symbol (last one dropped = live/unclosed)
TIMEOUT = 10
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

console = Console()


# ─── FETCH ──────────────────────────────────────────────────────

async def fetch_symbols(session: aiohttp.ClientSession) -> list[str]:
    async with session.get(f"{FAPI}/fapi/v1/exchangeInfo") as r:
        d = await r.json()
    return sorted([
        s["symbol"] for s in d["symbols"]
        if s["quoteAsset"] == "USDT"
        and s["contractType"] == "PERPETUAL"
        and s["status"] == "TRADING"
    ])


async def fetch_klines(session: aiohttp.ClientSession, symbol: str) -> pd.DataFrame | None:
    try:
        async with session.get(
            f"{FAPI}/fapi/v1/klines",
            params={"symbol": symbol, "interval": TF, "limit": LIMIT},
            timeout=aiohttp.ClientTimeout(total=TIMEOUT),
        ) as r:
            if r.status != 200:
                return None
            raw = await r.json()
        df = pd.DataFrame(raw, columns=[
            "ts","open","high","low","close","vol",
            "cts","qvol","trades","tbb","tbq","ign"
        ])
        for c in ("open","high","low","close","vol"):
            df[c] = df[c].astype(float)
        return df.reset_index(drop=True)   # live candle kept for curr_rsi
    except Exception:
        return None


# ─── INDICATORS ─────────────────────────────────────────────────

def calc_rsi(close: pd.Series) -> pd.Series:
    d  = close.diff()
    g  = d.clip(lower=0)
    l  = -d.clip(upper=0)
    ag = g.ewm(alpha=1/RSI_N, min_periods=RSI_N, adjust=False).mean()
    al = l.ewm(alpha=1/RSI_N, min_periods=RSI_N, adjust=False).mean()
    return 100 - 100 / (1 + ag / al)


def calc_vwap(df: pd.DataFrame) -> pd.Series:
    """Rolling VWAP: sum(HL2 * vol, 24) / sum(vol, 24)"""
    hl2 = (df["high"] + df["low"]) / 2
    return (hl2 * df["vol"]).rolling(VWAP_N).sum() / df["vol"].rolling(VWAP_N).sum()


def count_bars(df: pd.DataFrame, vw: pd.Series, rsi_s: pd.Series, side: str) -> int:
    """
    Consecutive closed bars from most-recent where ALL conditions true AT SAME BAR:
      BUY : open > VWAP  AND  close > VWAP  AND  RSI > 50
      SELL: open < VWAP  AND  close < VWAP  AND  RSI < 50
    Returns 1 if only the last bar qualifies (freshest = 1B).
    Streak breaks on first bar that fails any condition.
    """
    n = 0
    for i in range(len(df) - 1, -1, -1):
        v  = vw.iloc[i]
        rv = rsi_s.iloc[i]
        if np.isnan(v) or np.isnan(rv):
            break
        o, c = df["open"].iloc[i], df["close"].iloc[i]
        if side == "BUY":
            ok = (o > v and c > v and rv > 50)
        else:
            ok = (o < v and c < v and rv < 50)
        if ok:
            n += 1
        else:
            break
    return n


# ─── ANALYZE ────────────────────────────────────────────────────

def analyze(symbol: str, df: pd.DataFrame | None) -> dict | None:
    if df is None or len(df) < max(RSI_N + 10, VWAP_N) + 1:
        return None

    # ── closed bars only (signal logic) ─────────────────────────
    cdf    = df.iloc[:-1].reset_index(drop=True)
    rsi_s  = calc_rsi(cdf["close"])
    vwap_s = calc_vwap(cdf)

    lr = rsi_s.iloc[-1]
    lv = vwap_s.iloc[-1]
    lc = cdf["close"].iloc[-1]
    lh = cdf["high"].iloc[-1]
    ll = cdf["low"].iloc[-1]

    if np.isnan(lr) or np.isnan(lv):
        return None

    buy_b  = count_bars(cdf, vwap_s, rsi_s, "BUY")
    sell_b = count_bars(cdf, vwap_s, rsi_s, "SELL")

    if   buy_b  > 0:  sig, bars = "BUY",  buy_b
    elif sell_b > 0:  sig, bars = "SELL", sell_b
    else: return None

    # ── current RSI (live / forming candle) ──────────────────────
    curr_rsi_s = calc_rsi(df["close"])
    curr_rsi   = curr_rsi_s.iloc[-1]
    if np.isnan(curr_rsi):
        curr_rsi = lr          # fallback to last closed bar RSI

    return dict(
        symbol   = symbol,
        price    = lc,
        curr_rsi = round(curr_rsi, 2),
        rsi      = round(lr, 2),
        vwap     = round(lv, 6),
        bars     = bars,
        signal   = sig,
        rng      = round(lh - ll, 6),
    )


# ─── SCAN ENGINE ────────────────────────────────────────────────

async def scan(symbols: list[str]) -> list[dict]:
    results    : list[dict] = []
    done_count : int        = 0
    total                   = len(symbols)
    lock                    = asyncio.Lock()
    batches                 = [symbols[i:i+BATCH] for i in range(0, total, BATCH)]
    n_batches               = len(batches)

    STATUS_FMT = {
        "⏳": "[dim]⏳  Scanning...[/dim]",
        "✅": "[dim]✅  No Signal[/dim]",
        "🟢": "[bold green]🟢  BUY[/bold green]",
        "🔴": "[bold red]🔴  SELL[/bold red]",
        "❌": "[dim]❌  Error[/dim]",
    }

    async with aiohttp.ClientSession() as session:

        for b_idx, batch in enumerate(batches, 1):
            statuses: dict[str, str] = {s: "⏳" for s in batch}
            half = ceil(len(batch) / 2)

            def make_slide() -> Table:
                tbl = Table(
                    title=(
                        f"[bold cyan]◈ BINANCE USDT-M │ {TF.upper()} │ "
                        f"Batch {b_idx}/{n_batches}[/bold cyan]  "
                        f"[dim]({done_count}/{total} done  •  {len(results)} signals found)[/dim]"
                    ),
                    box=box.ROUNDED,
                    border_style="bright_blue",
                    header_style="bold white on grey23",
                    expand=False,
                    min_width=74,
                )
                tbl.add_column("#",      style="dim",   width=4,  no_wrap=True)
                tbl.add_column("Symbol", style="cyan",  width=12, no_wrap=True)
                tbl.add_column("Status", width=20)
                tbl.add_column(" ",      style="dim",   width=1)
                tbl.add_column("#",      style="dim",   width=4,  no_wrap=True)
                tbl.add_column("Symbol", style="cyan",  width=12, no_wrap=True)
                tbl.add_column("Status", width=20)

                left  = batch[:half]
                right = batch[half:]

                for i in range(half):
                    l = left[i]  if i < len(left)  else None
                    r = right[i] if i < len(right) else None
                    tbl.add_row(
                        str(i + 1)                  if l else "",
                        l.replace("USDT", "")       if l else "",
                        STATUS_FMT[statuses[l]]     if l else "",
                        "│",
                        str(i + 1 + half)           if r else "",
                        r.replace("USDT", "")       if r else "",
                        STATUS_FMT[statuses[r]]     if r else "",
                    )
                return tbl

            # ── live batch display ───────────────────────────────
            with Live(make_slide(), console=console, refresh_per_second=8) as live:

                async def process(sym: str) -> None:
                    nonlocal done_count
                    df  = await fetch_klines(session, sym)
                    res = analyze(sym, df)
                    async with lock:
                        done_count += 1
                        if res is None:
                            statuses[sym] = "✅" if df is not None else "❌"
                        elif res["signal"] == "BUY":
                            statuses[sym] = "🟢"
                            results.append(res)
                        else:
                            statuses[sym] = "🔴"
                            results.append(res)
                        live.update(make_slide())

                await asyncio.gather(*[process(s) for s in batch])
                live.update(make_slide())   # ensure final state shown

            await asyncio.sleep(0.3)       # brief breath between batches

    return results


# ─── HTML GENERATOR ─────────────────────────────────────────────

def build_html(results: list[dict]) -> str:
    rows    = sorted(results, key=lambda x: x["bars"])
    ts      = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    buy_c   = sum(1 for r in rows if r["signal"] == "BUY")
    sell_c  = sum(1 for r in rows if r["signal"] == "SELL")
    fresh_c = sum(1 for r in rows if r["bars"] == 1)

    tbody = ""
    for r in rows:
        sc      = "buy" if r["signal"] == "BUY" else "sell"
        be_html = (
            "🟢 1B &nbsp;<span class='fresh'>FRESH</span>"
            if r["bars"] == 1 else f"{r['bars']}B"
        )
        rci = "rsi-ob" if r["rsi"] > 70 else ("rsi-os" if r["rsi"] < 30 else "")
        tbody += f"""
      <tr>
        <td class="sym">{r['symbol']}</td>
        <td class="num">{r['price']:.4f}</td>
        <td class="num {rci}">{r['curr_rsi']}</td>
        <td class="num vd">{r['rsi']}</td>
        <td class="num vd">{r['vwap']:.6f}</td>
        <td class="be">{be_html}</td>
        <td class="num">{r['rng']:.6f}</td>
        <td><span class="{sc}">{r['signal']}</span></td>
      </tr>"""

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1.0">
<title>USDT-M Screener · {ts}</title>
<style>
*{{box-sizing:border-box;margin:0;padding:0}}
:root{{
  --bg:#0d1117;--bg2:#161b22;--bg3:#21262d;--border:#30363d;
  --txt:#c9d1d9;--dim:#8b949e;--blue:#58a6ff;
  --g:#3fb950;--r:#f85149;--o:#f0883e;
}}
body{{background:var(--bg);color:var(--txt);font-family:'Segoe UI',system-ui,sans-serif;padding:28px 32px}}
.hdr{{display:flex;justify-content:space-between;align-items:flex-end;margin-bottom:24px;padding-bottom:16px;border-bottom:1px solid var(--border)}}
.hdr h1{{font-size:1.3rem;color:var(--blue);letter-spacing:.02em;font-weight:700}}
.meta{{font-size:.8rem;color:var(--dim);text-align:right;line-height:1.7}}
.cards{{display:flex;gap:12px;margin-bottom:24px;flex-wrap:wrap}}
.card{{background:var(--bg2);border:1px solid var(--border);border-radius:10px;padding:14px 24px;min-width:110px}}
.lbl{{font-size:.7rem;color:var(--dim);text-transform:uppercase;letter-spacing:.06em}}
.val{{font-size:2rem;font-weight:700;line-height:1.1;margin-top:4px}}
.g{{color:var(--g)}} .r{{color:var(--r)}} .w{{color:var(--txt)}}
table{{width:100%;border-collapse:collapse;background:var(--bg2);border-radius:10px;overflow:hidden;border:1px solid var(--border)}}
thead tr{{background:var(--bg3)}}
th{{padding:11px 16px;text-align:left;font-size:.75rem;text-transform:uppercase;letter-spacing:.06em;color:var(--dim);font-weight:600;cursor:pointer;white-space:nowrap;user-select:none}}
th:hover{{color:var(--blue)}}
td{{padding:10px 16px;border-top:1px solid var(--border);font-size:.88rem;white-space:nowrap}}
tr:hover td{{background:#1c2128}}
.sym{{font-weight:700;color:#e6edf3;font-size:.93rem}}
.num{{font-family:'Consolas',monospace}}
.vd{{color:var(--dim)}}
.rsi-ob{{color:var(--o)!important}} .rsi-os{{color:var(--blue)!important}}
.be{{font-weight:600}}
.fresh{{background:rgba(63,185,80,.15);color:var(--g);border:1px solid rgba(63,185,80,.4);border-radius:4px;padding:1px 7px;font-size:.7rem;font-weight:700;vertical-align:middle}}
.buy{{background:rgba(63,185,80,.12);color:var(--g);border:1px solid rgba(63,185,80,.35);border-radius:5px;padding:3px 10px;font-weight:700;font-size:.82rem;letter-spacing:.04em}}
.sell{{background:rgba(248,81,73,.12);color:var(--r);border:1px solid rgba(248,81,73,.35);border-radius:5px;padding:3px 10px;font-weight:700;font-size:.82rem;letter-spacing:.04em}}
.foot{{margin-top:18px;text-align:center;color:var(--dim);font-size:.78rem;line-height:1.6}}
.sa::after{{content:' ▲'}} .sd::after{{content:' ▼'}}
</style>
</head>
<body>

<div class="hdr">
  <h1>🔍 Binance USDT-M Futures Screener</h1>
  <div class="meta">Generated: {ts}<br>TF: {TF.upper()} &nbsp;·&nbsp; RSI({RSI_N}) &nbsp;·&nbsp; Rolling VWAP({VWAP_N}, HL2)</div>
</div>

<div class="cards">
  <div class="card"><div class="lbl">Total Signals</div><div class="val w">{len(rows)}</div></div>
  <div class="card"><div class="lbl">BUY</div><div class="val g">{buy_c}</div></div>
  <div class="card"><div class="lbl">SELL</div><div class="val r">{sell_c}</div></div>
  <div class="card"><div class="lbl">Fresh (1B)</div><div class="val w">{fresh_c}</div></div>
</div>

<table id="T">
<thead><tr>
  <th onclick="srt(0)">Symbol</th>
  <th onclick="srt(1)">Price</th>
  <th onclick="srt(2)">Curr RSI</th>
  <th onclick="srt(3)">RSI (Signal)</th>
  <th onclick="srt(4)">VWAP</th>
  <th onclick="srt(5)">Bars Elapsed</th>
  <th onclick="srt(6)">H-L Range</th>
  <th onclick="srt(7)">Signal</th>
</tr></thead>
<tbody>{tbody}</tbody>
</table>

<div class="foot">
  Default sort: Bars Elapsed ASC (1B = Freshest signal) &nbsp;·&nbsp; Click headers to re-sort<br>
  Valid bar: Open &amp; Close BOTH above VWAP = BUY &nbsp;·&nbsp; Open &amp; Close BOTH below VWAP = SELL
</div>

<script>
let d={{}};
function srt(c){{
  const T=document.getElementById('T'),hs=T.querySelectorAll('th');
  const asc=!d[c];d={{}};d[c]=asc;
  hs.forEach((h,i)=>h.className=i===c?(asc?'sa':'sd'):'');
  const rows=[...T.tBodies[0].rows];
  rows.sort((a,b)=>{{
    const va=a.cells[c].innerText.replace(/[^0-9.]/g,'');
    const vb=b.cells[c].innerText.replace(/[^0-9.]/g,'');
    const na=parseFloat(va),nb=parseFloat(vb);
    if(!isNaN(na)&&!isNaN(nb))return asc?na-nb:nb-na;
    return asc?a.cells[c].innerText.localeCompare(b.cells[c].innerText)
              :b.cells[c].innerText.localeCompare(a.cells[c].innerText);
  }});
  rows.forEach(r=>T.tBodies[0].appendChild(r));
}}
</script>
</body>
</html>"""


# ─── SETTINGS PROMPT ────────────────────────────────────────────

VALID_TF = ["1m","3m","5m","15m","30m","1h","2h","4h","6h","8h","12h","1d","3d","1w"]

def get_settings() -> tuple[str, int, int]:
    """Interactive on-screen settings selection before scan."""
    from rich.table import Table as _T
    cfg = _T(box=box.ROUNDED, border_style="bright_blue",
             show_header=False, padding=(0, 2), min_width=52)
    cfg.add_column("", style="dim",   width=14)
    cfg.add_column("", style="cyan",  width=16)
    cfg.add_column("", style="dim")
    cfg.add_row("Timeframe",   TF,         f"Options: {', '.join(VALID_TF)}")
    cfg.add_row("RSI Period",  str(RSI_N), "Range  : 2 – 100")
    cfg.add_row("VWAP Period", str(VWAP_N),"Range  : 2 – 500")
    console.print(cfg)
    console.print("[dim]  Press Enter to keep default shown above.\n[/dim]")

    # ── Timeframe ────────────────────────────────────────────────
    while True:
        tf_in = (console.input(f"  [bold]Timeframe[/bold] [dim][{TF}][/dim]: ")
                 .strip().lower() or TF)
        if tf_in in VALID_TF:
            break
        console.print(f"  [red]✗ Invalid TF. Choose from: {', '.join(VALID_TF)}[/red]")

    # ── RSI Period ───────────────────────────────────────────────
    while True:
        rsi_in = console.input(
            f"  [bold]RSI Period[/bold] [dim][{RSI_N}][/dim]: ").strip() or str(RSI_N)
        try:
            rsi_v = int(rsi_in)
            if 2 <= rsi_v <= 100:
                break
            console.print("  [red]✗ Enter a value between 2 and 100[/red]")
        except ValueError:
            console.print("  [red]✗ Enter a number[/red]")

    # ── VWAP Period ──────────────────────────────────────────────
    while True:
        vwap_in = console.input(
            f"  [bold]VWAP Period[/bold] [dim][{VWAP_N}][/dim]: ").strip() or str(VWAP_N)
        try:
            vwap_v = int(vwap_in)
            if 2 <= vwap_v <= 500:
                break
            console.print("  [red]✗ Enter a value between 2 and 500[/red]")
        except ValueError:
            console.print("  [red]✗ Enter a number[/red]")

    return tf_in, rsi_v, vwap_v


# ─── MAIN ───────────────────────────────────────────────────────

async def main() -> None:
    global TF, RSI_N, VWAP_N

    console.print()
    console.rule("[bold cyan]  BINANCE USDT-M FUTURES SCREENER  [/bold cyan]")
    console.print("[dim]  Current defaults shown below — change or press Enter to keep.\n[/dim]")

    TF, RSI_N, VWAP_N = get_settings()

    console.print()
    console.rule("[bold cyan]  SCAN STARTING  [/bold cyan]")
    console.print(
        f"[dim]  TF: {TF.upper()}  │  RSI({RSI_N})  │  "
        f"VWAP({VWAP_N}, HL2)  │  Batch Size: {BATCH}[/dim]\n"
    )

    async with aiohttp.ClientSession() as sess:
        with console.status("[cyan]Fetching USDT-M symbol list...[/cyan]"):
            symbols = await fetch_symbols(sess)

    console.print(f"[green]✓[/green]  [bold]{len(symbols)}[/bold] symbols loaded\n")

    results = await scan(symbols)

    buy_c   = sum(1 for r in results if r["signal"] == "BUY")
    sell_c  = sum(1 for r in results if r["signal"] == "SELL")
    fresh_c = sum(1 for r in results if r["bars"] == 1)

    console.print()
    console.rule("[bold green]  SCAN COMPLETE  [/bold green]")

    st = Table(box=box.ROUNDED, border_style="green", show_header=False, padding=(0, 2))
    st.add_column("", style="dim", width=18)
    st.add_column("")
    st.add_row("Symbols Scanned",  f"[white]{len(symbols)}[/white]")
    st.add_row("Total Signals",    f"[white]{len(results)}[/white]")
    st.add_row("BUY Signals",      f"[bold green]{buy_c}[/bold green]")
    st.add_row("SELL Signals",     f"[bold red]{sell_c}[/bold red]")
    st.add_row("Fresh (1B)",       f"[white]{fresh_c}[/white]")
    console.print(st)

    out = Path(__file__).parent / f"screener_{datetime.now().strftime('%Y%m%d_%H%M%S')}.html"
    out.write_text(build_html(results), encoding="utf-8")
    console.print(f"\n[bold green]✓  HTML saved:[/bold green]  [underline]{out}[/underline]\n")


if __name__ == "__main__":
    asyncio.run(main())
