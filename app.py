import streamlit as st
import pandas as pd
import numpy as np
import plotly.graph_objects as go
import plotly.express as px
from datetime import datetime, timedelta

# Sayfa Yapılandırması
st.set_page_config(layout="wide", page_title="Gelişmiş Piyasa Yapısı Analizi")
st.title("🛡️ Gelişmiş Piyasa Yapısı ve Manipülasyon Savunma Sistemi")

# --- SIDEBAR ---
st.sidebar.header("Kontrol Paneli")
market = st.sidebar.selectbox("Piyasa Seçin", ["BIST (Borsa İstanbul)", "NASDAQ"])
default_symbol = "THYAO.IS" if "BIST" in market else "AAPL"
symbol = st.sidebar.text_input("Hisse Sembolü", value=default_symbol)

st.sidebar.subheader("API Entegrasyonu")
api_key = st.sidebar.text_input("API Anahtarı (Gelecekte Eklenecek)", type="password")

# --- GELİŞMİŞ VERİ SİMÜLASYON FONKSİYONLARI ---

@st.cache_data(ttl=5)
def analyze_order_book(symbol, depth=15):
    """Emir defterini oluşturur ve sahte emirleri (spoofing) tespit eder."""
    np.random.seed(42)
    base_price = 320.0 if "BIST" in market else 150.0
    
    bids = []
    asks = []
    
    # Emir defterini doldur
    for i in range(1, depth+1):
        # Rastgele hacim ve iptal oranı (yüksek iptal = sahte emir)
        bid_vol = np.random.randint(100, 10000)
        ask_vol = np.random.randint(100, 10000)
        
        # 0.0 ile 1.0 arası iptal olasılığı. 0.8'den yüksekse spoofing şüphesi.
        bid_cancel_rate = np.random.rand() 
        ask_cancel_rate = np.random.rand()
        
        bids.append({"price": base_price - i*0.05, "volume": bid_vol, "cancel_rate": bid_cancel_rate})
        asks.append({"price": base_price + i*0.05, "volume": ask_vol, "cancel_rate": ask_cancel_rate})
        
    df_bids = pd.DataFrame(bids)
    df_asks = pd.DataFrame(asks)
    
    # Spoofing Tespiti: İptal oranı %75'ten yüksekse veya anlık siliniyorsa sahte kabul et
    df_bids['is_spoof'] = df_bids['cancel_rate'] > 0.75
    df_asks['is_spoof'] = df_asks['cancel_rate'] > 0.75
    
    return df_bids, df_asks, base_price

@st.cache_data(ttl=5)
def calculate_vpin(symbol):
    """Order Flow Toksisitesi (VPIN) simülasyonu."""
    np.random.seed(10)
    # Son 50 periyodun VPIN değerleri (0 ile 1 arası)
    vpin_data = np.random.normal(loc=0.4, scale=0.15, size=50)
    vpin_data = np.clip(vpin_data, 0, 1) # 0-1 arasında tut
    return pd.Series(vpin_data)

@st.cache_data(ttl=5)
def analyze_dark_pools(symbol, num_prints=30):
    """Karanlık havuz işlemlerini simüle eder ve fiyat kümelerine göre gruplar."""
    np.random.seed(7)
    base_price = 320.0 if "BIST" in market else 150.0
    
    # Fiyatları merkeze yakın rastgele dağıt
    prices = np.random.normal(base_price, 1.5, num_prints)
    sizes = np.random.randint(10000, 1000000, num_prints)
    
    df = pd.DataFrame({"price": prices, "volume": sizes})
    
    # Fiyatları 0.5'lik dilimlere yuvarlayarak kümele (Clustering)
    df['price_cluster'] = (df['price'] * 2).round() / 2
    
    # Kümeleri grupla
    cluster_summary = df.groupby('price_cluster').agg(
        total_volume=('volume', 'sum'),
        trade_count=('volume', 'count')
    ).reset_index().sort_values('total_volume', ascending=False)
    
    return df, cluster_summary

# --- ANA EKRAN ---

# 1. ÜST BİLGİ PANELİ (VPIN ve Fiyat)
df_bids, df_asks, current_price = analyze_order_book(symbol)
vpin_series = calculate_vpin(symbol)
current_vpin = vpin_series.iloc[-1]
vpin_threshold = np.percentile(vpin_series, 90)

col_metric1, col_metric2, col_metric3 = st.columns(3)
col_metric1.metric("Güncel Fiyat (Simüle)", f"{current_price:.2f}")

# VPIN Uyarı Mantığı
if current_vpin > vpin_threshold:
    col_metric2.error(f"⚠️ YÜKSEK TOKSİK AKIŞ (VPIN: {current_vpin:.2f}) - Bilgili oyuncular aktif, volatilite riski yüksek!")
else:
    col_metric2.success(f"✅ Normal Akış (VPIN: {current_vpin:.2f})")

# BIST Özgü Dinamikler (Taban/Tavan yakınlığı)
if "BIST" in market:
    # Basit bir taban/tavan hesabı (Örn: %10 marj)
    limit_up = current_price * 1.10
    distance_to_limit = ((limit_up - current_price) / current_price) * 100
    col_metric3.info(f"BIST Dinamiği: Tavana %{distance_to_limit:.2f} kaldı.")

st.divider()

# 2. ORTA PANEL (Emir Defteri ve VPIN Grafiği)
col1, col2 = st.columns([1.5, 1])

with col1:
    st.subheader("📖 Emir Defteri (Sahte Emir Filtreli)")
    st.caption("İptal oranı yüksek olan (Spoofing) emirler kırmızı ve şeffaf gösterilir. Gerçek likidite yeşil/mavi renktedir.")
    
    fig_book = go.Figure()
    
    # Bid (Alış) - Gerçek ve Sahte ayrımı
    real_bids = df_bids[~df_bids['is_spoof']]
    fake_bids = df_bids[df_bids['is_spoof']]
    
    fig_book.add_trace(go.Bar(y=real_bids['price'], x=real_bids['volume'], orientation='h', name='Gerçek Alış', marker_color='green'))
    fig_book.add_trace(go.Bar(y=fake_bids['price'], x=fake_bids['volume'], orientation='h', name='Sahte Alış (Spoof)', marker_color='rgba(255, 0, 0, 0.3)'))
    
    # Ask (Satış) - Gerçek ve Sahte ayrımı
    real_asks = df_asks[~df_asks['is_spoof']]
    fake_asks = df_asks[df_asks['is_spoof']]
    
    fig_book.add_trace(go.Bar(y=real_asks['price'], x=real_asks['volume'], orientation='h', name='Gerçek Satış', marker_color='red'))
    fig_book.add_trace(go.Bar(y=fake_asks['price'], x=fake_asks['volume'], orientation='h', name='Sahte Satış (Spoof)', marker_color='rgba(255, 165, 0, 0.3)'))
    
    fig_book.update_layout(barmode='overlay', height=400, xaxis_title="Hacim", yaxis_title="Fiyat", margin=dict(l=0, r=0, t=0, b=0))
    st.plotly_chart(fig_book, use_container_width=True)

with col2:
    st.subheader("☣️ Order Flow Toksisitesi (VPIN)")
    st.caption("VPIN değeri %90 persentili (kırmızı çizgi) geçtiğinde piyasada manipülatif hareket riski artar.")
    
    fig_vpin = go.Figure()
    fig_vpin.add_trace(go.Scatter(y=vpin_series, mode='lines', name='VPIN', line=dict(color='cyan', width=2)))
    fig_vpin.add_hline(y=vpin_threshold, line_dash="dash", line_color="red", annotation_text="Kritik Eşik")
    
    fig_vpin.update_layout(height=400, yaxis_title="VPIN Skoru", xaxis_title="Zaman Dilimi", margin=dict(l=0, r=0, t=0, b=0))
    st.plotly_chart(fig_vpin, use_container_width=True)


# 3. ALT PANEL (Karanlık Havuz Kümelemesi ve Dinamik Likidite)
st.divider()
col3, col4 = st.columns([1, 1])

with col3:
    st.subheader("🌑 Karanlık Havuz Kümelemesi")
    st.caption("Tekil işlemler yerine, belirli fiyat seviyelerinde biriken devasa kurumsal bloklar (Destek/Direnç).")
    
    df_dark, cluster_summary = analyze_dark_pools(symbol)
    
    # Dağılım grafiği
    fig_dark = px.scatter(df_dark, x="price", y="volume", size="volume", color="price_cluster", 
                          color_continuous_scale='Viridis', title="Fiyat Seviyelerine Göre İşlem Yoğunluğu")
    fig_dark.update_layout(height=350, xaxis_title="Fiyat", yaxis_title="İşlem Hacmi", coloraxis_showscale=False)
    st.plotly_chart(fig_dark, use_container_width=True)

with col4:
    st.subheader("💧 Dinamik Likidite Havuzları")
    st.caption("Karanlık havuz verilerine göre en çok işlem gören (mıknatıs) seviyeler.")
    
    # Karanlık havuz verilerinden en güçlü 4 kümeyi al
    top_clusters = cluster_summary.head(4)
    
    st.dataframe(
        top_clusters.style.format({"price_cluster": "{:.2f}", "total_volume": "{:,}"}),
        use_container_width=True,
        height=250
    )
    
    st.info("💡 **Yorum:** Fiyat, karanlık havuzda en çok hacmin biriktiği (total_volume'u en yüksek) seviyelere doğru hareket etme eğilimindedir. Bu seviyeler artık statik çizgiler değil, gerçek blok işlemlerin olduğu yerlerdir.")

# --- BİLGİLENDİRME ---
st.divider()
st.warning("⚠️ **Sistem Durumu:** Bu arayüzdeki analiz mantığı (Spoofing filtreleme, VPIN toksisite ölçümü, Karanlık Havuz kümeleme) gerçek profesyonel algoritmaların mantığıdır. Ancak API anahtarı bağlanana kadar arka planda çalışan veriler **simülasyondur**. Gerçek yatırım kararı için API entegrasyonu şarttır.")
