# app.py - PARÇA 1
# Suriye İçi KOBİ Bulma: SyriaYP Dizini + DuckDuckGo/Bing Arama Motoru Kazıma

import streamlit as st
import pandas as pd
import requests
import re
import io
import zipfile
import smtplib
import time
from bs4 import BeautifulSoup
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from urllib.parse import quote, quote_plus, urljoin
from datetime import date

st.set_page_config(page_title="Suriye KOBİ | SyriaYP + Arama Motoru", page_icon="🇸🇾", layout="wide")

# =========================================================
# SABİTLER
# =========================================================
SYRIAYP_BASE = "https://www.syriayp.com"
SYRIAYP_CATEGORIES = {
    "İthalat ve İhracat Acenteleri": "/category/Import_and_Export_agents",
    "Yurt Dışı İşletmeler": "/category/Overseas_business",
    "Ticaret Şirketleri": "/category/Trading_companies",
    "Sanayi Şirketleri": "/category/Industrial_companies",
    "Toptancılar": "/category/Wholesalers",
}

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/120.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "ar,en-US;q=0.9,tr;q=0.8",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
}

EXCLUDE_NAMES = [
    "a101", "bim", "şok", "sok", "migros", "carrefour", "hakmar", "metro",
    "macrocenter", "lidl", "koçtaş", "koctas", "beko", "vestel", "turkcell"
]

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


def detect_city(text):
    mapping = {
        "Şam": ["دمشق", "damascus", "şam"],
        "Halep": ["حلب", "aleppo", "halep"],
        "Humus": ["حمص", "homs", "humus"],
        "Lazkiye": ["اللاذقية", "latakia", "lazkiye"],
        "Hama": ["حماة", "hama"],
        "Tartus": ["طرطوس", "tartus"],
        "İdlib": ["إدلب", "idlib"],
        "Deraa": ["درعا", "dera", "deraa"],
    }
    tl = str(text).lower()
    for cname, keys in mapping.items():
        if any(k in tl for k in keys):
            return cname
    return "Suriye"


# =========================================================
# SYRIAYP KAZIYICI
# =========================================================

def parse_syriayp_listing(html, category_label):
    """SyriaYP kategori sayfasındaki şirket kartlarını ayrıştırır."""
    soup = BeautifulSoup(html, "html.parser")
    rows = []

    # Şirket bağlantılarını bul (company/ID/slug yapısı)
    links = soup.select("a[href*='/company/']")
    seen = set()
    for a in links:
        href = a.get("href", "")
        name = a.get_text(" ", strip=True)
        if not name or href in seen:
            continue
        seen.add(href)

        # Bağlantının bulunduğu kartı (parent container) bul
        card = a.find_parent(["div", "li", "article"]) or a.parent
        card_text = card.get_text(" ", strip=True) if card else name

        # Telefon yakala (Suriye formatları: 963..., 11-..., 21-..., 31-... vb.)
        phone_match = re.search(
            r"(\+?963[\d\s\-]{7,}|00963[\d\s\-]{7,}|(?:0)?\d{1,2}[\-\s]\d{6,8}|\b\d{8,10}\b)",
            card_text
        )
        phone_raw = phone_match.group(0) if phone_match else ""
        phone = normalize_phone_sy(phone_raw)

        # Adres ve şehir
        address = card_text.replace(name, "").strip(" -|,")
        city = detect_city(card_text)

        if any(ex in name.lower() for ex in EXCLUDE_NAMES):
            continue

        rows.append({
            "Firma": name,
            "Şehir": city,
            "Kategori": category_label,
            "Telefon": phone,
            "E-posta": "",
            "Web Sitesi": "",
            "Adres": address or city + ", Suriye",
            "Kaynak": f"SyriaYP ({category_label})",
            "Öncelik": 0,
            "Durum": "Yeni",
            "Son Temas": ""
        })
    return rows


@st.cache_data(ttl=3600, show_spinner=False)
def fetch_syriayp_pages(category_slug, pages=2, max_results=60):
    """SyriaYP kategori sayfalarını sırayla çeker."""
    rows = []
    errors = []
    for page in range(1, pages + 1):
        url = f"{SYRIAYP_BASE}{category_slug}/{page}" if page > 1 else f"{SYRIAYP_BASE}{category_slug}"
        try:
            resp = requests.get(url, headers=HEADERS, timeout=25)
            if resp.status_code == 403:
                errors.append(f"Sayfa {page}: 403 Forbidden (Cloudflare engeli)")
                break
            resp.raise_for_status()
            page_rows = parse_syriayp_listing(resp.text, category_slug)
            rows.extend(page_rows)
            if len(rows) >= max_results:
                break
            time.sleep(1.2)  # nazik bekleme
        except Exception as e:
            errors.append(f"Sayfa {page}: {e}")
            break
    return rows[:max_results], errors


# =========================================================
# ARAMA MOTORU KAZIYICILARI (DuckDuckGo Lite & Bing)
# =========================================================

def parse_duckduckgo_lite(html):
    soup = BeautifulSoup(html, "html.parser")
    results = []
    for row in soup.select("tr"):
        link = row.select_one("a.result-link")
        snippet = row.select_one("td.result-snippet")
        if link:
            results.append({
                "title": link.get_text(" ", strip=True),
                "url": link.get("href", ""),
                "snippet": snippet.get_text(" ", strip=True) if snippet else ""
            })
    return results


@st.cache_data(ttl=3600, show_spinner=False)
def fetch_duckduckgo(query, max_results=15):
    url = "https://lite.duckduckgo.com/lite/"
    try:
        resp = requests.post(url, data={"q": query}, headers=HEADERS, timeout=20)
        resp.raise_for_status()
        return parse_duckduckgo_lite(resp.text)[:max_results], None
    except Exception as e:
        return [], f"DuckDuckGo hatası: {e}"


@st.cache_data(ttl=3600, show_spinner=False)
def fetch_bing(query, max_results=15):
    url = f"https://www.bing.com/search?q={quote_plus(query)}&setlang=en-us"
    try:
        resp = requests.get(url, headers=HEADERS, timeout=20)
        resp.raise_for_status()
        soup = BeautifulSoup(resp.text, "html.parser")
        results = []
        for li in soup.select("li.b_algo"):
            a = li.select_one("h2 a")
            p = li.select_one("p")
            if a:
                results.append({
                    "title": a.get_text(" ", strip=True),
                    "url": a.get("href", ""),
                    "snippet": p.get_text(" ", strip=True) if p else ""
                })
        return results[:max_results], None
    except Exception as e:
        return [], f"Bing hatası: {e}"


# =========================================================
# SESSION STATE
# =========================================================
if "leads" not in st.session_state:
    st.session_state["leads"] = pd.DataFrame(columns=[
        "Firma", "Şehir", "Kategori", "Telefon", "E-posta", "Web Sitesi",
        "Adres", "Kaynak", "Öncelik", "Durum", "Son Temas"
    ])

# =========================================================
# BAŞLIK VE SEKMELER
# =========================================================
st.title("🇸🇾 SURİYE İÇİ KOBİ ALICI SİSTEMİ")
st.caption(
    "SyriaYP işletme dizini ve DuckDuckGo/Bing arama motoru üzerinden Suriye içi toptancı, ithalatçı ve KOBİ'leri bulur. "
    "Telefonlar +963 formatına çevrilir; Arapça/Türkçe otomatik mesaj ve WhatsApp/e-posta bağlantıları üretilir."
)

tab_syriayp, tab_search, tab_import, tab_outreach, tab_report = st.tabs([
    "🔍 SyriaYP Dizini Tara",
    "🌐 Arama Motoru (DDG/Bing)",
    "📥 Toplu Yapıştır / Yükle",
    "📱 Otomatik WhatsApp & E-posta",
    "📁 Takip & Rapor"
])

# =========================================================
# TAB 1 — SYRIAYP DİZİNİ TARAMA
# =========================================================
with tab_syriayp:
    st.header("SyriaYP İşletme Dizini (İthalat/İhracat, Toptan, Ticaret)")
    st.info(
        "SyriaYP, Suriye'nin en büyük işletme dizinidir (188.000+ kayıt). "
        "Kategori sayfalarında firma adı, adres ve telefon görünür; e-postalar çoğunlukla üyelik arkasındadır. "
        "Cloudflare engeli (403) alırsanız 2. sekmedeki arama motoru yedeğini kullanın."
    )

    c1, c2, c3 = st.columns(3)
    with c1:
        cat_label = st.selectbox("Kategori", list(SYRIAYP_CATEGORIES.keys()))
    with c2:
        pages = st.slider("Taranacak sayfa sayısı", 1, 5, 2)
    with c3:
        max_res = st.slider("Maksimum kayıt", 20, 100, 60)

    if st.button("🚀 SyriaYP Kategorisini Tara", type="primary", use_container_width=True):
        slug = SYRIAYP_CATEGORIES[cat_label]
        with st.spinner(f"{cat_label} taranıyor..."):
            records, errs = fetch_syriayp_pages(slug, pages, max_res)

        if errs:
            for e in errs:
                st.warning(e)

        if not records:
            st.warning(
                "Kayıt dönmedi. SyriaYP Cloudflare tarafından engellenmiş olabilir (403). "
                "Aşağıdaki 'Arama Motoru' sekmesinden DuckDuckGo/Bing ile devam edin."
            )
        else:
            df_new = pd.DataFrame(records)
            combined = pd.concat([st.session_state["leads"], df_new], ignore_index=True)
            combined = combined.drop_duplicates(subset=["Firma", "Telefon", "Adres"])
            combined["Öncelik"] = combined.apply(score_lead, axis=1)
            st.session_state["leads"] = combined
            st.success(f"{len(df_new)} kayıt bulundu. Toplam havuz: {len(combined)}")

    st.subheader("Mevcut Suriye KOBİ Havuzu")
    st.dataframe(st.session_state["leads"], use_container_width=True) # app.py - PARÇA 2 (1. Parçanın hemen altına yapıştırın)

# =========================================================
# TAB 2 — ARAMA MOTORU (DuckDuckGo / Bing)
# =========================================================
with tab_search:
    st.header("Arama Motoru ile Suriyeli İthalatçı / Toptancı Bulma")
    st.caption(
        "DuckDuckGo Lite veya Bing üzerinden Arapça/İngilizce sorgular atarak SyriaYP dışındaki "
        "firma sayfalarını, dizinleri ve ticari profilleri bulur. Sonuçlardan firma adı, telefon ve şehir çıkarılır."
    )

    c1, c2, c3 = st.columns([2, 1, 1])
    with c1:
        engine = st.selectbox("Arama Motoru", ["DuckDuckGo Lite", "Bing"])
        base_query = st.text_input(
            "Temel sorgu (şehir ve sektör eklenir)",
            value="import export trading company"
        )
    with c2:
        city_query = st.selectbox(
            "Hedef Şehir",
            ["Damascus", "Aleppo", "Homs", "Latakia", "Hama", "Tartus", "Idlib", "Daraa"]
        )
    with c3:
        max_search = st.slider("Sonuç sayısı", 5, 25, 15)

    full_query = f"{base_query} {city_query} Syria"
    st.code(f"Oluşturulan sorgu: {full_query}", language=None)

    if st.button("🌐 Arama Motorunda Tara", type="primary", use_container_width=True):
        with st.spinner(f"{engine} taranıyor..."):
            if engine == "DuckDuckGo Lite":
                results, err = fetch_duckduckgo(full_query, max_search)
            else:
                results, err = fetch_bing(full_query, max_search)

        if err:
            st.error(err)
        elif not results:
            st.warning("Sonuç dönmedi. Sorguyu değiştirip tekrar deneyin.")
        else:
            rows = []
            for r in results:
                title = r.get("title", "")
                snippet = r.get("snippet", "")
                url = r.get("url", "")
                combined_text = f"{title} {snippet}"

                # Telefon yakala
                phone_match = re.search(r"(\+?963[\d\s\-]{7,}|00963[\d\s\-]{7,}|(?:0)?\d{1,2}[\-\s]\d{6,8})", combined_text)
                phone = normalize_phone_sy(phone_match.group(0)) if phone_match else ""

                # E-posta yakala
                email_match = re.search(r"[\w\.-]+@[\w\.-]+\.\w+", combined_text)
                email = email_match.group(0) if email_match else ""

                city = detect_city(combined_text)

                # Firma adı: başlıktan temizle
                firm_name = re.sub(r"[-|–].*", "", title).strip()
                if not firm_name:
                    firm_name = title[:60]

                if any(ex in firm_name.lower() for ex in EXCLUDE_NAMES):
                    continue

                rows.append({
                    "Firma": firm_name,
                    "Şehir": city,
                    "Kategori": "Arama Motoru Sonucu",
                    "Telefon": phone,
                    "E-posta": email,
                    "Web Sitesi": url,
                    "Adres": city + ", Suriye",
                    "Kaynak": f"{engine}: {full_query}",
                    "Öncelik": 0,
                    "Durum": "Yeni",
                    "Son Temas": ""
                })

            if rows:
                df_res = pd.DataFrame(rows)
                combined = pd.concat([st.session_state["leads"], df_res], ignore_index=True)
                combined = combined.drop_duplicates(subset=["Firma", "Telefon", "Web Sitesi"])
                combined["Öncelik"] = combined.apply(score_lead, axis=1)
                st.session_state["leads"] = combined
                st.success(f"{len(df_res)} sonuç işlendi. Toplam havuz: {len(combined)}")
            else:
                st.warning("Sonuçlardan firma bilgisi çıkarılamadı.")

    st.subheader("Mevcut Havuz")
    st.dataframe(st.session_state["leads"], use_container_width=True)

# =========================================================
# TAB 3 — TOPLU YAPIŞTIR / LİSTE YÜKLE
# =========================================================
with tab_import:
    st.header("Hazır Listeleri veya Kopyalanan Metinleri Sisteme Aktar")
    st.caption("SyriaYP sayfalarından kopyaladığınız metinleri, ticaret odası listelerini veya CSV/Excel dosyalarını yükleyin.")

    raw_text = st.text_area(
        "Her satıra bir firma (Firma, telefon, şehir, e-posta içerebilir):",
        height=160,
        placeholder="Örnek:\nشركة النور للتجارة - 0933123456 - حلب - info@alnour.sy\nAl-Mimas Trading, +963 944 123 456, Homs"
    )
    default_city = st.selectbox("Varsayılan şehir", ["Şam", "Halep", "Humus", "Lazkiye", "Hama", "Tartus", "İdlib", "Deraa"])

    if st.button("📥 Yapıştırılan Metni Ayrıştır"):
        if not raw_text.strip():
            st.warning("Metin yapıştırın.")
        else:
            parsed = []
            for line in raw_text.splitlines():
                line = line.strip()
                if not line:
                    continue
                email_m = re.search(r"[\w\.-]+@[\w\.-]+\.\w+", line)
                email = email_m.group(0) if email_m else ""
                phone_m = re.search(r"(\+?963|00963|0)?\d[\d\s\-]{6,14}\d", line)
                phone_raw = phone_m.group(0) if phone_m else ""
                phone = normalize_phone_sy(phone_raw)

                name = line
                if email: name = name.replace(email, "")
                if phone_raw: name = name.replace(phone_raw, "")
                name = re.sub(r"[-|,;/]+", " ", name).strip() or f"Suriye Firması {len(parsed)+1}"
                if any(ex in name.lower() for ex in EXCLUDE_NAMES):
                    continue

                parsed.append({
                    "Firma": name,
                    "Şehir": detect_city(line) if detect_city(line) != "Suriye" else default_city,
                    "Kategori": "Toplu Yapıştırma",
                    "Telefon": phone,
                    "E-posta": email,
                    "Web Sitesi": "",
                    "Adres": default_city + ", Suriye",
                    "Kaynak": "Toplu Yapıştırma",
                    "Öncelik": 0,
                    "Durum": "Yeni",
                    "Son Temas": ""
                })

            if parsed:
                df_p = pd.DataFrame(parsed)
                combined = pd.concat([st.session_state["leads"], df_p], ignore_index=True)
                combined = combined.drop_duplicates(subset=["Firma", "Telefon", "E-posta"])
                combined["Öncelik"] = combined.apply(score_lead, axis=1)
                st.session_state["leads"] = combined
                st.success(f"{len(parsed)} satır eklendi. Toplam: {len(combined)}")

    uploaded = st.file_uploader("CSV / Excel Yükle", type=["csv", "xlsx"])
    if uploaded:
        try:
            df_in = pd.read_csv(uploaded) if uploaded.name.endswith(".csv") else pd.read_excel(uploaded)
            cols = list(df_in.columns)
            c1, c2, c3 = st.columns(3)
            col_f = c1.selectbox("Firma Sütunu", cols, index=0)
            col_p = c2.selectbox("Telefon Sütunu", ["Yok"] + cols, index=min(1, len(cols)))
            col_e = c3.selectbox("E-posta Sütunu", ["Yok"] + cols)
            if st.button("📥 Dosyayı İçe Aktar"):
                rows = []
                for _, r in df_in.iterrows():
                    rows.append({
                        "Firma": str(r.get(col_f, "")).strip(),
                        "Şehir": default_city,
                        "Kategori": "Dosya Yükleme",
                        "Telefon": normalize_phone_sy(r.get(col_p, "") if col_p != "Yok" else ""),
                        "E-posta": str(r.get(col_e, "")).strip() if col_e != "Yok" else "",
                        "Web Sitesi": "",
                        "Adres": default_city + ", Suriye",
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
                st.success(f"{len(df_norm)} kayıt eklendi. Toplam: {len(combined)}")
        except Exception as e:
            st.error(f"Dosya okunamadı: {e}")

# =========================================================
# TAB 4 — OTOMATİK WHATSAPP & E-POSTA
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
        st.subheader("📧 Toplu Otomatik E-posta (SMTP)")
        with st.expander("SMTP Ayarlarını Aç"):
            sc1, sc2, sc3 = st.columns(3)
            smtp_host = sc1.text_input("SMTP Sunucu", value="smtp.gmail.com")
            smtp_port = sc2.number_input("Port", value=587)
            smtp_user = sc3.text_input("Gönderen E-posta")
            smtp_pass = st.text_input("Uygulama Şifresi", type="password")
            send_lang = st.radio("E-posta Dili", ["Arapça", "Türkçe"], horizontal=True)

            valid_emails = leads_df[leads_df["E-posta"].astype(str).str.contains("@", na=False)]
            st.write(f"Geçerli e-posta adresi olan firma: **{len(valid_emails)}**")

            if st.button("🚀 Seçili Firmalara E-posta Gönder"):
                if not (smtp_user and smtp_pass):
                    st.warning("E-posta ve şifre gerekli.")
                elif valid_emails.empty:
                    st.warning("Geçerli e-posta yok.")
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
                        st.success(f"{sent} firmaya e-posta gönderildi.")
    else:
        st.info("Önce 1., 2. veya 3. sekmeden firma listesi ekleyin.")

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
            "⬇️ TÜM LİSTEYİ İNDİR (ZIP)",
            data=buf.getvalue(),
            file_name="suriye_kobi_arastirma.zip",
            mime="application/zip",
            use_container_width=True
        )

        if st.button("🗑️ Listeyi Temizle"):
            st.session_state["leads"] = pd.DataFrame(columns=st.session_state["leads"].columns)
            st.rerun()
    else:
        st.info("Henüz kayıt yok. 1. sekmeden SyriaYP'yi veya 2. sekmeden arama motorunu tarayın.")
