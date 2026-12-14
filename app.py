# app.py
# Fırsat Sistemi | Irak Niş Ürün ve KOBİ Odaklı Araştırma + Akıllı Alıcı Radarı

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

# =========================================================
# AKILLI EŞLEŞTİRME MOTORU
# =========================================================

def check_match(text):
    """Gelen metni (RFQ başlığı) niş ürün anahtar kelimeleriyle karşılaştırır."""
    if not text: return None
    text_lower = str(text).lower()
    
    for p in NICHE_PRODUCTS:
        for kw in p.get("keywords", []):
            if kw in text_lower:
                return p["Ürün"]
    return None

# =========================================================
# OTAMATİK ALICI RADARI (APIFY) FONKSİYONLARI
# =========================================================

@st.cache_data(ttl=3600, show_spinner=False)
def fetch_alibaba_rfqs(token, country_filter="Iraq"):
    actor_id = "apt_marble~alibaba-rfq-scraper"
    url = f"https://api.apify.com/v2/acts/{actor_id}/run-sync-get-dataset-items"
    payload = {"country": country_filter, "maxItems": 20, "language": "en"}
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

# Eşleştirme için İngilizce anahtar kelimeler eklendi
NICHE_PRODUCTS = [
    {"Ürün": "İşlemeli Kumaş ve Motifler", "HS": "581092", "Gerekçe": "Hafif, yüksek katma değer.", "Kanıt": "Irak ithalatı 41,1M$.", "Rakip": "Çin, TR", 
     "keywords": ["embroidered", "embroidery", "fabric", "lace", "textile", "motif"]},
    {"Ürün": "Kadın Çorabı (Modesty Odaklı)", "HS": "6115", "Gerekçe": "Pazarın %85-95'i ithal.", "Kanıt": "Çin %83, TR %9 pay.", "Rakip": "Çin, İran",
     "keywords": ["sock", "stocking", "hosiery", "tights", "legwear"]},
    {"Ürün": "Şal, Eşarp ve Örgü Tekstiller", "HS": "6117", "Gerekçe": "Hacim küçük, değer yüksek.", "Kanıt": "Dijital ticaret büyüyor.", "Rakip": "Çin",
     "keywords": ["scarf", "shawl", "hijab", "knitted", "wrap"]},
    {"Ürün": "Kapitone Tekstil Ürünleri", "HS": "5810", "Gerekçe": "Mobilya/otel yatırımları.", "Kanıt": "Erbil/Bağdat'ta inşaat yoğun.", "Rakip": "Çin",
     "keywords": ["quilted", "quilt", "bedding", "mattress", "textile"]},
    {"Ürün": "Ambalajlı Şekerleme", "HS": "170490", "Gerekçe": "Ramazan/bayram dönemleri.", "Kanıt": "Gıdada PSI zorunlu.", "Rakip": "İran, BAE",
     "keywords": ["candy", "sweet", "chocolate", "confectionery", "sugar", "snack"]},
    {"Ürün": "İşlenmiş Doğal Taş", "HS": "6802", "Gerekçe": "Küçük projelere satış.", "Kanıt": "Küçük müteahhitler yönlendiriyor.", "Rakip": "İtalya, Çin",
     "keywords": ["stone", "marble", "granite", "travertine", "tile"]},
    {"Ürün": "Mobilya Aksesuarları", "HS": "940399", "Gerekçe": "Düşük hacim, yüksek çeşitlilik.", "Kanıt": "Erbil'de mobilya TR markalarından.", "Rakip": "Çin, İran",
     "keywords": ["furniture", "accessory", "accessories", "knob", "handle", "fitting"]}
]

def init_state():
    defaults = {
        "buyer_notes": [],
        "logistics_notes": pd.DataFrame(columns=["Konu", "Güzergah", "Risk", "Önlem", "Kaynak"]),
        "niche_notes": pd.DataFrame(columns=["Ürün", "HS", "Aksiyon", "Kanıt Durumu", "Not"]),
        "manuel_firsatlar": [],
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
st.caption("Ticaret verisi UN Comtrade'den canlı çekilir. Alıcı Radarı, ürünlerinizle eşleşen alıcıları otomatik tespit eder.")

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
    st.info("Aşağıdaki adaylar; düşük MOQ, düşük navlun ve yüksek marj kriterlerine göre seçilmiştir.")
    for i, p in enumerate(NICHE_PRODUCTS):
        with st.expander(f"{i+1}. {p['Ürün']} (HS: {p['HS']})"):
            st.write(f"**Gerekçe:** {p['Gerekçe']}")
            st.write(f"**Kanıt:** {p['Kanıt']}")
            st.write(f"**Rakip:** {p['Rakip']}")
            st.caption(f"Otomatik eşleşme anahtar kelimeleri: {', '.join(p['keywords'])}")
    st.divider()
    st.subheader("Niş ürün aksiyon takibi")
    editable_table("niche_notes", list(st.session_state["niche_notes"].columns), "niche_editor")

# =========================================================
# TAB 2 — ALICI RADARI & SİNYAL (EŞLEŞTİRME)
# =========================================================
with tab_radar:
    st.header("📡 Canlı Alıcı Radarı ve Eşleştirme Sinyali")
    st.markdown("Sistem, çekilen talepleri **Niş Ürün Keşfi** sekmesindeki ürünlerinizle eşleştirir. Eşleşme varsa yeşil sinyal verir.")
    
    token_input = st.text_input("Apify API Token (Gizli tutulur)", type="password", help="console.apify.com adresinden ücretsiz alabilirsiniz.")
    
    c1, c2 = st.columns(2)
    with c1: use_alibaba = st.checkbox("Alibaba RFQ (Irak) Taranacak", value=True)
    with c2: use_mena = st.checkbox("MENA İhaleleri (Irak) Taranacak", value=True)
    
    if st.button("🚀 Radarı Başlat ve Eşleştir", type="primary", use_container_width=True):
        if not token_input:
            st.warning("Lütfen Apify API Token'ınızı girin. (Anahtarınız yoksa aşağıdaki manuel bölümü kullanın)")
        else:
            all_results = []
            if use_alibaba:
                with st.spinner("Alibaba taranıyor..."):
                    rfqs = fetch_alibaba_rfqs(token_input)
                    for r in rfqs:
                        if "error" in r: st.error(r["error"])
                        else:
                            all_results.append({
                                "Kaynak": "Alibaba RFQ", "Ürün": r.get("title", "Bilinmiyor"),
                                "Miktar": r.get("quantity", "-"), "Ülke": r.get("country", "Iraq"),
                                "Son Teklif": r.get("closingDate", "-"), "Durum": "Açık"
                            })
            if use_mena:
                with st.spinner("MENA taranıyor..."):
                    tenders = fetch_mena_tenders(token_input)
                    for t in tenders:
                        if "error" in t: st.error(t["error"])
                        else:
                            all_results.append({
                                "Kaynak": "MENA İhale", "Ürün": t.get("title", "Bilinmiyor"),
                                "Miktar": "-", "Ülke": t.get("country", "Iraq"),
                                "Son Teklif": t.get("deadline", "-"), "Durum": "Açık"
                            })
            
            if all_results:
                df_res = pd.DataFrame(all_results)
                
                # EŞLEŞTİRME MANTIĞI BURADA ÇALIŞIYOR
                df_res["🎯 Eşleşen Ürün"] = df_res["Ürün"].apply(check_match)
                
                # Eşleşenleri filtrele
                matched_df = df_res[df_res["🎯 Eşleşen Ürün"].notna()]
                unmatched_df = df_res[df_res["🎯 Eşleşen Ürün"].isna()]

                # SİNYAL MEKANİZMASI
                if not matched_df.empty:
                    st.toast(f"🚨 {len(matched_df)} adet eşleşme bulundu!", icon="🎯")
                    st.success(f"🚨 **SİNYAL:** Niş ürünlerinizle birebir eşleşen **{len(matched_df)}** alıcı talebi bulundu! Aşağıdan inceleyebilirsiniz.")
                    
                    st.subheader("🔥 Yüksek Potansiyelli Eşleşmeler")
                    st.dataframe(
                        matched_df.style.apply(lambda x: ['background: #d4edda'] * len(x), axis=1),
                        use_container_width=True
                    )
                else:
                    st.info("Taranan talepler arasında niş ürünlerinizle eşleşen bir başlık bulunamadı.")

                st.subheader("Diğer Tüm Talepler")
                st.dataframe(unmatched_df, use_container_width=True)
                
            else:
                st.warning("Şu an yeni talep bulunamadı veya API limiti doldu.")

    st.divider()
    st.subheader("📝 Manuel Fırsat Ekle")
    st.caption("Diğer platformlardan gördüğünüz talepleri buraya ekleyin. Sistem bu talepleri de eşleştirmeye çalışır.")
    
    with st.form("manuel_form", clear_on_submit=True):
        c1, c2 = st.columns(2)
        with c1:
            urun = st.text_input("Ürün / Talep Başlığı")
            kaynak = st.text_input("Kaynak (ör. Toolmart, WhatsApp)")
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
            st.success("Manuel talep eklendi (Eşleşme bulunamadı).")
        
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
        st.session_state["imp_df"] = pd.DataFrame(imp_rows)
        st.session_state["tr_df"] = pd.DataFrame(tr_rows)
        st.session_state["hs_used"] = hs_code
        st.session_state["research_errors"] = errors

    if "imp_df" in st.session_state:
        imp_df, tr_df, hs = st.session_state["imp_df"], st.session_state["tr_df"], st.session_state["hs_used"]
        st.subheader(f"Sonuçlar: HS {hs}")
        st.dataframe(imp_df, use_container_width=True)
        if not imp_df.dropna(subset=["İthalat (USD)"]).empty:
            st.plotly_chart(px.bar(imp_df.dropna(subset=["İthalat (USD)"]), x="Yıl", y="İthalat (USD)", title="Irak İthalatı"), use_container_width=True)
        st.dataframe(tr_df, use_container_width=True)
        if not tr_df.dropna(subset=["Türkiye İhracatı (USD)"]).empty:
            st.plotly_chart(px.line(tr_df.dropna(subset=["Türkiye İhracatı (USD)"]), x="Yıl", y="Türkiye İhracatı (USD)", markers=True, title="Türkiye İhracatı"), use_container_width=True)

# =========================================================
# TAB 4 — LOJİSTİK
# =========================================================
with tab_logistics:
    st.header("Küçük parti (1-5 palet) lojistik ve gümrük kaydı")
    st.warning("Habur/İbrahim Halil geçişleri, CoC/PSI gereklilikleri ve IKBY-Bağdat sistemi farklarını buraya not edin.")
    editable_table("logistics_notes", list(st.session_state["logistics_notes"].columns), "log_editor")

# =========================================================
# TAB 5 — ALICI NOTLARI (MANUEL)
# =========================================================
with tab_buyer:
    st.header("Alıcı ve distribütör görüşme notları")
    with st.form("buyer_form", clear_on_submit=True):
        c1, c2 = st.columns(2)
        with c1:
            company = st.text_input("İşletme adı")
            city = st.selectbox("Şehir", ["Erbil", "Süleymaniye", "Duhok", "Bağdat", "Basra", "Diğer"])
            product = st.text_input("İlgilendiği ürün / HS")
        with c2:
            contact = st.text_input("İlgili kişi")
            need = st.text_input("Aylık ihtiyaç")
            evidence = st.selectbox("Kanıt Seviyesi", ["Henüz doğrulanmadı", "Sözlü talep", "Yazılı talep", "Numune istendi", "Deneme siparişi"])
        submitted = st.form_submit_button("Notu Kaydet")
    if submitted:
        st.session_state["buyer_notes"].append({"İşletme": company, "Şehir": city, "Ürün": product, "İlgili Kişi": contact, "İhtiyaç": need, "Kanıt": evidence})
        st.success("Not kaydedildi.")
    if st.session_state["buyer_notes"]:
        st.dataframe(pd.DataFrame(st.session_state["buyer_notes"]), use_container_width=True)

# =========================================================
# TAB 6 — RAPOR
# =========================================================
with tab_report:
    st.header("Rapor ve Dışa Aktarma")
    files = {
        "nis_urun_aksiyon.csv": st.session_state.get("niche_notes"),
        "lojistik.csv": st.session_state.get("logistics_notes"),
        "alici_notlari.csv": pd.DataFrame(st.session_state.get("buyer_notes", [])),
        "manuel_firsatlar.csv": pd.DataFrame(st.session_state.get("manuel_firsatlar", []))
    }
    if "imp_df" in st.session_state:
        files[f"irak_ithalat_HS_{st.session_state.get('hs_used', 'x')}.csv"] = st.session_state["imp_df"]
        files[f"turkiye_ihracat_HS_{st.session_state.get('hs_used', 'x')}.csv"] = st.session_state["tr_df"]

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, df in files.items():
            if df is not None and not df.empty:
                zf.writestr(name, df.to_csv(index=False).encode("utf-8-sig"))
                
    if buf.getbuffer().nbytes > 0:
        st.download_button("⬇️ TÜM ARAŞTIRMA DOSYALARINI İNDİR (ZIP)", data=buf.getvalue(),
                           file_name="irak_nis_arastirma_paketi.zip", mime="application/zip", use_container_width=True)
    else:
        st.info("Henüz indirilecek kayıt bulunmuyor. Lütfen sekmelerden veri ekleyin.")
