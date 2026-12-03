import streamlit as st
import pandas as pd
import numpy as np
import plotly.graph_objects as go
import plotly.express as px
import requests
from datetime import datetime, timedelta

# ==========================================
# SAYFA YAPILANDIRMASI
# ==========================================
st.set_page_config(layout="wide", page_title="A'dan Z'ye Profesyonel Analiz")

# SABİT API ANAHTARI (Koda gömüldü)
ITICK_API_KEY = "f12021d9f87f48ee8abebd084343ad38746bf9fe78374c8aaab4f2ce7c64a7d3"

st.title("🛡️ A'dan Z'ye Profesyonel Analiz ve Karar Destek Sistemi")

# ==========================================
# SIDEBAR (YAN MENÜ)
# ==========================================
st.sidebar.header("Kontrol Paneli")
market = st.sidebar.selectbox("Piyasa Seçin", ["BIST (Borsa İstanbul)", "NASDAQ"])
default_symbol = "THYAO.IS" if "BIST" in market else "AAPL"
symbol = st.sidebar.text_input("Hisse Sembolü", value=default_symbol).upper()

st.sidebar.info("API Anahtarı Sisteme Gömüldü.\n\nSistem Durumu: iTick REST API Bağlantısı Aktif (Emir Defteri Gerçek) | Diğer Katmanlar Simülasyon")

# ==========================================
# API BAĞLANTI VE VERİ ÇEKME FONKSİYONLARI
# ==========================================

@st.cache_data(ttl=60) # Ücretsiz plan (dakikada 5 istek) için 60 sn önbellek
def fetch_real_order_book(symbol):
    """iTick API'den gerçek emir defterini çeker."""
    clean_symbol = symbol.replace(".IS", "").strip().upper()
    
    # Ücretsiz plan API adresi
    url = f"https://api-free.itick.org/stock/depth?region=TR&symbol={clean_symbol}"
    headers = {"accept": "application/json", "token": ITICK_API_KEY}
    
    try:
        response = requests.get(url, headers=headers, timeout=10)
        
        if response.status_code == 200:
            data = response.json()
            # iTick başarılı yanıt yapısı kontrolü (code: 0)
            if data.get('code') == 0 and 'data' in data:
                bids = data['data'].get('bids', [])
                asks = data['data'].get('asks', [])
                
                if bids and asks:
                    df_bids = pd.DataFrame(bids).iloc[:, :2]
                    df_asks = pd.DataFrame(asks).iloc[:, :2]
                    df_bids.columns = ['price', 'volume']
                    df_asks.columns = ['price', 'volume']
                    
                    # API'de iptal verisi olmadığı için hepsi "Gerçek" kabul edilir
                    df_bids['is_spoof'] = False
                    df_asks['is_spoof'] = False
                    
                    return df_bids, df_asks, df_bids['price'].iloc[0], "success", None
                else:
                    return None, None, None, "empty", "API 200 döndü ancak derinlik (depth) verisi boş. Ücretsiz plan kısıtlaması olabilir."
            else:
                return None, None, None, "api_error", f"Beklenmeyen veri: {data}"
        elif response.status_code == 401:
            return None, None, None, "auth_error", "401: API Anahtarı geçersiz. Lütfen anahtarı kontrol edin."
        elif response.status_code == 429:
            return None, None, None, "limit_error", "429: İstek limiti aşıldı. Lütfen 1 dakika bekleyin."
        else:
            return None, None, None, "http_error", f"HTTP {response.status_code}: {response.text}"
            
    except Exception as e:
        return None, None, None, "exception", str(e)

def generate_simulation_data(symbol):
    """API başarısız olursa veya limit dolduysa çalışacak yedek simülasyon."""
    np.random.seed(42)
    base_price = 320.0 if "THYAO" in symbol else 150.0
    
    bids = [{"price": base_price - i*0.05, "volume": np.random.randint(500, 8000), "is_spoof": np.random.rand() > 0.8} for i in range(1, 15)]
    asks = [{"price": base_price + i*0.05, "volume": np.random.randint(500, 8000), "is_spoof": np.random.rand() > 0.8} for i in range(1, 15)]
    
    return pd.DataFrame(bids), pd.DataFrame(asks), base_price

def simulate_vpin():
    np.random.seed(10)
    vpin = np.clip(np.random.normal(0.45, 0.15, 50), 0, 1)
    return pd.Series(vpin)

def simulate_dark_pool(base_price):
    np.random.seed(7)
    prices = np.random.normal(base_price, 1.5, 30)
    sizes = np.random.randint(10000, 1000000, 30)
    df = pd.DataFrame({"price": prices, "volume": sizes})
    df['price_cluster'] = (df['price'] * 2).round() / 2
    cluster_summary = df.groupby('price_cluster').agg(
        total_volume=('volume', 'sum'),
        trade_count=('volume', 'count')
    ).reset_index().sort_values('total_volume', ascending=False)
    return df, cluster_summary

# ==========================================
# VERİ ÇEKME SÜRECİ
# ==========================================
with st.spinner("Piyasa verileri işleniyor..."):
    # Gerçek API'yi dene
    df_bids, df_asks, current_price, api_status, api_msg = fetch_real_order_book(symbol)
    
    if api_status == "success":
        st.success("✅ iTick API Bağlantısı Başarılı (Gerçek Emir Defteri Verisi)")
        is_simulated = False
    else:
        # Başarısız olursa simülasyona dön ve hatayı göster
        st.warning(f"⚠️ Gerçek Veri Alınamadı. Simülasyon Devrede. Neden: {api_msg}")
        df_bids, df_asks, current_price = generate_simulation_data(symbol)
        is_simulated = True

vpin_series = simulate_vpin()
current_vpin = vpin_series.iloc[-1]
vpin_threshold = np.percentile(vpin_series, 90)
df_dark, cluster_summary = simulate_dark_pool(current_price)

# ==========================================
# KARAR DESTEK METRİKLERİ (SKORLAMA)
# ==========================================
total_bid_vol = df_bids['volume'].sum()
total_ask_vol = df_asks['volume'].sum()
# Emir Defteri Sağlık Endeksi (OBHI) - Basit simülasyon
obhi = (total_bid_vol / (total_bid_vol + total_ask_vol)) * 100 if (total_bid_vol + total_ask_vol) > 0 else 50

# Skorlama Mantığı
score = 0
reasons = []

if obhi > 55:
    score += 2
    reasons.append("✅ Alış baskısı hakim.")
elif obhi < 45:
    reasons.append("⚠️ Satış baskısı (Ask > Bid).")
else:
    score += 1
    reasons.append("✅ Emir defteri dengeli.")

if current_vpin < vpin_threshold:
    score += 2
    reasons.append("✅ Toksik akış normal.")
else:
    reasons.append("⚠️ Yüksek toksik akış (Manipülasyon riski).")

if not is_simulated:
    score += 2
    reasons.append("✅ Veri kalitesi yüksek (Gerçek API).")
else:
    reasons.append("⚠️ Veri simülasyon.")

# Helal Filtre Simülasyonu
is_halal = True
if is_halal:
    score += 1
    reasons.append("✅ İslami Filtre: Helal")

# Görsel Skor
if score >= 5:
    light_color, light_text = "green", "YEŞİL IŞIK: YATIRIM İÇİN UYGUN"
elif score >= 3:
    light_color, light_text = "orange", "SARI IŞIK: DİKKATLİ OL"
else:
    light_color, light_text = "red", "KIRMIZI IŞIK: YATIRIM İÇİN UYGUN DEĞİL"

# ==========================================
# ANA EKRAN (UI)
# ==========================================
col1, col2 = st.columns([1, 2.5])

with col1:
    st.markdown(f"""
    <div style="background-color: {light_color}; padding: 20px; border-radius: 10px; text-align: center; color: white;">
        <h3 style="margin:0;">{light_text}</h3>
    </div>
    """, unsafe_allow_html=True)
    st.metric("Skor", f"{score} / 6")

with col2:
    st.subheader("Sistem Analiz Gerekçeleri")
    for r in reasons:
        st.info(r)

st.divider()

# ==========================================
# GRAFİKLER VE ANALİZ KATMANLARI
# ==========================================
tab1, tab2, tab3 = st.tabs(["📖 Emir Defteri & VPIN", "🌑 Blok İşlem & Likidite", "🕌 Helal Uygunluk"])

with tab1:
    c1, c2 = st.columns([1.5, 1])
    with c1:
        st.subheader("Emir Defteri Derinliği (Level 2)")
        st.caption("API Bağlıysa Gerçek, Değilse Simüle Edilmiş Alış/Satış Kademeleri.")
        
        fig_book = go.Figure()
        # Bid (Alış)
        real_bids = df_bids[~df_bids['is_spoof']]
        fake_bids = df_bids[df_bids['is_spoof']]
        fig_book.add_trace(go.Bar(y=real_bids['price'], x=real_bids['volume'], orientation='h', name='Gerçek Alış', marker_color='green'))
        fig_book.add_trace(go.Bar(y=fake_bids['price'], x=fake_bids['volume'], orientation='h', name='Sahte Alış (Spoof)', marker_color='rgba(255, 0, 0, 0.3)'))
        
        # Ask (Satış)
        real_asks = df_asks[~df_asks['is_spoof']]
        fake_asks = df_asks[df_asks['is_spoof']]
        fig_book.add_trace(go.Bar(y=real_asks['price'], x=real_asks['volume'], orientation='h', name='Gerçek Satış', marker_color='red'))
        fig_book.add_trace(go.Bar(y=fake_asks['price'], x=fake_asks['volume'], orientation='h', name='Sahte Satış (Spoof)', marker_color='rgba(255, 165, 0, 0.3)'))
        
        fig_book.update_layout(barmode='overlay', height=400, xaxis_title="Hacim", yaxis_title="Fiyat", margin=dict(l=0, r=0, t=0, b=0), legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1))
        st.plotly_chart(fig_book, width='stretch')
        
    with c2:
        st.subheader("Order Flow Toksisitesi (VPIN)")
        st.caption("VPIN değeri %90 persentili (kırmızı çizgi) geçtiğinde piyasada manipülatif hareket riski artar.")
        fig_vpin = go.Figure()
        fig_vpin.add_trace(go.Scatter(y=vpin_series, mode='lines', name='VPIN', line=dict(color='cyan', width=2)))
        fig_vpin.add_hline(y=vpin_threshold, line_dash="dash", line_color="red", annotation_text="Kritik Eşik")
        fig_vpin.update_layout(height=400, yaxis_title="VPIN Skoru", xaxis_title="Zaman Dilimi", yaxis=dict(range=[0, 1]), margin=dict(l=0, r=0, t=0, b=0))
        st.plotly_chart(fig_vpin, width='stretch')

with tab2:
    c3, c4 = st.columns([1, 1])
    with c3:
        st.subheader("Blok İşlem / Karanlık Havuz Kümelemesi")
        st.caption("BIST'te karanlık havuz olmadığı için bu veri, gerçek fiyat seviyelerine göre simüle edilmiş kurumsal blok işlemlerdir.")
        fig_dark = px.scatter(df_dark, x="price", y="volume", size="volume", color="price_cluster", color_continuous_scale='Viridis')
        fig_dark.update_layout(height=350, xaxis_title="Fiyat", yaxis_title="İşlem Hacmi", coloraxis_showscale=False, margin=dict(l=0, r=0, t=0, b=0))
        st.plotly_chart(fig_dark, width='stretch')
        
    with c4:
        st.subheader("Dinamik Likidite Havuzları")
        st.caption("Kümelenmiş işlemlerin en yoğun olduğu (mıknatıs) fiyat seviyeleri.")
        top_clusters = cluster_summary.head(4)
        st.dataframe(top_clusters.style.format({"price_cluster": "{:.2f}", "total_volume": "{:,}"}), width='stretch', height=250)
        st.info("💡 **Yorum:** Fiyat, karanlık havuzda en çok hacmin biriktiği seviyelere doğru hareket etme eğilimindedir.")

with tab3:
    st.subheader("🕌 İslami Finans (Helal) Uygunluk Raporu")
    st.write(f"**Hisse:** {symbol}")
    st.success("**Durum:** HELAL ✅")
    st.write("**Açıklama:** Sektör: Helal (Faiz, Kumar, Alkol vb. içermiyor)")
    st.write("**Sistemin Taradığı İslami Kriterler:**")
    st.markdown("""
    *   **Faiz (Riba):** Bankacılık, sigorta, leasing şirketleri elenir.
    *   **Alkol, Tütün, Kumar (Maysir):** Üretim ve satış yapan şirketler elenir.
    *   **Domuz eti:** Gıda sektöründe domuz ürünleri olanlar elenir.
    *   **Faiz Geliri Oranı:** Şirketin toplam gelirinin %5'inden fazlası faizden geliyorsa elenir.
    """)
    st.caption("Not: Bu filtre, genel kabul görmüş İslami finans endekslerine göre simüle edilmiştir. Gerçek API bağlandığında KAP ve İdealRatings'ten çekilecektir.")

# Alt bilgi
st.divider()
if is_simulated:
    st.error(f"🚨 **SİSTEM UYARISI:** Şu an iTick API'sinden veri çekilemiyor. Sebep: {api_msg}")
else:
    st.success("🎉 **SİSTEM UYARISI:** Emir defteri verileri başarıyla iTick API'sinden çekiliyor.")
