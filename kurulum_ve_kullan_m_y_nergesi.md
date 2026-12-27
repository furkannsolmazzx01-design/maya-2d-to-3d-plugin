# 2B Görüntüden 3B Model Oluşturucu — Kurulum ve Kullanım Yönergesi

Bu eklenti, **Autodesk Maya 2026** ortamında Python ve yapay zekâ araçları kullanarak 2 boyutlu (2B) görselleri düzenlenebilir 3 boyutlu (3B) modellere dönüştürür.

---

## 1. Sistem Gereksinimleri ve Klasör Yapısı

- **Autodesk Maya:** 2026.x (Maya 2026.3.3 üzerinde test edilmiştir)
- **Python (Harici AI Ortamı):** Python 3.10 veya 3.11 (Önerilen: Python 3.11)
- **İnternet Bağlantısı:** İlk çalıştırmada model ağırlıklarının (~1.5 GB TripoSR) indirilmesi ve bulut tabanlı Mod 5 (InstantMesh) için gereklidir.
- **İşletim Sistemi:** macOS / Windows

### Proje Klasör Yapısı
```text
Furkan_Solmaz_Final_Projesi/
├── engine/
│   ├── generate_3d_ai.py       # Mod 3 & Mod 4 (TripoSR - Yerel)
│   ├── generate_3d_cloud.py    # Mod 5 (InstantMesh - Bulut API)
│   ├── process_image.py        # Mod 1 (OpenCV) & Mod 2 (Derinlik)
│   └── requirements.txt        # Temel Python bağımlılıkları
├── plugin/
│   ├── image_to_3d_ui.py       # Maya arayüzü ve kontrol mantığı
│   └── mesh_builder.py         # Maya sahnesinde 3B mesh oluşturucu
├── third_party/                # TripoSR yardımcı modülleri
├── test_gorselleri/            # Örnek 2B test görselleri
└── maya_sahneleri_ve_modeller/ # Üretilen .obj çıktıları ve örnek sahne
```

---

## 2. Python AI Ortamının (`maya_ai_venv`) Kurulumu

Eklenti, yapay zekâ ve görüntü işleme kütüphanelerini Maya'nın kendi Python ortamıyla çakışmaması için **ayrı bir sanal ortamda (`venv`)** çalıştırır.

### A. Sanal Ortam Oluşturma ve Aktifleştirme

**macOS / Linux (Terminal):**
```bash
python3.11 -m venv ~/maya_ai_venv
source ~/maya_ai_venv/bin/activate
```

**Windows (PowerShell):**
```powershell
py -3.11 -m venv $HOME\maya_ai_venv
$HOME\maya_ai_venv\Scripts\Activate.ps1
```

### B. Gerekli Paketlerin Kurulumu

Sanal ortam aktifken proje ana klasörüne girip temel paketleri yükleyin:

```bash
cd "Furkan_Solmaz_Final_Projesi"
pip install --upgrade pip
pip install -r engine/requirements.txt
```

> **Ek Modüller İçin Not:** Mod 3, 4 ve 5'in (`trimesh`, `gradio_client`, `rembg`, `einops`, `omegaconf`, `huggingface_hub` vb.) tam çalışması için kurulum sırasında eksik paket uyarısı alırsanız aynı ortamda `pip install trimesh gradio_client rembg` komutuyla tamamlayabilirsiniz.

---

## 3. Maya İçinde Eklentiyi Başlatma

### Yöntem 1: Script Editor ile İlk Çalıştırma

1. Autodesk Maya'yı açın.
2. Sağ alt köşedeki **`Script Editor`** ikonuna tıklayın ve **Python** sekmesine geçin.
3. Aşağıdaki kodu yapıştırın (`PLUGIN_DIR` yolunu kendi bilgisayarınızdaki proje klasörüne göre güncelleyin):

```python
import importlib, os, sys

PLUGIN_DIR = os.path.expanduser(
    "~/Desktop/Eğitimde Modelleme ve Tasarım/Furkan_Solmaz_Final_Projesi/plugin"
)
if PLUGIN_DIR not in sys.path:
    sys.path.insert(0, PLUGIN_DIR)

import mesh_builder
import image_to_3d_ui
importlib.reload(mesh_builder)
importlib.reload(image_to_3d_ui)

image_to_3d_ui.show_ui()
```

4. Kodu seçip **`Cmd + Enter`** (Windows'ta `Ctrl + Enter`) ile çalıştırın.

### Yöntem 2: Custom Sekmesine (Shelf) Tek Tık Buton Ekleme

Eklentiyi her seferinde kod yapıştırmadan açmak için:
1. Maya üst araç çubuğunda **`Custom`** sekmesine geçin.
2. Yukarıdaki Python kodunun tamamını `Script Editor` içinde seçin.
3. **Orta fare tuşu (Middle Mouse Button)** ile kodu sürükleyip **`Custom`** rafına bırakın.
4. Açılan pencerede **`Python`** seçeneğini işaretleyin.
5. (İsteğe bağlı) Yeni ikona sağ tıklayıp **`Edit`** → **`Shelves`** bölümünden etiket adını `2B ->` olarak düzenleyebilirsiniz.

---

## 4. Kullanım Adımları

Eklenti penceresi açıldığında sırasıyla şu adımları izleyin:

1. **Görsel Seçimi:** `1. Gorsel ve Yontem Secimi` bölümündeki **`Gorsel Sec...`** butonuna tıklayarak bilgisayardan bir `.png` veya `.jpg` görsel seçin.
2. **Dönüştürme Modu Seçimi:** Görselin türüne göre aşağıdaki 5 moddan birini seçin:
   - **Mod 1 — Logo / İkon (OpenCV Kontur):** Düz renkli logo ve ikonları vektörel sınırlarından yükselterek 3B modele çevirir (hızlı, yerel).
   - **Mod 2 — Fotoğraf / Obje (Derinlik Haritası):** Fotoğraftan yapay zekâ derinlik haritası çıkararak kabartma (relief) oluşturur (yerel).
   - **Mod 3 — Organik / Karakter (TripoSR - Yerel):** Tek görselden 360° 3B mesh üretir (ilk çalıştırmada ~1.5 GB model indirilir, internet kotası gerektirmez).
   - **Mod 4 — Mekanik / Sert Yüzey (Filtreli TripoSR - Yerel):** Bilateral ön filtreleme, ayarlanabilir Marching Cubes eşiği (`threshold`) ve 3B **Taubin smoothing** (`filter_taubin`) uygulayarak yüzey gürültüsünü azaltır.
   - **Mod 5 — Çoklu Açı (InstantMesh - Bulut API):** Hugging Face üzerinden 6 farklı açı üreterek birleştirir (internet bağlantısı ve ücretsiz ZeroGPU kotasına bağlıdır).
3. **Model Adı ve Parametreler:** Sahneye eklenecek model adını girin (`lego_3D`, `walle_3D` vb.) ve seçtiğiniz moda ait ölçek/çözünürlük ayarlarını düzenleyin.
4. **Python AI Ortamı (venv) Yolunu Doğrulama:** `Python AI Ortami (venv)` alanında kendi sanal ortamınızdaki Python yürütülebilir dosyasını seçin:
   - **macOS:** `/Users/<kullanici>/maya_ai_venv/bin/python`
   - **Windows:** `C:/Users/<kullanici>/maya_ai_venv/Scripts/python.exe`
5. **Model Oluşturma:** **`3B Model Olustur`** butonuna basın. İşlem ilerleyişi pencerenin altındaki günlük kutusunda görüntülenir; işlem bittiğinde model otomatik olarak Maya sahnesine aktarılır.
6. **Hızlı Yenile (3B Ayar):** Üretilmiş bir `.obj` dosyasını yapay zekâyı (veya bulut kotasını) tekrar çalıştırmadan **renkli/gri geçişi**, **`polySmooth`** veya **poligon azaltma** ayarlarıyla sahneye yeniden aktarmak için **`Hizli Yenile (3B Ayar)`** butonunu kullanın.

---

## 5. Sık Karşılaşılan Sorunlar ve Çözümleri

| Sorun | Olası Neden | Çözüm |
| :--- | :--- | :--- |
| **`Custom` sekmesinde buton görünmüyor** | Raf butonları Maya'nın yerel kullanıcı ayarlarında tutulur. | Bölüm 3'teki Script Editor kodunu bir kez çalıştırıp orta tıkla `Custom` sekmesine sürükleyin. |
| **`No module named ...` hatası** | Eklentide yanlış Python yolu seçilmiştir. | `Python AI Ortami (venv)` alanından `Sec...` ile `maya_ai_venv` içindeki `python` dosyasını gösterin. |
| **Mod 5 `ZeroGPU quota` / zaman aşımı hatası** | Hugging Face ücretsiz günlük GPU kotası dolmuştur. | Kotanın yenilenmesini bekleyin veya yerel çalışan **Mod 1–4** seçeneklerini kullanın. Mevcut Mod 5 çıktılarında `Hizli Yenile (3B Ayar)` kota harcamaz. |
| **Mod 5 modeli yatay geliyor** | Bulut çıktısı Y-up yerine Z-up ekseninde gelebilir. | İçe aktarma sonrası gerekirse `Yatay gelirse dik cevir` seçeneğini veya Rotate X: `-90` değerini kullanın. |
| **Çıktılar nerede saklanıyor?** | Varsayılan kayıt dizini proje içindedir. | Tüm `.obj` ve önizleme `.png` dosyaları `maya_sahneleri_ve_modeller/uretilen_ciktilar/` klasöründe bulunur. |