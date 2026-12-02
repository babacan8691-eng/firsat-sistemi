import streamlit as st
import yfinance as yf
import pandas as pd
import numpy as np
import plotly.graph_objects as go
from sklearn.ensemble import RandomForestClassifier
from sklearn.model_selection import train_test_split
from sklearn.metrics import accuracy_score
import ta

# Sayfa Ayarları
st.set_page_config(page_title="AI Trading System", layout="wide", page_icon="📈")
st.title("📈 Nasdaq & BIST Yapay Zeka Destekli Analiz Sistemi")

# Kullanıcıdan Hisse Seçimi
st.sidebar.header("Piyasa ve Hisse Seçimi")
market = st.sidebar.selectbox("Piyasa Seçin", ["Nasdaq (ABD)", "BIST (Türkiye)"])

if market == "Nasdaq (ABD)":
    ticker_input = st.sidebar.text_input("Hisse Kodu (Örn: AAPL, MSFT, TSLA)", value="AAPL").upper()
    ticker = ticker_input
else:
    ticker_input = st.sidebar.text_input("Hisse Kodu (Örn: THYAO, ASELS, GARAN)", value="THYAO").upper()
    ticker = f"{ticker_input}.IS" # BIST hisseleri Yahoo Finance'te .IS uzantısı ile çalışır

# Veri Çekme Fonksiyonu
@st.cache_data
def get_data(symbol, period="2y"):
    try:
        df = yf.download(symbol, period=period, interval="1d", progress=False)
        if isinstance(df.columns, pd.MultiIndex):
            df.columns = df.columns.get_level_values(0)
        return df
    except Exception as e:
        return None

if st.sidebar.button("Analiz Et"):
    with st.spinner("Veriler çekiliyor ve Yapay Zeka modeli eğitiliyor..."):
        df = get_data(ticker)
        
        if df is None or df.empty:
            st.error("Veri çekilemedi. Lütfen hisse kodunu kontrol edin.")
        else:
            # --- 1. TEKNİK GÖSTERGELERİ EKLEME ---
            df['SMA_10'] = ta.trend.sma_indicator(df['Close'], window=10)
            df['SMA_50'] = ta.trend.sma_indicator(df['Close'], window=50)
            df['RSI'] = ta.momentum.rsi(df['Close'], window=14)
            macd = ta.trend.MACD(df['Close'])
            df['MACD'] = macd.macd()
            df['MACD_Signal'] = macd.macd_signal()
            
            # --- 2. YAPAY ZEKA (MAKİNE ÖĞRENMESİ) MODELİ ---
            # Hedef değişken: Yarın fiyat bugünden yüksek mi olacak? (1: Evet, 0: Hayır)
            df['Target'] = np.where(df['Close'].shift(-1) > df['Close'], 1, 0)
            
            # Özellikler (Features)
            features = ['SMA_10', 'SMA_50', 'RSI', 'MACD', 'MACD_Signal', 'Volume']
            
            # Temizlik (NaN değerleri at)
            model_df = df.dropna().copy()
            
            if len(model_df) > 50:
                X = model_df[features]
                y = model_df['Target']
                
                # Train/Test Split
                X_train, X_test, y_train, y_test = train_test_split(X, y, test_size=0.2, shuffle=False)
                
                # Modeli Eğit
                model = RandomForestClassifier(n_estimators=100, max_depth=5, random_state=42)
                model.fit(X_train, y_train)
                
                # Test Başarısı (Backtest)
                predictions = model.predict(X_test)
                accuracy = accuracy_score(y_test, predictions)
                
                # Gelecek Tahmini (Bugünün verisiyle)
                last_data = X.iloc[-1:]
                future_pred = model.predict(last_data)[0]
                prob = model.predict_proba(last_data)[0]
                
                # --- 3. ARAYÜZ TASARIMI ---
                st.subheader(f"{ticker} - Fiyat Grafiği ve Göstergeler")
                
                # Fiyat Grafiği
                fig = go.Figure()
                fig.add_trace(go.Candlestick(x=df.index, open=df['Open'], high=df['High'],
                                             low=df['Low'], close=df['Close'], name='Fiyat'))
                fig.add_trace(go.Scatter(x=df.index, y=df['SMA_10'], line=dict(color='orange', width=1), name='SMA 10'))
                fig.add_trace(go.Scatter(x=df.index, y=df['SMA_50'], line=dict(color='blue', width=1), name='SMA 50'))
                fig.update_layout(height=500, template="plotly_dark", xaxis_rangeslider_visible=False)
                st.plotly_chart(fig, use_container_width=True)
                
                # AI Tahmin Sonuçları
                col1, col2, col3 = st.columns(3)
                
                with col1:
                    st.metric(label="Model Test Başarısı (Backtest)", value=f"%{accuracy*100:.2f}")
                with col2:
                    st.metric(label="Yapay Zeka Yön Tahmini", value="YUKARI ⬆️" if future_pred == 1 else "AŞAĞI ⬇️")
                with col3:
                    st.metric(label="Tahmin Güven Oranı", value=f"%{max(prob)*100:.2f}")
                    
                st.warning("⚠️ **Yasal Uyarı ve Gerçeklik:** Bu sistem geçmiş verilerle eğitilmiştir. Test başarısı (örn: %55-60) geçmiş dönemi yansıtır. Hiçbir yapay zeka modeli geleceği %90 doğrulukla bilemez. Bu bir yatırım tavsiyesi değildir.")
                
            else:
                st.error("Modeli eğitmek için yeterli geçmiş veri bulunamadı.")
