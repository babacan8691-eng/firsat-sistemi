import math
import time

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

# Nasdaq-100 bileşenleri (Nasdaq Global Indexes belgesi, 02.11.2026). Kenar çubuğundan düzenlenebilir.
NDX = ("ADBE AMD ABNB ALNY GOOGL GOOG AMZN AEP AMGN ADI AAPL AMAT APP ARM ASML ALAB ADSK ADP AXON BKR BKNG AVGO CDNS "
       "CTAS CSCO CCEP CMCSA CEG CPRT CRWV COST CRWD CSX DDOG DXCM FANG DASH EXC FAST FER FTNT GEHC GILD HONA HON IDXX "
       "INTC INTU ISRG KDP KLAC LRCX LIN LITE MAR MRVL MELI META MCHP MU MSFT MRNA MDLZ MPWR MNST NBIS NFLX NVDA NXPI "
       "ORLY ODFL PCAR PLTR PANW PAYX PYPL PDD PEP QCOM REGN RKLB ROP ROST SNDK STX SHOP SPCX SBUX MSTR SNPS TMUS TTWO "
       "TER TSLA TXN TRI VRTX WMT WDC WDAY XEL")
KEYS = {"resmom": "Artık momentum", "cont": "Sürekli momentum", "maxl": "Piyango (MAX) cezası",
        "night": "Gece getirisi istikrarı", "beta": "Aşağı-beta cezası", "ent": "Gürültü (entropi) cezası",
        "pain": "Acı-ayarlı getiri"}


# ------------------------------------------------------------------ veri
@st.cache_data(ttl=3600, show_spinner="Yahoo Finance'ten günlük veri indiriliyor...")
def load(tickers, period):
    import yfinance as yf
    raw, err = None, None
    for k in range(3):
        try:
            raw = yf.download(list(tickers) + ["QQQ"], period=period, interval="1d", auto_adjust=True,
                              progress=False, threads=True)
            if raw is not None and not raw.empty and isinstance(raw.columns, pd.MultiIndex):
                break
        except Exception as e:
            err = e
        raw = None
        time.sleep(4 * (k + 1))
    if raw is None:
        raise RuntimeError(f"Veri alınamadı ({err or 'boş yanıt; Yahoo hız sınırı olabilir'}). 10-15 dk sonra deneyin.")
    C, O, V = raw["Close"], raw["Open"], raw["Volume"]
    et = pd.Timestamp.now(tz="America/New_York")
    if C.index[-1].date() == et.date() and (et.hour < 16 or (et.hour == 16 and et.minute < 20)):
        C, O, V = C.iloc[:-1], O.iloc[:-1], V.iloc[:-1]  # seans içi eksik mumu at
    keep = C.columns[C.notna().sum() > 0]
    return C[keep], O[keep], V[keep]


# ------------------------------------------------------------------ faktörler
def rz(s):
    med = s.median()
    mad = (s - med).abs().median() * 1.4826
    return ((s - med) / mad).clip(-3, 3) if mad and mad > 0 else s * np.nan


def wilson(k, n, z=1.96):
    if n == 0:
        return np.nan, np.nan
    p, d = k / n, 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return c - h, c + h


def factor_table(R, ON, DV, m, end, L=252, skip=21, min_dv=5e7):
    """Yalnızca end gününe kadarki veriyle 7 faktör (ileriye bakış yok)."""
    if end < L:
        return None
    W, N = R.iloc[end - L + 1:end + 1], ON.iloc[end - L + 1:end + 1]
    ok = (W.isna().sum() <= 3) & (N.isna().sum() <= 3) & (DV.iloc[end - 62:end + 1].mean() >= min_dv)
    W, N = W.loc[:, ok].fillna(0.0), N.loc[:, ok].fillna(0.0)
    if W.shape[1] < 10:
        return None
    X, NN, mk = W.values, N.values, m.iloc[end - L + 1:end + 1].fillna(0.0).values
    mc = mk - mk.mean()
    beta = (X - X.mean(0)).T @ mc / (mc @ mc)
    eps = X - np.outer(mk, beta)  # piyasa betasından arındırılmış getiri (alfa korunur)
    f = X[:L - skip]
    resmom = eps[:L - skip].sum(0) / eps.std(0, ddof=1)
    cont = np.sign(np.prod(1 + f, 0) - 1) * ((f > 0).mean(0) - (f < 0).mean(0))
    maxl = -np.sort(X[-21:], 0)[-3:].mean(0)
    sd = NN[-126:].std(0, ddof=1)
    night = np.where(sd > 0, NN[-126:].mean(0) / np.where(sd > 0, sd, 1) * math.sqrt(126), np.nan)

    def bsub(mask):
        xm = mk[mask] - mk[mask].mean()
        return (X[mask] - X[mask].mean(0)).T @ xm / (xm @ xm)
    bdn, bup = bsub(mk < 0), bsub(mk > 0)
    Z = X[-126:]
    a, b, c = Z[:-2], Z[1:-1], Z[2:]
    code = (a < b) * 4 + (b < c) * 2 + (a < c)
    ent = np.zeros(X.shape[1])
    for k in range(8):
        p = (code == k).mean(0)
        ent -= np.where(p > 0, p * np.log(np.where(p > 0, p, 1)), 0)
    cum = np.cumprod(1 + X, 0)
    ulcer = np.sqrt(((cum / np.maximum.accumulate(cum, 0) - 1) ** 2).mean(0))
    pain = np.where(ulcer > 0, (cum[-1] ** (252 / L) - 1) / np.where(ulcer > 0, ulcer, 1), np.nan)
    return pd.DataFrame({"resmom": resmom, "cont": cont, "maxl": maxl, "night": night,
                         "beta": -(bdn - bup), "ent": -ent / math.log(6), "pain": pain}, index=W.columns)


def composite(F, use):
    Z = F[use].apply(rz)
    sc = Z.mean(1, skipna=True)[Z.notna().sum(1) >= max(3, len(use) - 1)]
    return sc, Z


def backtest(P, R, ON, DV, m, use, n, cost_bp, min_dv, h=21, L=252):
    rows, prev = [], set()
    for i in range(L, len(P) - h - 2, h):
        F = factor_table(R, ON, DV, m, i, min_dv=min_dv)
        if F is None:
            continue
        sc, _ = composite(F, use)
        fr = P.iloc[i + 1 + h] / P.iloc[i + 1] - 1  # giriş ertesi gün: 1 günlük gecikme
        com = sc.index.intersection(fr.dropna().index)
        if len(com) < n + 5:
            continue
        top = sc[com].nlargest(n).index
        turn = 1.0 if not prev else 1 - len(prev & set(top)) / n
        prev = set(top)
        row = {"date": P.index[i], "top": fr[top].mean() - turn * 2 * cost_bp / 1e4, "univ": fr[com].mean(),
               "qqq": fr.get("QQQ", np.nan), "ic": sc[com].rank().corr(fr[com].rank())}
        for k in use:
            row["ic_" + k] = F.loc[com, k].rank().corr(fr[com].rank())
        rows.append(row)
    return pd.DataFrame(rows)


def tstat(x):
    x = pd.Series(x).dropna()
    return x.mean() / (x.std(ddof=1) / math.sqrt(len(x))) if len(x) > 2 and x.std() > 0 else np.nan


def pick(sc, R, n, cap, look=126):
    cand = sc.sort_values(ascending=False).index[:max(4 * n, 30)]
    C = R[cand].iloc[-look:].corr()
    chosen = []
    for t in cand:
        if all(C.loc[t, c] <= cap for c in chosen):
            chosen.append(t)
        if len(chosen) == n:
            break
    return chosen


# ------------------------------------------------------------------ arayüz
def main():
    st.set_page_config(layout="wide", page_title="NASDAQ Çok Faktörlü Sistem")
    st.title("NASDAQ Çok Faktörlü Seçim Sistemi (gerçek veri + geriye dönük doğrulama)")
    with st.sidebar:
        txt = st.text_area("Evren (semboller)", " ".join(NDX), height=140)
        period = st.selectbox("Geçmiş veri", ["3y", "5y", "10y"], index=1)
        n = st.slider("Seçilecek hisse sayısı", 3, 20, 10)
        cap = st.slider("Seçilenler arası maks. korelasyon", 0.5, 1.0, 0.80, 0.05)
        min_dv = st.number_input("Min. günlük işlem hacmi (milyon $, 63 gün ort.)", 1, 1000, 50) * 1e6
        cost = st.number_input("İşlem maliyeti (baz puan, tek yön)", 0, 100, 10)
        use = [k for k, v in KEYS.items() if st.checkbox(v, True)]
    tickers = tuple(sorted({t.strip().upper() for t in txt.replace(",", " ").split() if t.strip()} - {"QQQ"}))
    if len(use) < 3:
        st.warning("En az 3 faktör seçin.")
        st.stop()
    try:
        C, O, V = load(tickers, period)
    except Exception as e:
        st.error(str(e))
        st.stop()
    if "QQQ" not in C.columns:
        st.error("Piyasa referansı (QQQ) verisi alınamadı.")
        st.stop()
    stocks = [t for t in tickers if t in C.columns]
    R = C[stocks].pct_change(fill_method=None)
    ON = O[stocks] / C[stocks].shift(1) - 1
    DV = C[stocks] * V[stocks]
    m = C["QQQ"].pct_change(fill_method=None)
    end = len(C) - 1
    F = factor_table(R, ON, DV, m, end, min_dv=min_dv)
    if F is None:
        st.error("Yeterli geçmişi olan hisse yok (en az 253 gün ve 10 hisse gerekir).")
        st.stop()
    sc, Z = composite(F, use)
    bt = backtest(C, R, ON, DV, m, use, n, cost, min_dv)
    ex = (bt["top"] - bt["univ"]) if len(bt) else pd.Series(dtype=float)
    t_ex, t_ic = tstat(ex), tstat(bt["ic"]) if len(bt) else np.nan
    evidence = bool(len(bt) >= 12 and t_ex > 2 and t_ic > 2)

    tab1, tab2, tab3, tab4 = st.tabs(["Seçim", "Geçmiş doğrulama", "Faktörler", "Veri"])
    with tab1:
        q = C["QQQ"]
        rv = m.rolling(21).std() * math.sqrt(252)
        c = st.columns(4)
        c[0].metric("Son veri tarihi", f"{C.index[-1]:%d.%m.%Y}")
        c[1].metric("QQQ 63 gün getirisi", f"{q.iloc[-1] / q.iloc[-64] - 1:+.1%}")
        c[2].metric("QQQ 52 hf zirvesinden", f"{q.iloc[-1] / q.iloc[-252:].max() - 1:+.1%}")
        c[3].metric("QQQ oynaklık yüzdeliği", f"{(rv.dropna() <= rv.iloc[-1]).mean():.0%}")
        if evidence:
            st.success(f"Geçmiş testte model evreni anlamlı biçimde geçti (fazla getiri t={t_ex:.2f}, IC t={t_ic:.2f}, "
                       f"{len(bt)} dönem). Test, güncel Nasdaq-100 üyeleriyle yapıldığı için yukarı yanlıdır.")
        else:
            st.warning(f"Model geçmişte evrenden istatistiksel olarak anlamlı üstünlük göstermedi "
                       f"(fazla getiri t={t_ex:.2f}, IC t={t_ic:.2f}, {len(bt)} dönem). Aşağıdaki liste sıralamadır, "
                       "'yatırım için uygun' onayı değildir.")
        ch = pick(sc, R, n, cap)
        vol = R[ch].iloc[-63:].std() * math.sqrt(252)
        w = (1 / vol) / (1 / vol).sum()
        cum = (1 + R[ch].iloc[-252:]).cumprod()
        top2 = Z.loc[ch].apply(lambda r: ", ".join(KEYS[k] for k in r.dropna().sort_values(ascending=False).index[:2]), axis=1)
        tbl = pd.DataFrame({"Skor": sc[ch].round(2), "Ağırlık %": (w * 100).round(1),
                            "252g getiri %": ((C[ch].iloc[-1] / C[ch].iloc[-253] - 1) * 100).round(1),
                            "21g getiri %": ((C[ch].iloc[-1] / C[ch].iloc[-22] - 1) * 100).round(1),
                            "Yıllık oynaklık %": (vol * 100).round(1),
                            "1y maks. düşüş %": ((cum / cum.cummax() - 1).min() * 100).round(1),
                            "Ort. günlük hacim (M$)": (DV[ch].iloc[-63:].mean() / 1e6).round(0),
                            "En güçlü 2 faktör": top2})
        st.subheader("Skora göre seçilen hisseler (korelasyon sınırıyla çeşitlendirilmiş)")
        st.dataframe(tbl, width="stretch")
        st.caption("Ağırlıklar 63 günlük oynaklığın tersiyle bilgi amaçlıdır. Yatırım tavsiyesi değildir.")
    with tab2:
        if len(bt) < 3:
            st.info("Geriye dönük test için yeterli dönem yok.")
        else:
            lo, hi = wilson(int((ex > 0).sum()), len(ex))
            c = st.columns(5)
            c[0].metric("Dönem sayısı (21 işlem günü)", len(bt))
            c[1].metric("Ort. aylık fazla getiri (net)", f"{ex.mean():+.2%}")
            c[2].metric("t-değeri", f"{t_ex:.2f}")
            c[3].metric("Evreni geçme oranı", f"{(ex > 0).mean():.0%}", f"GA {lo:.0%}-{hi:.0%}", delta_color="off")
            c[4].metric("Ort. rank IC / t", f"{bt['ic'].mean():+.3f} / {t_ic:.2f}")
            fig = go.Figure()
            for col, nm in (("top", f"Model ilk {n} (net)"), ("univ", "Evren eşit ağırlık"), ("qqq", "QQQ")):
                fig.add_trace(go.Scatter(x=bt["date"], y=(1 + bt[col].fillna(0)).cumprod(), name=nm))
            fig.update_layout(height=380, margin=dict(l=0, r=0, t=30, b=0), legend=dict(orientation="h"),
                              title="Birikimli getiri (dönemler örtüşmez, 1 gün gecikmeli giriş)")
            st.plotly_chart(fig, width="stretch")
            st.caption("Uyarı: evren bugünün Nasdaq-100 üyeleridir (hayatta kalma yanlılığı sonucu şişirir). "
                       "Dönem sayısı azsa t-değeri güvenilmezdir. Geçmiş sonuç geleceği garanti etmez.")
    with tab3:
        if len(bt) >= 3:
            ic = pd.DataFrame([{"Faktör": KEYS[k], "Ort. IC": bt["ic_" + k].mean(), "t": tstat(bt["ic_" + k]),
                                "Pozitif dönem %": (bt["ic_" + k] > 0).mean() * 100} for k in use]).round(3)
            st.write("Her faktörün sonraki 21 günlük getiriyle rank korelasyonu (IC), geçmiş dönemlerde:")
            st.dataframe(ic, width="stretch", hide_index=True)
        st.write("Güncel faktör z-skorları (evren içi, ±3 sınırlı):")
        st.dataframe(Z.rename(columns=KEYS).round(2).assign(Skor=sc.round(2)).sort_values("Skor", ascending=False),
                     width="stretch")
    with tab4:
        st.write(f"İstenen {len(tickers)} hisse, veri gelen {len(stocks)}, faktör hesaplanan {len(F)}.")
        miss = sorted(set(tickers) - set(stocks))
        short = sorted(set(stocks) - set(F.index))
        st.write("Veri gelmeyenler:", ", ".join(miss) or "yok")
        st.write("Elenenler (yetersiz geçmiş, eksik veri veya düşük hacim):", ", ".join(short) or "yok")
        st.caption("Kaynak: Yahoo Finance (yfinance, resmi olmayan istemci), düzeltilmiş günlük fiyatlar. Hiçbir veri üretilmez.")


if __name__ == "__main__":
    main()
