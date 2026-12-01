import numpy as np
import pandas as pd
import streamlit as st
import yfinance as yf

# ==========================================
# 1. SAYFA AYARLARI VE GİRİŞ KONTROLÜ
# ==========================================
st.set_page_config(
    page_title="Alışılmışın Dışı Analiz Paneli | NASDAQ & BIST",
    page_icon="🟢",
    layout="wide",
)

PANEL_KULLANICI = "Cuma Babacan"
PANEL_SIFRE = "784512"

if "giris_yapildi" not in st.session_state:
    st.session_state.giris_yapildi = False

if not st.session_state.giris_yapildi:
    st.title("🔐 Analiz Kontrol Paneli Girişi")
    st.caption("1x Nakit • İslami Uygunluk Filtreli • API Anahtarsız NASDAQ & BIST Analiz Sistemi")

    with st.form("giris_formu"):
        k_adi = st.text_input("Kullanıcı Adı")
        sifre = st.text_input("Şifre", type="password")
        giris_buton = st.form_submit_button("Panele Gir")

    if giris_buton:
        if k_adi.strip() == PANEL_KULLANICI and sifre.strip() == PANEL_SIFRE:
            st.session_state.giris_yapildi = True
            st.rerun()
        else:
            st.error("Kullanıcı adı veya şifre hatalı. Lütfen kontrol edin.")
    st.stop()

# Üst bar: Oturum bilgisi ve çıkış
col_ust1, col_ust2 = st.columns([6, 1])
with col_ust1:
    st.markdown("### 🟢 Alışılmışın Dışı Rakamsal Analiz & Uygunluk Paneli (NASDAQ & BIST)")
    st.caption("Otomatik emir yoktur • Yalnızca analiz ve kural kontrolü • API anahtarı gerektirmez")
with col_ust2:
    if st.button("Çıkış Yap"):
        st.session_state.giris_yapildi = False
        st.rerun()

st.divider()

# ==========================================
# 2. VARSAYILAN HİSSE HAVUZLARI & LİSTELER
# ==========================================
VARSAYILAN_NASDAQ = [
    "AAPL", "MSFT", "NVDA", "GOOGL", "AMZN", "META", "TSLA", "AVGO",
    "COST", "PEP", "ADBE", "CRM", "INTC", "QCOM", "AMD", "TXN",
    "AMAT", "MU", "ISRG", "BKNG", "PYPL", "SBUX", "MDLZ", "GILD"
]

VARSAYILAN_BIST = [
    "THYAO.IS", "ASELS.IS", "TUPRS.IS", "BIMAS.IS", "EREGL.IS", "KCHOL.IS",
    "SISE.IS", "FROTO.IS", "TOASO.IS", "AKBNK.IS", "GARAN.IS", "YKBNK.IS",
    "SAHOL.IS", "SASA.IS", "HEKTS.IS", "KONTR.IS", "ENKAI.IS", "ARCLK.IS",
    "VESTL.IS", "PETKM.IS", "MGROS.IS", "TCELL.IS", "TTKOM.IS", "PGSUS.IS"
]

# Bilinen İslami / Katılım hassasiyeti yüksek referans havuzu (güncel endeks/fetva kontrolü ile teyit edilmelidir)
REFERANS_HELAL_LISTE = {
    "AAPL", "MSFT", "NVDA", "GOOGL", "AMZN", "META", "AVGO", "COST",
    "PEP", "ADBE", "CRM", "QCOM", "AMD", "TXN", "AMAT", "MU", "ISRG",
    "MDLZ", "GILD",
    "BIMAS.IS", "EREGL.IS", "SASA.IS", "HEKTS.IS", "KONTR.IS", "ENKAI.IS",
    "ARCLK.IS", "VESTL.IS", "PETKM.IS", "MGROS.IS", "TCELL.IS", "TTKOM.IS",
    "PGSUS.IS", "ASELS.IS"
}

# Kesin faizli bankacılık / alkol / kumar vb. sektör anahtar kelimeleri
YASAKLI_SEKTOR_KELIMELERI = [
    "bank", "banks", "insurance", "credit services", "asset management",
    "capital markets", "financial", "distillers", "wineries", "breweries",
    "gambling", "casinos", "tobacco"
]

# ==========================================
# 3. YAN MENÜ: KURAL VE FİLTRE AYARLARI
# ==========================================
with st.sidebar:
    st.header("⚙️ Analiz & Kural Parametreleri")
    piyasa_secimi = st.multiselect(
        "Piyasa Seçimi",
        ["NASDAQ", "BIST"],
        default=["NASDAQ", "BIST"]
    )
    donem_secimi = st.selectbox("Geçmiş Veri Penceresi", ["3mo", "6mo", "1y"], index=1)

    st.subheader("1️⃣ İslami Uygunluk Kuralı")
    sadece_islami_uygun = st.checkbox("Sadece İslami Şartlara Uygun Hisseleri Göster", value=True)
    maks_borc_orani = st.slider("Maks. Toplam Borç / Varlık Oranı (%)", 10, 60, 33, step=1)
    maks_faiz_getiri_orani = st.slider("Maks. Faiz/Nakit Getiri Hassasiyeti (%)", 5, 40, 33, step=1)
    ek_helal_semboller = st.text_area(
        "Ek Uygun Semboller (virgülle ayırın)",
        placeholder="Örn: ALFAS.IS, SMART.IS, TSM"
    )

    st.subheader("2️⃣ Alışılmışın Dışı Rakamsal Kurallar")
    min_rvol = st.slider("Min. Hacim Çarpanı (RVOL_20)", 0.8, 3.5, 1.35, step=0.05)
    maks_sikisma = st.slider("Maks. Dar Bant Sıkışma Oranı", 0.40, 1.20, 0.85, step=0.05)
    min_skor = st.slider("Yeşil Işık İçin Min. Yatırım Skoru", 50, 95, 72, step=1)
    hedef_taban = st.slider("Min. Hedef Kâr (%)", 1.0, 4.0, 2.0, step=0.5)
    hedef_tavan = st.slider("Maks. Hedef Kâr (%)", 3.0, 8.0, 5.0, step=0.5)

    st.subheader("3️⃣ Özel Hisse Listesi (İsteğe Bağlı)")
    ozel_kodlar = st.text_area(
        "Kendi Sembollerin (virgülle ayırın)",
        placeholder="Boş bırakırsan hazır NASDAQ & BIST havuzu taranır"
    )

    tarama_butonu = st.button("🚀 Analizi Çalıştır ve Sırala", type="primary", use_container_width=True)


# ==========================================
# 4. YARDIMCI FONKSİYONLAR: VERİ & ANALİZ
# ==========================================
def sembol_listesi_hazirla() -> list[str]:
    semboller = []
    if ozel_kodlar.strip():
        for ham in ozel_kodlar.replace("\n", ",").split(","):
            s = ham.strip().upper()
            if s:
                semboller.append(s)
    else:
        if "NASDAQ" in piyasa_secimi:
            semboller.extend(VARSAYILAN_NASDAQ)
        if "BIST" in piyasa_secimi:
            semboller.extend(VARSAYILAN_BIST)

    # Tekrarları kaldır, sırayı koru
    return list(dict.fromkeys(semboller))


def islami_uygunluk_degerlendir(sembol: str, info: dict, ek_uygun_set: set[str]) -> tuple[bool, str, str]:
    """
    İslami uygunluğu (sektör + finansal oran + referans/ek liste) kontrol eder.
    Dönüş: (uygun_mu, durum_etiketi, aciklama)
    """
    s_upper = sembol.upper()
    sektor = str(info.get("sector") or "").lower()
    endustri = str(info.get("industry") or "").lower()
    metin = f"{sektor} {endustri}"

    # 1. Kesin yasaklı sektör kontrolü
    for kelime in YASAKLI_SEKTOR_KELIMELERI:
        if kelime in metin:
            return False, "❌ Uygun Değil", f"Sektör elemesi ({info.get('sector') or info.get('industry')})"

    # 2. Finansal borç oranı kontrolü (totalDebt / totalAssets)
    toplam_borc = info.get("totalDebt")
    toplam_varlik = info.get("totalAssets")
    borc_orani_yuzde = None
    if toplam_borc is not None and toplam_varlik is not None and toplam_varlik > 0:
        borc_orani_yuzde = (float(toplam_borc) / float(toplam_varlik)) * 100.0

    # 3. Referans veya kullanıcı ek listesinde mi?
    liste_uygun = (s_upper in REFERANS_HELAL_LISTE) or (s_upper in ek_uygun_set)

    if borc_orani_yuzde is not None:
        if borc_orani_yuzde > maks_borc_orani and not liste_uygun:
            return False, "❌ Uygun Değil", f"Borç/Varlık %{borc_orani_yuzde:.1f} > %{maks_borc_orani}"
        if liste_uygun or borc_orani_yuzde <= maks_borc_orani:
            oran_notu = f"Borç/Varlık %{borc_orani_yuzde:.1f}"
            if liste_uygun:
                return True, "✅ İslami Uygun", f"Liste + {oran_notu} (1x Nakit)"
            return True, "✅ İslami Uygun", f"Oran uygun ({oran_notu})"

    # Bilanço verisi eksikse yalnızca referans/ek listede açıkça varsa uygun say
    if liste_uygun:
        return True, "✅ İslami Uygun", "Referans/Ek Helal Liste (Bilanço verisi kısmi)"

    return False, "⚠️ Teyit Gerekli", "Finansal/liste verisi yetersiz"


@st.cache_data(ttl=900, show_spinner=False)
def hisse_analiz_et(sembol: str, donem: str, rvol_esik: float, sikisma_esik: float,
                    min_skor_esik: int, h_min: float, h_max: float, ek_uygun_tuple: tuple[str, ...]) -> dict | None:
    try:
        ticker = yf.Ticker(sembol)
        df = ticker.history(period=donem, interval="1d", auto_adjust=True)
        if df is None or df.empty or len(df) < 25:
            return None

        df = df.dropna(subset=["Open", "High", "Low", "Close", "Volume"])
        if len(df) < 25:
            return None

        close = df["Close"]
        high = df["High"]
        low = df["Low"]
        volume = df["Volume"]

        son_fiyat = float(close.iloc[-1])
        onceki_fiyat = float(close.iloc[-2])
        if son_fiyat <= 0 or onceki_fiyat <= 0:
            return None

        gunluk_getiri_pct = ((son_fiyat - onceki_fiyat) / onceki_fiyat) * 100.0

        # 1. Hacim Çarpanı (RVOL_20)
        ort_hacim_20 = float(volume.iloc[-21:-1].mean())
        son_hacim = float(volume.iloc[-1])
        rvol_20 = (son_hacim / ort_hacim_20) if ort_hacim_20 > 0 else 0.0

        # 2. Günlük aralık yüzdesi ve Dar Bant Sıkışma Oranı
        gunluk_aralik_pct = ((high - low) / close.shift(1).replace(0, np.nan)) * 100.0
        son_3_aralik = float(gunluk_aralik_pct.iloc[-3:].mean())
        ort_20_aralik = float(gunluk_aralik_pct.iloc[-21:-1].mean())
        sikisma_orani = (son_3_aralik / ort_20_aralik) if (ort_20_aralik and ort_20_aralik > 0) else 1.0

        # 3. 20 günlük kanal konumu (0 = 20 gün dibi, 100 = 20 gün zirvesi)
        dip_20 = float(low.iloc[-20:].min())
        zirve_20 = float(high.iloc[-20:].max())
        kanal_genisligi = max(zirve_20 - dip_20, 1e-9)
        kanal_konumu_pct = ((son_fiyat - dip_20) / kanal_genisligi) * 100.0

        # 4. Hedef ve Zarar Kes (1-3 gün penceresine uyarlanmış)
        dinamik_hedef = float(np.clip(ort_20_aralik * 1.4, h_min, h_max))
        dinamik_stop = float(np.clip(dinamik_hedef * 0.5, 0.8, 3.0))

        # 5. Alışılmışın Dışı Rakamsal Skor (0-100)
        skor = 0.0

        # Hacim anomalisi katkısı (max 35 puan)
        if rvol_20 >= rvol_esik:
            skor += min(35.0, 20.0 + (rvol_20 - rvol_esik) * 15.0)
        else:
            skor += max(0.0, (rvol_20 / max(rvol_esik, 0.1)) * 15.0)

        # Sıkışma sonrası kopuş/hazırlık katkısı (max 35 puan)
        if sikisma_orani <= sikisma_esik:
            skor += min(35.0, 22.0 + (sikisma_esik - sikisma_orani) * 40.0)
        else:
            skor += max(0.0, 15.0 - (sikisma_orani - sikisma_esik) * 20.0)

        # Aşırı tek gün sıçramasında fren (max 15 puan)
        if -2.0 <= gunluk_getiri_pct <= 6.5:
            skor += 15.0
        elif gunluk_getiri_pct > 6.5:
            skor += 4.0  # Dikey sıçramada geç giriş cezası
        else:
            skor += 6.0

        # Kanal içi konum dengesi: dip/ortadan kopuşa daha yüksek puan (max 15 puan)
        if 25.0 <= kanal_konumu_pct <= 82.0:
            skor += 15.0
        elif kanal_konumu_pct > 82.0:
            skor += 6.0
        else:
            skor += 8.0

        skor_tam = int(round(np.clip(skor, 0, 100)))

        # Info verisi (İslami uygunluk ve şirket adı için)
        try:
            info = ticker.info or {}
        except Exception:
            info = {}

        piyasa_adi = "BIST" if sembol.endswith(".IS") else "NASDAQ"
        sirket_adi = info.get("shortName") or info.get("longName") or sembol

        helal_uygun, helal_etiket, helal_not = islami_uygunluk_degerlendir(
            sembol, info, set(ek_uygun_tuple)
        )

        tum_sartlar_tamam = bool(
            helal_uygun
            and (rvol_20 >= rvol_esik)
            and (sikisma_orani <= sikisma_esik)
            and (skor_tam >= min_skor_esik)
            and (gunluk_getiri_pct <= 7.5)
        )

        durum_rozeti = "🟢 TÜM ŞARTLARA UYGUN" if tum_sartlar_tamam else (
            "🟡 İZLEME / KISMİ" if helal_uygun and skor_tam >= 55 else "⚪ ŞARTLARI KARŞILAMIYOR"
        )

        return {
            "Uygunluk_Oncelik": 1 if tum_sartlar_tamam else (2 if helal_uygun else 3),
            "Durum": durum_rozeti,
            "Sembol": sembol,
            "Piyasa": piyasa_adi,
            "Şirket": sirket_adi,
            "Son_Fiyat": round(son_fiyat, 2),
            "Günlük_%": round(gunluk_getiri_pct, 2),
            "RVOL_20": round(rvol_20, 2),
            "Sıkışma_Oranı": round(sikisma_orani, 2),
            "20G_Kanal_%": round(kanal_konumu_pct, 1),
            "Hedef_%": round(dinamik_hedef, 2),
            "Stop_%": round(dinamik_stop, 2),
            "Tutma_Süresi": "1–3 Gün",
            "Skor": skor_tam,
            "İslami_Durum": helal_etiket,
            "İslami_Not": helal_not,
        }
    except Exception:
        return None


# ==========================================
# 5. ANALİZ ÇALIŞTIRMA VE EN ÜSTTE GÖSTERİM
# ==========================================
if tarama_butonu or "sonuc_df" not in st.session_state:
    hedef_semboller = sembol_listesi_hazirla()
    ek_set = tuple(
        s.strip().upper()
        for s in ek_helal_semboller.replace("\n", ",").split(",")
        if s.strip()
    )

    kayitlar = []
    ilerleme = st.progress(0, text="Piyasa verileri çekiliyor ve rakamsal analiz yapılıyor...")
    toplam = max(len(hedef_semboller), 1)

    for idx, sym in enumerate(hedef_semboller):
        sonuc = hisse_analiz_et(
            sym, donem_secimi, min_rvol, maks_sikisma,
            min_skor, hedef_taban, hedef_tavan, ek_set
        )
        if sonuc is not None:
            kayitlar.append(sonuc)
        ilerleme.progress((idx + 1) / toplam, text=f"Taranıyor: {sym} ({idx + 1}/{toplam})")

    ilerleme.empty()

    if kayitlar:
        df_sonuc = pd.DataFrame(kayitlar)
        # Önce tüm şartlara uygun olanlar (Uygunluk_Oncelik = 1), sonra en yüksek Skor en üstte!
        df_sonuc = df_sonuc.sort_values(
            by=["Uygunluk_Oncelik", "Skor", "RVOL_20"],
            ascending=[True, False, False]
        ).reset_index(drop=True)

        if sadece_islami_uygun:
            df_sonuc = df_sonuc[df_sonuc["İslami_Durum"] == "✅ İslami Uygun"].reset_index(drop=True)

        st.session_state.sonuc_df = df_sonuc
    else:
        st.session_state.sonuc_df = pd.DataFrame()

df_goster = st.session_state.sonuc_df

if df_goster is None or df_goster.empty:
    st.warning("Seçilen filtrelere uyan veri bulunamadı. Sol menüdeki eşik değerlerini biraz esnetip tekrar deneyebilirsin.")
else:
    uygun_hisseler = df_goster[df_goster["Uygunluk_Oncelik"] == 1]

    # EN ÜSTTE YEŞİL IŞIK VE TAM UYGUN HİSSELER VURGUSU
    if not uygun_hisseler.empty:
        st.success(
            f"🟢 **YEŞİL IŞIK AKTİF — YATIRIM ŞARTLARINI TAM KARŞILAYAN {len(uygun_hisseler)} HİSSE EN ÜSTTE LİSTELENDİ**"
        )
        for _, satir in uygun_hisseler.iterrows():
            st.markdown(
                f"""
                <div style="border-left: 6px solid #16a34a; background-color: rgba(22, 163, 74, 0.08); padding: 12px 16px; border-radius: 6px; margin-bottom: 10px;">
                    <strong>🟢 UYGUN: {satir['Sembol']} ({satir['Piyasa']}) — {satir['Şirket']}</strong><br>
                    Skor: <b>{satir['Skor']}/100</b> | Fiyat: <b>{satir['Son_Fiyat']}</b> |
                    Hacim Çarpanı (RVOL): <b>{satir['RVOL_20']}x</b> | Sıkışma Oranı: <b>{satir['Sıkışma_Oranı']}</b> |
                    Hedef: <b>+%{satir['Hedef_%']}</b> | Zarar Kes: <b>-%{satir['Stop_%']}</b> | Süre: <b>{satir['Tutma_Süresi']}</b><br>
                    İslami Kontrol: <b>{satir['İslami_Durum']}</b> ({satir['İslami_Not']})
                </div>
                """,
                unsafe_allow_html=True,
            )
    else:
        st.info("⚪ Şu an tüm yeşil ışık şartlarını aynı anda sağlayan hisse çıkmadı; aşağıdaki sıralı tabloda en yüksek skorlu adayları inceleyebilirsin.")

    # Özet metrikler
    m1, m2, m3, m4 = st.columns(4)
    m1.metric("İncelenen Hisse", len(df_goster))
    m2.metric("🟢 Yeşil Işık (Tam Uygun)", len(uygun_hisseler))
    m3.metric("En Yüksek Skor", int(df_goster["Skor"].max()))
    m4.metric("Ortalama RVOL_20", f"{df_goster['RVOL_20'].mean():.2f}x")

    st.subheader("📊 Tam Sıralı Analiz Tablosu (En Uygun En Üstte)")
    gorunecek_kolonlar = [
        "Durum", "Sembol", "Piyasa", "Şirket", "Skor",
        "İslami_Durum", "İslami_Not", "Son_Fiyat", "Günlük_%",
        "RVOL_20", "Sıkışma_Oranı", "20G_Kanal_%", "Hedef_%", "Stop_%", "Tutma_Süresi"
    ]
    st.dataframe(df_goster[gorunecek_kolonlar], use_container_width=True, hide_index=True)

    st.caption(
        "Uyarı: Bu panel yalnızca matematiksel gözlem ve kural kontrolü sunar; yatırım tavsiyesi değildir. "
        "İslami uygunluk için güncel BIST Katılım / AAOIFI duyurularını ve 1x nakit disiplinini her zaman kendi onayından geçir."
    )
    
