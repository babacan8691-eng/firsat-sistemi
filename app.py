
import streamlit as st
import pandas as pd
import requests
import plotly.express as px
import re
from datetime import datetime

# =========================================================
# IRAQ NIŞ PAZAR ARAŞTIRMA SİSTEMİ
# Repository adı: firsat-sistemi
# Ana uygulama: app.py
# Veri kaynağı: UN Comtrade Public Preview API
# =========================================================

st.set_page_config(
    page_title="Fırsat Sistemi | Irak Pazar Araştırması",
    page_icon="🌍",
    layout="wide"
)

API_URL = "https://comtradeapi.un.org/public/v1/preview/C/A/HS"

IRAQ_CODE = 368
TURKEY_CODE = 792
WORLD_CODE = 0

st.title("🌍 IRAQ MARKET RESEARCH")
st.subheader("Türkiye → Irak | Erbil Niş Ürün Araştırma Sistemi")
st.caption(
    "Resmî uluslararası ticaret verileriyle ürün araştırması. "
    "Veri bulunmayan alanlar tahmin edilmez."
)

st.info(
    "Bu uygulama ithalat ve ihracat verilerini inceler. "
    "Erbil'deki stok durumunu, gerçek alıcı talebini veya arz açığını "
    "tek başına kanıtlamaz."
)

# ---------------------------------------------------------
# API VERİSİNİ AL
# ---------------------------------------------------------

@st.cache_data(ttl=21600, show_spinner=False)
def get_trade_data(reporter, year, hs_code, flow, partner=None):
    params = {
        "reporterCode": reporter,
        "period": year,
        "cmdCode": hs_code,
        "flowCode": flow
    }

    if partner is not None:
        params["partnerCode"] = partner

    response = requests.get(
        API_URL,
        params=params,
        timeout=40
    )

    response.raise_for_status()
    result = response.json()

    if result.get("error"):
        raise ValueError(result["error"])

    rows = result.get("data", [])

    if not rows:
        return pd.DataFrame()

    df = pd.DataFrame(rows)

    numeric_columns = [
        "primaryValue",
        "netWgt",
        "qty",
        "grossWgt",
        "partnerCode"
    ]

    for column in numeric_columns:
        if column in df.columns:
            df[column] = pd.to_numeric(
                df[column],
                errors="coerce"
            )

    return df


def safe_sum(df, column):
    if df.empty or column not in df.columns:
        return None

    values = pd.to_numeric(df[column], errors="coerce")
    values = values.dropna()

    if values.empty:
        return None

    return float(values.sum())


def money(value):
    if value is None:
        return "Veri yok"

    return f"${value:,.0f}"


def show_download(df, filename):
    if df is not None and not df.empty:
        csv = df.to_csv(index=False).encode("utf-8-sig")

        st.download_button(
            "⬇️ CSV olarak indir",
            data=csv,
            file_name=filename,
            mime="text/csv"
        )


# ---------------------------------------------------------
# ARAŞTIRMA AYARLARI
# ---------------------------------------------------------

st.header("1. Ürün araştırma bilgileri")

col1, col2, col3 = st.columns(3)

with col1:
    hs_code = st.text_input(
        "HS ürün kodu",
        value="842199",
        help="2, 4 veya 6 haneli HS kodu gir."
    ).strip()

with col2:
    start_year = st.selectbox(
        "Başlangıç yılı",
        list(range(2015, 2026)),
        index=5
    )

with col3:
    end_year = st.selectbox(
        "Bitiş yılı",
        list(range(2015, 2026)),
        index=10
    )

valid_code = bool(re.fullmatch(r"\d{2}|\d{4}|\d{6}", hs_code))

if not valid_code:
    st.error("HS kodu 2, 4 veya 6 rakamdan oluşmalıdır.")

if start_year > end_year:
    st.error("Başlangıç yılı bitiş yılından büyük olamaz.")

run = st.button(
    "🔍 IRAK PAZARINI ARAŞTIR",
    type="primary",
    use_container_width=True,
    disabled=(not valid_code or start_year > end_year)
)

# ---------------------------------------------------------
# ARAŞTIRMA
# ---------------------------------------------------------

if run:

    years = list(range(start_year, end_year + 1))

    import_results = []
    turkey_results = []
    competitor_results = []
    errors = []

    progress = st.progress(0)
    status = st.empty()

    total_steps = len(years) * 3
    completed = 0

    for year in years:

        # 1. Irak'ın dünyadan toplam ithalatı
        try:
            status.write(f"{year}: Irak toplam ithalatı alınıyor...")

            df_import = get_trade_data(
                IRAQ_CODE,
                year,
                hs_code,
                "M",
                WORLD_CODE
            )

            import_value = safe_sum(df_import, "primaryValue")
            import_weight = safe_sum(df_import, "netWgt")

            import_results.append({
                "Yıl": year,
                "İthalat değeri (USD)": import_value,
                "Net ağırlık (kg)": import_weight,
                "Veri durumu": "Veri mevcut" if import_value is not None else "Veri yok"
            })

        except Exception as error:
            errors.append(f"{year} Irak ithalatı: {error}")

        completed += 1
        progress.progress(completed / total_steps)

        # 2. Irak'ın ithalat yaptığı ülkeler
        try:
            status.write(f"{year}: Rakip tedarikçi ülkeler alınıyor...")

            df_competitors = get_trade_data(
                IRAQ_CODE,
                year,
                hs_code,
                "M"
            )

            if not df_competitors.empty:
                if "partnerCode" in df_competitors.columns:
                    df_competitors = df_competitors[
                        df_competitors["partnerCode"] != WORLD_CODE
                    ]

                if "partnerDesc" in df_competitors.columns:
                    df_competitors["Yıl"] = year
                    competitor_results.append(df_competitors)

        except Exception as error:
            errors.append(f"{year} rakip ülkeler: {error}")

        completed += 1
        progress.progress(completed / total_steps)

        # 3. Türkiye'nin Irak'a ihracatı
        try:
            status.write(f"{year}: Türkiye ihracatı alınıyor...")

            df_turkey = get_trade_data(
                TURKEY_CODE,
                year,
                hs_code,
                "X",
                IRAQ_CODE
            )

            turkey_value = safe_sum(df_turkey, "primaryValue")
            turkey_weight = safe_sum(df_turkey, "netWgt")

            turkey_results.append({
                "Yıl": year,
                "Türkiye ihracatı (USD)": turkey_value,
                "Net ağırlık (kg)": turkey_weight,
                "Veri durumu": "Veri mevcut" if turkey_value is not None else "Veri yok"
            })

        except Exception as error:
            errors.append(f"{year} Türkiye ihracatı: {error}")

        completed += 1
        progress.progress(completed / total_steps)

    status.success("Araştırma sorguları tamamlandı.")
    progress.progress(1.0)

    imports_df = pd.DataFrame(import_results)
    turkey_df = pd.DataFrame(turkey_results)

    competitors_df = (
        pd.concat(competitor_results, ignore_index=True)
        if competitor_results
        else pd.DataFrame()
    )

    # -----------------------------------------------------
    # SONUÇLARI SAKLA
    # -----------------------------------------------------

    st.session_state["imports_df"] = imports_df
    st.session_state["turkey_df"] = turkey_df
    st.session_state["competitors_df"] = competitors_df
    st.session_state["research_hs"] = hs_code
    st.session_state["research_years"] = years
    st.session_state["research_errors"] = errors


# ---------------------------------------------------------
# SONUÇ EKRANI
# ---------------------------------------------------------

if "imports_df" in st.session_state:

    imports_df = st.session_state["imports_df"]
    turkey_df = st.session_state["turkey_df"]
    competitors_df = st.session_state["competitors_df"]

    hs = st.session_state["research_hs"]
    years = st.session_state["research_years"]

    st.divider()
    st.header("2. Araştırma sonuçları")
    st.write(f"**Araştırılan HS kodu:** `{hs}`")
    st.write(f"**Dönem:** {years[0]}–{years[-1]}")

    # Genel göstergeler
    valid_imports = imports_df.dropna(
        subset=["İthalat değeri (USD)"]
    )

    valid_turkey = turkey_df.dropna(
        subset=["Türkiye ihracatı (USD)"]
    )

    latest_import = (
        valid_imports.iloc[-1]["İthalat değeri (USD)"]
        if not valid_imports.empty else None
    )

    latest_turkey = (
        valid_turkey.iloc[-1]["Türkiye ihracatı (USD)"]
        if not valid_turkey.empty else None
    )

    metric1, metric2, metric3 = st.columns(3)

    metric1.metric(
        "Irak'ın son mevcut ithalatı",
        money(latest_import)
    )

    metric2.metric(
        "Türkiye'nin son mevcut ihracatı",
        money(latest_turkey)
    )

    metric3.metric(
        "Verisi bulunan ithalat yılı",
        len(valid_imports)
    )

    st.caption(
        "Son mevcut yıl, seçtiğin dönem içindeki en son veri bulunan yıldır. "
        "Verinin yayımlanma tarihi ve kapsamı ayrıca kontrol edilmelidir."
    )

    # -----------------------------------------------------
    # IRAK İTHALAT GRAFİĞİ
    # -----------------------------------------------------

    st.subheader("3. Irak'ın yıllara göre ithalatı")

    chart_imports = imports_df.dropna(
        subset=["İthalat değeri (USD)"]
    )

    if not chart_imports.empty:

        fig = px.bar(
            chart_imports,
            x="Yıl",
            y="İthalat değeri (USD)",
            title="Irak'ın ürün bazında ithalatı",
            labels={
                "İthalat değeri (USD)": "İthalat (USD)",
                "Yıl": "Yıl"
            }
        )

        st.plotly_chart(fig, use_container_width=True)
        st.dataframe(imports_df, use_container_width=True)

    else:
        st.warning("Seçilen dönem için ithalat verisi bulunamadı.")

    # -----------------------------------------------------
    # TÜRKİYE İHRACATI
    # -----------------------------------------------------

    st.subheader("4. Türkiye'nin Irak'a ihracatı")

    chart_turkey = turkey_df.dropna(
        subset=["Türkiye ihracatı (USD)"]
    )

    if not chart_turkey.empty:

        fig2 = px.line(
            chart_turkey,
            x="Yıl",
            y="Türkiye ihracatı (USD)",
            markers=True,
            title="Türkiye'den Irak'a ürün ihracatı"
        )

        st.plotly_chart(fig2, use_container_width=True)
        st.dataframe(turkey_df, use_container_width=True)

    else:
        st.warning("Türkiye'nin Irak'a ihracat verisi bulunamadı.")

    # -----------------------------------------------------
    # RAKİP ÜLKELER
    # -----------------------------------------------------

    st.subheader("5. Irak'ın tedarikçi ülkeleri")

    if not competitors_df.empty:

        if "primaryValue" in competitors_df.columns:
            competitors_df["primaryValue"] = pd.to_numeric(
                competitors_df["primaryValue"],
                errors="coerce"
            )

        if "partnerDesc" in competitors_df.columns:

            partner_summary = (
                competitors_df
                .groupby("partnerDesc", dropna=False)["primaryValue"]
                .sum()
                .reset_index()
                .sort_values("primaryValue", ascending=False)
            )

            partner_summary.columns = [
                "Tedarikçi ülke",
                "İthalat değeri (USD)"
            ]

            st.dataframe(
                partner_summary,
                use_container_width=True
            )

            if not partner_summary.empty:
                fig3 = px.bar(
                    partner_summary.head(15),
                    x="Tedarikçi ülke",
                    y="İthalat değeri (USD)",
                    title="Irak'ın başlıca tedarikçi ülkeleri"
                )

                st.plotly_chart(
                    fig3,
                    use_container_width=True
                )

            show_download(
                partner_summary,
                f"rakip_ulkeler_HS_{hs}.csv"
            )

    else:
        st.warning(
            "Tedarikçi ülke kırılımı bulunamadı. "
            "Bu durum ürünün ithal edilmediğini kanıtlamaz."
        )

    # -----------------------------------------------------
    # VERİ KARŞILAŞTIRMA
    # -----------------------------------------------------

    st.subheader("6. Verilerin anlamı")

    st.markdown("""
    - Irak ithalatının artması, ürünün ülkeye girişinin arttığını gösterir.
    - Türkiye ihracatının bulunması, Türkiye ile mevcut ticaret bağlantısını gösterir.
    - Bir tedarikçi ülkenin yüksek paya sahip olması, rekabetin ve tedarik bağımlılığının incelenmesini gerektirir.
    - İthalatın düşük olması, ürünün az bulunduğunu veya talep olduğunu tek başına kanıtlamaz.
    """)

    st.warning(
        "Bu sistem otomatik olarak 'niş ürün' veya 'arz açığı var' kararı vermez. "
        "Erbil'deki satıcı, stok, fiyat ve gerçek alıcı talepleri ayrıca doğrulanmalıdır."
    )

    # -----------------------------------------------------
    # HATA VE VERİ SINIRLARI
    # -----------------------------------------------------

    errors = st.session_state.get("research_errors", [])

    if errors:
        with st.expander("Veri erişim uyarıları"):
            for item in errors:
                st.write("• " + str(item))

    # -----------------------------------------------------
    # DIŞA AKTARMA
    # -----------------------------------------------------

    st.subheader("7. Araştırma dosyalarını indir")

    show_download(
        imports_df,
        f"irak_ithalat_HS_{hs}.csv"
    )

    show_download(
        turkey_df,
        f"turkiye_irak_ihracat_HS_{hs}.csv"
    )

    if not competitors_df.empty:
        show_download(
            competitors_df,
            f"tedarikci_ulke_ham_veri_HS_{hs}.csv"
        )

    st.caption(
        "Kaynak: United Nations UN Comtrade Public Preview API. "
        "Veriler ülke düzeyindedir; Erbil'e özel değildir."
    )

# ---------------------------------------------------------
# ALICI VE ARZ AÇIĞI ARAŞTIRMA NOTLARI
# ---------------------------------------------------------

st.divider()
st.header("8. Erbil alıcı ve arz açığı araştırma notları")

st.write(
    "Bu bölüm saha araştırması içindir. "
    "Buraya girdiğin bilgiler resmî ithalat verisi değil, "
    "senin doğrulaman gereken işletme görüşmeleridir."
)

with st.form("buyer_form"):

    company = st.text_input("İşletme adı")
    contact = st.text_input("Görüşülen kişi / görev")
    product = st.text_input("İstenen ürün ve model")
    monthly_need = st.text_input("Aylık ihtiyaç miktarı")
    supplier = st.text_input("Mevcut tedarikçi / ülke")
    problem = st.text_area("Tedarik sorunu veya eksikliği")
    target_price = st.text_input("Alıcının bildirdiği fiyat beklentisi")
    evidence = st.selectbox(
        "Talep kanıtı",
        [
            "Henüz doğrulanmadı",
            "Sözlü talep",
            "Yazılı talep",
            "Teklif istendi",
            "Numune istendi",
            "Deneme siparişi"
        ]
    )

    submitted = st.form_submit_button("Araştırma notunu ekle")

if "buyer_notes" not in st.session_state:
    st.session_state["buyer_notes"] = []

if submitted:

    st.session_state["buyer_notes"].append({
        "İşletme": company,
        "İlgili kişi": contact,
        "Ürün": product,
        "Aylık ihtiyaç": monthly_need,
        "Mevcut tedarikçi": supplier,
        "Sorun": problem,
        "Fiyat beklentisi": target_price,
        "Talep kanıtı": evidence
    })

    st.success("Not bu oturumun araştırma listesine eklendi.")

if st.session_state["buyer_notes"]:

    notes_df = pd.DataFrame(st.session_state["buyer_notes"])

    st.dataframe(notes_df, use_container_width=True)

    show_download(
        notes_df,
        "erbil_alici_arastirma_notlari.csv"
    )

# ---------------------------------------------------------
# KAYNAKLAR
# ---------------------------------------------------------

st.divider()
st.header("9. Veri kaynakları")

st.markdown("""
- [UN Comtrade](https://comtradeplus.un.org/)
- [UN Comtrade API belgeleri](https://comtrade.un.org/en/api-docs)
- [ITC Trade Map](https://www.trademap.org/)
- [World Bank WITS](https://wits.worldbank.org/)
- [Irak Merkez İstatistik Kurumu](https://cosit.gov.iq/)
- [Erbil Ticaret ve Sanayi Odası](https://www.erbilchamber.org/)
""")

st.caption(
    "Fırsat Sistemi | Araştırma ve karar destek aracıdır. "
    "Ticari başarı, kârlılık veya arz açığı garantisi vermez."
)
