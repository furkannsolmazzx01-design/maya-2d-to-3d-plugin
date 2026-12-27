import argparse
import inspect
import os
import sys
import time
import numpy as np
from PIL import Image

# TripoSR'ın bulunduğu third_party/TripoSR yolunu ekle
PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TRIPOSR_DIR = os.path.join(PROJECT_ROOT, "third_party", "TripoSR")
if TRIPOSR_DIR not in sys.path:
    sys.path.insert(0, TRIPOSR_DIR)

import torch
import rembg
from tsr.system import TSR
from tsr.utils import remove_background, resize_foreground


def _apply_hard_surface_filter(
    rgb_comp_f32: np.ndarray,
    alpha_mask: np.ndarray | None = None,
    filter_passes: int = 2,
    sigma_color: float = 75.0,
    edge_sharpen: float = 0.35,
) -> np.ndarray:
    """
    Mekanik / sert yüzey objeler için pas, kir ve gölge gürültüsünü azaltırken
    ana kenar hatlarını koruyan OpenCV Bilateral + eşikli kenar keskinleştirme filtresi.
    """
    import cv2

    filtered = np.ascontiguousarray(
        np.clip(rgb_comp_f32 * 255.0, 0, 255).astype(np.uint8)
    )
    passes = max(1, min(int(filter_passes), 5))
    sigma = float(sigma_color)

    for _ in range(passes):
        filtered = cv2.bilateralFilter(filtered, d=9, sigmaColor=sigma, sigmaSpace=sigma)

    if edge_sharpen > 0.0:
        f32 = filtered.astype(np.float32)
        blurred = cv2.GaussianBlur(f32, (0, 0), sigmaX=1.2)
        diff = f32 - blurred
        # Sadece belirgin yapısal kenarları güçlendir (düz yüzeydeki küçük gürültüyü koru)
        edge_mask = (np.abs(diff).max(axis=2, keepdims=True) > 6.0).astype(np.float32)
        f32 = f32 + diff * float(edge_sharpen) * edge_mask
        filtered = np.clip(f32, 0, 255).astype(np.uint8)

    out_f32 = filtered.astype(np.float32) / 255.0
    if alpha_mask is not None:
        # Filtre sonrası dış kenarların %50 gri zeminini bozma
        out_f32 = out_f32 * alpha_mask + (1.0 - alpha_mask) * 0.5

    return np.clip(out_f32 * 255.0, 0, 255).astype(np.uint8)


def generate_3d_triposr(
    input_image_path: str,
    output_dir: str,
    model_name: str = "model_3d",
    mc_resolution: int = 256,
    foreground_ratio: float = 0.85,
    no_remove_bg: bool = False,
    hard_surface: bool = False,
    filter_passes: int = 2,
    sigma_color: float = 75.0,
    edge_sharpen: float = 0.35,
    mc_threshold: float | None = None,
) -> str:
    os.makedirs(output_dir, exist_ok=True)
    t0 = time.time()

    # Apple Silicon (M4) için önce CPU güvenli varsayılan; MPS bazı TripoSR
    # operasyonlarında desteklenmediği için CPU/fallback güvenilir sonuç verir.
    device = "cuda:0" if torch.cuda.is_available() else "cpu"
    print(f"[TripoSR] Cihaz: {device}", flush=True)

    print("[TripoSR] Model yükleniyor (ilk çalıştırmada ~1.5 GB indirilir)...", flush=True)
    model = TSR.from_pretrained(
        "stabilityai/TripoSR",
        config_name="config.yaml",
        weight_name="model.ckpt",
    )
    model.renderer.set_chunk_size(8192)
    model.to(device)

    print(f"[TripoSR] Görsel işleniyor: {input_image_path}", flush=True)
    img = Image.open(input_image_path).convert("RGBA" if not no_remove_bg else "RGB")

    alpha_mask = None
    if not no_remove_bg:
        rembg_session = rembg.new_session()
        img = remove_background(img, rembg_session)
        img = resize_foreground(img, foreground_ratio)
        # Şeffaf arka planı gri (%50) zemin üzerine oturt (TripoSR bunu bekler)
        arr = np.array(img).astype(np.float32) / 255.0
        if arr.shape[-1] == 4:
            alpha_mask = arr[:, :, 3:4]
            arr = arr[:, :, :3] * alpha_mask + (1.0 - alpha_mask) * 0.5
        img = Image.fromarray(np.clip(arr * 255.0, 0, 255).astype(np.uint8))
    else:
        arr = np.array(img).astype(np.float32) / 255.0

    if hard_surface:
        print(
            f"[TripoSR][Mod 4] Mekanik/sert yüzey filtresi uygulanıyor "
            f"(passes={filter_passes}, sigma={sigma_color}, sharpen={edge_sharpen})...",
            flush=True,
        )
        filtered_u8 = _apply_hard_surface_filter(
            arr,
            alpha_mask=alpha_mask,
            filter_passes=filter_passes,
            sigma_color=sigma_color,
            edge_sharpen=edge_sharpen,
        )
        img = Image.fromarray(filtered_u8)

    # Ön izleme görselini kaydet
    preview_path = os.path.join(output_dir, f"{model_name}_input_clean.png")
    img.save(preview_path)

    print("[TripoSR] 3B sahne kodları çıkarılıyor...", flush=True)
    with torch.no_grad():
        scene_codes = model([img], device=device)

    print(f"[TripoSR] 3B mesh oluşturuluyor (resolution={mc_resolution})...", flush=True)
    extract_kwargs = {
        "has_vertex_color": True,
        "resolution": mc_resolution,
    }
    sig = inspect.signature(model.extract_mesh)
    if mc_threshold is not None and "threshold" in sig.parameters:
        extract_kwargs["threshold"] = float(mc_threshold)
        print(f"[TripoSR][Mod 4] Marching cubes eşiği (threshold): {mc_threshold}", flush=True)

    meshes = model.extract_mesh(scene_codes, **extract_kwargs)
    mesh = meshes[0]
    if mc_threshold is not None:
      try:
        import trimesh.smoothing as ts

        print(
            "[TripoSR] [Mod 4] 3B Taubin smoothing uygulaniyor"
            " (iterations=15)...",
            flush=True,
        )
        ts.filter_taubin(mesh, iterations=15)
      except Exception as e:
        print(
            f"[TripoSR] [Mod 4] Taubin smoothing atlandi: {e}", flush=True
        )
    out_obj_path = os.path.join(output_dir, f"{model_name}.obj")
    mesh.export(out_obj_path)

    elapsed = time.time() - t0
    print(f"[TAMAM] 360° 3B model kaydedildi: {out_obj_path} ({elapsed:.1f} sn)", flush=True)
    print(f"OUTPUT_OBJ: {out_obj_path}", flush=True)
    print(f"PREVIEW_PNG: {preview_path}", flush=True)
    return out_obj_path


def main():
    parser = argparse.ArgumentParser(description="TripoSR ile tek görselden 360° 3B model üretir.")
    parser.add_argument("--input", required=True, help="Giriş görseli yolu")
    parser.add_argument("--output-dir", required=True, help="Çıktı klasörü")
    parser.add_argument("--name", default="model_3d", help="Çıktı dosya adı (uzantısız)")
    parser.add_argument("--resolution", type=int, default=256, help="Marching cubes çözünürlüğü (192-320)")
    parser.add_argument("--foreground-ratio", type=float, default=0.85, help="Obje kadraj oranı (0.5-0.95)")
    parser.add_argument("--no-remove-bg", action="store_true", help="Arka plan silmeyi kapat")

    # Mod 4 — Mekanik / Sert Yüzey (Hard-Surface) parametreleri
    parser.add_argument("--hard-surface", action="store_true", help="Bilateral pas/gürültü temizleme ve kenar koruma uygular")
    parser.add_argument("--filter-passes", type=int, default=2, help="Bilateral filtre tekrar sayısı (1-5)")
    parser.add_argument("--sigma-color", type=float, default=75.0, help="Renk yumuşatma gücü (doku/kir temizliği)")
    parser.add_argument("--edge-sharpen", type=float, default=0.35, help="Ana kenar keskinleştirme oranı (0.0 kapalı)")
    parser.add_argument("--mc-threshold", type=float, default=None, help="Opsiyonel marching cubes yoğunluk eşiği (ör. 30.0)")

    args = parser.parse_args()

    generate_3d_triposr(
        input_image_path=args.input,
        output_dir=args.output_dir,
        model_name=args.name,
        mc_resolution=args.resolution,
        foreground_ratio=args.foreground_ratio,
        no_remove_bg=args.no_remove_bg,
        hard_surface=args.hard_surface,
        filter_passes=args.filter_passes,
        sigma_color=args.sigma_color,
        edge_sharpen=args.edge_sharpen,
        mc_threshold=args.mc_threshold,
    )


if __name__ == "__main__":
    main()