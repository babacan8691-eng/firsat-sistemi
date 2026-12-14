# app.py
# Fırsat Sistemi | Irak Niş Ürün ve KOBİ Odaklı Araştırma
# Canlı veri: UN Comtrade Public Preview API

import streamlit as st
import pandas as pd
import requests
import plotly.express as px
import re
import io
import zipfile
from datetime import date

st.set_page_config(page_title="Fırsat Sistemi | Niş Ürün", page_icon="🎯", layout="wide")

API_URL = "https://comtradeapi.un.org/public/v1/preview/C/A/HS"
IRAQ_CODE, TURKEY_CODE, WORLD_CODE = 368, 792, 0

# --- Yardımcı Fonksiyonlar ---
def money(v):
    return "Veri yok" if v is None else f"${v:,.0f}"

def safe_sum(df, col):
    if df.empty or col not in df.columns: return None
    vals = pd.to_numeric(df[col], errors="coerce").dropna()
    return float(vals.sum()) if not vals.empty else None

@st.cache_data(ttl=21600, show_spinner=False)
def get_trade_data(reporter, year, hs, flow, partner=None):
    params = {"reporterCode": reporter, "period": year, "cmdCode": hs, "flowCode": flow}
    if partner is not None: params["partnerCode"] = partner
    r = requests.get(API_URL, params=params, timeout=40)
    r.raise_for_status()
    res = r.json()
    if res.get("error"): raise ValueError(res["error"])
    rows = res.get("data", [])
    if not rows: return pd.DataFrame()
    df = pd.DataFrame(rows)
    for c in ["primaryValue", "netWgt", "qty", "grossWgt", "partnerCode"]:
        if c in df.columns: df[c] = pd.to_numeric(df[c], errors="coerce")
    return df

def show_download(df, name):
    if df is not None and not df.empty:
        st.download_button("⬇️ CSV indir", df.to_csv(index=False).encode("utf-8-sig"),
                           file_name=name, mime="text/csv", key=f"dl_{name}_{len(df)}")

def get_state_df(key, cols):
    if key not in st.session_state or st.session_state[key] is None:
        st.session_state[key] = pd.DataFrame(columns=cols)
    return st.session_state[key]

def editable_table(state_key, cols, editor_key):
    cur = get_state_df(state_key, cols)
    ed = st.data_editor(cur, num_rows="dynamic", use_container_width=True, key=editor_key,
                        column_config={c: st.column_config.TextColumn(c) for c in cols})
    st.session_state[state_key] = ed
    return ed

# --- Niş Ürün Adayları (KOBİ Odaklı) ---
NICHE_PRODUCTS = [
    {"Ürün": "İşlemeli Kumaş ve Motifler", "HS": "581092",
     "Gerekçe": "Hafif, yüksek katma değer; tekstil atölyelerine küçük partilerle satış.",
     "Kanıt": "Irak ithalatı 41,1M$ (Nis 2025-Mart 2026); ana alıcılar konfeksiyon/ev tekstili üreticileri.",
     "Rakip": "Çin, Türkiye"},
    {"Ürün": "Kadın Çorabı (Modesty Odaklı)", "HS": "6115",
     "Gerekçe": "Irak pazarının %85-95'i ithal; orta segment ve özel etiketli ürünlerde boşluk. Düşük ağırlık.",
     "Kanıt": "Çin %83, Türkiye %9 pay. Modesty odaklı ürünler daha yüksek marj sunuyor.",
     "Rakip": "Çin, İran"},
    {"Ürün": "Şal, Eşarp ve Örgü Tekstiller", "HS": "6117",
     "Gerekçe": "Türkiye'nin %9,4 pay ile ikinci tedarikçi olduğu, Çin'in domine ettiği alan. Hacim küçük, değer yüksek.",
     "Kanıt": "Dijital/sosyal ticaret perakende satışların %5-12'si ve büyüyor.",
     "Rakip": "Çin"},
    {"Ürün": "Kapitone Tekstil Ürünleri", "HS": "5810",
     "Gerekçe": "Türkiye en büyük tedarikçi. Mobilya ve otel yatırımlarıyla talep artıyor.",
     "Kanıt": "Erbil/Bağdat'ta inşaat ve modern perakende yoğun; otel talebi kuzeyde büyüyor.",
     "Rakip": "Çin"},
    {"Ürün": "Dekoratif Ev Tekstili (Halı Dışı)", "HS": "6304",
     "Gerekçe": "Yeniden yapılanma ve konut yatırımlarıyla talep artıyor. Türk ürünleri kalite/tasarımla tercih ediliyor.",
     "Kanıt": "Konut sayısındaki artışa paralel ev tekstili talebi artıyor.",
     "Rakip": "İran, Çin"},
    {"Ürün": "Ambalajlı Şekerleme (Hediyelik)", "HS": "170490, 170410",
     "Gerekçe": "Ramazan/bayram dönemlerinde kutulu seriler için KOBİ ölçeğinde fırsat.",
     "Kanıt": "Gıda ihracatında PSI zorunlu; etiketleme kuralları net.",
     "Rakip": "İran, BAE"},
    {"Ürün": "İşlenmiş Doğal Taş (Küçük Parti)", "HS": "6802",
     "Gerekçe": "Türkiye Irak doğal taş ithalatının %70'i. Küçük müteahhit ve dekorasyon projelerine satış.",
     "Kanıt": "Perakende satışlar konut sahipleri ve küçük müteahhitler tarafından yönlendiriliyor.",
     "Rakip": "İtalya, Çin, Hindistan"},
    {"Ürün": "Mobilya Aksesuarları ve Parçaları", "HS": "940399",
     "Gerekçe": "Büyük mobilya yerine aksesuar/parça; düşük hacim, yüksek çeşitlilik.",
     "Kanıt": "Erbil/Süleymaniye'de mobilyanın büyük kısmı Türk marka/ithalatçı ürünlerinden oluşuyor.",
     "Rakip": "Çin, İran"},
]

# --- Session State Başlatma ---
def init_state():
    defaults = {
        "buyer_notes": [],
        "logistics_notes": pd.DataFrame(columns=["Konu", "Güzergah/Kapı", "Risk", "Önlem", "Kaynak", "Not"]),
        "niche_notes": pd.DataFrame(columns=["Ürün", "HS", "Aksiyon", "Kanıt Durumu", "Not"]),
        "research_errors": []
    }
    for k, v in defaults.items():
        if k not in st.session_state: st.session_state[k] = v
init_state()

st.title("🎯 IRAQ NICHE MARKET RESEARCH")
st.subheader("KOBİ Odaklı Niş Ürün ve Küçük Parti İhracat Araştırma Sistemi")
st.caption("Ticaret verisi UN Comtrade'den canlı çekilir. Niş adaylar ve lojistik/alıcı kayıtları sizin doğrulamanıza dayanır.")

tab_discover, tab_trade, tab_logistics, tab_buyer, tab_report = st.tabs([
    "🎯 Niş Ürün Keşfi",
    "📊 Ticaret Verisi (HS Bazlı)",
    "🚚 Küçük Parti Lojistik",
    "🤝 Alıcı Keşif",
    "📁 Rapor & Dışa Aktarma"
])

# =========================================================
# TAB 1 — NİŞ ÜRÜN KEŞFİ
# =========================================================
with tab_discover:
    st.header("KOBİ'ler için niş ürün adayları")
    st.info("Aşağıdaki adaylar; düşük MOQ, düşük navlun maliyeti ve yüksek marj potansiyeli kriterlerine göre seçilmiştir. "
            "Her aday için ticaret verisini 'Ticaret Verisi' sekmesinden HS koduyla sorgulayabilirsiniz.")

    for i, p in enumerate(NICHE_PRODUCTS):
        with st.expander(f"{i+1}. {p['Ürün']} (HS: {p['HS']})"):
            st.write(f"**Gerekçe:** {p['Gerekçe']}")
            st.write(f"**Kanıt:** {p['Kanıt']}")
            st.write(f"**Rakip:** {p['Rakip']}")
            st.caption("Bu bir aday listesidir; kesin fırsat kararı için alıcı görüşmesi ve numune süreci gerekir.")

    st.divider()
    st.subheader("Niş ürün aksiyon takibi")
    st.write("Beğendiğiniz adaylar için aksiyon durumunu buraya kaydedin.")
    editable_table("niche_notes", list(st.session_state["niche_notes"].columns), "niche_editor")

# =========================================================
# TAB 2 — TİCARET VERİSİ (HS BAZLI)
# =========================================================
with tab_trade:
    st.header("HS kodu ile Irak ithalatı ve Türkiye ihracatı")
    st.caption("Niş adaylardan birinin HS kodunu buraya girerek yıllara göre ithalat ve Türkiye payını görebilirsiniz.")

    c1, c2, c3 = st.columns(3)
    with c1: hs_code = st.text_input("HS kodu", value="581092", key="hs_input").strip()
    with c2: start_year = st.selectbox("Başlangıç", list(range(2019, 2027)), index=2, key="sy")
    with c3: end_year = st.selectbox("Bitiş", list(range(2019, 2027)), index=6, key="ey")

    valid = bool(re.fullmatch(r"\d{2}|\d{4}|\d{6}", hs_code))
    if not valid: st.error("HS kodu 2, 4 veya 6 haneli olmalıdır.")

    run = st.button("🔍 VERİYİ ÇEK", type="primary", use_container_width=True, disabled=not valid)

    if run and valid:
        years = list(range(start_year, end_year + 1))
        imp_rows, tr_rows, errors = [], [], []
        prog = st.progress(0); status = st.empty()
        total = len(years) * 2; done = 0

        for y in years:
            try:
                status.write(f"{y}: Irak ithalatı...")
                df_i = get_trade_data(IRAQ_CODE, y, hs_code, "M", WORLD_CODE)
                imp_rows.append({"Yıl": y, "İthalat (USD)": safe_sum(df_i, "primaryValue"),
                                 "Net ağırlık (kg)": safe_sum(df_i, "netWgt")})
            except Exception as e:
                errors.append(f"{y} ithalat: {e}")
                imp_rows.append({"Yıl": y, "İthalat (USD)": None, "Net ağırlık (kg)": None})
            done += 1; prog.progress(done / total)

            try:
                status.write(f"{y}: Türkiye ihracatı...")
                df_t = get_trade_data(TURKEY_CODE, y, hs_code, "X", IRAQ_CODE)
                tr_rows.append({"Yıl": y, "Türkiye ihracatı (USD)": safe_sum(df_t, "primaryValue"),
                                "Net ağırlık (kg)": safe_sum(df_t, "netWgt")})
            except Exception as e:
                errors.append(f"{y} Türkiye: {e}")
                tr_rows.append({"Yıl": y, "Türkiye ihracatı (USD)": None, "Net ağırlık (kg)": None})
            done += 1; prog.progress(done / total)

        status.success("Tamamlandı.")
        st.session_state["imp_df"] = pd.DataFrame(imp_rows)
        st.session_state["tr_df"] = pd.DataFrame(tr_rows)
        st.session_state["hs_used"] = hs_code
        st.session_state["research_errors"] = errors

    if "imp_df" in st.session_state:
        imp_df, tr_df, hs = st.session_state["imp_df"], st.session_state["tr_df"], st.session_state["hs_used"]
        st.subheader(f"Sonuçlar: HS {hs}")
        st.dataframe(imp_df, use_container_width=True)
        if not imp_df.dropna(subset=["İthalat (USD)"]).empty:
            st.plotly_chart(px.bar(imp_df.dropna(subset=["İthalat (USD)"]), x="Yıl", y="İthalat (USD)",
                                   title="Irak ithalatı"), use_container_width=True)
        st.dataframe(tr_df, use_container_width=True)
        if not tr_df.dropna(subset=["Türkiye ihracatı (USD)"]).empty:
            st.plotly_chart(px.line(tr_df.dropna(subset=["Türkiye ihracatı (USD)"]), x="Yıl",
                                    y="Türkiye ihracatı (USD)", markers=True,
                                    title="Türkiye'nin Irak'a ihracatı"), use_container_width=True)
        if errors := st.session_state.get("research_errors"):
            with st.expander("Uyarılar"):
                for e in errors: st.write("• " + e) # =========================================================
# TAB 3 — KÜÇÜK PARTİ LOJİSTİK
# =========================================================
with tab_logistics:
    st.header("Küçük parti (1-5 palet / 100-500 kg) lojistik ve gümrük kaydı")
    st.warning("Küçük gönderilerde sınır kapısı seçimi, belge hazırlığı ve bekleme süreleri kritik önemdedir. "
               "Aşağıdaki kayıtları nakliyeciniz ve gümrük müşavirinizle doğrulayın.")

    st.markdown("""
    **Küçük parti için kritik başlıklar:**
    - **Habur / İbrahim Halil:** IKBY'ye girişte daha hızlı; ancak Bağdat'a geçişte ikincil federal kontrol olabilir[reference:10].
    - **Erbil Havalimanı:** Küçük ve acil gönderiler için hava kargo seçeneği; DHL/FedEx mevcut[reference:11].
    - **Belgeler:** Ticari fatura, paketleme listesi, menşe şahadetnamesi, CMR; bazı ürünlerde CoC (COSQC) ve gıdada PSI zorunlu[reference:12][reference:13].
    - **Vergi:** Standart gümrük vergisi %0-30; yeniden yapılanma muafiyetleri olabilir. Federal düzeyde KDV yok; IKBY'de bazı ürünlerde ÖTV var[reference:14][reference:15].
    - **Ödeme:** IKBY'den federal Irak'a geçişte banka transferi ön bildirim (ön kod 05) gerektirebilir[reference:16].
    """)
    editable_table("logistics_notes", list(st.session_state["logistics_notes"].columns), "log_editor")

# =========================================================
# TAB 4 — ALICI KEŞİF
# =========================================================
with tab_buyer:
    st.header("Küçük ölçekli alıcı ve distribütör keşfi")
    st.write("Bu bölümde Erbil, Süleymaniye, Duhok ve Bağdat'taki küçük/orta ölçekli alıcı görüşmelerinizi kaydedin.")

    st.markdown("""
    **Doğrulanmış alıcı bulma kanalları:**
    - **T.C. Ticaret Bakanlığı "Müşavire Danışın"** uygulaması: potansiyel ithalatçı listeleri talep edilebilir[reference:17].
    - **Dalil Iraq Business Directory:** Irak şirket rehberi (daliliraq.com)[reference:18].
    - **Erbil Ticaret ve Sanayi Odası:** +964 750 735 8937 / info@erbilchamber.com[reference:19].
    - **Irak Ticaret Odaları Federasyonu:** fice.org.iq[reference:20].
    - **Go4WorldBusiness:** "Furniture Buyers & Importers in Iraq" gibi sektörel listeler[reference:21].
    """)

    with st.form("buyer_form", clear_on_submit=True):
        c1, c2 = st.columns(2)
        with c1:
            company = st.text_input("İşletme adı")
            city = st.selectbox("Şehir", ["Erbil", "Süleymaniye", "Duhok", "Bağdat", "Basra", "Diğer"])
            product = st.text_input("İlgilendiği niş ürün / HS")
        with c2:
            contact = st.text_input("Görüşülen kişi / görev")
            need = st.text_input("Aylık ihtiyaç (adet/kg)")
            evidence = st.selectbox("Talep kanıtı", ["Henüz doğrulanmadı", "Sözlü talep", "Yazılı talep",
                                                     "Teklif istendi", "Numune istendi", "Deneme siparişi"])
        problem = st.text_area("Tedarik sorunu / eksiklik")
        submitted = st.form_submit_button("Alıcı notunu kaydet")

    if submitted:
        st.session_state["buyer_notes"].append({
            "İşletme": company, "Şehir": city, "Ürün/HS": product, "İlgili kişi": contact,
            "Aylık ihtiyaç": need, "Talep kanıtı": evidence, "Sorun": problem
        })
        st.success("Not kaydedildi.")

    if st.session_state["buyer_notes"]:
        bdf = pd.DataFrame(st.session_state["buyer_notes"])
        st.dataframe(bdf, use_container_width=True)
        show_download(bdf, "kobi_alici_notlari.csv")
        if st.button("🗑️ Notları temizle"):
            st.session_state["buyer_notes"] = []
            st.rerun()

# =========================================================
# TAB 5 — RAPOR & DIŞA AKTARMA
# =========================================================
with tab_report:
    st.header("Araştırma raporu ve dışa aktarma")
    st.write("Tüm doğrulanmış kayıtlarınızı tek bir ZIP paketinde indirin.")

    summary = []
    for label, key in [("Niş Ürün Aksiyon", "niche_notes"), ("Lojistik", "logistics_notes")]:
        df = st.session_state.get(key)
        summary.append({"Modül": label, "Kayıt sayısı": 0 if df is None else len(df)})
    summary.append({"Modül": "Alıcı Notları", "Kayıt sayısı": len(st.session_state.get("buyer_notes", []))})
    st.dataframe(pd.DataFrame(summary), use_container_width=True)

    files = {
        "nis_urun_aksiyon.csv": st.session_state.get("niche_notes"),
        "lojistik.csv": st.session_state.get("logistics_notes"),
        "alici_notlari.csv": pd.DataFrame(st.session_state.get("buyer_notes", []))
    }
    if "imp_df" in st.session_state:
        hs = st.session_state.get("hs_used", "x")
        files[f"irak_ithalat_HS_{hs}.csv"] = st.session_state["imp_df"]
        files[f"turkiye_ihracat_HS_{hs}.csv"] = st.session_state["tr_df"]

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, df in files.items():
            if df is not None and not df.empty:
                zf.writestr(name, df.to_csv(index=False).encode("utf-8-sig"))
    if buf.getbuffer().nbytes > 0:
        st.download_button("⬇️ TÜM ARAŞTIRMA PAKETİNİ İNDİR (ZIP)", data=buf.getvalue(),
                           file_name="irak_nis_kobi_arastirma.zip", mime="application/zip", key="zip_all")
    else:
        st.info("İndirilecek doğrulanmış kayıt yok.")

    st.caption("Kaynaklar: UN Comtrade, T.C. Ticaret Bakanlığı Irak sektör raporları, IndexBox, IAM, Rateships. "
               "Bu araç karar destek amaçlıdır; ticari başarı garantisi vermez.")
