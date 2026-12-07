
import json
import time
import re
import hashlib
import threading
from collections import deque

import pandas as pd
import streamlit as st
import websocket

from streamlit_autorefresh import st_autorefresh


st.set_page_config(
    page_title="NASDAQ Mikro Piyasa Analizi",
    page_icon="📊",
    layout="wide"
)


# ==================================================
# 1. WEBSOCKET YÖNETİCİSİ
# ==================================================

class MarketStream:

    def __init__(self):

        self.lock = threading.RLock()
        self.stop_event = threading.Event()

        self.thread = None
        self.ws = None

        self.api_key = None
        self.api_secret = None
        self.symbols = []

        self.status = "Bağlantı bekleniyor"
        self.error = ""
        self.event_count = 0
        self.authenticated = False
        self.subscribed = False

        self.data = {}

    def start(self, api_key, api_secret, symbols):

        with self.lock:

            if self.thread and self.thread.is_alive():
                return False, "Mevcut bağlantı zaten çalışıyor."

            self.api_key = api_key
            self.api_secret = api_secret
            self.symbols = symbols

            self.stop_event = threading.Event()

            self.data = {
                symbol: {
                    "price": None,
                    "size": None,
                    "trade_time": None,
                    "bid": None,
                    "ask": None,
                    "bid_size": None,
                    "ask_size": None,
                    "quote_time": None,
                    "received_at": None,
                    "trades": deque()
                }
                for symbol in symbols
            }

            self.status = "Bağlanıyor"
            self.error = ""
            self.event_count = 0
            self.authenticated = False
            self.subscribed = False

            self.thread = threading.Thread(
                target=self.run,
                daemon=True
            )

            self.thread.start()

            return True, "Bağlantı başlatıldı."

    def stop(self):

        self.stop_event.set()

        ws = self.ws

        if ws:
            try:
                ws.close()
            except Exception:
                pass

        thread = self.thread

        if thread and thread.is_alive():
            thread.join(timeout=3)

        with self.lock:
            self.status = "Durduruldu"
            self.authenticated = False
            self.subscribed = False

    def on_open(self, ws):

        with self.lock:
            self.status = "Kimlik doğrulanıyor"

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

                # Bağlantı mesajı
                if msg_type == "success":

                    msg = item.get("msg")

                    if msg == "authenticated":

                        with self.lock:
                            self.authenticated = True
                            self.status = "Kimlik doğrulandı"

                        ws.send(json.dumps({
                            "action": "subscribe",
                            "trades": self.symbols,
                            "quotes": self.symbols
                        }))

                    elif msg == "connected":

                        with self.lock:
                            self.status = "Sunucuya bağlandı"

                    continue

                # Abonelik onayı
                if msg_type == "subscription":

                    with self.lock:
                        self.subscribed = True
                        self.status = "Veri aboneliği onaylandı"

                    continue

                # Sunucu hatası
                if msg_type == "error":

                    code = item.get("code")
                    message_text = item.get("msg", "Bilinmeyen hata")

                    with self.lock:

                        self.error = (
                            f"Alpaca hata {code}: {message_text}"
                        )

                        self.status = "Bağlantı hatası"

                    if code == 406:
                        self.stop_event.set()

                    continue

                symbol = item.get("S")

                if symbol not in self.data:
                    continue

                now = time.time()

                with self.lock:

                    record = self.data[symbol]

                    record["received_at"] = now
                    self.event_count += 1

                    # Gerçek işlem verisi
                    if msg_type == "t":

                        price = float(item["p"])
                        size = int(item["s"])

                        record["price"] = price
                        record["size"] = size
                        record["trade_time"] = item.get("t")

                        record["trades"].append(
                            (now, price, size)
                        )

                    # Gerçek alış-satış kotasyonu
                    elif msg_type == "q":

                        record["bid"] = float(item["bp"])
                        record["ask"] = float(item["ap"])

                        record["bid_size"] = int(item["bs"])
                        record["ask_size"] = int(item["as"])

                        record["quote_time"] = item.get("t")

        except Exception as exc:

            with self.lock:
                self.error = str(exc)

    def on_error(self, ws, error):

        with self.lock:

            if not self.stop_event.is_set():
                self.error = str(error)
                self.status = "Ağ bağlantısı hatası"

    def on_close(self, ws, code, message):

        with self.lock:

            if not self.stop_event.is_set():
                self.status = "Bağlantı kapandı"

    def run(self):

        url = "wss://stream.data.alpaca.markets/v2/iex"

        retry_delay = 3

        while not self.stop_event.is_set():

            try:

                with self.lock:
                    self.status = "Alpaca sunucusuna bağlanılıyor"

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
                    self.status = "Bağlantı kesildi"

            if self.stop_event.is_set():
                break

            # Ağ kopmasında kontrollü yeniden bağlanma.
            # 406 hatasında yeniden bağlanma yapılmaz.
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

                while (
                    trades
                    and now - trades[0][0] > 60
                ):
                    trades.popleft()

                bid = record["bid"]
                ask = record["ask"]

                imbalance = None
                spread = None
                midpoint = None

                if (
                    bid is not None
                    and ask is not None
                    and bid > 0
                    and ask >= bid
                ):

                    midpoint = (bid + ask) / 2

                    if midpoint > 0:

                        spread = (
                            (ask - bid) / midpoint
                        ) * 10000

                bs = record["bid_size"]
                ass = record["ask_size"]

                if (
                    bs is not None
                    and ass is not None
                    and bs + ass > 0
                ):

                    imbalance = (
                        (bs - ass) / (bs + ass)
                    )

                price_change = None

                if len(trades) >= 2:

                    first = trades[0][1]
                    last = trades[-1][1]

                    if first > 0:

                        price_change = (
                            (last - first) / first
                        ) * 10000

                data_age = None

                if record["received_at"]:

                    data_age = round(
                        now - record["received_at"],
                        2
                    )

                result.append({

                    "Sembol": symbol,
                    "Son İşlem": record["price"],
                    "İşlem Miktarı": record["size"],
                    "Bid": bid,
                    "Ask": ask,
                    "Bid Miktarı": bs,
                    "Ask Miktarı": ass,
                    "Spread (bps)": spread,
                    "Kotasyon Dengesizliği": imbalance,
                    "60sn İşlem Sayısı": len(trades),

                    "60sn Hacim": sum(
                        x[2] for x in trades
                    ),

                    "60sn Fiyat Değişimi (bps)": price_change,
                    "Veri Yaşı (sn)": data_age,
                    "Son İşlem Zamanı": record["trade_time"]
                })

        return result


# ==================================================
# 2. TEK HESAP İÇİN TEK YÖNETİCİ
# ==================================================

@st.cache_resource
def get_manager(account_fingerprint):

    return MarketStream()


# ==================================================
# 3. PANEL
# ==================================================

st.title("NASDAQ | Gerçek Zamanlı Analiz Motoru")

st.caption(
    "Alpaca IEX | WebSocket | Mikro Piyasa Ölçümleri"
)

st.sidebar.header("API Bağlantısı")

api_key = st.sidebar.text_input(
    "Alpaca API Key",
    type="password"
)

api_secret = st.sidebar.text_input(
    "Alpaca Secret Key",
    type="password"
)

symbols_input = st.sidebar.text_input(
    "Hisse Sembolleri",
    value="AAPL,MSFT,NVDA,AMZN,GOOGL,TSLA,META,AMD,AVGO,COST"
)

symbols = list(dict.fromkeys(
    x.strip().upper()
    for x in symbols_input.split(",")
    if x.strip()
))

valid_symbols = (
    1 <= len(symbols) <= 30
    and all(
        re.fullmatch(r"[A-Z0-9.-]+", x)
        for x in symbols
    )
)

if not valid_symbols:

    st.sidebar.error(
        "Geçersiz sembol listesi. En fazla 30 sembol."
    )


# ==================================================
# 4. BAŞLAT / DURDUR
# ==================================================

if "active_manager" not in st.session_state:
    st.session_state.active_manager = None

manager = st.session_state.active_manager

start_clicked = st.sidebar.button(
    "BAĞLANTIYI BAŞLAT",
    width="stretch"
)

stop_clicked = st.sidebar.button(
    "BAĞLANTIYI DURDUR",
    width="stretch"
)

if start_clicked:

    if not api_key or not api_secret:

        st.sidebar.error("API bilgilerini gir.")

    elif not valid_symbols:

        st.sidebar.error("Sembol listesini kontrol et.")

    else:

        fingerprint = hashlib.sha256(
            api_key.encode()
        ).hexdigest()

        new_manager = get_manager(fingerprint)

        if manager and manager is not new_manager:
            manager.stop()

        success, message = new_manager.start(
            api_key,
            api_secret,
            symbols
        )

        st.session_state.active_manager = new_manager

        if success:
            st.sidebar.success(message)
        else:
            st.sidebar.warning(message)

if stop_clicked:

    if manager:

        manager.stop()

        st.sidebar.success(
            "Bağlantı durduruldu."
        )


# ==================================================
# 5. CANLI VERİ GÖSTERİMİ
# ==================================================

manager = st.session_state.active_manager

if manager:

    if manager.thread and manager.thread.is_alive():

        st_autorefresh(
            interval=1000,
            key="live_refresh"
        )

    with manager.lock:

        status = manager.status
        error = manager.error
        event_count = manager.event_count
        authenticated = manager.authenticated
        subscribed = manager.subscribed

    st.subheader("Bağlantı Durumu")

    st.write("Sunucu:", status)

    st.write(
        "Kimlik doğrulaması:",
        "Başarılı" if authenticated else "Bekleniyor"
    )

    st.write(
        "Abonelik:",
        "Onaylandı" if subscribed else "Bekleniyor"
    )

    if error:
        st.error(error)

    st.metric(
        "Alınan Gerçek Veri Mesajı",
        event_count
    )

    rows = manager.snapshot()

    df = pd.DataFrame(rows)

    st.subheader("Gerçek Zamanlı Piyasa Ölçümleri")

    st.dataframe(
        df,
        width="stretch",
        hide_index=True
    )

    st.subheader("Sembol Bazlı Analiz")

    selected = st.selectbox(
        "Hisse seç",
        symbols
    )

    selected_row = df[
        df["Sembol"] == selected
    ]

    if not selected_row.empty:

        row = selected_row.iloc[0]

        c1, c2, c3 = st.columns(3)

        c1.metric(
            "Son İşlem Fiyatı",
            str(row["Son İşlem"])
        )

        c2.metric(
            "Spread (bps)",
            str(row["Spread (bps)"])
        )

        c3.metric(
            "Kotasyon Dengesizliği",
            str(row["Kotasyon Dengesizliği"])
        )

        c4, c5, c6 = st.columns(3)

        c4.metric(
            "60sn İşlem Sayısı",
            row["60sn İşlem Sayısı"]
        )

        c5.metric(
            "60sn Hacim",
            row["60sn Hacim"]
        )

        c6.metric(
            "Veri Yaşı (sn)",
            str(row["Veri Yaşı (sn)"])
        )

else:

    st.info(
        "API bilgilerini girip bağlantıyı başlat."
    )


# ==================================================
# 6. VERİ KALİTESİ
# ==================================================

st.divider()

st.subheader("Veri Kalitesi Kontrolü")

st.write(
    "Kaynak: Alpaca IEX"
)

st.write(
    "IEX verileri tüm ABD borsalarının toplam işlem "
    "hacmini temsil etmez."
)

st.warning(
    "Veri gelmediğinde eski fiyat canlı fiyat olarak "
    "kullanılmaz. Boş veriler None olarak gösterilir."
)

st.caption(
    "Bu uygulama yalnızca piyasa verisi izler. "
    "Otomatik işlem veya emir göndermez."
        )
                        
