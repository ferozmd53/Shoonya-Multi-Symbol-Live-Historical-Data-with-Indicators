"""Constant Mirror (daily) SELL scan for every symbol on the workbook sheet `fno_qty`.

The indicator and its settings are copied from nadarya_D_HOUR_5MIN_v10.py (TradingView match):
    CM_LEN = 5, CM_MULT = 1.4, CM_SMOOTH = 1, CM_THRESHOLD = 0.00   (source / reference = daily OPEN)
SELL signal (same rule as the `const_sell` column of that script):
    daily OPEN  <  Constant Mirror value of that daily bar

For each symbol the LATEST daily bar is checked (during market hours that is today's forming bar,
after the close it is today's finished bar). Results go to the sheet CONST_SELL (created if missing):
SELL symbols first, then the rest.

Run:   python constant_mirror_scan.py              one scan, writes the sheet
       python constant_mirror_scan.py --loop 30    repeat every 30 minutes
       python constant_mirror_scan.py --csv        also save CONST_SELL.csv besides the sheet

Needs tvDatafeed (pip install --upgrade --no-cache-dir git+https://github.com/rongardF/tvdatafeed.git).
The Constant Mirror is a running (recursive) value, so it needs the same history as TradingView:
N_BARS = 1000 daily bars, like the original script.
"""
import sys
import time
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd

# ------------------------------------------------------------------ settings
CM_LEN = 5          # Length for SMA and STD
CM_MULT = 1.4       # Upper Band Multiplier
CM_SMOOTH = 1       # Constant Calculation Length
CM_THRESHOLD = 0.00 # Constant Threshold

N_BARS = 1000                 # daily bars requested from TradingView (same as the original script)
EXCHANGE = "NSE"
SOURCE_SHEET = "fno_qty"      # symbols: column A = NSE:XXX-EQ, column B = plain name
OUTPUT_SHEET = "CONST_SELL"
WORKBOOK_NAME = "VII_CLASS.xlsm"
RETRIES = 3
RETRY_WAIT = 2                # seconds (grows: 2, 4, 6)
HEADERS = ["SYMBOL", "Bar date", "Open", "Constant", "Open - Const %", "Signal", "SELL days", "Updated"]


# ------------------------------------------------------------------ indicator (verbatim from the script)
def constant_mirror(df, length=CM_LEN, mult=CM_MULT, smooth_len=CM_SMOOTH, threshold=CM_THRESHOLD):
    """Returns a Series 'constant_mirror' (same index as df). Source/reference = open."""
    src = df["open"]
    real_upper = src.rolling(length).mean() + mult * src.rolling(length).std(ddof=0)
    mirror_raw = 2 * src - real_upper
    smooth = (mirror_raw - mirror_raw.shift(1)).rolling(smooth_len).mean()
    mr, sc = mirror_raw.to_numpy(float), smooth.to_numpy(float)
    cm = np.full(len(df), np.nan)
    for i in range(len(df)):
        prev = cm[i - 1] if i > 0 else np.nan
        if np.isnan(prev):
            cm[i] = mr[i]
        elif not np.isnan(sc[i]) and abs(sc[i]) >= threshold:
            cm[i] = prev + sc[i]
        else:
            cm[i] = prev
    return pd.Series(cm, index=df.index, name="constant_mirror")


def sell_state(daily):
    """Latest-bar result of the SELL rule for one symbol's daily candles (None if too few bars).

    Returns dict: date, open, constant, diff_pct, sell (bool), sell_days (consecutive SELL bars up to now).
    """
    if daily is None or len(daily) < CM_LEN + 2:
        return None
    daily = daily.sort_index()
    cm = constant_mirror(daily)
    # same rounding as the original table (const_value = round(cm, 2))
    const = cm.round(2)
    is_sell = (daily["open"] < const) & const.notna()
    run = 0
    for flag in is_sell.to_numpy()[::-1]:
        if not flag:
            break
        run += 1
    last_open, last_const = float(daily["open"].iloc[-1]), float(const.iloc[-1])
    return {
        "date": pd.Timestamp(daily.index[-1]).normalize(),
        "open": last_open,
        "constant": last_const,
        "diff_pct": (last_open - last_const) / last_const * 100 if last_const else np.nan,
        "sell": bool(is_sell.iloc[-1]),
        "sell_days": run,
    }


# ------------------------------------------------------------------ TradingView data
def _tv_names(name):
    """Candidate TradingView tickers: TV writes M&M as M_M and BAJAJ-AUTO as BAJAJ_AUTO."""
    name = str(name).strip().upper()
    tv = name.replace("&", "_").replace("-", "_")
    return [tv] if tv == name else [tv, name]


def fetch_daily(tv_holder, name, n_bars=N_BARS, exchange=EXCHANGE):
    """Daily candles from TradingView with retry + reconnect, or None."""
    from tvDatafeed import TvDatafeed, Interval
    for ticker in _tv_names(name):
        for attempt in range(1, RETRIES + 1):
            try:
                df = tv_holder[0].get_hist(symbol=ticker, exchange=exchange,
                                           interval=Interval.in_daily, n_bars=n_bars)
            except Exception as exc:
                print(f"  [{ticker}] error: {exc}")
                df = None
            if df is not None and not df.empty:
                return df.drop(columns=["symbol"], errors="ignore").sort_index()
            time.sleep(RETRY_WAIT * attempt)
            try:
                tv_holder[0] = TvDatafeed()          # fresh connection
            except Exception as exc:
                print(f"  reconnect failed: {exc}")
    return None


# ------------------------------------------------------------------ workbook
def _find_workbook_path():
    run_folder = Path(sys.argv[0]).resolve().parent if sys.argv and sys.argv[0] else Path.cwd()
    for p in (run_folder / WORKBOOK_NAME, run_folder / "CLASS_VII" / WORKBOOK_NAME,
              Path.cwd() / WORKBOOK_NAME, Path.cwd() / "CLASS_VII" / WORKBOOK_NAME,
              Path(__file__).resolve().parent / WORKBOOK_NAME):
        if p.is_file():
            return p
    raise FileNotFoundError(f"Excel workbook '{WORKBOOK_NAME}' not found beside the script / in the working folder")


def open_workbook():
    """The already open workbook (engine running) or open it from disk."""
    import xlwings as xw
    try:
        for book in xw.books:
            if book.name.lower() == WORKBOOK_NAME.lower():
                return book
    except Exception:
        pass
    return xw.Book(str(_find_workbook_path()))


def read_symbols(book):
    """[(display 'NSE:XXX-EQ', tv name 'XXX'), ...] from the fno_qty sheet (column A, name from column B)."""
    ws = book.sheets[SOURCE_SHEET]
    last = ws.range("A" + str(ws.cells.last_cell.row)).end("up").row
    values = ws.range(f"A2:B{max(last, 2)}").value
    if values and not isinstance(values[0], list):
        values = [values]
    out, seen = [], set()
    for a, b in values or []:
        a = str(a or "").strip()
        if not a or a in seen:
            continue
        seen.add(a)
        name = str(b or "").strip()
        if not name:                                  # derive from NSE:XXX-EQ
            name = a.rpartition(":")[2]
            name = name[:-3] if name.endswith("-EQ") else name
        out.append((a, name))
    return out


def write_sheet(book, df):
    """Write the result table to OUTPUT_SHEET (created if missing). SELL rows are marked red."""
    names = [s.name for s in book.sheets]
    ws = book.sheets[OUTPUT_SHEET] if OUTPUT_SHEET in names else book.sheets.add(OUTPUT_SHEET, after=book.sheets[-1])
    ws.clear_contents()
    ws.range("A1").value = HEADERS
    hdr = ws.range("A1").resize(1, len(HEADERS))
    hdr.font.bold = True
    hdr.color = (31, 78, 121)
    hdr.font.color = (255, 255, 255)
    if len(df):
        rows = [[r.SYMBOL, r.date.strftime("%d/%m/%Y"), r.open, r.constant,
                 None if pd.isna(r.diff_pct) else round(r.diff_pct, 2),
                 "SELL" if r.sell else "", r.sell_days if r.sell else "", r.updated]
                for r in df.itertuples(index=False)]
        ws.range("A2").value = rows
        body = ws.range("A2").resize(len(rows), len(HEADERS))
        body.color = None
        for i, r in enumerate(df.itertuples(index=False)):
            if r.sell:
                ws.range(f"A{i + 2}").resize(1, len(HEADERS)).color = (255, 199, 206)
    ws.range("J1").value = "SELL symbols"
    ws.range("K1").value = int(df["sell"].sum()) if len(df) else 0
    ws.range("J2").value = "Scanned"
    ws.range("K2").value = len(df)
    ws.range("J3").value = "Rule"
    ws.range("K3").value = f"daily open < Constant Mirror (len {CM_LEN}, mult {CM_MULT}, smooth {CM_SMOOTH}, thr {CM_THRESHOLD})"
    ws.range("J1:J3").font.bold = True
    ws.autofit()


# ------------------------------------------------------------------ scan
def scan(symbols, fetch=None, progress=True):
    """symbols: [(display, tv name)]. Returns DataFrame, SELL rows first. fetch(name) -> daily DataFrame."""
    if fetch is None:
        from tvDatafeed import TvDatafeed
        holder = [TvDatafeed()]
        fetch = lambda name: fetch_daily(holder, name)
    stamp = datetime.now().strftime("%H:%M:%S")
    rows, failed = [], []
    for n, (display, name) in enumerate(symbols, 1):
        st = None
        try:
            st = sell_state(fetch(name))
        except Exception as exc:
            print(f"  [{display}] {type(exc).__name__}: {exc}")
        if st is None:
            failed.append(display)
        else:
            rows.append({"SYMBOL": display, "updated": stamp, **st})
        if progress and (n % 20 == 0 or n == len(symbols)):
            print(f"  scanned {n}/{len(symbols)}  (SELL so far: {sum(r['sell'] for r in rows)})", flush=True)
    cols = ["SYMBOL", "date", "open", "constant", "diff_pct", "sell", "sell_days", "updated"]
    df = pd.DataFrame(rows, columns=cols)
    if len(df):
        df["_order"] = range(len(df))
        # SELL first (newest signals first), then the others in sheet order
        df = df.sort_values(["sell", "sell_days", "_order"], ascending=[False, True, True]).drop(columns="_order")
    if failed:
        print(f"  ⚠️ no data for {len(failed)} symbol(s): {', '.join(failed[:15])}{' …' if len(failed) > 15 else ''}")
    return df.reset_index(drop=True)


def run_once(save_csv=False):
    book = open_workbook()
    symbols = read_symbols(book)
    print(f"📋 {len(symbols)} symbols from sheet '{SOURCE_SHEET}' - Constant Mirror daily scan ...")
    df = scan(symbols)
    sells = df[df["sell"]]["SYMBOL"].tolist() if len(df) else []
    print(f"\n🔻 SELL signal ({len(sells)} of {len(df)}): {', '.join(sells) if sells else 'none'}")
    if save_csv:
        df.to_csv("CONST_SELL.csv", index=False)
    write_sheet(book, df)
    print(f"✅ Sheet '{OUTPUT_SHEET}' updated")
    return df


if __name__ == "__main__":
    args = sys.argv[1:]
    loop_min = None
    if "--loop" in args:
        i = args.index("--loop")
        loop_min = float(args[i + 1]) if i + 1 < len(args) and args[i + 1].replace(".", "", 1).isdigit() else 30.0
    try:
        while True:
            try:
                run_once(save_csv="--csv" in args)
            except KeyboardInterrupt:
                raise
            except Exception as exc:
                print(f"[ERROR] {type(exc).__name__}: {exc}")
                if loop_min is None:
                    raise
            if loop_min is None:
                break
            print(f"⏳ next scan in {loop_min:g} min ...")
            time.sleep(loop_min * 60)
    except KeyboardInterrupt:
        print("\nStopped.")
