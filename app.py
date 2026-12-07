
import json
import math
import threading
import time
from collections import defaultdict, deque
from datetime import datetime
from urllib.parse import quote

import numpy as np
import pandas as pd
import requests
import streamlit as st
import websocket
from streamlit_autorefresh import st_autorefresh


# ============================================================
# 1. UYGULAMA AYARLARI
# ============================================================

st.set_page_config(
    page_title="NASDAQ Quantitative Research",
    page_icon="📊",
    layout="wide",
    initial_sidebar_state="expanded",
)

# Her 2 saniyede bir ekranı yenile.
st_autorefresh(interval=2000, key="dashboard_refresh")

SYMBOLS = [
    "AAPL", "MSFT", "NVDA", "AMZN", "GOOGL",
    "GOOG", "META", "AVGO", "TSLA", "COST",
    "NFLX", "AMD", "QCOM", "CSCO", "TMUS",
    "PEP", "ADI", "TXN", "AMGN", "INTU",
    "AMAT", "ISRG", "BKNG", "SBUX", "ADP",
]

PROFILE_URL = "https://finnhub.io/api/v1/stock/profile2"
WS_URL = "wss://ws.finnhub.io"
MARKET_CAP_LIMIT = 100_000_000_000
TURNOVER_LIMIT = 100_000_000_000
MAX_TRADES = 20000


# ============================================================
# 2. YARDIMCI FONKSİYONLAR
# ============================================================

def safe_float(value, default=np.nan):
    try:
        result = float(value)
        if math.isfinite(result):
            return result
    except (TypeError, ValueError, OverflowError):
        pass
    return default


def format_money(value):
    if pd.isna(value):
        return "Veri yok"

    value = float(value)

    if abs(value) >= 1e12:
        return f"${value / 1e12:,.2f} T"
    if abs(value) >= 1e9:
        return f"${value / 1e9:,.2f} Mr"
    if abs(value) >= 1e6:
        return f"${value / 1e6:,.2f} Mn"

    return f"${value:,.2f}"


def format_number(value, decimals=2):
    if pd.isna(value):
        return "Veri yok"
    return f"{value:,.{decimals}f}"


# ============================================================
# 3. FINNHUB ŞİRKET PROFİLLERİ
# ============================================================

def get_company_profile(symbol, api_key):
    try:
        response = requests.get(
            PROFILE_URL,
            params={"symbol": symbol, "token": api_key},
            timeout=15,
        )
        response.raise_for_status()
        data = response.json()

        if not isinstance(data, dict) or not data:
            raise ValueError("Profil verisi boş.")

        cap_millions = safe_float(
            data.get("marketCapitalization")
        )

        market_cap = (
            cap_millions * 1_000_000
            if not pd.isna(cap_millions)
            else np.nan
        )

        return {
            "symbol": symbol,
            "name": data.get("name", ""),
            "industry": data.get("finnhubIndustry", ""),
            "market_cap": market_cap,
            "currency": data.get("currency", ""),
            "exchange": data.get("exchange", ""),
            "status": "Profil alındı",
        }

    except Exception as exc:
        return {
            "symbol": symbol,
            "name": "",
            "industry": "",
            "market_cap": np.nan,
            "currency": "",
            "exchange": "",
            "status": str(exc),
        }


def load_all_profiles(api_key):
    results = []

    for symbol in SYMBOLS:
        results.append(get_company_profile(symbol, api_key))
        time.sleep(0.15)

    return pd.DataFrame(results)


# ============================================================
# 4. FINNHUB WEBSOCKET SINIFI
# ============================================================

class FinnhubStream:

    def __init__(self, api_key):
        self.api_key = api_key
        self.lock = threading.RLock()
        self.stop_event = threading.Event()

        self.trades = defaultdict(
            lambda: deque(maxlen=MAX_TRADES)
        )

        self.last_price = {}
        self.last_trade_time = {}
        self.previous_price = {}

        self.session_turnover = defaultdict(float)
        self.session_volume = defaultdict(float)
        self.trade_counts = defaultdict(int)

        self.status = "Bağlantı bekleniyor"
        self.last_error = ""
        self.last_message_time = None
        self.connected = False
        self.reconnect_count = 0

        self.thread = None
        self.ws = None

    def start(self):
        if self.thread and self.thread.is_alive():
            return

        self.stop_event.clear()
        self.thread = threading.Thread(
            target=self._run,
            daemon=True,
        )
        self.thread.start()

    def stop(self):
        self.stop_event.set()

        with self.lock:
            current_ws = self.ws

        if current_ws is not None:
            try:
                current_ws.close()
            except Exception:
                pass

        with self.lock:
            self.connected = False
            self.status = "Durduruldu"

    def _on_open(self, ws):
        with self.lock:
            self.connected = True
            self.status = "WebSocket bağlı"
            self.last_error = ""

        for symbol in SYMBOLS:
            ws.send(json.dumps({
                "type": "subscribe",
                "symbol": symbol,
            }))

    def _on_message(self, ws, message):
        try:
            payload = json.loads(message)

            if payload.get("type") == "error":
                with self.lock:
                    self.last_error = str(
                        payload.get("msg", payload)
                    )
                return

            if payload.get("type") != "trade":
                return

            with self.lock:
                self.last_message_time = time.time()

                for item in payload.get("data", []):
                    symbol = item.get("s")

                    if symbol not in SYMBOLS:
                        continue

                    price = safe_float(item.get("p"))
                    volume = safe_float(item.get("v"))
                    timestamp = safe_float(item.get("t"))

                    if (
                        pd.isna(price)
                        or pd.isna(volume)
                        or pd.isna(timestamp)
                        or price <= 0
                        or volume <= 0
                    ):
                        continue

                    timestamp /= 1000.0
                    turnover = price * volume

                    previous = self.previous_price.get(symbol)

                    if previous is None:
                        direction = 0
                    elif price > previous:
                        direction = 1
                    elif price < previous:
                        direction = -1
                    else:
                        direction = 0

                    self.previous_price[symbol] = price
                    self.last_price[symbol] = price
                    self.last_trade_time[symbol] = timestamp

                    self.session_turnover[symbol] += turnover
                    self.session_volume[symbol] += volume
                    self.trade_counts[symbol] += 1

                    self.trades[symbol].append({
                        "timestamp": timestamp,
                        "price": price,
                        "volume": volume,
                        "turnover": turnover,
                        "direction": direction,
                    })

        except Exception as exc:
            with self.lock:
                self.last_error = str(exc)

    def _on_error(self, ws, error):
        with self.lock:
            self.last_error = str(error)
            self.status = "WebSocket hata bildirdi"

    def _on_close(self, ws, code, message):
        with self.lock:
            self.connected = False
            if not self.stop_event.is_set():
                self.status = "Bağlantı kapandı"

    def _run(self):
        delay = 2

        while not self.stop_event.is_set():
            try:
                token = quote(self.api_key, safe="")
                url = f"{WS_URL}?token={token}"

                app = websocket.WebSocketApp(
                    url,
                    on_open=self._on_open,
                    on_message=self._on_message,
                    on_error=self._on_error,
                    on_close=self._on_close,
                )

                with self.lock:
                    self.ws = app
                    self.status = "Bağlanıyor"

                app.run_forever(
                    ping_interval=20,
                    ping_timeout=10,
                )

            except Exception as exc:
                with self.lock:
                    self.last_error = str(exc)
                    self.status = "Bağlantı hatası"

            finally:
                with self.lock:
                    self.connected = False
                    self.ws = None

            if self.stop_event.is_set():
                break

            with self.lock:
                self.reconnect_count += 1
                self.status = "Yeniden bağlanılıyor"

            self.stop_event.wait(delay)
            delay = min(delay * 2, 30)

    def snapshot(self):
        with self.lock:
            symbols_data = {}

            for symbol in SYMBOLS:
                symbols_data[symbol] = {
                    "trades": list(self.trades[symbol]),
                    "last_price": self.last_price.get(
                        symbol, np.nan
                    ),
                    "last_trade_time": self.last_trade_time.get(
                        symbol
                    ),
                    "session_turnover": self.session_turnover[
                        symbol
                    ],
                    "session_volume": self.session_volume[
                        symbol
                    ],
                    "trade_count": self.trade_counts[symbol],
                }

            return {
                "symbols": symbols_data,
                "status": self.status,
                "connected": self.connected,
                "last_error": self.last_error,
                "last_message_time": self.last_message_time,
                "reconnect_count": self.reconnect_count,
            }


# ============================================================
# 5. SEKİZ NİCEL ÖLÇÜM
# ============================================================

def calculate_metrics(trades):
    result = {
        "trade_intensity": np.nan,
        "intensity_change": np.nan,
        "median_trade_size": np.nan,
        "p90_trade_size": np.nan,
        "price_impact": np.nan,
        "volume_anomaly": np.nan,
        "flow_imbalance": np.nan,
        "price_efficiency": np.nan,
        "volatility_1m": np.nan,
        "volatility_5m": np.nan,
        "volatility_30m": np.nan,
        "sample_count": 0,
        "freshness_seconds": np.nan,
    }

    if not trades:
        return result

    df = pd.DataFrame(trades)

    if df.empty:
        return result

    df = df.sort_values("timestamp").reset_index(drop=True)

    now = time.time()
    latest_time = float(df["timestamp"].iloc[-1])

    result["freshness_seconds"] = max(
        0.0, now - latest_time
    )
    result["sample_count"] = len(df)

    current_60 = df[df["timestamp"] >= now - 60]
    previous_60 = df[
        (df["timestamp"] >= now - 120)
        & (df["timestamp"] < now - 60)
    ]

    current_count = len(current_60)
    previous_count = len(previous_60)

    result["trade_intensity"] = current_count

    if previous_count > 0:
        result["intensity_change"] = (
            (current_count - previous_count)
            / previous_count
        ) * 100

    sizes = df["turnover"].dropna()

    if len(sizes) > 0:
        result["median_trade_size"] = float(sizes.median())
        result["p90_trade_size"] = float(
            sizes.quantile(0.90)
        )

    if len(current_60) >= 2:
        first_price = float(current_60["price"].iloc[0])
        last_price = float(current_60["price"].iloc[-1])
        turnover = float(current_60["turnover"].sum())

        if first_price > 0 and turnover > 0:
            move_bps = abs(
                (last_price / first_price - 1) * 10000
            )
            result["price_impact"] = (
                move_bps / (turnover / 1_000_000)
            )

    # Tamamlanmış 5 dakikalık pencereler.
    current_bucket = int(now // 300)
    completed = df[
        (df["timestamp"] // 300).astype(int) < current_bucket
    ].copy()

    if not completed.empty:
        completed["bucket"] = (
            completed["timestamp"] // 300
        ).astype(int)

        bucket_values = completed.groupby(
            "bucket"
        )["turnover"].sum()

        if len(bucket_values) >= 3:
            latest_bucket = bucket_values.iloc[-1]
            baseline = bucket_values.iloc[:-1].tail(5).mean()

            if baseline > 0:
                result["volume_anomaly"] = (
                    latest_bucket / baseline
                ) * 100

    total_volume = float(df["volume"].sum())

    if total_volume > 0:
        result["flow_imbalance"] = (
            (df["volume"] * df["direction"]).sum()
            / total_volume
        ) * 100

    prices = current_60["price"].astype(float).values

    if len(prices) >= 2:
        total_path = float(np.abs(np.diff(prices)).sum())

        if total_path > 0:
            result["price_efficiency"] = (
                abs(prices[-1] - prices[0])
                / total_path
            ) * 100

    def realized_volatility(minutes):
        window = df[
            df["timestamp"] >= now - minutes * 60
        ]

        prices_window = window["price"].astype(float).values

        if len(prices_window) < 3:
            return np.nan

        returns = np.diff(np.log(prices_window))

        return float(
            np.std(returns, ddof=1) * 10000
        )

    result["volatility_1m"] = realized_volatility(1)
    result["volatility_5m"] = realized_volatility(5)
    result["volatility_30m"] = realized_volatility(30)

    return result


# ============================================================
# 6. İSLAMİ SEKTÖR ÖN ELEME
# ============================================================

PROHIBITED_KEYWORDS = [
    "gambling",
    "casino",
    "tobacco",
    "alcohol",
    "distillers",
    "brewers",
    "marijuana",
    "cannabis",
    "adult entertainment",
    "weapons",
    "firearms",
]

REVIEW_KEYWORDS = [
    "bank",
    "insurance",
    "financial",
    "lending",
    "credit",
    "mortgage",
    "interest",
    "capital markets",
]


def islamic_prescreen(industry):
    if not industry:
        return "SEKTÖR BİLGİSİ YOK"

    value = str(industry).lower()

    if any(word in value for word in PROHIBITED_KEYWORDS):
        return "SEKTÖR İÇİN İNCELEME GEREKİR"

    if any(word in value for word in REVIEW_KEYWORDS):
        return "FİNANSAL İNCELEME GEREKİR"

    return "UYGUNLUK DOĞRULANMADI"


# ============================================================
# 7. SESSION STATE
# ============================================================

if "stream" not in st.session_state:
    st.session_state.stream = None

if "profiles" not in st.session_state:
    st.session_state.profiles = pd.DataFrame()

if "api_key" not in st.session_state:
    st.session_state.api_key = ""

if "stream_started" not in st.session_state:
    st.session_state.stream_started = False


# ============================================================
# 8. BAŞLIK
# ============================================================

st.title("NASDAQ Quantitative Research Panel")

st.caption(
    "Finnhub verileriyle nicel piyasa araştırma ve izleme paneli."
)

st.warning(
    "Bu uygulama yatırım tavsiyesi veya alım-satım sinyali üretmez. "
    "Veri erişimi Finnhub hesabının yetkilerine bağlıdır."
)


# ============================================================
# 9. SIDEBAR
# ============================================================

with st.sidebar:
    st.header("Bağlantı ayarları")

    api_key_input = st.text_input(
        "Finnhub API anahtarı",
        type="password",
        key="finnhub_api_input",
    )

    st.caption(
        "API anahtarını GitHub koduna yazma veya paylaşma."
    )

    if st.button(
        "Şirket profillerini yükle",
        width="stretch",
    ):
        if not api_key_input.strip():
            st.error("Önce API anahtarını gir.")
        else:
            with st.spinner("Şirket profilleri alınıyor..."):
                st.session_state.profiles = load_all_profiles(
                    api_key_input.strip()
                )
                st.session_state.api_key = api_key_input.strip()

            st.success("Profil sorgusu tamamlandı.")

    if st.button(
        "Canlı veri bağlantısını başlat",
        width="stretch",
    ):
        if not api_key_input.strip():
            st.error("Önce API anahtarını gir.")
        else:
            old_stream = st.session_state.stream

            if old_stream is not None:
                old_stream.stop()

            new_stream = FinnhubStream(
                api_key_input.strip()
            )

            st.session_state.stream = new_stream
            st.session_state.api_key = api_key_input.strip()
            st.session_state.stream_started = True

            new_stream.start()
            st.success("Bağlantı başlatma isteği gönderildi.")

    if st.button(
        "Canlı veri bağlantısını durdur",
        width="stretch",
    ):
        current_stream = st.session_state.stream

        if current_stream is not None:
            current_stream.stop()

        st.session_state.stream_started = False
        st.info("Durdurma isteği gönderildi.")

    st.divider()
    st.subheader("Takip listesi")
    st.write(", ".join(SYMBOLS))


# ============================================================
# 10. ŞİRKET PROFİLLERİ
# ============================================================

profiles = st.session_state.profiles.copy()

if not profiles.empty:
    profiles["market_cap_pass"] = (
        profiles["market_cap"] > MARKET_CAP_LIMIT
    )

    profiles["islamic_prescreen"] = (
        profiles["industry"].apply(islamic_prescreen)
    )

    profile_view = profiles.copy()
    profile_view["market_cap_display"] = (
        profile_view["market_cap"].apply(format_money)
    )

    st.subheader("Şirket profilleri")

    st.caption(
        "Piyasa değeri Finnhub şirket profilinden alınır. "
        "100 milyar USD eşiği şirket piyasa değeri filtresidir."
    )

    st.dataframe(
        profile_view[
            [
                "symbol",
                "name",
                "industry",
                "market_cap_display",
                "market_cap_pass",
                "islamic_prescreen",
                "status",
            ]
        ].rename(columns={
            "symbol": "Sembol",
            "name": "Şirket",
            "industry": "Sektör",
            "market_cap_display": "Piyasa değeri",
            "market_cap_pass": "100 Mr USD üzeri",
            "islamic_prescreen": "Sektör ön elemesi",
            "status": "Profil durumu",
        }),
        width="stretch",
        hide_index=True,
    )
else:
    st.info(
        "Şirket profilleri henüz yüklenmedi. "
        "Sol menüden API anahtarını girip profil sorgusunu başlat."
    )


# ============================================================
# 11. CANLI VERİ DURUMU
# ============================================================

st.divider()
st.subheader("Canlı veri bağlantısı")

stream = st.session_state.stream

if stream is None:
    st.info("Canlı veri bağlantısı henüz başlatılmadı.")

else:
    snapshot = stream.snapshot()

    if snapshot["connected"]:
        st.success("WebSocket bağlantısı açık.")
    else:
        st.warning(snapshot["status"])

    status_cols = st.columns(3)

    with status_cols[0]:
        st.me
