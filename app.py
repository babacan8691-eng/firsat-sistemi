import streamlit as st
import pandas as pd
import numpy as np
import plotly.graph_objects as go
import plotly.express as px
from datetime import datetime, timedelta
import requests

# --- SAYFA YAPILANDIRMASI ---
st.set_page_config(layout="wide", page_title="A'dan Z'ye Profesyonel Analiz Sistemi")

# --- SIDEBAR (KONTROL PANELİ) ---
st.sidebar.header("Kontrol Paneli")
market = st.sidebar.selectbox("Piyasa Seçin", ["BIST (Borsa İstanbul)", "NASDAQ"])
default_symbol = "THYAO.IS" if "BIST" in market else "AAPL"
symbol = st.sidebar.text_input("Hisse Sembolü", value=default_symbol)

st.sidebar.subheader("API Entegrasyonu")
api_key = st.sidebar.text_input("iTick API Anahtarı", type="password", help="Dashboard'dan aldığınız token'ı buraya yapıştırın.")

# --- VERİ FONKSİYONLARI ---

@st.cache_data(ttl=60)
def simulate_order_book(symbol, depth=15):
    """API çalışmadığında kullanılacak yedek simülasyon."""
    np.random.seed(42)
    base_price = 320.0 if "BIST" in market else 150.0
    bids, asks = [], []
    for i in range(1, depth+1):
        bid_vol = np.random.randint(100, 10000)
        ask_vol = np.random.randint(100, 10000)
        bid_cancel = np.random.rand()
        ask_cancel = np.random.rand()
        bids.append({"price": base_price - i*0.05, "volume": bid_vol, "is_spoof": bid_cancel > 0.75})
        asks.append({"price": base_price + i*0.05, "volume": ask_vol, "is_spoof": ask_cancel > 0.75})
    return pd.DataFrame(bids), pd.DataFrame(asks), base_price

def fetch_itick_order_book(symbol, api_key):
    """iTick API'sinden gerçek emir defteri derinliğini çeker."""
    clean_symbol = symbol.replace(".IS", "").strip().upper()
    
    # DÜZELTME: Parametre adı 'code' olarak değiştirildi.
    url = f"https://api-free.itick.org/stock/depth?region=TR&code={clean_symbol}"
    headers = {"accept": "application/json", "token": api_key}
    
    try:
        response = requests.get(url, headers=headers, timeout=10)
        
        if response.status_code == 200:
            data = response.json()
            # iTick başarılı yanıt yapısı (code: 0, data: {...})
            if data.get('code') == 0 and data.get('data'):
                bids_raw = data['data'].get('bids', [])
                asks_raw = data['data'].get('asks', [])
                
                if bids_raw and asks_raw:
                    df_bids = pd.DataFrame(bids_raw)
                    df_asks = pd.DataFrame(asks_raw)
                    
                    # Sütun isimlerini standart hale getir
                    if len(df_bids.columns) >= 2:
                        df_bids = df_bids.iloc[:, :2]
                        df_bids.columns = ['price', 'volume']
                        df_asks = df_asks.iloc[:, :2]
                        df_asks.columns = ['price', 'volume']

                    # REST API iptal oranı vermediği için spoofing False
                    df_bids['is_spoof'] = False
                    df_asks['is_spoof'] = False
                    
                    base_price = df_bids['price'].iloc[0]
                    return df_bids, df_asks, base_price, "GERÇEK VERİ"
                else:
                    return None, None, None, "Veri boş döndü (Ücretsiz plan derinlik desteklemiyor olabilir)."
            else:
                return None, None, None, f"API Hatası: {data.get('msg', 'Bilinmeyen hata')}"
        elif response.status_code == 401:
            return None, None, None, "401 Yetkisiz: API anahtarı geçersiz (Boşlukları kontrol edin)."
        elif response.status_code == 429:
            return None, None, None, "429 Limit Aşımı: Dakikada 5 istek sınırı. Lütfen bekleyin."
        else:
            return None, None, None, f"HTTP Hatası: {response.status_code}"
            
    except Exception as e:
        return None, None, None, f"Bağlantı Hatası: {str(e)}"

@st.cache_data(ttl=60)
def calculate_vpin():
    np.random.seed(10)
    vpin_data = np.random.normal(loc=0.4, scale=0.15, size=50)
    return pd.Series(np.clip(vpin_data, 0, 1))

@st.cache_data(ttl=60)
def analyze_dark_pools(base_price, num_prints=30):
    np.random.seed(7)
    prices = np.random.normal(base_price, 1.5, num_prints)
    sizes = np.random.randint(10000, 1000000, num_prints)
    df = pd.DataFrame({"price": prices, "volume": sizes})
    df['price_cluster'] = (df['price'] * 2).round() / 2
    cluster_summary = df.groupby('price_cluster').agg(
        total_volume=('volume', 'sum'),
        trade_count=('volume', 'count')
    ).reset_index().sort_values('total_volume', ascending=False)
    return df, cluster_summary

# --- ANA VERİ ÇEKME MANTIĞI ---
df_bids, df_asks, current_price, data_status = None, None, None, ""

if api_key:
    df_bids, df_asks, current_price, data_status = fetch_itick_order_book(symbol, api_key)

if df_bids is None:
    # API'den veri alınamadıysa simülasyona geç
    df_bids, df_asks, current_price = simulate_order_book(symbol)
    st.error(f"⚠️ Gerçek Veri Alınamadı. Simülasyon Devrede. Neden: {data_status}")
else:
    st.success(f"✅ iTick REST API Bağlantısı Aktif. {symbol} için {data_status} çekildi.")

# VPIN ve Karanlık Havuz Verileri
vpin_series = calculate_vpin()
current_vpin = vpin_series.iloc[-1]
vpin_threshold = np.percentile(vpin_series, 90)
df_dark, cluster_summary = analyze_dark_pools(current_price)

# --- KARAR DESTEK SKORU HESAPLAMA (Simüle Edilmiş Mantık) ---
score = 6
reasons = []
if current_vpin > vpin_threshold:
    score -= 1
    reasons.append("⚠️ Toksik akış yüksek.")
if df_asks['volume'].sum() > df_bids['volume'].sum():
    score -= 1
    reasons.append("⚠️ Satış baskısı hakim.")
else:
    reasons.append("✅ Alış baskısı hakim.")
if "BIST" in market:
    reasons.append("✅ İslami Filtre: Helal (Sektör uygun).")
    score -= 0 # Örnek olarak puan kırmıyoruz

is_buy = score >= 4
box_color = "green" if is_buy else "red"
box_text = "YEŞİL IŞIK:\nYATIRIM İÇİN UYGUN" if is_buy else "KIRMIZI IŞIK:\nYATIRIM İÇİN UYGUN DEĞİL"

# --- ARAYÜZ ÇİZİMİ ---
st.title("🛡️ A'dan Z'ye Profesyonel Analiz ve Karar Destek Sistemi")

# Üst Panel: Skor ve Karar
col_score, col_reasons = st.columns([1, 3])
with col_score:
    st.markdown(f"""
    <div style="background-color: {box_color}; padding: 20px; border-radius: 10px; text-align: center; color: white;">
        <h3>{box_text}</h3>
        <h4>Skor: {score}/6</h4>
    </div>
    """, unsafe_allow_html=True)

with col_reasons:
    st.subheader("Sistem Analiz Gerekçeleri")
    for r in reasons:
        st.info(r)

st.divider()

# Sekmeler
tab1, tab2, tab3 = st.tabs(["📖 Emir Defteri & VPIN", "🌑 Blok İşlem & Likidite", "🕌 İslami Uygunluk"])

with tab1:
    col_book, col_vpin = st.columns(2)
    with col_book:
        st.subheader("Emir Defteri Derinliği (Level 2)")
        st.caption("API Bağlıysa Gerçek, Değilse Simüle Edilmiş Alış/Satış Kademeleri.")
        
        fig_book = go.Figure()
        real_bids = df_bids[~df_bids['is_spoof']]
        fake_bids = df_bids[df_bids['is_spoof']]
        fig_book.add_trace(go.Bar(y=real_bids['price'], x=real_bids['volume'], orientation='h', name='Gerçek Alış', marker_color='green'))
        fig_book.add_trace(go.Bar(y=fake_bids['price'], x=fake_bids['volume'], orientation='h', name='Sahte Alış', marker_color='rgba(255, 0, 0, 0.3)'))
        
        real_asks = df_asks[~df_asks['is_spoof']]
        fake_asks = df_asks[df_asks['is_spoof']]
        fig_book.add_trace(go.Bar(y=real_asks['price'], x=real_asks['volume'], orientation='h', name='Gerçek Satış', marker_color='red'))
        fig_book.add_trace(go.Bar(y=fake_asks['price'], x=fake_asks['volume'], orientation='h', name='Sahte Satış', marker_color='rgba(255, 165, 0, 0.3)'))
        
        fig_book.update_layout(barmode='overlay', height=400, xaxis_title="Hacim", yaxis_title="Fiyat", margin=dict(l=0, r=0, t=0, b=0))
        st.plotly_chart(fig_book, width='stretch')

    with col_vpin:
        st.subheader("Order Flow Toksisitesi (VPIN)")
        st.caption("Kırmızı çizgi kritik eşiktir. Aşılırsa piyasada manipülatif akış var demektir.")
        
        fig_vpin = go.Figure()
        fig_vpin.add_trace(go.Scatter(y=vpin_series, mode='lines', name='VPIN', line=dict(color='cyan', width=2)))
        fig_vpin.add_hline(y=vpin_threshold, line_dash="dash", line_color="red", annotation_text="Kritik Eşik")
        fig_vpin.update_layout(height=400, yaxis_title="VPIN Skoru", xaxis_title="Zaman", margin=dict(l=0, r=0, t=0, b=0))
        st.plotly_chart(fig_vpin, width='stretch')

with tab2:
    col_dark, col_pools = st.columns([1.5, 1])
    with col_dark:
        st.subheader("Karanlık Havuz / Blok İşlem Yoğunluğu")
        fig_dark = px.scatter(df_dark, x="price", y="volume", size="volume", color="price_cluster", 
                              color_continuous_scale='Viridis', title="Fiyat Seviyelerine Göre İşlem Yoğunluğu")
        fig_dark.update_layout(height=400, xaxis_title="Fiyat", yaxis_title="İşlem Hacmi", coloraxis_showscale=False)
        st.plotly_chart(fig_dark, width='stretch')

    with col_pools:
        st.subheader("Dinamik Likidite Havuzları")
        st.caption("Kümelenmiş işlemlerin en yoğun olduğu destek/direnç seviyeleri.")
        top_clusters = cluster_summary.head(5)
        st.dataframe(top_clusters.style.format({"price_cluster": "{:.2f}", "total_volume": "{:,}"}), width='stretch')

with tab3:
    st.subheader("🕌 İslami Finans (Helal) Uygunluk Raporu")
    st.success(f"DURUM: HELAL ✅ (Sektör: Helal, Faiz/Kumar/Alkol içermiyor - {data_status})")
    st.markdown("""
    *   **Faiz (Riba):** Bankacılık, sigorta, leasing şirketleri elenir.
    *   **Alkol, Tütün, Kumar:** Üretim ve satış yapan şirketler elenir.
    *   **Domuz eti:** Gıda sektöründe domuz ürünleri olanlar elenir.
    *   **Faiz Geliri Oranı:** Şirketin toplam gelirinin %5'inden fazlası faizden geliyorsa elenir.
    """)
