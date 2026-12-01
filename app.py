import streamlit as st
import pandas as pd
import numpy as np

# ---------------------------------------------------------
# 1. SAYFA & TABLET DOSTU SADE GÖRÜNÜM AYARLARI
# ---------------------------------------------------------
st.set_page_config(
    page_title="Net Karar & Veri Kontrol Sistemi",
    layout="wide",
    initial_sidebar_state="collapsed"
)

st.markdown("""
<style>
    .block-container { padding-top: 1.2rem; padding-bottom: 2rem; max-width: 1100px; }
    .karar-kart-tam {
        background-color: #0f291e;
        border: 2px solid #1ea653;
        border-radius: 12px;
        padding: 16px;
        margin-bottom: 14px;
    }
    .karar-kart-pas {
        background-color: #1c1f26;
        border: 1px solid #343a46;
        border-radius: 12px;
        padding: 14px;
        margin-bottom: 10px;
    }
    .etiket-tam {
        display: inline-block;
        background-color: #1ea653;
        color: #ffffff;
        font-weight: 700;
        padding: 4px 10px;
        border-radius: 6px;
        font-size: 0.9rem;
    }
    .etiket-pas {
        display: inline-block;
        background-color: #4b5563;
        color: #f3f4f6;
        font-weight: 700;
        padding: 4px 10px;
        border-radius: 6px;
        font-size: 0.85rem;
    }
    .metrik-kutu {
        background-color: rgba(255,255,255,0.04);
        border-radius: 8px;
        padding: 10px;
        margin-top: 6px;
    }
</style>
""", unsafe_allow_html=True)

# ---------------------------------------------------------
# 2. SARSILMAZ SİSTEM SABİTLERİ
# ---------------------------------------------------------
KURALLAR = {
    "mod": "1x Nakit & Helal Süzgeç (Otomatik İşlem Yok)",
    "hedef_min": 2.0,
    "hedef_max": 5.0,
    "stop_carpani": 0.5,        # Hedefin yarısı kadar dar zarar sınırı
    "maks_gun": 3,              # 1 - 3 gün tutma penceresi
    "aylik_kota_min": 3,
    "aylik_kota_max": 7,
    "rvol_esik": 1.75,          # Hacim yoğunluğu eşiği
    "sikisma_esik": 0.65,       # Fiyat sıkışma eşiği (düşük = daralmış bant)
    "z_min": -0.50,             # Dengeli konum alt sınırı
    "z_max": 1.50,              # Dengeli konum üst sınırı
    "clv_esik": 0.25,           # Kapanış konumu (gün içi üst bölgeye yakınlık)
    "verimlilik_esik": 0.35     # Çizgisellik / yol verimliliği eşiği
}

# Önceden 1x Nakit ve Helal Elemesinden Geçmiş Temiz Havuz
TEMIZ_EVREN = {
    "NASDAQ": [
        {"sembol": "COST", "ad": "Costco Wholesale Corp.", "helal_1x": True, "olay_3g": False},
        {"sembol": "GILD", "ad": "Gilead Sciences Inc.", "helal_1x": True, "olay_3g": False},
        {"sembol": "AAPL", "ad": "Apple Inc.", "helal_1x": True, "olay_3g": False},
        {"sembol": "MSFT", "ad": "Microsoft Corp.", "helal_1x": True, "olay_3g": True},
        {"sembol": "NVDA", "ad": "NVIDIA Corp.", "helal_1x": True, "olay_3g": False},
    ],
    "BIST": [
        {"sembol": "THYAO", "ad": "Türk Hava Yolları", "helal_1x": True, "olay_3g": False},
        {"sembol": "ASELS", "ad": "Aselsan Elektronik", "helal_1x": True, "olay_3g": False},
        {"sembol": "TUPRS", "ad": "Tüpraş", "helal_1x": True, "olay_3g": True},
        {"sembol": "BIMAS", "ad": "BİM Birleşik Mağazalar", "helal_1x": True, "olay_3g": False},
        {"sembol": "SISE", "ad": "Şişecam", "helal_1x": True, "olay_3g": False},
    ]
}

# ---------------------------------------------------------
# 3. VERİ KATMANI (API BAĞLANTISI İÇİN HAZIR ALTYAPI)
# ---------------------------------------------------------
@st.cache_data(ttl=900)
def fiyat_serisi_uret(sembol: str, piyasa: str, gun: int = 40) -> pd.DataFrame:
    """
    Harici veri API'si bağlandığında buradaki veri çekme bloğu
    gerçek Open, High, Low, Close, Volume serisiyle değiştirilir.
    """
    tohum = sum(ord(ch) for ch in f"{piyasa}:{sembol}") + 2026
    rng = np.random.default_rng(tohum)

    baslangic = 180.0 if piyasa == "NASDAQ" else 240.0
    gunluk_getiri = rng.normal(0.0012, 0.014, size=gun)
    kapanis = baslangic * np.cumprod(1 + gunluk_getiri)

    # Son 2 günde sıkışma ve hacim artışı senaryoları için dengeli dağılım
    gecelik_fark = rng.normal(0.0, 0.004, size=gun)
    acilis = np.roll(kapanis, 1) * (1 + gecelik_fark)
    acilis[0] = kapanis[0] * 0.996

    bant_genisligi = np.abs(rng.normal(0.015, 0.006, size=gun))
    bant_genisligi[-2:] *= 0.55  # Son 2 gün sıkışma testi

    yuksek = np.maximum(acilis, kapanis) * (1 + bant_genisligi * 0.6)
    dusuk = np.minimum(acilis, kapanis) * (1 - bant_genisligi * 0.6)
    dusuk = np.minimum(dusuk, np.minimum(acilis, kapanis) * 0.998)
    yuksek = np.maximum(yuksek, np.maximum(acilis, kapanis) * 1.002)

    baz_hacim = 1_500_000 if piyasa == "NASDAQ" else 12_000_000
    hacim = baz_hacim * rng.uniform(0.75, 1.30, size=gun)
    hacim[-1] = baz_hacim * rng.choice([1.15, 1.85, 2.10, 0.95])

    tarih = pd.date_range(end=pd.Timestamp.today().normalize(), periods=gun, freq="B")
    return pd.DataFrame({
        "Tarih": tarih,
        "Acilis": np.round(acilis, 2),
        "Yuksek": np.round(yuksek, 2),
        "Dusuk": np.round(dusuk, 2),
        "Kapanis": np.round(kapanis, 2),
        "Hacim": hacim.astype(int)
    })

# ---------------------------------------------------------
# 4. AYRI SAYISAL METRİKLER & YENİ VERİ KATMANLARI
# ---------------------------------------------------------
def metrikleri_hesapla(df: pd.DataFrame) -> dict:
    son = df.iloc[-1]
    onceki = df.iloc[-2]

    # 1) Hacim Yoğunluğu (RVOL_20)
    ort_hacim_20 = df["Hacim"].iloc[-21:-1].mean()
    rvol_20 = son["Hacim"] / ort_hacim_20 if ort_hacim_20 > 0 else 0.0

    # 2) Fiyat Sıkışma Oranı (Son 2 gün % aralık / Son 10 gün % aralık)
    aralik_pct = ((df["Yuksek"] - df["Dusuk"]) / df["Kapanis"].replace(0, np.nan)) * 100.0
    sikisma_2g = aralik_pct.iloc[-2:].mean()
    sikisma_10g = aralik_pct.iloc[-11:-1].mean()
    sikisma_orani = (sikisma_2g / sikisma_10g) if sikisma_10g and sikisma_10g > 0 else 1.0

    # 3) Konum / Sapma (Z_Skoru_20)
    kapanis_20 = df["Kapanis"].iloc[-20:]
    mu_20 = kapanis_20.mean()
    sd_20 = kapanis_20.std(ddof=1)
    z_skoru_20 = ((son["Kapanis"] - mu_20) / sd_20) if sd_20 and sd_20 > 0 else 0.0

    # 4) Kapanış Konumu (CLV: -1 ile +1 arası; seans sonu alıcı/satıcı izi)
    hl_fark = son["Yuksek"] - son["Dusuk"]
    if hl_fark > 0:
        clv = ((son["Kapanis"] - son["Dusuk"]) - (son["Yuksek"] - son["Kapanis"])) / hl_fark
    else:
        clv = 0.0

    # 5) Gecelik vs. Seans İçi Hareket Payı (%)
    gecelik_pct = ((son["Acilis"] - onceki["Kapanis"]) / onceki["Kapanis"]) * 100.0 if onceki["Kapanis"] else 0.0
    seans_pct = ((son["Kapanis"] - son["Acilis"]) / son["Acilis"]) * 100.0 if son["Acilis"] else 0.0

    # 6) Yol Verimliliği (10 günlük net mesafe / 10 günlük toplam zig-zag yol)
    pencere = df["Kapanis"].iloc[-11:].values
    net_yol = abs(pencere[-1] - pencere[0])
    toplam_yol = np.sum(np.abs(np.diff(pencere)))
    verimlilik = (net_yol / toplam_yol) if toplam_yol > 0 else 0.0

    # Hedef (%2-%5 bandında sıkışma ve hacme göre dengeli oran) ve Stop
    hedef_pct = float(np.clip(2.2 + (rvol_20 - 1.0) * 1.1, KURALLAR["hedef_min"], KURALLAR["hedef_max"]))
    stop_pct = round(hedef_pct * KURALLAR["stop_carpani"], 2)
    hedef_pct = round(hedef_pct, 2)

    return {
        "fiyat": float(son["Kapanis"]),
        "gunluk_pct": round(((son["Kapanis"] - onceki["Kapanis"]) / onceki["Kapanis"]) * 100.0, 2),
        "rvol_20": round(float(rvol_20), 2),
        "sikisma_orani": round(float(sikisma_orani), 2),
        "z_skoru_20": round(float(z_skoru_20), 2),
        "clv": round(float(clv), 2),
        "gecelik_pct": round(float(gecelik_pct), 2),
        "seans_pct": round(float(seans_pct), 2),
        "verimlilik": round(float(verimlilik), 2),
        "hedef_pct": hedef_pct,
        "stop_pct": stop_pct
    }

def karar_ver(hisse_meta: dict, m: dict, kullanilan_kota: int) -> dict:
    # Sert filtreler (kararsızlık üretmeyen net kontrol)
    kota_uygun = kullanilan_kota < KURALLAR["aylik_kota_max"]
    helal_1x = bool(hisse_meta["helal_1x"])
    olay_guvenli = not bool(hisse_meta["olay_3g"])

    sart_rvol = m["rvol_20"] >= KURALLAR["rvol_esik"]
    sart_sikisma = m["sikisma_orani"] <= KURALLAR["sikisma_esik"]
    sart_z = KURALLAR["z_min"] <= m["z_skoru_20"] <= KURALLAR["z_max"]
    sart_clv = m["clv"] >= KURALLAR["clv_esik"]
    sart_verim = m["verimlilik"] >= KURALLAR["verimlilik_esik"]

    tum_sartlar_tam = all([
        kota_uygun, helal_1x, olay_guvenli,
        sart_rvol, sart_sikisma, sart_z, sart_clv, sart_verim
    ])

    return {
        "karar": "İŞLEM ŞARTI TAM" if tum_sartlar_tam else "PAS",
        "tam": tum_sartlar_tam,
        "kontroller": {
            "1x & Helal": helal_1x,
            "Aylık Kota (<7)": kota_uygun,
            "3 Gün Olay Yok": olay_guvenli,
            f"Hacim ≥ {KURALLAR['rvol_esik']}x": sart_rvol,
            f"Sıkışma ≤ {KURALLAR['sikisma_esik']}": sart_sikisma,
            f"Z-Skoru [{KURALLAR['z_min']}..{KURALLAR['z_max']}]": sart_z,
            f"Kapanış Konumu (CLV) ≥ {KURALLAR['clv_esik']}": sart_clv,
            f"Verimlilik ≥ {KURALLAR['verimlilik_esik']}": sart_verim,
        }
    }

# ---------------------------------------------------------
# 5. ARAYÜZ: ÜST ÖZET & TEK BAKIŞTA NET KARAR KARTLARI
# ---------------------------------------------------------
st.title("Net Karar & Veri Kontrol Sistemi")
st.caption(
    f"{KURALLAR['mod']} • Hedef: %{KURALLAR['hedef_min']:.0f}–%{KURALLAR['hedef_max']:.0f} • "
    f"Süre: En fazla {KURALLAR['maks_gun']} gün • Aylık hedef tempo: {KURALLAR['aylik_kota_min']}–{KURALLAR['aylik_kota_max']} işlem"
)

col_p1, col_p2, col_p3 = st.columns([1.2, 1.2, 1.6])
with col_p1:
    secili_piyasa = st.radio("Piyasa Seçimi", ["NASDAQ", "BIST"], horizontal=True)
with col_p2:
    aylik_islem_sayisi = st.number_input(
        "Bu Ay Açılan İşlem", min_value=0, max_value=15, value=3, step=1
    )
with col_p3:
    tum_pas_goster = st.checkbox("Şartı sağlamayan (PAS) hisseleri de altta göster", value=False)

# Tüm seçili piyasa hisselerini değerlendir
kayitlar = []
for item in TEMIZ_EVREN[secili_piyasa]:
    df_h = fiyat_serisi_uret(item["sembol"], secili_piyasa)
    met = metrikleri_hesapla(df_h)
    krr = karar_ver(item, met, aylik_islem_sayisi)
    kayitlar.append({"meta": item, "metrik": met, "karar": krr})

uygun_olanlar = [x for x in kayitlar if x["karar"]["tam"]]
pas_olanlar = [x for x in kayitlar if not x["karar"]["tam"]]

# Üst Özet Çubuğu
m1, m2, m3, m4 = st.columns(4)
m1.metric("İncelenen (1x & Helal)", len(kayitlar))
m2.metric("İŞLEM ŞARTI TAM", len(uygun_olanlar))
m3.metric("Aylık Kota Durumu", f"{aylik_islem_sayisi} / {KURALLAR['aylik_kota_max']}")
m4.metric("Tutma Penceresi", f"1–{KURALLAR['maks_gun']} Gün")

st.divider()

# ---------------------------------------------------------
# 6. ŞARTI TAMAMLAYAN HİSSELER (NET KARAR KARTLARI)
# ---------------------------------------------------------
st.subheader("Net İşlem Şartı Oluşan Hisseler")

if not uygun_olanlar:
    st.info(
        f"{secili_piyasa} tarafında şu an tüm ayrı metrikleri ve güvenlik kurallarını aynı anda sağlayan hisse yok. "
        "Karar net: **PAS** (zorlama işlem açılmaz)."
    )
else:
    for row in uygun_olanlar:
        meta = row["meta"]
        m = row["metrik"]
        st.markdown(f"""
        <div class="karar-kart-tam">
            <span class="etiket-tam">İŞLEM ŞARTI TAM</span>
            <strong style="font-size:1.25rem; margin-left:10px;">{meta['sembol']}</strong>
            <span style="opacity:0.85;"> — {meta['ad']} ({secili_piyasa})</span>
            <div style="margin-top:10px; font-size:1.05rem;">
                <strong>Referans Fiyat:</strong> {m['fiyat']} &nbsp;|&nbsp;
                <strong>Hedef:</strong> <span style="color:#4ade80;">+{m['hedef_pct']}%</span> &nbsp;|&nbsp;
                <strong>Zarar Kes:</strong> <span style="color:#f87171;">-{m['stop_pct']}%</span> &nbsp;|&nbsp;
                <strong>Azami Süre:</strong> {KURALLAR['maks_gun']} İşlem Günü
            </div>
            <div class="metrik-kutu">
                <strong>Ayrı Metrikler:</strong>
                Hacim (RVOL_20): <strong>{m['rvol_20']}x</strong> •
                Sıkışma: <strong>{m['sikisma_orani']}</strong> •
                Z-Skoru: <strong>{m['z_skoru_20']}</strong> •
                Kapanış Konumu (CLV): <strong>{m['clv']}</strong> •
                Verimlilik: <strong>{m['verimlilik']}</strong> •
                Gecelik / Seans: <strong>{m['gecelik_pct']}% / {m['seans_pct']}%</strong>
            </div>
        </div>
        """, unsafe_allow_html=True)

# ---------------------------------------------------------
# 7. İSTEĞE BAĞLI PAS LİSTESİ & TEK HİSSE AYRI METRİK DETAYI
# ---------------------------------------------------------
if tum_pas_goster and pas_olanlar:
    st.subheader("PAS Geçilen Hisseler (Eksik Şartlar)")
    for row in pas_olanlar:
        meta = row["meta"]
        m = row["metrik"]
        eksikler = [k for k, v in row["karar"]["kontroller"].items() if not v]
        st.markdown(f"""
        <div class="karar-kart-pas">
            <span class="etiket-pas">PAS</span>
            <strong style="margin-left:8px;">{meta['sembol']}</strong> ({meta['ad']})
            <div style="margin-top:6px; font-size:0.92rem; color:#fca5a5;">
                Sağlanmayan şart(lar): {", ".join(eksikler)}
            </div>
            <div style="margin-top:4px; font-size:0.88rem; opacity:0.85;">
                RVOL_20: {m['rvol_20']}x | Sıkışma: {m['sikisma_orani']} | Z-Skoru: {m['z_skoru_20']} |
                CLV: {m['clv']} | Verimlilik: {m['verimlilik']} | Gecelik/Seans: {m['gecelik_pct']}% / {m['seans_pct']}%
            </div>
        </div>
        """, unsafe_allow_html=True)

st.divider()
st.subheader("Tek Hisse Ayrı Metrik Denetimi")
sembol_listesi = [x["sembol"] for x in TEMIZ_EVREN[secili_piyasa]]
secili_sembol = st.selectbox("İncelenecek Sembol", sembol_listesi)

secili_kayit = next(x for x in kayitlar if x["meta"]["sembol"] == secili_sembol)
sm = secili_kayit["metrik"]
sk = secili_kayit["karar"]

c1, c2, c3, c4 = st.columns(4)
c1.metric("Hacim (RVOL_20)", f"{sm['rvol_20']}x")
c2.metric("Sıkışma Oranı", f"{sm['sikisma_orani']}")
c3.metric("Kapanış Konumu (CLV)", f"{sm['clv']}")
c4.metric("Yol Verimliliği", f"{sm['verimlilik']}")

c5, c6, c7, c8 = st.columns(4)
c5.metric("Z-Skoru (20G)", f"{sm['z_skoru_20']}")
c6.metric("Gecelik Hareket", f"{sm['gecelik_pct']}%")
c7.metric("Seans İçi Hareket", f"{sm['seans_pct']}%")
c8.metric("Net Karar", sk["karar"])

st.json(sk["kontroller"])
    
