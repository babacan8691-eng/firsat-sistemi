import json
import re
import time
import threading
from collections import deque
from datetime import datetime, timezone

import pandas as pd
import streamlit as st
import websocket


st.set_page_config(
    page_title="NASDAQ Mikro Piyasa Analizi",
    page_icon="📊",
    layout="wide"
)

st.title("NASDAQ | Gerçek Zamanlı Veri Analiz Motoru")
st.caption("Alpaca IEX · WebSocket · Matematiksel Mikro Piyasa Ölçümleri")


# --------------------------------------------------
# 1. VERİ AKIŞI
# --------------------------------------------------

class MarketStream:

    def __init__(self, api_key, api_secret, symbols):
        self.api_key = api_key
        self.api_secret = api_secret
        self.symbols = symbols

        self.lock = threading.RLock()
        self.stop_event = threading.Event()
        self.ws = None
        self.thread = None

        self.status = "Başlatılmadı"
        self.error = ""
        self.event_count = 0

        self.data = {
            symbol: {
                "trade_price": None,
                "trade_size": None,
                "trade_time": None,
                "quote_bid": None,
                "quote_ask": None,
                "bid_size": None,
                "ask_size": None,
                "quote_time": None,
                "received_at": None,
                "trades": deque()
            }
            for symbol in symbols
        }

    def start(self):
        if self.thread and self.thread.is_alive():
            return

        self.stop_event.clear()
        self.thread = threading.Thread(
            target=self.run,
            daemon=True
        )
        self.thread.start()

    def stop(self):
        self.stop_event.set()

        if self.ws:
            try:
                self.ws.close()
            except Exception:
                pass

        with self.lock:
            self.status = "Durduruldu"

    def on_open(self, ws):
        with self.lock:
            self.status = "Kimlik doğrulaması yapılıyor"

        ws.send(json.dumps({
            "action": "auth",
            "key": self.api_key,
            "secret": self.api_secret
        }))

    def on_message(self, ws, message):

        try:
            messages = json.loads(message)

            if isinstance(messages, dict):
                messages = [messages]

            for item in messages:

                msg_type = item.get("T")

                if msg_type == "success":

                    if item.get("msg") == "authenticated":

                        ws.send(json.dumps({
                            "action": "subscribe",
                            "trades": self.symbols,
                            "quotes": self.symbols
                        }))

                        with self.lock:
                            self.status = "Abonelik gönderildi"

                    continue

                if msg_type == "subscription":
                    with self.lock:
                        self.status = "Veri aboneliği onaylandı"
                    continue

                if msg_type == "error":
                    with self.lock:
                        self.error = str(item)
                        self.status = "API hatası"
                    continue

                symbol = item.get("S")

                if symbol not in self.data:
                    continue

                now = time.time()

                with self.lock:

                    record = self.data[symbol]
                    record["received_at"] = now
                    self.event_count += 1

                    if msg_type == "t":

                        price = float(item["p"])
                        size = int(item["s"])

                        record["trade_price"] = price
                        record["trade_size"] = size
                        record["trade_time"] = item.get("t")

                        record["trades"].append(
                            (now, price, size)
                        )

                    elif msg_type == "q":

                        record["quote_bid"] = float(item["bp"])
                        record["quote_ask"] = float(item["ap"])
                        record["bid_size"] = int(item["bs"])
                        record["ask_size"] = int(item["as"])
                        record["quote_time"] = item.get("t")

        except Exception as exc:
            with self.lock:
                self.error = str(exc)

    def on_error(self, ws, error):
        with self.lock:
            self.error = str(error)
            self.status = "Bağlantı hatası"

    def on_close(self, ws, code, message):
        with self.lock:
            if not self.stop_event.is_set():
                self.status = "Bağlantı kapandı"

    def run(self):

        url = "wss://stream.data.alpaca.markets/v2/iex"
        retry_delay = 2

        while not self.stop_event.is_set():

            try:
                with self.lock:
                    self.status = "Sunucuya bağlanılıyor"

                self.ws = websocket.WebSocketApp(
                    url,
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
                with self.lock:
                    self.error = str(exc)
                    self.status = "Yeniden bağlantı bekleniyor"

            if self.stop_event.is_set():
                break

            self.stop_event.wait(retry_delay)
            retry_delay = min(retry_delay * 2, 30)

        with self.lock:
            self.status = "Durduruldu"

    def snapshot(self):

        now = time.time()
        result = []

        with self.lock:

            for symbol, record in self.data.items():

                trades = record["trades"]

                while trades and now - trades[0][0] > 60:
                    trades.popleft()

                bid = record["quote_bid"]
                ask = record["quote_ask"]
                bid_size = record["bid_size"]
                ask_size = record["ask_size"]

                mid = None
                spread = None
                imbalance = None

                if bid is not None and ask is not None:

                    if bid > 0 and ask >= bid:

                        mid = (bid + ask) / 2

                        if mid > 0:
                            spread = (
                                (ask - bid) / mid
                            ) * 10000

                if (
                    bid_size is not None
                    and ask_size is not None
                    and bid_size + ask_size > 0
                ):

                    imbalance = (
                        (bid_size - ask_size)
                        / (bid_size + ask_size)
                    )

                price_change = None

                if len(trades) >= 2:

                    first_price = trades[0][1]
                    last_price = trades[-1][1]

                    if first_price > 0:
                        price_change = (
                            (last_price - first_price)
                            / first_price
                        ) * 10000

                result.append({

                    "Sembol": symbol,
                    "Son İşlem": record["trade_price"],
                    "İşlem Adedi": record["trade_size"],
                    "Bid": bid,
                    "Ask": ask,
                    "Spread (bps)": spread,
                    "Kotasyon Dengesizliği": imbalance,
                    "60sn İşlem Sayısı": len(trades),
                    "60sn Hacim": sum(
                        trade[2] for trade in trades
                    ),
                    "60sn Fiyat Değişimi (bps)": price_change,
                    "Veri Yaşı (sn)": (
                        round(now - record["received_at"], 2)
                        if record["received_at"]
                        else None
                    ),
                    "Son İşlem Zamanı": record["trade_time"]
                })

        return result


# --------------------------------------------------
# 2. API PANELİ
# --------------------------------------------------

st.sidebar.header("API Bağlantısı")

api_key = st.sidebar.text_input(
    "Alpaca API Key",
    type="password",
    placeholder="API Key gir"
)

api_secret = st.sidebar.text_input(
    "Alpaca Secret Key",
    type="password",
    placeholder="Secret Key gir"
)

symbols_input = st.sidebar.text_input(
    "NASDAQ / ABD Hisse Sembolleri",
    value="AAPL,MSFT,NVDA,AMZN,GOOGL,TSLA,META,AMD,AVGO,COST"
)

symbols = list(dict.fromkeys(
    s.strip().upper()
    for s in symbols_input.split(",")
    if s.strip()
))

valid_symbols = (
    len(symbols) > 0
    and len(symbols) <= 30
    and all(re.fullmatch(r"[A-Z0-9.-]+", s) for s in symbols)
)

if not valid_symbols:
    st.sidebar.error("Sembol listesi geçersiz. En fazla 30 sembol gir.")
    
if len(symbols) > 30:
    st.sidebar.error("Ücretsiz plan sınırı 30 semboldür.")


# --------------------------------------------------
# 3. BAĞLANTI KONTROLLERİ
# --------------------------------------------------

if "market_stream" not in st.session_state:
    st.session_state.market_stream = None

worker = st.session_state.market_stream

col1, col2 = st.sidebar.columns(2)

with col1:
    start_clicked = st.button(
        "BAŞLAT",
        use_container_width=True
    )

with col2:
    stop_clicked = st.button(
        "DURDUR",
        use_container_width=True
    )

if start_clicked:

    if not api_key or not api_secret:
        st.sidebar.error("API bilgilerini gir.")

    elif not valid_symbols:
        st.sidebar.error("Sembol listesini kontrol et.")

    else:
        if worker:
            worker.stop()

        worker = MarketStream(
            api_key,
            api_secret,
            symbols
        )

        st.session_state.market_stream = worker
        worker.start()

if stop_clicked:

    if worker:
        worker.stop()


# --------------------------------------------------
# 4. CANLI ANALİZ PANELİ
# --------------------------------------------------

worker = st.session_state.market_stream

if worker:

    st_autorefresh_available = True

    try:
        from streamlit_autorefresh import st_autorefresh
        st_autorefresh(interval=1000, key="market_refresh")
    except ImportError:
        st_autorefresh_available = False

    st.subheader("Bağlantı Durumu")

    with worker.lock:
        current_status = worker.status
        current_error = worker.error
        event_count = worker.event_count

    st.write("Durum:", current_status)

    if current_error:
        st.error(current_error)

    st.metric("Alınan Veri Mesajı", event_count)

    rows = worker.snapshot()

    if rows:

        df = pd.DataFrame(rows)

        st.subheader("Gerçek Zamanlı Piyasa Ölçümleri")

        st.dataframe(
            df,
            use_container_width=True,
            hide_index=True
        )

        st.subheader("Sembol Bazlı Detay")

        selected = st.selectbox(
            "Hisse seç",
            symbols
        )

        selected_row = df[
            df["Sembol"] == selected
        ]

        if not selected_row.empty:

            row = selected_row.iloc[0]

            a, b, c = st.columns(3)

            a.metric(
                "Son İşlem",
                str(row["Son İşlem"])
            )

            b.metric(
                "Spread (bps)",
                str(row["Spread (bps)"])
            )

            c.metric(
                "Kotasyon Dengesizliği",
                str(row["Kotasyon Dengesizliği"])
            )

            st.write(
                "Son 60 saniye işlem sayısı:",
                row["60sn İşlem Sayısı"]
            )

            st.write(
                "Son 60 saniye hacim:",
                row["60sn Hacim"]
            )

            st.write(
                "Son 60 saniye fiyat değişimi (bps):",
                row["60sn Fiyat Değişimi (bps)"]
            )

    st.caption(
        "Veri kaynağı: Alpaca IEX. "
        "IEX verisi tüm ABD piyasasını temsil etmez."
    )

else:

    st.info(
        "Henüz bağlantı başlatılmadı. "
        "API bilgilerini girip BAŞLAT düğmesine bas."
    )


# --------------------------------------------------
# 5. VERİ KALİTESİ UYARISI
# --------------------------------------------------

st.divider()

st.subheader("Veri Kalitesi")

st.write(
    "Bu sürüm gerçek veri akışını, mesaj sayısını, "
    "kotasyon dengesini ve veri yaşını izler."
)

st.warning(
    "Veri akışı gelmemesi sıfır fiyat anlamına gelmez. "
    "Eksik veriler boş bırakılır. IEX kapsamı dışındaki "
    "işlemler bu sistemde görünmez."
)

st.caption(
    "Bu uygulama veri izleme ve araştırma içindir. "
    "Otomatik emir göndermez."
        )
            
