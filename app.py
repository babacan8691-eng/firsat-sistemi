import streamlit as st
import yfinance as yf
import pandas as pd
import numpy as np
import plotly.graph_objects as go

st.set_page_config(page_title="Bursa Malaysia - Temettü & Kısa Vade", layout="wide")

# Şeriat uyumlu ve likit Bursa Malaysia hisseleri
HISSELER = {
    "1155.KL": "Maybank",
    "1295.KL": "Public Bank",
    "1023.KL": "CIMB Group",
    "1066.KL": "RHB Bank",
    "5258.KL": "BIMB Holdings",
    "5347.KL": "Tenaga Nasional",
    "5225.KL": "IHH Healthcare",
    "6947.KL": "CelcomDigi",
    "6012.KL": "Maxis",
    "4863.KL": "Telekom Malaysia",
    "5681.KL": "Petronas Dagangan",
    "6033.KL": "Petronas Gas",
    "3816.KL": "MISC",
    "4197.KL": "Sime Darby",
    "4707.KL": "Nestle Malaysia",
    "5296.KL": "MR DIY",
    "5326.KL": "99 Speed Mart",
    "1818.KL": "Bursa Malaysia",
}

@st.cache_data(ttl=900)
def veri_cek(ticker):
    try:
        t = yf.Ticker(ticker)
        df = t.history(period="6mo", interval="1d", auto_adjust=True)
        if df.empty or len(df) < 25:
            return None, None

        info = t.info
        div_yield = info.get("dividendYield")
        if div_yield is None:
            div_yield = info.get("trailingAnnualDividendYield", 0.0)
        if div_yield is not None and div_yield < 1.0:
            div_yield = div_yield * 100.0
        else:
            div_yield = float(div_yield or 0.0)

        # EMA 20
        df["EMA20"] = df["Close"].ewm(span=20, adjust=False).mean()

        # RSI 14
        delta = df["Close"].diff()
        gain = delta.clip(lower=0).rolling(14).mean()
        loss = (-delta.clip(upper=0)).rolling(14).mean()
        rs = gain / loss.replace(0, np.nan)
        df["RSI"] = 100 - (100 / (1 + rs))
        df["RSI"] = df["RSI"].fillna(50)

        # ATR 14
        high_low = df["High"] - df["Low"]
        high_close = (df["High"] - df["Close"].shift()).abs()
        low_close = (df["Low"] - df["Close"].shift()).abs()
        tr = pd.concat([high_low, high_close, low_close], axis=1).max(axis=1)
        df["ATR"] = tr.rolling(14).mean().bfill()

        # Hacim ortalaması
        df["VOL_MA20"] = df["Volume"].rolling(20).mean()

        return df, round(div_yield, 2)
    except Exception:
        return None, None

def sinyal_uret(df, div_yield, min_div, max_rsi):
    son = df.iloc[-1]
    fiyat = float(son["Close"])
    ema = float(son["EMA20"])
    rsi = float(son["RSI"])
    atr = float(son["ATR"])
    hacim = float(son["Volume"])
    ort_hacim = float(son["VOL_MA20"]) if not np.isnan(son["VOL_MA20"]) else hacim

    stop = round(fiyat - (2 * atr), 3)
    hedef = round(fiyat + (3 * atr), 3)

    if div_yield < min_div:
        sinyal = "BEKLE"
    elif fiyat < ema or rsi < 45 or rsi > max_rsi:
        sinyal = "BEKLE"
    elif hacim < ort_hacim:
        sinyal = "BEKLE"
    else:
        sinyal = "AL"

    return {
        "Fiyat (RM)": round(fiyat, 3),
        "Temettü (%)": div_yield,
        "RSI": round(rsi, 1),
        "EMA20 Üstü": "Evet" if fiyat > ema else "Hayır",
        "Giriş": round(fiyat, 3),
        "Stop": stop,
        "Hedef": hedef,
        "Sinyal": sinyal,
    }

st.title("Bursa Malaysia - Temettü & Kısa Vade Sistemi")

with st.sidebar:
    st.header("Filtreler")
    min_div = st.slider("Minimum Temettü Verimi (%)", 0.0, 8.0, 3.5, 0.5)
    max_rsi = st.slider("Maksimum RSI", 60, 85, 70, 1)
    sadece_al = st.checkbox("Sadece AL sinyalleri", value=False)

satirlar = []
detay_veriler = {}

for kod, isim in HISSELER.items():
    df, div_y = veri_cek(kod)
    if df is None:
        continue
    detay_veriler[kod] = (isim, df)
    s = sinyal_uret(df, div_y, min_div, max_rsi)
    s["Kod"] = kod
    s["Hisse"] = isim
    satirlar.append(s)

if not satirlar:
    st.error("Veri alınamadı.")
    st.stop()

sonuc_df = pd.DataFrame(satirlar)[
    ["Kod", "Hisse", "Sinyal", "Fiyat (RM)", "Temettü (%)", "RSI", "EMA20 Üstü", "Giriş", "Stop", "Hedef"]
]

if sadece_al:
    sonuc_df = sonuc_df[sonuc_df["Sinyal"] == "AL"]

al_sayisi = (sonuc_df["Sinyal"] == "AL").sum() if not sonuc_df.empty else 0

c1, c2, c3 = st.columns(3)
c1.metric("Taranan Hisse", len(satirlar))
c2.metric("AL Sinyali", int(al_sayisi))
c3.metric("Min. Temettü Eşiği", f"%{min_div}")

st.dataframe(
    sonuc_df.sort_values(by=["Sinyal", "Temettü (%)"], ascending=[False, False]),
    use_container_width=True,
    hide_index=True,
)

st.subheader("Hisse Detayı")
secili = st.selectbox("Hisse Seç", list(detay_veriler.keys()), format_func=lambda x: f"{x} - {detay_veriler[x][0]}")

if secili:
    isim, df = detay_veriler[secili]
    fig = go.Figure()
    fig.add_trace(go.Candlestick(
        x=df.index, open=df["Open"], high=df["High"], low=df["Low"], close=df["Close"], name="Fiyat"
    ))
    fig.add_trace(go.Scatter(x=df.index, y=df["EMA20"], line=dict(color="orange", width=2), name="EMA20"))
    fig.update_layout(
        title=f"{isim} ({secili})",
        xaxis_rangeslider_visible=False,
        height=450,
        margin=dict(l=10, r=10, t=40, b=10),
    )
    st.plotly_chart(fig, use_container_width=True)
