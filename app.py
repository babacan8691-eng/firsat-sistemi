import streamlit as st
import pandas as pd
import numpy as np
import plotly.graph_objects as go
import plotly.express as px
import time

# ==========================================
# 1. SİSTEM VE GİRİŞ AYARLARI
# ==========================================
st.set_page_config(layout="wide", page_title="Profesyonel Analiz & Karar Sistemi", page_icon="🛡️")

# Oturum Durumu (Session State)
if 'logged_in' not in st.session_state:
    st.session_state.logged_in = False

# Giriş Ekranı
if not st.session_state.logged_in:
    st.markdown("<h2 style='text-align: center;'>🔐 Sisteme Giriş</h2>", unsafe_allow_html=True)
    col1, col2, col3 = st.columns([1, 2, 1])
    with col2:
        with st.form("login_form"):
            username = st.text_input("Kullanıcı Adı")
            password = st.text_input("Şifre", type="password")
            submit = st.form_submit_button("Giriş Yap", use_container_width=True)
            
            if submit:
                if username == "Cuma Babacan" and password == "784512":
                    st.session_state.logged_in = True
                    st.rerun()
                else:
                    st.error("Hatalı kullanıcı adı veya şifre!")
    st.stop() # Giriş yapılmadıysa kodu burada durdur.

# ==========================================
# 2. YARDIMCI FONKSİYONLAR (MOCK VERİLER & MANTIK)
# ==========================================
# NOT: API bağlandığında bu fonksiyonların içi gerçek API istekleriyle değiştirilecek.

@st.cache_data(ttl=10)
def check_islamic_compliance(symbol):
    """Sektörel bazda İslami (Helal) uygunluk kontrolü."""
    # Yasaklı sektörler (Faiz, Alkol, Tütün, Kumar, Savunma/Silah, Domuz vb.)
    haram_symbols = ["GARAN.IS", "AKBNK.IS", "ISCTR.IS", "TAP", "MO", "LVS", "MGM", "BUD", "ASELS.IS"] 
    # Not: ASELS savunma sanayi olduğu için bazı görüşlere göre tartışmalıdır, örnek olarak eklenmiştir.
    
    if symbol.upper() in haram_symbols:
        return False, "Sektör: Faiz/Tütün/Savunma (İslami açıdan uygun değil)"
    return True, "Sektör: Helal (Faiz, Kumar, Alkol vb. içermiyor)"

@st.cache_data(ttl=5)
def get_market_data(symbol):
    """Tüm piyasa verilerini simüle eder."""
    np.random.seed(len(symbol)) # Sembole göre stabil rastgelelik
    base_price = 320.0 if ".IS" in symbol else 150.0
    
    # 1. Fiyat & Emir Defteri (Spoofing Filtreli)
    bids, asks = [], []
    for i in range(1, 11):
        bids.append({"price": base_price - i*0.05, "volume": np.random.randint(1000, 50000), "is_spoof": np.random.rand() > 0.8})
        asks.append({"price": base_price + i*0.05, "volume": np.random.randint(1000, 50000), "is_spoof": np.random.rand() > 0.8})
    
    # 2. VPIN (Toksik Akış)
    vpin_series = np.clip(np.random.normal(0.4, 0.15, 50), 0, 1)
    
    # 3. Karanlık Havuz & Iceberg
    dark_pools = pd.DataFrame({
        "Fiyat": np.random.normal(base_price, 1.5, 20),
        "Hacim": np.random.randint(50000, 2000000, 20),
        "Iceberg_Tahmini": np.random.randint(0, 500000, 20)
    })
    dark_pools['Fiyat_Kume'] = (dark_pools['Fiyat'] * 2).round() / 2
    
    # 4. Türev & Opsiyon Verileri
    options_flow = "Alım Sweep (Call)" if np.random.rand() > 0.5 else "Satım Sweep (Put)"
    open_interest_change = np.random.randint(-15, 25)
    
    # 5. Çoklu Zaman Dilimi (MTF) ve Piyasa Rejimi
    mtf_alignment = np.random.rand() > 0.3 # %70 ihtimalle uyumlu
    market_regime = np.random.choice(["Trend (Yukarı)", "Trend (Aşağı)", "Yatay", "Yüksek Volatilite"])
    
    # 6. OBHI (BIST Emir Defteri Sağlık Endeksi)
    obhi_score = np.random.randint(40, 95) # 100 üzerinden
    
    return base_price, bids, asks, vpin_series, dark_pools, options_flow, open_interest_change, mtf_alignment, market_regime, obhi_score

# ==========================================
# 3. ANA PANEL
# ==========================================
st.title("🛡️ A'dan Z'ye Profesyonel Analiz ve Karar Destek Sistemi")
st.markdown(f"**Hoş geldin, {st.session_state.get('username', 'Cuma Babacan')}** | *Sistem Durumu: API Bağlantısı Bekleniyor (Simülasyon Modu)*")

# Sidebar
st.sidebar.header("⚙️ Kontrol Paneli")
market = st.sidebar.selectbox("Piyasa", ["BIST", "NASDAQ"])
symbol = st.sidebar.text_input("Hisse Sembolü", value="THYAO.IS" if market == "BIST" else "AAPL")
st.sidebar.divider()
st.sidebar.info("💡 **İslami Filtre Aktif:** Sistem, seçilen hissenin helal olup olmadığını otomatik denetler.")
st.sidebar.text_input("API Anahtarı (Gelecekte)", type="password", disabled=True, placeholder="API bağlanana kadar simülasyon çalışır.")

# Verileri Çek
price, bids, asks, vpin, dark_pools, opt_flow, oi_change, mtf_align, regime, obhi = get_market_data(symbol)
is_halal, halal_reason = check_islamic_compliance(symbol)

# ==========================================
# 4. KARAR MEKANİZMASI (YEŞİL IŞIK / KIRMIZI IŞIK)
# ==========================================
# Puanlama Sistemi (Toplam 6 Kriter)
score = 0
reasons = []

# Kriter 1: Helal Uygunluk
if is_halal: score += 1
else: reasons.append("❌ İslami açıdan uygun değil.")

# Kriter 2: VPIN (Toksik Akış) - 0.70 altı normal
if vpin[-1] < 0.70: score += 1
else: reasons.append("⚠️ Yüksek Toksik Akış (VPIN), manipülasyon riski.")

# Kriter 3: MTF (Çoklu Zaman Dilimi) Uyumu
if mtf_align: score += 1
else: reasons.append("⚠️ Zaman dilimleri arasında uyumsuzluk var.")

# Kriter 4: Emir Defteri (Spoofing kontrolü - Gerçek alışlar satışlardan fazlaysa)
real_bid_vol = sum([b['volume'] for b in bids if not b['is_spoof']])
real_ask_vol = sum([a['volume'] for a in asks if not a['is_spoof']])
if real_bid_vol > real_ask_vol: score += 1
else: reasons.append("⚠️ Satış baskısı (Gerçek Satış > Gerçek Alış).")

# Kriter 5: Piyasa Rejimi (Yatay veya Trend Yukarı olmalı)
if regime in ["Trend (Yukarı)", "Yatay"]: score += 1
else: reasons.append("⚠️ Piyasa rejimi tırmanış (Short) veya Volatilite yönünde.")

# Kriter 6: OBHI (Sadece BIST için, >60 olmalı)
if "BIST" in market:
    if obhi > 60: score += 1
    else: reasons.append("⚠️ Emir Defteri Sağlık Endeksi (OBHI) düşük.")
else:
    score += 1 # Nasdaq için bu kriteri es geç

# YEŞİL IŞIK MANTIĞI
st.divider()
col_light, col_info = st.columns([1, 3])

with col_light:
    if score >= 5 and is_halal:
        st.markdown("<h1 style='text-align: center; color: #00FF00; font-size: 80px;'>🟢</h1>", unsafe_allow_html=True)
        st.success("YEŞİL IŞIK: YATIRIM İÇİN UYGUN")
    else:
        st.markdown("<h1 style='text-align: center; color: #FF0000; font-size: 80px;'>🔴</h1>", unsafe_allow_html=True)
        st.error("KIRMIZI IŞIK: YATIRIM İÇİN UYGUN DEĞİL")

with col_info:
    st.subheader(f"📊 {symbol} Karar Analizi (Skor: {score}/6)")
    if is_halal:
        st.markdown(f"✅ **İslami Filtre:** {halal_reason}")
    else:
        st.markdown(f"❌ **İslami Filtre:** {halal_reason}")
        
    if reasons:
        st.write("**Engelleyici Nedenler:**")
        for r in reasons:
            st.write(r)
    else:
        st.write("✅ Tüm sistemler olumlu sinyal veriyor.")

# ==========================================
# 5. DETAYLI ANALİZ SEKMELERİ (TABS)
# ==========================================
st.divider()
tab1, tab2, tab3, tab4 = st.tabs(["📈 Mikro Yapı & Emir Defteri", "🌑 Karanlık Havuz & Türevler", "⏱️ MTF & Makro", "🕌 İslami Uygunluk"])

# TAB 1: EMİR DEFTERİ VE VPIN
with tab1:
    col1, col2 = st.columns(2)
    with col1:
        st.subheader("Emir Defteri (L2/L3 & Spoofing)")
        fig = go.Figure()
        # Gerçek Emirler
        fig.add_trace(go.Bar(y=[b['price'] for b in bids if not b['is_spoof']], x=[b['volume'] for b in bids if not b['is_spoof']], orientation='h', name='Gerçek Alış', marker_color='green'))
        fig.add_trace(go.Bar(y=[a['price'] for a in asks if not a['is_spoof']], x=[a['volume'] for a in asks if not a['is_spoof']], orientation='h', name='Gerçek Satış', marker_color='red'))
        # Sahte Emirler (Spoofing)
        fig.add_trace(go.Bar(y=[b['price'] for b in bids if b['is_spoof']], x=[b['volume'] for b in bids if b['is_spoof']], orientation='h', name='Sahte Alış (Spoof)', marker_color='rgba(0,255,0,0.2)'))
        fig.add_trace(go.Bar(y=[a['price'] for a in asks if a['is_spoof']], x=[a['volume'] for a in asks if a['is_spoof']], orientation='h', name='Sahte Satış (Spoof)', marker_color='rgba(255,0,0,0.2)'))
        fig.update_layout(barmode='overlay', height=300, margin=dict(l=0, r=0, t=0, b=0))
        st.plotly_chart(fig, use_container_width=True)
        
    with col2:
        st.subheader("Order Flow Toksisitesi (VPIN)")
        st.caption("Kırmızı çizgiyi geçerse piyasada tuzak riski yüksektir.")
        fig_v = go.Figure()
        fig_v.add_trace(go.Scatter(y=vpin, mode='lines', name='VPIN', line=dict(color='cyan')))
        fig_v.add_hline(y=0.70, line_dash="dash", line_color="red")
        fig_v.update_layout(height=300, margin=dict(l=0, r=0, t=0, b=0), yaxis_range=[0,1])
        st.plotly_chart(fig_v, use_container_width=True)

# TAB 2: KARANLIK HAVUZ VE TÜREVLER
with tab2:
    col1, col2 = st.columns(2)
    with col1:
        st.subheader("Karanlık Havuz & Iceberg Kümeleri")
        fig_dark = px.scatter(dark_pools, x="Fiyat", y="Hacim", size="Iceberg_Tahmini", color="Fiyat_Kume", 
                              title="Balon Boyutu = Tahmini Iceberg Emirleri", color_continuous_scale='Viridis')
        fig_dark.update_layout(height=350)
        st.plotly_chart(fig_dark, use_container_width=True)
    with col2:
        st.subheader("Opsiyon Akışı & Açık Pozisyon (OI)")
        st.metric("Kurumsal Opsiyon Yönü", opt_flow, delta="Büyük Hacim Tespit Edildi" if "Sweep" in opt_flow else "Normal Akış")
        st.metric("Açık Pozisyon (OI) Değişimi", f"%{oi_change}", delta_color="normal" if oi_change > 0 else "inverse")
        st.info("Kurumsal para genellikle opsiyon piyasasında pozisyon alır ve spot piyasayı (hisse fiyatını) kendine çeker.")

# TAB 3: MTF VE MAKRO
with tab3:
    col1, col2 = st.columns(2)
    with col1:
        st.subheader("Çoklu Zaman Dilimi (MTF) Uyumu")
        if mtf_align:
            st.success("✅ 15dk, 1S ve 4S grafikler aynı yönü gösteriyor (Uyumlu).")
        else:
            st.error("❌ Zaman dilimleri çelişiyor. Kısa vadeli sinyaller güvenilmez.")
            
        st.subheader("Piyasa Rejimi (Regime)")
        st.info(f"Şu anki Rejim: **{regime}**")
        st.write("Strateji bu rejime göre uyarlanmalıdır.")
        
    with col2:
        st.subheader("BIST Emir Defteri Sağlık Endeksi (OBHI)")
        if "BIST" in market:
            st.progress(obhi / 100.0)
            st.write(f"Endeks Skoru: **{obhi}/100**")
            if obhi < 50:
                st.warning("Emir defteri sığ ve kırılgan. Büyük emirler fiyatı kolayca manipüle edebilir.")
            else:
                st.success("Emir defteri sağlıklı ve likit.")
        else:
            st.info("OBHI sadece BIST (Borsa İstanbul) için hesaplanmaktadır.")
            
        st.subheader("COT Raporu (Haftalık Kurumsal Pozisyon)")
        st.write("CFTC verilerine göre büyük fonlar bu hafta **Net Long** (Alıcı) pozisyonda.")

# TAB 4: İSLAMİ FİLTRE DETAYI
with tab4:
    st.subheader("🕌 İslami Finans (Helal) Uygunluk Raporu")
    st.write(f"**Hisse:** {symbol}")
    st.write(f"**Durum:** {'HELAL ✅' if is_halal else 'HARAM ❌'}")
    st.write(f"**Açıklama:** {halal_reason}")
    
    st.markdown("""
    **Sistemin Taradığı İslami Kriterler:**
    *   **Faiz (Riba):** Bankacılık, sigorta, leasing şirketleri elenir.
    *   **Alkol, Tütün, Kumar (Maysir):** Üretim ve satış yapan şirketler elenir.
    *   **Savunma Sanayi:** Silah üretimi (bazı fıkhi görüşlere göre tartışmalı olduğu için sistem riskli kabul eder).
    *   **Domuz eti:** Gıda sektöründe domuz ürünleri olanlar elenir.
    *   **Faiz Geliri Oranı:** Şirketin toplam gelirinin %5'inden fazlası faizden geliyorsa elenir.
    
    *Not: Bu filtre, genel kabul görmüş İslami finans endekslerine (Katılım Endeksi vb.) göre simüle edilmiştir. Gerçek API bağlandığında, KAP ve uluslararası helal veri sağlayıcılarından (ör. IdealRatings) çekilecektir.*
    """)
