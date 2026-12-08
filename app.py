import streamlit as st
import sqlite3
import pandas as pd
from datetime import date

st.set_page_config(
    page_title="Ürün Veri Araştırma Paneli",
    page_icon="🔎",
    layout="wide"
)

# VERİTABANI
conn = sqlite3.connect("panel.db", check_same_thread=False)
cur = conn.cursor()

cur.executescript("""
CREATE TABLE IF NOT EXISTS businesses (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT,
    country TEXT,
    category TEXT,
    url TEXT,
    review_date TEXT,
    notes TEXT
);

CREATE TABLE IF NOT EXISTS audits (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    business_id INTEGER,
    product_name TEXT,
    product_url TEXT,
    description TEXT,
    category TEXT,
    image TEXT,
    variants TEXT,
    specifications TEXT,
    issue TEXT,
    evidence TEXT,
    review_date TEXT
);

CREATE TABLE IF NOT EXISTS reports (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    business_id INTEGER,
    title TEXT,
    description TEXT,
    affected INTEGER,
    severity TEXT,
    evidence TEXT,
    verification TEXT
);

CREATE TABLE IF NOT EXISTS tracking (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    topic TEXT,
    discovery TEXT,
    audit TEXT,
    report TEXT,
    status TEXT,
    missing TEXT,
    review_date TEXT
);
""")
conn.commit()


def save(query, values):
    cur.execute(query, values)
    conn.commit()


def read(query):
    return pd.read_sql_query(query, conn)


# YAN MENÜ
st.sidebar.title("🔎 Araştırma Paneli")

page = st.sidebar.radio(
    "Ana Menü",
    [
        "Genel Bakış",
        "1 - İşletme Keşfi",
        "2 - Ürün Denetimi",
        "3 - Sorun Raporları",
        "4 - Araştırma Takibi"
    ]
)

st.sidebar.divider()
st.sidebar.caption("Ürün Veri Araştırma Sistemi v1.0")


# GENEL BAKIŞ
if page == "Genel Bakış":

    st.title("🔎 Ürün Veri Araştırma Paneli")
    st.write("İşletme keşfi ve ürün kataloğu analiz sistemi.")

    businesses = read("SELECT * FROM businesses")
    audits = read("SELECT * FROM audits")
    reports = read("SELECT * FROM reports")
    tracking = read("SELECT * FROM tracking")

    c1, c2, c3, c4 = st.columns(4)

    c1.metric("İşletmeler", len(businesses))
    c2.metric("Ürün Denetimleri", len(audits))
    c3.metric("Sorun Raporları", len(reports))
    c4.metric("Araştırmalar", len(tracking))

    st.divider()

    st.subheader("Son eklenen işletmeler")
    st.dataframe(businesses, use_container_width=True)

    st.subheader("Son ürün denetimleri")
    st.dataframe(audits, use_container_width=True)


# 1 - İŞLETME KEŞFİ
elif page == "1 - İşletme Keşfi":

    st.title("1 - İşletme Keşfi")
    st.write("Araştırılacak işletmeleri kaydet.")

    with st.form("business_form"):

        name = st.text_input("İşletme / Marka adı")
        country = st.text_input("Ülke")
        category = st.text_input("Ürün kategorisi")
        url = st.text_input("Katalog veya mağaza bağlantısı")
        review_date = st.date_input("İnceleme tarihi")
        notes = st.text_area("Araştırma notları")

        submitted = st.form_submit_button("İşletmeyi Kaydet")

        if submitted:
            if name.strip():
                save(
                    """INSERT INTO businesses
                    (name,country,category,url,review_date,notes)
                    VALUES (?,?,?,?,?,?)""",
                    (
                        name, country, category, url,
                        str(review_date), notes
                    )
                )
                st.success("İşletme kaydedildi.")
            else:
                st.error("İşletme adı gerekli.")

    st.divider()
    st.subheader("Kayıtlı işletmeler")
    st.dataframe(read("SELECT * FROM businesses"), use_container_width=True)


# 2 - ÜRÜN DENETİMİ
elif page == "2 - Ürün Denetimi":

    st.title("2 - Ürün Kataloğu Denetimi")

    businesses = read("SELECT id,name FROM businesses")

    if businesses.empty:
        st.warning("Önce işletme eklemelisin.")

    else:

        business_options = {
            f"{row['name']} - #{row['id']}": row["id"]
            for _, row in businesses.iterrows()
        }

        with st.form("audit_form"):

            selected = st.selectbox(
                "İşletme",
                list(business_options.keys())
            )

            product_name = st.text_input("Ürün adı")
            product_url = st.text_input("Ürün bağlantısı")

            st.subheader("Ürün bilgi kontrolü")

            description = st.selectbox(
                "Ürün açıklaması",
                ["Evet", "Hayır", "Belirsiz"]
            )

            category = st.selectbox(
                "Kategori bilgisi",
                ["Evet", "Hayır", "Belirsiz"]
            )

            image = st.selectbox(
                "Ürün görseli",
                ["Evet", "Hayır", "Belirsiz"]
            )

            variants = st.selectbox(
                "Varyant bilgisi",
                ["Evet", "Hayır", "Belirsiz"]
            )

            specifications = st.selectbox(
                "Teknik özellikler",
                ["Evet", "Hayır", "Belirsiz"]
            )

            issue = st.text_area("Gözlenen sorun")
            evidence = st.text_input("Kanıt bağlantısı")
            review_date = st.date_input("Denetim tarihi")

            submitted = st.form_submit_button("Denetimi Kaydet")

            if submitted:
                save(
                    """INSERT INTO audits
                    (business_id,product_name,product_url,
                    description,category,image,variants,
                    specifications,issue,evidence,review_date)
                    VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                    (
                        business_options[selected],
                        product_name,
                        product_url,
                        description,
                        category,
                        image,
                        variants,
                        specifications,
                        issue,
                        evidence,
                        str(review_date)
                    )
                )

                st.success("Ürün denetimi kaydedildi.")

    st.divider()
    st.subheader("Denetim kayıtları")
    st.dataframe(read("SELECT * FROM audits"), use_container_width=True)


# 3 - SORUN RAPORLARI
elif page == "3 - Sorun Raporları":

    st.title("3 - Sorun ve İhtiyaç Raporları")

    businesses = read("SELECT id,name FROM businesses")

    if businesses.empty:
        st.warning("Önce işletme eklemelisin.")

    else:

        business_options = {
            f"{row['name']} - #{row['id']}": row["id"]
            for _, row in businesses.iterrows()
        }

        with st.form("report_form"):

            selected = st.selectbox(
                "İşletme",
                list(business_options.keys())
            )

            title = st.text_input("Sorun başlığı")
            description = st.text_area("Sorunun açıklaması")

            affected = st.number_input(
                "Etkilenen ürün sayısı",
                min_value=0,
                step=1
            )

            severity = st.selectbox(
                "Önem seviyesi",
                ["Belirlenemedi", "Düşük", "Orta", "Yüksek"]
            )

            evidence = st.text_input("Kanıt bağlantısı")

            verification = st.selectbox(
                "Doğrulama",
                ["İncelenecek", "Doğrulandı", "Doğrulanamadı"]
            )

            submitted = st.form_submit_button("Raporu Kaydet")

            if submitted:
                if title.strip():
                    save(
                        """INSERT INTO reports
                        (business_id,title,description,affected,
                        severity,evidence,verification)
                        VALUES (?,?,?,?,?,?,?)""",
                        (
                            business_options[selected],
                            title,
                            description,
                            affected,
                            severity,
                            evidence,
                            verification
                        )
                    )

                    st.success("Rapor kaydedildi.")
                else:
                    st.error("Sorun başlığı gerekli.")

    st.divider()
    st.subheader("Kayıtlı raporlar")
    st.dataframe(read("SELECT * FROM reports"), use_container_width=True)


# 4 - ARAŞTIRMA TAKİBİ
elif page == "4 - Araştırma Takibi":

    st.title("4 - Araştırma ve İlerleme Takibi")

    with st.form("tracking_form"):

        topic = st.text_input("Araştırma konusu")

        discovery = st.selectbox(
            "İşletme keşfi",
            ["Başlanmadı", "Devam ediyor", "Tamamlandı"]
        )

        audit = st.selectbox(
            "Ürün denetimi",
            ["Başlanmadı", "Devam ediyor", "Tamamlandı"]
        )

        report = st.selectbox(
            "Rapor hazırlığı",
            ["Başlanmadı", "Devam ediyor", "Tamamlandı"]
        )

        status = st.selectbox(
            "Genel durum",
            ["Başlanmadı", "Devam ediyor", "Beklemede", "Tamamlandı"]
        )

        missing = st.text_input("Eksik kalan adım")
        review_date = st.date_input("Son kontrol tarihi")

        submitted = st.form_submit_button("Araştırmayı Kaydet")

        if submitted:
            if topic.strip():
                save(
                    """INSERT INTO tracking
                    (topic,discovery,audit,report,status,missing,review_date)
                    VALUES (?,?,?,?,?,?,?)""",
                    (
                        topic,
                        discovery,
                        audit,
                        report,
                        status,
                        missing,
                        str(review_date)
                    )
                )

                st.success("Araştırma kaydedildi.")
            else:
                st.error("Araştırma konusu gerekli.")

    st.divider()
    st.subheader("Araştırma kayıtları")
    st.dataframe(read("SELECT * FROM tracking"), use_container_width=True)


st.sidebar.divider()
st.sidebar.caption("Bu sürüm otomatik web taraması yapmaz. Veriler manuel girilir.")
                        
