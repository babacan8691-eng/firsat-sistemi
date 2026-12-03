import json
import threading
import time
from collections import deque

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import requests
import streamlit as st
from plotly.subplots import make_subplots

import analytics as A

try:
    import websocket  # pip: websocket-client
except ImportError:
    websocket = None

REST_BASE = "https://api-free.itick.org"
TZ = A.TZ
MARKETS = {
    "BIST (Borsa İstanbul)": {"region": "TR", "default": "THYAO"},
    "NASDAQ": {"region": "US", "default": "AAPL"},
}
HTTP_ERRORS = {
    401: "401 Yetkisiz: API anahtarı geçersiz/süresi dolmuş.",
    403: "403 İzin yok: planınız bu endpoint'i desteklemiyor olabilir.",
    429: "429 Limit aşıldı (ücretsiz plan: dakikada 5 istek).",
}


# =============================================================== VERİ TOPLAYICI
class Collector:
    """Arka planda gerçek veriyi toplar. Hiçbir yerde sentetik/simüle veri üretmez."""

    def __init__(self, region, code, token, ws_url, kline_limit):
        self.region, self.code, self.token = region, code, token
        self.ws_url, self.kline_limit = ws_url, kline_limit
        self.lock = threading.Lock()
        self.ticks = deque(maxlen=30000)
        self.books = deque(maxlen=8000)
        self.snaps = deque(maxlen=8000)
        self.kl_rows, self.kl_at = [], 0.0
        self.errors = deque(maxlen=20)
        self.samples = {}
        self.calls = deque()
        self.block_until = 0.0
        self.ws, self.ws_state = None, "kapalı"
        self.ws_last = self.ws_depth_last = 0.0
        self.sub_sent = False
        self.stop = False
        self.sig_params = (0.10, 5, 0.40)  # (gösterge eşiği, pencere dk, bileşik eşik)
        threading.Thread(target=self._run, daemon=True).start()
        if websocket is not None:
            threading.Thread(target=self._ws_loop, daemon=True).start()

    # ---------- yardımcılar
    def _err(self, msg):
        self.errors.append((time.time(), str(msg)[:300]))

    @staticmethod
    def _lv(x):
        out = []
        for it in x or []:
            try:
                out.append((float(it["p"]), float(it["v"])))
            except Exception:
                pass
        return out

    def _add_book(self, b, a, src):
        bids, asks = self._lv(b), self._lv(a)
        if bids or asks:
            with self.lock:
                self.books.append({"t": int(time.time() * 1000), "bids": bids, "asks": asks, "src": src})

    def _add_tick(self, d):
        price = d.get("ld", d.get("p"))
        with self.lock:
            self.ticks.append({"t": d.get("t") or int(time.time() * 1000), "p": price,
                               "v": d.get("v"), "d": d.get("d"), "te": d.get("te")})

    # ---------- REST (dakikada en çok 4 istek; ücretsiz plan sınırı 5)
    def _rest(self, path, params):
        now = time.time()
        while self.calls and now - self.calls[0] > 60:
            self.calls.popleft()
        if len(self.calls) >= 4 or now < self.block_until:
            return None, "limit"
        self.calls.append(now)
        try:
            r = requests.get(REST_BASE + path, params=params, timeout=10,
                             headers={"accept": "application/json", "token": self.token})
        except requests.RequestException as e:
            self._err(f"{path}: bağlantı hatası: {e}")
            return None, "net"
        if r.status_code == 429:
            self.block_until = now + 60
        if r.status_code != 200:
            self._err(f"{path}: {HTTP_ERRORS.get(r.status_code, 'HTTP ' + str(r.status_code))}")
            return None, "http"
        p = r.json()
        if p.get("code") != 0:
            self._err(f"{path}: API hatası: {p.get('msg')}")
            return None, "api"
        return p.get("data"), None

    def _run(self):
        last_depth = last_snap = 0.0
        while not self.stop:
            now = time.time()
            try:
                if now - self.kl_at > 300:
                    data, e = self._rest("/stock/kline", {"region": self.region, "code": self.code,
                                                          "kType": 1, "limit": self.kline_limit})
                    if e != "limit":
                        self.kl_at = now if e is None else now - 240  # hata: 60 sn sonra tekrar dene
                        if isinstance(data, list):
                            self.kl_rows = data
                if now - self.ws_depth_last > 30 and now - last_depth > 20:  # WS derinlik yoksa REST
                    data, e = self._rest("/stock/depth", {"region": self.region, "code": self.code})
                    if e != "limit":
                        last_depth = now
                        if isinstance(data, dict):
                            self._add_book(data.get("b"), data.get("a"), "rest")
                if now - last_snap >= 30:
                    last_snap = now
                    self._snapshot()
            except Exception as ex:
                self._err(f"döngü: {ex}")
            time.sleep(1)

    # ---------- WebSocket
    def _ws_loop(self):
        while not self.stop:
            try:
                self.ws_state, self.sub_sent = "bağlanıyor", False
                self.ws = websocket.WebSocketApp(
                    self.ws_url, header={"token": self.token}, on_open=self._on_open,
                    on_message=self._on_msg, on_error=lambda w, e: self._err(f"WS hata: {e}"),
                    on_close=lambda w, c, m: self._err(f"WS kapandı: {c} {m}"))
                self.ws.run_forever()
            except Exception as e:
                self._err(f"WS: {e}")
            self.ws_state = "kapalı"
            for _ in range(15):
                if self.stop:
                    return
                time.sleep(1)

    def _on_open(self, ws):
        self.ws_state = "bağlı"
        threading.Thread(target=self._pinger, args=(ws,), daemon=True).start()
        threading.Timer(3.0, self._subscribe, args=(ws,)).start()

    def _pinger(self, ws):
        while not self.stop and self.ws is ws and ws.keep_running:
            time.sleep(30)
            try:
                ws.send(json.dumps({"ac": "ping", "params": str(int(time.time() * 1000))}))
            except Exception:
                return

    def _subscribe(self, ws):
        if self.sub_sent or self.stop:
            return
        self.sub_sent = True
        try:
            ws.send(json.dumps({"ac": "subscribe", "params": f"{self.code}${self.region}", "types": "tick,depth"}))
        except Exception as e:
            self._err(f"WS abonelik gönderilemedi: {e}")

    def _on_msg(self, ws, message):
        self.ws_last = time.time()
        try:
            msg = json.loads(message)
        except Exception:
            return
        if msg.get("ac") == "ping":
            try:
                ws.send(json.dumps({"ac": "pong", "params": msg.get("params")}))
            except Exception:
                pass
            return
        ra = msg.get("resAc")
        if ra == "auth":
            self.samples["auth"] = msg
            if msg.get("code") == 1:
                self._subscribe(ws)
            else:
                self._err(f"WS kimlik doğrulama: {msg}")
            return
        if ra == "subscribe":
            self.samples["subscribe"] = msg
            if msg.get("code") != 1:
                self._err(f"WS abonelik yanıtı: {msg}")
            return
        d = msg.get("data")
        if isinstance(d, dict):
            typ = d.get("type")
            self.samples[str(typ)] = d
            if typ == "tick":
                self._add_tick(d)
            elif typ == "depth":
                self._add_book(d.get("b"), d.get("a"), "ws")
                self.ws_depth_last = time.time()
            return
        self.samples["diğer"] = msg
        if msg.get("code") not in (None, 1):
            self._err(f"WS mesajı: {msg}")

    # ---------- analiz girdileri / anlık kayıt
    def build(self):
        with self.lock:
            ticks, books, kl = list(self.ticks), list(self.books), list(self.kl_rows)
        tdf, tmeta = A.ticks_to_df(ticks) if ticks else (pd.DataFrame(), {"cumulative": False})
        bdf = A.books_to_df(books) if books else pd.DataFrame()
        kdf = A.klines_to_df(kl) if kl else pd.DataFrame()
        bv = A.bvc(kdf) if len(kdf) > 5 else None
        return tdf, tmeta, bdf, kdf, bv

    def _snapshot(self):
        tdf, _, bdf, _, bv = self.build()
        thr, win, cthr = self.sig_params
        S = A.compute_signals(tdf if len(tdf) else None, bdf if len(bdf) else None, bv, thr, win)
        mid = bdf["mid"].iloc[-1] if len(bdf) else (tdf["price"].iloc[-1] if len(tdf) else None)
        if not S or mid is None:
            return
        comp = A.composite(S)
        row = {"time": pd.Timestamp.now(tz=TZ), "mid": float(mid), "comp": comp, "comp_sign": A.sgn(comp, cthr)}
        for k, (v, s) in S.items():
            row["s:" + k], row["v:" + k] = s, v
        with self.lock:
            self.snaps.append(row)


@st.cache_resource(show_spinner=False)
def registry():
    return []


@st.cache_resource(show_spinner=False)
def get_collector(region, code, token, ws_url, kline_limit):
    reg = registry()
    for c in reg:
        c.stop = True
        try:
            c.ws.close()
        except Exception:
            pass
    reg.clear()
    c = Collector(region, code, token, ws_url, kline_limit)
    reg.append(c)
    return c


# =============================================================== ARAYÜZ
st.set_page_config(layout="wide", page_title="Emir Akışı Analiz Sistemi")
st.sidebar.header("Kontrol Paneli")
market = st.sidebar.selectbox("Piyasa", list(MARKETS.keys()))
symbol = st.sidebar.text_input("Hisse Sembolü", value=MARKETS[market]["default"])
api_key = st.sidebar.text_input("iTick API Anahtarı", type="password").strip()
ws_url = st.sidebar.selectbox("WebSocket adresi", ["wss://api-free.itick.org/stock", "wss://api.itick.org/stock"])
st.sidebar.subheader("Parametreler (ayarlanmamış varsayılanlar)")
thr = st.sidebar.slider("Gösterge nötr eşiği (|değer| altı = nötr)", 0.0, 0.5, 0.10, 0.01)
win = st.sidebar.slider("Sinyal penceresi (dk)", 1, 30, 5)
cthr = st.sidebar.slider("Bileşik skor eşiği", 0.1, 1.0, 0.40, 0.05)
vpin_n = st.sidebar.slider("VPIN pencere (kova sayısı)", 5, 50, 20)
nbins = st.sidebar.slider("Hacim profili kademe sayısı", 20, 80, 40)
vz_thr = st.sidebar.slider("Emilim adayı: hacim z eşiği", 1.0, 4.0, 2.0, 0.5)
kl_limit = st.sidebar.number_input("1 dk mum sayısı", 60, 1000, 300, 20)

region = MARKETS[market]["region"]
code = symbol.replace(".IS", "").strip().upper()
st.title("Emir Akışı Analiz Sistemi (yalnızca gerçek veri)")
if not api_key or not code:
    st.info("Sol menüden iTick API anahtarını ve sembolü girin.")
    st.stop()
if websocket is None:
    st.warning("Canlı işlem (tick) akışı için `requirements.txt` dosyasına `websocket-client` satırını ekleyin. "
               "Eklenene kadar yalnızca REST verisiyle çalışır.")

col = get_collector(region, code, api_key, ws_url, int(kl_limit))
col.sig_params = (thr, win, cthr)
P = {"nbins": nbins, "vpin_n": vpin_n, "vz": vz_thr, "thr": thr, "win": win, "cthr": cthr}


def ago(ts):
    return "yok" if not ts else f"{max(time.time() - ts, 0):.0f} sn önce"


def style(fig, h=320):
    fig.update_layout(height=h, margin=dict(l=0, r=0, t=30, b=0), legend=dict(orientation="h"))
    return fig


@st.fragment(run_every=5)
def status_live():
    now = time.time()
    recent = sum(1 for t in list(col.calls) if now - t <= 60)
    with col.lock:
        nt, nb = len(col.ticks), len(col.books)
    c = st.columns(6)
    c[0].metric("WebSocket", col.ws_state)
    c[1].metric("Son WS mesajı", ago(col.ws_last))
    c[2].metric("Tick sayısı", f"{nt:,}")
    c[3].metric("Defter kaydı", f"{nb:,}")
    c[4].metric("1 dk mum", f"{len(col.kl_rows):,}")
    c[5].metric("REST (son 60 sn)", f"{recent}/5")
    if col.errors:
        with st.expander(f"Son hatalar ({len(col.errors)})"):
            for ts, m in reversed(list(col.errors)):
                st.write(f"{pd.Timestamp(ts, unit='s', tz='UTC').tz_convert(TZ):%H:%M:%S} — {m}")


status_live()
tab1, tab2, tab3, tab4 = st.tabs(["Canlı Alıcı/Satıcı", "Akış Tahmini (1 dk mum)", "Konsensüs & Doğrulama", "Veri Kontrolü"])


# ---------------------------------------------------------------- Sekme 1
@st.fragment(run_every=5)
def live_tab():
    tdf, tmeta, bdf, kdf, bv = col.build()
    st.subheader("Emir defteri")
    if bdf.empty:
        st.warning("Henüz emir defteri verisi gelmedi (WS derinlik akışı ya da REST yanıtı bekleniyor).")
    else:
        last = bdf.iloc[-1]
        c = st.columns(6)
        c[0].metric("En iyi alış", f"{last.bb:,.2f}")
        c[1].metric("En iyi satış", f"{last.ab:,.2f}")
        c[2].metric("Spread", f"{last.ab - last.bb:,.2f}")
        c[3].metric("Mikrofiyat − orta", f"{last.micro - last.mid:+.3f}")
        c[4].metric("L1 alış payı", f"{last.bq / (last.bq + last.aq):.1%}" if last.bq + last.aq else "yok")
        c[5].metric("Tüm kademe alış payı", f"{last.bsum / (last.bsum + last.asum):.1%}" if last.bsum + last.asum else "yok")
        st.caption(f"Kaynak: {last.src} · {int(last.nb)} alış / {int(last.na)} satış kademesi · {ago(last.t / 1000)}")
        with col.lock:
            bk = col.books[-1]
        if bk["bids"] and bk["asks"]:
            prices = [p for p, _ in bk["bids"] + bk["asks"]]
            span = (max(prices) - min(prices)) or 0.25
            fig = go.Figure()
            fig.add_trace(go.Bar(y=[p for p, _ in bk["bids"]], x=[q for _, q in bk["bids"]], orientation="h",
                                 name="Alış", marker_color="green", width=span / 12))
            fig.add_trace(go.Bar(y=[p for p, _ in bk["asks"]], x=[q for _, q in bk["asks"]], orientation="h",
                                 name="Satış", marker_color="red", width=span / 12))
            st.plotly_chart(style(fig, 300).update_layout(barmode="overlay", xaxis_title="Hacim", yaxis_title="Fiyat"),
                            width="stretch")
        w = bdf[bdf["time"] > bdf["time"].max() - pd.Timedelta(minutes=15)]
        if len(w) > 3:
            f1 = go.Figure()
            f1.add_trace(go.Scatter(x=w["time"], y=w["mid"], name="Orta fiyat"))
            f1.add_trace(go.Scatter(x=w["time"], y=w["micro"], name="Mikrofiyat"))
            st.plotly_chart(style(f1, 260).update_layout(title="Orta fiyat ve mikrofiyat (son 15 dk)"), width="stretch")
            f2 = go.Figure(go.Scatter(x=w["time"], y=w["ofi"].cumsum(), name="Kümülatif OFI"))
            st.plotly_chart(style(f2, 240).update_layout(title="Kümülatif emir akışı dengesizliği (OFI, son 15 dk)"),
                            width="stretch")
    st.subheader("İşlem akışı (gerçek tick)")
    if tdf.empty:
        st.info("Tick verisi gelmiyor. İşlem bazında gerçek alıcı/satıcı ayrımı tick akışı olmadan hesaplanmaz. "
                "'Veri Kontrolü' sekmesinden WS durumuna bakın; 'Akış Tahmini' sekmesi 1 dk mumlardan TAHMİN üretir.")
        return
    if tmeta["cumulative"]:
        st.warning("Tick `v` alanı kümülatif görünüyor; işlem büyüklüğü ardışık farktan türetildi.")
    src = tdf["side_src"].value_counts()
    st.caption("Yön kaynağı: " + ", ".join(f"{k}: {v:,}" for k, v in src.items())
               + " (borsa = tick içindeki yön alanı; tick-kuralı = fiyat değişimine göre çıkarım)")
    st.dataframe(A.flow_windows(tdf).round(3), width="stretch", hide_index=True)
    ref = tdf["time"].max()
    t30 = tdf[tdf["time"] > ref - pd.Timedelta(minutes=30)]
    fig = make_subplots(specs=[[{"secondary_y": True}]])
    fig.add_trace(go.Scatter(x=t30["time"], y=t30["price"], name="Fiyat"), secondary_y=False)
    fig.add_trace(go.Scatter(x=t30["time"], y=t30["cvd"] - t30["cvd"].iloc[0], name="Kümülatif delta"), secondary_y=True)
    st.plotly_chart(style(fig, 300).update_layout(title="Fiyat ve kümülatif delta (son 30 dk)"), width="stretch")
    thr_q, lt = A.large_trades(tdf)
    if thr_q is None:
        st.caption("Büyük işlem tespiti için en az 100 tick toplanmalı.")
    else:
        st.write(f"Büyük işlemler (toplanan işlemlerin en büyük %5'i, ≥ {thr_q:,.0f} adet), son 15 dk:")
        st.dataframe(lt.assign(side=lt["side"].map({1.0: "Alıcı", -1.0: "Satıcı", 0.0: "?"})).round(3),
                     width="stretch", hide_index=True)
    ky = A.kyle_lambda(tdf)
    if ky:
        st.write(f"Kyle λ (30 sn aralık, n={ky['n']}): 1000 adet net alıcı akışı başına fiyat etkisi = "
                 f"**{ky['lambda_per_1000']:+.4f}** (t={ky['t']:.1f}, R²={ky['r2']:.3f}). "
                 "t-değeri küçükse tahmin güvenilir değildir.")
    else:
        st.caption("Kyle λ için en az 20 adet 30 sn aralık gerekir.")


# ---------------------------------------------------------------- Sekme 2
@st.fragment(run_every=60)
def kline_tab():
    tdf, tmeta, bdf, kdf, bv = col.build()
    if kdf.empty:
        st.warning("1 dk mum verisi alınamadı. 'Veri Kontrolü' sekmesindeki hatalara bakın.")
        return
    st.info("Bu sekmedeki alıcı/satıcı hacmi **tahmindir** (BVC yöntemi: mum içi fiyat değişiminden hacim bölüştürme). "
            "Borsadan gelen gerçek alıcı/satıcı değildir; gerçeği 'Canlı' sekmesindeki tick verisidir.")
    sess = A.latest_session(kdf)
    st.caption(f"Yüklenen {len(kdf)} mum · son seans {len(sess)} mum · son mum {kdf.index[-1]:%d.%m %H:%M}")
    fig = go.Figure(go.Candlestick(x=sess.index, open=sess["open"], high=sess["high"], low=sess["low"],
                                   close=sess["close"], name="Fiyat"))
    if len(sess) >= 2:
        vw, sd = A.vwap_bands(sess)
        fig.add_trace(go.Scatter(x=sess.index, y=vw, name="VWAP", line=dict(color="orange")))
        for m in (1, 2):
            fig.add_trace(go.Scatter(x=sess.index, y=vw + m * sd, name=f"+{m}σ", line=dict(dash="dot", width=1)))
            fig.add_trace(go.Scatter(x=sess.index, y=vw - m * sd, name=f"-{m}σ", line=dict(dash="dot", width=1)))
    vp = A.volume_profile(sess, P["nbins"]) if len(sess) >= 10 else None
    if vp:
        for k, nm in (("poc", "POC"), ("val", "VAL"), ("vah", "VAH")):
            fig.add_hline(y=vp[k], line_dash="dash", annotation_text=f"{nm} {vp[k]:.2f}")
    fig.update_layout(xaxis_rangeslider_visible=False)
    st.plotly_chart(style(fig, 420), width="stretch")
    sb = bv.loc[sess.index]
    f2 = make_subplots(specs=[[{"secondary_y": True}]])
    f2.add_trace(go.Bar(x=sb.index, y=sb["delta"], name="Tahmini delta"), secondary_y=False)
    f2.add_trace(go.Scatter(x=sb.index, y=sb["cvd"] - sb["cvd"].iloc[0], name="Kümülatif tahmini delta"), secondary_y=True)
    st.plotly_chart(style(f2, 280).update_layout(title="Tahmini alıcı−satıcı hacim farkı (BVC)"), width="stretch")
    vs = A.vpin_summary(bv["buy"].values, bv["sell"].values, P["vpin_n"])
    if vs:
        c = st.columns(2)
        c[0].metric("VPIN (mum bazlı, tahmini)", f"{vs['last']:.3f}")
        c[1].metric("Yüklenen pencere içindeki yüzdelik", f"{vs['pct']:.0%}")
        st.plotly_chart(style(go.Figure(go.Scatter(y=vs["series"].values, name="VPIN")), 220), width="stretch")
        st.caption("Yüksek yüzdelik: hacim dengesizliği kendi geçmişine göre yüksek. Yön göstermez, 'zehirli akış' riskini ölçer.")
    else:
        st.caption("VPIN için yeterli hacim kovası oluşmadı.")
    c = st.columns(2)
    with c[0]:
        st.write("**Fiyat dinamiği (son seans)**")
        for q in (5, 15):
            r = A.variance_ratio(sess["close"], q) if len(sess) > 20 else None
            if r:
                yon = ("trend/momentum eğilimi" if r["z"] > 1.96 else
                       "ortalamaya dönüş eğilimi" if r["z"] < -1.96 else "rassal yürüyüşten ayırt edilemiyor")
                st.write(f"VR({q}) = {r['vr']:.3f} (z={r['z']:.2f}, n={r['n']}) → {yon}")
            else:
                st.write(f"VR({q}): yetersiz veri (en az {10 * q} getiri gerekir)")
    with c[1]:
        rs = A.rogers_satchell_bp(sess).dropna()
        if len(rs):
          
