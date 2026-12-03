# ==========================================================
# FIR QUANT RESEARCH V2
# PARÇA 1/3 — VERİ ALTYAPISI
# ==========================================================

import io
import json
import math
import sqlite3
import time
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
import requests
import streamlit as st
import plotly.graph_objects as go

# -------------------- GENEL AYARLAR -----------------------

TZ = ZoneInfo("Europe/Istanbul")

APP_NAME = "FIR Quant Research V2"
DB_PATH = "fir_quant_v2.db"

REGION = "TR"
REQUEST_TIMEOUT = 20

BIST_INDEX_PERIOD = "01.10.2026 - 30.04.2027"

API_BASES = {
    "iTick resmi API": "https://api.itick.org",
    "iTick Free": "https://api-free.itick.org",
}

# -------------------- VERİTABANI --------------------------

def db_connect():
    return sqlite3.connect(
        DB_PATH,
        timeout=30
    )


def init_database():

    with db_connect() as con:

        con.execute("""
            CREATE TABLE IF NOT EXISTS scan_runs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                scan_time TEXT NOT NULL,
                symbol_count INTEGER,
                success_count INTEGER,
                failed_count INTEGER,
                source TEXT
            )
        """)

        con.execute("""
            CREATE TABLE IF NOT EXISTS quote_snapshots (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                scan_id INTEGER,
                symbol TEXT NOT NULL,
                received_at TEXT NOT NULL,
                market_time TEXT,
                last_price REAL,
                previous_close REAL,
                open_price REAL,
                high_price REAL,
                low_price REAL,
                volume REAL,
                amount REAL,
                change_pct REAL,
                source TEXT,
                status TEXT
            )
        """)

        con.execute("""
            CREATE INDEX IF NOT EXISTS idx_quote_symbol_time
            ON quote_snapshots(symbol, received_at)
        """)

        con.execute("""
            CREATE TABLE IF NOT EXISTS research_snapshots (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                scan_id INTEGER,
                symbol TEXT NOT NULL,
                metric_time TEXT NOT NULL,
                entropy REAL,
                robust_volume_z REAL,
                parkinson_vol REAL,
                garman_klass_vol REAL,
                return_autocorr REAL,
                data_quality REAL
            )
        """)

        con.execute("""
            CREATE TABLE IF NOT EXISTS universe_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                imported_at TEXT NOT NULL,
                symbol TEXT NOT NULL,
                source_name TEXT NOT NULL,
                index_period TEXT NOT NULL
            )
        """)


def save_scan_run(
    symbol_count,
    success_count,
    failed_count,
    source
):

    with db_connect() as con:

        cur = con.execute("""
            INSERT INTO scan_runs
            (
                scan_time,
                symbol_count,
                success_count,
                failed_count,
                source
            )
            VALUES (?, ?, ?, ?, ?)
        """, (
            datetime.now(TZ).isoformat(),
            symbol_count,
            success_count,
            failed_count,
            source
        ))

        return cur.lastrowid


def save_quote_rows(scan_id, rows):

    if not rows:
        return

    with db_connect() as con:

        con.executemany("""
            INSERT INTO quote_snapshots
            (
                scan_id,
                symbol,
                received_at,
                market_time,
                last_price,
                previous_close,
                open_price,
                high_price,
                low_price,
                volume,
                amount,
                change_pct,
                source,
                status
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, [
            (
                scan_id,
                row.get("symbol"),
                row.get("received_at"),
                row.get("market_time"),
                row.get("last_price"),
                row.get("previous_close"),
                row.get("open_price"),
                row.get("high_price"),
                row.get("low_price"),
                row.get("volume"),
                row.get("amount"),
                row.get("change_pct"),
                row.get("source"),
                row.get("status")
            )
            for row in rows
        ])


# -------------------- TEMEL VERİ KONTROLLERİ --------------

def to_float(value):

    try:

        number = float(value)

        if not np.isfinite(number):
            return None

        return number

    except (TypeError, ValueError):
        return None


def timestamp_to_istanbul(value):

    number = to_float(value)

    if number is None:
        return None

    try:

        unit = (
            "ms"
            if number >= 1e11
            else "s"
        )

        dt = pd.to_datetime(
            number,
            unit=unit,
            utc=True
        )

        return dt.tz_convert(TZ).isoformat()

    except Exception:
        return None


def validate_ohlc(row):

    o = row.get("open_price")
    h = row.get("high_price")
    l = row.get("low_price")
    p = row.get("last_price")

    values = [o, h, l, p]

    if any(v is None for v in values):
        return False

    if any(v <= 0 for v in values):
        return False

    if h < max(o, l, p):
        return False

    if l > min(o, h, p):
        return False

    return True


# -------------------- iTICK API ---------------------------

def api_get(
    base,
    endpoint,
    params,
    token
):

    url = base.rstrip("/") + endpoint

    try:

        response = requests.get(
            url,
            params=params,
            headers={
                "accept": "application/json",
                "token": token
            },
            timeout=REQUEST_TIMEOUT
        )

        if response.status_code == 401:
            raise RuntimeError(
                "401: API anahtarı doğrulanmadı."
            )

        if response.status_code == 403:
            raise RuntimeError(
                "403: Bu veri abonelik planında açık olmayabilir."
            )

        if response.status_code == 429:
            raise RuntimeError(
                "429: API istek sınırına ulaşıldı."
            )

        response.raise_for_status()

        try:
            payload = response.json()
        except ValueError as exc:
            raise RuntimeError(
                "API yanıtı geçerli JSON değil."
            ) from exc

        if not isinstance(payload, dict):
            raise RuntimeError(
                "API yanıtının ana yapısı beklenen biçimde değil."
            )

        if payload.get("code") != 0:
            raise RuntimeError(
                "iTick kodu: "
                f"{payload.get('code')} | "
                f"{payload.get('msg')}"
            )

        if payload.get("data") is None:
            raise RuntimeError(
                "API başarılı yanıt verdi ancak data alanı boş."
            )

        return payload["data"]

    except requests.Timeout as exc:
        raise RuntimeError(
            "iTick bağlantısı zaman aşımına uğradı."
        ) from exc

    except requests.ConnectionError as exc:
        raise RuntimeError(
            "iTick sunucusuna bağlantı kurulamadı."
        ) from exc

    except requests.HTTPError as exc:
        raise RuntimeError(
            f"HTTP hatası: {exc}"
        ) from exc


# -------------------- 50 HİSSELİK EVREN -------------------

def load_universe(uploaded_file):

    if uploaded_file is None:
        raise ValueError(
            "Borsa İstanbul kaynaklı Katılım 50 CSV dosyası yüklenmedi."
        )

    try:

        raw = pd.read_csv(
            uploaded_file,
            dtype=str
        )

    except Exception as exc:

        raise ValueError(
            f"CSV dosyası okunamadı: {exc}"
        ) from exc

    if raw.empty:
        raise ValueError(
            "CSV dosyası boş."
        )

    possible_columns = [
        "Kod",
        "KOD",
        "Hisse",
        "HİSSE",
        "Symbol",
        "symbol",
        "Ticker",
        "ticker"
    ]

    selected_column = None

    for col in possible_columns:

        if col in raw.columns:
            selected_column = col
            break

    if selected_column is None:

        raise ValueError(
            "CSV içinde Kod, Hisse, Symbol veya Ticker sütunu bulunamadı."
        )

    symbols = (
        raw[selected_column]
        .dropna()
        .astype(str)
        .str.strip()
        .str.upper()
        .str.replace(".IS", "", regex=False)
    )

    symbols = [
        s for s in symbols
        if s and s.replace(".", "").isalnum()
    ]

    symbols = list(dict.fromkeys(symbols))

    if len(symbols) != 50:

        raise ValueError(
            "Dosyada 50 farklı hisse kodu bulunmalı. "
            f"Okunan farklı kod sayısı: {len(symbols)}"
        )

    return symbols


def save_universe(symbols, source_name):

    imported_at = datetime.now(TZ).isoformat()

    with db_connect() as con:

        con.executemany("""
            INSERT INTO universe_history
            (
                imported_at,
                symbol,
                source_name,
                index_period
            )
            VALUES (?, ?, ?, ?)
        """, [
            (
                imported_at,
                symbol,
                source_name,
                BIST_INDEX_PERIOD
            )
            for symbol in symbols
        ])


# -------------------- TOPLU FİYAT VERİSİ ------------------

def normalize_quote_item(symbol, item, source):

    received_at = datetime.now(TZ).isoformat()

    if not isinstance(item, dict):

        return {
            "symbol": symbol,
            "received_at": received_at,
            "market_time": None,
            "last_price": None,
            "previous_close": None,
            "open_price": None,
            "high_price": None,
            "low_price": None,
            "volume": None,
            "amount": None,
            "change_pct": None,
            "source": source,
            "status": "INVALID_RESPONSE"
        }

    row = {
        "symbol": str(
            item.get("s", symbol)
        ),

        "received_at": received_at,

        "market_time": timestamp_to_istanbul(
            item.get("t")
        ),

        "last_price": to_float(
            item.get("ld", item.get("p"))
        ),

        "previous_close": to_float(
            item.get("p")
        ),

        "open_price": to_float(
            item.get("o")
        ),

        "high_price": to_float(
            item.get("h")
        ),

        "low_price": to_float(
            item.get("l")
        ),

        "volume": to_float(
            item.get("v")
        ),

        "amount": to_float(
            item.get("tu")
        ),

        "change_pct": to_float(
            item.get("chp")
        ),

        "source": source,

        "status": "RECEIVED"
    }

    if row["last_price"] is None:
        row["status"] = "MISSING_LAST_PRICE"

    elif row["last_price"] <= 0:
        row["status"] = "INVALID_LAST_PRICE"

    elif not validate_ohlc(row):
        row["status"] = "OHLC_VALIDATION_FAILED"

    elif row["volume"] is not None and row["volume"] < 0:
        row["status"] = "INVALID_VOLUME"

    return row


def normalize_batch_response(data, symbols, source):

    items = []

    if isinstance(data, list):

        for item in data:

            if not isinstance(item, dict):
                continue

            symbol = str(
                item.get("s", "")
            ).upper()

            if symbol:
                items.append(
                    normalize_quote_item(
                        symbol,
                        item,
                        source
                    )
                )

    elif isinstance(data, dict):

        if any(
            key in data
            for key in ["s", "ld", "p", "o", "h", "l"]
        ):

            symbol = str(
                data.get("s", symbols[0])
            ).upper()

            items.append(
                normalize_quote_item(
                    symbol,
                    data,
                    source
                )
            )

        else:

            for symbol, item in data.items():

                items.append(
                    normalize_quote_item(
                        str(symbol).upper(),
                        item,
                        source
                    )
                )

    else:

        raise ValueError(
            "Toplu fiyat yanıtının biçimi tanınmadı."
        )

    return items


def fetch_batch_quotes(
    base,
    token,
    symbols
):

    data = api_get(
        base,
        "/stock/quotes",
        {
            "region": REGION,
            "codes": ",".join(symbols)
        },
        token
    )

    return normalize_batch_response(
        data,
        symbols,
        base
    )


# -------------------- MATEMATİKSEL YÖNTEMLER --------------

def robust_zscore(series, window=30):

    median = series.rolling(
        window,
        min_periods=max(10, window // 2)
    ).median()

    mad = series.rolling(
        window,
        min_periods=max(10, window // 2)
    ).apply(
        lambda values: np.median(
            np.abs(values - np.median(values))
        ),
        raw=True
    )

    denominator = 1.4826 * mad

    return (
        (series - median)
        / denominator.replace(0, np.nan)
    )


def shannon_entropy(values, bins=10):

    clean = np.asarray(
        values,
        dtype=float
    )

    clean = clean[
        np.isfinite(clean)
    ]

    if len(clean) < 20:
        return np.nan

    hist, _ = np.histogram(
        clean,
        bins=bins
    )

    total = hist.sum()

    if total == 0:
        return np.nan

    probabilities = (
        hist[hist > 0] / total
    )

    return float(
        -np.sum(
            probabilities
            * np.log(probabilities)
        )
    )


def parkinson_volatility(df, window=20):

    ratio = np.log(
        df["Yüksek"] / df["Düşük"]
    )

    variance = (
        ratio.pow(2)
        .rolling(window)
        .mean()
        / (4 * np.log(2))
    )

    return np.sqrt(
        variance.clip(lower=0)
    )


def garman_klass_volatility(df, window=20):

    hl = np.log(
        df["Yüksek"] / df["Düşük"]
    )

    co = np.log(
        df["Kapanış"] / df["Açılış"]
    )

    variance = (
        0.5 * hl.pow(2)
        - (2 * np.log(2) - 1) * co.pow(2)
    )

    rolling_variance = (
        variance
        .rolling(window)
        .mean()
    )

    return np.sqrt(
        rolling_variance.clip(lower=0)
    )


def calculate_research_metrics(df):

    if df is None or len(df) < 40:
        return pd.DataFrame()

    x = df.copy()

    x["Log Getiri"] = np.log(
        x["Kapanış"]
        / x["Kapanış"].shift(1)
    )

    x["Hacim Robust Z"] = robust_zscore(
        x["Hacim"],
        30
    )

    x["Parkinson Vol"] = (
        parkinson_volatility(x, 20)
    )

    x["Garman Klass Vol"] = (
        garman_klass_volatility(x, 20)
    )

    x["Getiri Otokorelasyon"] = (
        x["Log Getiri"]
        .rolling(30)
        .corr(
            x["Log Getiri"].shift(1)
        )
    )

    x["Getiri Entropisi"] = (
        x["Log Getiri"]
        .rolling(30)
        .apply(
            shannon_entropy,
            raw=True
        )
    )

    return x # ==========================================================
# FIR QUANT RESEARCH V2
# PARÇA 2/3 — OTOMATİK TARAMA VE VERİ KALİTESİ
# ==========================================================

# -------------------- TOPLU SORGU SINIRI -----------------

def chunk_symbols(symbols, chunk_size):

    return [
        symbols[i:i + chunk_size]
        for i in range(0, len(symbols), chunk_size)
    ]


def fetch_universe_quotes(
    base,
    token,
    symbols,
    batch_size
):

    all_rows = []
    errors = []

    groups = chunk_symbols(
        symbols,
        batch_size
    )

    for group in groups:

        try:

            data = api_get(
                base,
                "/stock/quotes",
                {
                    "region": REGION,
                    "codes": ",".join(group)
                },
                token
            )

            rows = normalize_batch_response(
                data,
                group,
                base
            )

            returned = {
                str(row["symbol"]).upper()
                for row in rows
            }

            all_rows.extend(rows)

            # API'nin yanıtında bulunmayan kodları
            # veri yok olarak işaretle.
            for symbol in group:

                if symbol.upper() not in returned:

                    all_rows.append({
                        "symbol": symbol,
                        "received_at": datetime.now(TZ).isoformat(),
                        "market_time": None,
                        "last_price": None,
                        "previous_close": None,
                        "open_price": None,
                        "high_price": None,
                        "low_price": None,
                        "volume": None,
                        "amount": None,
                        "change_pct": None,
                        "source": base,
                        "status": "NOT_RETURNED"
                    })

        except Exception as exc:

            errors.append({
                "symbols": ", ".join(group),
                "error": str(exc)
            })

            for symbol in group:

                all_rows.append({
                    "symbol": symbol,
                    "received_at": datetime.now(TZ).isoformat(),
                    "market_time": None,
                    "last_price": None,
                    "previous_close": None,
                    "open_price": None,
                    "high_price": None,
                    "low_price": None,
                    "volume": None,
                    "amount": None,
                    "change_pct": None,
                    "source": base,
                    "status": "REQUEST_FAILED"
                })

    return all_rows, errors


# -------------------- VERİ YAŞI ---------------------------

def calculate_quote_age(market_time):

    if not market_time:
        return None

    try:

        dt = datetime.fromisoformat(
            market_time
        )

        if dt.tzinfo is None:
            return None

        now = datetime.now(TZ)

        return (
            now - dt.astimezone(TZ)
        ).total_seconds()

    except Exception:
        return None


def add_quality_fields(rows):

    output = []

    for original in rows:

        row = dict(original)

        age = calculate_quote_age(
            row.get("market_time")
        )

        row["veri_yasi_saniye"] = (
            round(age, 1)
            if age is not None
            else None
        )

        if age is None:

            row["zaman_kontrol"] = "ZAMAN DAMGASI YOK"

        elif age < -2:

            row["zaman_kontrol"] = "GELECEK ZAMAN"

        elif age > 300:

            row["zaman_kontrol"] = "ESKİ VERİ"

        else:

            row["zaman_kontrol"] = "ZAMAN DAMGASI MAKUL"

        row["veri_kontrol"] = row.get(
            "status",
            "UNKNOWN"
        )

        output.append(row)

    return output


# -------------------- TARAMA ÇALIŞTIR ---------------------

def perform_scan(
    base,
    token,
    symbols,
    batch_size
):

    rows, errors = fetch_universe_quotes(
        base,
        token,
        symbols,
        batch_size
    )

    rows = add_quality_fields(rows)

    successful = sum(
        1 for row in rows
        if row["status"] == "RECEIVED"
    )

    failed = len(rows) - successful

    scan_id = save_scan_run(
        symbol_count=len(symbols),
        success_count=successful,
        failed_count=failed,
        source=base
    )

    save_quote_rows(
        scan_id,
        rows
    )

    return {
        "scan_id": scan_id,
        "rows": rows,
        "errors": errors,
        "successful": successful,
        "failed": failed,
        "scan_time": datetime.now(TZ).isoformat()
    }


# -------------------- SON TARAMA KAYITLARI ---------------

def load_recent_scans(limit=100):

    with db_connect() as con:

        return pd.read_sql_query(
            """
            SELECT *
            FROM scan_runs
            ORDER BY id DESC
            LIMIT ?
            """,
            con,
            params=(limit,)
        )


def load_latest_quotes():

    with db_connect() as con:

        return pd.read_sql_query(
            """
            SELECT q.*
            FROM quote_snapshots q
            INNER JOIN (
                SELECT symbol, MAX(id) AS max_id
                FROM quote_snapshots
                GROUP BY symbol
            ) latest
            ON q.id = latest.max_id
            ORDER BY q.symbol
            """
            ,
            con
        )


# ==========================================================
# KULLANICI ARAYÜZÜ
# ==========================================================

init_database()

st.title("📊 FIR QUANT RESEARCH V2")

st.caption(
    "iTick | BIST | Katılım endeksi evreni | "
    "Salt okunur piyasa verisi araştırması"
)

with st.sidebar:

    st.header("Veri bağlantısı")

    api_mode = st.selectbox(
        "iTick API sunucusu",
        list(API_BASES.keys())
    )

    base = API_BASES[api_mode]

    try:

        saved_token = st.secrets.get(
            "ITICK_TOKEN",
            ""
        )

    except Exception:

        saved_token = ""

    token = st.text_input(
        "iTick API anahtarı",
        value=saved_token,
        type="password"
    ).strip()

    st.divider()

    st.header("Hisse evreni")

    uploaded_file = st.file_uploader(
        "Resmî Katılım 50 CSV dosyası",
        type=["csv"]
    )

    if uploaded_file is not None:

        try:

            symbols = load_universe(
                uploaded_file
            )

            st.session_state[
                "universe_symbols"
            ] = symbols

            st.session_state[
                "universe_source"
            ] = uploaded_file.name

            st.success(
                f"{len(symbols)} farklı kod okundu."
            )

        except Exception as exc:

            st.error(str(exc))

    symbols = st.session_state.get(
        "universe_symbols",
        []
    )

    if symbols:

        st.caption(
            f"Kaynak dosya: "
            f"{st.session_state.get('universe_source', 'Bilinmiyor')}"
        )

        st.caption(
            f"Endeks dönemi: {BIST_INDEX_PERIOD}"
        )

        if st.button(
            "Hisse listesini kaydet",
            use_container_width=True
        ):

            save_universe(
                symbols,
                st.session_state.get(
                    "universe_source",
                    "CSV"
                )
            )

            st.success(
                "Hisse listesi yerel veritabanına kaydedildi."
            )

    st.divider()

    st.header("Sorgu ayarları")

    plan_limit = st.selectbox(
        "iTick toplu sorgu paket sınırı",
        options={
            "Base — 10": 10,
            "Professional — 20": 20,
            "Premium — 50": 50
        },
        index=0
    )

    batch_size = plan_limit

    st.caption(
        "Burada seçilen sınır hesabının gerçek aboneliğini "
        "değiştirmez. Hesap planınla aynı olmalıdır."
    )

    auto_scan = st.checkbox(
        "Otomatik tarama",
        value=False
    )

    refresh_seconds = st.selectbox(
        "Tarama aralığı",
        options=[60, 120, 300, 600],
        format_func=lambda x: f"{x} saniye",
        index=2
    )

    st.caption(
        "Otomatik tarama açıkken her yenilemede yeni API "
        "istekleri yapılır. Kota ve abonelik sınırlarını kontrol et."
    )


# -------------------- EVREN KONTROLÜ ----------------------

st.header("1. Hisse evreni")

if not symbols:

    st.warning(
        "Tarama için resmî kaynaktan alınmış 50 kodlu CSV dosyasını yükle."
    )

    st.stop()

st.write(
    f"**Yüklenen hisse sayısı:** {len(symbols)}"
)

st.write(
    f"**Liste kaynağı:** "
    f"{st.session_state.get('universe_source', 'CSV')}"
)

st.dataframe(
    pd.DataFrame({
        "Hisse kodu": symbols
    }),
    hide_index=True,
    use_container_width=True
)


# -------------------- API BAĞLANTISI ----------------------

st.divider()

st.header("2. Piyasa verisi taraması")

if not token:

    st.warning(
        "iTick API anahtarı girilmedi."
    )

    st.stop()


def show_scan_result(result):

    rows = result["rows"]

    df = pd.DataFrame(rows)

    st.session_state[
        "latest_scan_result"
    ] = result

    a, b, c, d = st.columns(4)

    a.metric(
        "Toplam kod",
        len(symbols)
    )

    b.metric(
        "Başarılı yanıt",
        result["successful"]
    )

    c.metric(
        "Başarısız / eksik",
        result["failed"]
    )

    d.metric(
        "Tarama numarası",
        result["scan_id"]
    )

    st.caption(
        f"Tarama zamanı: {result['scan_time']}"
    )

    st.subheader(
        "Tarama sonuçları"
    )

    display_columns = [
        "symbol",
        "last_price",
        "previous_close",
        "open_price",
        "high_price",
        "low_price",
        "volume",
        "amount",
        "change_pct",
        "market_time",
        "veri_yasi_saniye",
        "zaman_kontrol",
        "status"
    ]

    available_columns = [
        col for col in display_columns
        if col in df.columns
    ]

    st.dataframe(
        df[available_columns],
        hide_index=True,
        use_container_width=True
    )

    st.subheader(
        "Veri kalite dağılımı"
    )

    quality_counts = (
        df["status"]
        .value_counts()
        .rename_axis("Durum")
        .reset_index(name="Hisse sayısı")
    )

    st.dataframe(
        quality_counts,
        hide_index=True,
        use_container_width=True
    )

    st.subheader(
        "API istek hataları"
    )

    if result["errors"]:

        st.dataframe(
            pd.DataFrame(
                result["errors"]
            ),
            hide_index=True,
            use_container_width=True
        )

    else:

        st.success(
            "Gruplar için API isteği hatası bildirilmedi."
        )

    st.caption(
        "Başarılı API yanıtı, verinin gecikmesiz olduğunu kanıtlamaz. "
        "Zaman damgası ve abonelik kapsamı ayrıca doğrulanmalıdır."
    )


def run_scan_now():

    with st.spinner(
        "Hisseler iTick üzerinden taranıyor..."
    ):

        result = perform_scan(
            base,
            token,
            symbols,
            batch_size
        )

    show_scan_result(result)


# -------------------- MANUEL / OTOMATİK -------------------

if auto_scan:

    st.info(
        f"Otomatik tarama açık. Yaklaşık her "
        f"{refresh_seconds} saniyede bir yeni sorgu yapılır."
    )

    @st.fragment(
        run_every=refresh_seconds
    )
    def automatic_scan_fragment():

        run_scan_now()

    automatic_scan_fragment()

else:

    if st.button(
        "50 HİSSEYİ ŞİMDİ TARA",
        type="primary",
        use_container_width=True
    ):

        run_scan_now()

    previous_result = st.session_state.get(
        "latest_scan_result"
    )

    if previous_result:

        show_scan_result(
            previous_result
        )


# -------------------- GEÇMİŞ TARAMALAR --------------------

st.divider()

st.header("3. Tarama geçmişi")

scan_history = load_recent_scans(
    limit=100
)

if scan_history.empty:

    st.info(
        "Henüz tarama geçmişi bulunmuyor."
    )

else:

    st.dataframe(
        scan_history,
        hide_index=True,
        use_container_width=True
    )


# -------------------- SON KAYITLAR ------------------------

st.divider()

st.header("4. Son kaydedilmiş fiyat verileri")

latest_quotes = load_latest_quotes()

if latest_quotes.empty:

    st.info(
        "Henüz fiyat kaydı bulunmuyor."
    )

else:

    st.dataframe(
        latest_quotes,
        hide_index=True,
        use_container_width=True
    )


# -------------------- SINIRLAR ----------------------------

st.divider()

st.caption(
    "Bu bölüm yalnızca piyasa verilerini toplar ve görüntüler. "
    "Hisseleri yatırım açısından sıralamaz, alım-satım sinyali "
    "üretmez ve İslami uygunluk kararı vermez."
    ) 
# ==========================================================
# FIR QUANT RESEARCH V2
# PARÇA 3/3 — DERİN ANALİZ VE SON EKRAN
# ==========================================================

# -------------------- MUM VERİSİNİ OKU --------------------

def parse_research_candles(data):

    if not isinstance(data, list) or not data:
        return pd.DataFrame()

    df = pd.DataFrame(data)

    required = ["t", "o", "h", "l", "c", "v"]

    if not set(required).issubset(df.columns):
        raise ValueError(
            "Mum yanıtında gerekli OHLCV alanları eksik."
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


# -------------------- MUM VERİSİNİ ÇEK --------------------

def fetch_research_candles(
    base,
    token,
    symbol,
    interval,
    count
):

    data = api_get(
        base,
        "/stock/kline",
        {
            "region": REGION,
            "code": symbol,
            "kType": str(interval),
            "limit": str(count)
        },
        token
    )

    candles = parse_research_candles(
        data
    )

    if candles.empty:
        raise ValueError(
            "API geçerli mum verisi döndürmedi."
        )

    return candles


# -------------------- VERİ KALİTESİ -----------------------

def candle_quality_report(
    df,
    interval_minutes
):

    if df is None or df.empty:
        return None

    latest = df.index[-1]

    now = datetime.now(TZ)

    age_minutes = (
        now - latest.to_pydatetime()
    ).total_seconds() / 60

    differences = (
        df.index.to_series().diff()
    )

    same_day = (
        pd.Series(
            df.index.date,
            index=df.index
        )
        .eq(
            pd.Series(
                df.index.date,
                index=df.index
            ).shift()
        )
    )

    gaps = (
        (differences > pd.Timedelta(
            minutes=interval_minutes * 1.5
        ))
        & same_day
    )

    future_count = int(
        (df.index > now).sum()
    )

    duplicate_count = int(
        df.index.duplicated().sum()
    )

    return {
        "mum_sayisi": len(df),
        "son_mum": latest,
        "son_mum_yasi_dakika": age_minutes,
        "zaman_boslugu": int(gaps.sum()),
        "gelecek_zaman_kaydi": future_count,
        "tekrar_zaman_kaydi": duplicate_count,
        "eksik_hacim": int(
            df["Hacim"].isna().sum()
        )
    }


# -------------------- İLERİ ARAŞTIRMA ---------------------

def advanced_research(df):

    if df is None or len(df) < 40:
        return pd.DataFrame()

    x = calculate_research_metrics(
        df
    )

    # Getiri dağılımı
    x["Getiri Kare"] = (
        x["Log Getiri"].pow(2)
    )

    x["Getiri Mutlak"] = (
        x["Log Getiri"].abs()
    )

    # Gerçekleşen varyans
    x["Gerçekleşen Varyans"] = (
        x["Getiri Kare"]
        .rolling(20)
        .sum()
    )

    # Gerçekleşen volatilite
    x["Gerçekleşen Volatilite"] = (
        np.sqrt(
            x["Gerçekleşen Varyans"]
        )
    )

    # Getiri çarpıklığı
    x["Getiri Çarpıklığı"] = (
        x["Log Getiri"]
        .rolling(30)
        .skew()
    )

    # Getiri basıklığı
    x["Getiri Basıklığı"] = (
        x["Log Getiri"]
        .rolling(30)
        .kurt()
    )

    # Fiyat aralığı
    x["Mum Aralığı %"] = (
        (
            x["Yüksek"] - x["Düşük"]
        )
        / x["Kapanış"]
    ) * 100

    # Hacim değişimi
    x["Hacim Değişimi %"] = (
        x["Hacim"]
        .pct_change()
        .replace(
            [np.inf, -np.inf],
            np.nan
        ) * 100
    )

    # Fiyat ve hacim korelasyonu
    x["Fiyat Hacim Korelasyonu"] = (
        x["Log Getiri"]
        .rolling(30)
        .corr(
            np.log1p(x["Hacim"])
        )
    )

    # Mutlak getirilerin otokorelasyonu
    x["Mutlak Getiri Otokorelasyonu"] = (
        x["Getiri Mutlak"]
        .rolling(30)
        .corr(
            x["Getiri Mutlak"].shift(1)
        )
    )

    return x


# -------------------- ARAŞTIRMA KAYDI ---------------------

def safe_number(value):

    try:

        number = float(value)

        if np.isfinite(number):
            return number

        return None

    except (TypeError, ValueError):
        return None


def save_research_result(
    scan_id,
    symbol,
    features,
    quality
):

    if features is None or features.empty:
        return

    last = features.iloc[-1]

    values = (
        scan_id,
        symbol,
        datetime.now(TZ).isoformat(),
        safe_number(
            last.get("Getiri Entropisi")
        ),
        safe_number(
            last.get("Hacim Robust Z")
        ),
        safe_number(
            last.get("Parkinson Vol")
        ),
        safe_number(
            last.get("Garman Klass Vol")
        ),
        safe_number(
            last.get("Getiri Otokorelasyon")
        ),
        safe_number(
            quality.get("mum_sayisi")
        )
    )

    with db_connect() as con:

        con.execute("""
            INSERT INTO research_snapshots
            (
                scan_id,
                symbol,
                metric_time,
                entropy,
                robust_volume_z,
                parkinson_vol,
                garman_klass_vol,
                return_autocorr,
                data_quality
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, values)


def load_research_history(symbol):

    with db_connect() as con:

        return pd.read_sql_query(
            """
            SELECT *
            FROM research_snapshots
            WHERE symbol = ?
            ORDER BY id DESC
            LIMIT 500
            """,
            con,
            params=(symbol,)
        )


# ==========================================================
# SON ARAŞTIRMA EKRANI
# ==========================================================

st.divider()

st.header("5. Derin matematiksel araştırma")

if not symbols:

    st.warning(
        "Araştırma için önce hisse evreni yüklenmeli."
    )

else:

    selected_symbol = st.selectbox(
        "Araştırılacak hisse",
        options=symbols
    )

    interval_options = {
        "1 dakika": 1,
        "5 dakika": 2,
        "15 dakika": 3,
        "30 dakika": 4,
        "1 saat": 5,
        "Günlük": 8
    }

    selected_interval_name = st.selectbox(
        "Araştırma mum periyodu",
        options=list(interval_options.keys()),
        index=2
    )

    selected_interval = interval_options[
        selected_interval_name
    ]

    candle_count = st.selectbox(
        "İstenen mum sayısı",
        [60, 120, 180, 300, 500],
        index=3
    )

    analyze_button = st.button(
        "SEÇİLEN HİSSEYİ DERİN ANALİZ ET",
        type="primary",
        use_container_width=True
    )

    if analyze_button:

        try:

            with st.spinner(
                "Mum verisi alınıyor ve hesaplanıyor..."
            ):

                research_candles = fetch_research_candles(
                    base,
                    token,
                    selected_symbol,
                    selected_interval,
                    candle_count
                )

                features = advanced_research(
                    research_candles
                )

                quality = candle_quality_report(
                    research_candles,
                    {
                        1: 1,
                        2: 5,
                        3: 15,
                        4: 30,
                        5: 60,
                        8: 1440
                    }[selected_interval]
                )

                if features.empty:
                    raise ValueError(
                        "Derin analiz için yeterli geçerli mum yok."
                    )

                latest_scan = st.session_state.get(
                    "latest_scan_result",
                    {}
                )

                scan_id = latest_scan.get(
                    "scan_id"
                )

                save_research_result(
                    scan_id,
                    selected_symbol,
                    features,
                    quality
                )

                st.session_state[
                    "research_symbol"
                ] = selected_symbol

                st.session_state[
                    "research_candles"
                ] = research_candles

                st.session_state[
                    "research_features"
                ] = features

                st.session_state[
                    "research_quality"
                ] = quality

        except Exception as exc:

            st.error(
                f"Derin analiz başarısız: {exc}"
            )


# -------------------- ANALİZ SONUÇLARI --------------------

features = st.session_state.get(
    "research_features"
)

research_candles = st.session_state.get(
    "research_candles"
)

quality = st.session_state.get(
    "research_quality"
)

research_symbol = st.session_state.get(
    "research_symbol"
)

if features is not None and not features.empty:

    st.subheader(
        f"{research_symbol} — Araştırma sonuçları"
    )

    last = features.iloc[-1]

    # Temel ölçümler

    metric_columns = st.columns(4)

    metrics = [
        (
            "Entropi",
            last.get("Getiri Entropisi")
        ),
        (
            "Hacim Robust Z",
            last.get("Hacim Robust Z")
        ),
        (
            "Parkinson Volatilite",
            last.get("Parkinson Vol")
        ),
        (
            "Garman-Klass Volatilite",
            last.get("Garman Klass Vol")
        )
    ]

    for col, (label, value) in zip(
        metric_columns,
        metrics
    ):

        if pd.isna(value):
            display_value = "—"
        else:
            display_value = f"{value:.6f}"

        col.metric(
            label,
            display_value
        )

    st.caption(
        "Bu ölçümler geçmiş mum verilerinden hesaplanır. "
        "Gelecekteki fiyat hareketini veya yatırım sonucunu garanti etmez."
    )

    # İkinci ölçüm grubu

    metric_columns = st.columns(4)

    metrics = [
        (
            "Gerçekleşen volatilite",
            last.get("Gerçekleşen Volatilite")
        ),
        (
            "Getiri çarpıklığı",
            last.get("Getiri Çarpıklığı")
        ),
        (
            "Getiri basıklığı",
            last.get("Getiri Basıklığı")
        ),
        (
            "Fiyat-hacim korelasyonu",
            last.get("Fiyat Hacim Korelasyonu")
        )
    ]

    for col, (label, value) in zip(
        metric_columns,
        metrics
    ):

        if pd.isna(value):
            display_value = "—"
        else:
            display_value = f"{value:.6f}"

        col.metric(
            label,
            display_value
        )

    # Mum grafiği

    st.subheader(
        "OHLC fiyat grafiği"
    )

    fig = go.Figure()

    fig.add_trace(
        go.Candlestick(
            x=research_candles.index,
            open=research_candles["Açılış"],
            high=research_candles["Yüksek"],
            low=research_candles["Düşük"],
            close=research_candles["Kapanış"],
            name="OHLC"
        )
    )

    fig.update_layout(
        height=480,
        xaxis_rangeslider_visible=False,
        hovermode="x unified"
    )

    st.plotly_chart(
        fig,
        use_container_width=True
    )

    # Entropi grafiği

    st.subheader(
        "Getiri entropisi"
    )

    fig = go.Figure()

    fig.add_trace(
        go.Scatter(
            x=features.index,
            y=features["Getiri Entropisi"],
            name="Entropi",
            mode="lines"
        )
    )

    fig.update_layout(
        height=330,
        hovermode="x unified"
    )

    st.plotly_chart(
        fig,
        use_container_width=True
    )

    # Volatilite karşılaştırması

    st.subheader(
        "Volatilite yöntemlerinin karşılaştırılması"
    )

    fig = go.Figure()

    for column in [
        "Parkinson Vol",
        "Garman Klass Vol",
        "Gerçekleşen Volatilite"
    ]:

        fig.add_trace(
            go.Scatter(
                x=features.index,
                y=features[column],
                name=column,
                mode="lines"
            )
        )

    fig.update_layout(
        height=380,
        hovermode="x unified"
    )

    st.plotly_chart(
        fig,
        use_container_width=True
    )

    # Hacim anomali grafiği

    st.subheader(
        "Hacim istatistikleri"
    )

    fig = go.Figure()

    fig.add_trace(
        go.Scatter(
            x=features.index,
            y=features["Hacim Robust Z"],
            name="Robust Z",
            mode="lines"
        )
    )

    fig.update_layout(
        height=330,
        hovermode="x unified"
    )

    st.plotly_chart(
        fig,
        use_container_width=True
    )

    # Veri kalite raporu

    st.subheader(
        "Mum verisi kalite raporu"
    )

    quality_df = pd.DataFrame([
        {
            "Kontrol": key,
            "Sonuç": value
        }
        for key, value in quality.items()
    ])

    st.dataframe(
        quality_df,
        hide_index=True,
        use_container_width=True
    )

    # Ham hesaplama tablosu

    st.subheader(
        "Hesaplanan tüm araştırma değişkenleri"
    )

    st.dataframe(
        features.tail(100).sort_index(
            ascending=False
        ),
        use_container_width=True
    )

    # CSV dışa aktarma

    csv_data = features.to_csv().encode(
        "utf-8-sig"
    )

    st.download_button(
        "Araştırma sonuçlarını CSV olarak dışa aktar",
        data=csv_data,
        file_name=f"{research_symbol}_research.csv",
        mime="text/csv",
        use_container_width=True
    )


# -------------------- ARAŞTIRMA GEÇMİŞİ -------------------

st.divider()

st.header("6. Hisse araştırma geçmişi")

history_symbol = st.selectbox(
    "Geçmişi görüntülenecek hisse",
    options=symbols,
    key="history_symbol"
)

research_history = load_research_history(
    history_symbol
)

if research_history.empty:

    st.info(
        "Bu hisse için kayıtlı derin araştırma bulunmuyor."
    )

else:

    st.dataframe(
        research_history,
        hide_index=True,
        use_container_width=True
    )


# -------------------- SON SİSTEM DURUMU -------------------

st.divider()

st.header("7. Sistem ve veri şeffaflığı")

st.write(
    "**Veri sağlayıcı:** iTick"
)

st.write(
    "**Piyasa bölgesi:** TR"
)

st.write(
    "**Hisse evreni:** Yüklenen CSV"
)

st.write(
    "**Endeks dönemi:** "
    + BIST_INDEX_PERIOD
)

st.write(
    "**Tarama yöntemi:** REST API"
)

st.write(
    "**Derin analiz:** Seçilen hissenin OHLCV verisi"
)

st.write(
    "**Veri saklama:** Yerel SQLite"
)

st.warning(
    "Bu panel yatırım tavsiyesi veya alım-satım sinyali üretmez. "
    "Katılım endeksi üyeliği de tek başına her yatırımcı için "
    "kişisel uygunluk kararı anlamına gelmez."
)

st.caption(
    "API yanıtı alınması, verinin gecikmesiz veya eksiksiz olduğunu "
    "kanıtlamaz. Veri zamanı, abonelik kapsamı, eksik kayıtlar ve "
    "hesaplama varsayımları ayrı ayrı incelenmelidir."
)

st.success(
    "FIR Quant Research V2 araştırma ekranı tamamlandı."
        )
    
