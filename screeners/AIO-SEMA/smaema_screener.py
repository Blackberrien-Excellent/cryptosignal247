"""
BINANCE FUTURES AIO-DUAL CHANNELS & LINE (AIO-DC&L) SCREENER
100% Exact Replication of TradingView Indicator (SMAEMA.txt)
Maintained by Ghazi Abbas Haider
"""

import sys
import os
import argparse
import asyncio

# Ensure current folder is in path
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)

from aio_dcl_screener import run_scan

def main():
    parser = argparse.ArgumentParser(description="Binance Futures AIO-DC&L (SMA/EMA & VWAP Channel) Screener")
    parser.add_argument('--tf', default='15m', help="Timeframe (15m, 30m, 1h, 4h, 1d, 1w)")
    parser.add_argument('--ma-type', default='EMA', choices=['EMA', 'SMA', 'None'], help="Moving Average Type (Default: EMA)")
    parser.add_argument('--ma-len', type=int, default=240, help="MA Length / Period (Default: 240)")
    parser.add_argument('--show-ma-mid-line', action='store_true', default=True, help="MA Mid Line toggle (triggers on maMid instead of channel)")
    parser.add_argument('--vwap-mode', default='VWAP', choices=['VWAP', 'CVWAP', 'None'], help="VWAP Mode (Default: VWAP)")
    parser.add_argument('--vwap-len', type=int, default=48, help="VWAP Length (Default: 48)")
    parser.add_argument('--filter', default='all', choices=['all', 'fresh', 'buy', 'sell', 'dual', 'regime'], help="Filter mode")

    # If run interactively without CLI args
    if len(sys.argv) == 1:
        print("==============================================================================")
        print("              BINANCE FUTURES AIO-DC&L CHANNEL SCREENER")
        print("              (Exact TradingView Pine Script Indicator Logic)")
        print("==============================================================================")
        print("  [1] 15m Timeframe (Scalping)")
        print("  [2] 30m Timeframe (Intraday)")
        print("  [3] 1h  Timeframe (Swing - Recommended)")
        print("  [4] 4h  Timeframe (Trend)")
        print("  [5] 1d  Timeframe (Daily Macro)")
        print("  [6] 1w  Timeframe (Weekly Position)")
        try:
            c = input("Select Timeframe [1-6] (Default 3): ").strip()
        except (KeyboardInterrupt, EOFError):
            return
        tf_map = {'1': '15m', '2': '30m', '3': '1h', '4': '4h', '5': '1d', '6': '1w'}
        timeframe = tf_map.get(c, '1h')

        print("\n  MA Mid Line Mode (hides channel, triggers on maMid):")
        print("  [1] OFF (Standard Channel High/Low breaks - Default)")
        print("  [2] ON  (MA Mid Line breaks)")
        try:
            m_mid = input("Select Option [1-2] (Default 1): ").strip()
        except (KeyboardInterrupt, EOFError):
            return
        show_ma_mid_line = True if m_mid == '2' else False

        asyncio.run(run_scan(
            timeframe=timeframe,
            ma_type='EMA',
            ma_len=240,
            show_ma_mid_line=True,
            vwap_mode='VWAP',
            vwap_len=48,
            filter_mode='all'
        ))
        return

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
