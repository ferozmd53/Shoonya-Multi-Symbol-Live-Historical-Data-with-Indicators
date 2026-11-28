#!/usr/bin/env python3
"""
KAGI (single source, default CLOSE) using tvdatafeed. DataFrame output, no plots.

Columns: datetime, open, high, low, close, kagi, kagi_start, direction, extreme, event
  kagi        = end of the current Kagi line (what your Pine plots as the Kagi value)
  kagi_start  = level where the current vertical Kagi line started
Only completed candles are used; saved rows never change, even after restart.

Install:  pip install --upgrade pandas
          pip install --upgrade --force-reinstall git+https://github.com/rongardF/tvdatafeed.git
Run:      python Kagi_TvDatafeed.py          (Ctrl+C to stop)
Saved:    python Kagi_TvDatafeed.py --show
"""

from __future__ import annotations

import sys
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional

import pandas as pd

# ============================== SETTINGS ====================================
SYMBOL = "NIFTY"
EXCHANGE = "NSE"
INTERVAL_NAME = "in_1_minute"     # tvdatafeed Interval attribute
BAR_SECONDS = 60                  # must match INTERVAL_NAME
KAGI_SOURCE = "close"             # "open" | "high" | "low" | "close"
REVERSAL_AMOUNT = 1.0             # price units

TV_USERNAME = None                # None = no login
TV_PASSWORD = None
INITIAL_BARS = 5000
POLL_SECONDS = 5
PRINT_ROWS = 10
OUTPUT_DIR = Path(__file__).resolve().parent / "Kagi_Output"
# ============================================================================

CSV_FILE = OUTPUT_DIR / f"{EXCHANGE}_{SYMBOL}_{INTERVAL_NAME}_Kagi_{KAGI_SOURCE}_R{str(REVERSAL_AMOUNT).replace('.', 'p')}.csv"
DISPLAY_COLS = ["datetime", "open", "high", "low", "close", "kagi", "kagi_start", "kagi_chart", "direction", "event"]


def kagi_step(state: Optional[list], price: float, rev: float):
    """state = [kagi, extreme, direction(1/-1), start]. Same extreme logic as your Real Kagi Pine code."""
    if state is None:
        return [price, price, 1, price], "INITIALIZED"
    kagi, extreme, direction, start = state
    if direction == 1:
        extreme = max(extreme, price)
        if price <= extreme - rev:
            return [price, price, -1, extreme], "REVERSAL_DOWN"     # new line starts at old high
        return [extreme, extreme, 1, start], "UP"
    extreme = min(extreme, price)
    if price >= extreme + rev:
        return [price, price, 1, extreme], "REVERSAL_UP"            # new line starts at old low
    return [extreme, extreme, -1, start], "DOWN"


def state_from_row(row: pd.Series) -> list:
    return [float(row["kagi"]), float(row["extreme"]),
            1 if row["direction"] == "UP" else -1, float(row["kagi_start"])]


def process_new_bars(raw: pd.DataFrame, state: Optional[list], last_dt, now: datetime):
    """Returns (new_rows_df, state, last_dt). Skips committed candles and the forming candle."""
    rows = []
    for dt, r in raw.sort_index().iterrows():
        if last_dt is not None and dt <= last_dt:
            continue
        if dt + timedelta(seconds=BAR_SECONDS) > now:
            continue
        state, event = kagi_step(state, float(r[KAGI_SOURCE]), REVERSAL_AMOUNT)
        rows.append({
            "datetime": dt,
            "open": float(r["open"]), "high": float(r["high"]),
            "low": float(r["low"]), "close": float(r["close"]),
            "volume": float(r["volume"]) if "volume" in r and pd.notna(r["volume"]) else None,
            "kagi": state[0], "kagi_start": state[3],
            "direction": "UP" if state[2] == 1 else "DOWN",
            "extreme": state[1], "event": event,
        })
        last_dt = dt
    return pd.DataFrame(rows), state, last_dt


def add_chart_like(df: pd.DataFrame) -> pd.DataFrame:
    """
    kagi_chart = the value TradingView's plot shows: the OPEN of the Kagi line before the
    line TradingView considers 'current'. TradingView stamps a Kagi line at its LAST candle,
    so on a candle that is not the last of its line the chart still shows the previous line.
    This needs hindsight: the last candle of a line is only known once the next line starts,
    so that row is corrected one candle later (this is TradingView's own repaint).
    The newest row is treated as the last candle of its line.
    """
    df = df.copy()
    line = df["event"].astype(str).str.startswith("REVERSAL").cumsum()
    line_open = df.groupby(line)["kagi_start"].first()
    is_last = line != line.shift(-1)                  # last candle of its line (newest row = True)
    shown = line.where(is_last, line - 1)             # Kagi line TradingView is showing at this candle
    df["kagi_chart"] = (shown - 1).map(line_open)     # its previous line's open
    return df


def load_kagi_dataframe(path: Path = CSV_FILE) -> pd.DataFrame:
    return add_chart_like(pd.read_csv(path, parse_dates=["datetime"]))


def fetch_bars(tv, interval, n_bars: int, retries: int = 3) -> Optional[pd.DataFrame]:
    for attempt in range(retries):
        try:
            df = tv.get_hist(symbol=SYMBOL, exchange=EXCHANGE, interval=interval, n_bars=n_bars)
            if df is not None and len(df):
                return df
        except Exception as exc:
            print(f"[DATA] get_hist error ({type(exc).__name__}: {exc}); retry {attempt + 1}/{retries}")
        time.sleep(2)
    return None


def show(df: pd.DataFrame, rows: int = PRINT_ROWS) -> None:
    with pd.option_context("display.width", 250, "display.max_columns", 40,
                           "display.float_format", "{:.2f}".format):
        print(add_chart_like(df)[DISPLAY_COLS].tail(rows).to_string(index=False), flush=True)


def main() -> None:
    from tvDatafeed import TvDatafeed, Interval
    interval = getattr(Interval, INTERVAL_NAME)
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    master = pd.DataFrame()
    state: Optional[list] = None
    last_dt = None
    if CSV_FILE.exists() and CSV_FILE.stat().st_size > 0:
        master = load_kagi_dataframe()
        last_dt = master["datetime"].iloc[-1]
        state = state_from_row(master.iloc[-1])
        print(f"[STATE] Loaded {len(master)} saved rows; last candle {last_dt}")

    tv = TvDatafeed(TV_USERNAME, TV_PASSWORD) if TV_USERNAME else TvDatafeed()
    print(f"KAGI({KAGI_SOURCE}) | {EXCHANGE}:{SYMBOL} | {INTERVAL_NAME} | reversal {REVERSAL_AMOUNT:g}\nCSV: {CSV_FILE}")

    while True:
        try:
            now = datetime.now()
            if last_dt is None:
                n = INITIAL_BARS
            else:
                missing = int((now - last_dt.to_pydatetime()).total_seconds() // BAR_SECONDS)
                n = max(5, min(INITIAL_BARS, missing + 5))
            raw = fetch_bars(tv, interval, n)
            if raw is not None:
                new_rows, state, last_dt = process_new_bars(raw, state, last_dt, now)
                if len(new_rows):
                    master = pd.concat([master, new_rows], ignore_index=True)
                    master.to_csv(CSV_FILE, index=False)
                    show(master)
        except KeyboardInterrupt:
            raise
        except Exception as exc:
            print(f"[ERROR] {type(exc).__name__}: {exc}")
        time.sleep(POLL_SECONDS)


if __name__ == "__main__":
    if "--show" in sys.argv:
        show(load_kagi_dataframe(), 30)
        sys.exit(0)
    try:
        main()
    except KeyboardInterrupt:
        print("\n[STOP] Stopped. Saved rows are in the CSV.")
