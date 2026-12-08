
import streamlit as st
import requests
import pandas as pd
import sqlite3
import json
from datetime import datetime
from urllib.parse import quote

# --------------------------------------------------
# UYGULAMA AYARLARI
# --------------------------------------------------

st.set_page_config(
    page_title="Ürün Araştırma Paneli",
    page_icon="🔎",
    layout="wide"
)

API_URL = "https://world.openfoodfacts.org/cgi/search.pl"

HEADERS = {
    "User-Agent": "ProductResearchPrototype/1.0 (Streamlit research app)"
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
    "nutrition_grade_fr",
    "nutriscore_grade",
    "completeness",
    "last_modified_t"
]

# --------------------------------------------------
# VERİ GEÇMİŞİ
# --------------------------------------------------

if "history" not in st.session_state:
    st.session_state.history = []

if "results" not in st.session_state:
    st.session_state.results = pd.DataFrame()

# --------------------------------------------------
# API ARAMA FONKSİYONU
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
        raise ValueError("API beklenmeyen bir yanıt döndürdü.")

    products = data.get("products", [])

    if not isinstance(products, list):
        raise ValueError("Ürün verileri okunamadı.")

    return data.get("count", 0), products


# --------------------------------------------------
# VERİ ANALİZİ
# --------------------------------------------------

def analyze_products(products):

    rows = []

    for product in products:

        rows.append({
            "Barkod": product.get("code", ""),
            "Ürün": product.get("product_name", ""),
            "Marka": product.get("brands", ""),
            "Kategori": product.get("categories", ""),
            "Ülkeler": product.get("countries", ""),
            "Miktar": product.get("quantity", ""),
            "İçindekiler": product.get("ingredients_text", ""),
            "Nutri-Score": (
                product.get("nutriscore_grade")
                or product.get("nutrition_grade_fr", "")
            ),
            "Veri Tamlığı": product.get("completeness", None),
            "Son Güncelleme": product.get("last_modified_t", ""),
            "Ürün Görseli": product.get("image_url", "")
        })

    df = pd.DataFrame(rows)

    if df.empty:
        return df

    df["Barkod"] = df["Barkod"].fillna("").astype(str)

    df["Eksik Alan Sayısı"] = df[
        ["Ürün", "Marka", "Kategori", "Ülkeler", "Miktar"]
    ].apply(
        lambda row: sum(
            1 for value in row
            if pd.isna(value) or str(value).strip() == ""
        ),
        axis=1
    )

    df["Veri Durumu"] = df["Eksik Alan Sayısı"].apply(
        lambda count: "Tam" if count == 0 else "Eksik"
    )

    df["Tekrar"] = df.duplicated(
        subset=["Barkod"],
        keep=False
    ) & (df["Barkod"] != "")

    return df


# --------------------------------------------------
# BAŞLIK
# --------------------------------------------------

st.title("🔎 Küresel Ürün Araştırma Paneli")

st.write(
    "Açık ürün kataloğundan veri toplama, "
    "ürün bilgilerini inceleme ve veri kalitesi analizi."
)

st.caption(
    "Veri kaynağı: Open Food Facts | "
    "Bu prototip genel internet taraması yapmaz."
)

st.divider()

# --------------------------------------------------
# ARAMA ALANI
# --------------------------------------------------

st.subheader("1. Ürün araştırması")

col1, col2 = st.columns([3, 1])

with col1:
    keyword = st.text_input(
        "Ürün veya kategori adı",
        placeholder="Örnek: chocolate, coffee, milk"
    )

with col2:
    limit = st.selectbox(
        "Sonuç sayısı",
        [20, 50, 100],
        index=0
    )

search_button = st.button(
    "Ürünleri otomatik araştır",
    type="primary",
    use_container_width=True
)

if search_button:

    if not keyword.strip():
        st.warning("Önce bir ürün veya kategori yaz.")
    else:

        try:
            with st.spinner("Açık ürün kataloğu taranıyor..."):

                total, products = search_products(
                    keyword.strip(),
                    limit
                )

                df = analyze_products(products)

                st.session_state.results = df

                st.session_state.history.insert(
                    0,
                    {
                        "Tarih": datetime.now().strftime(
                            "%Y-%m-%d %H:%M:%S"
                        ),
                        "Arama": keyword.strip(),
                        "Bulunan toplam kayıt": total,
                        "Getirilen kayıt": len(df)
                    }
                )

            st.success("Araştırma tamamlandı.")

        except requests.exceptions.Timeout:
            st.error("Kaynak sunucu zaman aşımına uğradı.")

        except requests.exceptions.HTTPError as error:
            st.error(f"API HTTP hatası: {error}")

        except requests.exceptions.RequestException as error:
            st.error(f"Bağlantı hatası: {error}")

        except (ValueError, json.JSONDecodeError) as error:
            st.error(f"Veri okuma hatası: {error}")

        except Exception as error:
            st.error(f"Beklenmeyen hata: {error}")


# --------------------------------------------------
# SONUÇLAR
# --------------------------------------------------

df = st.session_state.results

if not df.empty:

    st.divider()
    st.subheader("2. Araştırma sonuçları")

    total_records = len(df)

    missing_records = int(
        (df["Eksik Alan Sayısı"] > 0).sum()
    )

    duplicate_records = int(
        df["Tekrar"].sum()
    )

    complete_records = total_records - missing_records

    c1, c2, c3, c4 = st.columns(4)

    c1.metric("Bulunan ürün", total_records)
    c2.metric("Eksiksiz kayıt", complete_records)
    c3.metric("Eksik kayıt", missing_records)
    c4.metric("Tekrarlı kayıt", duplicate_records)

    st.dataframe(
        df,
        use_container_width=True,
        hide_index=True
    )

    # --------------------------------------------------
    # VERİ KALİTESİ
    # --------------------------------------------------

    st.divider()
    st.subheader("3. Veri kalitesi analizi")

    missing_fields = [
        "Ürün",
        "Marka",
        "Kategori",
        "Ülkeler",
        "Miktar"
    ]

    quality_rows = []

    for field in missing_fields:

        count = int(
            df[field].fillna("").astype(str).str.strip().eq("").sum()
        )

        quality_rows.append({
            "Alan": field,
            "Eksik kayıt": count,
            "Eksiklik oranı (%)": round(
                count / total_records * 100, 2
            )
        })

    quality_df = pd.DataFrame(quality_rows)

    st.dataframe(
        quality_df,
        use_container_width=True,
        hide_index=True
    )

    st.caption(
        "Eksiklik analizi yalnızca seçilen beş temel alana göre yapılır."
    )

    # --------------------------------------------------
    # RAPOR
    # --------------------------------------------------

    st.divider()
    st.subheader("4. Rapor oluştur")

    csv_data = df.to_csv(
        index=False,
        encoding="utf-8-sig"
    )

    st.download_button(
        "Araştırma sonuçlarını CSV olarak indir",
        data=csv_data,
        file_name="urun_arastirma_raporu.csv",
        mime="text/csv",
        use_container_width=True
    )

# --------------------------------------------------
# ARAŞTIRMA GEÇMİŞİ
# --------------------------------------------------

st.divider()
st.subheader("5. Araştırma geçmişi")

if st.session_state.history:

    history_df = pd.DataFrame(
        st.session_state.history
    )

    st.dataframe(
        history_df,
        use_container_width=True,
        hide_index=True
    )

else:
    st.info("Henüz araştırma geçmişi bulunmuyor.")

# --------------------------------------------------
# BİLGİ
# --------------------------------------------------

st.divider()

st.caption(
    "Prototip sürüm 1.0 | "
    "Veriler Open Food Facts üzerinden alınır. "
    "Sonuçların eksiksiz veya güncel olduğu garanti edilmez. "
    "Araştırma geçmişi bu oturumla sınırlıdır."
    )
