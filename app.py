# app.py
# Fırsat Sistemi | Irak Niş Ürün ve KOBİ Odaklı Araştırma + Akıllı Alıcı Radarı (Düzeltilmiş)

import streamlit as st
import pandas as pd
import requests
import plotly.express as px
import re
import io
import zipfile
from datetime import date

st.set_page_config(page_title="Fırsat Sistemi | Irak Pazarı", page_icon="🎯", layout="wide")

API_URL = "https://comtradeapi.un.org/public/v1/preview/C/A/HS"
IRAQ_CODE, TURKEY_CODE, WORLD_CODE = 368, 792, 0

# =========================================================
# YARDIMCI FONKSİYONLAR
# =========================================================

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

def extract_field(item, keys, default="-"):
    for k in keys:
        if k in item and item[k] not in [None, "", []]:
            val = item[k]
            if isinstance(val, (dict, list)): val = str(val)
            return str(val)
    return default

# =========================================================
# AKILLI EŞLEŞTİRME MOTORU (Hassas)
# =========================================================

EXCLUDE_PHRASES = [
    "school furniture", "office furniture", "complete furniture",
    "laptop", "laptops", "computer", "printer", "printers", "toner",
    "switchgear", "transformer", "substation", "cable", "cables",
    "software", "network security", "sports equipment", "school equipment",
    "vocational equipment", "cash transfer", "social registry",
    "generator", "vehicle", "truck", "car", "machinery", "medical", "medicine"
]

def check_match(text):
    if not text: return None
    text_lower = str(text).lower().strip()
    if any(ex in text_lower for ex in EXCLUDE_PHRASES): return None
    for p in NICHE_PRODUCTS:
        for kw in p.get("keywords", []):
            if re.search(rf"\b{re.escape(kw)}\b", text_lower):
                return p["Ürün"]
    return None

def classify_source(source, title):
    t = str(title).lower()
    if source == "MENA İhale":
        if any(w in t for w in ["supply of", "procurement of", "development of", "supervision"]):
            return "Kurumsal / İhale"
        return "Kamu Alımı"
    return "B2B Alıcı Talebi"

# =========================================================
# OTOMATİK ALICI RADARI (APIFY) FONKSİYONLARI
# =========================================================

@st.cache_data(ttl=3600, show_spinner=False)
def fetch_alibaba_rfqs(token, country_filter="Iraq"):
    actor_id = "apt_marble~alibaba-rfq-scraper"
    url = f"https://api.apify.com/v2/acts/{actor_id}/run-sync-get-dataset-items"
    payload = {
        "searchTerms": [],
        "buyerCountries": [country_filter],
        "maxItems": 20
    }
    headers = {"Authorization": f"Bearer {token}"}
    try:
        resp = requests.post(url, json=payload, headers=headers, timeout=90)
        resp.raise_for_status()
        return resp.json()
    except Exception as e:
        return [{"error": f"Alibaba RFQ çekilemedi: {e}"}]

@st.cache_data(ttl=3600, show_spinner=False)
def fetch_mena_tenders(token, country="Iraq"):
    actor_id = "alfhar~mena-tenders-scraper"
    url = f"https://api.apify.com/v2/acts/{actor_id}/run-sync-get-dataset-items"
    payload = {"countries": [country], "maxItems": 20}
    headers = {"Authorization": f"Bearer {token}"}
    try:
        resp = requests.post(url, json=payload, headers=headers, timeout=90)
        resp.raise_for_status()
        return resp.json()
    except Exception as e:
        return [{"error": f"MENA İhaleleri çekilemedi: {e}"}]

# =========================================================
# VERİ TANIMLARI VE BAŞLANGIÇ DURUMU
# =========================================================

NICHE_PRODUCTS = [
    {"Ürün": "İşlemeli Kumaş ve Motifler", "HS": "581092", "Gerekçe": "Hafif, yüksek katma değer; konfeksiyon atölyelerine küçük partilerle satış.", "Kanıt": "Irak ithalatı 41,1M$; ana alıcılar konfeksiyon/ev tekstili üreticileri.", "Rakip": "Çin, Türkiye", "keywords": ["embroidered fabric", "embroidery", "lace fabric", "guipure", "textile motif", "embroidered"]},
    {"Ürün": "Kadın Çorabı (Modesty Odaklı)", "HS": "6115", "Gerekçe": "Pazarın %85-95'i ithal; orta segment ve özel etiketli ürünlerde boşluk.", "Kanıt": "Çin %83, Türkiye %9 pay.", "Rakip": "Çin, İran", "keywords": ["women socks", "socks", "stockings", "hosiery", "tights", "knee high"]},
    {"Ürün": "Şal, Eşarp ve Örgü Tekstiller", "HS": "6117", "Gerekçe": "Türkiye'nin %9,4 pay ile ikinci tedarikçi olduğu alan. Hacim küçük, değer yüksek.", "Kanıt": "Dijital/sosyal ticaret perakendenin %5-12'si ve büyüyor.", "Rakip": "Çin", "keywords": ["scarf", "shawl", "hijab", "chiffon scarf", "pashmina", "knitted wrap"]},
    {"Ürün": "Kapitone Tekstil Ürünleri", "HS": "5810", "Gerekçe": "Mobilya ve otel yatırımlarıyla talep artıyor.", "Kanıt": "Erbil/Bağdat'ta inşaat ve otel yatırımları.", "Rakip": "Çin", "keywords": ["quilted fabric", "quilted textile", "quilted", "mattress pad", "bedding textile"]},
    {"Ürün": "Ambalajlı Şekerleme / Çikolata", "HS": "170490", "Gerekçe": "Ramazan/bayram dönemlerinde kutulu/hediyelik seriler.", "Kanıt": "Gıdada PSI zorunlu; etiketleme kuralları net.", "Rakip": "İran, BAE", "keywords": ["confectionery", "chocolate", "candy", "wafer", "sweets", "packaged sweets"]},
    {"Ürün": "İşlenmiş Doğal Taş / Mermer", "HS": "6802", "Gerekçe": "Türkiye Irak doğal taş ithalatının %70'i. Küçük projelere satış.", "Kanıt": "Küçük müteahhitler ve dekorasyon projeleri.", "Rakip": "İtalya, Çin", "keywords": ["marble slab", "granite tile", "natural stone", "travertine", "stone cladding"]},
    {"Ürün": "Mobilya Aksesuarları / Parçaları", "HS": "940399", "Gerekçe": "Büyük mobilya yerine aksesuar/parça; düşük hacim, yüksek çeşitlilik.", "Kanıt": "Erbil/Süleymaniye'de mobilyanın büyük kısmı Türk marka.", "Rakip": "Çin, İran", "keywords": ["furniture hardware", "cabinet handle", "drawer knob", "furniture fitting", "furniture part", "sofa leg"]},
    {"Ürün": "Küçük Ev ve Mutfak Gereçleri", "HS": "732393", "Gerekçe": "Toptancılar birkaç yüz adetlik karışık siparişlerle çalışıyor.", "Kanıt": "Erbil fuarları küçük partili alımlara uygun.", "Rakip": "Çin, İran", "keywords": ["kitchenware", "cookware", "storage container", "plastic houseware", "kitchen utensils"]}
]

def init_state():
    defaults = {
        "buyer_notes": [],
        "logistics_notes": pd.DataFrame(columns=["Konu", "Güzergah", "Risk", "Önlem", "Kaynak"]),
        "niche_notes": pd.DataFrame(columns=["Ürün", "HS", "Aksiyon", "Kanıt Durumu", "Not"]),
        "manuel_firsatlar": [],
        "radar_matched": pd.DataFrame(),
        "radar_other": pd.DataFrame(),
        "research_errors": []
    }
    for k, v in defaults.items():
        if k not in st.session_state: st.session_state[k] = v

init_state()

# =========================================================
# ARAYÜZ BAŞLIĞI
# =========================================================
st.title("🎯 IRAQ NICHE MARKET RESEARCH")
st.subheader("KOBİ Odaklı Niş Ürün ve Akıllı Alıcı Araştırma Sistemi")
st.caption("Ticaret verisi UN Comtrade'den canlı çekilir. Alıcı Radarı, ürünlerinizle eşleşen talepleri hassas filtrelerle tespit eder.")

tab_discover, tab_radar, tab_trade, tab_logistics, tab_buyer, tab_report = st.tabs([
    "🎯 Niş Ürün Keşfi",
    "📡 Alıcı Radarı & Sinyal",
    "📊 Ticaret Verisi",
    "🚚 Lojistik",
    "🤝 Alıcı Notları",
    "📁 Rapor & İndir"
])

# =========================================================
# TAB 1 — NİŞ ÜRÜN KEŞFİ
# =========================================================
with tab_discover:
    st.header("KOBİ'ler için niş ürün adayları")
    st.info("Aşağıdaki adaylar; düşük MOQ, düşük navlun ve yüksek marj kriterlerine göre seçilmiştir. Eşleştirme motoru bu ürünlerin İngilizce anahtar kelimelerini kullanır.")
    for i, p in enumerate(NICHE_PRODUCTS):
        with st.expander(f"{i+1}. {p['Ürün']} (HS: {p['HS']})"):
            st.write(f"**Gerekçe:** {p['Gerekçe']}")
            st.write(f"**Kanıt:** {p['Kanıt']}")
            st.write(f"**Rakip:** {p['Rakip']}")
            st.caption(f"Eşleşme anahtar kelimeleri: {', '.join(p['keywords'])}")
    st.divider()
    st.subheader("Niş ürün aksiyon takibi")
    editable_table("niche_notes", list(st.session_state["niche_notes"].columns), "niche_editor")

# =========================================================
# TAB 2 — ALICI RADARI & SİNYAL
# =========================================================
with tab_radar:
    st.header("📡 Canlı Alıcı Radarı ve Eşleştirme Sinyali")
    st.markdown("Sistem, çekilen talepleri **Niş Ürün Keşfi** sekmesindeki ürünlerle karşılaştırır. Okul mobilyası, bilgisayar, trafo gibi büyük kurumsal ihaleler otomatik olarak dışlanır.")

    token_input = st.text_input("Apify API Token (Gizli tutulur)", type="password", help="console.apify.com → Settings → API & Integrations bölümünden alın.")

    c1, c2 = st.columns(2)
    with c1: use_alibaba = st.checkbox("Alibaba RFQ (Irak) Taranacak", value=True)
    with c2: use_mena = st.checkbox("MENA İhaleleri (Irak) Taranacak", value=True)

    if st.button("🚀 Radarı Başlat ve Eşleştir", type="primary", use_container_width=True):
        if not token_input:
            st.warning("Lütfen Apify API Token'ınızı girin.")
        else:
            all_results = []
            raw_samples = []

            if use_alibaba:
                with st.spinner("Alibaba RFQ taranıyor..."):
                    rfqs = fetch_alibaba_rfqs(token_input)
                    if rfqs:
                        raw_samples.append(("Alibaba", rfqs[0]))
                    for r in rfqs:
                        if "error" in r: st.error(r["error"])
                        else:
                            all_results.append({
                                "Kaynak": "Alibaba RFQ",
                                "Talep / İhale": extract_field(r, ["title", "productName", "name", "description"]),
                                "Miktar": extract_field(r, ["quantity", "qty", "amount"]),
                                "Ülke": extract_field(r, ["country", "buyerCountry", "countryName"], "Iraq"),
                                "Son Teklif": extract_field(r, ["closingDate", "deadline", "endDate"]),
                                "Alıcı / Kurum": extract_field(r, ["buyerName", "company", "organization"]),
                                "Link": extract_field(r, ["url", "link", "detailUrl"]),
                                "Durum": "Açık"
                            })

            if use_mena:
                with st.spinner("MENA ihaleleri taranıyor..."):
                    tenders = fetch_mena_tenders(token_input)
                    if tenders:
                        raw_samples.append(("MENA", tenders[0]))
                    for t in tenders:
                        if "error" in t: st.error(t["error"])
                        else:
                            all_results.append({
                                "Kaynak": "MENA İhale",
                                "Talep / İhale": extract_field(t, ["title", "noticeTitle", "name", "description"]),
                                "Miktar": extract_field(t, ["quantity", "estimatedValue", "budget", "value"]),
                                "Ülke": extract_field(t, ["country", "countryName"], "Iraq"),
                                "Son Teklif": extract_field(t, ["deadline", "closingDate", "submissionDeadline", "bidDeadline"]),
                                "Alıcı / Kurum": extract_field(t, ["organization", "buyer", "procuringEntity", "agency"]),
                                "Link": extract_field(t, ["url", "link", "noticeUrl", "detailUrl"]),
                                "Durum": "Açık"
                            })

            if raw_samples:
                with st.expander("🔎 Ham API Alanları (İlk Kayıtların Teşhisi)"):
                    for label, sample in raw_samples:
                        st.write(f"**{label} örnek alanlar:**")
                        st.json(sample if isinstance(sample, dict) else {"raw": sample})

            if all_results:
                df_res = pd.DataFrame(all_results)
                df_res["🎯 Eşleşen Niş Ürün"] = df_res["Talep / İhale"].apply(check_match)
                df_res["Kaynak Tipi"] = df_res.apply(lambda row: classify_source(row["Kaynak"], row["Talep / İhale"]), axis=1)

                matched_df = df_res[df_res["🎯 Eşleşen Niş Ürün"].notna()].copy()
                unmatched_df = df_res[df_res["🎯 Eşleşen Niş Ürün"].isna()].copy()

                st.session_state["radar_matched"] = matched_df
                st.session_state["radar_other"] = unmatched_df

                if not matched_df.empty:
                    st.toast(f"🚨 {len(matched_df)} adet KOBİ niş eşleşmesi bulundu!", icon="🎯")
                    st.success(f"🚨 **SİNYAL:** Niş ürünlerinizle eşleşen **{len(matched_df)}** talep bulundu! Aşağıdaki tabloda alıcı, miktar ve link bilgilerini kontrol edin.")
                    st.subheader("🔥 Yüksek Potansiyelli Niş Eşleşmeler")
                    st.dataframe(matched_df, use_container_width=True)
                else:
                    st.info("Taranan talepler arasında niş ürünlerinizle doğrudan eşleşen bir başlık bulunamadı. Kurumsal büyük ihaleler (okul mobilyası, trafo, yazılım vb.) filtrelendi.")

                st.subheader("Diğer Talepler ve Kurumsal İhaleler")
                st.caption("Bu liste KOBİ niş ürün odağınız dışındaki kurumsal/büyük ölçekli kayıtlardır.")
                st.dataframe(unmatched_df, use_container_width=True)
            else:
                st.warning("Şu an talep bulunamadı veya API limiti doldu.")

    if not st.session_state["radar_matched"].empty and not st.button("🔄 Yeniden Tara", key="retrigger_info"):
        st.subheader("💾 Son Tarama Eşleşmeleri")
        st.dataframe(st.session_state["radar_matched"], use_container_width=True)

    st.divider()
    st.subheader("📝 Manuel Fırsat Ekle")
    st.caption("Diğer platformlardan gördüğünüz talepleri ekleyin. Sistem başlığı niş ürünlerle eşleştirir.")

    with st.form("manuel_form", clear_on_submit=True):
        c1, c2 = st.columns(2)
        with c1:
            urun = st.text_input("Ürün / Talep Başlığı (İngilizce veya Türkçe)")
            kaynak = st.text_input("Kaynak (ör. Toolmart, WhatsApp, Erbil Ticaret Odası)")
        with c2:
            miktar = st.text_input("Miktar")
            son_tarih = st.date_input("Son Teklif Tarihi")
        eklendi = st.form_submit_button("Fırsatı Kaydet ve Eşleştir")

    if eklendi:
        eslesme = check_match(urun)
        st.session_state["manuel_firsatlar"].append({
            "Kaynak": kaynak, "Ürün": urun, "Miktar": miktar,
            "Son Teklif": str(son_tarih), "Eşleşme": eslesme if eslesme else "-"
        })
        if eslesme:
            st.success(f"Fırsat eklendi. 🚨 **SİNYAL:** Bu talep '{eslesme}' ürününüzle eşleşiyor!")
            st.balloons()
        else:
            st.success("Manuel talep eklendi (Doğrudan niş eşleşmesi bulunamadı).")

    if st.session_state["manuel_firsatlar"]:
        st.dataframe(pd.DataFrame(st.session_state["manuel_firsatlar"]), use_container_width=True)

# =========================================================
# TAB 3 — TİCARET VERİSİ
# =========================================================
with tab_trade:
    st.header("HS kodu ile Irak ithalatı ve Türkiye ihracatı")
    c1, c2, c3 = st.columns(3)
    with c1: hs_code = st.text_input("HS kodu", value="581092", key="hs_input").strip()
    with c2: start_year = st.selectbox("Başlangıç", list(range(2019, 2027)), index=2, key="sy")
    with c3: end_year = st.selectbox("Bitiş", list(range(2019, 2027)), index=6, key="ey")

    valid = bool(re.fullmatch(r"\d{2}|\d{4}|\d{6}", hs_code))
    if not valid: st.error("HS kodu 2, 4 veya 6 haneli olmalıdır.")

    if st.button("🔍 VERİYİ ÇEK", type="primary", use_container_width=True, disabled=not valid):
        years = list(range(start_year, end_year + 1))
        imp_rows, tr_rows, errors = [], [], []
        prog = st.progress(0); status = st.empty()
        total = len(years) * 2; done = 0

        for y in years:
            try:
                status.write(f"{y}: Irak ithalatı...")
                df_i = get_trade_data(IRAQ_CODE, y, hs_code, "M", WORLD_CODE)
                imp_rows.append({"Yıl": y, "İthalat (USD)": safe_sum(df_i, "primaryValue"), "Ağırlık (kg)": safe_sum(df_i, "netWgt")})
            except Exception as e:
                errors.append(f"{y} ithalat: {e}")
                imp_rows.append({"Yıl": y, "İthalat (USD)": None, "Ağırlık (kg)": None})
            done += 1; prog.progress(done / total)

            try:
                status.write(f"{y}: Türkiye ihracatı...")
                df_t = get_trade_data(TURKEY_CODE, y, hs_code, "X", IRAQ_CODE)
                tr_rows.append({"Yıl": y, "Türkiye İhracatı (USD)": safe_sum(df_t, "primaryValue"), "Ağırlık (kg)": safe_sum(df_t, "netWgt")})
            except Exception as e:
                errors.append(f"{y} Türkiye: {e}")
                tr_rows.append({"Yıl": y, "Türkiye İhracatı (USD)": None, "Ağırlık (kg)": None})
            done += 1; prog.progress(done / total)

        status.success("Tamamlandı.")
        st.session_state["imp_df"] = pd.DataFrame(imp_rows, columns=["Yıl", "İthalat (USD)", "Ağırlık (kg)"])
        st.session_state["tr_df"] = pd.DataFrame(tr_rows, columns=["Yıl", "Türkiye İhracatı (USD)", "Ağırlık (kg)"])
        st.session_state["hs_used"] = hs_code
        st.session_state["research_errors"] = errors

    if "imp_df" in st.session_state:
        imp_df = st.session_state["imp_df"]; tr_df = st.session_state["tr_df"]; hs = st.session_state["hs_used"]
        st.subheader(f"Sonuçlar: HS {hs}")
        st.dataframe(imp_df, use_container_width=True)
        imp_chart = imp_df.dropna(subset=["İthalat (USD)"])
        if not imp_chart.empty:
            st.plotly_chart(px.bar(imp_chart, x="Yıl", y="İthalat (USD)", title="Irak İthalatı"), use_container_width=True)
        st.dataframe(tr_df, use_container_width=True)
        tr_chart = tr_df.dropna(subset=["Türkiye İhracatı (USD)"])
        if not tr_chart.empty:
            st.plotly_chart(px.line(tr_chart, x="Yıl", y="Türkiye İhracatı (USD)", markers=True, title="Türkiye İhracatı"), use_container_width=True)
        if st.session_state.get("re
