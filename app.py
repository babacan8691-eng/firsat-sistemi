import streamlit as st
import pandas as pd
import numpy as np
import yfinance as yf
import bursakit as bk
import plotly.graph_objects as go

st.set_page_config(page_title="Bursa Malaysia – Şeriat Uyumlu & Likit Sayısal Sistem", layout="wide")

# Bursa Malaysia'nın en likit ve Şeriat uyumlu ilk 150 hissesi
LIKIT_SHARIAH_CODES = [
    "1155.KL", "1295.KL", "1023.KL", "1066.KL", "5258.KL", "5347.KL", "5225.KL",
    "6947.KL", "6012.KL", "4863.KL", "5681.KL", "6033.KL", "3816.KL", "4197.KL",
    "4707.KL", "5296.KL", "5326.KL", "1818.KL", "2445.KL", "5185.KL", "1961.KL",
    "5285.KL", "5211.KL", "5183.KL", "5819.KL", "1082.KL", "5077.KL", "6017.KL",
    "7153.KL", "7089.KL", "5295.KL", "5265.KL", "5168.KL", "5106.KL", "5226.KL",
    "5235.KL", "7117.KL", "6459.KL", "7080.KL", "4705.KL", "3794.KL", "5236.KL",
    "1171.KL", "5151.KL", "5136.KL", "5027.KL", "8133.KL", "5047.KL", "0078.KL",
    "3336.KL", "0166.KL", "4324.KL", "5199.KL", "5250.KL", "6599.KL", "2488.KL",
    "7187.KL", "7225.KL", "5038.KL", "8206.KL", "8273.KL", "7579.KL", "7005.KL",
    "7006.KL", "4715.KL", "5184.KL", "4219.KL", "6947.KL", "6012.KL", "4863.KL"
]

@st.cache_data(ttl=900)
def fiyat_hacim(kod):
    try:
        t = yf.Ticker(kod)
        df = t.history(period="6mo", interval="1d", auto_adjust=True)
        if df.empty or len(df) < 25:
            return None
        df["EMA20"] = df["Close"].ewm(span=20, adjust=False).mean()
        df["VOL_MA20"] = df["Volume"].rolling(20).mean()
        return df
    except Exception:
        return None

@st.cache_data(ttl=3600)
def temettu_verisi(kod):
    try:
        code = kod.replace(".KL", "")
        div_df = bk.dividends(code)
        if div_df.empty:
            return 0.0, 0.0
        son_12_ay = div_df[div_df.index >= (pd.Timestamp.today() - pd.DateOffset(months=12))]
        toplam = son_12_ay["amount"].sum() if not son_12_ay.empty else 0.0
        t = yf.Ticker(kod)
        hist = t.history(period="5d")
        if hist.empty:
            return 0.0, 0.0
        fiyat = float(hist["Close"].iloc[-1])
        verim = (toplam / fiyat * 100) if fiyat > 0 else 0.0
        eski = div_df[div_df.index < (pd.Timestamp.today() - pd.DateOffset(years=2))]
        eski_toplam = eski["amount"].sum() if not eski.empty else 0.0
        buyume = ((toplam - eski_toplam) / eski_toplam * 100) if eski_toplam > 0 else 0.0
        return round(verim, 2), round(buyume, 2)
    except Exception:
        return 0.0, 0.0

def skor_hesapla(df, div_verim, div_buyume):
    son = df.iloc[-1]
    fiyat = float(son["Close"])
    ema20 = float(son["EMA20"])
    hacim = float(son["Volume"])
    ort_hacim = float(son["VOL_MA20"]) if not np.isnan(son["VOL_MA20"]) else hacim
    zirve_52 = float(df["Close"].max())
    zirve_yakinlik = (fiyat / zirve_52) * 100 if zirve_52 > 0 else 0

    # Tamamen sayısal skorlama (0-100)
    skor_div = min(div_verim * 12, 45)
    skor_buyume = min(max(div_buyume, 0) * 0.5, 15)
    skor_momentum = min(zirve_yakinlik * 0.25, 20)
    skor_likidite = min((hacim / ort_hacim) * 10 if ort_hacim > 0 else 0, 20)
    toplam = min(skor_div + skor_buyume + skor_momentum + skor_likidite, 100)

    if toplam >= 65 and fiyat > ema20:
        sinyal = "AL"
    elif toplam >= 45:
        sinyal = "TUT"
    else:
        sinyal = "BEKLE"

    gunluk_vol = float(df["Close"].pct_change().std()) * np.sqrt(252)
    stop = fiyat * (1 - gunluk_vol * 0.5)
    hedef = fiyat * (1 + gunluk_vol * 1.0)

    return {
        "Fiyat (RM)": round(fiyat, 3),
        "Temettü Verimi (%)": div_verim,
        "Temettü Büyümesi (%)": div_buyume,
        "52H Zirveye Yakınlık (%)": round(zirve_yakinlik, 1),
        "Hacim/Ortalama": round(hacim / ort_hacim, 2) if ort_hacim > 0 else 0,
        "EMA20 Üstü": "Evet" if fiyat > ema20 else "Hayır",
        "Skor": round(toplam, 1),
        "Sinyal": sinyal,
        "Stop": round(stop, 3),
        "Hedef": round(hedef, 3),
    }

st.title("Bursa Malaysia – Şeriat Uyumlu & Likit Sayısal Sistem")

satirlar = []
for kod in LIKIT_SHARIAH_CODES:
    df = fiyat_hacim(kod)
    if df is None:
        continue
    div_verim, div_buyume = temettu_verisi(kod)
    s = skor_hesapla(df, div_verim, div_buyume)
    s["Kod"] = kod
    satirlar.append(s)

if not satirlar:
    st.error("Veri alınamadı. Lütfen internet bağlantınızı ve kütüphane kurulumlarını kontrol edin.")
    st.stop()

sonuc = pd.DataFrame(satirlar).sort_values("Skor", ascending=False).reset_index(drop=True).head(150)

c1, c2, c3 = st.columns(3)
c1.metric("Taranan Hisse", len(sonuc))
c2.metric("AL Sinyali", int((sonuc["Sinyal"] == "AL").sum()))
c3.metric("Ortalama Temettü", f"%{sonuc['Temettü Verimi (%)'].mean():.2f}")

st.dataframe(
    sonuc[["Kod", "Fiyat (RM)", "Temettü Verimi (%)", "Temettü Büyümesi (%)",
           "52H Zirveye Yakınlık (%)", "Hacim/Ortalama", "EMA20 Üstü",
           "Skor", "Sinyal", "Stop", "Hedef"]],
    use_container_width=True,
    hide_index=True,
)

st.subheader("Hisse Detayı")
secili = st.selectbox("Hisse Seç", sonuc["Kod"].tolist())
if secili:
    df = fiyat_hacim(secili)
    if df is not None:
        fig = go.Figure()
        fig.add_trace(go.Candlestick(x=df.index, open=df["Open"], high=df["High"], low=df["Low"], close=df["Close"], name="Fiyat"))
        fig.add_trace(go.Scatter(x=df.index, y=df["EMA20"], line=dict(color="orange", width=2), name="EMA20"))
        fig.update_layout(title=f"{secili} – Fiyat ve EMA20", xaxis_rangeslider_visible=False, height=450, margin=dict(l=10, r=10, t=40, b=10))
        st.plotly_chart(fig, use_container_width=True)
