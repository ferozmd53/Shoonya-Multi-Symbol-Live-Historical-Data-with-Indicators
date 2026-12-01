
import time
import datetime as dt
import traceback
import numpy as np
import pandas as pd
from tvDatafeed import TvDatafeed, Interval

# ------------------------------------------------------------------ settings
H = 3.0            # Bandwidth
MULT = 1.0         # multok
SIDE = "BOTH"      # "BUY", "SELL" or "BOTH" -> which Nadaraya side(s) the table shows
SRC = "open"       # Pine: input(open, 'Source')
REPAINT = True     # Pine: Repainting Smoothing
WINDOW = 500       # Pine uses 500 bars (0..499)
SL_LOOKBACK = 2    # SL = low of the 5-min candle this many bars before the signal candle
ENTRY_SRC = "open"  # buy price = this field of the 5-min signal candle

SYMBOL = "NIFTY"#"BANKNIFTY"
EXCHANGE = "NSE"
N_BARS = 1000

# Constant Mirror (daily) settings
CM_LEN = 5          # Length for SMA and STD
CM_MULT = 1.4       # Upper Band Multiplier
CM_SMOOTH = 1       # Constant Calculation Length
CM_THRESHOLD = 0.00 # Constant Threshold

TIMEFRAMES = {
    "5min": Interval.in_5_minute,
    "1hour": Interval.in_1_hour,
}


# ------------------------------------------------------------------ math
def gauss(x, h):
    return np.exp(-(np.power(x, 2) / (h * h * 2)))


def nwe_repaint(df, src=SRC, h=H, mult=MULT, window=WINDOW):
    """
    Pine 'repainting' mode: computed on the last bar only, over the last
    `window` bars (two-sided Gaussian kernel). Bars older than the window = NaN.
    """
    out = df.copy()
    for c in ("nwe", "upper", "lower"):
        out[c] = np.nan
    out["buy"] = False    # Pine green  ▲ (src crosses below lower)
    out["sell"] = False   # Pine red    ▼ (src crosses above upper)

    N = min(window, len(df))
    if N < 3:
        return out

    s = df[src].to_numpy(dtype=float)[-N:][::-1]      # s[0] = latest bar (Pine src[0])
    idx = np.arange(N)
    W = gauss(idx[:, None] - idx[None, :], h)         # W[i, j] = gauss(i - j)
    nwe = (W @ s) / W.sum(axis=1)                     # nwe[i] = bar i bars back

    sae = np.abs(s - nwe).sum() / (N - 1) * mult      # Pine divides by min(499, n-1)
    upper = nwe + sae
    lower = nwe - sae

    # back to chronological order
    s_c, nwe_c = s[::-1], nwe[::-1]
    up_c, lo_c = upper[::-1], lower[::-1]
    prev = np.roll(s_c, 1)                            # Pine src[i+1] (older bar)
    prev[0] = np.nan

    sell = (s_c > up_c) & (prev < up_c)
    buy = (s_c < lo_c) & (prev > lo_c)

    tail = out.index[-N:]
    out.loc[tail, "nwe"] = nwe_c
    out.loc[tail, "upper"] = up_c
    out.loc[tail, "lower"] = lo_c
    out.loc[tail, "sell"] = sell
    out.loc[tail, "buy"] = buy
    return out


def nwe_endpoint(df, src=SRC, h=H, mult=MULT, window=WINDOW):
    """
    Pine non-repainting mode: one-sided (endpoint) Gaussian kernel, history
    never changes. Signals = ta.crossunder/crossover of CLOSE vs the bands.
    """
    out = df.copy()
    s = df[src].to_numpy(dtype=float)
    coefs = gauss(np.arange(window), h)
    den = coefs.sum()

    # out[t] = sum_k src[t-k] * coefs[k] / den  (NaN until `window` bars exist)
    conv = np.convolve(s, coefs, mode="full")[: len(s)] / den
    conv[: window - 1] = np.nan
    nwe = pd.Series(conv, index=df.index)

    mae = (df[src] - nwe).abs().rolling(window - 1).mean() * mult   # ta.sma(..., 499)
    upper = nwe + mae
    lower = nwe - mae

    c = df["close"]
    out["nwe"], out["upper"], out["lower"] = nwe, upper, lower
    out["buy"] = (c < lower) & (c.shift(1) >= lower.shift(1))     # crossunder(close, lower) -> ▲
    out["sell"] = (c > upper) & (c.shift(1) <= upper.shift(1))    # crossover(close, upper)  -> ▼
    return out


def compute_nwe(df, repaint=REPAINT, **kw):
    return nwe_repaint(df, **kw) if repaint else nwe_endpoint(df, **kw)


# ------------------------------------------------------------------ CONSTANT MIRROR (Pine "Constant")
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


# ------------------------------------------------------------------ 5-MIN BUY TABLE
def build_5m_buys(df_1h, m5, df_1d=None, df_15=None, repaint=REPAINT, sl_lookback=SL_LOOKBACK,
                  entry_src=ENTRY_SRC, side=SIDE):
    """
    ONE DataFrame: only the 5-min signal rows for `side` ("BUY" or "SELL").
        BUY : stop = LOW  of the 5-min candle `sl_lookback` bars before, trigger = stop < enter
        SELL: stop = HIGH of the 5-min candle `sl_lookback` bars before, trigger = stop > enter
    Nadaraya flags (5M / 15M / hourly / daily) follow the side.  Constant Mirror columns are unchanged.
    """
    side = side.upper()
    sell = side == "SELL"
    flag = "sell" if sell else "buy"          # Nadaraya signal column used on every timeframe
    tag = side                                 # text shown in the table

    h = compute_nwe(df_1h, repaint=repaint)
    m = compute_nwe(m5, repaint=repaint)
    m["entry"] = m[entry_src]
    m["ENTRY"] = m["high" if sell else "low"].shift(sl_lookback)
    m["SL"] = (m["ENTRY"] > m["entry"]) if sell else (m["ENTRY"] < m["entry"])

    hh = h[[flag, "open"]].reset_index()
    hh.columns = ["h_start", "h_sig", "h_open"]
    mr = m.reset_index()
    tcol = mr.columns[0]
    mr = pd.merge_asof(mr.sort_values(tcol), hh.sort_values("h_start"),
                       left_on=tcol, right_on="h_start",
                       direction="backward", tolerance=pd.Timedelta(hours=1))
    mr["h_sig"] = mr["h_sig"].fillna(False).astype(bool)
    mr = mr.rename(columns={"h_start": "h_time"})   # start time of the hourly bar
    if df_15 is not None:
        q = compute_nwe(df_15, repaint=repaint)
        if sell:
            q["prev_x"] = q["high"].shift(1)                  # SL = previous 15-min candle high
            qq = q[[flag, "open", "high", "prev_x"]].reset_index()
        else:
            q["prev_x"] = q["low"].shift(1)                   # SL = previous 15-min candle low
            qq = q[[flag, "open", "low", "prev_x"]].reset_index()
        qq.columns = ["m15_time", "m15_sig", "m15_open", "m15_x", "m15_prev_x"]
        mr = pd.merge_asof(mr.sort_values(tcol), qq.sort_values("m15_time"),
                           left_on=tcol, right_on="m15_time",
                           direction="backward", tolerance=pd.Timedelta(minutes=15))
        mr["m15_sig"] = mr["m15_sig"].fillna(False).astype(bool)
        if sell:
            mr["m15_cond"] = mr["m15_sig"] & (mr["m15_x"] < mr["m15_prev_x"])      # 15-min SELL candle, high < prev high
            mr["m15_open_cond"] = mr["m15_open"] < mr["m15_prev_x"]
        else:
            mr["m15_cond"] = mr["m15_sig"] & (mr["m15_x"] > mr["m15_prev_x"])      # 15-min BUY candle, low > prev low
            mr["m15_open_cond"] = mr["m15_open"] > mr["m15_prev_x"]
        mr["m15_ok"] = mr["m15_cond"] & mr["m15_open_cond"]
    if df_1d is not None:
        d = compute_nwe(df_1d, repaint=repaint)
        d.index = pd.to_datetime(d.index).normalize()
        d = d[~d.index.duplicated(keep="last")]
        key = mr[tcol].dt.normalize()
        mr["d_sig"] = key.map(d[flag]).fillna(False).astype(bool)
        mr["d_open"] = key.map(d["open"])
        mr["d_time"] = key.where(key.isin(d.index))      # date of the daily bar
        # ---- Constant Mirror on the DAILY bars (unchanged, same for both sides)
        cmv = constant_mirror(df_1d.sort_index())
        cmv.index = pd.to_datetime(cmv.index).normalize()
        cmv = cmv[~cmv.index.duplicated(keep="last")]
        mr["const_time"] = key.where(key.isin(cmv.index))          # datetime of the daily bar
        mr["const_value"] = key.map(cmv).round(2)                  # constant value of that bar
        mr["const_sell"] = np.where(mr["d_open"] < mr["const_value"], "SELL", "")   # daily open < constant
    m = mr.set_index(tcol)
    m.index.name = m5.index.name

    # signal = 5-min signal OR 15-min signal (15-min shown on the FIRST 5-min row of that 15-min candle)
    if df_15 is not None:
        first15 = m["m15_sig"] & (m.index == m["m15_time"].values)
    else:
        first15 = pd.Series(False, index=m.index)
    m5s = m[flag]
    m["signal"] = np.where(m5s & first15, "5M+15M", np.where(m5s, "5M", np.where(first15, "15M", "")))

    lo = "high" if sell else "low"
    ren = {"entry": "ENTER", "ENTRY": "stop", "SL": "trigger",
           "m15_sig": f"m15_{flag}", "m15_x": f"m15_{lo}", "m15_prev_x": f"m15_prev_{lo}",
           "m15_cond": f"m15_{lo}_{'lt' if sell else 'gt'}_prev_{lo}",
           "h_sig": f"h_{flag}", "d_sig": f"d_{flag}"}
    order = (["entry", "ENTRY", "SL"]
             + ["m15_sig", "m15_time", "m15_open", "m15_prev_x", "m15_cond"]
             + ["h_sig", "h_time", "h_open"]
             + ["d_sig", "d_time", "d_open", "const_time", "const_value", "const_sell"])
    cols = [c for c in order if c in m.columns]
    out = m[m["signal"] != ""][cols].copy()
    for c in out.select_dtypes(include="bool").columns:     # TRUE -> "BUY"/"SELL", FALSE -> blank
        out[c] = np.where(out[c], tag, "")
    out = out.rename(columns=ren)
    return out


def build_signals(df_1h, m5, df_1d=None, df_15=None, side=SIDE, repaint=REPAINT, **kw):
    """BUY, SELL or BOTH. BOTH = buy rows + sell rows in ONE table with a 'side' column.
    In BOTH mode EVERY row shows the Nadaraya state of the 15M / hourly / daily bar for BOTH
    sides (m15_buy, m15_sell, h_buy, h_sell, d_buy, d_sell), so a blank never hides the other side."""
    side = side.upper()
    if side in ("BUY", "SELL"):
        return build_5m_buys(df_1h, m5, df_1d, df_15, side=side, repaint=repaint, **kw)
    generic = {"m15_low_gt_prev_low": "m15_cond", "m15_high_lt_prev_high": "m15_cond",
               "m15_prev_low": "m15_prev_ref", "m15_prev_high": "m15_prev_ref"}
    drop = ["m15_buy", "m15_sell", "h_buy", "h_sell", "d_buy", "d_sell"]
    parts = []
    for sd in ("BUY", "SELL"):
        t = build_5m_buys(df_1h, m5, df_1d, df_15, side=sd, repaint=repaint, **kw)
        t = t.rename(columns=generic).drop(columns=drop, errors="ignore")
        t.insert(0, "side", sd)
        parts.append(t)
    out = pd.concat(parts).sort_index(kind="stable")

    o = out.reset_index()
    tcol = o.columns[0]
    lab = lambda x: np.where(x.fillna(False).astype(bool), "X", "")

    def asof(o, df, tf, tol, pre):
        n = compute_nwe(df, repaint=repaint)[["buy", "sell"]].reset_index()
        n.columns = [pre + "_t", pre + "_buy", pre + "_sell"]
        o = pd.merge_asof(o.sort_values(tcol), n.sort_values(pre + "_t"), left_on=tcol,
                          right_on=pre + "_t", direction="backward", tolerance=tol)
        return o.drop(columns=[pre + "_t"])

    o = asof(o, df_1h, "1h", pd.Timedelta(hours=1), "h")
    if df_15 is not None:
        o = asof(o, df_15, "15m", pd.Timedelta(minutes=15), "m15")
    if df_1d is not None:
        d = compute_nwe(df_1d, repaint=repaint)
        d.index = pd.to_datetime(d.index).normalize()
        d = d[~d.index.duplicated(keep="last")]
        key = o[tcol].dt.normalize()
        o["d_buy"], o["d_sell"] = key.map(d["buy"]), key.map(d["sell"])
    for c in ("m15", "h", "d"):
        if c + "_buy" in o:
            o[c + "_buy"] = np.where(o[c + "_buy"].fillna(False).astype(bool), "BUY", "")
            o[c + "_sell"] = np.where(o[c + "_sell"].fillna(False).astype(bool), "SELL", "")
    order = ["side", "ENTER", "stop", "trigger", "m15_buy", "m15_sell", "m15_time", "m15_open",
             "m15_prev_ref", "m15_cond", "h_buy", "h_sell", "h_time", "h_open",
             "d_buy", "d_sell", "d_time", "d_open", "const_time", "const_value", "const_sell"]
    o = o[[tcol] + [c for c in order if c in o.columns]].set_index(tcol).sort_index(kind="stable")
    o.index.name = out.index.name
    return o


# ------------------------------------------------------------------ LIVE + RETRY
LIVE = True            # False = run once and exit
LIVE_DELAY_SEC = 5     # wait this many seconds after each 5-min candle closes
RETRIES = 5            # retries per timeframe when TradingView drops the connection
RETRY_WAIT = 3         # seconds (grows: 3, 6, 9 ...)


def fetch(tv_holder, interval, n_bars, name):
    """get_hist with retry + reconnect. Returns DataFrame or None."""
    for attempt in range(1, RETRIES + 1):
        try:
            df = tv_holder[0].get_hist(symbol=SYMBOL, exchange=EXCHANGE,
                                       interval=interval, n_bars=n_bars)
        except Exception as e:
            print(f"  [{name}] error: {e}")
            df = None
        if df is not None and not df.empty:
            return df.drop(columns=["symbol"], errors="ignore").sort_index()
        print(f"  [{name}] no data, retry {attempt}/{RETRIES} ...")
        time.sleep(RETRY_WAIT * attempt)
        try:
            tv_holder[0] = TvDatafeed()          # fresh connection
        except Exception as e:
            print(f"  reconnect failed: {e}")
    print(f"  [{name}] FAILED after {RETRIES} retries")
    return None


def run_once(tv_holder):
    raw_1h = fetch(tv_holder, Interval.in_1_hour, N_BARS, "1H")
    raw_5m = fetch(tv_holder, Interval.in_5_minute, 5000, "5M")
    if raw_1h is None or raw_5m is None:        # these two are required
        return None
    raw_1d = fetch(tv_holder, Interval.in_daily, N_BARS, "1D")        # optional
    raw_15 = fetch(tv_holder, Interval.in_15_minute, 5000, "15M")     # optional
    if raw_1d is None:
        print("  (daily missing this cycle, columns skipped)")
    if raw_15 is None:
        print("  (15-min missing this cycle, columns skipped)")
    return build_signals(raw_1h, raw_5m, raw_1d, df_15=raw_15)


def sleep_to_next_5m():
    now = dt.datetime.now()
    nxt = now.replace(second=0, microsecond=0) + dt.timedelta(minutes=5 - now.minute % 5)
    wake = nxt + dt.timedelta(seconds=LIVE_DELAY_SEC)
    time.sleep(max(1, (wake - now).total_seconds()))


# ------------------------------------------------------------------ run
if __name__ == "__main__":
    pd.set_option("display.width", 250)
    pd.set_option("display.max_columns", 30)

    tv_holder = [TvDatafeed()]
    last_idx = None
    try:
        while True:
            print(f"\n===== {dt.datetime.now():%Y-%m-%d %H:%M:%S}  {SYMBOL} =====")
            try:
                df_buys = run_once(tv_holder)
                if df_buys is None:
                    print("Data fetch failed, will try again next cycle.")
                else:
                    print(df_buys.tail(10))
                    df_buys.to_csv(f"{SYMBOL}_5m_{SIDE.lower()}.csv")
                    if last_idx is not None:
                        new = df_buys[df_buys.index > last_idx]
                        if len(new):
                            print("\n*** NEW SIGNAL ***")
                            print(new)
                    if len(df_buys):
                        last_idx = df_buys.index.max()
            except Exception:
                traceback.print_exc()
                print("Error this cycle, will try again next cycle.")
            if not LIVE:
                break
            sleep_to_next_5m()
    except KeyboardInterrupt:
        print("\nStopped.")
