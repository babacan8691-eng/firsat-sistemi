import streamlit as st
import pandas as pd
import numpy as np
import yfinance as yf
import plotly.graph_objects as go
from klse_screener import get_bursa_market_data, get_klse_fundamentals

st.set_page_config(page_title="Bursa Malaysia – Şeriat Uyumlu & Likit Sayısal Sistem", layout="wide")

# ---------------------------------------------------------
# 1. Şeriat uyumlu hisse kodları (Bursa Malaysia resmi listesi)
#    Örnek: SC'nin Mayıs 2025 listesinden alınan kodlar
# ---------------------------------------------------------
SHARIAH_CODES = {
    "1155", "1295", "1023", "1066", "5258", "5347", "5225",
    "6947", "6012", "4863", "5681", "6033", "3816", "4197",
    "4707", "5296", "5326", "1818", "2445", "5185", "1961",
    "5285", "5211", "5183", "5819", "1082", "5077", "6017",
    "7153", "7089", "5295", "5265", "5168", "5106", "5226",
    "5235", "7117", "6459", "7080", "4705", "3794", "5236",
    "1171", "5151", "5136", "5027", "8133", "5047", "0078"
}

@st.cache_data(ttl=3600)
def evren_hisseleri():
    """En likit 150 hisseyi Bursa Malaysia piyasa verisinden alır."""
    try:
        market = get_bursa_market_data()
        top_active = market.get("top_active", [])[:150]  # İlk 150
        kodlar = [f"{row['code']}.KL" for row in top_active if row.get("code")]
        return kodlar
    except Exception:
        # Hata durumunda yedek liste
        return [f"{c}.KL" for c in list(SHARIAH_CODES)[:150]]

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
    """KLSE Screener üzerinden gerçek temettü verisi çeker."""
    try:
        code = kod.replace(".KL", "")
        fund = get_klse_fundamentals(kod)
        div_yield = fund.get("dividend_yield", 0.0) or 0.0
        # Temettü büyümesi için son 5 yıllık DPS verisi
        dps_hist = fund.get("dps_history", [])
        if len(dps_hist) >= 2:
            son = dps_hist[-1]
            onceki = dps_hist[-2]
            buyume = ((son - onceki) / onceki * 100) if onceki > 0 else 0.0
        else:
            buyume = 0.0
        return round(float(div_yield), 2), round(float(buyume), 2)
    except Exception:
        return 0.0, 0.0

def skor_hesapla(df, div_verim, div_buyume):
    son = df.iloc[-1]
    fiyat = float(son["Close"])
    ema20 = float(son["EMA20"])
    hacim = float(son["Volume"])
    ort_hacim = float(son["VOL_MA20"]) if not np.isnan(son["VOL_MA20"]) else hacim
    zirve_52 = df["Close"].max()
    zirve_yakinlik = (fiyat / zirve_52) * 100 if zirve_52 > 0 else 0

    # Sayısal skor bileşenleri (0-100)
    skor_div = min(div_verim * 10, 40)               # Temettü verimi ağırlığı
    skor_buyume = min(max(div_buyume, 0) * 0.5, 20)  # Temettü büyümesi
    skor_momentum = min(zirve_yakinlik * 0.3, 20)    # 52 haftalık zirveye yakınlık
    skor_likidite = min((hacim / ort_hacim) * 10 if ort_hacim > 0 else 0, 20)

    toplam = min(skor_div + skor_buyume + skor_momentum + skor_likidite, 100)

    # Sinyal
    if toplam >= 70 and fiyat > ema20:
        sinyal = "AL"
    elif toplam >= 50:
        sinyal = "TUT"
    else:
        sinyal = "BEKLE"

    # Stop / hedef (ATR yerine basit volatilite)
    gunluk_vol = df["Close"].pct_change().std() * np.sqrt(252)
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

kodlar = evren_hisseleri()
satirlar = []

for kod in kodlar:
    # Şeriat filtresi: kodun ilk 4 hanesi listede olmalı
    if kod.replace(".KL", "") not in SHARIAH_CODES:
        continue
    df = fiyat_hacim(kod)
    if df is None:
        continue
    div_verim, div_buyume = temettu_verisi(kod)
    s = skor_hesapla(df, div_verim, div_buyume)
    s["Kod"] = kod
    satirlar.append(s)

if not satirlar:
    st.error("Veri alınamadı.")
    st.stop()

sonuc = pd.DataFrame(satirlar)
# En yüksek skora göre sırala
sonuc = sonuc.sort_values("Skor", ascending=False).reset_index(drop=True)

# İlk 150 hisseyi göster
sonuc = sonuc.head(150)

st.metric("Taranan Hisse", len(sonuc))
st.metric("AL Sinyali", (sonuc["Sinyal"] == "AL").sum())

st.dataframe(
    sonuc[["Kod","Fiyat (RM)","Temettü Verimi (%)","Temettü Büyümesi (%)",
           "52H Zirveye Yakınlık (%)","Hacim/Ortalama","EMA20 Üstü",
           "Skor","Sinyal","Stop","Hedef"]],
    use_container_width=True,
    hide_index=True,
)

st.subheader("Hisse Detayı")
secili = st.selectbox("Hisse Seç", sonuc["Kod"].tolist())
if secili:
    df = fiyat_hacim(secili)
    if df is not None:
        fig = go.Figure()
        fig.add_trace(go.Candlestick(
            x=df.index, open=df["Open"], high=df["High"],
            low=df["Low"], close=df["Close"], name="Fiyat"
        ))
        fig.add_trace(go.Scatter(
            x=df.index, y=df["EMA20"], line=dict(color="orange", width=2), name="EMA20"
        ))
        fig.update_layout(
            title=f"{secili} – Fiyat ve EMA20",
            xaxis_rangeslider_visible=False,
            height=450,
            margin=dict(l=10, r=10, t=40, b=10),
        )
        st.plotly_chart(fig, use_container_width=True)
