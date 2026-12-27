#!/usr/bin/env python3
"""
Furkan Solmaz - 2B Goruntuden 3B Model Olusturma (B-Projesi)
Gorsel isleme ve yapay zeka derinlik tahmini motoru.

Modlar:
  - contour : OpenCV ile logo/ikon/cizim dis hat ve ic delik cikarimi
  - depth   : Depth Anything V2 ile monokuler derinlik haritasi cikarimi
"""

import argparse
import json
import os
import sys
import time

import cv2
import numpy as np
from PIL import Image, ImageOps


def load_rgb_image(image_path: str, max_size: int | None = None) -> Image.Image:
    """Turkce karakterli yollari ve seffaf PNG'leri guvenle RGB olarak yukler."""
    img = Image.open(image_path)
    img = ImageOps.exif_transpose(img)

    has_alpha = img.mode in ("RGBA", "LA") or (
        img.mode == "P" and "transparency" in img.info
    )
    if has_alpha:
        rgba = img.convert("RGBA")
        arr = np.array(rgba)
        opaque = arr[:, :, 3] > 128
        if opaque.any():
            mean_lum = float(arr[opaque, :3].mean())
            bg_color = (0, 0, 0, 255) if mean_lum > 200 else (255, 255, 255, 255)
        else:
            bg_color = (255, 255, 255, 255)
        bg = Image.new("RGBA", rgba.size, bg_color)
        rgb = Image.alpha_composite(bg, rgba).convert("RGB")
    else:
        rgb = img.convert("RGB")

    if max_size and max(rgb.size) > max_size:
        w, h = rgb.size
        ratio = max_size / float(max(w, h))
        new_size = (max(1, int(round(w * ratio))), max(1, int(round(h * ratio))))
        rgb = rgb.resize(new_size, Image.Resampling.LANCZOS)

    return rgb


def run_contour_mode(
    input_path: str,
    output_dir: str,
    threshold: int = 0,
    invert: bool = False,
    simplify: float = 0.004,
    min_area: float = 150.0,
    max_size: int = 1024,
) -> str:
    """Mod 1: Logo / ikon / cizim goruntusunden kontur ve delikleri cikarir."""
    t0 = time.time()
    rgb = load_rgb_image(input_path, max_size=max_size)
    w, h = rgb.size
    rgb_arr = np.array(rgb)

    gray = cv2.cvtColor(rgb_arr, cv2.COLOR_RGB2GRAY)
    gray_blur = cv2.GaussianBlur(gray, (3, 3), 0)

    if threshold <= 0:
        thresh_val, binary = cv2.threshold(
            gray_blur, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU
        )
        thresh_used = int(round(thresh_val))
    else:
        thresh_val = max(1, min(254, int(threshold)))
        _, binary = cv2.threshold(gray_blur, thresh_val, 255, cv2.THRESH_BINARY)
        thresh_used = thresh_val

    # Kenar pikselleri cogunlukla beyazsa (acik arka plan), logoyu beyaz yap
    border = np.concatenate(
        [binary[0, :], binary[-1, :], binary[:, 0], binary[:, -1]]
    )
    if float(np.mean(border)) > 127.5:
        binary = cv2.bitwise_not(binary)

    if invert:
        binary = cv2.bitwise_not(binary)

    # Cok kucuk bosluklari kapat
    kernel = np.ones((3, 3), np.uint8)
    binary = cv2.morphologyEx(binary, cv2.MORPH_CLOSE, kernel)

    binary_path = os.path.join(output_dir, "preview_binary.png")
    Image.fromarray(binary).save(binary_path)

    # Kenara degen sekillerin bozulmamasi icin disina bos cerceve ekle
    pad = 4
    padded = cv2.copyMakeBorder(
        binary, pad, pad, pad, pad, cv2.BORDER_CONSTANT, value=0
    )

    contours, hierarchy = cv2.findContours(
        padded, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE
    )
    if hierarchy is None or len(contours) == 0:
        raise ValueError(
            "Hic kontur bulunamadi. --invert veya --threshold ayarini deneyin."
        )

    hier = hierarchy[0]
    scale = float(max(w, h))
    preview = rgb_arr.copy()

    def to_norm_points(cnt):
        peri = cv2.arcLength(cnt, True)
        eps = max(0.5, simplify * peri)
        approx = cv2.approxPolyDP(cnt, eps, True).reshape(-1, 2)
        pts = []
        for px, py in approx:
            ox = float(np.clip(px - pad, 0, w))
            oy = float(np.clip(py - pad, 0, h))
            # Merkez (0, 0), Maya uyumlu Y-yukari eksen
            nx = round((ox - w / 2.0) / scale, 5)
            ny = round((h / 2.0 - oy) / scale, 5)
            pts.append([nx, ny])
        return pts, approx

    def shift_for_preview(approx):
        shifted = approx.copy()
        shifted[:, 0] = np.clip(shifted[:, 0] - pad, 0, w - 1)
        shifted[:, 1] = np.clip(shifted[:, 1] - pad, 0, h - 1)
        return shifted.reshape(-1, 1, 2).astype(np.int32)

    shapes = []
    total_holes = 0

    for idx, cnt in enumerate(contours):
        # Parent == -1 olanlar dis (katmanli) sekillerdir
        if hier[idx][3] != -1:
            continue
        area = float(cv2.contourArea(cnt))
        if area < min_area:
            continue

        outer_pts, outer_approx = to_norm_points(cnt)
        if len(outer_pts) < 3:
            continue

        cv2.drawContours(preview, [shift_for_preview(outer_approx)], -1, (0, 220, 0), 2)

        holes = []
        child_idx = int(hier[idx][2])
        while child_idx != -1:
            child_cnt = contours[child_idx]
            if float(cv2.contourArea(child_cnt)) >= min_area * 0.25:
                hole_pts, hole_approx = to_norm_points(child_cnt)
                if len(hole_pts) >= 3:
                    holes.append(hole_pts)
                    total_holes += 1
                    cv2.drawContours(
                        preview, [shift_for_preview(hole_approx)], -1, (255, 60, 60), 2
                    )
            child_idx = int(hier[child_idx][0])

        shapes.append(
            {
                "outer": outer_pts,
                "holes": holes,
                "area_px": round(area, 1),
            }
        )

    if not shapes:
        raise ValueError(
            "Belirlenen minimum alandan buyuk sekil bulunamadi. --min-area degerini dusurun."
        )

    preview_path = os.path.join(output_dir, "preview_contour.png")
    Image.fromarray(preview).save(preview_path)

    data = {
        "mode": "contour",
        "input_path": os.path.abspath(input_path),
        "preview_path": os.path.abspath(preview_path),
        "binary_path": os.path.abspath(binary_path),
        "width": w,
        "height": h,
        "aspect_ratio": round(w / float(h), 5),
        "threshold_used": thresh_used,
        "invert": invert,
        "simplify": simplify,
        "shape_count": len(shapes),
        "hole_count": total_holes,
        "elapsed_sec": round(time.time() - t0, 2),
        "shapes": shapes,
    }

    json_path = os.path.join(output_dir, "contours_data.json")
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False)

    print(
        f"[CONTOUR] Tamamlandi: {len(shapes)} sekil, {total_holes} ic delik "
        f"({data['elapsed_sec']} sn)",
        flush=True,
    )
    print(f"[CONTOUR] Onizleme: {preview_path}", flush=True)
    return json_path


def run_depth_mode(
    input_path: str,
    output_dir: str,
    resolution: int = 160,
    blur: int = 3,
    invert: bool = False,
    model_name: str = "depth-anything/Depth-Anything-V2-Small-hf",
) -> str:
    """Mod 2: Yapay zeka ile derinlik haritasi (heightmap) ve doku cikarir."""
    import torch
    import torch.nn.functional as F
    from transformers import AutoImageProcessor, AutoModelForDepthEstimation

    t0 = time.time()
    rgb = load_rgb_image(input_path, max_size=1024)
    orig_w, orig_h = rgb.size

    texture_path = os.path.join(output_dir, "texture.png")
    rgb.save(texture_path)

    device = "mps" if torch.backends.mps.is_available() else "cpu"
    print(f"[AI] Model yukleniyor: {model_name} (cihaz: {device})...", flush=True)
    print(
        "[AI] (Ilk calistirmada model agirliklari indirilecektir, ~100 MB)",
        flush=True,
    )

    processor = AutoImageProcessor.from_pretrained(model_name)
    model = AutoModelForDepthEstimation.from_pretrained(model_name)

    try:
        model.to(device)
    except Exception:
        device = "cpu"
        model.to(device)
    model.eval()

    inputs = processor(images=rgb, return_tensors="pt")
    try:
        inputs_dev = {k: v.to(device) for k, v in inputs.items()}
        with torch.no_grad():
            outputs = model(**inputs_dev)
            pred = outputs.predicted_depth
    except RuntimeError as exc:
        if device != "cpu":
            print(f"[AI] MPS hatasi, CPU moduna geciliyor: {exc}", flush=True)
            device = "cpu"
            model.to(device)
            with torch.no_grad():
                outputs = model(**inputs)
                pred = outputs.predicted_depth
        else:
            raise

    # CPU uzerinde bicubic yeniden boyutlandirma (MPS uyumluluk riskini sifirlar)
    depth_full = (
        F.interpolate(
            pred.detach().float().cpu().unsqueeze(1),
            size=(orig_h, orig_w),
            mode="bicubic",
            align_corners=False,
        )
        .squeeze()
        .numpy()
    )

    d_min, d_max = float(depth_full.min()), float(depth_full.max())
    if d_max - d_min < 1e-8:
        depth_norm = np.zeros_like(depth_full, dtype=np.float32)
    else:
        depth_norm = ((depth_full - d_min) / (d_max - d_min)).astype(np.float32)

    if invert:
        depth_norm = 1.0 - depth_norm

    if blur > 0:
        k = int(blur) if int(blur) % 2 == 1 else int(blur) + 1
        k = max(3, k)
        depth_norm = cv2.GaussianBlur(depth_norm, (k, k), 0)

    depth_u8 = np.clip(depth_norm * 255.0, 0, 255).astype(np.uint8)
    depth_map_path = os.path.join(output_dir, "depth_map.png")
    Image.fromarray(depth_u8).save(depth_map_path)

    res = max(16, int(resolution))
    if orig_w >= orig_h:
        grid_w = res
        grid_h = max(16, int(round(res * orig_h / float(orig_w))))
    else:
        grid_h = res
        grid_w = max(16, int(round(res * orig_w / float(orig_h))))

    depth_grid = cv2.resize(depth_norm, (grid_w, grid_h), interpolation=cv2.INTER_AREA)
    g_min, g_max = float(depth_grid.min()), float(depth_grid.max())
    if g_max - g_min >= 1e-8:
        depth_grid = (depth_grid - g_min) / (g_max - g_min)

    # Satir 0: goruntunun ustu, Satir grid_h-1: goruntunun alti
    heights = [[round(float(v), 4) for v in row] for row in depth_grid]

    data = {
        "mode": "depth",
        "input_path": os.path.abspath(input_path),
        "texture_path": os.path.abspath(texture_path),
        "depth_map_path": os.path.abspath(depth_map_path),
        "orig_width": orig_w,
        "orig_height": orig_h,
        "grid_w": grid_w,
        "grid_h": grid_h,
        "aspect_ratio": round(orig_w / float(orig_h), 5),
        "model_name": model_name,
        "device_used": device,
        "elapsed_sec": round(time.time() - t0, 2),
        "heights": heights,
    }

    json_path = os.path.join(output_dir, "depth_data.json")
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False)

    print(
        f"[DEPTH] Tamamlandi: {grid_w}x{grid_h} izgara, cihaz={device} "
        f"({data['elapsed_sec']} sn)",
        flush=True,
    )
    print(f"[DEPTH] Derinlik haritasi: {depth_map_path}", flush=True)
    return json_path


def parse_args():
    parser = argparse.ArgumentParser(
        description="2B goruntuden 3B kontur veya derinlik verisi uretici"
    )
    parser.add_argument(
        "--mode",
        choices=["contour", "depth"],
        required=True,
        help="Isleme modu: contour (logo/cizim) veya depth (fotograf/obje)",
    )
    parser.add_argument("--input", required=True, help="Giris 2B gorsel yolu")
    parser.add_argument(
        "--output-dir",
        required=True,
        help="Cikti dosyalarinin kaydedilecegi klasor",
    )
    parser.add_argument("--invert", action="store_true", help="Sonucu ters cevir")

    # Contour ayarlari
    parser.add_argument(
        "--threshold",
        type=int,
        default=0,
        help="Manuel esik degeri (1-254). 0 = otomatik Otsu",
    )
    parser.add_argument(
        "--simplify",
        type=float,
        default=0.004,
        help="Kontur sadelestirme orani (kucuk = daha cok nokta)",
    )
    parser.add_argument(
        "--min-area",
        type=float,
        default=150.0,
        help="Yoksayilacak minimum sekil alani (piksel^2)",
    )

    # Depth ayarlari
    parser.add_argument(
        "--resolution",
        type=int,
        default=160,
        help="3B mesh izgarasi uzun kenar cozunurlugu",
    )
    parser.add_argument(
        "--blur",
        type=int,
        default=3,
        help="Derinlik haritasi yumusatma miktari (0 = kapali)",
    )
    parser.add_argument(
        "--model",
        type=str,
        default="depth-anything/Depth-Anything-V2-Small-hf",
        help="Hugging Face derinlik modeli adi",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()

    if not os.path.isfile(args.input):
        print(f"HATA: Gorsel dosyasi bulunamadi: {args.input}", file=sys.stderr)
        return 1

    os.makedirs(args.output_dir, exist_ok=True)

    try:
        if args.mode == "contour":
            json_path = run_contour_mode(
                input_path=args.input,
                output_dir=args.output_dir,
                threshold=args.threshold,
                invert=args.invert,
                simplify=args.simplify,
                min_area=args.min_area,
            )
        else:
            json_path = run_depth_mode(
                input_path=args.input,
                output_dir=args.output_dir,
                resolution=args.resolution,
                blur=args.blur,
                invert=args.invert,
                model_name=args.model,
            )
        print(f"OUTPUT_JSON: {os.path.abspath(json_path)}", flush=True)
        return 0
    except Exception as exc:
        print(f"HATA: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())