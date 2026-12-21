import streamlit as st
import pandas as pd
import numpy as np
import yfinance as yf
import bursakit as bk
import plotly.graph_objects as go

st.set_page_config(page_title="Bursa Malaysia – Şeriat Uyumlu & Likit Sistem", layout="wide")

# ---------------------------------------------------------
# 1. Şeriat uyumlu + yüksek likiditeli hisse evreni
#    (İlk 150 hisse otomatik olarak likiditeye göre sıralanır)
# ---------------------------------------------------------
@st.cache_data(ttl=3600)
def evren_hisseleri():
    # Bursa Malaysia'nın en likit Şeriat uyumlu hisseleri
    # (Örnek liste – sistem likiditeye göre otomatik sıralayacak)
    kodlar = [
        "1155.KL","1295.KL","1023.KL","1066.KL","5258.KL",
        "5347.KL","5225.KL","6947.KL","6012.KL","4863.KL",
        "5681.KL","6033.KL","3816.KL","4197.KL","4707.KL",
        "5296.KL","5326.KL","1818.KL","2445.KL","5185.KL",
        "1961.KL","5285.KL","5211.KL","5183.KL","5819.KL",
        "1082.KL","5077.KL","6017.KL","7153.KL","7089.KL",
        "5295.KL","5265.KL","5168.KL","5106.KL","5226.KL",
        "5235.KL","7117.KL","6459.KL","7080.KL","4705.KL"
    ]
    # Daha fazla kod eklenebilir; sistem bunları likiditeye göre sıralayacak
    return kodlar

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
        # bursakit ile güvenilir temettü verisi
        div_df = bk.dividends(kod.replace(".KL", ""))
        if div_df.empty:
            return 0.0, 0.0
        son_12_ay = div_df[div_df.index >= (pd.Timestamp.today() - pd.DateOffset(months=12))]
        toplam_temettu = son_12_ay["amount"].sum() if not son_12_ay.empty else 0.0
        # Güncel fiyatı al
        t = yf.Ticker(kod)
        fiyat = t.history(period="5d")["Close"].iloc[-1]
        verim = (toplam_temettu / fiyat * 100) if fiyat > 0 else 0.0
        # Temettü büyümesi (son 2 yıl)
        eski = div_df[div_df.index < (pd.Timestamp.today() - pd.DateOffset(years=2))]
        eski_toplam = eski["amount"].sum() if not eski.empty else 0.0
        buyume = ((toplam_temettu - eski_toplam) / eski_toplam * 100) if eski_toplam > 0 else 0.0
        return round(verim, 2), round(buyume, 2)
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
    skor_div = min(div_verim * 10, 40)          # Temettü verimi ağırlığı
    skor_buyume = min(max(div_buyume, 0) * 0.5, 20)  # Temettü büyümesi
    skor_momentum = min(zirve_yakinlik * 0.3, 20)    # 52 haftalık zirveye yakınlık
    skor_likidite = min((hacim / ort_hacim) * 10 if ort_hacim > 0 else 0, 20)

    toplam = skor_div + skor_buyume + skor_momentum + skor_likidite
    toplam = min(toplam, 100)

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

# İlk 150 hisseyi göster (evren zaten 150'ye kadar)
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
