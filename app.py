import requests
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

st.set_page_config(layout="wide", page_title="Emir Defteri Analizi")

BASE_URL = "https://api-free.itick.org"  # iTick panelindeki "API Erişim Adresi"
MARKETS = {
    "BIST (Borsa İstanbul)": {"region": "TR", "default": "THYAO"},
    "NASDAQ": {"region": "US", "default": "AAPL"},
}

HTTP_ERRORS = {
    401: "401 Yetkisiz: API anahtarı geçersiz veya süresi dolmuş.",
    403: "403 İzin yok: planınız bu endpoint'i (derinlik) desteklemiyor olabilir.",
    429: "429 Limit aşıldı: ücretsiz planda dakikada 5 istek. Biraz bekleyin.",
}


@st.cache_data(ttl=15, show_spinner=False)  # ücretsiz plan: 5 istek/dk
def fetch_depth(region, code, token):
    """iTick /stock/depth -> {'ok': bool, ...}. Simülasyon YOK."""
    try:
        r = requests.get(
            f"{BASE_URL}/stock/depth",
            params={"region": region, "code": code},
            headers={"accept": "application/json", "token": token},
            timeout=10,
        )
    except requests.RequestException as e:
        return {"ok": False, "error": f"Bağlantı hatası: {e}"}

    if r.status_code != 200:
        return {
            "ok": False,
            "error": HTTP_ERRORS.get(r.status_code, f"HTTP hatası: {r.status_code}"),
            "raw": r.text[:500],
        }

    payload = r.json()
    if payload.get("code") != 0:
        return {"ok": False, "error": f"API hatası: {payload.get('msg')}", "raw": payload}

    data = payload.get("data") or {}
    # iTick derinlik yapısı: data["b"] = alış, data["a"] = satış; her kademe {"p": fiyat, "v": hacim}
    bids, asks = data.get("b") or [], data.get("a") or []
    if not bids and not asks:
        return {
            "ok": False,
            "error": "API yanıt verdi ama alış/satış listesi boş. Seans kapalı olabilir "
                     "veya planınız derinlik verisi vermiyor olabilir.",
            "raw": payload,
        }
    return {"ok": True, "bids": bids, "asks": asks, "raw": payload}


def to_df(levels):
    rows = []
    for lv in levels:
        try:
            rows.append({"price": float(lv["p"]), "volume": float(lv["v"])})
        except (KeyError, TypeError, ValueError):
            continue
    return pd.DataFrame(rows, columns=["price", "volume"])


# --- SIDEBAR ---
st.sidebar.header("Kontrol Paneli")
market = st.sidebar.selectbox("Piyasa Seçin", list(MARKETS.keys()))
symbol = st.sidebar.text_input("Hisse Sembolü", value=MARKETS[market]["default"])
api_key = st.sidebar.text_input("iTick API Anahtarı", type="password").strip()
if st.sidebar.button("Yenile"):
    fetch_depth.clear()

region = MARKETS[market]["region"]
code = symbol.replace(".IS", "").strip().upper()

st.title("Emir Defteri Analizi (Gerçek Veri)")

if not api_key:
    st.info("Sol menüden iTick API anahtarını girin.")
    st.stop()

res = fetch_depth(region, code, api_key)

if not res["ok"]:
    st.error(f"Gerçek veri alınamadı: {res['error']}")
    if "raw" in res:
        with st.expander("API'nin döndürdüğü ham yanıt"):
            st.write(res["raw"])
    st.stop()

df_bids = to_df(res["bids"])
df_asks = to_df(res["asks"])

if df_bids.empty or df_asks.empty:
    st.error("Yanıt alındı ama kademeler okunamadı.")
    with st.expander("API'nin döndürdüğü ham yanıt"):
        st.write(res["raw"])
    st.stop()

st.success(f"iTick REST API: {code} ({region}) için gerçek derinlik verisi alındı.")

best_bid = df_bids["price"].max()
best_ask = df_asks["price"].min()
bid_vol = df_bids["volume"].sum()
ask_vol = df_asks["volume"].sum()
imbalance = bid_vol / (bid_vol + ask_vol) if (bid_vol + ask_vol) else float("nan")

c1, c2, c3, c4 = st.columns(4)
c1.metric("En iyi alış", f"{best_bid:,.2f}")
c2.metric("En iyi satış", f"{best_ask:,.2f}")
c3.metric("Spread", f"{best_ask - best_bid:,.2f}")
c4.metric("Alış hacmi payı", f"{imbalance:.1%}")
st.caption("Alış hacmi payı = alış kademelerindeki toplam hacim / (alış + satış toplam hacmi). "
           "Yalnızca API'nin döndürdüğü kademeleri kapsar.")

fig = go.Figure()
fig.add_trace(go.Bar(y=df_bids["price"], x=df_bids["volume"], orientation="h",
                     name="Alış", marker_color="green"))
fig.add_trace(go.Bar(y=df_asks["price"], x=df_asks["volume"], orientation="h",
                     name="Satış", marker_color="red"))
fig.update_layout(barmode="overlay", height=450, xaxis_title="Hacim", yaxis_title="Fiyat",
                  margin=dict(l=0, r=0, t=10, b=0))
st.plotly_chart(fig, width="stretch")

left, right = st.columns(2)
left.subheader("Alış kademeleri")
left.dataframe(df_bids.sort_values("price", ascending=False), width="stretch")
right.subheader("Satış kademeleri")
right.dataframe(df_asks.sort_values("price"), width="stretch")

with st.expander("API'nin döndürdüğü ham yanıt"):
    st.write(res["raw"])
