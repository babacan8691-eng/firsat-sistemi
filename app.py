
import json
import time
import math
import threading
import statistics
from collections import deque
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import requests
import pandas as pd
import streamlit as st
import websocket


# =========================================================
# 1. UYGULAMA AYARLARI
# =========================================================

st.set_page_config(
    page_title="NASDAQ Quantitative Research",
    page_icon="📊",
    layout="wide"
)

st.title("NASDAQ | Quantitative Research Engine")
st.caption(
    "Finnhub WebSocket | Gerçek işlem akışı | "
    "Matematiksel ölçümler | İslami uygunluk ön taraması"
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


# =========================================================
# 2. API PROFİL VERİSİ
# =========================================================

@st.cache_data(ttl=3600, show_spinner=False)
def get_company_profile(symbol, api_key):

    response = requests.get(
        "https://finnhub.io/api/v1/stock/profile2",
        params={"symbol": symbol},
        headers={"X-Finnhub-Token": api_key},
        timeout=15
    )

    response.raise_for_status()
    data = response.json()

    if not data:
        return {}

    # Finnhub marketCapitalization alanı milyon USD
    market_cap = data.get("marketCapitalization")

    if market_cap is not None:
        data["market_cap_usd"] = float(market_cap) * 1_000_000

    return data


# =========================================================
# 3. GERÇEK ZAMANLI VERİ MOTORU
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

        self.started_at = time.time()
        self.connected_at = None
        self.last_message_at = None

        self.market_date = datetime.now(NY).date()

        self.started_before_open = (
            datetime.now(NY).time()
            < datetime.strptime("09:30", "%H:%M").time()
            and datetime.now(NY).weekday() < 5
        )

        self.records = {
            symbol: {
                "trades": deque(maxlen=100000),
                "seen": set(),
                "last_direction": 0,
                "last_price": None,
                "last_trade_time": None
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

            self.connected_at = time.time()
            self.status = "Bağlandı; abonelik gönderiliyor"

        for symbol in self.symbols:

            ws.send(json.dumps({
                "type": "subscribe",
                "symbol": symbol
            }))

        with self.lock:
            self.status = "Bağlandı; abonelikler gönderildi"

    def on_message(self, ws, message):

        try:

            payload = json.loads(message)

            with self.lock:

                self.received_messages += 1
                self.last_message_at = time.time()

            if payload.get("type") == "error":

                with self.lock:
                    self.error = str(payload)
                    self.status = "API veri hatası"

                return

            if payload.get("type") != "trade":
                return

            for trade in payload.get("data", []):

                symbol = trade.get("s")

                if symbol not in self.records:
                    continue

                price = float(trade["p"])
                volume = float(trade["v"])
                timestamp_ms = int(trade["t"])

                if price <= 0 or volume < 0:
                    continue

                timestamp = timestamp_ms / 1000

                trade_date = datetime.fromtimestamp(
                    timestamp,
                    timezone.utc
                ).astimezone(NY).date()

                # Yalnızca güncel New York işlem gününü kaydet
                if trade_date != self.market_date:
                    continue

                key = (
                    timestamp_ms,
                    price,
                    volume,
                    tuple(trade.get("c", []))
                )

                with self.lock:

                    record = self.records[symbol]

                    # Aynı kaydın tekrar işlenmesini engelle
                    if key in record["seen"]:
                        continue

                    record["seen"].add(key)

                    # Tick-rule yön tahmini
                    previous_price = record["last_price"]

                    if previous_price is None:
                        direction = 0

                    elif price > previous_price:
                        direction = 1

                    elif price < previous_price:
                        direction = -1

                    else:
                        direction = record["last_direction"]

                    if direction != 0:
                        record["last_direction"] = direction

                    dollar_value = price * volume

                    record["trades"].append({
                        "timestamp": timestamp,
                        "price": price,
                        "volume": volume,
                        "dollar": dollar_value,
                        "direction": direction
                    })

                    record["last_price"] = price
                    record["last_trade_time"] = timestamp

                    self.received_trades += 1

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

        url = (
            "wss://ws.finnhub.io/"
            "?token=" + self.api_key
        )

        while not self.stop_event.is_set():

            try:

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
                self.status = "Yeniden bağlanılıyor"

            self.stop_event.wait(5)

        with self.lock:
            self.status = "Durduruldu"

    def snapshot(self):

        now = time.time()
        output = []

        with self.lock:

            for symbol, record in self.records.items():

                trades = list(record["trades"])

                output.append({
                    "symbol": symbol,
                    "trades": trades,
                    "last_price": record["last_price"],
                    "last_trade_time": record["last_trade_time"],
                    "last_direction": record["last_direction"]
                })

        return output


# =========================================================
# 4. MATEMATİKSEL ANALİZ MOTORU
# =========================================================

def analyze_symbol(record):

    now = time.time()

    trades = record["trades"]

    result = {
        "Sembol": record["symbol"],
        "Son Fiyat": None,
        "Günlük Gözlenen Dolar Hacmi": None,
        "İşlem Yoğunluğu": None,
        "Yoğunluk Değişimi %": None,
        "Medyan İşlem Büyüklüğü USD": None,
        "P90 İşlem Büyüklüğü USD": None,
        "Fiyat Etkisi": None,
        "Hacim Anomalisi": None,
        "Akış Dengesizliği": None,
        "Fiyat Verimliliği": None,
        "Volatilite 1dk": None,
        "Volatilite 5dk": None,
        "Volatilite 30dk": None,
        "Veri Güvenilirlik Puanı": None,
        "İşlem Sayısı": len(trades)
    }

    if not trades:
        return result

    prices = [x["price"] for x in trades]
    sizes = [x["volume"] for x in trades]
    dollars = [x["dollar"] for x in trades]

    result["Son Fiyat"] = prices[-1]

    # Günlük gözlenen işlem değeri
    total_turnover = sum(dollars)

    result["Günlük Gözlenen Dolar Hacmi"] = total_turnover

    # -----------------------------------------------------
    # 4.1 İşlem yoğunluğu değişim hızı
    # -----------------------------------------------------

    last_60 = [
        x for x in trades
        if now - x["timestamp"] <= 60
    ]

    previous_60 = [
        x for x in trades
        if 60 < now - x["timestamp"] <= 120
    ]

    current_count = len(last_60)
    previous_count = len(previous_60)

    result["İşlem Yoğunluğu"] = current_count

    if previous_count > 0:

        result["Yoğunluk Değişimi %"] = (
            (current_count - previous_count)
            / previous_count
        ) * 100

    # -----------------------------------------------------
    # 4.2 İşlem büyüklüğü dağılımı
    # -----------------------------------------------------

    if sizes:

        dollar_sizes = sorted(dollars)

        result["Medyan İşlem Büyüklüğü USD"] = (
            statistics.median(dollar_sizes)
        )

        p90_index = int((len(dollar_sizes) - 1) * 0.90)

        result["P90 İşlem Büyüklüğü USD"] = (
            dollar_sizes[p90_index]
        )

    # -----------------------------------------------------
    # 4.3 Fiyat etkisi katsayısı
    # -----------------------------------------------------

    five_min = [
        x for x in trades
        if now - x["timestamp"] <= 300
    ]

    if len(five_min) >= 2:

        first = five_min[0]["price"]
        last = five_min[-1]["price"]

        turnover = sum(x["dollar"] for x in five_min)

        if first > 0 and turnover > 0:

            return_bps = (
                (last - first) / first
            ) * 10000

            result["Fiyat Etkisi"] = (
                return_bps / (turnover / 1_000_000)
            )

    # -----------------------------------------------------
    # 4.4 Hacim anomalisi
    # -----------------------------------------------------

    buckets = {}

    for item in trades:

        age = now - item["timestamp"]

        if age > 1800:
            continue

        bucket = int(item["timestamp"] // 300)

        buckets.setdefault(bucket, 0)

        buckets[bucket] += item["dollar"]

    current_bucket = int(now // 300)

    current_volume = buckets.get(current_bucket, 0)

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
    # 4.5 Tick-rule işlem akışı dengesizliği
    # -----------------------------------------------------

    if five_min:

        total = sum(x["dollar"] for x in five_min)

        signed = sum(
            x["dollar"] * x["direction"]
            for x in five_min
        )

        if total > 0:

            result["Akış Dengesizliği"] = signed / total

    # -----------------------------------------------------
    # 4.6 Fiyat hareket verimliliği
    # -----------------------------------------------------

    if len(five_min) >= 2:

        changes = [
            abs(
                five_min[i]["price"]
                - five_min[i - 1]["price"]
            )
            for i in range(1, len(five_min))
        ]

        total_movement = sum(changes)

        net_movement = abs(
            five_min[-1]["price"]
            - five_min[0]["price"]
        )

        if total_movement > 0:

            result["Fiyat Verimliliği"] = (
                net_movement / total_movement
            )

    # -----------------------------------------------------
    # 4.7 Gerçekleşen oynaklık
    # -----------------------------------------------------

    for seconds, column in [
        (60, "Volatilite 1dk"),
        (300, "Volatilite 5dk"),
        (1800, "Volatilite 30dk")
    ]:

        window = [
            x for x in trades
            if now - x["timestamp"] <= seconds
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

    # -----------------------------------------------------
    # 4.8 Veri güvenilirlik puanı
    # -----------------------------------------------------

    latest = record["last_trade_time"]

    if latest:

        age = max(0, now - latest)

        freshness = max(
            0,
            100 - age * 10
        )

        sample_score = min(
            100,
            len(trades) / 10
        )

        result["Veri Güvenilirlik Puanı"] = round(
            freshness * 0.7 + sample_score * 0.3,
            2
        )

    return result


# =========================================================
# 5. İSLAMİ UYGUNLUK ÖN TARAMASI
# =========================================================

PROHIBITED_ACTIVITY_KEYWORDS = [
    "tobacco",
    "alcohol",
    "gambling",
    "casino",
    "adult entertainment",
    "pork"
]


def sharia_status(profile):

    industry = str(
        profile.get("finnhubIndustry", "")
    ).lower()

    if not industry:
        return "VERİ YETERSİZ"

    for keyword in PROHIBITED_ACTIVITY_KEYWORDS:

        if keyword in industry:
            return "FAALİYET İNCELEMESİ GEREKLİ"

    # Sektör bilgisi tek başına helal kararı verdirmez
    return "İSLAMİ UYGUNLUK DOĞRULANMADI"


# =========================================================
# 6. PANEL
# =========================================================

st.sidebar.header("Finnhub API")

api_key = st.sidebar.text_input(
    "Finnhub API Key",
    type="password"
)

st.sidebar.caption(
    "Anahtar yalnızca bu oturumda kullanılmak üzere girilir."
)

if "worker" not in st.session_state:
    st.session_state.worker = None

worker = st.session_state.worker

start = st.sidebar.button(
    "CANLI VERİYİ BAŞLAT",
    use_container_width=True
)

stop = st.sidebar.button(
    "BAĞLANTIYI DURDUR",
    use_container_width=True
)

if start:

    if not api_key:
        st.sidebar.error("API Key girilmedi.")

    else:

        if worker:
            worker.stop()

        worker = FinnhubStream(
            api_key,
            CANDIDATES
        )

        st.session_state.worker = worker

        # Piyasa değeri profillerini al
        profiles = {}
        failures = []

        progress = st.progress(0)

        for index, symbol in enumerate(CANDIDATES):

            try:

                profiles[symbol] = get_company_profile(
                    symbol,
                    api_key
                )

            except Exception as exc:

                profiles[symbol] = {}
                failures.append(
                    f"{symbol}: {exc}"
                )

            progress.progress(
                (index + 1) / len(CANDIDATES)
            )

            time.sleep(1.05)

        st.session_state.profiles = profiles
        st.session_state.profile_errors = failures

        worker.start()

        st.rerun()

if stop:

    if worker:
        worker.stop()

    st.session_state.worker = None
    st.rerun()


# =========================================================
# 7. CANLI GÖSTERGE PANELİ
# =========================================================

worker = st.session_state.worker

if worker:

    try:

        from streamlit_autorefresh import st_autorefresh

        st_autorefresh(
            interval=1000,
            key="live_refresh"
        )

    except ImportError:

        st.warning(
            "Otomatik yenileme için "
            "streamlit-autorefresh kurulmalıdır."
        )

    with worker.lock:

        status = worker.status
        error = worker.error
        messages = worker.received_messages
        trade_count = worker.received_trades
        reconnects = worker.reconnects

    st.subheader("Bağlantı ve Veri Durumu")

    st.write("Bağlantı:", status)

    if error:
        st.error(error)

    c1, c2, c3 = st.columns(3)

    c1.metric("Mesaj Sayısı", messages)
    c2.metric("İşlem Sayısı", trade_count)
    c3.metric("Yeniden Bağlantı", reconnects)

    records = worker.snapshot()

    analysis = [
        analyze_symbol(record)
        for record in records
    ]

    df = pd.DataFrame(analysis)

    st.subheader("Gerçek Zamanlı Matematiksel Ölçümler")

    st.dataframe(
        df,
        use_container_width=True,
        hide_index=True
    )

    # =====================================================
    # 8. ŞİRKET PİYASA DEĞERİ VE HACİM FİLTRESİ
    # =====================================================

    st.subheader("100 Milyar USD Filtreleri")

    profiles = st.session_state.get(
        "profiles", {}
    )

    now_ny = datetime.now(NY)

    market_open = (
        now_ny.weekday() < 5
        and now_ny.strftime("%H:%M") >= "09:30"
        and now_ny.strftime("%H:%M") < "16:00"
    )

    complete_day_possible = (
        worker.started_before_open
        and worker.market_date == now_ny.date()
        and reconnects == 0
        and worker.connected_at is not None
        and worker.connected_at < (
            datetime.combine(
                now_ny.date(),
                datetime.strptime("09:30", "%H:%M").time()
            ).replace(tzinfo=NY).timestamp()
        )
    )

    rows = []

    for item in analysis:

        symbol = item["Sembol"]
        profile = profiles.get(symbol, {})

        market_cap = profile.get("market_cap_usd")

        turnover = item["Günlük Gözlenen Dolar Hacmi"]

        cap_pass = (
            market_cap is not None
            and market_cap > MIN_MARKET_CAP
        )

        volume_observed = (
            turnover is not None
            and turnover >= MIN_DAILY_TURNOVER
        )

        if not cap_pass:
            quantitative_status = "Piyasa değeri koşulu sağlanmadı"

        elif not volume_observed:
            quantitative_status = "Günlük hacim eşiği gözlenmedi"

        elif not complete_day_possible:
            quantitative_status = "Günlük veri kapsamı eksik"

        else:
            quantitative_status
