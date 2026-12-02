import streamlit as st
import pandas as pd
import numpy as np
import plotly.graph_objects as go
from datetime import datetime, timedelta

# Sayfa Yapılandırması
st.set_page_config(layout="wide", page_title="Order Flow & Likidite Analiz Sistemi")
st.title("📊 Nasdaq & BIST - Piyasa Yapısı (Microstructure) Analiz Sistemi")

# --- SIDEBAR: Kontrol Paneli ---
st.sidebar.header("Kontrol Paneli")
market = st.sidebar.selectbox("Piyasa Seçin", ["BIST (Borsa İstanbul)", "NASDAQ"])
symbol = st.sidebar.text_input("Hisse Sembolü", value="THYAO.IS" if "BIST" in market else "AAPL")

# API Anahtarları (Şimdilik Boş Bırakıldı)
st.sidebar.subheader("API Entegrasyonu (Sonradan Doldurulacak)")
st.sidebar.text_input("API Anahtarı (Databento / iTick / Tradytics)", type="password", help="API anahtarınızı buraya girin. Boş bırakılırsa simülasyon verisi kullanılır.")

# --- VERİ SİMÜLASYON FONKSİYONLARI (API Anahtarı Girilene Kadar Çalışır) ---
@st.cache_data(ttl=60)
def generate_order_book(symbol, depth=10):
    """Emir defteri derinliğini simüle eder (Bid/Ask)."""
    np.random.seed(42)
    base_price = 320.0 if "THYAO" in symbol else 150.0
    bids = [(base_price - i*0.05, np.random.randint(100, 5000)) for i in range(1, depth+1)]
    asks = [(base_price + i*0.05, np.random.randint(100, 5000)) for i in range(1, depth+1)]
    return bids, asks

@st.cache_data(ttl=60)
def generate_dark_pool_prints(symbol, num_prints=15):
    """Karanlık havuz (Dark Pool) blok işlemlerini simüle eder."""
    np.random.seed(7)
    dates = [datetime.now() - timedelta(minutes=i*5) for i in range(num_prints)]
    prices = np.random.normal(320, 2, num_prints) if "THYAO" in symbol else np.random.normal(150, 1, num_prints)
    sizes = np.random.randint(10000, 500000, num_prints)
    return pd.DataFrame({"Zaman": dates, "Fiyat": prices, "Hacim (Lot)": sizes})

@st.cache_data(ttl=60)
def generate_liquidity_pools(current_price):
    """Likidite havuzlarını (destek/direnç kümeleri) simüle eder."""
    return pd.DataFrame({
        "Fiyat Seviyesi": [current_price - 2.5, current_price - 1.0, current_price + 1.0, current_price + 2.5],
        "Tip": ["Güçlü Destek", "Zayıf Destek", "Zayıf Direnç", "Güçlü Direnç"],
        "Likidite (Tahmini)": [150000, 50000, 60000, 200000]
    })

# --- ANA EKRAN (3 SÜTUN) ---
col1, col2, col3 = st.columns([1, 1, 1])

# 1. SÜTUN: ORDER BOOK (EMİR DEFTERİ) DERİNLİĞİ
with col1:
    st.subheader("📖 Emir Defteri Derinliği (Level 2)")
    st.caption("Alıcı ve satıcı limit emirlerinin dağılımı (Order Flow Imbalance).")
    
    bids, asks = generate_order_book(symbol)
    
    # Görselleştirme (Bid vs Ask Hacim)
    fig_book = go.Figure()
    fig_book.add_trace(go.Bar(y=[b[0] for b in bids], x=[b[1] for b in bids], orientation='h', name='Bid (Alış)', marker_color='green'))
    fig_book.add_trace(go.Bar(y=[a[0] for a in asks], x=[a[1] for a in asks], orientation='h', name='Ask (Satış)', marker_color='red'))
    fig_book.update_layout(title="Fiyat Seviyelerine Göre Emir Hacmi", yaxis_title="Fiyat", xaxis_title="Hacim (Lot)", height=400, barmode='overlay')
    st.plotly_chart(fig_book, use_container_width=True)

# 2. SÜTUN: KARANLIK HAVUZ (DARK POOL) AKIŞLARI
with col2:
    st.subheader("🌑 Karanlık Havuz Akışları")
    st.caption("Büyük oyuncuların (institutional) borsa dışı blok işlemleri.")
    
    dark_pool_df = generate_dark_pool_prints(symbol)
    
    # Hacme göre renklendirme
    dark_pool_df["Renk"] = np.where(dark_pool_df["Hacim (Lot)"] > 200000, "Kritik Blok", "Normal Blok")
    
    fig_dark = go.Figure(data=go.Scatter(
        x=dark_pool_df["Zaman"], y=dark_pool_df["Fiyat"],
        mode='markers',
        marker=dict(size=dark_pool_df["Hacim (Lot)"]/10000, color=dark_pool_df["Hacim (Lot)"], colorscale='Viridis', showscale=True),
        text=dark_pool_df["Hacim (Lot)"], hoverinfo='text+x+y'
    ))
    fig_dark.update_layout(title="Son Karanlık Havuz İşlemleri (Balon Boyutu = Hacim)", xaxis_title="Zaman", yaxis_title="Fiyat", height=400)
    st.plotly_chart(fig_dark, use_container_width=True)

# 3. SÜTUN: LİKİDİTE HARİTASI (LIQUIDITY POOLS)
with col3:
    st.subheader("💧 Likidite Havuzları")
    st.caption("Fiyatın mıknatıs gibi çekileceği, büyük emirlerin biriktiği seviyeler.")
    
    current_price = 320.0 if "THYAO" in symbol else 150.0
    pools = generate_liquidity_pools(current_price)
    
    # Likidite haritası tablosu
    st.dataframe(pools.style.format({"Fiyat Seviyesi": "{:.2f}", "Likidite (Tahmini)": "{:,}"}), use_container_width=True, height=250)
    
    # Fiyatın likidite seviyelerine göre konumu
    st.metric("Güncel Fiyat", f"{current_price:.2f} TL/USD")
    st.info("💡 **Yorum:** Fiyat, güçlü likidite havuzlarına doğru hareket etme eğilimindedir. Karanlık havuz verileri ile bu seviyeleri teyit edin.")

# --- ALT BİLGİ ---
st.divider()
st.warning("⚠️ **Gerçeklik Uyarısı:** API anahtarları girilmediği sürece yukarıdaki veriler simülasyondur. Gerçek veri entegrasyonu için aşağıdaki API sağlayıcılarını kullanabilirsiniz:")
st.markdown("""
*   **NASDAQ (Order Book & Dark Pool):** Databento (Nasdaq TotalView-ITCH), Tradytics veya Unusual Whales API.
*   **BIST (Order Book & Derinlik):** iTick API (`/stock/depth` uç noktası) veya borsa-mcp.
*   **Karanlık Havuz:** Tradytics (`client.darkpool.prints`) veya Unusual Whales (`dark pool prints`).
""")
