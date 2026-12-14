# app.py
# Fırsat Sistemi | Irak Pazar Araştırması
# Canlı veri: UN Comtrade Public Preview API
# Statik modüller: kullanıcı doğrulamalı araştırma kayıt sistemi

import streamlit as st
import pandas as pd
import requests
import plotly.express as px
import re
import io
import zipfile
from datetime import date

st.set_page_config(
    page_title="Fırsat Sistemi | Irak Pazar Araştırması",
    page_icon="🌍",
    layout="wide"
)

API_URL = "https://comtradeapi.un.org/public/v1/preview/C/A/HS"
IRAQ_CODE = 368
TURKEY_CODE = 792
WORLD_CODE = 0

# =========================================================
# YARDIMCI FONKSİYONLAR
# =========================================================

def money(value):
    if value is None:
        return "Veri yok"
    return f"${value:,.0f}"


def safe_sum(df, column):
    if df.empty or column not in df.columns:
        return None
    values = pd.to_numeric(df[column], errors="coerce").dropna()
    if values.empty:
        return None
    return float(values.sum())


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
    response = requests.get(API_URL, params=params, timeout=40)
    response.raise_for_status()
    result = response.json()
    if result.get("error"):
        raise ValueError(result["error"])
    rows = result.get("data", [])
    if not rows:
        return pd.DataFrame()
    df = pd.DataFrame(rows)
    for column in ["primaryValue", "netWgt", "qty", "grossWgt", "partnerCode"]:
        if column in df.columns:
            df[column] = pd.to_numeric(df[column], errors="coerce")
    return df


def show_download(df, filename):
    if df is not None and not df.empty:
        csv = df.to_csv(index=False).encode("utf-8-sig")
        st.download_button("⬇️ CSV olarak indir", data=csv,
                           file_name=filename, mime="text/csv",
                           key=f"dl_{filename}_{len(csv)}")


def get_state_df(key, columns):
    if key not in st.session_state or st.session_state[key] is None:
        st.session_state[key] = pd.DataFrame(columns=columns)
    return st.session_state[key]


def editable_table(state_key, columns, editor_key, num_rows="dynamic"):
    current = get_state_df(state_key, columns)
    edited = st.data_editor(
        current,
        num_rows=num_rows,
        use_container_width=True,
        key=editor_key,
        column_config={c: st.column_config.TextColumn(c) for c in columns}
    )
    st.session_state[state_key] = edited
    return edited


def zip_download(named_frames):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, frame in named_frames.items():
            if frame is not None and not frame.empty:
                zf.writestr(name, frame.to_csv(index=False).encode("utf-8-sig"))
    if buffer.getbuffer().nbytes == 0:
        st.info("İndirilecek doğrulanmış veri yok.")
        return
    st.download_button(
        "⬇️ TÜM ARAŞTIRMA DOSYALARINI İNDİR (ZIP)",
        data=buffer.getvalue(),
        file_name="irak_arastirma_paketi.zip",
        mime="application/zip",
        key="zip_all"
    )


def init_state():
    defaults = {
        "tariff_rows": pd.DataFrame(columns=[
            "HS kodu", "Ürün tanımı", "Gümrük vergisi (%)",
            "Ek vergi (%)", "KDV (%)", "Kaynak", "Doğrulama tarihi", "Not"]),
        "compliance_rows": pd.DataFrame(columns=[
            "Ürün / HS", "Gerekli belge", "Kurum", "Durum", "Son tarih", "Kaynak", "Not"]),
        "logistics_rows": pd.DataFrame(columns=[
            "Konu", "Güzergâh / Kapı", "Risk", "Etki", "Önlem", "Kaynak", "Not"]),
        "buyer_notes": [],
        "fair_rows": pd.DataFrame(columns=[
            "Fuar / Etkinlik", "Şehir", "Tarih", "Sektör", "Katılım türü", "Kaynak", "Not"]),
        "niche_rows": pd.DataFrame(columns=[
            "Ürün", "HS kodu", "Gerekçe", "Kanıt durumu", "Rakip ülke", "Not"]),
        "research_errors": []
    }
    for k, v in defaults.items():
        if k not in st.session_state:
            st.session_state[k] = v


init_state()

st.title("🌍 IRAQ MARKET RESEARCH")
st.subheader("Türkiye → Irak | Erbil Niş Ürün Araştırma Sistemi")
st.caption(
    "Ticaret verisi UN Comtrade API'den canlı çekilir. "
    "Vergi, uygunluk, lojistik, fuar ve alıcı bilgileri "
    "sizin doğruladığınız araştırma kayıtlarıdır; sistem bunları uydurmaz."
)

tab_trade, tab_tariff, tab_compliance, tab_logistics, tab_buyer, tab_fair, tab_niche, tab_report = st.tabs([
    "📊 Ticaret Verisi",
    "💰 Gümrük & Vergi",
    "✅ Uygunluk / Sertifikasyon",
    "🚚 Lojistik & Gümrük Süreci",
    "🤝 Alıcı & Distribütör",
    "📅 Fuar Takvimi",
    "🎯 Niş Ürünler",
    "📁 Rapor & Dışa Aktarma"
])

# =========================================================
# TAB 1 — TİCARET VERİSİ
# =========================================================
with tab_trade:
    st.info(
        "Bu bölüm ithalat ve ihracat verilerini inceler. Erbil'deki stok durumunu, "
        "gerçek alıcı talebini veya arz açığını tek başına kanıtlamaz."
    )

    st.header("1. Ürün araştırma bilgileri")
    col1, col2, col3 = st.columns(3)
    with col1:
        hs_code = st.text_input("HS ürün kodu", value="842199",
                                help="2, 4 veya 6 haneli HS kodu gir.").strip()
    with col2:
        start_year = st.selectbox("Başlangıç yılı", list(range(2015, 2026)), index=5,
                                  key="start_year")
    with col3:
        end_year = st.selectbox("Bitiş yılı", list(range(2015, 2026)), index=10,
                                key="end_year")

    valid_code = bool(re.fullmatch(r"\d{2}|\d{4}|\d{6}", hs_code))
    if not valid_code:
        st.error("HS kodu 2, 4 veya 6 rakamdan oluşmalıdır.")
    if start_year > end_year:
        st.error("Başlangıç yılı bitiş yılından büyük olamaz.")

    run = st.button("🔍 IRAK PAZARINI ARAŞTIR", type="primary",
                    use_container_width=True,
                    disabled=(not valid_code or start_year > end_year))

    if run:
        years = list(range(start_year, end_year + 1))
        import_results, turkey_results, competitor_results, errors = [], [], [], []

        progress = st.progress(0)
        status = st.empty()
        total_steps = len(years) * 3
        completed = 0

        for year in years:
            # 1. Irak toplam ithalatı
            try:
                status.write(f"{year}: Irak toplam ithalatı alınıyor...")
                df_import = get_trade_data(IRAQ_CODE, year, hs_code, "M", WORLD_CODE)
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
                import_results.append({
                    "Yıl": year,
                    "İthalat değeri (USD)": None,
                    "Net ağırlık (kg)": None,
                    "Veri durumu": "Veri yok"
                })
            completed += 1
            progress.progress(completed / total_steps)

            # 2. Rakip tedarikçi ülkeler
            try:
                status.write(f"{year}: Rakip tedarikçi ülkeler alınıyor...")
                df_competitors = get_trade_data(IRAQ_CODE, year, hs_code, "M")
                if not df_competitors.empty:
                    if "partnerCode" in df_competitors.columns:
                        df_competitors = df_competitors[df_competitors["partnerCode"] != WORLD_CODE]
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
                df_turkey = get_trade_data(TURKEY_CODE, year, hs_code, "X", IRAQ_CODE)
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
                turkey_results.append({
                    "Yıl": year,
                    "Türkiye ihracatı (USD)": None,
                    "Net ağırlık (kg)": None,
                    "Veri durumu": "Veri yok"
                })
            completed += 1
            progress.progress(completed / total_steps)

        status.success("Araştırma sorguları tamamlandı.")
        progress.progress(1.0)

        # Sütunların her zaman var olmasını sağla
        imports_df = pd.DataFrame(import_results, columns=[
            "Yıl", "İthalat değeri (USD)", "Net ağırlık (kg)", "Veri durumu"
        ])
        turkey_df = pd.DataFrame(turkey_results, columns=[
            "Yıl", "Türkiye ihracatı (USD)", "Net ağırlık (kg)", "Veri durumu"
        ])

        st.session_state["imports_df"] = imports_df
        st.session_state["turkey_df"] = turkey_df
        st.session_state["competitors_df"] = (
            pd.concat(competitor_results, ignore_index=True)
            if competitor_results else pd.DataFrame()
        )
        st.session_state["research_hs"] = hs_code
        st.session_state["research_years"] = years
        st.session_state["research_errors"] = errors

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

        valid_imports = imports_df.dropna(subset=["İthalat değeri (USD)"])
        valid_turkey = turkey_df.dropna(subset=["Türkiye ihracatı (USD)"])
        latest_import = valid_imports.iloc[-1]["İthalat değeri (USD)"] if not valid_imports.empty else None
        latest_turkey = valid_turkey.iloc[-1]["Türkiye ihracatı (USD)"] if not valid_turkey.empty else None

        m1, m2, m3 = st.columns(3)
        m1.metric("Irak'ın son mevcut ithalatı", money(latest_import))
        m2.metric("Türkiye'nin son mevcut ihracatı", money(latest_turkey))
        m3.metric("Verisi bulunan ithalat yılı", len(valid_imports))

        st.subheader("3. Irak'ın yıllara göre ithalatı")
        chart_imports = imports_df.dropna(subset=["İthalat değeri (USD)"])
        if not chart_imports.empty:
            fig = px.bar(chart_imports, x="Yıl", y="İthalat değeri (USD)",
                         title="Irak'ın ürün bazında ithalatı")
            st.plotly_chart(fig, use_container_width=True)
            st.dataframe(imports_df, use_container_width=True)
        else:
            st.warning("Seçilen dönem için ithalat verisi bulunamadı.")

        st.subheader("4. Türkiye'nin Irak'a ihracatı")
        chart_turkey = turkey_df.dropna(subset=["Türkiye ihracatı (USD)"])
        if not chart_turkey.empty:
            fig2 = px.line(chart_turkey, x="Yıl", y="Türkiye ihracatı (USD)",
                           markers=True, title="Türkiye'den Irak'a ürün ihracatı")
            st.plotly_chart(fig2, use_container_width=True)
            st.dataframe(turkey_df, use_container_width=True)
        else:
            st.warning("Türkiye'nin Irak'a ihracat verisi bulunamadı.")

        st.subheader("5. Irak'ın tedarikçi ülkeleri")
        if not competitors_df.empty and "partnerDesc" in competitors_df.columns:
            competitors_df["primaryValue"] = pd.to_numeric(
                competitors_df.get("primaryValue"), errors="coerce")
            partner_summary = (
                competitors_df.groupby("partnerDesc", dropna=False)["primaryValue"]
                .sum().reset_index().sort_values("primaryValue", ascending=False)
            )
            partner_summary.columns = ["Tedarikçi ülke", "İthalat değeri (USD)"]
            st.dataframe(partner_summary, use_container_width=True)
            if not partner_summary.empty:
                fig3 = px.bar(partner_summary.head(15), x="Tedarikçi ülke",
                              y="İthalat değeri (USD)",
                              title="Irak'ın başlıca tedarikçi ülkeleri")
                st.plotly_chart(fig3, use_container_width=True)
            show_download(partner_summary, f"rakip_ulkeler_HS_{hs}.csv")
        else:
            st.warning("Tedarikçi ülke kırılımı bulunamadı. Bu durum ürünün ithal edilmediğini kanıtlamaz.")

        st.warning(
            "Bu sistem otomatik olarak 'niş ürün' veya 'arz açığı var' kararı vermez. "
            "Erbil'deki satıcı, stok, fiyat ve gerçek alıcı talepleri ayrıca doğrulanmalıdır."
        )

        errors = st.session_state.get("research_errors", [])
        if errors:
            with st.expander("Veri erişim uyarıları"):
                for item in errors:
                    st.write("• " + str(item)) # =========================================================
# TAB 2 — GÜMRÜK & VERGİ
# =========================================================
with tab_tariff:
    st.header("Gümrük vergisi ve maliyet kayıt tablosu")
    st.warning(
        "Vergi oranları ürün, menşe ülke ve yürürlükteki tarife cetveline göre değişir. "
        "Bu tablo bir kayıt defteridir; sistem oranları kendisi doldurmaz. "
        "Her satırı resmî kaynaktan doğrulayıp 'Kaynak' alanına belge/doküman adı yazın."
    )
    st.markdown(
        "**Doğrulama için resmî kaynaklar:** "
        "[Irak Gümrük Genel Otoritesi](https://www.customs.gov.iq/) · "
        "[Irak Ticaret Bakanlığı](https://mott.gov.iq/) · "
        "[T.C. Ticaret Bakanlığı — Irak Ülke Rehberi](https://www.ticaret.gov.tr/) · "
        "[IKBY Gümrük](https://customs.gov.krd/)"
    )
    editable_table("tariff_rows", list(st.session_state["tariff_rows"].columns),
                   "tariff_editor")

# =========================================================
# TAB 3 — UYGUNLUK / SERTİFİKASYON
# =========================================================
with tab_compliance:
    st.header("Uygunluk ve sertifikasyon kontrol listesi")
    st.warning(
        "Irak'ta uygunluk belgesi (CoC), kalite işareti ve sevk öncesi inceleme (PSI) "
        "zorunlulukları ürün grubuna göre değişir ve sık güncellenir. "
        "Aşağıdaki tablo sizin doğrulama kayıtlarınızdır."
    )
    st.markdown(
        "**Kontrol edilmesi gereken başlıklar:**\n"
        "- Ürün COSQC / Irak Kalite işareti kapsamında mı?\n"
        "- Sevk öncesi inceleme (PSI) zorunlu mu?\n"
        "- Uygunluk sertifikası (CoC) hangi kuruluştan alınacak?\n"
        "- Menşe şahadetnamesi tipi (adi / EUR.1 vb.)\n"
        "- Etiketleme ve Arapça/Kürtçe ambalaj zorunluluğu\n"
        "- Helal / gıda / sağlık sertifikası gerekiyor mu?"
    )
    st.markdown(
        "**Resmî kaynaklar:** "
        "[COSQC](https://cosqc.gov.iq/) · "
        "[Irak Standartlar ve Kalite Kontrol Kurumu](https://cosqc.gov.iq/) · "
        "[IKBY Standartlar](https://gov.krd/)"
    )
    editable_table("compliance_rows", list(st.session_state["compliance_rows"].columns),
                   "compliance_editor")

# =========================================================
# TAB 4 — LOJİSTİK & GÜMRÜK SÜRECİ
# =========================================================
with tab_logistics:
    st.header("Lojistik, sınır kapısı ve ödeme riski kaydı")
    st.warning(
        "Sınır kapısı yoğunluğu, sistem entegrasyonu ve ödeme kuralları hızla değişir. "
        "Aşağıdaki başlıkları güncel olarak nakliyeci, gümrük müşaviri ve bankanızla doğrulayın."
    )
    st.markdown(
        "**Doğrulanması gereken başlıklar:**\n"
        "- Habur / İbrahim Halil sınır kapısı güncel bekleme süresi\n"
        "- IKBY ve Bağdat merkezi yönetimi arasındaki gümrük sistemi farkı\n"
        "- Çifte vergilendirme riski (bölgesel + merkezi)\n"
        "- Akreditif / transfer kısıtları, banka kabulü\n"
        "- Nakliye sigortası ve hasar sorumluluğu\n"
        "- İade/red durumunda geri lojistik maliyeti"
    )
    editable_table("logistics_rows", list(st.session_state["logistics_rows"].columns),
                   "logistics_editor")

# =========================================================
# TAB 5 — ALICI & DİSTRİBÜTÖR
# =========================================================
with tab_buyer:
    st.header("Alıcı ve distribütör araştırma notları")
    st.write(
        "Bu bölüm saha araştırması içindir. Girdiğin bilgiler resmî ithalat verisi değil, "
        "senin doğrulaman gereken işletme görüşmeleridir."
    )
    st.markdown(
        "**Alıcı bulma kanalları:** "
        "[Irak Ticaret Odaları Federasyonu](https://www.fcciraq.org/) · "
        "[Erbil Ticaret ve Sanayi Odası](https://www.erbilchamber.org/) · "
        "[Dalil Iraq](https://daliliraq.com/) · "
        "[T.C. Ticaret Bakanlığı Müşavire Danışın](https://musavire.ticaret.gov.tr/)"
    )

    with st.form("buyer_form", clear_on_submit=True):
        c1, c2 = st.columns(2)
        with c1:
            company = st.text_input("İşletme adı")
            contact = st.text_input("Görüşülen kişi / görev")
            product = st.text_input("İstenen ürün ve model")
            monthly_need = st.text_input("Aylık ihtiyaç miktarı")
        with c2:
            supplier = st.text_input("Mevcut tedarikçi / ülke")
            target_price = st.text_input("Alıcının bildirdiği fiyat beklentisi")
            meeting_date = st.date_input("Görüşme tarihi", value=date.today())
            follow_up = st.date_input("Takip tarihi", value=date.today())
        problem = st.text_area("Tedarik sorunu veya eksikliği")
        evidence = st.selectbox("Talep kanıtı", [
            "Henüz doğrulanmadı", "Sözlü talep", "Yazılı talep",
            "Teklif istendi", "Numune istendi", "Deneme siparişi"])
        submitted = st.form_submit_button("Araştırma notunu ekle")

    if submitted:
        st.session_state["buyer_notes"].append({
            "İşletme": company, "İlgili kişi": contact, "Ürün": product,
            "Aylık ihtiyaç": monthly_need, "Mevcut tedarikçi": supplier,
            "Sorun": problem, "Fiyat beklentisi": target_price,
            "Talep kanıtı": evidence,
            "Görüşme tarihi": str(meeting_date),
            "Takip tarihi": str(follow_up)
        })
        st.success("Not araştırma listesine eklendi.")

    if st.session_state["buyer_notes"]:
        notes_df = pd.DataFrame(st.session_state["buyer_notes"])
        st.dataframe(notes_df, use_container_width=True)
        show_download(notes_df, "erbil_alici_arastirma_notlari.csv")
        if st.button("🗑️ Alıcı notlarını temizle"):
            st.session_state["buyer_notes"] = []
            st.rerun()

# =========================================================
# TAB 6 — FUAR TAKVİMİ
# =========================================================
with tab_fair:
    st.header("Fuar ve etkinlik takvimi")
    st.warning(
        "Fuar tarihleri her yıl değişir. Aşağıdaki tabloya yalnızca resmî fuar sitesinden "
        "doğruladığınız tarihleri girin."
    )
    st.markdown(
        "**Takip edilecek organizasyonlar:** "
        "[Erbil Uluslararası Fuarı](https://www.erbilfair.com/) · "
        "[Bağdat Uluslararası Fuarı](https://www.baghdadfair.com/) · "
        "[Iraq Build Expo](https://www.iraqbuildexpo.com/) · "
        "[T.C. Ticaret Bakanlığı Yurtdışı Fuar Duyuruları](https://www.ticaret.gov.tr/)"
    )
    editable_table("fair_rows", list(st.session_state["fair_rows"].columns),
                   "fair_editor")

# =========================================================
# TAB 7 — NİŞ ÜRÜNLER
# =========================================================
with tab_niche:
    st.header("Niş ürün adayları ve kanıt durumu")
    st.write(
        "Bir ürünü 'fırsat' olarak işaretlemek için ticaret verisi, alıcı görüşmesi ve "
        "rekabet analizinin birlikte bulunması gerekir. Bu tablo aday listesidir."
    )
    st.markdown(
        "**Kanıt seviyeleri:** Fikir → Masa başı veri → Alıcı görüşmesi → "
        "Numune/teklif → Deneme siparişi"
    )
    editable_table("niche_rows", list(st.session_state["niche_rows"].columns),
                   "niche_editor")

# =========================================================
# TAB 8 — RAPOR & DIŞA AKTARMA
# =========================================================
with tab_report:
    st.header("Araştırma raporu ve dışa aktarma")
    st.write("Tüm modüllerde doğruladığınız kayıtları tek pakette indirin.")

    summary_rows = []
    for label, key in [
        ("Gümrük & Vergi", "tariff_rows"),
        ("Uygunluk", "compliance_rows"),
        ("Lojistik", "logistics_rows"),
        ("Fuar", "fair_rows"),
        ("Niş Ürün", "niche_rows")
    ]:
        frame = st.session_state.get(key)
        count = 0 if frame is None else len(frame)
        summary_rows.append({"Modül": label, "Kayıt sayısı": count})

    buyer_count = len(st.session_state.get("buyer_notes", []))
    summary_rows.append({"Modül": "Alıcı notları", "Kayıt sayısı": buyer_count})

    st.dataframe(pd.DataFrame(summary_rows), use_container_width=True)

    trade_files = {}
    if "imports_df" in st.session_state:
        hs = st.session_state.get("research_hs", "x")
        trade_files[f"irak_ithalat_HS_{hs}.csv"] = st.session_state["imports_df"]
        trade_files[f"turkiye_irak_ihracat_HS_{hs}.csv"] = st.session_state["turkey_df"]
        trade_files[f"tedarikci_ulke_ham_veri_HS_{hs}.csv"] = st.session_state.get("competitors_df")

    all_files = {
        **trade_files,
        "gumruk_vergi.csv": st.session_state["tariff_rows"],
        "uygunluk.csv": st.session_state["compliance_rows"],
        "lojistik.csv": st.session_state["logistics_rows"],
        "fuarlar.csv": st.session_state["fair_rows"],
        "nis_urunler.csv": st.session_state["niche_rows"],
        "alici_notlari.csv": pd.DataFrame(st.session_state["buyer_notes"])
    }
    zip_download(all_files)

    st.divider()
    st.header("Veri kaynakları")
    st.markdown("""
- [UN Comtrade](https://comtradeplus.un.org/)
- [UN Comtrade API belgeleri](https://comtrade.un.org/en/api-docs)
- [ITC Trade Map](https://www.trademap.org/)
- [World Bank WITS](https://wits.worldbank.org/)
- [Irak Merkez İstatistik Kurumu](https://cosit.gov.iq/)
- [Irak Gümrük Genel Otoritesi](https://www.customs.gov.iq/)
- [COSQC — Irak Standartlar ve Kalite Kontrol Kurumu](https://cosqc.gov.iq/)
- [Erbil Ticaret ve Sanayi Odası](https://www.erbilchamber.org/)
""")
    st.caption(
        "Fırsat Sistemi | Araştırma ve karar destek aracıdır. "
        "Ticari başarı, kârlılık veya arz açığı garantisi vermez."
        )
