import math
import sqlite3
from datetime import datetime
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import requests
import streamlit as st

# ==========================================================
# FIR SAT-SİSTEMİ V1
# iTick | BIST | REAL DATA ONLY
# ==========================================================

st.set_page_config(
    page_title="FIR SAT | Quant Research",
    page_icon="📊",
    layout="wide"
)

TZ = ZoneInfo("Europe/Istanbul")
DB_PATH = "firsat_research.db"
TIMEOUT = 15

API_BASES = {
    "iTick Free": "https://api-free.itick.org",
    "iTick Standard": "https://api.itick.org"
}

# -------------------- DATABASE ----------------------------

def init_db():
    with sqlite3.connect(DB_PATH) as con:
        con.execute("""
        CREATE TABLE IF NOT EXISTS market_snapshots (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            symbol TEXT,
            timestamp TEXT,
            price REAL,
            bid REAL,
            ask REAL,
            spread REAL,
            bid_volume REAL,
            ask_volume REAL,
            candle_close REAL,
            candle_volume REAL
        )
        """)

        con.execute("""
        CREATE INDEX IF NOT EXISTS idx_symbol_time
        ON market_snapshots(symbol, timestamp)
        """)


def save_snapshot(symbol, price, depth, candles):
    bid = ask = spread = bv = av = None

    if depth:
        m = depth_metrics(*depth)

        if m:
            bid = m["bid"]
            ask = m["ask"]
            spread = m["spread"]
            bv = m["bid_volume"]
            av = m["ask_volume"]

    close = volume = None

    if candles is not None and not candles.empty:
        close = float(candles["Kapanış"].iloc[-1])
        volume = float(candles["Hacim"].iloc[-1])

    with sqlite3.connect(DB_PATH) as con:
        con.execute("""
        INSERT INTO market_snapshots
        (symbol,timestamp,price,bid,ask,spread,
         bid_volume,ask_volume,candle_close,candle_volume)
        VALUES (?,?,?,?,?,?,?,?,?,?)
        """, (
            symbol,
            datetime.now(TZ).isoformat(),
            price,
            bid,
            ask,
            spread,
            bv,
            av,
            close,
            volume
        ))


def load_history(symbol, limit=1000):
    with sqlite3.connect(DB_PATH) as con:
        return pd.read_sql_query(
            """
            SELECT * FROM market_snapshots
            WHERE symbol=?
            ORDER BY id DESC LIMIT ?
            """,
            con,
            params=(symbol, limit)
        )


# -------------------- API ---------------------------------

def api_get(base, endpoint, params, token):
    try:
        response = requests.get(
            base + endpoint,
            params=params,
            headers={
                "accept": "application/json",
                "token": token
            },
            timeout=TIMEOUT
        )

        if response.status_code == 401:
            raise RuntimeError(
                "API anahtarı geçersiz veya süresi dolmuş."
            )

        if response.status_code == 403:
            raise RuntimeError(
                "API planınız bu isteğe izin vermiyor."
            )

        if response.status_code == 429:
            raise RuntimeError(
                "API istek limiti aşıldı."
            )

        response.raise_for_status()

        payload = response.json()

        if not isinstance(payload, dict):
            raise RuntimeError(
                "Geçersiz API yanıtı."
            )

        if payload.get("code") != 0:
            raise RuntimeError(
                f"iTick hata: {payload.get('code')} - "
                f"{payload.get('msg')}"
            )

        if payload.get("data") is None:
            raise RuntimeError(
                "API veri döndürmedi."
            )

        return payload["data"]

    except requests.Timeout as exc:
        raise RuntimeError(
            "API zaman aşımı."
        ) from exc

    except requests.ConnectionError as exc:
        raise RuntimeError(
            "API bağlantısı kurulamadı."
        ) from exc

    except requests.HTTPError as exc:
        raise RuntimeError(
            f"HTTP hatası: {exc}"
        ) from exc


# -------------------- DATA PARSING -------------------------

def parse_depth(data):
    if not isinstance(data, dict):
        raise ValueError(
            "Emir defteri biçimi geçersiz."
        )

    def parse_side(items, reverse):
        result = []

        if not isinstance(items, list):
            return result

        for item in items:
            try:
                p = float(item["p"])
                v = float(item["v"])

                if not np.isfinite(p) or not np.isfinite(v):
                    continue

                if p <= 0 or v < 0:
                    continue

                result.append({
                    "Fiyat": p,
                    "Hacim": v,
                    "Kademe": item.get("po"),
                    "Emir": item.get("o")
                })

            except (KeyError, TypeError, ValueError):
                continue

        return sorted(
            result,
            key=lambda x: x["Fiyat"],
            reverse=reverse
        )

    return (
        parse_side(data.get("b"), True),
        parse_side(data.get("a"), False)
    )


def depth_metrics(bids, asks):
    if not bids or not asks:
        return None

    bid = max(x["Fiyat"] for x in bids)
    ask = min(x["Fiyat"] for x in asks)

    if ask < bid:
        return None

    bv = sum(x["Hacim"] for x in bids)
    av = sum(x["Hacim"] for x in asks)

    total = bv + av

    return {
        "bid": bid,
        "ask": ask,
        "spread": ask - bid,
        "mid": (bid + ask) / 2,

        "micro": (
            bid * av + ask * bv
        ) / total if total else None,

        "bid_volume": bv,
        "ask_volume": av,

        "imbalance": (
            (bv - av) / total
            if total else None
        ),

        "bid_share": (
            bv / total
            if total else None
        )
    }


def parse_candles(data):
    if not isinstance(data, list) or not data:
        return pd.DataFrame()

    df = pd.DataFrame(data)

    required = ["t", "o", "h", "l", "c", "v"]

    if not set(required).issubset(df.columns):
        raise ValueError(
            "Mum verisi eksik alan içeriyor."
        )

    for col in required:
        df[col] = pd.to_numeric(
            df[col],
            errors="coerce"
        )

    df = df.dropna(
        subset=required
    ).copy()

    if df.empty:
        return pd.DataFrame()

    unit = (
        "ms"
        if df["t"].median() >= 1e11
        else "s"
    )

    df["Zaman"] = pd.to_datetime(
        df["t"],
        unit=unit,
        utc=True,
        errors="coerce"
    ).dt.tz_convert(TZ)

    df = (
        df.dropna(subset=["Zaman"])
        .sort_values("Zaman")
        .drop_duplicates("Zaman")
        .set_index("Zaman")
    )

    df = df.rename(columns={
        "o": "Açılış",
        "h": "Yüksek",
        "l": "Düşük",
        "c": "Kapanış",
        "v": "Hacim"
    })

    df = df[
        [
            "Açılış",
            "Yüksek",
            "Düşük",
            "Kapanış",
            "Hacim"
        ]
    ].astype(float)

    valid = (
        (df["Açılış"] > 0)
        & (df["Yüksek"] > 0)
        & (df["Düşük"] > 0)
        & (df["Kapanış"] > 0)
        & (df["Hacim"] >= 0)
        & (
            df["Yüksek"]
            >= df[
                ["Açılış", "Kapanış", "Düşük"]
            ].max(axis=1)
        )
        & (
            df["Düşük"]
            <= df[
                ["Açılış", "Kapanış", "Yüksek"]
            ].min(axis=1)
        )
    )

    return df.loc[valid]


# -------------------- QUANT ENGINE ------------------------

def robust_z(series, window=30):
    median = series.rolling(
        window,
        min_periods=10
    ).median()

    mad = series.rolling(
        window,
        min_periods=10
    ).apply(
        lambda x: np.median(
            np.abs(x - np.median(x))
        ),
        raw=True
    )

    return (
        0.6745 * (series - median)
        / mad.replace(0, np.nan)
    )


def research_engine(df):
    if df is None or len(df) < 30:
        return pd.DataFrame()

    x = df.copy()

    # Logarithmic returns
    x["Log Getiri"] = np.log(
        x["Kapanış"]
        / x["Kapanış"].shift(1)
    )

    # Realized volatility
    x["Volatilite 20"] = (
        x["Log Getiri"].rolling(20).std()
        * np.sqrt(20)
    )

    # Volume anomaly
    x["Hacim Robust Z"] = robust_z(
        x["Hacim"],
        30
    )

    # Candle position
    candle_range = (
        x["Yüksek"] - x["Düşük"]
    )

    x["Kapanış Konumu"] = np.where(
        candle_range > 0,
        (
            2 * x["Kapanış"]
            - x["Yüksek"]
            - x["Düşük"]
        ) / candle_range,
        np.nan
    )

    # Approximate VWAP
    typical = (
        x["Yüksek"]
        + x["Düşük"]
        + x["Kapanış"]
    ) / 3

    volume_sum = x["Hacim"].rolling(20).sum()

    x["Yaklaşık VWAP"] = (
        (typical * x["Hacim"]).rolling(20).sum()
        / volume_sum.replace(0, np.nan)
    )

    x["VWAP Fark %"] = (
        x["Kapanış"]
        / x["Yaklaşık VWAP"] - 1
    ) * 100

    # Momentum
    x["Momentum 5"] = (
        x["Kapanış"]
        / x["Kapanış"].shift(5) - 1
    ) * 100

    x["Momentum 20"] = (
        x["Kapanış"]
        / x["Kapanış"].shift(20) - 1
    ) * 100

    # Average true range
    previous = x["Kapanış"].shift(1)

    tr = pd.concat([
        x["Yüksek"] - x["Düşük"],
        (x["Yüksek"] - previous).abs(),
        (x["Düşük"] - previous).abs()
    ], axis=1).max(axis=1)

    x["ATR 14"] = tr.rolling(14).mean()

    # Return autocorrelation
    x["Getiri Otokorelasyon"] = (
        x["Log Getiri"].rolling(30).corr(
            x["Log Getiri"].shift(1)
        )
    )

    return x


# -------------------- VOLUME PROFILE ----------------------

def volume_profile(df, bins=40):
    if df is None or len(df) < 10:
        return None

    low = float(df["Düşük"].min())
    high = float(df["Yüksek"].max())

    if high <= low:
        return None

    edges = np.linspace(
        low,
        high,
        bins + 1
    )

    volumes = np.zeros(bins)

    for h, l, v in zip(
        df["Yüksek"],
        df["Düşük"],
        df["Hacim"]
    ):
        overlap = np.clip(
            np.minimum(h, edges[1:])
            - np.maximum(l, edges[:-1]),
            0,
            None
        )

        total = overlap.sum()

        if total > 0:
            volumes += v * overlap / total

    centers = (
        edges[:-1] + edges[1:]
    ) / 2

    idx = int(np.argmax(volumes))

    return pd.DataFrame({
        "Fiyat": centers,
        "Dağıtılmış hacim": volumes,
        "POC": [centers[idx]] * bins
    }) # -------------------- BVC ESTIMATE ------------------------

def normal_cdf(values):
    erf = np.vectorize(math.erf)

    return 0.5 * (
        1 + erf(values / math.sqrt(2))
    )


def bvc_estimate(df):
    if df is None or len(df) < 10:
        return None

    change = df["Kapanış"].diff()

    dates = pd.Series(
        df.index.date,
        index=df.index
    )

    change.loc[
        dates != dates.shift()
    ] = 0

    sigma = change.std()

    if not np.isfinite(sigma) or sigma == 0:
        return None

    z = (
        change / sigma
    ).fillna(0)

    buy = (
        df["Hacim"].to_numpy()
        * normal_cdf(z.to_numpy())
    )

    out = pd.DataFrame(
        index=df.index
    )

    out["Tahmini Alış"] = buy

    out["Tahmini Satış"] = (
        df["Hacim"].to_numpy() - buy
    )

    out["Tahmini Delta"] = (
        out["Tahmini Alış"]
        - out["Tahmini Satış"]
    )

    out["Tahmini CVD"] = (
        out["Tahmini Delta"].cumsum()
    )

    return out


# -------------------- DATA QUALITY ------------------------

def quality_report(df):
    if df is None or df.empty:
        return None

    latest = df.index[-1]
    now = datetime.now(TZ)

    age = (
        now - latest.to_pydatetime()
    ).total_seconds() / 60

    diffs = df.index.to_series().diff()

    same_day = pd.Series(
        df.index.date,
        index=df.index
    ).eq(
        pd.Series(
            df.index.date,
            index=df.index
        ).shift()
    )

    gaps = (
        (diffs > pd.Timedelta(minutes=1))
        & same_day
    )

    return {
        "mum": len(df),
        "age": age,
        "gaps": int(gaps.sum()),
        "future": age < -1,
        "latest": latest
    }


# -------------------- API FETCH ---------------------------

def fetch_market(
    base,
    token,
    symbol,
    count,
    interval
):
    region = "TR"

    quote = api_get(
        base,
        "/stock/quote",
        {
            "region": region,
            "code": symbol
        },
        token
    )

    depth = api_get(
        base,
        "/stock/depth",
        {
            "region": region,
            "code": symbol
        },
        token
    )

    klines = api_get(
        base,
        "/stock/kline",
        {
            "region": region,
            "code": symbol,
            "kType": str(interval),
            "limit": str(count)
        },
        token
    )

    if not isinstance(quote, dict):
        raise ValueError(
            "Fiyat verisi nesne biçiminde değil."
        )

    bids, asks = parse_depth(depth)

    candles = parse_candles(klines)

    price = quote.get(
        "ld",
        quote.get("p")
    )

    try:
        price = float(price)
    except (TypeError, ValueError):
        price = None

    if price is not None and (
        not np.isfinite(price)
        or price <= 0
    ):
        price = None

    return (
        quote,
        (bids, asks),
        candles,
        price
    )


# ==========================================================
# USER INTERFACE
# ==========================================================

init_db()

st.title("📊 FIR SAT-SİSTEMİ")

st.caption(
    "Quant Research Engine | iTick | BIST | "
    "Gerçek piyasa verisi"
)


with st.sidebar:

    st.header("Bağlantı")

    api_mode = st.selectbox(
        "iTick sunucusu",
        list(API_BASES.keys())
    )

    base = API_BASES[api_mode]

    secret_token = st.secrets.get(
        "ITICK_TOKEN",
        ""
    )

    token = st.text_input(
        "iTick API anahtarı",
        value=secret_token,
        type="password"
    ).strip()

    symbol = st.text_input(
        "BIST hisse kodu",
        value="THYAO"
    ).strip().upper().replace(".IS", "")

    interval_name = st.selectbox(
        "Mum periyodu",
        [
            "1 dakika",
            "5 dakika",
            "15 dakika",
            "30 dakika",
            "1 saat",
            "Günlük"
        ]
    )

    intervals = {
        "1 dakika": 1,
        "5 dakika": 2,
        "15 dakika": 3,
        "30 dakika": 4,
        "1 saat": 5,
        "Günlük": 8
    }

    interval = intervals[interval_name]

    count = st.select_slider(
        "Mum sayısı",
        options=[
            60,
            120,
            180,
            300,
            500
        ],
        value=300
    )

    bins = st.slider(
        "Hacim profili kademe sayısı",
        20,
        80,
        40
    )

    fetch_button = st.button(
        "GERÇEK VERİYİ GETİR",
        type="primary",
        use_container_width=True
    )

    st.caption(
        "Her sorguda 3 REST isteği yapılır. "
        "Otomatik istek ve arka plan simülasyonu yoktur."
    )


if not token:
    st.info("API anahtarını girin.")
    st.stop()


if not symbol:
    st.warning("Hisse kodu boş olamaz.")
    st.stop()


if not fetch_button:

    st.info(
        "Gerçek piyasa verisini almak için "
        "GERÇEK VERİYİ GETİR düğmesine basın."
    )

    history = load_history(symbol)

    if not history.empty:

        st.subheader(
            "Önceden kaydedilmiş API kayıtları"
        )

        st.dataframe(
            history.head(50),
            hide_index=True,
            use_container_width=True
        )

    st.stop()


# -------------------- FETCH -------------------------------

received_at = datetime.now(TZ)

try:

    with st.spinner(
        "iTick verileri alınıyor..."
    ):

        quote, depth, candles, price = fetch_market(
            base,
            token,
            symbol,
            count,
            interval
        )

except Exception as exc:

    st.error(
        f"VERİ ALINAMADI: {exc}"
    )

    st.stop()


st.success(
    f"API yanıtı alındı: {symbol} | "
    f"{received_at:%d.%m.%Y %H:%M:%S}"
)


# -------------------- PRICE --------------------------------

st.header("1. Fiyat verisi")

q = st.columns(5)

q[0].metric(
    "Son fiyat",
    f"{price:,.3f}"
    if price is not None
    else "—"
)

for col, key, label in [
    (q[1], "o", "Açılış"),
    (q[2], "h", "Günlük yüksek"),
    (q[3], "l", "Günlük düşük"),
    (q[4], "chp", "Değişim %")
]:

    value = quote.get(key)

    col.metric(
        label,
        f"{float(value):,.3f}"
        if value is not None
        else "—"
    )


# -------------------- DEPTH -------------------------------

st.divider()

st.header("2. Emir defteri")

bids, asks = depth

dm = depth_metrics(
    bids,
    asks
)

if dm is None:

    st.warning(
        "Emir defteri iki taraflı ve geçerli veri içermiyor."
    )

else:

    c = st.columns(6)

    c[0].metric(
        "En iyi alış",
        f"{dm['bid']:,.3f}"
    )

    c[1].metric(
        "En iyi satış",
        f"{dm['ask']:,.3f}"
    )

    c[2].metric(
        "Spread",
        f"{dm['spread']:,.4f}"
    )

    c[3].metric(
        "Orta fiyat",
        f"{dm['mid']:,.3f}"
    )

    c[4].metric(
        "Alış hacim payı",
        f"{dm['bid_share']:.1%}"
        if dm["bid_share"] is not None
        else "—"
    )

    c[5].metric(
        "Mikrofiyat farkı",
        f"{dm['micro'] - dm['mid']:+.4f}"
        if dm["micro"] is not None
        else "—"
    )

    left, right = st.columns(2)

    with left:

        st.subheader("Alış kademeleri")

        st.dataframe(
            pd.DataFrame(bids),
            hide_index=True,
            use_container_width=True
        )

    with right:

        st.subheader("Satış kademeleri")

        st.dataframe(
            pd.DataFrame(asks),
            hide_index=True,
            use_container_width=True
        )

    fig = go.Figure()

    fig.add_trace(go.Bar(
        x=[
            x["Hacim"]
            for x in bids
        ],
        y=[
            x["Fiyat"]
            for x in bids
        ],
        orientation="h",
        name="Alış"
    ))

    fig.add_trace(go.Bar(
        x=[
            x["Hacim"]
            for x in asks
        ],
        y=[
            x["Fiyat"]
            for x in asks
        ],
        orientation="h",
        name="Satış"
    ))

    fig.update_layout(
        title="Emir defteri derinliği",
        barmode="group",
        height=420
    )

    st.plotly_chart(
        fig,
        use_container_width=True
    )


# -------------------- CANDLES -----------------------------

st.divider()

st.header("3. Mum verisi")

if candles.empty:

    st.warning(
        "API mum verisi boş."
    )

    st.stop()


quality = quality_report(candles)

c = st.columns(4)

c[0].metric(
    "Mum sayısı",
    quality["mum"]
)

c[1].metric(
    "Son mum yaşı",
    f'{quality["age"]:.1f} dakika'
)

c[2].metric(
    "Zaman boşluğu",
    quality["gaps"]
)

c[3].metric(
    "Gelecek zaman kaydı",
    "VAR"
    if quality["future"]
    else "YOK"
)


if quality["future"]:

    st.error(
        "Mum zaman damgası sistem saatinin ilerisinde."
    )


st.caption(
    "Son mumun yaşı, API zaman damgası ile panel saati "
    "arasındaki farktır. Borsa kapalıyken eski mum görülmesi normaldir."
)


fig = go.Figure(data=[
    go.Candlestick(
        x=candles.index,
        open=candles["Açılış"],
        high=candles["Yüksek"],
        low=candles["Düşük"],
        close=candles["Kapanış"],
        name="OHLC"
    )
])

fig.update_layout(
    title="Fiyat hareketi",
    height=480,
    xaxis_rangeslider_visible=False
)

st.plotly_chart(
    fig,
    use_container_width=True
)


# -------------------- QUANT --------------------------------

st.divider()

st.header("4. Matematiksel araştırma motoru")

features = research_engine(candles)

if features.empty:

    st.warning(
        "Matematiksel analiz için yeterli mum yok."
    )

else:

    last = features.iloc[-1]

    c = st.columns(4)

    for col, label, value, fmt in [
        (
            c[0],
            "20 mum volatilite",
            last["Volatilite 20"],
            "percent"
        ),
        (
            c[1],
            "Hacim Robust Z",
            last["Hacim Robust Z"],
            "number"
        ),
        (
            c[2],
            "Kapanış konumu",
            last["Kapanış Konumu"],
            "number"
        ),
        (
            c[3],
            "VWAP farkı",
            last["VWAP Fark %"],
            "percent"
        )
    ]:

        if pd.isna(value):
            shown = "—"

        elif fmt == "percent":
            shown = f"{value:.3f}%"

        else:
            shown = f"{value:.3f}"

        col.metric(
            label,
            shown
    ) # ==========================================================
# 5. MOMENTUM VE VOLATİLİTE GRAFİKLERİ
# ==========================================================

    st.subheader("Momentum ve volatilite")

    fig = go.Figure()

    fig.add_trace(go.Scatter(
        x=features.index,
        y=features["Momentum 5"],
        name="Momentum 5",
        mode="lines"
    ))

    fig.add_trace(go.Scatter(
        x=features.index,
        y=features["Momentum 20"],
        name="Momentum 20",
        mode="lines"
    ))

    fig.update_layout(
        title="Momentum değişimi",
        height=400,
        hovermode="x unified"
    )

    st.plotly_chart(
        fig,
        use_container_width=True
    )

    fig = go.Figure()

    fig.add_trace(go.Scatter(
        x=features.index,
        y=features["Volatilite 20"],
        name="Volatilite 20",
        mode="lines"
    ))

    fig.update_layout(
        title="Gerçekleşen volatilite",
        height=350,
        hovermode="x unified"
    )

    st.plotly_chart(
        fig,
        use_container_width=True
    )

    st.subheader("Matematiksel göstergeler")

    st.dataframe(
        features.tail(50).sort_index(
            ascending=False
        ),
        use_container_width=True
    )


# ==========================================================
# 6. HACİM PROFİLİ
# ==========================================================

st.divider()

st.header("5. Hacim profili")

profile = volume_profile(
    candles,
    bins=bins
)

if profile is None:

    st.warning(
        "Hacim profili hesaplanamadı."
    )

else:

    poc = float(
        profile.loc[
            profile["Dağıtılmış hacim"].idxmax(),
            "Fiyat"
        ]
    )

    st.metric(
        "POC fiyat seviyesi",
        f"{poc:,.3f}"
    )

    fig = go.Figure()

    fig.add_trace(go.Bar(
        x=profile["Dağıtılmış hacim"],
        y=profile["Fiyat"],
        orientation="h",
        name="Dağıtılmış hacim"
    ))

    fig.add_vline(
        x=0,
        line_width=1
    )

    fig.update_layout(
        title="Yaklaşık hacim profili",
        height=500,
        yaxis_title="Fiyat",
        xaxis_title="Dağıtılmış hacim"
    )

    st.plotly_chart(
        fig,
        use_container_width=True
    )

    st.caption(
        "POC burada mumların fiyat aralıklarına oransal "
        "dağıtılmış hacimden hesaplanır. İşlem bazlı gerçek POC değildir."
    )

    st.dataframe(
        profile.sort_values(
            "Fiyat",
            ascending=False
        ),
        hide_index=True,
        use_container_width=True
    )


# ==========================================================
# 7. BVC TAHMİNİ
# ==========================================================

st.divider()

st.header("6. BVC hacim tahmini")

bvc = bvc_estimate(candles)

if bvc is None:

    st.warning(
        "BVC hesaplaması için yeterli veri bulunmuyor."
    )

else:

    last_bvc = bvc.iloc[-1]

    c = st.columns(3)

    c[0].metric(
        "Tahmini alış hacmi",
        f"{last_bvc['Tahmini Alış']:,.2f}"
    )

    c[1].metric(
        "Tahmini satış hacmi",
        f"{last_bvc['Tahmini Satış']:,.2f}"
    )

    c[2].metric(
        "Tahmini delta",
        f"{last_bvc['Tahmini Delta']:+,.2f}"
    )

    fig = go.Figure()

    fig.add_trace(go.Scatter(
        x=bvc.index,
        y=bvc["Tahmini CVD"],
        mode="lines",
        name="Tahmini CVD"
    ))

    fig.update_layout(
        title="BVC tahmini kümülatif delta",
        height=400,
        hovermode="x unified"
    )

    st.plotly_chart(
        fig,
        use_container_width=True
    )

    st.dataframe(
        bvc.tail(50).sort_index(
            ascending=False
        ),
        use_container_width=True
    )

    st.warning(
        "BVC alış/satış değerleri gerçek emir veya işlem tarafı "
        "verisi değildir. Mum fiyat değişiminden türetilmiş istatistiksel "
        "tahminlerdir. Gerçek alıcı-satıcı hacmi olarak yorumlanamaz."
    )


# ==========================================================
# 8. EMİR DEFTERİ ÖLÇÜMLERİ
# ==========================================================

st.divider()

st.header("7. Emir defteri ölçümleri")

if dm is None:

    st.info(
        "Geçerli iki taraflı emir defteri bulunmadığı için "
        "ölçümler hesaplanamadı."
    )

else:

    order_metrics = pd.DataFrame([
        {
            "Gösterge": "Alış hacmi",
            "Değer": dm["bid_volume"]
        },
        {
            "Gösterge": "Satış hacmi",
            "Değer": dm["ask_volume"]
        },
        {
            "Gösterge": "Hacim dengesizliği",
            "Değer": dm["imbalance"]
        },
        {
            "Gösterge": "Alış hacim payı",
            "Değer": dm["bid_share"]
        },
        {
            "Gösterge": "Spread",
            "Değer": dm["spread"]
        },
        {
            "Gösterge": "Orta fiyat",
            "Değer": dm["mid"]
        },
        {
            "Gösterge": "Mikrofiyat",
            "Değer": dm["micro"]
        }
    ])

    st.dataframe(
        order_metrics,
        hide_index=True,
        use_container_width=True
    )

    st.caption(
        "Emir defteri ölçümleri yalnızca API'nin döndürdüğü "
        "kademeleri kapsar. Bütün piyasanın toplam emirlerini temsil ettiği "
        "varsayılmamalıdır."
    )


# ==========================================================
# 9. VERİTABANINA KAYIT
# ==========================================================

st.divider()

st.header("8. Araştırma kayıtları")

try:

    save_snapshot(
        symbol,
        price,
        depth,
        candles
    )

    st.success(
        "Bu sorgunun API verileri yerel SQLite veritabanına kaydedildi."
    )

except Exception as exc:

    st.error(
        f"Veritabanı kayıt hatası: {exc}"
    )


history = load_history(
    symbol,
    limit=1000
)

if history.empty:

    st.info(
        "Henüz kayıt bulunmuyor."
    )

else:

    st.subheader(
        f"{symbol} geçmiş kayıtları"
    )

    st.dataframe(
        history,
        hide_index=True,
        use_container_width=True
    )


# ==========================================================
# 10. VERİ KAYNAĞI VE ŞEFFAFLIK
# ==========================================================

st.divider()

st.header("9. Veri kaynağı ve sistem durumu")

st.write(
    f"**Veri sağlayıcı:** iTick"
)

st.write(
    f"**Bölge parametresi:** TR"
)

st.write(
    f"**Hisse kodu:** {symbol}"
)

st.write(
    f"**Mum periyodu:** {interval_name}"
)

st.write(
    f"**İstenen mum sayısı:** {count}"
)

st.write(
    f"**API sorgu zamanı:** "
    f"{received_at:%d.%m.%Y %H:%M:%S}"
)

st.write(
    f"**Son mum zamanı:** "
    f"{quality['latest']}"
)

st.caption(
    "Bu panel veri görüntüleme ve matematiksel araştırma "
    "amacıyla hazırlanmıştır. API yanıtının alınması, verinin "
    "gerçek zamanlı veya borsa tarafından gecikmesiz sağlandığını "
    "tek başına kanıtlamaz."
)

st.caption(
    "Panel otomatik işlem gerçekleştirmez ve otomatik alım-satım "
    "emri göndermez."
    )
