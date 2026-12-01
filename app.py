import streamlit as st
import yfinance as yf
import pandas as pd
import numpy as np
import math

st.set_page_config(
    page_title="Matematik & Geometri Analiz Paneli",
    page_icon="📐",
    layout="wide"
)

# --- REFERANS HELAL LİSTELER (1x Nakit & Katılım/AAOIFI Uyumlu Örneklem) ---
NASDAQ_HELAL = {
    "NVDA": "NVIDIA Corporation",
    "MSFT": "Microsoft Corporation",
    "AAPL": "Apple Inc.",
    "AVGO": "Broadcom Inc.",
    "AMD": "Advanced Micro Devices, Inc.",
    "COST": "Costco Wholesale Corporation",
    "PEP": "PepsiCo, Inc.",
    "ISRG": "Intuitive Surgical, Inc.",
    "GILD": "Gilead Sciences, Inc.",
    "AMGN": "Amgen Inc.",
    "TXN": "Texas Instruments Incorporated",
    "QCOM": "QUALCOMM Incorporated",
    "ADBE": "Adobe Inc.",
    "CSCO": "Cisco Systems, Inc.",
    "MDLZ": "Mondelez International, Inc."
}

BIST_HELAL = {
    "THYAO.IS": "Türk Hava Yolları",
    "ASELS.IS": "Aselsan",
    "BIMAS.IS": "BİM Mağazalar",
    "TUPRS.IS": "Tüpraş",
    "EREGL.IS": "Ereğli Demir Çelik",
    "FROTO.IS": "Ford Otosan",
    "TOASO.IS": "Tofaş Oto. Fab.",
    "PGSUS.IS": "Pegasus",
    "TCELL.IS": "Turkcell",
    "KONTR.IS": "Kontrolmatik",
    "EUPWR.IS": "Europower Enerji",
    "ASTOR.IS": "Astor Enerji",
    "ALFAS.IS": "Alfa Solar Enerji",
    "KRDMD.IS": "Kardemir (D)",
    "SASA.IS": "Sasa Polyester"
}

@st.cache_data(ttl=900)
def veri_cek(sembol: str, periyot: str = "6mo") -> pd.DataFrame:
    try:
        df = yf.download(sembol, period=periyot, interval="1d", progress=False, auto_adjust=True)
        if isinstance(df.columns, pd.MultiIndex):
            df.columns = df.columns.get_level_values(0)
        return df.dropna()
    except Exception:
        return pd.DataFrame()

def matematik_geometri_analizi(sembol: str, isim: str, piyasa: str) -> dict | None:
    df = veri_cek(sembol)
    if df.empty or len(df) < 35:
        return None

    close = df["Close"].values
    high = df["High"].values
    low = df["Low"].values
    vol = df["Volume"].values

    son_fiyat = float(close[-1])
    onceki_fiyat = float(close[-2])
    gunluk_degisim = ((son_fiyat - onceki_fiyat) / onceki_fiyat) * 100

    # 1. RVOL (20 Günlük Hacim Çarpanı)
    ort_hacim_20 = np.mean(vol[-21:-1])
    rvol = float(vol[-1] / ort_hacim_20) if ort_hacim_20 > 0 else 0.0

    # 2. Doğrusal Regresyon Eğimi, Açı (Derece) ve R-Kare (Son 20 Gün)
    n = 20
    y = close[-n:]
    x = np.arange(n)
    # Normalize edilmiş y (fiyat farkından etkilenmemesi için yüzde bazlı)
    y_norm = (y / y[0]) * 100.0
    egim, kesim = np.polyfit(x, y_norm, 1)
    y_tahmin = egim * x + kesim
    ss_res = np.sum((y_norm - y_tahmin) ** 2)
    ss_tot = np.sum((y_norm - np.mean(y_norm)) ** 2)
    r_kare = float(1 - (ss_res / ss_tot)) if ss_tot > 0 else 0.0
    aci_derece = float(math.degrees(math.atan(egim)))

    # 3. İstatistiksel Z-Skoru (Son 20 Günlük Merkezden Sapma)
    std_20 = np.std(y)
    ort_20 = np.mean(y)
    z_skoru = float((son_fiyat - ort_20) / std_20) if std_20 > 0 else 0.0

    # 4. Geometrik Yol Verimliliği (Efficiency Ratio - Son 15 Gün)
    net_yol = abs(close[-1] - close[-15])
    toplam_yol = np.sum(np.abs(np.diff(close[-15:])))
    verimlilik = float(net_yol / toplam_yol) if toplam_yol > 0 else 0.0

    # 5. Sıkışma Oranı (Son 3 gün aralığı / Son 14 gün aralığı)
    aralik = (high - low) / close
    sikisma = float(np.mean(aralik[-3:]) / np.mean(aralik[-14:])) if np.mean(aralik[-14:]) > 0 else 1.0

    # 6. ATR (14 Günlük Gerçek Dalga Boyu) ile Geometrik Hedef ve Stop
    tr_list = []
    for i in range(-14, 0):
        tr = max(
            high[i] - low[i],
            abs(high[i] - close[i - 1]),
            abs(low[i] - close[i - 1])
        )
        tr_list.append(tr)
    atr_14 = float(np.mean(tr_list))
    atr_yuzde = (atr_14 / son_fiyat) * 100

    hedef_yuzde = round(min(max(atr_yuzde * 1.8, 2.0), 7.5), 2)
    stop_yuzde = round(hedef_yuzde / 2.0, 2)

    # --- ÇOK BOYUTLU MATEMATİKSEL SKOR (0 - 100) ---
    skor = 0
    if rvol >= 1.2: skor += 20
    if rvol >= 1.6: skor += 10
    if 0.05 <= egim <= 0.8: skor += 20  # Sağlıklı yukarı açı
    if r_kare >= 0.45: skor += 15       # Gürültüsüz doğrusal hareket
    if verimlilik >= 0.35: skor += 15   # Enerji kaybı düşük
    if -0.5 <= z_skoru <= 1.5: skor += 10  # Aşırı şişmemiş bölge
    if sikisma <= 0.85: skor += 10      # Sıkışma mevcut

    durum = "🟢 TÜM ŞARTLARA UYGUN" if skor >= 70 else ("🟡 İZLEME / KISMİ" if skor >= 45 else "🔴 UYGUN DEĞİL")

    return {
        "Durum": durum,
        "Sembol": sembol,
        "Şirket": isim,
        "Piyasa": piyasa,
        "Skor": int(skor),
        "Son_Fiyat": round(son_fiyat, 2),
        "Günlük_%": round(gunluk_degisim, 2),
        "Açı_Derece": round(aci_derece, 1),
        "Doğrusallık_R2": round(r_kare, 2),
        "Verimlilik": round(verimlilik, 2),
        "Z_Skoru": round(z_skoru, 2),
        "RVOL_20": round(rvol, 2),
        "Sıkışma": round(sikisma, 2),
        "Hedef_%": hedef_yuzde,
        "Stop_%": stop_yuzde,
        "Tutma_Süresi": "1–3 Gün"
    }
     # --- ARAYÜZ VE TEK TIKLA GEÇİŞ ---
st.title("📐 Matematik & Geometri Tabanlı Analiz Sistemi")
st.caption("Otomatik işlem yoktur • 1x Nakit & Helal Referans Liste • Regresyon Açısı, R², Z-Skoru ve Yol Verimliliği")

def piyasa_ekrani_ciz(hisse_sozlugu: dict, piyasa_adi: str):
    with st.spinner(f"{piyasa_adi} verileri matematiksel olarak hesaplanıyor..."):
        sonuclar = []
        for sembol, isim in hisse_sozlugu.items():
            res = matematik_geometri_analizi(sembol, isim, piyasa_adi)
            if res:
                sonuclar.append(res)

    if not sonuclar:
        st.error("Veri çekilemedi. Lütfen birkaç saniye sonra sayfayı yenileyin.")
        return

    df_sonuc = pd.DataFrame(sonuclar).sort_values(by="Skor", ascending=False).reset_index(drop=True)
    uygunlar = df_sonuc[df_sonuc["Skor"] >= 70]

    # Üst Özet Metrikleri
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("İncelenen Hisse", len(df_sonuc))
    c2.metric("🟢 Yeşil Işık (Skor ≥ 70)", len(uygunlar))
    c3.metric("En Yüksek Skor", f"{df_sonuc['Skor'].max()} / 100")
    c4.metric("Ortalama R² (Doğrusallık)", f"{df_sonuc['Doğrusallık_R2'].mean():.2f}")

    st.divider()

    # Yeşil Işık Kartları
    if not uygunlar.empty:
        st.success(f"🟢 {piyasa_adi} İÇİN MATEMATİKSEL ŞARTLARI SAĞLAYAN {len(uygunlar)} HİSSE")
        for _, row in uygunlar.iterrows():
            st.markdown(
                f"""
                **{row['Sembol']} — {row['Şirket']}** | Skor: **{row['Skor']}/100** | Fiyat: **{row['Son_Fiyat']}**
                - **Geometri:** Açı: `{row['Açı_Derece']}°` | Doğrusallık ($R^2$): `{row['Doğrusallık_R2']}` | Yol Verimliliği: `{row['Verimlilik']}`
                - **İstatistik:** Z-Skoru: `{row['Z_Skoru']}` | Hacim (RVOL): `{row['RVOL_20']}x` | Sıkışma: `{row['Sıkışma']}`
                - **Plan:** Hedef: `+{row['Hedef_%']}%` | Zarar Kes: `-{row['Stop_%']}%` | Süre: `{row['Tutma_Süresi']}`
                """
            )
    else:
        st.info(f"{piyasa_adi} tarafında şu an 70+ skorlu tam uygun hisse yok. En yüksek skorlu adaylar aşağıdaki tabloda sıralanmıştır.")

    st.subheader(f"📊 {piyasa_adi} Tam Sıralı Matematik & Geometri Tablosu")
    st.dataframe(df_sonuc, use_container_width=True, hide_index=True)

    # Tek Hisse Derin İnceleme Alanı
    st.subheader("🔍 Seçili Hisse Derin Matematik Raporu")
    secilen = st.selectbox(f"{piyasa_adi} içinden detaylı incelemek istediğin hisseyi seç:", df_sonuc["Sembol"].tolist(), key=f"sec_{piyasa_adi}")
    detay = df_sonuc[df_sonuc["Sembol"] == secilen].iloc[0]

    col_a, col_b, col_c = st.columns(3)
    col_a.info(f"**Eğim Açısı:** {detay['Açı_Derece']}°\n\nFiyatın son 20 gündeki yükseliş/düşüş açısıdır. 5°–35° arası en sağlıklı bölgedir.")
    col_b.info(f"**Doğrusallık (R²):** {detay['Doğrusallık_R2']}\n\n1.00'e yaklaştıkça fiyatın gürültüsüz ve net bir çizgide ilerlediğini gösterir.")
    col_c.info(f"**Z-Skoru:** {detay['Z_Skoru']}\n\n+2.0 üzeri aşırı şişmişliği, -0.5 ile +1.5 arası dengeli bölgeyi ifade eder.")

# TEK TIKLA GEÇİŞ SEKMELERİ
sekme_nasdaq, sekme_bist = st.tabs(["🇺🇸 NASDAQ Analizi", "🇹🇷 BIST Analizi"])

with sekme_nasdaq:
    piyasa_ekrani_ciz(NASDAQ_HELAL, "NASDAQ")

with sekme_bist:
    piyasa_ekrani_ciz(BIST_HELAL, "BIST")

st.caption("Uyarı: Bu panel yalnızca matematiksel ve geometrik veri analizi sunar; yatırım tavsiyesi değildir.")
        
