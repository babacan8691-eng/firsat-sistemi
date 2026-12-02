import streamlit as st
import pandas as pd
import numpy as np
import plotly.graph_objects as go
import plotly.express as px
from datetime import datetime
import requests

# Sayfa Yapılandırması
st.set_page_config(layout="wide", page_title="A'dan Z'ye Profesyonel Analiz")

st.title("🛡️ A'dan Z'ye Profesyonel Analiz ve Karar Destek Sistemi")
st.markdown("Hoş geldin, **Cuma Babacan** | *Sistem Durumu: API Bağlantı Kontrolü*")

# --- SIDEBAR (KENAR ÇUBUĞU) ---
st.sidebar.header("Kontrol Paneli")
market = st.sidebar.selectbox("Piyasa Seçin", ["BIST (Borsa İstanbul)", "NASDAQ"])
default_symbol = "THYAO.IS" if "BIST" in market else "AAPL"
symbol_input = st.sidebar.text_input("Hisse Sembolü", value=default_symbol)

st.sidebar.subheader("API Entegrasyonu")
api_key = st.sidebar.text_input("iTick API Anahtarı", type="password", help="iTick panelinden aldığınız token'ı buraya yapıştırın.")

# --- YARDIMCI FONKSİYONLAR (API VE SİMÜLASYON) ---

@st.cache_data(ttl=10)
def fetch_itick_data(symbol, api_key, endpoint):
    """iTick API'sinden gerçek BIST verisini çeker."""
    if not api_key:
        return None
    
    # iTick BIST sembol formatı: THYAO (Nokta ve IS olmadan)
    clean_symbol = symbol.replace(".IS", "").upper()
    url = f"https://api.itick.org/stock/{endpoint}?region=TR&symbol={clean_symbol}"
    headers = {"accept": "application/json", "token": api_key}
    
    try:
        response = requests.get(url, headers=headers, timeout=5)
        if response.status_code == 200:
            return response.json()
        else:
            st.sidebar.error(f"API Hatası: {response.status_code} - Limit aşımı veya geçersiz anahtar.")
            return None
    except Exception as e:
        st.sidebar.error(f"Bağlantı Hatası: {e}")
        return None

def simulate_order_book(symbol, depth=10):
    """API bağlı değilse çalışan simülasyon."""
    np.random.seed(42)
    base_price = 320.0 if "THYAO" in symbol else 150.0
    bids = [{"price": base_price - i*0.05, "volume": np.random.randint(100, 5000), "is_spoof": np.random.rand() > 0.8} for i in range(1, depth+1)]
    asks = [{"price": base_price + i*0.05, "volume": np.random.randint(100, 5000), "is_spoof": np.random.rand() > 0.8} for i in range(1, depth+1)]
    return pd.DataFrame(bids), pd.DataFrame(asks), base_price

def process_itick_depth(data, symbol):
    """iTick'ten gelen derinlik verisini işler."""
    try:
        bids_raw = data.get('data', {}).get('bids', [])
        asks_raw = data.get('data', {}).get('asks', [])
        
        if not bids_raw or not asks_raw:
            return simulate_order_book(symbol)
            
        # iTick veri formatı genellikle [fiyat, hacim] listesi şeklindedir
        df_bids = pd.DataFrame(bids_raw, columns=['price', 'volume'])
        df_asks = pd.DataFrame(asks_raw, columns=['price', 'volume'])
        
        # REST API'de iptal oranı olmadığı için hepsi "Gerçek" (False = Spoof değil)
        df_bids['is_spoof'] = False
        df_asks['is_spoof'] = False
        
        base_price = df_bids['price'].iloc[0] if not df_bids.empty else 0.0
        return df_bids, df_asks, base_price
    except Exception:
        return simulate_order_book(symbol)

def get_helal_status(symbol):
    """BIST Hisseleri için basit Helal Filtre simülasyonu."""
    # Gerçekte burada İdealRatings vb. API'si çağrılır.
    haram_sectors = ["GARAN.IS", "AKBNK.IS", "ISCTR.IS", "BJKAS.IS", "TSPOR.IS"] # Bankacılık, Kumar (Spor kulüpleri)
    clean_sym = symbol.upper()
    if any(haram in clean_sym for haram in haram_sectors):
        return False, "Sektör: Faiz (Bankacılık) veya Kumar (Spor)."
    return True, "Sektör: Helal (Faiz, Kumar, Alkol vb. içermiyor)."

# --- VERİ ÇEKME ---

quote_data = fetch_itick_data(symbol_input, api_key, "quote")
depth_data = fetch_itick_data(symbol_input, api_key, "depth")

# Veri işleme
if quote_data and 'data' in quote_data and quote_data['data']:
    is_real_data = True
    current_price = quote_data['data'].get('last', 0.0) # iTick quote formatına göre 'last' fiyatı çeker
    df_bids, df_asks, base_price = process_itick_depth(depth_data, symbol_input)
else:
    is_real_data = False
    df_bids, df_asks, base_price = simulate_order_book(symbol_input)
    current_price = base_price

# --- ANALİZ MOTORU (KARAR DESTEK) ---
buy_volume = df_bids[~df_bids['is_spoof']]['volume'].sum()
sell_volume = df_asks[~df_asks['is_spoof']]['volume'].sum()
total_vol = buy_volume + sell_volume if (buy_volume + sell_volume) > 0 else 1

# Skorlama (0-6 Arası)
score = 0
reasons = []

# 1. Order Flow (Alış/Satış Baskısı)
if buy_volume > sell_volume * 1.2:
    score += 1
else:
    reasons.append("Satış baskısı (Gerçek Satış > Gerçek Alış).")

# 2. Emir Defteri Sağlık Endeksi (OBHI - Basitleştirilmiş)
# Emir defterindeki dengesizlik ve derinlik kontrolü
if len(df_bids) > 5 and len(df_asks) > 5 and (buy_volume + sell_volume) > 10000:
    score += 1
else:
    reasons.append("Emir Defteri Sağlık Endeksi (OBHI) düşük/Likidite zayıf.")

# 3. BIST Dinamiği (Taban/Tavan)
if "BIST" in market:
    limit_up = current_price * 1.10
    if current_price > (limit_up * 0.95):
        reasons.append("Fiyat tavana çok yakın, risk yüksek.")
    else:
        score += 1
else:
    score += 1

# 4. Helal Filtre
is_helal, helal_msg = get_helal_status(symbol_input)
if is_helal:
    score += 1
else:
    reasons.append(f"İslami Filtre İhlali: {helal_msg}")

# 5. Zaman Dilimi (Simüle edilmiş)
score += 1 

# 6. Makro / Piyasa Rejimi (Simüle edilmiş)
score += 1

# --- ARAYÜZ ÇİZİMİ ---

# 1. ÜST PANEL (KARAR DESTEK)
st.divider()
col_light, col_info = st.columns([1, 3])

with col_light:
    if score >= 4:
        st.success("🟢 YEŞİL IŞIK:\nYATIRIM İÇİN UYGUN")
    elif score >= 2:
        st.warning("🟡 SARI IŞIK:\nBEKLE VE GÖR")
    else:
        st.error("🔴 KIRMIZI IŞIK:\nYATIRIM İÇİN UYGUN DEĞİL")

with col_info:
    st.subheader(f"📊 {symbol_input} Karar Analizi (Skor: {score}/6)")
    
    if is_real_data:
        st.caption(f"🟢 Canlı Veri (iTick API) - Güncel Fiyat: {current_price}")
    else:
        st.caption("⚠️ Simülasyon Modu - Gerçek API Bağlı Değil")
        
    st.markdown(f"✅ **İslami Filtre:** {helal_msg}")
    
    st.write("**Engelleyici Nedenler:**")
    if not reasons:
        st.write("- Herhangi bir engelleyici neden yok.")
    for r in reasons:
        st.warning(f"⚠️ {r}")

# 2. ORTA PANEL (GRAFİKLER)
st.divider()
col1, col2 = st.columns(2)

with col1:
    st.subheader("📖 Emir Defteri (Sahte Emir Filtreli)")
    st.caption("API Modunda 'Gerçek' (Mavi/Yeşil) emirler gösterilir. Kırmızılar şüpheli/spoof emirlerdir.")
    
    fig_book = go.Figure()
    
    # Bids (Alış)
    real_bids = df_bids[~df_bids['is_spoof']]
    fake_bids = df_bids[df_bids['is_spoof']]
    fig_book.add_trace(go.Bar(y=real_bids['price'], x=real_bids['volume'], orientation='h', name='Gerçek Alış', marker_color='green'))
    if not fake_bids.empty:
        fig_book.add_trace(go.Bar(y=fake_bids['price'], x=fake_bids['volume'], orientation='h', name='Sahte Alış', marker_color='rgba(255, 0, 0, 0.3)'))
    
    # Asks (Satış)
    real_asks = df_asks[~df_asks['is_spoof']]
    fake_asks = df_asks[df_asks['is_spoof']]
    fig_book.add_trace(go.Bar(y=real_asks['price'], x=real_asks['volume'], orientation='h', name='Gerçek Satış', marker_color='red'))
    if not fake_asks.empty:
        fig_book.add_trace(go.Bar(y=fake_asks['price'], x=fake_asks['volume'], orientation='h', name='Sahte Satış', marker_color='rgba(255, 165, 0, 0.3)'))
    
    fig_book.update_layout(barmode='overlay', height=400, xaxis_title="Hacim", yaxis_title="Fiyat")
    st.plotly_chart(fig_book, use_container_width=True)

with col2:
    st.subheader("🌑 Karanlık Havuz / Yoğunluk Kümeleri")
    st.caption("BIST için emir defterindeki en büyük hacim birikimleri (Kurumsal Ayak İzi).")
    
    # Emir defterindeki en büyük 5 hacim kümesini bul
    all_orders = pd.concat([df_bids, df_asks])
    top_clusters = all_orders.sort_values('volume', ascending=False).head(5)
    
    st.dataframe(
        top_clusters.style.format({"price": "{:.2f}", "volume": "{:,}"}),
        use_container_width=True,
        height=250
    )
    st.info("💡 Fiyat, en yüksek hacme sahip seviyelere doğru hareket etme (mıknatıs) eğilimindedir.")

# 3. ALT PANEL (HELAL FİLTRE)
st.divider()
st.subheader("🕌 İslami Finans (Helal) Uygunluk Raporu")
st.write(f"**Hisse:** {symbol_input}")
if is_helal:
    st.success("**Durum:** HELAL ✅")
else:
    st.error("**Durum:** UYGUN DEĞİL ❌")
st.write(f"**Açıklama:** {helal_msg}")
st.caption("Not: Helal filtre, genel kabul görmüş kriterlere (Katılım Endeksi vb.) göre simüle edilmiştir. Gerçek API bağlandığında KAP verileriyle çekilecektir.")

# Bilgilendirme
st.sidebar.markdown("---")
if is_real_data:
    st.sidebar.success("Sistem iTick API'den canlı veri çekiyor.")
else:
    st.sidebar.warning("Sistem Simülasyon Modunda. Lütfen iTick API anahtarınızı kontrol edin.")
