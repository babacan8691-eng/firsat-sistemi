# app.py - PARÇA 1
# API Anahtarsız, Çoklu Sunucu Destekli Suriye/Sınır (Gaziantep & Kilis) KOBİ Sistemi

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

st.set_page_config(page_title="Gaziantep & Kilis KOBİ Sistemi", page_icon="🤝", layout="wide")

# =========================================================
# YEDEK OVERPASS SUNUCULARI
# =========================================================
OVERPASS_ENDPOINTS = [
    "https://overpass-api.de/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
    "https://overpass.private.coffee/api/interpreter",
    "https://overpass.osm.ch/api/interpreter",
    "https://maps.mail.ru/osm/tools/overpass/api/interpreter",
    "https://lz4.overpass-api.de/api/interpreter",
]

# =========================================================
# YARDIMCI FONKSİYONLAR
# =========================================================

def normalize_phone(raw_phone, default_cc="90"):
    if not raw_phone:
        return ""
    digits = re.sub(r"\D", "", str(raw_phone))
    if not digits:
        return ""
    # Türkiye (+90)
    if digits.startswith("90") and len(digits) >= 12:
        return "+" + digits
    if digits.startswith("0") and len(digits) == 11 and digits[1] == "5":
        return "+90" + digits[1:]
    if len(digits) == 10 and digits.startswith("5"):
        return "+90" + digits
    # Suriye (+963)
    if digits.startswith("963"):
        return "+" + digits
    if digits.startswith("00963"):
        return "+" + digits[2:]
    if default_cc == "963":
        if digits.startswith("0"):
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
        f"Ben Gaziantep merkezli {my_firm} firmasından {my_name}{city_tr}.\n"
        f"{product_tr} alanında üretim/ihracat yapıyoruz.\n"
        f"Firmanızı tanımak ve Suriye/sınır hattı pazarına tedarik konusunda iş birliği imkânlarını görüşmek istiyoruz.\n"
        f"Satın alma veya ithalat sorumlusuna katalog ve fiyat listemizi iletebilir miyim?\n"
        f"Teşekkürler."
    )
    return msg_ar, msg_tr


def score_lead(row):
    score = 0
    if row.get("Telefon"):
        score += 40
    if row.get("E-posta"):
        score += 30
    if row.get("Web Sitesi"):
        score += 15
    if row.get("Şehir") in ["Gaziantep", "Kilis", "Şam", "Halep", "Humus"]:
        score += 15
    return min(score, 100)


@st.cache_data(ttl=3600, show_spinner=False)
def fetch_osm_leads(keywords, max_results=40):
    bbox = "36.65,36.95,37.25,37.65"  # Gaziantep & Kilis sınır hattı
    query = f"""
    [out:json][timeout:25];
    (
      node["shop"]({bbox});
      way["shop"]({bbox});
      node["office"]({bbox});
      node["craft"]({bbox});
      node["industrial"]({bbox});
    );
    out center tags {max_results};
    """
    headers = {
        "User-Agent": "GaziantepKilisKobiApp/1.0 (contact: info@example.com)",
        "Referer": "https://gaziantepkilis-kobi.streamlit.app/"
    }

    last_error = None
    for endpoint in OVERPASS_ENDPOINTS:
        try:
            resp = requests.post(
                endpoint,
                data={"data": query},
                headers=headers,
                timeout=35
            )
            resp.raise_for_status()
            elements = resp.json().get("elements", [])
            if elements:
                break
        except Exception as e:
            last_error = e
            continue
    else:
        return [], f"Tüm Overpass sunucuları başarısız oldu. Son hata: {last_error}"

    kw_list = [k.strip().lower() for k in keywords.split(",") if k.strip()]
    rows = []
    for el in elements:
        tags = el.get("tags", {})
        name = tags.get("name", "") or tags.get("operator", "")
        if not name:
            continue
        combined_text = " ".join([
            name, tags.get("shop", ""), tags.get("office", ""),
            tags.get("craft", ""), tags.get("industrial", ""),
            tags.get("description", "")
        ]).lower()
        if kw_list and not any(k in combined_text for k in kw_list):
            if not any(w in combined_text for w in ["wholesale", "toptan", "import", "export", "trade", "market"]):
                continue
        phone = tags.get("phone") or tags.get("contact:phone") or tags.get("mobile") or ""
        email = tags.get("email") or tags.get("contact:email") or ""
        website = tags.get("website") or tags.get("contact:website") or ""
        city = tags.get("addr:city") or ("Kilis" if "kilis" in combined_text else "Gaziantep")
        street = tags.get("addr:street", "")
        house = tags.get("addr:housenumber", "")
        address = f"{street} {house}".strip()
        rows.append({
            "Firma": name,
            "Şehir": city,
            "Kategori": tags.get("shop") or tags.get("office") or tags.get("craft") or "Ticaret",
            "Telefon": normalize_phone(phone, "90"),
            "E-posta": email,
            "Web Sitesi": website,
            "Adres": address,
            "Kaynak": "OSM / Sınır Hattı",
            "Öncelik": 0,
            "Durum": "Yeni",
            "Son Temas": ""
        })

    df = pd.DataFrame(rows)
    if not df.empty:
        df = df.drop_duplicates(subset=["Firma", "Telefon", "E-posta", "Adres"])
        df["Öncelik"] = df.apply(score_lead, axis=1)
        df = df.sort_values(by="Öncelik", ascending=False)
    return df.to_dict("records"), None

# =========================================================
# SESSION STATE
# =========================================================
if "leads" not in st.session_state:
    st.session_state["leads"] = pd.DataFrame(columns=[
        "Firma", "Şehir", "Kategori", "Telefon", "E-posta", "Web Sitesi",
        "Adres", "Kaynak", "Öncelik", "Durum", "Son Temas"
    ])

st.title("🤝 GAZİANTEP & KİLİS KOBİ ALICI SİSTEMİ")
st.caption("API anahtarı olmadan açık harita verisiyle çalışır. Konumunuz Gaziantep & Kilis sınır hattına sabitlenmiştir. WhatsApp ve e-posta mesajlarını otomatik hazırlar.")

tab_find, tab_import, tab_outreach, tab_official, tab_report = st.tabs([
    "🔍 Anahtarsız Otomatik Bul (Gaziantep & Kilis)",
    "📥 Manuel / Hazır Liste Yükle",
    "📱 Otomatik WhatsApp & E-posta",
    "🏛️ Resmi Kanal Yazıları",
    "📁 Takip & Rapor"
])

# =========================================================
# TAB 1 — ANAHTARSIZ OTOMATİK BULMA
# =========================================================
with tab_find:
    st.header("Gaziantep & Kilis Sınır Hattında Toptancı / KOBİ Tara")
    st.info(
        "Bu bölüm OpenStreetMap verisini kullanır; API anahtarı veya ücret gerektirmez. "
        "Gaziantep ve Kilis'teki toptancılar, ticaret ofisleri, gıda/tekstil/ambalaj işletmeleri taranır. "
        "Sistem, ana sunucu yanıt vermezse otomatik olarak yedek sunucuları dener."
    )
    c1, c2 = st.columns([2, 1])
    with c1:
        keywords = st.text_input(
            "Sektör / anahtar kelimeler (virgülle ayırın)",
            value="toptan, gıda, ambalaj, tekstil, ithalat, ihracat, market, wholesale"
        )
    with c2:
        max_res = st.slider("Maksimum kayıt", 20, 100, 50)

    if st.button("🚀 Gaziantep & Kilis İşletmelerini Çek", type="primary", use_container_width=True):
        with st.spinner("OpenStreetMap üzerinden sınır hattı taranıyor (yedek sunucular denenecek)..."):
            records, err = fetch_osm_leads(keywords, max_res)
        if err:
            st.error(err)
        elif not records:
            st.warning("Kayıt bulunamadı. Anahtar kelimeleri genişletmeyi deneyin (ör. sadece 'toptan' veya 'market').")
        else:
            df_new = pd.DataFrame(records)
            combined = pd.concat([st.session_state["leads"], df_new], ignore_index=True)
            combined = combined.drop_duplicates(subset=["Firma", "Telefon", "Adres"])
            combined["Öncelik"] = combined.apply(score_lead, axis=1)
            st.session_state["leads"] = combined
            st.success(f"{len(df_new)} kayıt bulundu. Toplam benzersiz havuz: {len(combined)}")

    st.dataframe(st.session_state["leads"], use_container_width=True) # app.py - PARÇA 2 (1. Parçanın hemen altına yapıştırın)

# =========================================================
# TAB 2 — MANUEL / HAZIR LİSTE YÜKLE
# =========================================================
with tab_import:
    st.header("Elinizdeki veya Saha Listelerini Sisteme Yükle")
    st.write("Kilis Murtaza Caddesi, Gaziantep Toptancılar Sitesi veya ticaret odası listelerini CSV/Excel olarak yükleyin.")
    uploaded = st.file_uploader("CSV veya Excel dosyası", type=["csv", "xlsx"])
    if uploaded:
        try:
            df_in = pd.read_csv(uploaded) if uploaded.name.endswith(".csv") else pd.read_excel(uploaded)
            cols = list(df_in.columns)
            c1, c2, c3, c4 = st.columns(4)
            col_firm = c1.selectbox("Firma", cols, index=0)
            col_phone = c2.selectbox("Telefon", cols, index=min(1, len(cols)-1))
            col_email = c3.selectbox("E-posta", ["Yok"] + cols)
            col_city = c4.selectbox("Şehir", ["Yok"] + cols)
            if st.button("📥 Listeyi Sisteme Aktar"):
                rows = []
                for _, r in df_in.iterrows():
                    rows.append({
                        "Firma": str(r.get(col_firm, "")).strip(),
                        "Şehir": str(r.get(col_city, "Gaziantep")).strip() if col_city != "Yok" else "Gaziantep",
                        "Kategori": "Sınır Ticareti / KOBİ",
                        "Telefon": normalize_phone(r.get(col_phone, ""), "90"),
                        "E-posta": str(r.get(col_email, "")).strip() if col_email != "Yok" else "",
                        "Web Sitesi": "",
                        "Adres": "",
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
                st.success(f"İçe aktarıldı. Güncel havuz: {len(combined)} firma.")
        except Exception as e:
            st.error(f"Dosya okunamadı: {e}")

    st.subheader("Hızlı Tekil Firma Ekle")
    with st.form("manual_add", clear_on_submit=True):
        c1, c2, c3 = st.columns(3)
        f_name = c1.text_input("Firma Adı")
        f_city = c2.selectbox("Şehir", ["Gaziantep", "Kilis", "Şam", "Halep", "Humus"])
        f_phone = c3.text_input("Telefon (05... veya +963...)")
        f_email = st.text_input("E-posta (varsa)")
        if st.form_submit_button("Firmayı Ekle"):
            if f_name:
                new_row = pd.DataFrame([{
                    "Firma": f_name, "Şehir": f_city, "Kategori": "Manuel KOBİ",
                    "Telefon": normalize_phone(f_phone, "90"), "E-posta": f_email,
                    "Web Sitesi": "", "Adres": "", "Kaynak": "Manuel",
                    "Öncelik": score_lead({"Telefon": f_phone, "E-posta": f_email, "Şehir": f_city}),
                    "Durum": "Yeni", "Son Temas": ""
                }])
                st.session_state["leads"] = pd.concat([st.session_state["leads"], new_row], ignore_index=True)
                st.success("Firma eklendi.")
                st.rerun()

# =========================================================
# TAB 3 — OTOMATİK WHATSAPP & E-POSTA MOTORU
# =========================================================
with tab_outreach:
    st.header("Otomatik Mesaj Hazırlama ve Gönderim Merkezi")
    st.caption("Sistem tüm firmalar için Arapça ve Türkçe mesajları otomatik hazırlar. WhatsApp tek tıkla açılır; E-postaları SMTP ile toplu gönderebilirsiniz.")
    c1, c2, c3 = st.columns(3)
    with c1:
        my_name = st.text_input("Adınız Soyadınız", value="Ahmet Yılmaz")
        my_firm = st.text_input("Firma Adınız", value="Gaziantep İhracat A.Ş.")
    with c2:
        product_tr = st.text_input("Ürün (Türkçe)", value="gıda ambalajı ve karton kutu")
        product_ar = st.text_input("Ürün (Arapça)", value="مواد التغليف والكرتون")
    with c3:
        filter_city = st.selectbox("Şehir Filtresi", ["Tümü"] + sorted(st.session_state["leads"]["Şehir"].dropna().unique().tolist()))

    leads_df = st.session_state["leads"].copy()
    if filter_city != "Tümü":
        leads_df = leads_df[leads_df["Şehir"] == filter_city]

    msg_ar_list, msg_tr_list, wa_links = [], [], []
    subject_common = f"İş Birliği Teklifi - {my_firm}"
    for _, row in leads_df.iterrows():
        m_ar, m_tr = generate_messages(row["Firma"], my_name, my_firm, product_tr, product_ar, row["Şehir"])
        msg_ar_list.append(m_ar)
        msg_tr_list.append(m_tr)
        wa_links.append(build_wa_link(row["Telefon"], m_ar))

    leads_df["Hazır Mesaj (Arapça)"] = msg_ar_list
    leads_df["Hazır Mesaj (Türkçe)"] = msg_tr_list
    leads_df["WhatsApp Gönder"] = wa_links

    st.subheader("Tüm Firmalar İçin Otomatik Hazırlanan Mesajlar ve Bağlantılar")
    st.dataframe(
        leads_df[["Firma", "Şehir", "Telefon", "E-posta", "WhatsApp Gönder", "Hazır Mesaj (Arapça)"]],
        use_container_width=True,
        column_config={"WhatsApp Gönder": st.column_config.LinkColumn("WhatsApp ile Aç")}
    )

    st.divider()
    st.subheader("📧 E-postaları Otomatik Toplu Gönder (SMTP)")
    with st.expander("SMTP Ayarlarını Girip Toplu E-posta Gönder"):
        sc1, sc2, sc3 = st.columns(3)
        smtp_host = sc1.text_input("SMTP Sunucu", value="smtp.gmail.com")
        smtp_port = sc2.number_input("Port", value=587)
        smtp_user = sc3.text_input("Gönderen E-posta Adresiniz")
        smtp_pass = st.text_input("Uygulama Şifresi (App Password)", type="password")
        send_lang = st.radio("E-posta Dili", ["Arapça", "Türkçe"], horizontal=True)
        valid_emails_df = leads_df[leads_df["E-posta"].str.contains("@", na=False)]
        st.write(f"Geçerli e-posta adresi bulunan firma sayısı: **{len(valid_emails_df)}**")
        if st.button("🚀 Seçili Firmalara Otomatik E-posta Gönder"):
            if not (smtp_user and smtp_pass):
                st.warning("E-posta ve uygulama şifresi gerekli.")
            elif valid_emails_df.empty:
                st.warning("Listede geçerli e-posta adresi yok.")
            else:
                sent_count = 0
                for _, row in valid_emails_df.iterrows():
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
                        sent_count += 1
                    except Exception as ex:
                        st.error(f"{row['E-posta']} gönderilemedi: {ex}")
                if sent_count:
                    st.success(f"{sent_count} firmaya otomatik e-posta gönderildi.")

    if st.button("✅ Listeyi 'Mesaj Hazırlandı / Gönderildi' Olarak İşaretle"):
        st.session_state["leads"]["Durum"] = "Temas hazırlandı"
        st.success("Durum güncellendi.")

# =========================================================
# TAB 4 — RESMİ KANAL YAZILARI
# =========================================================
with tab_official:
    st.header("Gaziantep Suriye Masası, KİTSO ve Müşavirlik İçin Hazır Yazılar")
    ar_official = (
        f"تحية طيبة،\n\n"
        f"نحن شركة {my_firm} في غازي عنتاب، نعمل في مجال {product_ar}. "
        f"نرجو تزويدنا بقائمة تواصل للشركات الصغيرة والمتوسطة العاملة في الاستيراد والتوزيع في غازي عنتاب وكيليس وحلب.\n\n"
        f"مع خالص التقدير،\n{my_name}"
    )
    tr_official = (
        f"Sayın Yetkili,\n\n"
        f"Gaziantep merkezli {my_firm} firması olarak {product_tr} alanında faaliyet gösteriyoruz. "
        f"Gaziantep ve Kilis'te ithalat/toptan dağıtım yapan Suriyeli KOBİ üyelerinizin iletişim listesini paylaşabilir misiniz?\n\n"
        f"Saygılarımızla,\n{my_name}"
    )
    st.subheader("Arapça Taslak")
    st.code(ar_official, language=None)
    st.subheader("Türkçe Taslak")
    st.code(tr_official, language=None)
    st.markdown("""
- **Gaziantep Ticaret Odası Suriye Masası:** Ahmet Halil · +90 531 884 92 45 · ahmethalil@gto.org.tr
- **Kilis Ticaret ve Sanayi Odası (KİTSO):** 0348 813 99 74
- **T.C. Şam Ticaret Müşavirliği:** sam@ticaret.gov.tr
""")

# =========================================================
# TAB 5 — TAKİP & RAPOR
# =========================================================
with tab_report:
    st.header("Takip Panosu ve Dışa Aktarma")
    edited = st.data_editor(st.session_state["leads"], num_rows="dynamic", use_container_width=True, key="final_editor")
    st.session_state["leads"] = edited
    st.download_button(
        "⬇️ Tüm Listeyi CSV İndir",
        data=st.session_state["leads"].to_csv(index=False).encode("utf-8-sig"),
        file_name="gaziantep_kilis_kobi_listesi.csv",
        mime="text/csv",
        use_container_width=True
    )
