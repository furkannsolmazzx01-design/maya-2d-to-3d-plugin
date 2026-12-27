from __future__ import annotations

import argparse
import inspect
import os
import shutil
import sys
import time
import zipfile
from typing import Any

from gradio_client import Client

try:
    from gradio_client import handle_file
except ImportError:
    handle_file = None

DEFAULT_SPACE = "TencentARC/InstantMesh"
MESH_EXTS = (".obj", ".glb", ".gltf", ".ply", ".stl", ".off")
IMG_EXTS = (".png", ".jpg", ".jpeg", ".webp")


def _wrap_file(path: str) -> Any:
    if handle_file is not None:
        return handle_file(path)
    return path


def _safe_copy(src: str, dst: str) -> str:
    if os.path.abspath(src) != os.path.abspath(dst):
        shutil.copy2(src, dst)
    return dst


def _create_client(
    space_id: str, hf_token: str | None = None, timeout_sec: float = 300.0
) -> Client:
    sig = inspect.signature(Client.__init__)
    kwargs: dict[str, Any] = {}
    if hf_token:
        if "token" in sig.parameters:
            kwargs["token"] = hf_token
        elif "hf_token" in sig.parameters:
            kwargs["hf_token"] = hf_token
    if "httpx_kwargs" in sig.parameters:
        import httpx

        kwargs["httpx_kwargs"] = {
            "timeout": httpx.Timeout(
                timeout_sec,
                connect=60.0,
                read=timeout_sec,
                write=timeout_sec,
                pool=60.0,
            )
        }
    elif "timeout" in sig.parameters:
        kwargs["timeout"] = timeout_sec
    return Client(space_id, **kwargs)


def _get_api_dict(client: Client) -> dict[str, Any]:
    try:
        sig = inspect.signature(client.view_api)
        kwargs: dict[str, Any] = {}
        if "all_endpoints" in sig.parameters:
            kwargs["all_endpoints"] = False
        if "print_info" in sig.parameters:
            kwargs["print_info"] = False
        if "return_format" in sig.parameters:
            kwargs["return_format"] = "dict"
        info = client.view_api(**kwargs)
        if isinstance(info, dict):
            return info
    except Exception:
        pass
    return {}


def _extract_paths(obj: Any) -> list[str]:
    found: list[str] = []
    if isinstance(obj, str):
        if os.path.exists(obj):
            found.append(obj)
    elif isinstance(obj, dict):
        for key in ("path", "value", "name"):
            val = obj.get(key)
            if isinstance(val, str) and os.path.exists(val):
                found.append(val)
        for val in obj.values():
            if isinstance(val, (list, tuple, dict)):
                found.extend(_extract_paths(val))
    elif isinstance(obj, (list, tuple)):
        for item in obj:
            found.extend(_extract_paths(item))
    # Tekrarlari sirayi koruyarak temizle
    return list(dict.fromkeys(found))


def _call_endpoint(
    client: Client,
    named_endpoints: dict[str, Any],
    api_name: str,
    kw_candidates: dict[str, Any],
    fallback_args: list[Any],
) -> Any:
    ep_info = named_endpoints.get(api_name)
    if isinstance(ep_info, dict):
        params = ep_info.get("parameters") or []
        param_names = [
            p.get("parameter_name")
            for p in params
            if isinstance(p, dict) and p.get("parameter_name")
        ]
        if param_names:
            matched_kwargs = {
                name: kw_candidates[name]
                for name in param_names
                if name in kw_candidates
            }
            if len(matched_kwargs) == len(param_names):
                return client.predict(**matched_kwargs, api_name=api_name)

    return client.predict(*fallback_args, api_name=api_name)


def _prepare_obj_from_output(
    paths: list[str], output_dir: str, out_obj_path: str
) -> str:
    mesh_candidates: list[str] = []

    for path in paths:
        ext = os.path.splitext(path)[1].lower()
        if ext in MESH_EXTS:
            mesh_candidates.append(path)
        elif ext == ".zip":
            extract_dir = os.path.join(output_dir, "_cloud_zip_tmp")
            os.makedirs(extract_dir, exist_ok=True)
            with zipfile.ZipFile(path, "r") as zf:
                zf.extractall(extract_dir)
            for root, _, files in os.walk(extract_dir):
                for fname in files:
                    if os.path.splitext(fname)[1].lower() in MESH_EXTS:
                        mesh_candidates.append(os.path.join(root, fname))

    if not mesh_candidates:
        raise RuntimeError(
            f"Bulut ciktisinda 3B model dosyasi (.obj/.glb/.ply) bulunamadi. Donen dosyalar: {paths}"
        )

    # Varsa dogrudan .obj dosyasini tercih et
    selected = next(
        (p for p in mesh_candidates if os.path.splitext(p)[1].lower() == ".obj"),
        mesh_candidates[0],
    )
    ext = os.path.splitext(selected)[1].lower()

    if ext == ".obj":
        _safe_copy(selected, out_obj_path)
        src_dir = os.path.dirname(selected)
        stem = os.path.splitext(os.path.basename(selected))[0]
        for entry in os.listdir(src_dir):
            if entry.startswith(stem) and entry.lower().endswith(
                (".mtl", ".png", ".jpg", ".jpeg")
            ):
                src_side = os.path.join(src_dir, entry)
                if os.path.isfile(src_side):
                    _safe_copy(src_side, os.path.join(output_dir, entry))
        return out_obj_path

    # .glb / .gltf / .ply gibi ciktilari Maya icin .obj formatina cevir
    print(f"[Cloud] {ext} formati Maya uyumlu .obj dosyasina donusturuluyor...", flush=True)
    import trimesh

    loaded = trimesh.load(selected)
    if isinstance(loaded, trimesh.Scene):
        if len(loaded.geometry) == 0:
            raise RuntimeError(f"Bos 3B sahne dosyasi alindi: {selected}")
        if hasattr(loaded, "to_geometry"):
            mesh = loaded.to_geometry()
        else:
            mesh = trimesh.util.concatenate(list(loaded.geometry.values()))
    else:
        mesh = loaded
    mesh.export(out_obj_path)
    return out_obj_path


def inspect_space(space_id: str, hf_token: str | None = None) -> None:
    print(f"[Cloud] Space baglantisi kontrol ediliyor: {space_id}", flush=True)
    client = _create_client(space_id, hf_token=hf_token)
    print("[Cloud] Baglanti kuruldu. Mevcut API uc noktalari:\n", flush=True)
    client.view_api()


def generate_3d_cloud(
    input_image_path: str,
    output_dir: str,
    model_name: str = "model_3d",
    space_id: str = DEFAULT_SPACE,
    sample_steps: int = 75,
    sample_seed: int = 42,
    remove_bg: bool = True,
    hf_token: str | None = None,
) -> str:
    if not os.path.isfile(input_image_path):
        raise FileNotFoundError(f"Giris gorseli bulunamadi: {input_image_path}")

    os.makedirs(output_dir, exist_ok=True)
    t0 = time.time()

    print(f"[Cloud] Space baglaniyor: {space_id}...", flush=True)
    client = _create_client(space_id, hf_token=hf_token)
    api_info = _get_api_dict(client)
    named_endpoints = api_info.get("named_endpoints", {}) if api_info else {}
    available = list(named_endpoints.keys())
    if available:
        print(f"[Cloud] Algilanan API uc noktalari: {', '.join(available)}", flush=True)

    # InstantMesh standart coklu-aci (3 adimli) akisi
    if named_endpoints and not (
        "/generate_mvs" in named_endpoints and "/make3d" in named_endpoints
    ):
        raise RuntimeError(
            f"'{space_id}' beklenen InstantMesh uc noktalarini (/generate_mvs, /make3d) icermiyor.\n"
            f"Mevcut uc noktalar: {available}\n"
            f"Detay icin terminalde --inspect parametresiyle kontrol edebilirsiniz."
        )

    proc_image_path = input_image_path
    preview_source_path = input_image_path

    if "/check_input_image" in named_endpoints:
        print("[Cloud] 1/4 Giris gorseli dogrulaniyor...", flush=True)
        try:
            _call_endpoint(
                client,
                named_endpoints,
                "/check_input_image",
                {"input_image": _wrap_file(input_image_path)},
                [_wrap_file(input_image_path)],
            )
        except Exception as exc:
            print(f"[Cloud][Uyari] Dogrulama adimi atlandi: {exc}", flush=True)

    if "/preprocess" in named_endpoints:
        print(
            f"[Cloud] 2/4 Gorsel on isleniyor (arka plan sil={remove_bg})...",
            flush=True,
        )
        res_pre = _call_endpoint(
            client,
            named_endpoints,
            "/preprocess",
            {
                "input_image": _wrap_file(input_image_path),
                "do_remove_background": bool(remove_bg),
            },
            [_wrap_file(input_image_path), bool(remove_bg)],
        )
        pre_paths = _extract_paths(res_pre)
        img_pre = next(
            (p for p in pre_paths if os.path.splitext(p)[1].lower() in IMG_EXTS),
            None,
        )
        if img_pre:
            proc_image_path = img_pre
            preview_source_path = img_pre

    print(
        f"[Cloud] 3/4 Coklu-aci goruntuler uretiliyor (steps={sample_steps}, seed={sample_seed})...",
        flush=True,
    )
    res_mvs = _call_endpoint(
        client,
        named_endpoints,
        "/generate_mvs",
        {
            "input_image": _wrap_file(proc_image_path),
            "sample_steps": int(sample_steps),
            "sample_seed": int(sample_seed),
        },
        [_wrap_file(proc_image_path), int(sample_steps), int(sample_seed)],
    )
    mvs_paths = _extract_paths(res_mvs)
    img_mvs = next(
        (p for p in mvs_paths if os.path.splitext(p)[1].lower() in IMG_EXTS),
        None,
    )
    if img_mvs:
        preview_source_path = img_mvs

    preview_path = os.path.join(output_dir, f"{model_name}_input_clean.png")
    if os.path.isfile(preview_source_path):
        _safe_copy(preview_source_path, preview_path)

    print("[Cloud] 4/4 Coklu acidan 3B mesh olusturuluyor (make3d)...", flush=True)
    res_3d = _call_endpoint(client, named_endpoints, "/make3d", {}, [])
    out_paths = _extract_paths(res_3d)

    out_obj_path = os.path.join(output_dir, f"{model_name}.obj")
    _prepare_obj_from_output(out_paths, output_dir, out_obj_path)

    elapsed = time.time() - t0
    print(
        f"[TAMAM] Bulut coklu-aci 3B model kaydedildi: {out_obj_path} ({elapsed:.1f} sn)",
        flush=True,
    )
    print(f"OUTPUT_OBJ: {out_obj_path}", flush=True)
    print(f"PREVIEW_PNG: {preview_path}", flush=True)
    return out_obj_path


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Bulut Hugging Face Space (InstantMesh vb.) uzerinden coklu-aci 3B model uretir."
    )
    parser.add_argument("--input", help="Giris gorseli yolu")
    parser.add_argument("--output-dir", help="Cikti klasoru")
    parser.add_argument("--name", default="model_3d", help="Cikti dosya adi (uzantisiz)")
    parser.add_argument(
        "--space", default=DEFAULT_SPACE, help="Hugging Face Space ID (or. TencentARC/InstantMesh)"
    )
    parser.add_argument("--steps", type=int, default=75, help="Coklu-aci difuzyon adim sayisi")
    parser.add_argument("--seed", type=int, default=42, help="Rastgelelik cekirdegi (seed)")
    parser.add_argument("--no-remove-bg", action="store_true", help="Arka plan silmeyi kapat")
    parser.add_argument(
        "--hf-token",
        default=os.environ.get("HF_TOKEN"),
        help="Opsiyonel Hugging Face token (veya HF_TOKEN ortam degiskeni)",
    )
    parser.add_argument(
        "--inspect",
        action="store_true",
        help="Model uretmeden sadece Space baglantisini ve API uc noktalarini gosterir",
    )
    args = parser.parse_args()

    try:
        if args.inspect:
            inspect_space(args.space, hf_token=args.hf_token)
            return

        if not args.input or not args.output_dir:
            parser.error("--inspect kullanilmiyorsa --input ve --output-dir zorunludur.")

        generate_3d_cloud(
            input_image_path=args.input,
            output_dir=args.output_dir,
            model_name=args.name,
            space_id=args.space,
            sample_steps=args.steps,
            sample_seed=args.seed,
            remove_bg=not args.no_remove_bg,
            hf_token=args.hf_token,
        )
    except Exception as exc:
      import traceback

      traceback.print_exc()
      print(f"[CLOUD HATA] ({type(exc).__name__}) {exc}", file=sys.stderr, flush=True)
      if not isinstance(exc, FileNotFoundError):
          print(
              "[IPUCU] Space uyuyor, kuyruk dolu veya ZeroGPU kotasi bitmis olabilir. "
              "Bir sure sonra tekrar deneyin, ucretsiz Hugging Face token ekleyin ya da --space degistirin.",
              file=sys.stderr,
              flush=True,
          )
      sys.exit(1)


if __name__ == "__main__":
    main()