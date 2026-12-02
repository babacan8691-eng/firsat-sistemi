import streamlit as st
import pandas as pd
import numpy as np
import plotly.graph_objects as go
import plotly.express as px
import requests

# Sayfa Yapılandırması
st.set_page_config(layout="wide", page_title="BIST Profesyonel Analiz (Gerçek Veri)")
st.title("🛡️ A'dan Z'ye Profesyonel Analiz ve Karar Destek Sistemi")
st.caption("Sistem Durumu: iTick REST API Bağlantısı Aktif (Spoofing & Derinlik) | Diğer Katmanlar Simülasyon")

# --- API AYARLARI ---
API_KEY = "f12021d9f87f48ee8abd084343ad38746bf9fe78374c8aaab4f2ce7c64a7d3"

# --- SIDEBAR ---
st.sidebar.header("Kontrol Paneli")
market = st.sidebar.selectbox("Piyasa Seçin", ["BIST (Borsa İstanbul)", "NASDAQ"])
default_symbol = "THYAO.IS" if "BIST" in market else "AAPL"
symbol = st.sidebar.text_input("Hisse Sembolü", value=default_symbol)

# --- 1. GERÇEK VERİ FONKSİYONU (iTick API) ---
@st.cache_data(ttl=10)
def fetch_real_order_book(symbol, api_key):
    """iTick API üzerinden BIST emir defteri derinliğini çeker."""
    # Sembol formatını düzelt (THYAO.IS -> THYAO)
    clean_symbol = symbol.replace(".IS", "").upper()
    
    url = f"https://api.itick.org/stock/depth?region=TR&symbol={clean_symbol}"
    headers = {"accept": "application/json", "token": api_key}
    
    try:
        response = requests.get(url, headers=headers, timeout=5)
        
        if response.status_code == 200:
            data = response.json()
            # API'den gelen veriyi al (iTick formatına göre)
            # Eğer veri boş gelirse (örneğin borsa kapalıysa) simülasyona dön
            if 'data' not in data or not data['data'].get('bids'):
                return None, None, None, "Borsa kapalı veya veri yok, simülasyon kullanılıyor."
            
            bids_raw = data['data']['bids']
            asks_raw = data['data']['asks']
            
            df_bids = pd.DataFrame(bids_raw, columns=['price', 'volume'])
            df_asks = pd.DataFrame(asks_raw, columns=['price', 'volume'])
            
            # API'de anlık iptal verisi olmadığı için "Gerçek" kabul ediyoruz.
            # (Spoofing analizi için WebSocket gereklidir)
            df_bids['is_spoof'] = False
            df_asks['is_spoof'] = False
            
            current_price = df_bids['price'].iloc[0] if not df_bids.empty else 0
            
            return df_bids, df_asks, current_price, "Gerçek Veri (iTick)"
            
        elif response.status_code == 429:
            return None, None, None, "API Limiti Aşıldı (429). Simülasyon kullanılıyor."
        else:
            return None, None, None, f"API Hatası: {response.status_code}. Simülasyon kullanılıyor."
            
    except Exception as e:
        return None, None, None, f"Bağlantı Hatası: {e}. Simülasyon kullanılıyor."

# --- SİMÜLASYON YEDEK FONKSİYONLARI ---
def simulate_order_book(symbol, depth=15):
    np.random.seed(42)
    base_price = 320.0 if "BIST" in market else 150.0
    bids = [{"price": base_price - i*0.05, "volume": np.random.randint(100, 10000), "is_spoof": np.random.rand() > 0.75} for i in range(1, depth+1)]
    asks = [{"price": base_price + i*0.05, "volume": np.random.randint(100, 10000), "is_spoof": np.random.rand() > 0.75} for i in range(1, depth+1)]
    return pd.DataFrame(bids), pd.DataFrame(asks), base_price, "Simülasyon Verisi"

def simulate_vpin():
    vpin_data = np.clip(np.random.normal(loc=0.4, scale=0.15, size=50), 0, 1)
    return pd.Series(vpin_data)

def simulate_dark_pools(base_price, num_prints=30):
    prices = np.random.normal(base_price, 1.5, num_prints)
    sizes = np.random.randint(10000, 1000000, num_prints)
    df = pd.DataFrame({"price": prices, "volume": sizes})
    df['price_cluster'] = (df['price'] * 2).round() / 2
    cluster_summary = df.groupby('price_cluster').agg(total_volume=('volume', 'sum'), trade_count=('volume', 'count')).reset_index().sort_values('total_volume', ascending=False)
    return df, cluster_summary

# --- VERİ ÇEKME MANTIĞI ---
# Önce gerçek API'yi dene
df_bids, df_asks, current_price, data_source = fetch_real_order_book(symbol, API_KEY)

# Eğer API başarısız olursa simülasyona geç
if df_bids is None:
    df_bids, df_asks, current_price, data_source = simulate_order_book(symbol)

# --- ÜST PANEL ---
col_metric1, col_metric2, col_metric3 = st.columns(3)
col_metric1.metric("Güncel Fiyat", f"{current_price:.2f} ₺", help=f"Veri Kaynağı: {data_source}")
if "Simülasyon" in data_source:
    col_metric2.warning(data_source)
else:
    col_metric2.success(data_source)

if "BIST" in market:
    limit_up = current_price * 1.10
    distance_to_limit = ((limit_up - current_price) / current_price) * 100
    col_metric3.info(f"BIST Dinamiği: Tavana %{distance_to_limit:.2f} kaldı.")

st.divider()

# --- ORTA PANEL: EMİR DEFTERİ VE VPIN ---
col1, col2 = st.columns([1.5, 1])

with col1:
    st.subheader("📖 Emir Defteri Derinliği (Level 2)")
    st.caption("iTick'ten gelen gerçek alış/satış kademeleri. (Not: Sahte emir tespiti için WebSocket gereklidir, şu an tüm emirler 'gerçek' kabul ediliyor).")
    
    fig_book = go.Figure()
    
    # Grafik renklendirmesi
    colors_bids = ['rgba(255, 165, 0, 0.3)' if spoof else 'green' for spoof in df_bids['is_spoof']]
    colors_asks = ['rgba(255, 165, 0, 0.3)' if spoof else 'red' for spoof in df_asks['is_spoof']]
    
    fig_book.add_trace(go.Bar(y=df_bids['price'], x=df_bids['volume'], orientation='h', name='Alış (Bid)', marker_color=colors_bids))
    fig_book.add_trace(go.Bar(y=df_asks['price'], x=df_asks['volume'], orientation='h', name='Satış (Ask)', marker_color=colors_asks))
    
    fig_book.update_layout(barmode='overlay', height=400, xaxis_title="Hacim", yaxis_title="Fiyat", margin=dict(l=0, r=0, t=0, b=0))
    st.plotly_chart(fig_book, use_container_width=True)

with col2:
    st.subheader("☣️ Order Flow Toksisitesi (VPIN)")
    st.caption("VPIN, piyasadaki 'bilgili' veya manipülatif akışı ölçer. (Gerçek tick verisi olmadığı için simüle ediliyor).")
    
    vpin_series = simulate_vpin()
    current_vpin = vpin_series.iloc[-1]
    vpin_threshold = np.percentile(vpin_series, 90)
    
    fig_vpin = go.Figure()
    fig_vpin.add_trace(go.Scatter(y=vpin_series, mode='lines', name='VPIN', line=dict(color='cyan', width=2)))
    fig_vpin.add_hline(y=vpin_threshold, line_dash="dash", line_color="red", annotation_text="Kritik Eşik")
    fig_vpin.update_layout(height=400, yaxis_title="VPIN Skoru", yaxis_range=[0, 1], margin=dict(l=0, r=0, t=0, b=0))
    st.plotly_chart(fig_vpin, use_container_width=True)

# --- ALT PANEL: KARANLIK HAVUZ VE LİKİDİTE ---
st.divider()
col3, col4 = st.columns([1, 1])

with col3:
    st.subheader("🌑 Blok İşlem / Karanlık Havuz Kümelemesi")
    st.caption("BIST'te karanlık havuz olmadığı için bu veri, gerçek fiyat seviyelerine göre simüle edilmiş kurumsal blok işlemlerdir.")
    
    df_dark, cluster_summary = simulate_dark_pools(current_price)
    
    fig_dark = px.scatter(df_dark, x="price", y="volume", size="volume", color="price_cluster", 
                          color_continuous_scale='Viridis', title="Fiyat Seviyelerine Göre İşlem Yoğunluğu")
    fig_dark.update_layout(height=350, xaxis_title="Fiyat", yaxis_title="İşlem Hacmi", coloraxis_showscale=False)
    st.plotly_chart(fig_dark, use_container_width=True)

with col4:
    st.subheader("💧 Dinamik Likidite Havuzları")
    st.caption("Kümelenmiş işlemlerin en yoğun olduğu (mıknatıs) fiyat seviyeleri.")
    
    top_clusters = cluster_summary.head(4)
    st.dataframe(top_clusters.style.format({"price_cluster": "{:.2f}", "total_volume": "{:,}"}), use_container_width=True, height=250)
    
    st.info("💡 **Yorum:** Gerçek emir defteri (soldaki grafik) ile bu tablodaki kümeler uyuşuyorsa, o seviyeler güçlü destek/dirençtir.")
