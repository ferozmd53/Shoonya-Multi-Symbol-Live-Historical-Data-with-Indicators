"""
Nadaraya-Watson Envelope (LuxAlgo Pine v5 port) using tvDatafeed.
Timeframes: 5 min and 1 hour, results returned as pandas DataFrames.

Install:
    pip install --upgrade --no-cache-dir git+https://github.com/rongardF/tvdatafeed.git
    pip install pandas numpy
"""
import numpy as np
import pandas as pd
from tvDatafeed import TvDatafeed, Interval

# ------------------------------------------------------------------ settings
H = 3.0            # Bandwidth
MULT = 1.0         # multok
SRC = "open"       # Pine: input(open, 'Source')
REPAINT = True     # Pine: Repainting Smoothing
WINDOW = 500       # Pine uses 500 bars (0..499)
SL_LOOKBACK = 2    # SL = low of the 5-min candle this many bars before the signal candle
ENTRY_SRC = "open"  # buy price = this field of the 5-min signal candle

SYMBOL = "ASHOKLEY"#"BANKNIFTY"
EXCHANGE = "NSE"
N_BARS = 1000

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


# ------------------------------------------------------------------ 5-MIN BUY TABLE
def build_5m_buys(df_1h, m5, df_1d=None, df_15=None, repaint=REPAINT, sl_lookback=SL_LOOKBACK, entry_src=ENTRY_SRC):
    """
    ONE DataFrame: only the 5-min BUY rows, each row has
        entry          buy price (ENTRY_SRC of the 5-min buy candle)
        ENTRY         low of the 5-min candle `sl_lookback` bars BEFORE the buy candle
        SL ENTRY < entry
        h_buy          True if the hourly bar containing this candle is an hourly BUY
    """
    h = compute_nwe(df_1h, repaint=repaint)
    m = compute_nwe(m5, repaint=repaint)
    m["entry"] = m[entry_src]
    m["ENTRY"] = m["low"].shift(sl_lookback)
    m["SL"] = m["ENTRY"] < m["entry"]

    hh = h[["buy", "open"]].reset_index()
    hh.columns = ["h_start", "h_buy", "h_open"]
    mr = m.reset_index()
    tcol = mr.columns[0]
    mr = pd.merge_asof(mr.sort_values(tcol), hh.sort_values("h_start"),
                       left_on=tcol, right_on="h_start",
                       direction="backward", tolerance=pd.Timedelta(hours=1))
    mr["h_buy"] = mr["h_buy"].fillna(False).astype(bool)
    mr = mr.rename(columns={"h_start": "h_time"})   # start time of the hourly bar
    if df_15 is not None:
        q = compute_nwe(df_15, repaint=repaint)
        q["prev_low"] = q["low"].shift(1)                 # SL = previous 15-min candle low
        qq = q[["buy", "open", "low", "prev_low"]].reset_index()
        qq.columns = ["m15_time", "m15_buy", "m15_open", "m15_low", "m15_prev_low"]
        mr = pd.merge_asof(mr.sort_values(tcol), qq.sort_values("m15_time"),
                           left_on=tcol, right_on="m15_time",
                           direction="backward", tolerance=pd.Timedelta(minutes=15))
        mr["m15_buy"] = mr["m15_buy"].fillna(False).astype(bool)
        mr["m15_low_gt_prev_low"] = mr["m15_buy"] & (mr["m15_low"] > mr["m15_prev_low"])   # TRUE only on a 15-min BUY candle
        mr["m15_open_gt_prev_low"] = mr["m15_open"] > mr["m15_prev_low"]
        mr["m15_ok"] = mr["m15_low_gt_prev_low"] & mr["m15_open_gt_prev_low"]
    if df_1d is not None:
        d = compute_nwe(df_1d, repaint=repaint)
        d.index = pd.to_datetime(d.index).normalize()
        d = d[~d.index.duplicated(keep="last")]
        key = mr[tcol].dt.normalize()
        mr["d_buy"] = key.map(d["buy"]).fillna(False).astype(bool)
        mr["d_open"] = key.map(d["open"])
        mr["d_time"] = key.where(key.isin(d.index))      # date of the daily bar
    m = mr.set_index(tcol)
    m.index.name = m5.index.name

    cols = ["entry", "ENTRY", "SL", "h_buy", "h_time", "h_open"]
    if df_1d is not None:
        cols += ["d_buy", "d_time", "d_open"]
    if df_15 is not None:
        cols += ["m15_buy", "m15_time", "m15_open", "m15_prev_low",
                 "m15_low_gt_prev_low"]
    # signal = 5-min buy  OR  15-min buy (15-min buy shown on the FIRST 5-min row of that 15-min candle)
    if df_15 is not None:
        first15 = m["m15_buy"] & (m.index == m["m15_time"].values)
    else:
        first15 = pd.Series(False, index=m.index)
    m5b = m["buy"]
    m["signal"] = np.where(m5b & first15, "5M+15M", np.where(m5b, "5M", np.where(first15, "15M", "")))
    order = (["entry", "ENTRY", "SL"]
             + ["m15_buy", "m15_time", "m15_open", "m15_prev_low", "m15_low_gt_prev_low"]
             + ["h_buy", "h_time", "h_open"]
             + ["d_buy", "d_time", "d_open"])
    cols = [c for c in order if c in cols]
    out = m[m["signal"] != ""][cols].copy()
    for c in out.select_dtypes(include="bool").columns:     # TRUE -> "BUY", FALSE -> blank
        out[c] = np.where(out[c], "BUY", "")
    out = out.rename(columns={"entry": "ENTER", "ENTRY": "stop", "SL": "trigger"})
    return out


# ------------------------------------------------------------------ run
if __name__ == "__main__":
    pd.set_option("display.width", 250)
    pd.set_option("display.max_columns", 30)

    tv = TvDatafeed()
    raw_1h = tv.get_hist(symbol=SYMBOL, exchange=EXCHANGE,
                         interval=Interval.in_1_hour, n_bars=N_BARS)
    raw_1d = tv.get_hist(symbol=SYMBOL, exchange=EXCHANGE,
                         interval=Interval.in_daily, n_bars=N_BARS)
    raw_15 = tv.get_hist(symbol=SYMBOL, exchange=EXCHANGE,
                         interval=Interval.in_15_minute, n_bars=5000)
    raw_5m = tv.get_hist(symbol=SYMBOL, exchange=EXCHANGE,
                         interval=Interval.in_5_minute, n_bars=5000)

    df_buys = build_5m_buys(raw_1h.drop(columns=["symbol"], errors="ignore"),
                            raw_5m.drop(columns=["symbol"], errors="ignore").sort_index(),
                            raw_1d.drop(columns=["symbol"], errors="ignore"),
                            df_15=raw_15.drop(columns=["symbol"], errors="ignore"))
    print(df_buys.tail(10))

    csv_name = f"{SYMBOL}_5m_buys.csv"
    df_buys.to_csv(csv_name)
    print(f"\nSaved {len(df_buys)} rows -> {csv_name}")
