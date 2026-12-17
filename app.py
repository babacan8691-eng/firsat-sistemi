# app.py - PARÇA 1
# Suriye İçi KOBİ Alıcı Bulma, Normalleştirme ve Otomatik Temas Sistemi

import streamlit as st
import pandas as pd
import requests
import re
import io
import zipfile
import smtplib
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from urllib.parse import quote
from datetime import date

st.set_page_config(page_title="Suriye İçi KOBİ Sistemi", page_icon="🇸🇾", layout="wide")

# =========================================================
# SURİYE ŞEHİRLERİ KOORDİNATLARI (Güney,Batı,Kuzey,Doğu)
# =========================================================
SYRIA_CITIES = {
    "Şam (Damascus)": {"bbox": "33.42,36.18,33.60,36.38", "en": "Damascus", "ar": "دمشق"},
    "Halep (Aleppo)": {"bbox": "36.10,37.05,36.32,37.30", "en": "Aleppo", "ar": "حلب"},
    "Humus (Homs)": {"bbox": "34.62,36.62,34.82,36.82", "en": "Homs", "ar": "حمص"},
    "Lazkiye (Latakia)": {"bbox": "35.45,35.70,35.65,35.90", "en": "Latakia", "ar": "اللاذقية"},
    "Hama": {"bbox": "34.95,36.65,35.20,36.90", "en": "Hama", "ar": "حماة"},
    "Tartus": {"bbox": "34.80,35.80,35.00,36.00", "en": "Tartus", "ar": "طرطوس"},
    "İdlib (Idlib)": {"bbox": "35.85,36.55,36.05,36.75", "en": "Idlib", "ar": "إدلب"},
    "Deraa": {"bbox": "32.55,36.00,32.80,36.25", "en": "Daraa", "ar": "درعا"},
    "Rakka (Raqqa)": {"bbox": "35.85,38.90,36.05,39.10", "en": "Raqqa", "ar": "الرقة"},
    "Deyrizor (Deir ez-Zor)": {"bbox": "35.25,40.05,35.45,40.25", "en": "Deir ez-Zor", "ar": "دير الزور"}
}

# Erişilebilirliği yüksek sunucular önce denenecek
OVERPASS_ENDPOINTS = [
    "https://maps.mail.ru/osm/tools/overpass/api/interpreter",
    "https://overpass.private.coffee/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
    "https://overpass.osm.ch/api/interpreter",
    "https://overpass-api.de/api/interpreter",
    "https://lz4.overpass-api.de/api/interpreter",
]

EXCLUDE_NAMES = [
    "a101", "bim", "şok", "sok", "migros", "carrefour", "file market", "hakmar",
    "metro", "macrocenter", "lidl", "koçtaş", "koctas", "beko", "vestel", "turkcell"
]

RETAIL_ONLY_SHOPS = {
    "supermarket", "convenience", "greengrocer", "butcher", "bakery",
    "pastry", "kiosk", "newsagent", "tobacco", "mobile_phone", "clothes",
    "shoes", "fashion", "boutique"
}

# =========================================================
# YARDIMCI FONKSİYONLAR
# =========================================================

def normalize_phone_sy(raw_phone):
    if not raw_phone:
        return ""
    digits = re.sub(r"\D", "", str(raw_phone))
    if not digits:
        return ""
    if digits.startswith("00963"):
        return "+" + digits[2:]
    if digits.startswith("963"):
        return "+" + digits
    if digits.startswith("0") and len(digits) >= 8:
        return "+963" + digits[1:]
    if len(digits) >= 8:
        return "+963" + digits
    return "+" + digits


def build_wa_link(phone, message):
    if not phone:
        return ""
    clean = re.sub(r"\D", "", phone)
    if not clean:
        return ""
    return f"https://wa.me/{clean}?text={quote(message)}"


def build_mailto_link(email, subject, body):
    if not email or "@" not in str(email):
        return ""
    return f"mailto:{email}?subject={quote(subject)}&body={quote(body)}"


def generate_messages(company_name, my_name, my_firm, product_tr, product_ar, city=""):
    city_ar = f" في {city}" if city else ""
    city_tr = f" ({city})" if city else ""
    msg_ar = (
        f"السلام عليكم شركة {company_name}،\n"
        f"أنا {my_name} من شركة {my_firm} في تركيا{city_ar}.\n"
        f"نعمل في مجال {product_ar}.\n"
        f"نود التعرف على شركتكم الكريمة ومناقشة إمكانية التعاون وتوريد منتجاتنا إلى السوق السوري.\n"
        f"هل يمكنني إرسال الكتالوج والأسعار للمسؤول عن المشتريات أو الاستيراد؟\n"
        f"شكراً لكم."
    )
    msg_tr = (
        f"Merhaba {company_name},\n"
        f"Ben {my_firm} firmasından {my_name}{city_tr}.\n"
        f"{product_tr} alanında üretim/ihracat yapıyoruz.\n"
        f"Firmanızı tanımak ve Suriye pazarına tedarik konusunda iş birliği imkânlarını görüşmek istiyoruz.\n"
        f"Satın alma veya ithalat sorumlusuna katalog ve fiyat listemizi iletebilir miyim?\n"
        f"Teşekkürler."
    )
    return msg_ar, msg_tr


def score_lead(row):
    score = 0
    if row.get("Telefon"):
        score += 45
    if row.get("E-posta"):
        score += 30
    if row.get("Web Sitesi"):
        score += 10
    if row.get("Adres"):
        score += 10
    if row.get("Şehir") in ["Şam", "Halep", "Humus", "Lazkiye", "Hama", "Tartus"]:
        score += 15
    return min(score, 100)


def is_valid_syrian_sme(name, tags):
    if not name:
        return False
    name_l = str(name).lower()
    if any(ex in name_l for ex in EXCLUDE_NAMES):
        return False
    shop_tag = str(tags.get("shop", "")).lower()
    office_tag = str(tags.get("office", "")).lower()
    craft_tag = str(tags.get("craft", "")).lower()
    industrial_tag = str(tags.get("industrial", "")).lower()
    combined = " ".join([
        name_l, shop_tag, office_tag, craft_tag, industrial_tag,
        str(tags.get("description", "")).lower()
    ])
    trade_words = [
        "wholesale", "toptan", "import", "export", "trade", "company", "office",
        "industrial", "craft", "factory", "distributor", "supplier", "warehouse",
        "تجارة", "جملة", "استيراد", "تصدير", "مكتب", "شركة", "معمل", "مستودع", "توزيع", "مصنع"
    ]
    if any(w in combined for w in trade_words):
        return True
    if shop_tag in RETAIL_ONLY_SHOPS:
        return False
    if office_tag or craft_tag or industrial_tag:
        return True
    return False


def fetch_via_nominatim(city_info, keywords, max_results=40):
    """Overpass tamamen engellenirse Nominatim (OSM arama) yedeği."""
    headers = {"User-Agent": "SyriaSME-B2B-Research/2.0"}
    queries = [
        f"wholesale {city_info['en']} Syria",
        f"trading company {city_info['en']} Syria",
        f"import export {city_info['en']} Syria",
        f"تجارة جملة {city_info['ar']}",
        f"استيراد وتصدير {city_info['ar']}",
    ]
    rows = []
    per_q = max(5, max_results // len(queries))
    for q in queries:
        try:
            r = requests.get(
                "https://nominatim.openstreetmap.org/search",
                params={
                    "q": q, "format": "json", "addressdetails": 1,
                    "extratags": 1, "limit": per_q
                },
                headers=headers, timeout=25
            )
            if r.status_code != 200:
                continue
            for item in r.json():
                name = item.get("display_name", "").split(",")[0].strip()
                if not name:
                    continue
                extra = item.get("extratags") or {}
                phone = extra.get("phone") or extra.get("contact:phone") or ""
                email = extra.get("email") or extra.get("contact:email") or ""
                website = extra.get("website") or ""
                if any(ex in name.lower() for ex in EXCLUDE_NAMES):
                    continue
                rows.append({
                    "Firma": name,
                    "Şehir": city_info["en"],
                    "Kategori": item.get("type") or "Ticaret / KOBİ",
                    "Telefon": normalize_phone_sy(phone),
                    "E-posta": email,
                    "Web Sitesi": website,
                    "Adres": item.get("display_name", ""),
                    "Kaynak": f"Nominatim Yedek ({city_info['en']})",
                    "Öncelik": 0,
                    "Durum": "Yeni",
                    "Son Temas": ""
                })
        except Exception:
            continue
    return rows


@st.cache_data(ttl=3600, show_spinner=False)
def fetch_syria_osm_leads(city_name, keywords, max_results=60):
    city_info = SYRIA_CITIES.get(city_name, SYRIA_CITIES["Şam (Damascus)"])
    bbox = city_info["bbox"]
    short_city = city_name.split("(")[0].strip()

    # Daha hafif ve hızlı sorgu
    query = f"""
    [out:json][timeout:25];
    (
      nwr["office"]({bbox});
      nwr["craft"]({bbox});
      nwr["industrial"]({bbox});
      nwr["shop"~"wholesale|trade|hardware|fabric|furniture|building_materials|electronics|general",i]({bbox});
      nwr["name"~"جملة|استيراد|تصدير|تجارة|مكتب|شركة|معمل|مستودع|توزيع|مصنع",i]({bbox});
    );
    out center tags {max_results};
    """

    headers = {
        "User-Agent": "SyriaSME-B2B-Research/2.0 (Streamlit App)",
        "Accept": "application/json"
    }

    elements = []
    endpoint_errors = []
    for endpoint in OVERPASS_ENDPOINTS:
        try:
            resp = requests.post(endpoint, data={"data": query}, headers=headers, timeout=25)
            resp.raise_for_status()
            data = resp.json()
            elements = data.get("elements", [])
            if elements:
                break
        except Exception as e:
            endpoint_errors.append(f"{endpoint}: {e}")
            continue

    kw_list = [k.strip().lower() for k in keywords.split(",") if k.strip()]
    rows = []

    # 1) Overpass başarılıysa işle
    for el in elements:
        tags = el.get("tags", {})
        name = tags.get("name", "") or tags.get("operator", "") or tags.get("name:ar", "")
        if not name or not is_valid_syrian_sme(name, tags):
            continue

        combined_text = " ".join([
            name.lower(), str(tags.get("shop", "")).lower(),
            str(tags.get("office", "")).lower(), str(tags.get("craft", "")).lower(),
            str(tags.get("industrial", "")).lower()
        ])
        if kw_list and not any(k in combined_text for k in kw_list):
            continue

        phone = tags.get("phone") or tags.get("contact:phone") or tags.get("mobile") or ""
        email = tags.get("email") or tags.get("contact:email") or ""
        website = tags.get("website") or tags.get("contact:website") or ""
        street = tags.get("addr:street", "")
        house = tags.get("addr:housenumber", "")
        address = f"{street} {house}".strip() or short_city + ", Suriye"

        rows.append({
            "Firma": name,
            "Şehir": short_city,
            "Kategori": tags.get("office") or tags.get("shop") or tags.get("craft") or tags.get("industrial") or "Ticaret / KOBİ",
            "Telefon": normalize_phone_sy(phone),
            "E-posta": email,
            "Web Sitesi": website,
            "Adres": address,
            "Kaynak": f"Suriye OSM ({short_city})",
            "Öncelik": 0,
            "Durum": "Yeni",
            "Son Temas": ""
        })

    # 2) Overpass hiç sonuç vermediyse veya engellendiyse Nominatim yedeğini dene
    used_fallback = False
    if not rows:
        used_fallback = True
        rows = fetch_via_nominatim(city_info, keywords, max_results)

    if not rows:
        err_tail = endpoint_errors[-1] if endpoint_errors else "Kayıt dönmedi"
        return [], f"Overpass ve Nominatim yedeği sonuç vermedi. Son Overpass hatası: {err_tail}"

    df = pd.DataFrame(rows)
    df = df.drop_duplicates(subset=["Firma", "Telefon", "Adres"])
    df["Öncelik"] = df.apply(score_lead, axis=1)
    df = df.sort_values(by="Öncelik", ascending=False)

    note = "Nominatim yedeği kullanıldı." if used_fallback else None
    return df.to_dict("records"), note


# =========================================================
# SESSION STATE
# =========================================================
if "leads" not in st.session_state:
    st.session_state["leads"] = pd.DataFrame(columns=[
        "Firma", "Şehir", "Kategori", "Telefon", "E-posta", "Web Sitesi",
        "Adres", "Kaynak", "Öncelik", "Durum", "Son Temas"
    ])

st.title("🇸🇾 SURİYE İÇİ KOBİ ALICI SİSTEMİ")
st.caption(
    "Doğrudan Suriye sınırları içindeki (Şam, Halep, Humus, Lazkiye, Hama, Tartus, İdlib, Deraa) "
    "toptancı, ithalatçı, distribütör ve KOBİ'lere odaklanır. API anahtarı gerektirmez; "
    "otomatik Arapça/Türkçe WhatsApp ve e-posta temasları hazırlar."
)

tab_find, tab_import, tab_outreach, tab_official, tab_report = st.tabs([
    "🔍 Suriye İçi Otomatik Tara",
    "📥 Toplu Yapıştır / Liste Yükle",
    "📱 Otomatik WhatsApp & E-posta",
    "🏛️ Ticaret Odaları & Resmi Yazılar",
    "📁 Takip & Rapor"
])

# =========================================================
# TAB 1 — SURİYE İÇİ OTOMATİK TARAMA
# =========================================================
with tab_find:
    st.header("Suriye Şehirlerinde Toptancı ve KOBİ Tara (Anahtarsız)")
    st.info(
        "OpenStreetMap Overpass API (yedek sunucularla) ve engellenirse otomatik Nominatim yedeği kullanılır. "
        "Türkiye'deki zincir marketler ve perakende dükkanlar filtrelenir."
    )

    c1, c2 = st.columns(2)
    with c1:
        selected_city = st.selectbox("Suriye Şehri", list(SYRIA_CITIES.keys()), index=0)
        keywords = st.text_input(
            "Anahtar kelimeler (virgülle ayırın; boş bırakırsanız tüm ticari kayıtlar gelir)",
            value="تجارة, جملة, استيراد, تصدير, مكتب, wholesale, import, export, trade, industrial"
        )
    with c2:
        max_res = st.slider("Maksimum kayıt", 20, 100, 60)
        st.caption("Öneri: Şam, Halep veya Humus'ta anahtar kelimeleri geniş tutun veya boş bırakın.")

    if st.button("🚀 Seçili Suriye Şehrini Tara", type="primary", use_container_width=True):
        with st.spinner(f"{selected_city} taranıyor..."):
            records, note_or_err = fetch_syria_osm_leads(selected_city, keywords, max_res)

        if not records:
            st.error(note_or_err)
        else:
            if note_or_err:
                st.warning(note_or_err)
            df_new = pd.DataFrame(records)
            combined = pd.concat([st.session_state["leads"], df_new], ignore_index=True)
            combined = combined.drop_duplicates(subset=["Firma", "Telefon", "Adres"])
            combined["Öncelik"] = combined.apply(score_lead, axis=1)
            st.session_state["leads"] = combined
            st.success(f"{len(df_new)} Suriyeli KOBİ kaydı bulundu. Toplam havuz: {len(combined)}")

    st.subheader("Mevcut Suriye KOBİ Havuzu")
    st.dataframe(st.session_state["leads"], use_container_width=True) # app.py - PARÇA 2 (1. Parçanın hemen altına yapıştırın)

# =========================================================
# TAB 2 — TOPLU YAPIŞTIR / LİSTE YÜKLE
# =========================================================
with tab_import:
    st.header("Suriye İşletme Dizinlerinden Liste Yükle veya Toplu Yapıştır")
    st.caption(
        "SyriaYP (syriayp.com), companydata.com, Şam/Halep/Humus Ticaret Odası listeleri veya "
        "WhatsApp/Facebook gruplarından kopyaladığınız metinleri yapıştırın. Telefonlar +963 formatına çevrilir."
    )

    st.subheader("A) Serbest Metin / Liste Yapıştırma")
    raw_text = st.text_area(
        "Her satıra bir firma veya ham liste:",
        height=180,
        placeholder="Örnek:\nشركة النور للتجارة - 0933123456 - حلب - info@alnour.sy\nمؤسسة الشام للاستيراد - 0112233445 - دمشق"
    )
    default_city_parse = st.selectbox(
        "Metinde şehir yoksa varsayılan şehir:",
        ["Şam", "Halep", "Humus", "Lazkiye", "Hama", "Tartus", "İdlib", "Deraa"],
        index=0
    )

    if st.button("📥 Yapıştırılan Metni Ayrıştır ve Sisteme Ekle"):
        if not raw_text.strip():
            st.warning("Lütfen metin yapıştırın.")
        else:
            parsed_rows = []
            for line in raw_text.splitlines():
                line = line.strip()
                if not line:
                    continue
                email_match = re.search(r"[\w\.-]+@[\w\.-]+\.\w+", line)
                email = email_match.group(0) if email_match else ""
                phone_match = re.search(r"(\+?963|00963|0)?\d[\d\s\-]{6,14}\d", line)
                phone_raw = phone_match.group(0) if phone_match else ""
                phone = normalize_phone_sy(phone_raw)

                city = default_city_parse
                city_keywords = {
                    "Şam": ["دمشق", "damascus", "şam"],
                    "Halep": ["حلب", "aleppo", "halep"],
                    "Humus": ["حمص", "homs", "humus"],
                    "Lazkiye": ["اللاذقية", "latakia", "lazkiye"],
                    "Hama": ["حماة", "hama"],
                    "Tartus": ["طرطوس", "tartus"],
                    "İdlib": ["إدلب", "idlib"],
                    "Deraa": ["درعا", "dera", "deraa"]
                }
                for cname, keys in city_keywords.items():
                    if any(k in line.lower() for k in keys):
                        city = cname
                        break

                name = line
                if email:
                    name = name.replace(email, "")
                if phone_raw:
                    name = name.replace(phone_raw, "")
                name = re.sub(r"[-|,;/]+", " ", name).strip()
                if not name:
                    name = f"Suriye Firması {len(parsed_rows)+1}"
                if any(ex in name.lower() for ex in EXCLUDE_NAMES):
                    continue

                parsed_rows.append({
                    "Firma": name,
                    "Şehir": city,
                    "Kategori": "SyriaYP / Dizin KOBİ",
                    "Telefon": phone,
                    "E-posta": email,
                    "Web Sitesi": "",
                    "Adres": city + ", Suriye",
                    "Kaynak": "Toplu Yapıştırma / Dizin",
                    "Öncelik": 0,
                    "Durum": "Yeni",
                    "Son Temas": ""
                })

            if parsed_rows:
                df_p = pd.DataFrame(parsed_rows)
                combined = pd.concat([st.session_state["leads"], df_p], ignore_index=True)
                combined = combined.drop_duplicates(subset=["Firma", "Telefon", "E-posta"])
                combined["Öncelik"] = combined.apply(score_lead, axis=1)
                st.session_state["leads"] = combined
                st.success(f"{len(parsed_rows)} satır eklendi. Toplam havuz: {len(combined)}")
            else:
                st.warning("Ayrıştırılabilir satır bulunamadı.")

    st.divider()
    st.subheader("B) CSV / Excel Dosyası Yükle")
    uploaded = st.file_uploader("CSV veya Excel dosyası", type=["csv", "xlsx"])
    if uploaded:
        try:
            df_in = pd.read_csv(uploaded) if uploaded.name.endswith(".csv") else pd.read_excel(uploaded)
            cols = list(df_in.columns)
            c1, c2, c3, c4 = st.columns(4)
            col_firm = c1.selectbox("Firma Sütunu", cols, index=0)
            col_phone = c2.selectbox("Telefon Sütunu", ["Yok"] + cols, index=min(1, len(cols)))
            col_email = c3.selectbox("E-posta Sütunu", ["Yok"] + cols)
            col_city = c4.selectbox("Şehir Sütunu", ["Yok"] + cols)

            if st.button("📥 Dosyayı İçe Aktar"):
                rows = []
                for _, r in df_in.iterrows():
                    phone_val = r.get(col_phone, "") if col_phone != "Yok" else ""
                    email_val = str(r.get(col_email, "")).strip() if col_email != "Yok" else ""
                    city_val = str(r.get(col_city, default_city_parse)).strip() if col_city != "Yok" else default_city_parse
                    rows.append({
                        "Firma": str(r.get(col_firm, "")).strip(),
                        "Şehir": city_val,
                        "Kategori": "Yüklenen Dizin KOBİ",
                        "Telefon": normalize_phone_sy(phone_val),
                        "E-posta": email_val,
                        "Web Sitesi": "",
                        "Adres": city_val + ", Suriye",
                        "Kaynak": f"Dosya: {uploaded.name}",
                        "Öncelik": 0,
                        "Durum": "Yeni",
                        "Son Temas": ""
                    })
                df_norm = pd.DataFrame(rows)
                combined = pd.concat([st.session_state["leads"], df_norm], ignore_index=True)
                combined = combined.drop_duplicates(subset=["Firma", "Telefon", "E-posta"])
                combined["Öncelik"] = combined.apply(score_lead, axis=1)
                st.session_state["leads"] = combined
                st.success(f"Dosyadan {len(df_norm)} kayıt eklendi. Toplam: {len(combined)}")
        except Exception as e:
            st.error(f"Dosya okunamadı: {e}")

# =========================================================
# TAB 3 — OTOMATİK WHATSAPP & E-POSTA MOTORU
# =========================================================
with tab_outreach:
    st.header("Otomatik Arapça / Türkçe Mesaj ve Gönderim Merkezi")
    c1, c2, c3 = st.columns(3)
    with c1:
        my_name = st.text_input("Adınız Soyadınız", value="Ahmet Yılmaz", key="my_name")
        my_firm = st.text_input("Firma Adınız", value="Örnek İhracat A.Ş.", key="my_firm")
    with c2:
        product_tr = st.text_input("Ürün (Türkçe)", value="gıda ambalajı ve ambalaj malzemeleri", key="product_tr")
        product_ar = st.text_input("Ürün (Arapça)", value="مواد التغليف والتعبئة", key="product_ar")
    with c3:
        city_opts = ["Tümü"] + sorted(st.session_state["leads"]["Şehir"].dropna().unique().tolist())
        filter_city = st.selectbox("Şehir Filtresi", city_opts, key="filter_city")

    leads_df = st.session_state["leads"].copy()
    if filter_city != "Tümü" and not leads_df.empty:
        leads_df = leads_df[leads_df["Şehir"] == filter_city]

    subject_common = f"تعاون تجاري - {my_firm} / İş Birliği Teklifi"

    if not leads_df.empty:
        msg_ar_list, msg_tr_list, wa_links, mail_links = [], [], [], []
        for _, row in leads_df.iterrows():
            m_ar, m_tr = generate_messages(row["Firma"], my_name, my_firm, product_tr, product_ar, row["Şehir"])
            msg_ar_list.append(m_ar)
            msg_tr_list.append(m_tr)
            wa_links.append(build_wa_link(row["Telefon"], m_ar))
            mail_links.append(build_mailto_link(row["E-posta"], subject_common, m_ar))

        leads_df["Hazır Mesaj (Arapça)"] = msg_ar_list
        leads_df["Hazır Mesaj (Türkçe)"] = msg_tr_list
        leads_df["WhatsApp Gönder"] = wa_links
        leads_df["E-posta Gönder"] = mail_links

        st.subheader("Firmalar İçin Otomatik Hazırlanan Mesajlar")
        st.dataframe(
            leads_df[["Firma", "Şehir", "Telefon", "E-posta", "Öncelik", "WhatsApp Gönder", "Hazır Mesaj (Arapça)"]],
            use_container_width=True,
            column_config={
                "WhatsApp Gönder": st.column_config.LinkColumn("WhatsApp ile Aç"),
                "Hazır Mesaj (Arapça)": st.column_config.TextColumn("Arapça Mesaj", width="large")
            }
        )

        st.divider()
        st.subheader("📧 Toplu Otomatik E-posta Gönderimi (SMTP)")
        with st.expander("SMTP Ayarlarını Aç ve E-posta Gönder"):
            sc1, sc2, sc3 = st.columns(3)
            smtp_host = sc1.text_input("SMTP Sunucu", value="smtp.gmail.com")
            smtp_port = sc2.number_input("Port", value=587)
            smtp_user = sc3.text_input("Gönderen E-posta")
            smtp_pass = st.text_input("Uygulama Şifresi (App Password)", type="password")
            send_lang = st.radio("E-posta Dili", ["Arapça", "Türkçe"], horizontal=True)

            valid_emails = leads_df[leads_df["E-posta"].astype(str).str.contains("@", na=False)]
            st.write(f"Geçerli e-posta adresi olan firma sayısı: **{len(valid_emails)}**")

            if st.button("🚀 Seçili Firmalara Otomatik E-posta Gönder"):
                if not (smtp_user and smtp_pass):
                    st.warning("Gönderen e-posta ve uygulama şifresi gerekli.")
                elif valid_emails.empty:
                    st.warning("Listede geçerli e-posta adresi bulunmuyor.")
                else:
                    sent = 0
                    for _, row in valid_emails.iterrows():
                        body_text = row["Hazır Mesaj (Arapça)"] if send_lang == "Arapça" else row["Hazır Mesaj (Türkçe)"]
                        msg = MIMEMultipart()
                        msg["From"] = smtp_user
                        msg["To"] = row["E-posta"]
                        msg["Subject"] = subject_common
                        msg.attach(MIMEText(body_text, "plain", "utf-8"))
                        try:
                            server = smtplib.SMTP(smtp_host, int(smtp_port))
                            server.starttls()
                            server.login(smtp_user, smtp_pass)
                            server.send_message(msg)
                            server.quit()
                            sent += 1
                        except Exception as ex:
                            st.error(f"{row['E-posta']} gönderilemedi: {ex}")
                    if sent:
                        st.success(f"{sent} firmaya otomatik e-posta gönderildi.")
    else:
        st.info("Önce 1. veya 2. sekmeden Suriye içi firma listesi ekleyin.")

# =========================================================
# TAB 4 — TİCARET ODALARI & RESMİ YAZILAR
# =========================================================
with tab_official:
    st.header("Suriye Ticaret Odaları ve Müşavirlik İçin Hazır Talep Yazıları")

    my_name_v = st.session_state.get("my_name", "Ahmet Yılmaz")
    my_firm_v = st.session_state.get("my_firm", "Örnek İhracat A.Ş.")
    product_tr_v = st.session_state.get("product_tr", "gıda ambalajı ve ambalaj malzemeleri")
    product_ar_v = st.session_state.get("product_ar", "مواد التغليف والتعبئة")

    ar_official = (
        f"تحية طيبة،\n\n"
        f"نحن شركة {my_firm_v} في تركيا، نعمل في مجال {product_ar_v}. "
        f"نرجو تزويدنا بقائمة تواصل للشركات الصغيرة والمتوسطة العاملة في مجال الاستيراد والتوزيع بالجملة في سوريا (دمشق، حلب، حمص).\n\n"
        f"مع خالص التقدير،\n{my_name_v}"
    )
    tr_official = (
        f"Sayın Yetkili,\n\n"
        f"Türkiye merkezli {my_firm_v} firması olarak {product_tr_v} alanında faaliyet gösteriyoruz. "
        f"Suriye içinde (Şam, Halep, Humus) ithalat ve toptan dağıtım yapan küçük ve orta ölçekli üyelerinizin iletişim listesini paylaşabilir misiniz?\n\n"
        f"Saygılarımızla,\n{my_name_v}"
    )

    st.subheader("Arapça Taslak")
    st.code(ar_official, language=None)
    st.subheader("Türkçe Taslak")
    st.code(tr_official, language=None)

    st.subheader("Doğrudan İletişim Kurulacak Kurumlar")
    st.markdown("""
- **Suriye Ticaret Odaları Federasyonu:** https://fedcommsyr.sy
- **Şam Ticaret Odası:** info@dcc.sy · +963 11 9935
- **Halep Ticaret Odası:** aleppochambercom@gmail.com · +963 960 609 200
- **Humus Ticaret Odası:** https://homschamber.com
- **T.C. Şam Ticaret Müşavirliği:** sam@ticaret.gov.tr · +963 936 101 152
""")

# =========================================================
# TAB 5 — TAKİP & RAPOR
# =========================================================
with tab_report:
    st.header("Lead Takip Panosu ve Dışa Aktarma")

    if not st.session_state["leads"].empty:
        edited = st.data_editor(
            st.session_state["leads"],
            num_rows="dynamic",
            use_container_width=True,
            key="final_syria_editor"
        )
        st.session_state["leads"] = edited

        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("suriye_kobi_listesi.csv", edited.to_csv(index=False).encode("utf-8-sig"))
        st.download_button(
            "⬇️ TÜM SURİYE KOBİ LİSTESİNİ İNDİR (ZIP)",
            data=buf.getvalue(),
            file_name="suriye_ici_kobi_arastirma.zip",
            mime="application/zip",
            use_container_width=True
        )

        if st.button("🗑️ Listeyi Temizle"):
            st.session_state["leads"] = pd.DataFrame(columns=st.session_state["leads"].columns)
            st.rerun()
    else:
        st.info("Henüz kayıt yok. 1. sekmeden Suriye şehirlerini tarayın veya 2. sekmeden liste yükleyin.")
