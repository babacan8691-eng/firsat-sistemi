import json
import math
from typing import Dict, List, Optional, Tuple

import numpy as np
import pandas as pd
import requests
import streamlit as st

try:
    import yfinance as yf
except ImportError:
    yf = None


st.set_page_config(
    page_title="Net Karar & Veri Kontrol Sistemi",
    page_icon="📐",
    layout="wide",
)

# 1x Nakit & Helal Referans Havuzları (Uyumsuz/muğlak hisseler ana havuza alınmaz)
NASDAQ_HELAL_HAVUZ: List[Dict[str, str]] = [
    {"sembol": "COST", "ad": "Costco Wholesale Corp.", "api_us": "COST", "api_eod": "COST.US"},
    {"sembol": "GILD", "ad": "Gilead Sciences Inc.", "api_us": "GILD", "api_eod": "GILD.US"},
    {"sembol": "MSFT", "ad": "Microsoft Corp.", "api_us": "MSFT", "api_eod": "MSFT.US"},
    {"sembol": "AAPL", "ad": "Apple Inc.", "api_us": "AAPL", "api_eod": "AAPL.US"},
    {"sembol": "ADBE", "ad": "Adobe Inc.", "api_us": "ADBE", "api_eod": "ADBE.US"},
    {"sembol": "ISRG", "ad": "Intuitive Surgical Inc.", "api_us": "ISRG", "api_eod": "ISRG.US"},
    {"sembol": "CSCO", "ad": "Cisco Systems Inc.", "api_us": "CSCO", "api_eod": "CSCO.US"},
    {"sembol": "ASML", "ad": "ASML Holding N.V.", "api_us": "ASML", "api_eod": "ASML.US"},
]

BIST_KATILIM_HAVUZ: List[Dict[str, str]] = [
    {"sembol": "THYAO", "ad": "Türk Hava Yolları", "api_us": "THYAO.IS", "api_eod": "THYAO.IS"},
    {"sembol": "ASELS", "ad": "Aselsan Elektronik", "api_us": "ASELS.IS", "api_eod": "ASELS.IS"},
    {"sembol": "TUPRS", "ad": "Tüpraş", "api_us": "TUPRS.IS", "api_eod": "TUPRS.IS"},
    {"sembol": "BIMAS", "ad": "BİM Birleşik Mağazalar", "api_us": "BIMAS.IS", "api_eod": "BIMAS.IS"},
    {"sembol": "EREGL", "ad": "Ereğli Demir Çelik", "api_us": "EREGL.IS", "api_eod": "EREGL.IS"},
    {"sembol": "KCHOL", "ad": "Koç Holding", "api_us": "KCHOL.IS", "api_eod": "KCHOL.IS"},
    {"sembol": "SAHOL", "ad": "Sabancı Holding", "api_us": "SAHOL.IS", "api_eod": "SAHOL.IS"},
    {"sembol": "ENKAI", "ad": "Enka İnşaat", "api_us": "ENKAI.IS", "api_eod": "ENKAI.IS"},
]


def _get_secret(key: str) -> str:
    try:
        if key in st.secrets:
            return str(st.secrets[key]).strip()
    except Exception:
        pass
    return ""


@st.cache_data(ttl=900, show_spinner=False)
def veri_cek_yfinance(ticker: str, gun_sayisi: int = 90) -> Optional[pd.DataFrame]:
    if yf is None:
        return None
    try:
        period_map = "3mo" if gun_sayisi <= 90 else "6mo"
        df = yf.download(ticker, period=period_map, interval="1d", auto_adjust=True, progress=False)
        if df is None or df.empty:
            return None
        if isinstance(df.columns, pd.MultiIndex):
            df.columns = [col[0] for col in df.columns]
        gerekli = {"Open", "High", "Low", "Close", "Volume"}
        if not gerekli.issubset(set(df.columns)):
            return None
        df = df[["Open", "High", "Low", "Close", "Volume"]].dropna().copy()
        df.index = pd.to_datetime(df.index)
        return df.tail(max(gun_sayisi, 35))
    except Exception:
        return None


@st.cache_data(ttl=900, show_spinner=False)
def veri_cek_eodhd(eod_symbol: str, api_key: str, gun_sayisi: int = 90) -> Optional[pd.DataFrame]:
    if not api_key:
        return None
    try:
        url = f"https://eodhd.com/api/eod/{eod_symbol}"
        params = {"api_token": api_key, "fmt": "json", "order": "d", "limit": max(gun_sayisi, 35)}
        resp = requests.get(url, params=params, timeout=12)
        if resp.status_code != 200:
            return None
        data = resp.json()
        if not isinstance(data, list) or len(data) < 25:
            return None
        df = pd.DataFrame(data)
        df = df.rename(
            columns={
                "date": "Date",
                "open": "Open",
                "high": "High",
                "low": "Low",
                "adjusted_close": "Close",
                "volume": "Volume",
            }
        )
        if "Close" not in df.columns and "close" in df.columns:
            df["Close"] = df["close"]
        gerekli = {"Date", "Open", "High", "Low", "Close", "Volume"}
        if not gerekli.issubset(set(df.columns)):
            return None
        df["Date"] = pd.to_datetime(df["Date"])
        df = df.sort_values("Date").set_index("Date")
        for c in ["Open", "High", "Low", "Close", "Volume"]:
            df[c] = pd.to_numeric(df[c], errors="coerce")
        df = df[["Open", "High", "Low", "Close", "Volume"]].dropna()
        return df.tail(max(gun_sayisi, 35))
    except Exception:
        return None


@st.cache_data(ttl=900, show_spinner=False)
def veri_cek_twelvedata(symbol: str, api_key: str, gun_sayisi: int = 90) -> Optional[pd.DataFrame]:
    if not api_key:
        return None
    try:
        clean_sym = symbol.replace(".IS", "")
        params = {
            "symbol": clean_sym,
            "interval": "1day",
            "outputsize": max(gun_sayisi, 35),
            "apikey": api_key,
        }
        if symbol.endswith(".IS"):
            params["exchange"] = "BIST"
        resp = requests.get("https://api.twelvedata.com/time_series", params=params, timeout=12)
        if resp.status_code != 200:
            return None
        payload = resp.json()
        values = payload.get("values")
        if not isinstance(values, list) or len(values) < 25:
            return None
        df = pd.DataFrame(values)
        df = df.rename(
            columns={
                "datetime": "Date",
                "open": "Open",
                "high": "High",
                "low": "Low",
                "close": "Close",
                "volume": "Volume",
            }
        )
        df["Date"] = pd.to_datetime(df["Date"])
        df = df.sort_values("Date").set_index("Date")
        for c in ["Open", "High", "Low", "Close", "Volume"]:
            df[c] = pd.to_numeric(df[c], errors="coerce")
        df = df[["Open", "High", "Low", "Close", "Volume"]].dropna()
        return df.tail(max(gun_sayisi, 35))
    except Exception:
        return None


def hisse_verisi_getir(
    item: Dict[str, str],
    kaynak: str,
    eodhd_key: str,
    td_key: str,
) -> Tuple[Optional[pd.DataFrame], str]:
    if kaynak == "EODHD API":
        df = veri_cek_eodhd(item["api_eod"], eodhd_key)
        if df is not None and len(df) >= 22:
            return df, "EODHD API"
    elif kaynak == "Twelve Data API":
        df = veri_cek_twelvedata(item["api_us"], td_key)
        if df is not None and len(df) >= 22:
            return df, "Twelve Data API"

    df_yf = veri_cek_yfinance(item["api_us"])
    if df_yf is not None and len(df_yf) >= 22:
        return df_yf, "Yahoo Finance (Gün Sonu)"
    return None, "Veri Alınamadı"


def derin_matematik_analiz(
    df: pd.DataFrame,
    aylik_islem: int,
    esikler: Dict[str, float],
    olay_uyarisi_var: bool,
) -> Dict[str, object]:
    son = df.iloc[-1]
    onceki = df.iloc[-2]

    kapanis = float(son["Close"])
    acilis = float(son["Open"])
    yuksek = float(son["High"])
    dusuk = float(son["Low"])
    hacim_son = float(son["Volume"])
    onceki_kapanis = float(onceki["Close"])

    # 1. Hacim Yoğunluğu & 3 Günlük Hacim İvmesi
    ort_hacim_20 = float(df["Volume"].iloc[-21:-1].mean()) if len(df) >= 21 else float(df["Volume"].mean())
    rvol_20 = round(hacim_son / max(ort_hacim_20, 1.0), 2)

    hacim_3g = float(df["Volume"].iloc[-3:].mean())
    hacim_10g_once = float(df["Volume"].iloc[-13:-3].mean()) if len(df) >= 13 else ort_hacim_20
    hacim_ivme_3g = round(hacim_3g / max(hacim_10g_once, 1.0), 2)

    # 2. Fiyat Sıkışma Oranı & Aralık Tutarlılığı
    aralik_pct_serisi = ((df["High"] - df["Low"]) / df["Close"].replace(0, np.nan)) * 100.0
    aralik_pct_serisi = aralik_pct_serisi.dropna()

    kisa_aralik_2g = float(aralik_pct_serisi.iloc[-2:].mean())
    orta_aralik_10g = float(aralik_pct_serisi.iloc[-10:].mean())
    sikisma_orani = round(kisa_aralik_2g / max(orta_aralik_10g, 1e-6), 2)

    aralik_10g_slice = aralik_pct_serisi.iloc[-10:]
    aralik_std = float(aralik_10g_slice.std(ddof=1)) if len(aralik_10g_slice) > 1 else 0.0
    aralik_stabilite = round(1.0 / (1.0 + (aralik_std / max(orta_aralik_10g, 1e-6))), 2)

    # 3. Kapanış Konumu (CLV) + Gecelik & Seans İçi Hareket
    hl_fark = max(yuksek - dusuk, 1e-9)
    clv = round(((kapanis - dusuk) - (yuksek - kapanis)) / hl_fark, 2)
    gecelik_pct = round(((acilis - onceki_kapanis) / max(onceki_kapanis, 1e-9)) * 100.0, 2)
    seans_ici_pct = round(((kapanis - acilis) / max(acilis, 1e-9)) * 100.0, 2)

    # 4. Yol Verimliliği (6 Günlük) & 5 Günlük Net Değişim
    pencere = df["Close"].iloc[-7:] if len(df) >= 7 else df["Close"]
    net_yol = abs(float(pencere.iloc[-1]) - float(pencere.iloc[0]))
    toplam_adim = float(pencere.diff().abs().dropna().sum())
    verimlilik = round(min(1.0, net_yol / max(toplam_adim, 1e-9)), 2)

    kapanis_5g_once = float(df["Close"].iloc[-6]) if len(df) >= 6 else onceki_kapanis
    net_degisim_5g = round(((kapanis - kapanis_5g_once) / max(kapanis_5g_once, 1e-9)) * 100.0, 2)

    # 5. İstatistiksel Z-Skoru (20 Günlük)
    kapanis_20g = df["Close"].iloc[-20:]
    ort_20g = float(kapanis_20g.mean())
    std_20g = float(kapanis_20g.std(ddof=1)) if len(kapanis_20g) > 1 else 1e-9
    z_skoru_20 = round((kapanis - ort_20g) / max(std_20g, 1e-9), 2)

    # Dinamik Plan (%2-%5 Hedef Bandı, Yarısı Kadar Zarar Kes, En Fazla 3 Gün)
    ham_hedef = 2.0 + (max(0.0, verimlilik) * 2.0) + (max(0.0, rvol_20 - 1.0) * 0.4)
    hedef_pct = round(float(np.clip(ham_hedef, 2.0, 5.0)), 2)
    stop_pct = round(hedef_pct * 0.5, 2)

    # Tek Tek Şart Denetimi (Kararsızlık Yok: Hepsi Tamam Olmalı)
    kontroller = {
        "1x & Helal": True,
        "Aylik Kota (<7)": aylik_islem < 7,
        "3 Gun Olay Yok": not olay_uyarisi_var,
        f"Hacim >= {esikler['rvol_min']:.2f}x": rvol_20 >= esikler["rvol_min"],
        f"Hacim Ivmesi >= {esikler['ivme_min']:.2f}x": hacim_ivme_3g >= esikler["ivme_min"],
        f"Sikisma <= {esikler['sikisma_max']:.2f}": sikisma_orani <= esikler["sikisma_max"],
        f"Z-Skoru [-0.5..1.5]": -0.50 <= z_skoru_20 <= 1.50,
        f"Kapanis Konumu (CLV) >= {esikler['clv_min']:.2f}": clv >= esikler["clv_min"],
        f"Verimlilik >= {esikler['verimlilik_min']:.2f}": verimlilik >= esikler["verimlilik_min"],
    }

    tum_sartlar_tamam = all(kontroller.values())
    net_karar = "İŞLEM ŞARTI TAM" if tum_sartlar_tamam else "PAS"

    return {
        "son_fiyat": round(kapanis, 2),
        "rvol_20": rvol_20,
        "hacim_ivme_3g": hacim_ivme_3g,
        "sikisma_orani": sikisma_orani,
        "aralik_stabilite": aralik_stabilite,
        "clv": clv,
        "gecelik_pct": gecelik_pct,
        "seans_ici_pct": seans_ici_pct,
        "verimlilik": verimlilik,
        "net_degisim_5g": net_degisim_5g,
        "z_skoru_20": z_skoru_20,
        "hedef_pct": hedef_pct,
        "stop_pct": stop_pct,
        "sure_gun": "1–3 Gün",
        "net_karar": net_karar,
        "tum_sartlar_tamam": tum_sartlar_tamam,
        "kontroller": kontroller,
        "son_tarih": str(df.index[-1].date()),
    }


st.title("Net Karar & Veri Kontrol Sistemi")
st.caption(
    "1x Nakit & Helal Süzgeç (Otomatik İşlem Yok) • Hedef: %2–%5 • Süre: En fazla 3 gün • Aylık hedef tempo: 3–7 işlem"
)

with st.sidebar:
    st.subheader("Veri & Kural Ayarları")
    veri_kaynagi = st.selectbox(
        "Veri Kaynağı",
        ["Yahoo Finance (Gün Sonu)", "EODHD API", "Twelve Data API"],
        index=0,
    )
    eodhd_key = st.text_input(
        "EODHD API Anahtarı (İsteğe Bağlı)",
        value=_get_secret("EODHD_API_KEY"),
        type="password",
    )
    td_key = st.text_input(
        "Twelve Data API Anahtarı (İsteğe Bağlı)",
        value=_get_secret("TWELVEDATA_API_KEY"),
        type="password",
    )
    olay_uyarisi = st.checkbox("Önümüzdeki 1–3 Gün Kritik Bilanço/Olay Var", value=False)

    st.markdown("---")
    st.markdown("**Ayrı Metrik Eşikleri**")
    rvol_min = st.slider("Min. Hacim Çarpanı (RVOL_20)", 1.10, 3.00, 1.75, 0.05)
    ivme_min = st.slider("Min. 3G Hacim İvmesi", 0.80, 2.50, 1.15, 0.05)
    sikisma_max = st.slider("Maks. Sıkışma Oranı", 0.30, 1.00, 0.65, 0.05)
    clv_min = st.slider("Min. Kapanış Konumu (CLV)", -0.20, 0.80, 0.25, 0.05)
    verimlilik_min = st.slider("Min. Yol Verimliliği", 0.05, 0.80, 0.35, 0.05)

esikler = {
    "rvol_min": rvol_min,
    "ivme_min": ivme_min,
    "sikisma_max": sikisma_max,
    "clv_min": clv_min,
    "verimlilik_min": verimlilik_min,
}

col_piyasa, col_kota, col_pas = st.columns([2, 2, 2])
with col_piyasa:
    piyasa = st.radio("Piyasa Seçimi", ["NASDAQ", "BIST"], horizontal=True)
with col_kota:
    aylik_islem = st.number_input("Bu Ay Açılan İşlem", min_value=0, max_value=30, value=3, step=1)
with col_pas:
    st.write("")
    st.write("")
    pas_goster = st.checkbox("Şartı sağlamayan (PAS) hisseleri de altta listele", value=False)

havuz = NASDAQ_HELAL_HAVUZ if piyasa == "NASDAQ" else BIST_KATILIM_HAVUZ

sonuclar: List[Dict[str, object]] = []
hata_sayisi = 0

with st.spinner(f"{piyasa} için güncel günlük veri ve çok boyutlu matematik metrikleri hesaplanıyor..."):
    for item in havuz:
        df, kaynak_adi = hisse_verisi_getir(item, veri_kaynagi, eodhd_key, td_key)
        if df is None:
            hata_sayisi += 1
            continue
        analiz = derin_matematik_analiz(df, int(aylik_islem), esikler, olay_uyarisi)
        analiz["sembol"] = item["sembol"]
        analiz["ad"] = item["ad"]
        analiz["kaynak"] = kaynak_adi
        sonuclar.append(analiz)

uygun_hisseler = [s for s in sonuclar if bool(s["tum_sartlar_tamam"])]
pas_hisseler = [s for s in sonuclar if not bool(s["tum_sartlar_tamam"])]

kota_durum = f"{int(aylik_islem)} / 7"
if int(aylik_islem) > 7:
    kota_durum = f"{int(aylik_islem)} / 7 (AŞILDI)"

m1, m2, m3, m4 = st.columns(4)
m1.metric("İncelenen (1x & Helal)", str(len(sonuclar)))
m2.metric("İŞLEM ŞARTI TAM", str(len(uygun_hisseler)))
m3.metric("Aylık Kota Durumu", kota_durum)
m4.metric("Tutma Penceresi", "1–3 Gün")

if hata_sayisi > 0:
    st.warning(f"{hata_sayisi} sembol için veri sağlayıcıdan yanıt alınamadı; yalnızca verisi gelen hisseler değerlendirildi.")

st.subheader("Net İşlem Şartı Oluşan Hisseler")

if not uygun_hisseler:
    st.info(
        f"{piyasa} tarafında şu an tüm ayrı metrikleri ve güvenlik kurallarını aynı anda sağlayan hisse yok. "
        f"Karar net: PAS (zorlama işlem açılmaz)."
    )
else:
    for h in uygun_hisseler:
        with st.container(border=True):
            st.markdown(f"### ✅ {h['sembol']} — {h['ad']} | **İŞLEM ŞARTI TAM**")
            st.write(
                f"**Son Fiyat:** {h['son_fiyat']} | **Tarih:** {h['son_tarih']} | "
                f"**Hedef:** `+{h['hedef_pct']}%` | **Zarar Kes:** `-{h['stop_pct']}%` | **Süre:** `{h['sure_gun']}`"
            )
            c1, c2, c3, c4, c5 = st.columns(5)
            c1.metric("Hacim (RVOL_20)", f"{h['rvol_20']}x", f"İvme 3G: {h['hacim_ivme_3g']}x")
            c2.metric("Sıkışma Oranı", f"{h['sikisma_orani']}", f"Stabilite: {h['aralik_stabilite']}")
            c3.metric("Kapanış (CLV)", f"{h['clv']}", f"Seans: {h['seans_ici_pct']}%")
            c4.metric("Yol Verimliliği", f"{h['verimlilik']}", f"5G Net: {h['net_degisim_5g']}%")
            c5.metric("Z-Skoru (20G)", f"{h['z_skoru_20']}", f"Gecelik: {h['gecelik_pct']}%")

if pas_goster and pas_hisseler:
    st.subheader("PAS Geçilen Hisseler (Ayrı Metrik Özeti)")
    pas_tablo = pd.DataFrame(
        [
            {
                "Sembol": p["sembol"],
                "Fiyat": p["son_fiyat"],
                "RVOL_20": p["rvol_20"],
                "Ivme_3G": p["hacim_ivme_3g"],
                "Sikisma": p["sikisma_orani"],
                "CLV": p["clv"],
                "Verimlilik": p["verimlilik"],
                "Z_Skoru": p["z_skoru_20"],
                "Karar": p["net_karar"],
            }
            for p in pas_hisseler
        ]
    )
    st.dataframe(pas_tablo, use_container_width=True, hide_index=True)

st.markdown("---")
st.subheader("Tek Hisse Ayrı Metrik Denetimi")

if sonuclar:
    sembol_secim_listesi = [f"{s['sembol']} — {s['ad']}" for s in sonuclar]
    secilen_etiket = st.selectbox("İncelenecek Sembol", sembol_secim_listesi, index=0)
    secilen_sembol = secilen_etiket.split(" — ")[0]
    secili = next(s for s in sonuclar if s["sembol"] == secilen_sembol)

    k1, k2, k3, k4 = st.columns(4)
    k1.metric("Hacim (RVOL_20)", f"{secili['rvol_20']}x")
    k2.metric("Sıkışma Oranı", f"{secili['sikisma_orani']}")
    k3.metric("Kapanış Konumu (CLV)", f"{secili['clv']}")
    k4.metric("Yol Verimliliği", f"{secili['verimlilik']}")

    k5, k6, k7, k8 = st.columns(4)
    k5.metric("Z-Skoru (20G)", f"{secili['z_skoru_20']}")
    k6.metric("Gecelik Hareket", f"{secili['gecelik_pct']}%")
    k7.metric("Seans İçi Hareket", f"{secili['seans_ici_pct']}%")
    k8.metric("Net Karar", f"{secili['net_karar']}")

    denetim_json = {
        "1x & Helal": secili["kontroller"]["1x & Helal"],
        "Aylik Kota (<7)": secili["kontroller"]["Aylik Kota (<7)"],
        "3 Gun Olay Yok": secili["kontroller"]["3 Gun Olay Yok"],
        "Hacim Ivmesi (3G)": secili["hacim_ivme_3g"],
        "Aralik Stabilite": secili["aralik_stabilite"],
        "5 Gun Net Degisim (%)": secili["net_degisim_5g"],
        "Plan Hedef (%)": secili["hedef_pct"],
        "Plan Stop (%)": secili["stop_pct"],
        "Tutma Suresi": secili["sure_gun"],
        "Kaynak": secili["kaynak"],
        "Kontroller": secili["kontroller"],
    }
    st.code(json.dumps(denetim_json, ensure_ascii=False, indent=2), language="json")
