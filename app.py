import requests
import pandas as pd
import time
# LLM için (Örnek olarak OpenAI kullanıyoruz, kendi modelinizi de bağlayabilirsiniz)
# import openai 

class VeriAjanı:
    def __init__(self, api_key_nasdaq, api_key_bist):
        self.api_key_nasdaq = api_key_nasdaq
        self.api_key_bist = api_key_bist

    def bist_veri_cek(self, sembol):
        # borsapy veya benzeri bir kütüphane ile BIST verisi çekme
        # Gerçek API entegrasyonu burada yapılacak
        print(f"{sembol} için BIST verisi çekiliyor...")
        # Örnek: return requests.get(f"https://api.borsa.../fiyat/{sembol}").json()
        pass

    def nasdaq_veri_cek(self, sembol):
        # Polygon.io veya benzeri API ile Nasdaq verisi çekme
        print(f"{sembol} için Nasdaq verisi çekiliyor...")
        # Örnek: return requests.get(f"https://api.polygon.io/v2/aggs/ticker/{sembol}/prev?apiKey={self.api_key_nasdaq}").json()
        pass

class DuyguAjanı:
    def __init__(self):
        pass

    def haber_duygu_analizi(self, haber_metni):
        # LLM (Büyük Dil Modeli) kullanarak haberin duygu skorunu çıkar
        # Burada gerçek bir LLM API çağrısı yapılacak
        print("Haber metni analiz ediliyor...")
        # Örnek basit kural tabanlı skor (Gerçekte LLM kullanılacak)
        if "kar" in haber_metni.lower() or "artış" in haber_metni.lower():
            return 1.0 # Pozitif
        elif "zarar" in haber_metni.lower() or "düşüş" in haber_metni.lower():
            return -1.0 # Negatif
        return 0.0

class KararAjanı:
    def __init__(self):
        pass

    def karar_ver(self, fiyat_verisi, order_flow_skoru, duygu_skoru):
        # Klasik indikatörler yerine, Order Flow ve Duygu skorunu birleştir
        birlesik_skor = (order_flow_skoru * 0.6) + (duygu_skoru * 0.4)
        
        print(f"Birleşik Skor: {birlesik_skor}")
        
        if birlesik_skor > 0.5:
            return "AL"
        elif birlesik_skor < -0.5:
            return "SAT"
        else:
            return "BEKLE"

# --- Sistemin Çalıştırılması ---
if __name__ == "__main__":
    # API anahtarlarınızı buraya girin
    veri_ajan = VeriAjanı(api_key_nasdaq="SENIN_API_KEYIN", api_key_bist="SENIN_API_KEYIN")
    duygu_ajan = DuyguAjanı()
    karar_ajan = KararAjanı()

    # Örnek Döngü
    while True:
        # 1. Veriyi Çek
        veri_ajan.bist_veri_cek("THYAO.IS")
        veri_ajan.nasdaq_veri_cek("AAPL")
        
        # 2. Haber Duygusunu Al (Örnek metin)
        skor = duygu_ajan.haber_duygu_analizi("Şirket bu çeyrek rekor kar açıkladı.")
        
        # 3. Karar Ver (Order flow skoru şimdilik temsili 0.7 diyelim)
        karar = karar_ajan.karar_ver(fiyat_verisi=None, order_flow_skoru=0.7, duygu_skoru=skor)
        print(f"Karar: {karar}")
        
        # Döngüyü 1 dakika bekleterek devam et
        time.sleep(60) 
