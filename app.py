
import json
import math
import time
import threading
import statistics
from collections import deque
from datetime import datetime, time as dt_time
from zoneinfo import ZoneInfo

import requests
import pandas as pd
import streamlit as st
import websocket


# =========================================================
# 1. AYARLAR
# =========================================================

st.set_page_config(
    page_title="NASDAQ Quantitative Research",
    page_icon="📊",
    layout="wide"
)

NY = ZoneInfo("America/New_York")

MIN_MARKET_CAP = 100_000_000_000
MIN_DAILY_TURNOVER = 100_000_000_000
MAX_SYMBOLS = 25

CANDIDATES = [
    "AAPL", "MSFT", "NVDA", "AMZN", "GOOGL",
    "GOOG", "META", "AVGO", "TSLA", "COST",
    "NFLX", "AMD", "QCOM", "CSCO", "TMUS",
    "PEP", "ADI", "TXN", "AMGN", "INTU",
    "AMAT", "ISRG", "BKNG", "SBUX", "ADP"
]

st.title("NASDAQ | Quantitative Research Engine")
st.caption(
    "Finnhub WebSocket | Gerçek işlem akışı | "
    "Matematiksel araştırma | Veri kalite denetimi"
)


# =========================================================
# 2. YARDIMCI FONKSİYONLAR
# =========================================================

def market_session_status():

    now = datetime.now(NY)

    if now.weekday() >= 5:
        return "Hafta sonu", False

    current = now.time()

    if dt_time(9, 30) <= current < dt_time(16, 0):
        return "Normal işlem saatleri", True

    if current < dt_time(9, 30):
        return "Piyasa açılmadı", False

    return "Normal işlem saatleri sona erdi", False


def safe_float(value):

    try:
        result = float(value)

        if math.isfinite(result):
            return result

    except (TypeError, ValueError):
        pass

    return None


def fmt_number(value, decimals=2):

    if value is None:
        return "Veri yok"

    try:
        return f"{float(value):,.{decimals}f}"
    except (TypeError, ValueError):
        return "Veri yok"


# =========================================================
# 3. ŞİRKET PROFİLİ
# =========================================================

@st.cache_data(ttl=3600, show_spinner=False)
def get_company_profile(symbol, api_key):

    response = requests.get(
        "https://finnhub.io/api/v1/stock/profile2",
        params={
            "symbol": symbol,
            "token": api_key
        },
        timeout=15
    )

    response.raise_for_status()

    data = response.json()

    if not isinstance(data, dict) or not data:
        return {}

    market_cap_millions = safe_float(
        data.get("marketCapitalization")
    )

    if market_cap_millions is not None:
        data["market_cap_usd"] = (
            market_cap_millions * 1_000_000
        )

    return data


# =========================================================
# 4. FINNHUB GERÇEK ZAMANLI VERİ MOTORU
# =========================================================

class FinnhubStream:

    def __init__(self, api_key, symbols):

        self.api_key = api_key
        self.symbols = symbols

        self.lock = threading.RLock()
        self.stop_event = threading.Event()

        self.ws = None
        self.thread = None

        self.status = "Başlatılmadı"
        self.error = ""

        self.received_messages = 0
        self.received_trades = 0
        self.reconnects = 0
        self.invalid_messages = 0

        self.connected_at = None
        self.last_message_at = None
        self.last_trade_at = None

        self.session_started_at = None
        self.session_started_before_open = False

        self.records = {
            symbol: {
                "trades": deque(maxlen=20000),
                "last_price": None,
                "last_trade_time": None,
                "session_turnover": 0.0,
                "session_trade_count": 0
            }
            for symbol in symbols
        }

    def start(self):

        if self.thread and self.thread.is_alive():
            return

        self.stop_event.clear()

        self.session_started_at = time.time()

        now = datetime.now(NY)

        self.session_started_before_open = (
            now.weekday() < 5
            and now.time() <= dt_time(9, 30)
        )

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
            self.connected_at = time.time()
            self.status = "Bağlandı; abonelikler gönderiliyor"

        try:

            for symbol in self.symbols:

                ws.send(json.dumps({
                    "type": "subscribe",
                    "symbol": symbol
                }))

            with self.lock:
                self.status = "Abonelik mesajları gönderildi"

        except Exception as exc:

            with self.lock:
                self.error = str(exc)
                self.status = "Abonelik hatası"

            ws.close()

    def on_message(self, ws, message):

        try:

            payload = json.loads(message)

            if not isinstance(payload, dict):
                return

            with self.lock:

                self.received_messages += 1
                self.last_message_at = time.time()

            message_type = payload.get("type")

            if message_type == "error":

                with self.lock:
                    self.error = str(payload)
                    self.status = "Finnhub API hatası"

                return

            if message_type != "trade":
                return

            data = payload.get("data", [])

            if not isinstance(data, list):
                return

            for trade in data:

                symbol = trade.get("s")

                if symbol not in self.records:
                    continue

                price = safe_float(trade.get("p"))
                volume = safe_float(trade.get("v"))

                try:
                    timestamp_ms = int(trade["t"])
                except (KeyError, TypeError, ValueError):
                    timestamp_ms = None

                if (
                    price is None
                    or volume is None
                    or timestamp_ms is None
                    or price <= 0
                    or volume < 0
                ):

                    with self.lock:
                        self.invalid_messages += 1

                    continue

                timestamp = timestamp_ms / 1000

                trade_datetime = datetime.fromtimestamp(
                    timestamp,
                    NY
                )

                current_date = datetime.now(NY).date()

                if trade_datetime.date() != current_date:
                    continue

                dollar_value = price * volume

                with self.lock:

                    record = self.records[symbol]

                    previous_price = record["last_price"]

                    if previous_price is None:
                        direction = 0

                    elif price > previous_price:
                        direction = 1

                    elif price < previous_price:
                        direction = -1

                    else:
                        direction = 0

                    record["trades"].append({
                        "timestamp": timestamp,
                        "price": price,
                        "volume": volume,
                        "dollar": dollar_value,
                        "direction": direction
                    })

                    record["last_price"] = price
                    record["last_trade_time"] = timestamp

                    record["session_turnover"] += dollar_value
                    record["session_trade_count"] += 1

                    self.received_trades += 1
                    self.last_trade_at = time.time()

        except Exception as exc:

            with self.lock:
                self.error = str(exc)
                self.invalid_messages += 1

    def on_error(self, ws, error):

        with self.lock:
            self.error = str(error)
            self.status = "Bağlantı hatası"

    def on_close(self, ws, code, message):

        with self.lock:

            if not self.stop_event.is_set():
                self.status = "Bağlantı kapandı"

    def run(self):

        url = "wss://ws.finnhub.io/?token=" + self.api_key

        delay = 5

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

            if self.stop_event.is_set():
                break

            with self.lock:
                self.reconnects += 1
                self.status = "Yeniden bağlantı bekleniyor"

            self.stop_event.wait(delay)
            delay = min(delay * 2, 30)

        with self.lock:
            self.status = "Durduruldu"

    def snapshot(self):

        output = []

        with self.lock:

            for symbol, record in self.records.items():

                output.append({
                    "symbol": symbol,
                    "trades": list(record["trades"]),
                    "last_price": record["last_price"],
                    "last_trade_time": record["last_trade_time"],
                    "session_turnover": record["session_turnover"],
                    "session_trade_count": record["session_trade_count"]
                })

        return output


# =========================================================
# 5. MATEMATİKSEL ANALİZ MOTORU
# =========================================================

def analyze_symbol(record):

    now = time.time()
    trades = record["trades"]

    result = {
        "Sembol": record["symbol"],
        "Son Fiyat": None,
        "Gözlenen Dolar Hacmi": record["session_turnover"],
        "İşlem Yoğunluğu / 60sn": None,
        "Yoğunluk Değişimi %": None,
        "Medyan İşlem USD": None,
        "P90 İşlem USD": None,
        "Fiyat Etkisi": None,
        "Hacim Anomalisi": None,
        "Akış Dengesizliği": None,
        "Fiyat Verimliliği": None,
        "Volatilite 1dk": None,
        "Volatilite 5dk": None,
        "Volatilite 30dk": None,
        "Veri Yaşı sn": None,
        "Veri Güvenilirlik": None,
        "İşlem Sayısı": record["session_trade_count"]
    }

    if not trades:
        return result

    prices = [x["price"] for x in trades]
    dollars = [x["dollar"] for x in trades]

    result["Son Fiyat"] = prices[-1]

    # -----------------------------------------------------
    # VERİ YAŞI
    # -----------------------------------------------------

    latest = record["last_trade_time"]

    if latest is not None:

        age = max(0, now - latest)

        result["Veri Yaşı sn"] = round(age, 2)

        # Bu bir tahmin başarı puanı değildir.
        # Yalnızca tazelik ve örnek sayısı göstergesidir.

        freshness = max(0, 100 - age * 5)

        sample_score = min(
            100,
            len(trades) / 10
        )

        result["Veri Güvenilirlik"] = round(
            freshness * 0.7 + sample_score * 0.3,
            2
        )

    # -----------------------------------------------------
    # 5.1 İŞLEM YOĞUNLUĞU
    # -----------------------------------------------------

    current = [
        x for x in trades
        if 0 <= now - x["timestamp"] <= 60
    ]

    previous = [
        x for x in trades
        if 60 < now - x["timestamp"] <= 120
    ]

    current_count = len(current)
    previous_count = len(previous)

    result["İşlem Yoğunluğu / 60sn"] = current_count

    if previous_count > 0:

        result["Yoğunluk Değişimi %"] = (
            (current_count - previous_count)
            / previous_count
        ) * 100

    # -----------------------------------------------------
    # 5.2 İŞLEM BÜYÜKLÜĞÜ DAĞILIMI
    # -----------------------------------------------------

    if dollars:

        result["Medyan İşlem USD"] = statistics.median(dollars)

        sorted_dollars = sorted(dollars)

        p90_index = math.ceil(
            0.90 * len(sorted_dollars)
        ) - 1

        result["P90 İşlem USD"] = sorted_dollars[
            max(0, p90_index)
        ]

    # -----------------------------------------------------
    # 5.3 FİYAT ETKİSİ
    # -----------------------------------------------------

    five_min = [
        x for x in trades
        if 0 <= now - x["timestamp"] <= 300
    ]

    if len(five_min) >= 2:

        first = five_min[0]["price"]
        last = five_min[-1]["price"]

        turnover = sum(
            x["dollar"] for x in five_min
        )

        if first > 0 and turnover > 0:

            return_bps = (
                (last - first) / first
            ) * 10000

            result["Fiyat Etkisi"] = (
                return_bps / (turnover / 1_000_000)
            )

    # -----------------------------------------------------
    # 5.4 HACİM ANOMALİSİ
    # -----------------------------------------------------

    buckets = {}

    for item in trades:

        age = now - item["timestamp"]

        if age < 0 or age > 1800:
            continue

        bucket = int(item["timestamp"] // 300)

        buckets.setdefault(bucket, 0.0)

        buckets[bucket] += item["dollar"]

    current_bucket = int(now // 300)

    current_volume = buckets.get(current_bucket, 0.0)

    previous_buckets = [
        value
        for key, value in buckets.items()
        if key < current_bucket
    ]

    if len(previous_buckets) >= 3:

        baseline = statistics.median(previous_buckets)

        if baseline > 0:

            result["Hacim Anomalisi"] = (
                current_volume / baseline
            )

    # -----------------------------------------------------
    # 5.5 TICK-RULE AKIŞ DENGESİZLİĞİ
    # -----------------------------------------------------

    if five_min:

        total = sum(
            x["dollar"] for x in five_min
        )

        signed = sum(
            x["dollar"] * x["direction"]
            for x in five_min
        )

        if total > 0:
            result["Akış Dengesizliği"] = signed / total

    # -----------------------------------------------------
    # 5.6 FİYAT HAREKET VERİMLİLİĞİ
    # -----------------------------------------------------

    if len(five_min) >= 2:

        movements = [
            abs(
                five_min[i]["price"]
                - five_min[i - 1]["price"]
            )
            for i in range(1, len(five_min))
        ]

        total_movement = sum(movements)

        net_movement = abs(
            five_min[-1]["price"]
            - five_min[0]["price"]
        )

        if total_movement > 0:

            result["Fiyat Verimliliği"] = (
                net_movement / total_movement
            )

    # -----------------------------------------------------
    # 5.7 FARKLI ZAMAN PENCERELERİNDE OYNAKLIK
    # -----------------------------------------------------

    windows = [
        (60, "Volatilite 1dk"),
        (300, "Volatilite 5dk"),
        (1800, "Volatilite 30dk")
    ]

    for seconds, column in windows:

        window = [
            x for x in trades
            if 0 <= now - x["timestamp"] <= seconds
        ]

        returns = []

        for i in range(1, len(window)):

            p1 = window[i - 1]["price"]
            p2 = window[i]["price"]

            if p1 > 0:

                returns.append(
                    math.log(p2 / p1) * 10000
                )

        if len(returns) >= 2:

            result[column] = statistics.stdev(returns)

    return result


# =========================================================
# 6. İSLAMİ UYGUNLUK ÖN TARAMASI
# =========================================================

PROHIBITED_KEYWORDS = [
    "tobacco",
    "alcohol",
    "gambling",
    "casino",
    "adult entertainment",
    "pork"
]


def sharia_prescreen(profile):

    industry = str(
        profile.get("finnhubIndustry", "")
    ).lower()

    if not industry:
        return "SEKTÖR VERİSİ YOK"

    if any(
        keyword in industry
        for keyword in PROHIBITED_KEYWORDS
    ):
        return "FAALİYET İNCELEMESİ GEREKLİ"

    return "ŞERİAT UYGUNLUĞU DOĞRULANMADI"


# =========================================================
# 7. API PANELİ
# =========================================================

st.sidebar.header("Finnhub API")

api_key = st.sidebar.text_input(
    "Finnhub API Key",
    type="password",
    help="API anahtarını yalnızca bu oturumda gir."
)

st.sidebar.caption(
    "API anahtarını GitHub koduna yazma."
)

st.sidebar.write("Takip edilecek hisse:", len(CANDIDATES))

if "worker" not in st.session_state:
    st.session_state.worker = None

if "profiles" not in st.session_state:
    st.session_state.profiles = {}

if "profile_errors" not in st.session_state:
    st.session_state.profile_errors = []

worker = st.session_state.worker

start_col, stop_col = st.sidebar.columns(2)

with start_col:
    start_clicked = st.button(
        "BAŞLAT",
        width="stretch"
    )

with stop_col:
    stop_clicked = st.button(
        "DURDUR",
        width="stretch"
    )


# =========================================================
# 8. BAŞLAT / DURDUR
# =========================================================

if start_clicked:

    if not api_key.strip():

        st.sidebar.error("API anahtarı girilmedi.")

    else:

        if worker:
            worker.stop()

        worker = FinnhubStream(
            api_key.strip(),
            CANDIDATES
        )

        st.session_state.worker = worker

        profiles = {}
        errors = []

        progress = st.progress(0)

        with st.spinner("Şirket profilleri alınıyor..."):

            for index, symbol in enumerate(CANDIDATES):

                try:

                    profiles[symbol] = get_company_profile(
                        symbol,
                        api_key.strip()
                    )

                except Exception as exc:

                    profiles[symbol] = {}

                    errors.append(
                        f"{symbol}: {str(exc)}"
                    )

                progress.progress(
                    (index + 1) / len(CANDIDATES)
                )

                time.sleep(1.1)

        st.session_state.profiles = profiles
        st.session_state.profile_errors = errors

        worker.start()

        st.rerun()


if stop_clicked:

    if worker:
        worker.stop()

    st.session_state.worker = None

    st.rerun()


# =========================================================
# 9. CANLI PANEL
# =========================================================

worker = st.session_state.worker

if worker:

    try:

        from streamlit_autorefresh import st_autorefresh

        st_autorefresh(
            interval=1000,
            key="market_refresh"
        )

    except ImportError:

        st.warning(
            "Otomatik yenileme kütüphanesi bulunamadı."
        )

    with worker.lock:

        status = worker.status
        error = worker.error
        messages = worker.received_messages
        trade_count = worker.received_trades
        reconnects = worker.reconnects
       
