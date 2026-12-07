
import streamlit as st
import yfinance as yf
import pandas as pd
from datetime import date, timedelta
from io import BytesIO

st.set_page_config(
    page_title="NASDAQ Veri Araştırma Paneli",
    page_icon="📊",
    layout="wide"
)

st.title("NASDAQ-100 Veri Araştırma Paneli")
st.caption("Ücretsiz tarihsel günlük piyasa verileri")

# NASDAQ-100 sembolleri
TICKERS = [
    "AAPL", "MSFT", "NVDA", "AMZN", "GOOGL",
    "GOOG", "META", "AVGO", "TSLA", "COST",
    "NFLX", "AMD", "ADBE", "PEP", "CSCO",
    "TMUS", "LIN", "QCOM", "INTU", "TXN",
    "AMGN", "AMAT", "ISRG", "BKNG", "HON",
    "VRTX", "CMCSA", "ADP", "SBUX", "GILD",
    "PANW", "ADI", "LRCX", "MU", "MDLZ",
    "REGN", "KLAC", "SNPS", "CDNS", "MELI",
    "PYPL", "CRWD", "MAR", "ORLY", "CTAS",
    "CSX", "ABNB", "PCAR", "FTNT", "MNST"
]

st.sidebar.header("Veri ayarları")

start_date = st.sidebar.date_input(
    "Başlangıç tarihi",
    value=date.today() - timedelta(days=365)
)

end_date = st.sidebar.date_input(
    "Bitiş tarihi",
    value=date.today()
)

selected_tickers = st.sidebar.multiselect(
    "Hisseler",
    TICKERS,
    default=TICKERS[:10]
)

@st.cache_data(ttl=900, show_spinner=False)
def download_data(symbols, start, end):
    results = {}
    errors = {}

    for symbol in symbols:
        try:
            df = yf.download(
                symbol,
                start=start,
                end=end + timedelta(days=1),
                interval="1d",
                auto_adjust=False,
                progress=False,
                threads=False
            )

            if df.empty:
                errors[symbol] = "Veri bulunamadı"
                continue

            if isinstance(df.columns, pd.MultiIndex):
                df.columns = df.columns.get_level_values(0)

            required = [
                "Open", "High", "Low",
                "Close", "Volume"
            ]

            missing = [
                col for col in required
                if col not in df.columns
            ]

            if missing:
                errors[symbol] = (
                    "Eksik sütunlar: " + ", ".join(missing)
                )
                continue

            df = df[required].copy()
            df.index = pd.to_datetime(df.index)

            df = df.dropna(
                subset=["Open", "High", "Low", "Close"]
            )

            df["Symbol"] = symbol
            df["Daily_Return_%"] = (
                df["Close"].pct_change() * 100
            )

            results[symbol] = df

        except Exception as exc:
            errors[symbol] = str(exc)

    return results, errors


if st.button("Verileri indir ve kontrol et", type="primary"):

    if not selected_tickers:
        st.error("En az bir hisse seçmelisin.")

    elif start_date >= end_date:
        st.error("Bitiş tarihi başlangıç tarihinden sonra olmalı.")

    else:
        with st.spinner("Veriler indiriliyor..."):
            data, errors = download_data(
                tuple(selected_tickers),
                start_date,
                end_date
            )

        st.session_state["market_data"] = data
        st.session_state["market_errors"] = errors

if "market_data" in st.session_state:

    data = st.session_state["market_data"]
    errors = st.session_state["market_errors"]

    st.divider()
    st.subheader("Veri indirme sonuçları")

    total_rows = sum(len(df) for df in data.values())

    col1, col2, col3 = st.columns(3)

    col1.metric("Başarılı hisse", len(data))
    col2.metric("Toplam veri satırı", total_rows)
    col3.metric("Hatalı hisse", len(errors))

    if errors:
        st.warning("Bazı hisselerde veri alınamadı.")
        st.dataframe(
            pd.DataFrame(
                list(errors.items()),
                columns=["Hisse", "Hata"]
            ),
            use_container_width=True
        )

    if data:
        all_data = pd.concat(
            data.values(),
            axis=0
        ).reset_index()

        all_data = all_data.rename(
            columns={"Date": "Datetime"}
        )

        st.subheader("Birleştirilmiş piyasa verileri")

        st.dataframe(
            all_data,
            use_container_width=True,
            height=450
        )

        st.subheader("Veri kalite kontrolü")

        quality = []

        for symbol, df in data.items():
            quality.append({
                "Hisse": symbol,
                "Satır sayısı": len(df),
                "Eksik kapanış": int(df["Close"].isna().sum()),
                "Eksik hacim": int(df["Volume"].isna().sum()),
                "İlk tarih": str(df.index.min().date()),
                "Son tarih": str(df.index.max().date())
            })

        quality_df = pd.DataFrame(quality)

        st.dataframe(
            quality_df,
            use_container_width=True
        )

        st.subheader("Hisse inceleme")

        symbol = st.selectbox(
            "İncelenecek hisse",
            list(data.keys())
        )

        stock = data[symbol]

        st.line_chart(
            stock["Close"],
            use_container_width=True
        )

        st.bar_chart(
            stock["Volume"],
            use_container_width=True
        )

        csv_data = all_data.to_csv(
            index=False
        ).encode("utf-8-sig")

        st.download_button(
            "Tüm verileri CSV indir",
            data=csv_data,
            file_name="nasdaq_daily_data.csv",
            mime="text/csv"
        )

        excel_buffer = BytesIO()

        with pd.ExcelWriter(
            excel_buffer,
            engine="openpyxl"
        ) as writer:
            all_data.to_excel(
                writer,
                index=False,
                sheet_name="NASDAQ_Data"
            )

            quality_df.to_excel(
                writer,
                index=False,
                sheet_name="Data_Quality"
            )

        st.download_button(
            "Excel raporunu indir",
            data=excel_buffer.getvalue(),
            file_name="nasdaq_research.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        )

else:
    st.info(
        "Başlamak için sol menüden hisseleri ve tarih aralığını "
        "seçip veri indirme düğmesine bas."
    )

st.divider()

st.caption(
    "Veri kaynağı: Yahoo Finance üzerinden yfinance. "
    "Ücretsiz erişim garantili değildir. Veriler gecikmeli, "
    "eksik veya geçici olarak erişilemez olabilir. "
    "Bu panel yatırım sinyali üretmez."
                )
    
