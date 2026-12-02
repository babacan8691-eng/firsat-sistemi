import streamlit as st
import pandas as pd
import numpy as np
import plotly.graph_objects as go
import plotly.express as px
import requests
from datetime import datetime, timedelta

# Sayfa Yapılandırması
st.set_page_config(layout="wide", page_title="A'dan Z'ye Profesyonel Analiz Sistemi")
st.title("🛡️ A'dan Z'ye Profesyonel Analiz ve Karar Destek Sistemi")

# --- SIDEBAR ---
st.sidebar.header("Kontrol Paneli")
market = st.sidebar.selectbox("Piyasa Seçin", ["BIST (Borsa İstanbul)", "NASDAQ"])
default_symbol = "THYAO.IS" if "BIST" in market else "AAPL"
symbol_input = st.sidebar.text_input("Hisse Sembolü", value=default_symbol)

st.sidebar.subheader("API Entegrasyonu")
api_key = st.sidebar.text_input("iTick API Token", type="password", help="Dashboard'dan aldığınız token'ı girin.")

# Durum Bilgisi
if api_key:
    st.success("Sistem Durumu: iTick REST API Bağlantısı Aktif (Emir Defteri Gerçek) | Diğer Katmanlar Simülasyon")
else:
    st.warning("Sistem Durumu: API Anahtarı Bekleniyor (Tamamen Simülasyon)")

# --- YARDIMCI FONKSİYONLAR ---

def simulate_order_book(symbol, depth=15):
    """API çalışmadığında veya anahtar yoksa devreye giren simülasyon."""
    np.random.seed(42)
    base_price = 320.0 if "THYAO" in symbol else 150.0
    bids = [{"price": base_price - i*0.05, "volume": np.random.randint(100, 10000), "is_spoof": np.random.rand() > 0.75} for i in range(1, depth+1)]
    asks = [{"price": base_price + i*0.05, "volume": np.random.randint(100, 10000), "is_spoof": np.random.rand() > 0.75} for i in range(1, depth+1)]
    return pd.DataFrame(bids), pd.DataFrame(asks), base_price

@st.cache_data(ttl=60) # Ücretsiz plan limitine takılmamak için 60 saniye önbellek
def fetch_order_book(symbol, api_key):
    """iTick API'sinden Emir Defteri (Depth) verisini çeker."""
    if not api_key:
        return simulate_order_book(symbol)

    clean_symbol = symbol.replace(".IS", "").strip().upper()
    url = f"https://api.itick.org/stock/depth?region=TR&symbol={clean_symbol}"
    headers = {"accept": "application/json", "token": api_key}
    
    try:
        response = requests.get(url, headers=headers, timeout=10)
        
        if response.status_code == 200:
            data = response.json()
            if data.get('code') == 0 and 'data' in data:
                bids_raw = data['data'].get('bids', [])
                asks_raw = data['data'].get('asks', [])
                
                if len(bids_raw) > 0 and len(asks_raw) > 0:
                    df_bids = pd.DataFrame(bids_raw)
                    df_asks = pd.DataFrame(asks_raw)
                    
                    # API'den gelen sütun isimlerini standardize et (Dokümantasyona göre)
                    # iTick genelde [fiyat, hacim] veya objeler döner. 
                    if 'price' not in df_bids.columns and len(df_bids.columns) >= 2:
                        df_bids = df_bids.iloc[:, :2]
                        df_bids.columns = ['price', 'volume']
                        df_asks = df_asks.iloc[:, :2]
                        df_asks.columns = ['price', 'volume']

                    # REST API anlık olduğu için spoofing (iptal oranı) hesaplanamaz, False atıyoruz.
                    df_bids['is_spoof'] = False
                    df_asks['is_spoof'] = False
                    
                    base_price = df_bids['price'].iloc[0] # En iyi alış fiyatı
                    return df_bids, df_asks, base_price
            
            st.warning(f"API'den veri yapısı beklenenden farklı geldi. Simülasyon kullanılıyor. (Yanıt: {data})")
            return simulate_order_book(symbol)
            
        elif response.status_code == 429:
            st.error("API Limiti Aşıldı (Dakikada 5 istek). Lütfen 1 dakika bekleyin. Simülasyon devrede.")
            return simulate_order_book(symbol)
        else:
            st.error(f"API Hatası: {response.status_code} - {response.text}. Simülasyon devrede.")
            return simulate_order_book(symbol)
            
    except Exception as e:
        st.error(f"Bağlantı Hatası: {e}. Simülasyon devrede.")
        return simulate_order_book(symbol)

@st.cache_data(ttl=60)
def calculate_vpin(symbol):
    np.random.seed(10)
    vpin_data = np.clip(np.random.normal(loc=0.4, scale=0.15, size=50), 0, 1)
    return pd.Series(vpin_data)

@st.cache_data(ttl=60)
def analyze_dark_pools(symbol):
    np.random.seed(7)
    base_price = 320.0 if "THYAO" in symbol else 150.0
    prices = np.random.normal(base_price, 1.5, 30)
    sizes = np.random.randint(10000, 1000000, 30)
    df = pd.DataFrame({"price": prices, "volume": sizes})
    df['price_cluster'] = (df['price'] * 2).round() / 2
    cluster_summary = df.groupby('price_cluster').agg(total_volume=('volume', 'sum'), trade_count=('volume', 'count')).reset_index().sort_values('total_volume', ascending=False)
    return df, cluster_summary

# --- ANA EKRAN MANTIĞI ---

# Verileri Çek
df_bids, df_asks, current_price = fetch_order_book(symbol_input, api_key)
vpin_series = calculate_vpin(symbol_input)
current_vpin = vpin_series.iloc[-1]
vpin_threshold = np.percentile(vpin_series, 90)

# --- KARAR DESTEK (SKORLAMA) SİMÜLASYONU ---
st.header(f"📊 {symbol_input} Karar Analizi")
col_decision1, col_decision2 = st.columns([1, 3])

# Rastgele bir skor simülasyonu (İleride gerçek mantığa bağlanacak)
skor = np.random.randint(1, 6) 
if skor >= 4:
    col_decision1.success("🟢 YEŞİL IŞIK:\nYATIRIM İÇİN UYGUN")
    reasons = ["Zaman dilimleri uyumlu.", "Alış baskısı hakim.", "Likidite yeterli."]
else:
    col_decision1.error("🔴 KIRMIZI IŞIK:\nYATIRIM İÇİN UYGUN DEĞİL")
    reasons = ["Zaman dilimleri arasında uyumsuzluk var.", "Satış baskısı (Ask > Bid).", "Emir Defteri Sağlık Endeksi (OBHI) düşük."]

with col_decision2:
    st.write(f"**Skor: {skor}/6**")
    for r in reasons:
        st.warning(f"⚠️ {r}")

st.divider()

# --- GRAFİKLER (YENİ STREAMLIT FORMATINDA) ---
col1, col2 = st.columns(2)

with col1:
    st.subheader("📖 Emir Defteri Derinliği (Level 2)")
    st.caption("API Bağlıysa Gerçek, Değilse Simüle Edilmiş Alış/Satış Kademeleri.")
    
    fig_book = go.Figure()
    real_bids = df_bids[~df_bids['is_spoof']]
    fake_bids = df_bids[df_bids['is_spoof']]
    real_asks = df_asks[~df_asks['is_spoof']]
    fake_asks = df_asks[df_asks['is_spoof']]
    
    fig_book.add_trace(go.Bar(y=real_bids['price'], x=real_bids['volume'], orientation='h', name='Alış (Bid)', marker_color='green'))
    fig_book.add_trace(go.Bar(y=fake_bids['price'], x=fake_bids['volume'], orientation='h', name='Sahte Alış (Spoof)', marker_color='rgba(0, 255, 0, 0.3)'))
    fig_book.add_trace(go.Bar(y=real_asks['price'], x=real_asks['volume'], orientation='h', name='Satış (Ask)', marker_color='red'))
    fig_book.add_trace(go.Bar(y=fake_asks['price'], x=fake_asks['volume'], orientation='h', name='Sahte Satış (Spoof)', marker_color='rgba(255, 0, 0, 0.3)'))
    
    fig_book.update_layout(barmode='overlay', height=400, xaxis_title="Hacim", yaxis_title="Fiyat", margin=dict(l=0, r=0, t=0, b=0))
    st.plotly_chart(fig_book, width='stretch') # DÜZELTİLDİ

with col2:
    st.subheader("☣️ Order Flow Toksisitesi (VPIN)")
    st.caption("Piyasadaki manipülatif akışı ölçer. Kırmızı çizgi kritik eşiktir.")
    
    fig_vpin = go.Figure()
    fig_vpin.add_trace(go.Scatter(y=vpin_series, mode='lines', name='VPIN', line=dict(color='cyan', width=2)))
    fig_vpin.add_hline(y=vpin_threshold, line_dash="dash", line_color="red", annotation_text="Kritik Eşik")
    fig_vpin.update_layout(height=400, yaxis_title="VPIN Skoru", xaxis_title="Zaman", margin=dict(l=0, r=0, t=0, b=0))
    st.plotly_chart(fig_vpin, width='stretch') # DÜZELTİLDİ

st.divider()

col3, col4 = st.columns(2)

with col3:
    st.subheader("🌑 Blok İşlem / Karanlık Havuz Kümelemesi")
    st.caption("BIST'te karanlık havuz olmadığı için kurumsal blok işlem simülasyonudur.")
    
    df_dark, cluster_summary = analyze_dark_pools(symbol_input)
    fig_dark = px.scatter(df_dark, x="price", y="volume", size="volume", color="price_cluster", 
                          color_continuous_scale='Viridis', title="Fiyat Seviyelerine Göre İşlem Yoğunluğu")
    fig_dark.update_layout(height=350, xaxis_title="Fiyat", yaxis_title="İşlem Hacmi", coloraxis_showscale=False, margin=dict(l=0, r=0, t=30, b=0))
    st.plotly_chart(fig_dark, width='stretch') # DÜZELTİLDİ

with col4:
    st.subheader("💧 Dinamik Likidite Havuzları")
    st.caption("Karanlık havuz verilerine göre en çok işlem gören (mıknatıs) seviyeler.")
    
    top_clusters = cluster_summary.head(4)
    st.dataframe(top_clusters.style.format({"price_cluster": "{:.2f}", "total_volume": "{:,}"}), width='stretch') # DÜZELTİLDİ
    
    st.info("💡 **Yorum:** Fiyat, karanlık havuzda en çok hacmin biriktiği seviyelere doğru hareket etme eğilimindedir. Sol grafikteki gerçek emir defteri ile bu tablo uyuşuyorsa, o seviye güçlü destek/dirençtir.")

# İslami Finans Sekmesi
st.divider()
st.subheader("🕌 İslami Finans (Helal) Uygunluk Raporu")
st.success("Durum: HELAL ✅ (Sektör: Helal, Faiz/Kumar/Alkol içermiyor - Simülasyon)")
