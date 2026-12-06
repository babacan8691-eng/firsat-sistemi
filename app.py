import os
import json
import time
import threading
from collections import deque, defaultdict

import streamlit as st
import pandas as pd
import numpy as np
import plotly.graph_objects as go
import websocket


# ==========================================
# 1. AYARLAR
# ==========================================

st.set_page_config(
    page_title="NASDAQ REAL-TIME ANALYTICS",
    page_icon="📊",
    layout="wide"
)

SYMBOLS = [
    "AAPL", "MSFT", "NVDA", "AMZN", "META",
    "GOOGL", "AVGO", "TSLA", "COST", "NFLX"
]

WS_URL = "wss://stream.data.alpaca.markets/v2/iex"

MAX_RECORDS = 5000
WINDOW = 100

API_KEY = (
    st.secrets.get("ALPACA_API_KEY", "")
    if hasattr(st, "secrets")
    else ""
) or os.getenv("ALPACA_API_KEY", "")

API_SECRET = (
    st.secrets.get("ALPACA_API_SECRET", "")
    if hasattr(st, "secrets")
    else ""
) or os.getenv("ALPACA_API_SECRET", "")


# ==========================================
# 2. GERÇEK VERİ MOTORU
# ==========================================

class MarketEngine:

    def __init__(self, symbols):

        self.symbols = symbols
        self.lock = threading.RLock()

        self.trades = defaultdict(
            lambda: deque(maxlen=MAX_RECORDS)
        )

        self.quotes = defaultdict(
            lambda: deque(maxlen=MAX_RECORDS)
        )

        self.status = "BAĞLANTI BEKLİYOR"
        self.last_message = None
        self.error = None
        self.ws = None
        self.thread = None
        self.running = False

        self.message_count = 0

    def on_open(self, ws):

        ws.send(json.dumps({
            "action": "auth",
            "key": API_KEY,
            "secret": API_SECRET
        }))

    def on_message(self, ws, message):

        try:
            data = json.loads(message)

            if isinstance(data, dict):
                data = [data]

            with self.lock:

                for item in data:

                    event = item.get("T")

                    if event == "success":

                        msg = item.get("msg", "")

                        if msg == "authenticated":
                            self.status = "KİMLİK DOĞRULANDI"

                        elif msg == "subscribed":
                            self.status = "ABONELİK AKTİF"

                    elif event == "error":

                        self.error = item.get("msg", "API HATASI")
                        self.status = "HATA"

                    elif event == "t":

                        symbol = item.get("S")

                        if symbol not in self.symbols:
                            continue

                        record = {
                            "timestamp": pd.to_datetime(
                                item["t"], utc=True
                            ),
                            "price": float(item["p"]),
                            "size": float(item["s"]),
                            "exchange": item.get("x"),
                            "conditions": item.get("c", [])
                        }

                        self.trades[symbol].append(record)

                        self.message_count += 1
                        self.last_message = time.time()

                    elif event == "q":

                        symbol = item.get("S")

                        if symbol not in self.symbols:
                            continue

                        record = {
                            "timestamp": pd.to_datetime(
                                item["t"], utc=True
                            ),
                            "bid": float(item["bp"]),
                            "ask": float(item["ap"]),
                            "bid_size": float(item["bs"]),
                            "ask_size": float(item["as"])
                        }

                        self.quotes[symbol].append(record)

                        self.message_count += 1
                        self.last_message = time.time()

        except Exception as exc:

            with self.lock:
                self.error = str(exc)

    def on_error(self, ws, error):

        with self.lock:
            self.error = str(error)
            self.status = "BAĞLANTI HATASI"

    def on_close(self, ws, code, message):

        with self.lock:
            self.status = "BAĞLANTI KAPANDI"

    def connect(self):

        if self.running:
            return

        self.running = True

        self.thread = threading.Thread(
            target=self._run,
            daemon=True
        )

        self.thread.start()

    def _run(self):

        while self.running:

            try:

                self.status = "BAĞLANIYOR"

                self.ws = websocket.WebSocketApp(
                    WS_URL,
                    on_open=self.on_open,
                    on_message=self.on_message,
                    on_error=self.on_error,
                    on_close=self.on_close
                )

                self.ws.run_forever(
                    ping_interval=20,
                    ping_timeout=10
                )

            except Exception as exc:

                self.error = str(exc)

            if self.running:
                self.status = "YENİDEN BAĞLANIYOR"
                time.sleep(5)

    def subscribe(self):

        if self.ws:

            self.ws.send(json.dumps({
                "action": "subscribe",
                "trades": self.symbols,
                "quotes": self.symbols
            }))

    def stop(self):

        self.running = False

        if self.ws:
            self.ws.close()

    def snapshot(self, symbol):

        with self.lock:

            trades = list(self.trades[symbol])
            quotes = list(self.quotes[symbol])

            return trades, quotes


# ==========================================
# 3. MATEMATİKSEL ANALİZ MOTORU
# ==========================================

def calculate_metrics(trades, quotes):

    result = {
        "price": None,
        "spread": None,
        "quote_imbalance": None,
        "trade_volume": 0,
        "trade_count": 0,
        "realized_volatility": None,
        "price_impact": None,
        "volume_surprise": None,
        "price_efficiency": None,
        "ofi": None
    }

    if not trades and not quotes:
        return result

    trade_df = pd.DataFrame(trades)
    quote_df = pd.DataFrame(quotes)

    # Son işlem fiyatı

    if not trade_df.empty:

        result["price"] = trade_df.iloc[-1]["price"]

        result["trade_volume"] = trade_df["size"].sum()

        result["trade_count"] = len(trade_df)

        prices = trade_df["price"].to_numpy()

        if len(prices) > 1:

            returns = np.diff(np.log(prices))

            result["realized_volatility"] = (
                np.sqrt(np.sum(returns ** 2))
            )

            result["price_impact"] = (
                abs(prices[-1] - prices[0])
                / max(trade_df["size"].sum(), 1)
            )

            total_range = abs(prices[-1] - prices[0])

            total_path = np.sum(np.abs(np.diff(prices)))

            result["price_efficiency"] = (
                total_range / total_path
                if total_path > 0 else 0
            )

        # Hacim beklenmedikliği:
        # Son işlem pencerelerindeki hacim dağılımı.

        if len(trade_df) >= 20:

            volume_series = trade_df["size"].tail(100)

            mean_volume = volume_series.mean()
            std_volume = volume_series.std()

            if std_volume > 0:

                result["volume_surprise"] = (
                    volume_series.iloc[-1] - mean_volume
                ) / std_volume

    # Kotasyon ve likidite analizi

    if not quote_df.empty:

        bid = quote_df.iloc[-1]["bid"]
        ask = quote_df.iloc[-1]["ask"]

        bid_size = quote_df.iloc[-1]["bid_size"]
        ask_size = quote_df.iloc[-1]["ask_size"]

        if ask >= bid:

            mid = (bid + ask) / 2

            result["spread"] = (
                ask - bid
            )

            total_size = bid_size + ask_size

            if total_size > 0:

                result["quote_imbalance"] = (
                    bid_size - ask_size
                ) / total_size

        # Order Flow Imbalance:
        # Kotasyon büyüklüğü ve fiyat değişimlerinden türetilir.

        if len(quote_df) >= 2:

            previous = quote_df.iloc[-2]
            current = quote_df.iloc[-1]

            bid_change = 0
            ask_change = 0

            if current["bid"] > previous["bid"]:
                bid_change = current["bid_size"]

            elif current["bid"] < previous["bid"]:
                bid_change = -previous["bid_size"]

            else:
                bid_change = (
                    current["bid_size"] - previous["bid_size"]
                )

            if current["ask"] < previous["ask"]:
                ask_change = current["ask_size"]

            elif current["ask"] > previous["ask"]:
                ask_change = -previous["ask_size"]

            else:
                ask_change = (
                    current["ask_size"] - previous["ask_size"]
                )

            result["ofi"] = bid_change - ask_change

    return result


# ==========================================
# 4. VERİ KALİTESİ
# ==========================================

def data_quality(trades, quotes):

    now = pd.Timestamp.now(tz="UTC")

    trade_age = None
    quote_age = None

    if trades:

        trade_age = (
            now - trades[-1]["timestamp"]
        ).total_seconds()

    if quotes:

        quote_age = (
            now - quotes[-1]["timestamp"]
        ).total_seconds()

    return {
        "trade_age": trade_age,
        "quote_age": quote_age,
        "trade_available": len(trades) > 0,
        "quote_available": len(quotes) > 0,
        "trade_records": len(trades),
        "quote_records": len(quotes)
    }


# ==========================================
# 5. ARAYÜZ
# ==========================================

st.title("NASDAQ REAL-TIME ANALYTICS")

st.caption(
    "IEX gerçek zamanlı veri | "
    "Olay bazlı matematiksel analiz | "
    "Veri kalite kontrolü"
)

if not API_KEY or not API_SECRET:

    st.error(
        "Alpaca API anahtarı bulunamadı. "
        "Streamlit Secrets veya ortam değişkenlerini kontrol edin."
    )

    st.stop()


if "engine" not in st.session_state:

    st.session_state.engine = MarketEngine(SYMBOLS)

engine = st.session_state.engine


# ==========================================
# 6. BAĞLANTI KONTROLÜ
# ==========================================

col1, col2, col3 = st.columns(3)

with col1:

    if st.button("CANLI VERİYİ BAŞLAT"):

        engine.connect()

with col2:

    if st.button("DURDUR"):

        engine.stop()

with col3:

    st.metric("GELEN MESAJ", engine.message_count)


st.write("Bağlantı:", engine.status)

if engine.error:

    st.error(engine.error)


# ==========================================
# 7. SEMBOL ANALİZİ
# ==========================================

selected_symbol = st.selectbox(
    "Analiz edilecek hisse",
    SYMBOLS
)

trades, quotes = engine.snapshot(selected_symbol)

metrics = calculate_metrics(trades, quotes)

quality = data_quality(trades, quotes)


st.divider()

st.subheader(selected_symbol + " | CANLI ANALİZ")


c1, c2, c3, c4 = st.columns(4)

with c1:

    st.metric(
        "SON İŞLEM",
        f"{metrics['price']:.4f}"
        if metrics["price"] is not None else "VERİ YOK"
    )

with c2:

    st.metric(
        "SPREAD",
        f"{metrics['spread']:.6f}"
        if metrics["spread"] is not None else "VERİ YOK"
    )

with c3:

    st.metric(
        "İŞLEM SAYISI",
        metrics["trade_count"]
    )

with c4:

    st.metric(
        "İŞLEM HACMİ",
        f"{metrics['trade_volume']:,.0f}"
    )


# ==========================================
# 8. YENİ MATEMATİKSEL ÖLÇÜMLER
# ==========================================

st.subheader("Matematiksel ölçüm sonuçları")

a, b, c = st.columns(3)

with a:

    st.metric(
        "Kotasyon Dengesizliği",
        f"{metrics['quote_imbalance']:.4f}"
        if metrics["quote_imbalance"] is not None
        else "VERİ YOK"
    )

with b:

    st.metric(
        "Order Flow Imbalance",
        f"{metrics['ofi']:.2f}"
        if metrics["ofi"] is not None
        else "VERİ YOK"
    )

with c:

    st.metric(
        "Gerçekleşen Oynaklık",
        f"{metrics['realized_volatility']:.6f}"
        if metrics["realized_volatility"] is not None
        else "VERİ YOK"
    )


d, e, f = st.columns(3)

with d:

    st.metric(
        "İşlem Etkisi",
        f"{metrics['price_impact']:.8f}"
        if metrics["price_impact"] is not None
        else "VERİ YOK"
    )

with e:

    st.metric(
        "Hacim Sapması",
        f"{metrics['volume_surprise']:.3f}"
        if metrics["volume_surprise"] is not None
        else "VERİ YOK"
    )

with f:

    st.metric(
        "Fiyat Verimliliği",
        f"{metrics['price_efficiency']:.4f}"
        if metrics["price_efficiency"] is not None
        else "VERİ YOK"
    )


# ==========================================
# 9. VERİ KALİTESİ KONTROLÜ
# ==========================================

st.divider()

st.subheader("Veri doğrulama")

q1, q2, q3, q4 = st.columns(4)

with q1:

    st.metric(
        "İşlem verisi",
        "MEVCUT" if quality["trade_available"] else "YOK"
    )

with q2:

    st.metric(
        "Kotasyon verisi",
        "MEVCUT" if quality["quote_available"] else "YOK"
    )

with q3:

    st.metric(
        "Son işlem yaşı",
        f"{quality['trade_age']:.2f} sn"
        if quality["trade_age"] is not None
        else "YOK"
    )

with q4:

    st.metric(
        "Son kotasyon yaşı",
        f"{quality['quote_age']:.2f} sn"
        if quality["quote_age"] is not None
        else "YOK"
    )


# ==========================================
# 10. FİYAT GRAFİĞİ
# ==========================================

if trades:

    df = pd.DataFrame(trades)

    fig = go.Figure()

    fig.add_trace(
        go.Scatter(
            x=df["timestamp"],
            y=df["price"],
            mode="lines",
            name="IEX işlem fiyatı"
        )
    )

    fig.update_layout(
        title="Gerçek IEX işlem fiyatı",
        xaxis_title="Zaman (UTC)",
        yaxis_title="Fiyat (USD)",
        template="plotly_dark",
        height=450
    )

    st.plotly_chart(
        fig,
        use_container_width=True
    )


# ==========================================
# 11. HAM VERİ
# ==========================================

with st.expander("Ham işlem kayıtları"):

    if trades:

        st.dataframe(
            pd.DataFrame(trades),
            use_container_width=True
        )

    else:

        st.info("Henüz işlem verisi alınmadı.")


with st.expander("Ham kotasyon kayıtları"):

    if quotes:

        st.dataframe(
            pd.DataFrame(quotes),
            use_container_width=True
        )

    else:

        st.info("Henüz kotasyon verisi alınmadı.")


# ==========================================
# 12. OTOMATİK YENİLEME
# ==========================================

if engine.running:

    time.sleep(1)
    st.rerun()
