# app.py
# Suriye & Sınır KOBİ Otomatik Alıcı Bulma ve Temas Sistemi

import streamlit as st
import pandas as pd
import requests
import re
import io
import zipfile
from urllib.parse import quote
from datetime import date

st.set_page_config(page_title="Suriye KOBİ Alıcı Sistemi", page_icon="🤝", layout="wide")

# =========================================================
# GERÇEK APIFY ACTOR (Google Maps Scraper)
# =========================================================
APIFY_GMAPS_ACTOR = "compass~crawler-google-places"
APIFY_URL = f"https://api.apify.com/v2/acts/{APIFY_GMAPS_ACTOR}/run-sync-get-dataset-items"

# =========================================================
# YARDIMCI FONKSİYONLAR
# =========================================================

def normalize_phone(raw_phone, default_country_code="963"):
    """
    Telefonu uluslararası formata çevirir: +963..., +90...
    Suriye (963) ve Türkiye (90) varsayılan desteklenir.
    """
    if not raw_phone:
        return ""
    digits = re.sub(r"\D", "", str(raw_phone))
    if not digits:
        return ""

    # Türkiye numaraları
    if digits.startswith("90") and len(digits) >= 12:
        return "+" + digits
    if digits.startswith("0") and len(digits) == 11 and digits[1] == "5":
        return "+90" + digits[1:]
    if len(digits) == 10 and digits.startswith("5"):
        return "+90" + digits

    # Suriye numaraları (varsayılan)
    if digits.startswith("963"):
        return "+" + digits
    if digits.startswith("00963"):
        return "+" + digits[2:]
    if digits.startswith("0") and default_country_code == "963":
        return "+963" + digits[1:]
    if default_country_code == "963" and len(digits) >= 8:
        return "+963" + digits

    return "+" + digits


def build_wa_link(phone, message):
    if not phone:
        return ""
    clean = re.sub(r"\D", "", phone)
    if not clean:
        return ""
    return f"https://wa.me/{clean}?text={quote(message)}"


def generate_arabic_intro(my_name, my_company, product, city="", custom_pitch=""):
    """
    Suriye pazarına uygun, kısa ve saygılı Arapça ilk temas mesajı üretir.
    """
    city_part = f" في {city}" if city else ""
    pitch = custom_pitch.strip() if custom_pitch else f"نعمل في مجال {product}"
    return (
        f"السلام عليكم،\n"
        f"أنا {my_name} من شركة {my_company} في تركيا{city_part}.\n"
        f"{pitch}.\n"
        f"نود التعرف على شركتكم الكريمة ومناقشة إمكانية التعاون.\n"
        f"هل يمكنني التحدث مع المسؤول عن المشتريات أو الاستيراد؟\n"
        f"شكراً لكم."
    )


def generate_turkish_translation(my_name, my_company, product):
    return (
        f"Merhaba, ben Türkiye'deki {my_company} firmasından {my_name}. "
        f"{product} alanında çalışıyoruz. Değerli firmanızı tanımak ve iş birliği imkânlarını görüşmek istiyoruz. "
        f"Satın alma veya ithalattan sorumlu kişiyle görüşebilir miyim? Teşekkürler."
    )


@st.cache_data(ttl=3600, show_spinner=False)
def fetch_google_maps_leads(token, search_terms, location, max_places=15, language="ar"):
    """
    Apify Google Maps Scraper (compass~crawler-google-places) ile
    gerçek işletme, telefon ve adres verisi çeker.
    """
    payload = {
        "searchStringsArray": [s.strip() for s in search_terms if s.strip()],
        "locationQuery": location,
        "maxCrawledPlacesPerSearch": int(max_places),
        "language": language,
        "skipClosedPlaces": True
    }
    headers = {"Authorization": f"Bearer {token}"}
    try:
        resp = requests.post(APIFY_URL, json=payload, headers=headers, timeout=120)
        resp.raise_for_status()
        return resp.json(), None
    except Exception as e:
        return [], f"Google Maps taraması başarısız: {e}"


def score_lead(row):
    score = 0
    if row.get("Telefon"):
        score += 40
    if row.get("Şehir") in ["Şam", "Halep", "Humus", "Kilis", "Gaziantep"]:
        score += 20
    if row.get("Web Sitesi"):
        score += 15
    if row.get("Kategori"):
        score += 15
    if row.get("Durum") in ["WhatsApp gönderildi", "Görüşme planlandı", "Numune istendi"]:
        score += 30
    return min(score, 100)


# =========================================================
# SESSION STATE
# =========================================================

if "leads" not in st.session_state:
    st.session_state["leads"] = pd.DataFrame(columns=[
        "Firma", "Şehir", "Ülke", "Kategori", "Telefon", "Web Sitesi",
        "Adres", "Kaynak", "Öncelik", "Durum", "Not", "Son Temas"
    ])

if "outreach_log" not in st.session_state:
    st.session_state["outreach_log"] = []

# =========================================================
# ARAYÜZ
# =========================================================

st.title("🤝 SURİYE & SINIR KOBİ ALICI SİSTEMİ")
st.caption("Türkiye'ye doğrudan erişimi olmayan Suriyeli KOBİ'leri bulma, normalize etme, skorlama ve Arapça WhatsApp/Resmi kanal temaslarını otomatik üretme sistemi.")

tab_find, tab_import, tab_outreach, tab_official, tab_report = st.tabs([
    "🔍 Otomatik İşletme Bul (Google Maps)",
    "📥 Liste Yükle & Normalleştir",
    "📱 WhatsApp / Arapça Temas Motoru",
    "🏛️ Resmi Kanal Talep Yazıları",
    "📁 Takip & Rapor"
])

# =========================================================
# TAB 1 — OTOMATİK İŞLETME BULMA (APIFY GOOGLE MAPS)
# =========================================================
with tab_find:
    st.header("Google Maps üzerinden Suriyeli / Sınır KOBİ'lerini Tara")
    st.info(
        "Apify üzerindeki gerçek 'Google Maps Scraper' (compass~crawler-google-places) Actor'ü kullanılır. "
        "Suriye içinde ve Kilis/Gaziantep'te Arapça veya Türkçe sektör terimleriyle işletme, telefon ve adres çekebilirsiniz. "
        "Suriye içi harita verileri bölgeye göre sınırlı olabilir; Kilis/Gaziantep sonuçları daha yoğun döner."
    )

    token = st.text_input("Apify API Token", type="password", key="apify_token")
    c1, c2 = st.columns(2)
    with c1:
        search_terms = st.text_input(
            "Aranacak sektör / işletme terimleri (virgülle ayırın)",
            value="مواد غذائية بالجملة, تاجر جملة, استيراد وتصدير"
        )
        location = st.text_input(
            "Konum (Şehir / Ülke)",
            value="Damascus, Syria"
        )
    with c2:
        max_places = st.slider("Maksimum kayıt", 5, 50, 15)
        lang = st.selectbox("Dil", ["ar", "tr", "en"], index=0)

    if st.button("🚀 Google Maps Tara ve Sisteme Ekle", type="primary", use_container_width=True):
        if not token:
            st.warning("Apify API Token girin.")
        else:
            terms = [t.strip() for t in search_terms.split(",") if t.strip()]
            with st.spinner("İşletmeler taranıyor..."):
                items, err = fetch_google_maps_leads(token, terms, location, max_places, lang)
            if err:
                st.error(err)
            elif not items:
                st.warning("Sonuç dönmedi. Konum adını veya Apify kotanızı kontrol edin.")
            else:
                new_rows = []
                for it in items:
                    phone_raw = it.get("phone") or it.get("phoneUnformatted") or ""
                    phone_norm = normalize_phone(phone_raw, "963" if "Syria" in location or "سوريا" in location else "90")
                    new_rows.append({
                        "Firma": it.get("title", "-"),
                        "Şehir": it.get("city", location),
                        "Ülke": it.get("countryCode", "SY" if "Syria" in location else "TR"),
                        "Kategori": it.get("categoryName", "-"),
                        "Telefon": phone_norm,
                        "Web Sitesi": it.get("website", ""),
                        "Adres": it.get("address", ""),
                        "Kaynak": "Google Maps (Apify)",
                        "Öncelik": "",
                        "Durum": "Yeni",
                        "Not": "",
                        "Son Temas": ""
                    })
                df_new = pd.DataFrame(new_rows)
                combined = pd.concat([st.session_state["leads"], df_new], ignore_index=True)
                combined = combined.drop_duplicates(subset=["Firma", "Telefon", "Adres"])
                combined["Öncelik"] = combined.apply(score_lead, axis=1)
                st.session_state["leads"] = combined
                st.success(f"{len(df_new)} kayıt tarandı, mükerrerler ayıklandı. Toplam kayıt: {len(combined)}")

    st.dataframe(st.session_state["leads"], use_container_width=True)

# =========================================================
# TAB 2 — LİSTE YÜKLE & NORMALLEŞTİR
# =========================================================
with tab_import:
    st.header("Dış kaynaklı listeleri (Syria Directory, Ticaret Odası, Fuar) içe aktar")
    st.markdown(
        "Syria Directory uygulamasından veya ticaret odası/fuar listelerinden kopyaladığınız CSV/Excel dosyalarını yükleyin. "
        "Sistem telefonları uluslararası formata çevirir, mükerrerleri temizler ve öncelik skoru atar."
    )

    uploaded = st.file_uploader("CSV veya Excel yükleyin", type=["csv", "xlsx"])
    if uploaded:
        try:
            if uploaded.name.endswith(".csv"):
                df_in = pd.read_csv(uploaded)
            else:
                df_in = pd.read_excel(uploaded)

            st.write("Yüklenen sütunlar:", list(df_in.columns))
            col_company = st.selectbox("Firma adı sütunu", df_in.columns, index=0)
            col_phone = st.selectbox("Telefon sütunu", df_in.columns, index=min(1, len(df_in.columns)-1))
            col_city = st.selectbox("Şehir sütunu (varsa)", ["Yok"] + list(df_in.columns))
            default_cc = st.selectbox("Varsayılan ülke kodu", ["963 (Suriye)", "90 (Türkiye)"])

            if st.button("📥 İçe Aktar ve Normalleştir"):
                cc = "963" if default_cc.startswith("963") else "90"
                rows = []
                for _, r in df_in.iterrows():
                    phone = normalize_phone(r.get(col_phone, ""), cc)
                    city = r.get(col_city, "") if col_city != "Yok" else ""
                    rows.append({
                        "Firma": str(r.get(col_company, "")).strip(),
                        "Şehir": str(city).strip(),
                        "Ülke": "SY" if cc == "963" else "TR",
                        "Kategori": "",
                        "Telefon": phone,
                        "Web Sitesi": "",
                        "Adres": "",
                        "Kaynak": f"Dosya: {uploaded.name}",
                        "Öncelik": "",
                        "Durum": "Yeni",
                        "Not": "",
                        "Son Temas": ""
                    })
                df_norm = pd.DataFrame(rows)
                combined = pd.concat([st.session_state["leads"], df_norm], ignore_index=True)
                combined = combined.drop_duplicates(subset=["Firma", "Telefon"])
                combined["Öncelik"] = combined.apply(score_lead, axis=1)
                st.session_state["leads"] = combined
                st.success(f"Toplam benzersiz kayıt: {len(combined)}")
        except Exception as e:
            st.error(f"Dosya okunamadı: {e}")

    st.subheader("Mevcut Lead Havuzu")
    st.dataframe(st.session_state["leads"], use_container_width=True)

# =========================================================
# TAB 3 — WHATSAPP / ARAPÇA TEMAS MOTORU
# =========================================================
with tab_outreach:
    st.header("Otomatik Arapça İlk Temas ve WhatsApp Başlatıcı")
    c1, c2, c3 = st.columns(3)
    with c1:
        my_name = st.text_input("Sizin adınız", value="Ahmet Yılmaz")
        my_company = st.text_input("Firma adınız", value="Örnek İhracat A.Ş.")
    with c2:
        product = st.text_input("Ürün grubunuz", value="مواد التغليف والكرتون / Ambalaj")
        custom_pitch = st.text_input("Özel Arapça tanıtım cümlesi (opsiyonel)", value="")
    with c3:
        filter_city = st.selectbox("Şehir filtresi", ["Tümü"] + sorted(st.session_state["leads"]["Şehir"].dropna().unique().tolist()))

    arabic_msg = generate_arabic_intro(my_name, my_company, product, custom_pitch=custom_pitch)
    st.subheader("Üretilen Arapça İlk Temas Mesajı")
    st.code(arabic_msg, language=None)
    st.caption("Türkçe karşılığı: " + generate_turkish_translation(my_name, my_company, product))

    leads_df = st.session_state["leads"].copy()
    if filter_city != "Tümü":
        leads_df = leads_df[leads_df["Şehir"] == filter_city]

    leads_df["WhatsApp Linki"] = leads_df["Telefon"].apply(lambda p: build_wa_link(p, arabic_msg))

    st.subheader("Temas Listesi (Tek Tıkla WhatsApp)")
    st.dataframe(
        leads_df[["Firma", "Şehir", "Telefon", "Öncelik", "Durum", "WhatsApp Linki"]],
        use_container_width=True,
        column_config={
            "WhatsApp Linki": st.column_config.LinkColumn("WhatsApp ile Aç")
        }
    )

    if st.button("✅ Bu Listeyi 'WhatsApp Gönderildi' Olarak İşaretle"):
        st.session_state["leads"]["Durum"] = st.session_state["leads"].apply(
            lambda r: "WhatsApp gönderildi" if (filter_city == "Tümü" or r["Şehir"] == filter_city) and r["Telefon"] else r["Durum"],
            axis=1
        )
        st.success("Durumlar güncellendi.")

# =========================================================
# TAB 4 — RESMİ KANAL TALEP YAZILARI
# =========================================================
with tab_official:
    st.header("Ticaret Odası, Suriye Masası ve Müşavirlik İçin Hazır Talep Yazıları")
    st.write("Aşağıdaki kurumlara doğrudan gönderebileceğiniz Arapça/Türkçe taslaklar üretilir.")

    sector = st.text_input("Hedef sektörünüz", value="Ambalaj ve gıda ambalajı")
    city_target = st.selectbox("Hedef şehir", ["Şam", "Halep", "Humus", "Kilis", "Gaziantep"])

    tr_template = (
        f"Sayın Yetkili,\n\n"
        f"Firmamız {my_company}, {sector} alanında üretim ve ihracat yapmaktadır. "
        f"{city_target} bölgesinde ithalat ve toptan dağıtım yapan küçük ve orta ölçekli üyelerinizin / işletmelerin "
        f"iletişim listesini paylaşabilir misiniz?\n\n"
        f"Saygılarımızla,\n{my_name} - {my_company}"
    )

    ar_template = (
        f"تحية طيبة،\n\n"
        f"نحن شركة {my_company} المتخصصة في مجال {sector} في تركيا. "
        f"نرجو تزويدنا بقائمة تواصل للشركات الصغيرة والمتوسطة العاملة في مجال الاستيراد والتوزيع بالجملة في {city_target}.\n\n"
        f"مع خالص التقدير،\n{my_name} - {my_company}"
    )

    st.subheader("Arapça Taslak")
    st.code(ar_template, language=None)
    st.subheader("Türkçe Taslak")
    st.code(tr_template, language=None)

    st.subheader("Kurum İletişim Bilgileri")
    st.markdown("""
- **Gaziantep Ticaret Odası — Suriye Masası:** Ahmet Halil · +90 531 884 92 45 · ahmethalil@gto.org.tr
- **Kilis Ticaret ve Sanayi Odası (KİTSO):** 0348 813 99 74
- **Suriye Ticaret Odaları Federasyonu:** https://fedcommsyr.sy
- **T.C. Şam Ticaret Müşavirliği:** sam@ticaret.gov.tr · +963 936 101 152
- **Aracı firmalar:** MEDENIA, EL RIDVAN
""")

# =========================================================
# TAB 5 — TAKİP & RAPOR
# =========================================================
with tab_report:
    st.header("Lead Takip ve Dışa Aktarma")
    edited = st.data_editor(
        st.session_state["leads"],
        num_rows="dynamic",
        use_container_width=True,
        key="leads_editor"
    )
    st.session_state["leads"] = edited

    csv_bytes = st.session_state["leads"].to_csv(index=False).encode("utf-8-sig")
    st.download_button(
        "⬇️ Lead Listesini CSV İndir",
        data=csv_bytes,
        file_name="suriye_kobi_lead_listesi.csv",
        mime="text/csv",
        use_container_width=True
    )

    if st.button("🗑️ Tüm Lead Havuzunu Temizle"):
        st.session_state["leads"] = pd.DataFrame(columns=st.session_state["leads"].columns)
        st.rerun()
