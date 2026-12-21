import streamlit as st
import pandas as pd
import numpy as np
import yfinance as yf
import bursakit as bk
import plotly.graph_objects as go

st.set_page_config(page_title="Bursa Malaysia – Şeriat Uyumlu & Likit Sayısal Sistem", layout="wide")

# Bursa Malaysia'nın en likit Şeriat uyumlu hisseleri (genişletilmiş liste)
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
    "7006.KL", "4715.KL", "5184.KL", "4219.KL", "5264.KL", "5280.KL", "5284.KL",
    "5293.KL", "5304.KL", "5305.KL", "5318.KL", "5320.KL", "5321.KL", "5324.KL",
    "5332.KL", "5335.KL", "5338.KL", "5340.KL", "5345.KL", "5349.KL", "5352.KL",
    "5355.KL", "5358.KL", "5361.KL", "5365.KL", "5369.KL", "5372.KL", "5375.KL",
    "5378.KL", "5381.KL", "5384.KL", "5387.KL", "5390.KL", "5393.KL", "5396.KL",
    "5399.KL", "5402.KL", "5405.KL", "5408.KL", "5411.KL", "5414.KL", "5417.KL",
    "5420.KL", "5423.KL", "5426.KL", "5429.KL", "5432.KL", "5435.KL", "5438.KL",
    "5441.KL", "5444.KL", "5447.KL", "5450.KL", "5453.KL", "5456.KL", "5459.KL",
    "5462.KL", "5465.KL", "5468.KL", "5471.KL", "5474.KL", "5477.KL", "5480.KL",
    "5483.KL", "5486.KL", "5489.KL", "5492.KL", "5495.KL", "5498.KL", "5501.KL",
    "5504.KL", "5507.KL", "5510.KL", "5513.KL", "5516.KL", "5519.KL", "5522.KL",
    "5525.KL", "5528.KL", "5531.KL", "5534.KL", "5537.KL", "5540.KL", "5543.KL",
    "5546.KL", "5549.KL", "5552.KL", "5555.KL", "5558.KL", "5561.KL", "5564.KL",
    "5567.KL", "5570.KL", "5573.KL", "5576.KL", "5579.KL", "5582.KL", "5585.KL",
    "5588.KL", "5591.KL", "5594.KL", "5597.KL", "5600.KL"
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
    """
    Temettü verimi, büyümesi ve gelecekteki temettü tarihini döndürür.
    Son temettü tarihi geçmişteyse, yfinance takviminden gelecek tarihi arar.
    """
    try:
        code = kod.replace(".KL", "")
        div_df = bk.dividends(code)
        if div_df.empty:
            return 0.0, 0.0, "Veri yok"

        now = pd.Timestamp.today()
        # Son 12 aylık temettüler
        son_12 = div_df[(div_df.index >= now - pd.DateOffset(months=12)) & (div_df.index <= now)]
        onceki_12 = div_df[(div_df.index >= now - pd.DateOffset(months=24)) & (div_df.index < now - pd.DateOffset(months=12))]

        toplam = float(son_12["amount"].sum()) if not son_12.empty else 0.0
        onceki_toplam = float(onceki_12["amount"].sum()) if not onceki_12.empty else 0.0

        # Güncel fiyat
        t = yf.Ticker(kod)
        hist = t.history(period="5d")
        if hist.empty:
            return 0.0, 0.0, "Fiyat yok"
        fiyat = float(hist["Close"].iloc[-1])
        verim = (toplam / fiyat * 100) if fiyat > 0 else 0.0

        # Temettü büyümesi
        if onceki_toplam > 0:
            buyume = ((toplam - onceki_toplam) / onceki_toplam) * 100
        else:
            buyume = 0.0

        # Gelecekteki temettü tarihini bul
        gelecek_tarih = None

        # 1) bursakit verisinde gelecekteki tarih var mı?
        gelecek_div = div_df[div_df.index > now]
        if not gelecek_div.empty:
            gelecek_tarih = gelecek_div.index[0].strftime("%Y-%m-%d")

        # 2) yfinance takviminden dene
        if gelecek_tarih is None:
            try:
                cal = t.calendar
                if isinstance(cal, dict) and "Dividend Date" in cal:
                    div_date = cal["Dividend Date"]
                    if div_date is not None:
                        if isinstance(div_date, (int, float)):
                            div_date = pd.to_datetime(div_date, unit="s")
                        else:
                            div_date = pd.to_datetime(div_date)
                        if div_date > now:
                            gelecek_tarih = div_date.strftime("%Y-%m-%d")
            except Exception:
                pass

        # 3) Hala yoksa, son temettü tarihini göster ama uyarı ekle
        if gelecek_tarih is None:
            if not div_df.empty:
                son_tarih = div_df.index[-1]
                if son_tarih > now:
                    gelecek_tarih = son_tarih.strftime("%Y-%m-%d")
                else:
                    gelecek_tarih = f"Geçmiş ({son_tarih.strftime('%Y-%m-%d')})"
            else:
                gelecek_tarih = "Bilinmiyor"

        return round(verim, 2), round(buyume, 2), gelecek_tarih
    except Exception:
        return 0.0, 0.0, "Hata"

def skor_hesapla(df, div_verim, div_buyume, temettu_tarihi):
    son = df.iloc[-1]
    fiyat = float(son["Close"])
    ema20 = float(son["EMA20"])
    hacim = float(son["Volume"])
    ort_hacim = float(son["VOL_MA20"]) if not np.isnan(son["VOL_MA20"]) else hacim
    zirve_52 = float(df["Close"].max())
    zirve_yakinlik = (fiyat / zirve_52) * 100 if zirve_52 > 0 else 0
    hacim_orani = (hacim / ort_hacim) if ort_hacim > 0 else 0

    # Sayısal skor (0-100)
    skor_div = min(div_verim * 12, 45)
    skor_buyume = min(max(div_buyume, 0) * 0.4, 15)
    skor_momentum = min(zirve_yakinlik * 0.25, 20)
    skor_likidite = min(hacim_orani * 10, 20)
    toplam = min(skor_div + skor_buyume + skor_momentum + skor_likidite, 100)

    # Tüm kriterleri karşılama şartı
    tum_kriterler = (
        div_verim >= 3.0
        and div_buyume >= 0.0
        and zirve_yakinlik >= 70.0
        and hacim_orani >= 1.0
        and fiyat > ema20
    )

    if tum_kriterler:
        sinyal = "AL"
    elif toplam >= 45:
        sinyal = "TUT"
    else:
        sinyal = "BEKLE"

    # Kısa vade stop / hedef (günlük volatilite)
    gunluk_vol = float(df["Close"].pct_change().tail(20).std())
    if np.isnan(gunluk_vol) or gunluk_vol <= 0:
        gunluk_vol = 0.015
    stop = fiyat * (1 - 2.0 * gunluk_vol)
    hedef = fiyat * (1 + 3.0 * gunluk_vol)

    return {
        "Fiyat (RM)": round(fiyat, 3),
        "Temettü Verimi (%)": div_verim,
        "Temettü Büyümesi (%)": div_buyume,
        "Sonraki Temettü Tarihi": temettu_tarihi,
        "52H Zirveye Yakınlık (%)": round(zirve_yakinlik, 1),
        "Hacim/Ortalama": round(hacim_orani, 2),
        "EMA20 Üstü": "Evet" if fiyat > ema20 else "Hayır",
        "Skor": round(toplam, 1),
        "Tüm Kriterler": "Evet" if tum_kriterler else "Hayır",
        "Sinyal": sinyal,
        "Stop": round(stop, 3),
        "Hedef": round(hedef, 3),
    }

st.title("Bursa Malaysia – Şeriat Uyumlu & Likit Sayısal Sistem")

satirlar = []
for kod in dict.fromkeys(LIKIT_SHARIAH_CODES):
    df = fiyat_hacim(kod)
    if df is None:
        continue
    div_verim, div_buyume, temettu_tarihi = temettu_verisi(kod)
    s = skor_hesapla(df, div_verim, div_buyume, temettu_tarihi)
    s["Kod"] = kod
    satirlar.append(s)

if not satirlar:
    st.error("Veri alınamadı.")
    st.stop()

sonuc = pd.DataFrame(satirlar)

# Sıralama: Tüm kriterleri karşılayanlar önce, sonra skor
sonuc["Kriter_Oncelik"] = sonuc["Tüm Kriterler"].apply(lambda x: 0 if x == "Evet" else 1)
sonuc = sonuc.sort_values(by=["Kriter_Oncelik", "Skor"], ascending=[True, False]).reset_index(drop=True)
sonuc.insert(0, "Sıra", range(1, len(sonuc) + 1))

# En uygun adayları kutucuklarda göster (1., 2., 3.)
st.subheader("En Uygun Adaylar")
uygunlar = sonuc[sonuc["Tüm Kriterler"] == "Evet"].head(3)

if uygunlar.empty:
    uygunlar = sonuc.head(3)

cols = st.columns(len(uygunlar))
for i, (_, row) in enumerate(uygunlar.iterrows()):
    with cols[i]:
        with st.container(border=True):
            st.markdown(f"### {i+1}. Aday: `{row['Kod']}`")
            st.write(f"**Skor:** {row['Skor']} | **Sinyal:** {row['Sinyal']}")
            st.write(f"**Fiyat:** RM {row['Fiyat (RM)']}")
            st.write(f"**Temettü:** %{row['Temettü Verimi (%)']} (Sonraki Tarih: {row['Sonraki Temettü Tarihi']})")
            st.write(f"**Giriş / Stop / Hedef:** {row['Fiyat (RM)']} / {row['Stop']} / {row['Hedef']}")

c1, c2, c3 = st.columns(3)
c1.metric("Taranan Hisse", len(sonuc))
c2.metric("AL Sinyali", int((sonuc["Sinyal"] == "AL").sum()))
c3.metric("Ortalama Temettü", f"%{sonuc['Temettü Verimi (%)'].mean():.2f}")

st.dataframe(
    sonuc[["Sıra", "Kod", "Sinyal", "Skor", "Tüm Kriterler", "Fiyat (RM)",
           "Temettü Verimi (%)", "Sonraki Temettü Tarihi", "Temettü Büyümesi (%)",
           "52H Zirveye Yakınlık (%)", "Hacim/Ortalama", "EMA20 Üstü", "Stop", "Hedef"]],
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
