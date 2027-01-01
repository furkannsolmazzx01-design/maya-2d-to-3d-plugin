# 2B Görüntüden 3B Model Oluşturucu — Autodesk Maya 2026 Python Eklentisi

Tek bir 2B görüntüden doğrudan Autodesk Maya 2026 sahnesi içine gerçek, düzenlenebilir ve topolojik açıdan incelenebilir 3B poligon modeller üreten hibrit Python eklentisi.

> **Hazırlayan:** Furkan Solmaz

## Mimari Özet

Maya'nın gömülü Python ortamı ile yapay zekâ kütüphaneleri arasındaki sürüm ve SSL çakışmalarını önlemek amacıyla sistem iki izole katmana ayrılmıştır:

* **`plugin/` (Maya içi Python):** PySide6 + `shiboken6` arayüz, `QThread` (`EngineWorker`) canlı log akışı ve OpenMaya 2.0 (`MFnMesh`) geometri/vertex color (`colorSet1`) aktarımı.
* **`engine/` (`maya_ai_venv` — Python 3.11.14):** Temizlenmiş ortam değişkenleriyle `subprocess` üzerinden çağrılan görüntü işleme, yerel 3B çıkarım ve bulut API istemcisi.

## Dönüşüm Modları

| Mod | Altyapı / Model | Çıktı Tipi ve Topoloji | UV / Renk Yöntemi | Önerilen Kullanım Alanı |
| :--- | :--- | :--- | :--- | :--- |
| **Mod 1** | OpenCV (`Otsu` + `RETR_CCOMP`) | JSON kontur → Eberly köprülemeli kapalı katı | Var (Lambert doku) | Logo, ikon, keskin 2B çizim |
| **Mod 2** | Depth Anything V2-Small-hf | JSON yükseklik ızgarası → Kapalı kabartma bloğu | Var (Lambert doku) | Manzara, rölyef, sahne fotoğrafı |
| **Mod 3** | TripoSR (Yerel CPU) | 360° yoğun üçgen OBJ mesh (`rembg` + %50 gri zemin) | 0 UV (Vertex Color) | Organik figür, oyuncak, karakter |
| **Mod 4** | Filtreli TripoSR (Yerel CPU) | Bilateral + kenar keskinleştirme + MC + Taubin (15 iter.) | 0 UV (Vertex Color) | Gürültülü / mekanik / sert yüzey |
| **Mod 5** | InstantMesh (Bulut API) | Çoklu-açı sentezli 360° OBJ mesh (ZeroGPU) | 0 UV (Vertex Color) | Düzgün yan/arka açı gerektiren ürün |

## Klasör Yapısı

    maya-2d-to-3d-plugin/
    ├── README.md
    ├── .gitignore
    ├── kurulum_ve_kullan_m_y_nergesi.md   # Ayrıntılı kurulum ve kullanım yönergesi
    ├── plugin/
    │   ├── image_to_3d_ui.py              # PySide6 arayüz, QThread çalıştırıcı, OBJ renk aktarımı
    │   └── mesh_builder.py                # OpenMaya 2.0 (MFnMesh) kapalı kontur & derinlik üretici
    ├── engine/
    │   ├── requirements.txt               # Sanal ortam bağımlılıkları
    │   ├── process_image.py               # Mod 1 (OpenCV) ve Mod 2 (Depth Anything V2)
    │   ├── generate_3d_ai.py              # Mod 3 (TripoSR) ve Mod 4 (bilateral + Taubin)
    │   └── generate_3d_cloud.py           # Mod 5 (TencentARC/InstantMesh gradio_client istemcisi)
    ├── test_gorselleri/                   # Değerlendirme amaçlı örnek girdi görselleri
    └── maya_sahneleri_ve_modeller/
        ├── rapor_sahnesi.zip          # 12 modelli final Maya sahnesi (rapor_sahnesi.ma)
        └── uretilen_ciktilar/         # Final OBJ, JSON ve önizleme çıktıları (9 özgün geometri)

> **Not:** 12 modelin tamamını içeren final sahne, GitHub 100 MB dosya sınırı nedeniyle `rapor_sahnesi.zip` (38 MB) olarak eklenmiştir; `third_party/TripoSR/`, ham `.ma` dosyaları ve ara deneme çıktıları hariç tutulmuştur. Mod 1–2 (`starbucks_mod1`, `manzara_mod2`) JSON verisinden Maya içinde üretildiğinden hazır 3B mesh hâlleri `rapor_sahnesi.zip` içindedir.

## Kurulum ve Çalıştırma

1. Ayrıntılı sanal ortam (`maya_ai_venv`) ve harici **TripoSR** kurulumu için `kurulum_ve_kullan_m_y_nergesi.md` dosyasını izleyin.
2. Python bağımlılıklarını kurun:

        pip install -r engine/requirements.txt

3. Autodesk Maya 2026 içinde **Custom** rafına veya Script Editor'e aşağıdaki Python betiğini ekleyip `plugin_dir` yolunu kendi yerel klasörünüze göre güncelleyin:

        import sys, importlib
        plugin_dir = r"/klasor/yolu/maya-2d-to-3d-plugin/plugin"
        if plugin_dir not in sys.path:
            sys.path.insert(0, plugin_dir)

        import image_to_3d_ui
        importlib.reload(image_to_3d_ui)
        image_to_3d_ui.show_ui()

> **Donanım ve Bağlantı Notu:** Mod 1–4 tamamen yerel çalışır (internet gerekmez). Mod 2, Apple Silicon üzerinde önce `mps` hızlandırmasını dener, `RuntimeError` durumunda otomatik CPU moduna düşer; Mod 3–4 uyumluluk nedeniyle CPU üzerinde çalışır. İnternet bağlantısı ve opsiyonel Hugging Face token yalnızca Mod 5 için gereklidir.

## Test Özeti (`rapor_sahnesi.ma`)

Maya 2026.3.3 (macOS Apple Silicon) Poly Count HUD okumasıyla doğrulanan **12 sahne modeli (9 özgün geometri + 3 birebir Clay kopya)** toplamı: **735.529 vertex**, **2.183.646 edge**, **1.447.601 face**, **1.468.448 tris**, **21.537 UV**.

| Model | Mod | Vertex | Face | UV | Not |
| :--- | :---: | :---: | :---: | :---: | :--- |
| `starbucks_3D` (`starbucks_mod1`) | Mod 1 | 808 | 1.208 | 808 | Tam kapalı (`χ = +2`) |
| `manzara_3D` (`manzara_mod2`) | Mod 2 | 20.729 | 21.011 | 20.729 | Tam kapalı blok (`χ = +2`) |
| `walle_mod3` | Mod 3 | 80.681 | 160.920 | 0 | Filtresiz yerel üretim |
| `walle_mod4` | Mod 4 | 99.323 | 198.286 | 0 | Bilateral + Taubin filtreli |
| `walle_mod4_clay` | Mod 4 | 160.128 | 319.768 | 0 | Ayrı yüksek yoğunluklu üretim (1,61×) |
| `lego_mod4` | Mod 4 | 44.192 | 88.232 | 0 | Tek açı |
| `lego_mod5` (×2 Clay) | Mod 5 | 72.034 | 143.848 | 0 | Çoklu açı (`2E_tri - 3T = 0`) |
| `darwin2_mod3` (×2 Clay) | Mod 3 | 51.351 | 102.468 | 0 | Organik karakter |
| `robot2_mod3` (×2 Clay) | Mod 3 | 41.449 | 82.772 | 0 | Stilize karakter |

## Telif Hakkı (Copyright)

**Copyright © 2026 Furkan Solmaz. Tüm hakları saklıdır (All Rights Reserved).**

Bu proje kapsamındaki eklenti kaynak kodları (`plugin/`, `engine/`), mimari tasarım ve dokümantasyon **Furkan Solmaz** tarafından geliştirilmiştir. Proje sahibinin yazılı izni olmadan kopyalanamaz, dağıtılamaz veya ticari amaçla kullanılamaz.

*Projede yararlanılan üçüncü taraf açık kaynak kütüphane ve modellerin (OpenCV, Depth Anything V2, TripoSR, InstantMesh vb.) hakları ilgili geliştiricilerine aittir.*

MIT Lisansı altında lisanslanmıştır.
