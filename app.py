
import json
import time
import math
import queue
import threading
from collections import defaultdict, deque
from datetime import datetime, timezone

import requests
import pandas as pd
import streamlit as st
import websocket


# =====================================================
# NASDAQ / FINNHUB REAL-TIME RESEARCH ENGINE
# =====================================================

st.set_page_config(
    page_title="Finnhub Market Intelligence",
    page_icon="📊",
    layout="wide"
)

st.title("NASDAQ | Market Intelligence Engine")
st.caption(
    "Finnhub · Real-time US trades · Quantitative market measurements"
)


# =====================================================
# 1. API KEY VALIDATION
# =====================================================

def validate_api_key(api_key):

    try:
        response = requests.get(
            "https://finnhub.io/api/v1/stock/market-status",
            params={"exchange": "US"},
            headers={"X-Finnhub-Token": api_key},
            timeout=12
        )

        if response.status_code == 200:
            result = response.json()

            if "isOpen" in result:
                return True, result

            return False, "API yanıtı beklenen formatta değil."

        if response.status_code == 401:
            return False, "API anahtarı geçersiz veya kabul edilmedi."

        if response.status_code == 403:
            return False, "API erişim izni reddedildi."

        if response.status_code == 429:
            return False, "API istek sınırına ulaşıldı."

        return False, f"HTTP hata kodu: {response.status_code}"

    except requests.RequestException:
        return False, "Finnhub sunucusuna ulaşılamadı."


# =====================================================
# 2. WEBSOCKET WORKER
# =====================================================

class FinnhubStream:

    def __init__(self, api_key, symbols):

        self.api_key = api_key
        self.symbols = symbols

        self.events = queue.Queue(maxsize=20000)

        self.lock = threading.RLock()
        self.stop_event = threading.Event()

        self.thread = None
        self.ws = None

        self.status = "Hazır"
        self.error = ""
        self.message_count = 0
        self.dropped_events = 0

    def publish(self, event):

        try:
            self.events.put_nowait(event)

        except queue.Full:

            with self.lock:
                self.dropped_events += 1

    def on_open(self, ws):

        with self.lock:
            self.status = "WebSocket bağlı"
            self.error = ""

        for symbol in self.symbols:

            ws.send(json.dumps({
                "type": "subscribe",
                "symbol": symbol
            }))

    def on_message(self, ws, message):

        try:

            payload = json.loads(message)

            if payload.get("type") == "trade":

                received_at = time.time()

                for trade in payload.get("data", []):

                    event = {
                        "symbol": trade.get("s"),
                        "price": float(trade["p"]),
                        "volume": float(trade["v"]),
                        "exchange_time": int(trade["t"]),
                        "received_at": received_at,
                        "conditions": trade.get("c", [])
                    }

                    self.publish(event)

                    with self.lock:
                        self.message_count += 1

            elif payload.get("type") == "ping":
                pass

        except Exception:

            with self.lock:
                self.error = "Gelen mesaj işlenemedi."

    def on_error(self, ws, error):

        with self.lock:
            self.status = "Bağlantı hatası"
            self.error = "WebSocket bağlantısı hata verdi."

    def on_close(self, ws, code, message):

        with self.lock:

            if not self.stop_event.is_set():
                self.status = "Bağlantı kapandı"

    def run(self):

        url = (
            "wss://ws.finnhub.io/?token="
            + self.api_key
        )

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

            except Exception:

                with self.lock:
                    self.status = "Yeniden bağlantı bekleniyor"

            if self.stop_event.is_set():
                break

            self.stop_event.wait(retry_delay)

            retry_delay = min(
                retry_delay * 2,
                30
            )

        with self.lock:
            self.status = "Durduruldu"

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


# =====================================================
# 3. SESSION STATE
# =====================================================

if "finnhub_worker" not in st.session_state:
    st.session_state.finnhub_worker = None

if "market_history" not in st.session_state:
    st.session_state.market_history = defaultdict(
        lambda: deque(maxlen=20000)
    )

if "market_status" not in st.session_state:
    st.session_state.market_status = None

if "api_validated" not in st.session_state:
    st.session_state.api_validated = False


# =====================================================
# 4. SIDEBAR
# =====================================================

st.sidebar.title("Veri Merkezi")

api_key = st.sidebar.text_input(
    "Finnhub API Key",
    type="password",
    placeholder="API anahtarını gir"
)

symbols_input = st.sidebar.text_input(
    "Hisse sembolleri",
    value="AAPL,MSFT,NVDA,AMZN,GOOGL,TSLA,META,AMD,AVGO,COST"
)

symbols = list(dict.fromkeys(
    x.strip().upper()
    for x in symbols_input.split(",")
    if x.strip()
))

valid_symbols = (
    1 <= len(symbols) <= 50
    and all(
        x.replace(".", "").replace("-", "").isalnum()
        for x in symbols
    )
)

st.sidebar.caption(
    "Yalnızca US hisse sembolleri kullanın. "
    "Sembol abonelik sınırını hesabınızın planından doğrulayın."
)

if not valid_symbols:
    st.sidebar.error("Sembol listesi geçersiz.")


# =====================================================
# 5. START / STOP
# =====================================================

start_button = st.sidebar.button(
    "API DOĞRULA VE BAŞLAT",
    use_container_width=True
)

stop_button = st.sidebar.button(
    "BAĞLANTIYI DURDUR",
    use_container_width=True
)

if start_button:

    if not api_key:
        st.sidebar.error("API Key girilmedi.")

    elif not valid_symbols:
        st.sidebar.error("Sembol listesini kontrol edin.")

    else:

        with st.spinner("API anahtarı doğrulanıyor..."):

            valid, result = validate_api_key(api_key)

        if valid:

            old_worker = st.session_state.finnhub_worker

            if old_worker:
                old_worker.stop()

            st.session_state.market_history = defaultdict(
                lambda: deque(maxlen=20000)
            )

            worker = FinnhubStream(
                api_key,
                symbols
            )

            st.session_state.finnhub_worker = worker
            st.session_state.market_status = result
            st.session_state.api_validated = True

            worker.start()

            st.sidebar.success("API doğrulandı.")

        else:

            st.session_state.api_validated = False
            st.sidebar.error(result)


if stop_button:

    worker = st.session_state.finnhub_worker

    if worker:
        worker.stop()


# =====================================================
# 6. LIVE DATA PROCESSING
# =====================================================

worker = st.session_state.finnhub_worker

if worker:

    try:

        from streamlit_autorefresh import st_autorefresh

        st_autorefresh(
            interval=1000,
            key="finnhub_refresh"
        )

    except ImportError:
        st.warning("Otomatik yenileme kütüphanesi eksik.")

    history = st.session_state.market_history

    # Gelen mesajları ana Streamlit iş parçacığında işle.

    while True:

        try:
            event = worker.events.get_nowait()

        except queue.Empty:
            break

        symbol = event["symbol"]

        if symbol in symbols:
            history[symbol].append(event)


    # =================================================
    # 7. QUANTITATIVE MEASUREMENTS
    # =================================================

    def calculate_metrics(symbol, records):

        now = time.time()

        recent = [
            x for x in records
            if now - x["received_at"] <= 60
        ]

        if not recent:
            return None

        prices = [x["price"] for x in recent]
        volumes = [x["volume"] for x in recent]

        total_volume = sum(volumes)
        trade_count = len(recent)

        weighted_price = (
            sum(
                x["price"] * x["volume"]
                for x in recent
            ) / total_volume
            if total_volume > 0
            else None
        )

        first_price = prices[0]
        last_price = prices[-1]

        change_bps = (
            (last_price / first_price - 1) * 10000
            if first_price > 0
            else None
        )

        returns = []

        for i in range(1, len(prices)):

            if prices[i - 1] > 0 and prices[i] > 0:

                returns.append(
                    math.log(prices[i] / prices[i - 1])
                    * 10000
                )

        realized_volatility = (
            math.sqrt(sum(x * x for x in returns))
            if returns
            else None
        )

        avg_trade_size = (
            total_volume / trade_count
            if trade_count > 0
            else None
        )

        latest = recent[-1]

        estimated_timestamp_difference = (
            latest["received_at"]
            - latest["exchange_time"] / 1000
        )

        return {

            "Sembol": symbol,

            "Son fiyat": last_price,

            "Son işlem miktarı": volumes[-1],

            "60sn işlem sayısı": trade_count,

            "60sn toplam hacim": total_volume,

            "60sn hacim hızı": total_volume / 60,

            "Ortalama işlem miktarı": avg_trade_size,

            "İşlem VWAP": weighted_price,

            "Net fiyat değişimi (bps)": change_bps,

            "Gerçekleşen oynaklık (bps)": realized_volatility,

            "Son mesajın tahmini zaman farkı (sn)": (
                round(estimated_timestamp_difference, 3)
            ),

            "Son işlem zamanı UTC": datetime.fromtimestamp(
                latest["exchange_time"] / 1000,
                tz=timezone.utc
            ).strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]

        }


    rows = []

    for symbol in symbols:

        result = calculate_metrics(
            symbol,
            history[symbol]
        )

        if result:
            rows.append(result)


    # =================================================
    # 8. CONNECTION STATUS
    # =================================================

    st.subheader("Bağlantı ve Veri Durumu")

    with worker.lock:

        status = worker.status
        error = worker.error
        message_count = worker.message_count
        dropped = worker.dropped_events

    c1, c2, c3 = st.columns(3)

    c1.metric("Bağlantı", status)

    c2.metric(
        "Alınan işlem mesajı",
        message_count
    )

    c3.metric(
        "Kuyrukta kaybolan kayıt",
        dropped
    )

    if error:
        st.warning(error)

    market_status = st.session_state.market_status

    if market_status:

        st.write(
            "ABD piyasası durumu:",
            "Açık" if market_status["isOpen"] else "Kapalı"
        )

        st.caption(
            "Piyasa durumu API doğrulama anındaki bilgidir."
        )


    # =================================================
    # 9. LIVE ANALYSIS TABLE
    # =================================================

    st.divider()

    st.subheader("Gerçek Zamanlı Ölçüm Tablosu")

    if rows:

        df = pd.DataFrame(rows)

        st.dataframe(
            df,
            use_container_width=True,
            hide_index=True
        )

        st.subheader("Sembol Detayı")

        selected = st.selectbox(
            "Analiz edilecek sembol",
            symbols
        )

        selected_data = next(
            (
                row for row in rows
                if row["Sembol"] == selected
            ),
            None
        )

        if selected_data:

            a, b, c = st.columns(3)

            a.metric(
                "Son fiyat",
                f"${selected_data['Son fiyat']:.4f}"
            )

            b.metric(
                "60 saniyelik hacim",
                f"{selected_data['60sn toplam hacim']:,.0f}"
            )

            c.metric(
                "Net değişim",
                (
                    f"{selected_data['Net fiyat değişimi (bps)']:.2f} bps"
                    if selected_data["Net fiyat değişimi (bps)"] is not None
                    else "Hesaplanamadı"
                )
            )

            st.write(
                "İşlem VWAP:",
                selected_data["İşlem VWAP"]
            )

            st.write(
                "Gerçekleşen oynaklık:",
                selected_data["Gerçekleşen oynaklık (bps)"]
            )

            st.write(
                "Son mesajın tahmini zaman farkı:",
                selected_data[
                    "Son mesajın tahmini zaman farkı (sn)"
                ],
                "saniye"
            )

            chart_data = pd.DataFrame(
                [
                    {
                        "Zaman": datetime.fromtimestamp(
                            x["exchange_time"] / 1000,
                            tz=timezone.utc
                        ),
                        "Fiyat": x["price"]
                    }
                    for x in history[selected]
                ]
            )

            if not chart_data.empty:

                st.subheader("Alınan İşlemlerin Fiyat Akışı")

                st.line_chart(
                    chart_data.set_index("Zaman")["Fiyat"]
                )

    else:

        st.info(
            "Henüz işlem mesajı alınmadı. "
            "Piyasa kapalı olabilir veya seçili sembollerde "
            "akış henüz gelmemiş olabilir."
        )


else:

    st.info(
        "API anahtarını girip bağlantıyı başlatın."
    )


# =====================================================
# 10. DATA LIMITATIONS
# =====================================================

st.divider()

st.subheader("Veri kapsamı ve ölçüm sınırları")

st.write("""
- Veri kaynağı Finnhub US Stocks WebSocket işlem akışıdır.
- VWAP yalnızca bu oturumda alınan işlemlerden hesaplanır.
- 60 saniyelik ölçümler kayan zaman penceresine dayanır.
- Oynaklık ölçümü alınan işlem fiyatlarından hesaplanır.
- Zaman farkı, yerel saat ile sağlayıcı zaman damgası arasındaki
  yaklaşık farktır; kesin ağ gecikmesi değildir.
- Bu akışta Bid/Ask emir defteri bulunmadığından spread,
  gerçek alış-satış baskısı ve emir defteri dengesizliği hesaplanmaz.
- Eksik veri sıfır kabul edilmez.
- Bu sürüm otomatik alım-satım emri göndermez.
""")
