"""
AIO-DC&L 24/7 Automated Background Scanner Loop
Automatically triggers a full scan every 15 minutes aligned to candle close,
keeping smaema_latest_report.html & aio_dcl_latest_report.html permanently live!
"""

import asyncio
import time
import os
import sys
from datetime import datetime, timezone, timedelta

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)

from aio_dcl_screener import run_scan

INTERVAL_MINUTES = 15

def get_seconds_until_next_candle(interval_min=15):
    """Calculates remaining seconds until the next candle close (e.g. :00, :15, :30, :45)."""
    now = datetime.now()
    total_seconds = now.minute * 60 + now.second
    interval_seconds = interval_min * 60
    rem = interval_seconds - (total_seconds % interval_seconds)
    # Add a buffer of 3 seconds for candle to settle on exchange
    return max(5, rem + 3)

async def auto_loop(timeframe='15m', ma_type='EMA', ma_len=240, show_ma_mid_line=True, vwap_mode='VWAP', vwap_len=48):
    print("=" * 78)
    print("       AIO-DC&L 24/7 AUTOMATED CONTINUOUS SCANNER")
    print(f"       Interval: Every {timeframe.upper()} Candle | Auto-Sync Mode")
    print("=" * 78)
    
    # Run initial scan immediately on startup
    print("\n[+] Running initial startup scan...")
    try:
        await run_scan(
            timeframe=timeframe,
            ma_type=ma_type,
            ma_len=ma_len,
            show_ma_mid_line=show_ma_mid_line,
            vwap_mode=vwap_mode,
            vwap_len=vwap_len,
            filter_mode='all'
        )
    except Exception as e:
        print(f"[!] Initial scan error: {e}")

    # Continuous loop
    scan_count = 1
    while True:
        wait_sec = get_seconds_until_next_candle(INTERVAL_MINUTES)
        next_run = datetime.now() + timedelta(seconds=wait_sec)
        print(f"\n[⏳] Next scan scheduled at: {next_run.strftime('%I:%M:%S %p')} (in {wait_sec//60}m {wait_sec%60}s)...")
        
        await asyncio.sleep(wait_sec)
        
        scan_count += 1
        now_str = datetime.now().strftime('%I:%M:%S %p')
        print(f"\n==============================================================================")
        print(f"  [RUN #{scan_count}] Executing Scheduled {timeframe.upper()} Scan at {now_str}")
        print(f"==============================================================================")
        
        try:
            await run_scan(
                timeframe=timeframe,
                ma_type=ma_type,
                ma_len=ma_len,
                show_ma_mid_line=show_ma_mid_line,
                vwap_mode=vwap_mode,
                vwap_len=vwap_len,
                filter_mode='all'
            )
            print(f"[✓] Run #{scan_count} finished successfully! HTML reports updated.")
        except Exception as e:
            print(f"[!] Error in scan run #{scan_count}: {e}")
            await asyncio.sleep(10)

def main():
    try:
        asyncio.run(auto_loop())
    except KeyboardInterrupt:
        print("\n[!] Auto-scanner stopped by user.")

if __name__ == '__main__':
    main()

