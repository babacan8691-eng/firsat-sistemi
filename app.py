import math
from datetime import datetime
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import requests
import streamlit as st

# ============================================================
# FIR SAT-SISTEMI | iTick REST
# Single-file GitHub layout: app.py + requirements.txt + packages.txt
# No generated / simulated market observations are created.
# ============================================================

st.set_page_config(
    page_title="Gerçek Piyasa Verisi | Emir Defteri",
    page_icon="📊",
    layout="wide",
    initial_sidebar_state="expanded",
)

TZ = ZoneInfo("Europe/Istanbul")
API_BASES = {
    "Ücretsiz iTick API": "https://api-free.itick.org",
    "Standart iTick API": "https://api.itick.org",
}
HTTP_TIMEOUT = 12


# ----------------------------- API -----------------------------

def api_get(base_url: str, endpoint: str, params: dict, token: str):
    """Fetch one iTick REST response. No fallback data is fabricated."""
    response = requests.get(
        f"{base_url}{endpoint}",
        params=params,
        headers={"accept": "application/json", "token": token},
        timeout=HTTP_TIMEOUT,
    )

    if response.status_code == 401:
        raise RuntimeError("401: API anahtarı geçersiz veya süresi dolmuş.")
    if response.status_code == 403:
        raise RuntimeError("403: Bu uç nokta mevcut API planınızda açık olmayabilir.")
    if response.status_code == 429:
        raise RuntimeError("429: API istek limiti aşıldı. Limit penceresi yenilenene kadar bekleyin.")
    response.raise_for_status()

    try:
        payload = response.json()
    except ValueError as exc:
        raise RuntimeError("API geçerli JSON yanıtı döndürmedi.") from exc

    if not isinstance(payload, dict):
        raise RuntimeError("API yanıtının üst seviyesi beklenen JSON nesnesi değil.")
    if payload.get("code") != 0:
        raise RuntimeError(
            f"iTick API hata kodu: {payload.get('code')} | Mesaj: {payload.get('msg')}"
        )
    if payload.get("data") is None:
        raise RuntimeError("API başarılı yanıt verdi ancak data alanı boş.")
    return payload["data"]


# ------------------------ DATA VALIDATION -----------------------

def parse_levels(levels, side):
    """Parse API depth levels; p=price and v=volume."""
    if not isinstance(levels, list):
        return []

    parsed = []
    for item in levels:
        if not isinstance(item, dict):
            continue
        try:
            price = float(item["p"])
            volume = float(item["v"])
        except (KeyError, TypeError, ValueError):
            continue

        if not (math.isfinite(price) and math.isfinite(volume)):
            continue
        if price <= 0 or volume < 0:
            continue
        parsed.append({
            "Fiyat": price,
            "Hacim": volume,
            "Kademe": item.get("po"),
            "Emir sayısı": item.get("o"),
        })

    parsed.sort(key=lambda row: row["Fiyat"], reverse=(side == "bid"))
    return parsed


def parse_depth(data):
    if not isinstance(data, dict):
        raise ValueError("Derinlik yanıtı nesne biçiminde değil.")
    bids = parse_levels(data.get("b"), "bid")
    asks = parse_levels(data.get("a"), "ask")
    return bids, asks


def calculate_depth_metrics(bids, asks):
    if not bids or not asks:
        return None

    best_bid = max(row["Fiyat"] for row in bids)
    best_ask = min(row["Fiyat"] for row in asks)

    if best_ask < best_bid:
        raise ValueError(
            "Alış fiyatı satış fiyatından yüksek görünüyor. "
            "Veri sırası/zamanı veya API yanıtı kontrol edilmeli."
        )

    bid_volume = sum(row["Hacim"] for row in bids)
    ask_volume = sum(row["Hacim"] for row in asks)
    total_volume = bid_volume + ask_volume

    return {
        "best_bid": best_bid,
        "best_ask": best_ask,
        "spread": best_ask - best_bid,
        "mid": (best_bid + best_ask) / 2,
        "bid_volume": bid_volume,
        "ask_volume": ask_volume,
        "bid_share": bid_volume / total_volume if total_volume > 0 else None,
        "total_levels": len(bids) + len(asks),
    }


def parse_klines(rows):
    required = {"t", "o", "h", "l", "c", "v"}
    if not isinstance(rows, list) or len(rows) == 0:
        return pd.DataFrame()

    frame = pd.DataFrame(rows)
    missing = required.difference(frame.columns)
    if missing:
        raise ValueError("Mum verisinde eksik alan(lar): " + ", ".join(sorted(missing)))

    for col in ["t", "o", "h", "l", "c", "v"]:
        frame[col] = pd.to_numeric(frame[col], errors="coerce")

    frame = frame.dropna(subset=["t", "o", "h", "l", "c", "v"]).copy()
    if frame.empty:
        return pd.DataFrame()

    timestamp_unit = "ms" if frame["t"].median() >= 1e11 else "s"
    frame["Zaman"] = pd.to_datetime(
        frame["t"], unit=timestamp_unit, utc=True, errors="coerce"
    ).dt.tz_convert(TZ)

    frame = frame.dropna(subset=["Zaman"])
    frame = frame.sort_values("Zaman").drop_duplicates("Zaman").set_index("Zaman")
    frame = frame.rename(columns={
        "o": "Açılış", "h": "Yüksek", "l": "Düşük",
        "c": "Kapanış", "v": "Hacim",
    })

    frame = frame[["Açılış", "Yüksek", "Düşük", "Kapanış", "Hacim"]].astype(float)

    valid = (
        (frame["Açılış"] > 0)
        & (frame["Yüksek"] > 0)
        & (frame["Düşük"] > 0)
        & (frame["Kapanış"] > 0)
        & (frame["Hacim"] >= 0)
        & (frame["Yüksek"] >= frame[["Açılış", "Kapanış", "Düşük"]].max(axis=1))
        & (frame["Düşük"] <= frame[["Açılış", "Kapanış", "Yüksek"]].min(axis=1))
    )
    return frame.loc[valid]


# --------------------------- ANALYTICS --------------------------

def bvc_estimate(candles):
    """
    BVC-style allocation inferred from candle close changes.
    This is explicitly an estimate, never exchange-reported buyer/seller volume.
    """
    if candles is None or len(candles) < 3:
        return None

    delta_close = candles["Kapanış"].diff()
    dates = pd.Series(candles.index.date, index=candles.index)
    delta_close.loc[dates != dates.shift()] = 0.0

    sigma = delta_close.std()
    if not np.isfinite(sigma) or sigma == 0:
        z = np.zeros(len(candles), dtype=float)
    else:
        z = (delta_close.fillna(0.0) / sigma).to_numpy()

    # Standard normal CDF, used only to classify the observed candle volume.
    erf_values = np.vectorize(math.erf)(z / math.sqrt(2.0))
    buy_fraction = 0.5 * (1.0 + erf_values)

    result = pd.DataFrame(index=candles.index)
    result["Tahmini alış hacmi"] = candles["Hacim"].to_numpy() * buy_fraction
    result["Tahmini satış hacmi"] = (
        candles["Hacim"].to_numpy() - result["Tahmini alış hacmi"].to_numpy()
    )
    result["Tahmini delta"] = (
        result["Tahmini alış hacmi"] - result["Tahmini satış hacmi"]
    )
    return result


def volume_profile(candles, bins=30):
    """Distributes each candle's volume evenly over its observed high-low range."""
    if candles is None or len(candles) < 2:
        return None

    low = float(candles["Düşük"].min())
    high = float(candles["Yüksek"].max())
    if not np.isfinite(low + high) or high <= low:
        return None

    edges = np.linspace(low, high, bins + 1)
    volumes = np.zeros(bins, dtype=float)

    for bar_high, bar_low, bar_volume in zip(
        candles["Yüksek"], candles["Düşük"], candles["Hacim"]
    ):
        overlap = np.clip(
            np.minimum(bar_high, edges[1:]) - np.maximum(bar_low, edges[:-1]),
            0,
            None,
        )
        overlap_sum = overlap.sum()
        if overlap_sum > 0:
            volumes += bar_volume * overlap / overlap_sum

    centers = (edges[:-1] + edges[1:]) / 2
    poc_index = int(np.argmax(volumes))
    return pd.DataFrame({
        "Fiyat": centers,
        "Gözlenen mum hacminden dağıtılan hacim": volumes,
        "POC": [centers[poc_index]] * bins,
    })


# ------------------------------- UI ------------------------------

st.title("Gerçek Piyasa Verisi ve Emir Defteri")
st.caption(
    "Kaynak: iTick REST API. Panel sentetik piyasa verisi üretmez. "
    "Veri alınamazsa analiz gösterilmez."
)

with st.sidebar:
    st.header("Bağlantı ayarları")
    api_mode = st.selectbox("API adresi", list(API_BASES.keys()))
    base_url = API_BASES[api_mode]
    token = st.text_input("iTick API anahtarı", type="password").strip()
    market = st.selectbox("Piyasa", ["BIST / Türkiye"], index=0)
    symbol = st.text_input("Hisse kodu", value="THYAO").strip().upper()
    symbol = symbol.removesuffix(".IS").strip()
    candle_count = st.select_slider(
        "1 dakikalık mum sayısı",
        options=[60, 120, 180, 300, 500],
        value=300,
    )
    refresh_clicked = st.button(
        "Gerçek veriyi şimdi getir",
        type="primary",
        use_container_width=True,
    )
    st.caption(
        "Her manuel yenileme 2 REST isteği gönderir: derinlik ve mum. "
        "Otomatik yenileme kapalıdır; böylece ücretsiz API kotası gereksiz tüketilmez."
    )

if not token:
    st.info("Sol menüden iTick API anahtarını girin.")
    st.stop()

if not symbol:
    st.warning("Bir hisse kodu girin.")
    st.stop()

if not refresh_clicked:
    st.info("API isteği göndermek için sol menüdeki 'Gerçek veriyi şimdi getir' düğmesine basın.")
    st.stop()

# Deliberately no caching: button press triggers a fresh REST request.
# Two requests are made, and no repeated background polling is started.
region = "TR"
received_at = datetime.now(TZ)

try:
    with st.spinner(f"{symbol} için iTick gerçek verisi sorgulanıyor..."):
        depth_data = api_get(
            base_url, "/stock/depth",
            {"region": region, "code": symbol}, token
        )
        kline_data = api_get(
            base_url, "/stock/kline",
            {"region": region, "code": symbol, "kType": "1", "limit": str(candle_count)},
            token
        )

    bids, asks = parse_depth(depth_data)
    candles = parse_klines(kline_data)

except requests.Timeout:
    st.error("iTick sunucusundan zamanında yanıt alınamadı. Daha sonra tekrar deneyin.")
    st.stop()
except requests.ConnectionError:
    st.error("iTick sunucusuna bağlantı kurulamadı. İnternet/API adresini kontrol edin.")
    st.stop()
except requests.HTTPError as exc:
    st.error(f"HTTP hatası: {exc}")
    st.stop()
except Exception as exc:
    st.error(f"Veri alınamadı veya doğrulanamadı: {exc}")
    st.stop()

st.success(
    f"API yanıtı alındı · {symbol} · Yanıtın alındığı saat: "
    f"{received_at:%d.%m.%Y %H:%M:%S} Türkiye saati"
)
st.caption(
    "Bu saat, panelin API yanıtını aldığı zamandır; borsanın her kademe için ayrı veri zamanı "
    "sağladığı anlamına gelmez."
)

# Depth section
st.subheader("1. Gerçek emir defteri")
metrics = calculate_depth_metrics(bids, asks)

if metrics is None:
    st.warning(
        "API yanıtında alış veya satış tarafı boş. "
        "Spread ve alış payı hesaplanmadı."
    )
else:
    m = st.columns(5)
    m[0].metric("En iyi alış", f"{metrics['best_bid']:,.2f}")
    m[1].metric("En iyi satış", f"{metrics['best_ask']:,.2f}")
    m[2].metric("Spread", f"{metrics['spread']:,.2f}")
    m[3].metric("Orta fiyat", f"{metrics['mid']:,.3f}")
    m[4].metric(
        "Alış hacmi payı",
        f"{metrics['bid_share']:.1%}" if metrics["bid_share"] is not None else "—",
    )

    left, right = st.columns(2)
    with left:
        st.markdown("**Alış kademeleri**")
        st.dataframe(
            pd.DataFrame(bids).drop(columns=["Kademe", "Emir sayısı"]),
            hide_index=True,
            use_container_width=True,
        )
    with right:
        st.markdown("**Satış kademeleri**")
        st.dataframe(
            pd.DataFrame(asks).drop(columns=["Kademe", "Emir sayısı"]),
            hide_index=True,
            use_container_width=True,
        )

    depth_chart = go.Figure()
    depth_chart.add_trace(go.Bar(
        x=[x["Hacim"] for x in bids],
        y=[x["Fiyat"] for x in bids],
        orientation="h",
        name="Alış",
        marker_color="#16a34a",
    ))
    depth_chart.add_trace(go.Bar(
        x=[x["Hacim"] for x in asks],
        y=[x["Fiyat"] for x in asks],
        orientation="h",
        name="Satış",
        marker_color="#dc2626",
    ))
    depth_chart.update_layout(
        barmode="group",
        height=430,
        xaxis_title="API'nin bildirdiği kademe hacmi",
        yaxis_title="Fiyat",
        legend=dict(orientation="h"),
    )
    st.plotly_chart(depth_chart, use_container_width=True)

    st.caption(
        f"Alış tarafı {len(bids)} kademe, satış tarafı {len(asks)} kademe. "
        "Alış hacmi payı yalnızca API'nin döndürdüğü kademeleri kapsar; "
        "piyasadaki tüm emirleri temsil ettiği varsayılmaz."
    )

# Candle section
st.divider()
st.subheader("2. Gerçek 1 dakikalık mum verisi")

if candles.empty:
    st.warning("Mum API yanıtı boş veya doğrulama kontrollerinden geçemedi.")
else:
    st.caption(
        f"Doğrulamadan geçen mum: {len(candles)} · "
        f"Son mum zamanı: {candles.index[-1]:%d.%m.%Y %H:%M:%S %Z}"
    )

    candle_chart = go.Figure(data=[go.Candlestick(
        x=candles.index,
        open=candles["Açılış"],
        high=candles["Yüksek"],
        low=candles["Düşük"],
        close=candles["Kapanış"],
        name="OHLC",
    )])
    candle_chart.update_layout(
        height=480,
        xaxis_rangeslider_visible=False,
        yaxis_title="Fiyat",
    )
    st.plotly_chart(candle_chart, use_container_width=True)

    volume_chart = go.Figure(go.Bar(
        x=candles.index,
        y=candles["Hacim"],
        name="API mum hacmi",
    ))
    volume_chart.update_layout(height=260, yaxis_title="Hacim")
    st.plotly_chart(volume_chart, use_container_width=True)

    st.markdown("**Son 30 mumun API verisi**")
    st.dataframe(
        candles.tail(30).reset_index(),
        hide_index=True,
        use_container_width=True,
    )

    # Estimated-only analytics
    estimated = bvc_estimate(candles)
    if estimated is not None:
        st.divider()
        st.subheader("3. Mum verisinden türetilen tahminler")
        st.warning(
            "Aşağıdaki BVC dağılımı borsanın gerçek alıcı/satıcı yön bilgisi değildir. "
            "Yalnızca OHLCV mum verisinden hesaplanan istatistiksel tahmindir. "
            "Gerçek tick yönü olarak kullanılmamalıdır."
        )

        bvc_chart = go.Figure()
        bvc_chart.add_trace(go.Bar(
            x=estimated.index,
            y=estimated["Tahmini alış hacmi"],
            name="Tahmini alış",
        ))
        bvc_chart.add_trace(go.Bar(
            x=estimated.index,
            y=estimated["Tahmini satış hacmi"],
            name="Tahmini satış",
        ))
        bvc_chart.update_layout(
            barmode="stack",
            height=320,
            xaxis_title="Zaman",
            yaxis_title="Tahmini hacim",
        )
        st.plotly_chart(bvc_chart, use_container_width=True)

    profile = volume_profile(candles)
    if profile is not None:
        st.subheader("Hacim profili — mum aralığına dağıtılmış")
        st.caption(
            "Her mumun toplam hacmi, mumun düşük-yüksek fiyat aralığına eşit aralık mantığıyla "
            "dağıtılmıştır. Bu, işlem bazlı gerçek fiyat-hacim profili değildir."
        )
        vp_chart = go.Figure(go.Bar(
            x=profile["Gözlenen mum hacminden dağıtılan hacim"],
            y=profile["Fiyat"],
            orientation="h",
            name="Dağıtılmış mum hacmi",
        ))
        vp_chart.add_hline(
            y=float(profile["POC"].iloc[0]),
            line_dash="dash",
            annotation_text=f"Yaklaşık POC: {profile['POC'].iloc[0]:.2f}",
        )
        vp_chart.update_layout(
            height=420,
            xaxis_title="Dağıtılmış hacim",
            yaxis_title="Fiyat",
        )
        st.plotly_chart(vp_chart, use_container_width=True)

# Transparency / limitations
with st.expander("Veri kaynağı, doğrulama ve sınırlar", expanded=False):
    st.markdown(
        """
        - **Derinlik:** iTick `/stock/depth` yanıtındaki `b` (alış) ve `a` (satış) dizileri.
        - **Kademe alanları:** `p` fiyat, `v` hacim; varsa `po` kademe ve `o` emir sayısı.
        - **Mum:** iTick `/stock/kline` yanıtındaki `t/o/h/l/c/v` alanları.
        - **Gerçek tick akışı:** Bu sürümde henüz yok. CVD, gerçek alıcı/satıcı işlemi,
          gerçek OFI ve işlem yönü sinyali bu sürümde sunulmaz.
        - **BVC ve hacim profili:** Mum verisinden türetilen tahmin/dağıtım yöntemleridir;
          gerçek emir veya işlem yönü olarak yorumlanmamalıdır.
        - **Yenileme:** Otomatik arka plan çağrısı yoktur. Her düğme basışı iki REST çağrısı yapar.
        """
    )

st.caption(
    "Bu panel veri görüntüleme ve teknik inceleme içindir; yatırım tavsiyesi veya otomatik emir sistemi değildir."
)
