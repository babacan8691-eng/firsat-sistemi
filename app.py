"""Emir akışı / mikro yapı analizleri. Girdi olarak yalnızca borsadan gelen gerçek veriyi alır."""
import math

import numpy as np
import pandas as pd

TZ = "Europe/Istanbul"
_erf = np.vectorize(math.erf)


def norm_cdf(x):
    return 0.5 * (1.0 + _erf(np.asarray(x, dtype=float) / math.sqrt(2.0)))


def sgn(x, thr):
    if x is None or not np.isfinite(x) or abs(x) < thr:
        return 0
    return 1 if x > 0 else -1


def wilson(k, n, z=1.96):
    if n == 0:
        return (np.nan, np.nan)
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return (c - h, c + h)


# ----------------------------------------------------------------- 1 dk mum verisi
def klines_to_df(rows):
    df = pd.DataFrame(rows)
    need = ["t", "o", "h", "l", "c", "v"]
    if df.empty or not set(need).issubset(df.columns):
        return pd.DataFrame()
    df = df[need].apply(pd.to_numeric, errors="coerce").dropna()
    if df.empty:
        return pd.DataFrame()
    unit = "s" if df["t"].median() < 1e11 else "ms"
    df["time"] = pd.to_datetime(df["t"], unit=unit, utc=True).dt.tz_convert(TZ)
    df = df.sort_values("time").drop_duplicates("time").set_index("time")
    df = df.rename(columns={"o": "open", "h": "high", "l": "low", "c": "close", "v": "volume"})
    return df[["open", "high", "low", "close", "volume"]]


def latest_session(df):
    if df.empty:
        return df
    return df[df.index.date == df.index[-1].date()]


def bvc(df):
    """Bulk Volume Classification (Easley, Lopez de Prado, O'Hara 2012): alıcı/satıcı hacim TAHMİNİ."""
    dp = df["close"].diff()
    day = pd.Series(df.index.date, index=df.index)
    dp[day != day.shift()] = 0.0
    sigma = dp.std()
    z = pd.Series(0.0, index=df.index) if (not np.isfinite(sigma) or sigma == 0) else dp / sigma
    z = z.fillna(0.0)
    buy = df["volume"].values * norm_cdf(z.values)
    out = pd.DataFrame({"buy": buy, "sell": df["volume"].values - buy}, index=df.index)
    out["delta"] = out["buy"] - out["sell"]
    out["cvd"] = out["delta"].cumsum()
    return out


def vpin_series(buy, sell, bucket_vol, n=20):
    """Hacim kovaları üzerinden VPIN (Easley et al.). Dönüş: kova bazlı |V_buy-V_sell|/V ve n'li ortalama."""
    if not bucket_vol or bucket_vol <= 0:
        return pd.Series(dtype=float), pd.Series(dtype=float)
    imb, vb, vs = [], 0.0, 0.0
    for b, s in zip(buy, sell):
        b, s = float(b), float(s)
        if b + s <= 0:
            continue
        while True:
            room = bucket_vol - (vb + vs)
            if b + s <= room + 1e-9:
                vb += b
                vs += s
                break
            frac = max(room, 0.0) / (b + s)
            pb, ps = b * frac, s * frac
            vb += pb
            vs += ps
            imb.append(abs(vb - vs) / bucket_vol)
            vb = vs = 0.0
            b -= pb
            s -= ps
            if b + s <= 1e-9:
                break
    raw = pd.Series(imb, dtype=float)
    return raw, raw.rolling(n).mean()


def vpin_summary(buy, sell, n=20):
    total = float(np.sum(buy) + np.sum(sell))
    if total <= 0:
        return None
    raw, vp = vpin_series(buy, sell, total / (3 * n), n)
    vp = vp.dropna()
    if len(vp) < 5:
        return None
    last = float(vp.iloc[-1])
    pct = float((vp <= last).mean())
    return {"series": vp, "last": last, "pct": pct}


def rogers_satchell_bp(df, win=30):
    o, h, l, c = (np.log(df[k]) for k in ["open", "high", "low", "close"])
    rs = (h - c) * (h - o) + (l - c) * (l - o)
    return np.sqrt(rs.rolling(win).mean().clip(lower=0)) * 1e4


def variance_ratio(close, q):
    """Lo-MacKinlay varyans oranı: >1 trend/momentum, <1 ortalamaya dönüş."""
    r = np.log(close).diff().dropna().values
    n = len(r)
    if n < 10 * q:
        return None
    mu = r.mean()
    s1 = ((r - mu) ** 2).sum() / (n - 1)
    rq = pd.Series(r).rolling(q).sum().dropna().values
    m = q * (n - q + 1) * (1 - q / n)
    sq = ((rq - q * mu) ** 2).sum() / m
    vr = sq / s1
    z = (vr - 1) / math.sqrt(2 * (2 * q - 1) * (q - 1) / (3 * q * n))
    return {"q": q, "vr": vr, "z": z, "n": n}


def volume_profile(df, nbins=40, va=0.70):
    if df.empty:
        return None
    lo, hi = float(df["low"].min()), float(df["high"].max())
    if hi <= lo:
        return None
    edges = np.linspace(lo, hi, nbins + 1)
    vol = np.zeros(nbins)
    for h, l, v in zip(df["high"].values, df["low"].values, df["volume"].values):
        ov = np.clip(np.minimum(h, edges[1:]) - np.maximum(l, edges[:-1]), 0, None)
        if ov.sum() > 0:
            vol += v * ov / ov.sum()
        else:
            vol[min(max(np.searchsorted(edges, l) - 1, 0), nbins - 1)] += v
    centers = (edges[:-1] + edges[1:]) / 2
    poc = int(vol.argmax())
    lo_i = hi_i = poc
    acc, tot = vol[poc], vol.sum()
    while acc < va * tot and (lo_i > 0 or hi_i < nbins - 1):
        down = vol[lo_i - 1] if lo_i > 0 else -1
        up = vol[hi_i + 1] if hi_i < nbins - 1 else -1
        if up >= down:
            hi_i += 1
            acc += vol[hi_i]
        else:
            lo_i -= 1
            acc += vol[lo_i]
    return {"centers": centers, "vol": vol, "poc": centers[poc], "val": centers[lo_i], "vah": centers[hi_i]}


def vwap_bands(sess):
    tp = (sess["high"] + sess["low"] + sess["close"]) / 3
    v = sess["volume"]
    cv = v.cumsum().replace(0, np.nan)
    vwap = (tp * v).cumsum() / cv
    var = ((tp ** 2) * v).cumsum() / cv - vwap ** 2
    return vwap, np.sqrt(var.clip(lower=0))


def effort_result(df, win=60):
    """Çaba (hacim) yüksek, sonuç (aralık) düşük barlar: emilim adayı."""
    rng = (df["high"] - df["low"]) / df["close"]
    mp = min(20, max(5, len(df) // 4))
    vz = (df["volume"] - df["volume"].rolling(win, min_periods=mp).mean()) / df["volume"].rolling(win, min_periods=mp).std()
    rz = (rng - rng.rolling(win, min_periods=mp).mean()) / rng.rolling(win, min_periods=mp).std()
    return pd.DataFrame({"vol_z": vz, "range_z": rz})


# ----------------------------------------------------------------- canlı işlem (tick)
def ticks_to_df(ticks):
    df = pd.DataFrame(ticks)
    if df.empty or not {"t", "p", "v"}.issubset(df.columns):
        return pd.DataFrame(), {"cumulative": False}
    for c in ["t", "p", "v"]:
        df[c] = pd.to_numeric(df[c], errors="coerce")
    df = df.dropna(subset=["t", "p", "v"]).sort_values("t", kind="stable").reset_index(drop=True)
    if df.empty:
        return pd.DataFrame(), {"cumulative": False}
    cumulative = False
    if len(df) >= 20:
        dv = df["v"].diff().dropna()
        cumulative = bool((dv >= 0).all() and (dv > 0).mean() > 0.9)
    df["qty"] = df["v"].diff().clip(lower=0).fillna(0) if cumulative else df["v"]
    if "d" in df.columns:
        raw = pd.to_numeric(df["d"], errors="coerce").map({2: 1.0, 1: -1.0})
    else:
        raw = pd.Series(np.nan, index=df.index)
    rule = np.sign(df["p"].diff()).replace(0, np.nan).ffill().fillna(0)
    df["side"] = raw.fillna(rule)
    df["side_src"] = np.where(raw.notna(), "borsa", "tick-kuralı")
    df["price"] = df["p"]
    df["time"] = pd.to_datetime(df["t"], unit="ms", utc=True).dt.tz_convert(TZ)
    df["cvd"] = (df["qty"] * df["side"]).cumsum()
    return df, {"cumulative": cumulative}


def flow_windows(tdf, mins=(1, 5, 15)):
    ref = tdf["time"].max()
    rows = []
    for m in mins:
        w = tdf[tdf["time"] > ref - pd.Timedelta(minutes=m)]
        b = w.loc[w["side"] > 0, "qty"].sum()
        s = w.loc[w["side"] < 0, "qty"].sum()
        u = w.loc[w["side"] == 0, "qty"].sum()
        tot = b + s
        rows.append({"Pencere": f"{m} dk", "Alıcı hacim": b, "Satıcı hacim": s, "Belirsiz": u,
                     "Delta": b - s, "Delta/Hacim": (b - s) / tot if tot else np.nan, "İşlem sayısı": len(w)})
    return pd.DataFrame(rows)


def large_trades(tdf, q=0.95, min_n=100, minutes=15):
    if len(tdf) < min_n:
        return None, None
    thr = tdf["qty"].quantile(q)
    ref = tdf["time"].max()
    w = tdf[(tdf["qty"] >= thr) & (tdf["time"] > ref - pd.Timedelta(minutes=minutes))]
    return thr, w[["time", "price", "qty", "side", "side_src"]].tail(30)


def kyle_lambda(tdf, secs=30):
    g = tdf.set_index("time")
    px = g["price"].resample(f"{secs}s").last().ffill()
    q = (g["qty"] * g["side"]).resample(f"{secs}s").sum()
    d = pd.concat([px.diff(), q], axis=1, keys=["dp", "q"]).dropna()
    if len(d) < 20 or d["q"].var() == 0:
        return None
    vq = d["q"].var()
    slope = d["q"].cov(d["dp"]) / vq
    resid = d["dp"] - slope * d["q"] - (d["dp"].mean() - slope * d["q"].mean())
    se = math.sqrt(max(resid.var(), 0) / (len(d) * vq)) if vq else np.nan
    r2 = d["q"].corr(d["dp"]) ** 2
    return {"lambda_per_1000": slope * 1000, "t": slope / se if se else np.nan, "r2": r2, "n": len(d)}


# ----------------------------------------------------------------- emir defteri
def books_to_df(books):
    rows = []
    for b in books:
        bids, asks = b["bids"], b["asks"]
        if not bids or not asks:
            continue
        bb = max(bids, key=lambda x: x[0])
        ab = min(asks, key=lambda x: x[0])
        rows.append({"t": b["t"], "bb": bb[0], "bq": bb[1], "ab": ab[0], "aq": ab[1],
                     "bsum": sum(q for _, q in bids), "asum": sum(q for _, q in asks),
                     "nb": len(bids), "na": len(asks), "src": b.get("src", "")})
    df = pd.DataFrame(rows)
    if df.empty:
        return df
    df["time"] = pd.to_datetime(df["t"], unit="ms", utc=True).dt.tz_convert(TZ)
    df["mid"] = (df["bb"] + df["ab"]) / 2
    den = (df["bq"] + df["aq"]).replace(0, np.nan)
    df["micro"] = (df["bb"] * df["aq"] + df["ab"] * df["bq"]) / den
    df["ofi"] = ofi_series(df)
    return df


def ofi_series(df):
    """Order Flow Imbalance (Cont, Kukanov, Stoikov 2014) - en iyi alış/satış değişimlerinden."""
    pb, qb, pa, qa = df["bb"], df["bq"], df["ab"], df["aq"]
    pb0, qb0, pa0, qa0 = pb.shift(), qb.shift(), pa.shift(), qa.shift()
    e = ((pb >= pb0) * qb - (pb <= pb0) * qb0 - (pa <= pa0) * qa + (pa >= pa0) * qa0).astype(float)
    e.iloc[0] = 0.0
    return e


# ----------------------------------------------------------------- sinyaller
def compute_signals(tdf, bdf, bv, thr=0.10, win_min=5):
    S = {}
    if tdf is not None and len(tdf) > 0:
        ref = tdf["time"].max()
        w = tdf[tdf["time"] > ref - pd.Timedelta(minutes=win_min)]
        tot = w["qty"].abs().sum()
        if tot > 0:
            v = float((w["qty"] * w["side"]).sum() / tot)
            S["Tick akışı (delta/hacim)"] = (v, sgn(v, thr))
    if bdf is not None and len(bdf) > 2:
        ref = bdf["time"].max()
        w = bdf[bdf["time"] > ref - pd.Timedelta(minutes=win_min)]
        den = w["ofi"].abs().sum()
        if den > 0:
            v = float(w["ofi"].sum() / den)
            S["OFI (emir akışı dengesizliği)"] = (v, sgn(v, thr))
        sp = (w["ab"] - w["bb"]).replace(0, np.nan)
        x = float(((w["micro"] - w["mid"]) / sp).mean())
        S["Mikrofiyat baskısı"] = (x, sgn(x, thr))
        im = float(((w["bsum"] - w["asum"]) / (w["bsum"] + w["asum"]).replace(0, np.nan)).mean())
        S["Derinlik dengesi"] = (im, sgn(im, thr))
    if bv is not None and len(bv) >= 15:
        last = bv.tail(15)
        tot = last["buy"].sum() + last["sell"].sum()
        if tot > 0:
            v = float(last["delta"].sum() / tot)
            S["1 dk bar BVC delta (tahmini)"] = (v, sgn(v, thr))
    return S


def composite(S):
    signs = [s for _, s in S.values()]
    if not signs:
        return None
    return float(np.mean(signs))


def forward_eval(snaps, mid, horizons=(5, 15)):
    """Kaydedilen sinyal anlarından sonraki GERÇEK orta fiyat değişimiyle isabet oranı (Wilson %95 GA)."""
    if snaps.empty or mid is None or len(mid) < 2:
        return pd.DataFrame()
    mid = mid.sort_index()
    idx = mid.index
    rows = []
    cols = [c for c in snaps.columns if c.startswith("s:")] + ["comp_sign"]
    for h in horizons:
        tgt = snaps["time"] + pd.Timedelta(minutes=h)
        pos = idx.searchsorted(pd.DatetimeIndex(tgt), side="left")
        ok = pos < len(idx)
        fwd = pd.Series(np.nan, index=snaps.index)
        now_mid = snaps["mid"].values
        fwd[ok] = (mid.values[pos[ok]] / now_mid[ok] - 1) * 1e4
        for c in cols:
            sg = snaps[c]
            m = (sg != 0) & fwd.notna() & (fwd != 0)
            n = int(m.sum())
            if n == 0:
                continue
            k = int((np.sign(fwd[m]) == sg[m]).sum())
            lo, hi = wilson(k, n)
            rows.append({"Gösterge": c.replace("s:", ""), "Ufuk (dk)": h, "n": n,
                         "İsabet": k / n, "GA alt": lo, "GA üst": hi,
                         "Ort. yönlü getiri (bp)": float((sg[m] * fwd[m]).mean())})
    return pd.DataFrame(rows)
