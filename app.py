import streamlit as st
import requests
import pandas as pd
import sqlite3
import json
from datetime import datetime, timezone

st.set_page_config(
    page_title="Ürün Araştırma Sistemi",
    page_icon="🔎",
    layout="wide"
)

API_URL = "https://world.openfoodfacts.org/cgi/search.pl"
DB_PATH = "research_history.db"

HEADERS = {
    "User-Agent": "ProductResearchPrototype/2.0"
}

FIELDS = [
    "code",
    "product_name",
    "brands",
    "categories",
    "countries",
    "quantity",
    "image_url",
    "ingredients_text",
    "nutriscore_grade",
    "completeness",
    "last_modified_t"
]


# --------------------------------------------------
# VERİTABANI
# --------------------------------------------------

def init_db():
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                search_date TEXT,
                keyword TEXT,
                total_found INTEGER,
                fetched INTEGER,
                incomplete INTEGER,
                duplicates INTEGER
            )
        """)


def save_history(keyword, total, fetched, incomplete, duplicates):
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute("""
            INSERT INTO history
            (search_date, keyword, total_found, fetched,
             incomplete, duplicates)
            VALUES (?, ?, ?, ?, ?, ?)
        """, (
            datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            keyword,
            total,
            fetched,
            incomplete,
            duplicates
        ))


def load_history():
    with sqlite3.connect(DB_PATH) as conn:
        return pd.read_sql_query(
            "SELECT * FROM history ORDER BY id DESC",
            conn
        )


init_db()


# --------------------------------------------------
# METİN DÜZELTME
# --------------------------------------------------

def fix_text(value):
    if not isinstance(value, str):
        return value

    # Yanlış UTF-8 / Latin-1 dönüşümünü yalnızca
    # bilinen bozulma işaretleri varsa dene.
    if any(mark in value for mark in ["Ã", "Â", "â€"]):
        try:
            corrected = value.encode("latin1").decode("utf-8")
            return corrected
        except (UnicodeEncodeError, UnicodeDecodeError):
            return value

    return value


# --------------------------------------------------
# API
# --------------------------------------------------

@st.cache_data(ttl=60, show_spinner=False)
def search_products(keyword, limit):

    params = {
        "search_terms": keyword,
        "search_simple": 1,
        "action": "process",
        "json": 1,
        "page_size": limit,
        "page": 1,
        "fields": ",".join(FIELDS)
    }

    response = requests.get(
        API_URL,
        params=params,
        headers=HEADERS,
        timeout=30
    )

    response.raise_for_status()

    data = response.json()

    if not isinstance(data, dict):
        raise ValueError("API yanıtı okunamadı.")

    return data.get("count", 0), data.get("products", [])


# --------------------------------------------------
# ANALİZ
# --------------------------------------------------

def analyze_products(products):

    rows = []

    for p in products:

        raw_completeness = p.get("completeness")

        try:
            completeness = float(raw_completeness)
            completeness = max(0, min(1, completeness))
            completeness_pct = round(completeness * 100, 1)
        except (TypeError, ValueError):
            completeness_pct = None

        timestamp = p.get("last_modified_t")

        try:
            readable_date = datetime.fromtimestamp(
                int(timestamp),
                tz=timezone.utc
            ).strftime("%Y-%m-%d %H:%M UTC")
        except (TypeError, ValueError, OSError):
            readable_date = ""

        rows.append({
            "Barkod": fix_text(str(p.get("code") or "")),
            "Ürün": fix_text(p.get("product_name") or ""),
            "Marka": fix_text(p.get("brands") or ""),
            "Kategori": fix_text(p.get("categories") or ""),
            "Ülkeler": fix_text(p.get("countries") or ""),
            "Miktar": fix_text(p.get("quantity") or ""),
            "İçindekiler": fix_text(p.get("ingredients_text") or ""),
            "Nutri-Score": p.get("nutriscore_grade") or "",
            "Veri Tamlığı (%)": completeness_pct,
            "Son Güncelleme": readable_date,
            "Ürün Görseli": p.get("image_url") or ""
        })

    df = pd.DataFrame(rows)

    if df.empty:
        return df

    required = ["Ürün", "Marka", "Kategori", "Ülkeler", "Miktar"]

    for column in required:
        df[column] = df[column].fillna("").astype(str)

    df["Eksik Alan Sayısı"] = df[required].apply(
        lambda row: sum(
            1 for value in row if not value.strip()
        ),
        axis=1
    )

    def quality_status(row):
        completeness = row["Veri Tamlığı (%)"]

        if pd.isna(completeness):
            return "Tamlık bilgisi yok"

        if completeness >= 90 and row["Eksik Alan Sayısı"] == 0:
            return "Yüksek"

        if completeness >= 70:
            return "Orta"

        return "Düşük"

    df["Veri Kalitesi"] = df.apply(
        quality_status,
        axis=1
    )

    df["Tekrar"] = (
        df["Barkod"].ne("")
        & df["Barkod"].duplicated(keep=False)
    )

    return df


# --------------------------------------------------
# ARAYÜZ
# --------------------------------------------------

st.title("🔎 Ürün Araştırma ve Katalog Analiz Sistemi")

st.caption(
    "Sürüm 2.0 | Kaynak: Open Food Facts"
)

st.warning(
    "Bu sürüm açık ürün kataloğunu araştırır. "
    "Genel internet taraması yapmaz."
)

st.divider()

st.subheader("1. Otomatik ürün araştırması")

col1, col2 = st.columns([3, 1])

with col1:
    keyword = st.text_input(
        "Ürün veya kategori",
        placeholder="coffee"
    )

with col2:
    limit = st.selectbox(
        "Sonuç sayısı",
        [20, 50, 100]
    )

if st.button("Araştırmayı başlat", type="primary"):

    if not keyword.strip():
        st.warning("Ürün veya kategori yazmalısın.")

    else:
        try:
            with st.spinner("Ürün verileri alınıyor..."):

                total, products = search_products(
                    keyword.strip(),
                    limit
                )

                df = analyze_products(products)

                st.session_state["results"] = df
                st.session_state["keyword"] = keyword.strip()

                if not df.empty:
                    incomplete = int(
                        (df["Eksik Alan Sayısı"] > 0).sum()
                    )
                    duplicates = int(df["Tekrar"].sum())
                else:
                    incomplete = 0
                    duplicates = 0

                save_history(
                    keyword.strip(),
                    total,
                    len(df),
                    incomplete,
                    duplicates
                )

            st.success("Araştırma tamamlandı.")

        except requests.exceptions.RequestException as e:
            st.error(f"Bağlantı hatası: {e}")

        except (ValueError, TypeError) as e:
            st.error(f"Veri hatası: {e}")

        except Exception as e:
            st.error(f"Beklenmeyen hata: {e}")


# --------------------------------------------------
# SONUÇLAR
# --------------------------------------------------

if "results" in st.session_state:

    df = st.session_state["results"]

    st.divider()
    st.subheader("2. Ürün araştırma sonuçları")

    if df.empty:
        st.info("Bu aramada ürün bulunamadı.")

    else:
        total = len(df)
        incomplete = int((df["Eksik Alan Sayısı"] > 0).sum())
        duplicates = int(df["Tekrar"].sum())
        high_quality = int(
            (df["Veri Kalitesi"] == "Yüksek").sum()
        )

        c1, c2, c3, c4 = st.columns(4)

        c1.metric("Ürün kaydı", total)
        c2.metric("Yüksek kalite", high_quality)
        c3.metric("Eksik kayıt", incomplete)
        c4.metric("Tekrarlı kayıt", duplicates)

        st.dataframe(
            df,
            use_container_width=True,
            hide_index=True
        )

        st.divider()
        st.subheader("3. Eksik alan analizi")

        fields = [
            "Ürün",
            "Marka",
            "Kategori",
            "Ülkeler",
            "Miktar"
        ]

        quality_rows = []

        for field in fields:
            missing = int(
                df[field].fillna("").astype(str).str.strip().eq("").sum()
            )

            quality_rows.append({
                "Alan": field,
                "Eksik kayıt": missing,
                "Eksiklik oranı (%)": round(
                    missing / total * 100, 2
                )
            })

        quality_df = pd.DataFrame(quality_rows)

        st.dataframe(
            quality_df,
            use_container_width=True,
            hide_index=True
        )

        st.divider()
        st.subheader("4. Tekrarlı ürünler")

        repeated = df[df["Tekrar"]]

        if repeated.empty:
            st.success("Tekrarlı barkod bulunmadı.")
        else:
            st.dataframe(
                repeated,
                use_container_width=True,
                hide_index=True
            )

        st.divider()
        st.subheader("5. Rapor")

        csv_data = df.to_csv(
            index=False,
            encoding="utf-8-sig"
        )

        st.download_button(
            "CSV raporunu indir",
            data=csv_data,
            file_name="urun_arastirma_raporu.csv",
            mime="text/csv"
        )


# --------------------------------------------------
# ARAŞTIRMA GEÇMİŞİ
# --------------------------------------------------

st.divider()
st.subheader("6. Araştırma geçmişi")

history = load_history()

if history.empty:
    st.info("Henüz kayıtlı araştırma yok.")
else:
    st.dataframe(
        history,
        use_container_width=True,
        hide_index=True
    )

    history_csv = history.to_csv(
        index=False,
        encoding="utf-8-sig"
    )

    st.download_button(
        "Geçmiş kayıtlarını indir",
        data=history_csv,
        file_name="arastirma_gecmisi.csv",
        mime="text/csv"
    )

st.divider()

st.caption(
    "Not: SQLite geçmişi uygulamanın yerel dosya sisteminde tutulur. "
    "Streamlit Cloud yeniden dağıtım veya ortam sıfırlaması "
    "sonrasında bu dosyanın korunacağı garanti değildir."
        )

