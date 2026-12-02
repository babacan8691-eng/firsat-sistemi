import pandas as pd
import numpy as np
from typing import Dict, Tuple
# Gerekli kütüphaneler: pip install pandas numpy ta requests

class DinamikFirsatSistemi:
    def __init__(self, atr_carpani: float = 2.5, mc_simulasyon_sayisi: int = 1000):
        """
        atr_carpani: Hedef ve stop mesafesini belirlemek için ATR çarpanı (klasik 1.5-2 yerine daha geniş).
        mc_simulasyon_sayisi: Monte Carlo simülasyon sayısı.
        """
        self.atr_carpani = atr_carpani
        self.mc_simulasyon_sayisi = mc_simulasyon_sayisi

    def hesapla_atr_ve_hacim_profili(self, df: pd.DataFrame) -> pd.DataFrame:
        """
        Klasik SMA/EMA yerine, gerçek oynaklığı (ATR) ve likidite bölgelerini (Hacim Profili) hesaplar.
        df: 'high', 'low', 'close', 'volume' sütunlarını içermelidir.
        """
        # 1. ATR (Average True Range) - Son 14 periyot
        high_low = df['high'] - df['low']
        high_close = np.abs(df['high'] - df['close'].shift())
        low_close = np.abs(df['low'] - df['close'].shift())
        ranges = pd.concat([high_low, high_close, low_close], axis=1)
        true_range = np.max(ranges, axis=1)
        df['ATR'] = true_range.rolling(window=14).mean()

        # 2. Basit Hacim Profili (Yaklaşık): Son N günün en çok işlem gördüğü fiyat aralıkları
        # Fiyatı 20 kovaya bölüp, her kovadaki toplam hacmi bulalım.
        fiyat_min, fiyat_max = df['low'].min(), df['high'].max()
        kova_sayisi = 20
        kova_boyu = (fiyat_max - fiyat_min) / kova_sayisi
        df['hacim_profili_bolgesi'] = pd.cut(df['close'], bins=kova_sayisi, labels=False)
        hacim_profili = df.groupby('hacim_profili_bolgesi')['volume'].sum().reset_index()
        en_yogun_bolge = hacim_profili.loc[hacim_profili['volume'].idxmax()]
        df['direnc_bolgesi'] = fiyat_min + (en_yogun_bolge['hacim_profili_bolgesi'] + 1) * kova_boyu

        return df

    def monte_carlo_fiyat_araligi(self, df: pd.DataFrame, gun_sayisi: int = 5) -> Dict[str, float]:
        """
        Geçmiş günlük getirilerin ortalaması ve standart sapmasını kullanarak,
        gelecekteki olası fiyat aralığını simüle eder.
        """
        getiriler = df['close'].pct_change().dropna()
        ortalama_getiri = getiriler.mean()
        std_getiri = getiriler.std()

        son_fiyat = df['close'].iloc[-1]
        
        # Rastgele yürüyüş simülasyonu
        simulasyon_sonuclari = []
        for _ in range(self.mc_simulasyon_sayisi):
            fiyat = son_fiyat
            for _ in range(gun_sayisi):
                # Normal dağılımdan rastgele bir getiri çek
                rastgele_getiri = np.random.normal(ortalama_getiri, std_getiri)
                fiyat *= (1 + rastgele_getiri)
            simulasyon_sonuclari.append(fiyat)

        simulasyon_sonuclari = np.array(simulasyon_sonuclari)
        return {
            "alt_sinir_%80": np.percentile(simulasyon_sonuclari, 10),
            "ust_sinir_%80": np.percentile(simulasyon_sonuclari, 90),
            "medyan_hedef": np.median(simulasyon_sonuclari)
        }

    def dinamik_kar_al_ve_stop(self, df: pd.DataFrame, giris_fiyati: float) -> pd.DataFrame:
        """
        Fiyat yükseldikçe stop seviyesini yukarı taşıyan (Trailing Stop) ve
        hacim profili direncine göre kâr al seviyesi belirleyen mekanizma.
        """
        df = self.hesapla_atr_ve_hacim_profili(df.copy())
        son_atr = df['ATR'].iloc[-1]
        son_direnc = df['direnc_bolgesi'].iloc[-1]
        
        # Başlangıç stop seviyesi: Giriş fiyatından ATR kadar aşağı
        stop_seviyesi = giris_fiyati - (son_atr * self.atr_carpani)
        
        # Kâr al hedefi: Hacim profili direnci veya Monte Carlo üst sınırı (hangisi daha yakınsa)
        mc_hedef = self.monte_carlo_fiyat_araligi(df)['ust_sinir_%80']
        kar_al_hedefi = min(son_direnc, mc_hedef) if son_direnc > giris_fiyati else mc_hedef

        # Simülasyon: Fiyat her yükseldiğinde stop'u yukarı taşı
        for i in range(1, len(df)):
            guncel_fiyat = df['close'].iloc[i]
            # Eğer fiyat yükseldiyse, stop seviyesini ATR kadar yukarı çek
            if guncel_fiyat > giris_fiyati:
                yeni_potansiyel_stop = guncel_fiyat - (df['ATR'].iloc[i] * self.atr_carpani)
                stop_seviyesi = max(stop_seviyesi, yeni_potansiyel_stop)
            
            df.loc[df.index[i], 'trailing_stop'] = stop_seviyesi
            df.loc[df.index[i], 'kar_al_hedefi'] = kar_al_hedefi

        return df

# --- KULLANIM ÖRNEĞİ (app.py içinde) ---
if __name__ == "__main__":
    # Örnek veri yükleme (Gerçekte API'den çekilecek)
    # df = pd.read_csv("hisse_verisi.csv") 
    # Varsayımsal bir veri seti oluşturalım
    np.random.seed(42)
    fiyatlar = np.cumsum(np.random.randn(100) * 0.5) + 100
    df = pd.DataFrame({
        'high': fiyatlar + np.random.rand(100),
        'low': fiyatlar - np.random.rand(100),
        'close': fiyatlar,
        'volume': np.random.randint(1000, 10000, 100)
    })

    sistem = DinamikFirsatSistemi(atr_carpani=2.5)
    
    # Giriş fiyatı son kapanış olsun
    giris_fiyati = df['close'].iloc[-1]
    
    # 1. Monte Carlo Aralığı
    aralik = sistem.monte_carlo_fiyat_araligi(df, gun_sayisi=5)
    print(f"Önümüzdeki 5 gün için %80 olasılıklı fiyat aralığı: {aralik['alt_sinir_%80']:.2f} - {aralik['ust_sinir_%80']:.2f}")
    print(f"Medyan hedef: {aralik['medyan_hedef']:.2f}")

    # 2. Dinamik Stop ve Kâr Al
    sonuc_df = sistem.dinamik_kar_al_ve_stop(df, giris_fiyati)
    son_satir = sonuc_df.iloc[-1]
    print(f"\nGiriş Fiyatı: {giris_fiyati:.2f}")
    print(f"Güncel Trailing Stop: {son_satir['trailing_stop']:.2f}")
    print(f"Kâr Al Hedefi: {son_satir['kar_al_hedefi']:.2f}")
    print(f"Hacim Profili Direnci: {son_satir['direnc_bolgesi']:.2f}")
