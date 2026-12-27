"""
Furkan Solmaz - 2B Goruntuden 3B Model Olusturma (B-Projesi)
Maya 2026 icin gercek, kapali (watertight) ve duzenlenebilir 3B mesh olusturucu.

Dis kutuphane gerektirmez; yalnizca Maya'nin yerlesik Python API'sini kullanir.
"""
import maya.cmds as cmds
import json
import math
import os

import maya.api.OpenMaya as om


# ---------------------------------------------------------------------------
# Yardimci Matematik Fonksiyonlari (Mod 1 - Delikli Poligon Ucgenleme)
# ---------------------------------------------------------------------------

def _dist2(a, b):
    dx = a[0] - b[0]
    dy = a[1] - b[1]
    return dx * dx + dy * dy


def _cross(a, b, c):
    return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])


def _signed_area(pts):
    n = len(pts)
    if n < 3:
        return 0.0
    total = 0.0
    for i in range(n):
        x0, y0 = pts[i]
        x1, y1 = pts[(i + 1) % n]
        total += x0 * y1 - x1 * y0
    return 0.5 * total


def _dedupe_loop(pts, eps=1e-5):
    """Ardisik cok yakin noktalari temizler."""
    eps2 = eps * eps
    cleaned = []
    for pt in pts:
        p = (float(pt[0]), float(pt[1]))
        if not cleaned or _dist2(cleaned[-1], p) > eps2:
            cleaned.append(p)
    while len(cleaned) > 1 and _dist2(cleaned[0], cleaned[-1]) <= eps2:
        cleaned.pop()
    return cleaned


def _point_in_triangle_ccw(p, a, b, c, eps=1e-10):
    """CCW (saat yonu tersi) ucgende p noktasinin icerde/kenarda olup olmadigi."""
    return (
        _cross(a, b, p) >= -eps
        and _cross(b, c, p) >= -eps
        and _cross(c, a, p) >= -eps
    )


def _point_in_any_triangle(p, a, b, c, eps=1e-10):
    if _cross(a, b, c) < 0.0:
        b, c = c, b
    return _point_in_triangle_ccw(p, a, b, c, eps=eps)


def _is_in_cone(prev_pt, curr_pt, next_pt, target_pt, eps=1e-10):
    """target_pt noktasinin CCW poligondaki curr_pt kosesinin ic acisinda olup olmadigi."""
    turn = _cross(prev_pt, curr_pt, next_pt)
    if turn > eps:  # Konveks kose
        return (
            _cross(curr_pt, next_pt, target_pt) >= -eps
            and _cross(prev_pt, curr_pt, target_pt) >= -eps
        )
    # Icbukey (reflex) kose
    return (
        _cross(curr_pt, next_pt, target_pt) >= -eps
        or _cross(prev_pt, curr_pt, target_pt) >= -eps
    )


def _bridge_hole_into_outer(verts, outer_ids, hole_ids):
    """
    Eberly algoritmasi ile CW deligi CCW dis sinira kopruyle baglar.
    Tek bir birlesik indeks listesi dondurur.
    """
    h_max_pos = max(
        range(len(hole_ids)),
        key=lambda i: (verts[hole_ids[i]][0], verts[hole_ids[i]][1]),
    )
    m_pt = verts[hole_ids[h_max_pos]]
    mx, my = m_pt

    best_ix = float("inf")
    best_edge = None
    best_exact_pos = None
    n_out = len(outer_ids)

    # M noktasindan +X yonune yatay isin gonder
    for i in range(n_out):
        j = (i + 1) % n_out
        a = verts[outer_ids[i]]
        b = verts[outer_ids[j]]
        ax, ay = a
        bx, by = b

        # Tam kose uzerinden geciyorsa
        if abs(ay - my) <= 1e-9 and ax >= mx - 1e-9:
            if ax < best_ix:
                best_ix = ax
                best_exact_pos = i
                best_edge = (i, j)
            continue

        # Yatay kenar uzerindeyse
        if abs(ay - by) <= 1e-9:
            if abs(ay - my) <= 1e-9:
                lo_x, hi_x = (ax, bx) if ax <= bx else (bx, ax)
                if hi_x >= mx - 1e-9:
                    ix = max(mx, lo_x)
                    if ix < best_ix:
                        best_ix = ix
                        best_exact_pos = i if ax <= bx else j
                        best_edge = (i, j)
            continue

        # Dis sinir CCW oldugu icin +X isininin carptigi sag kenarlar yukari (ay < by) gider
        if ay <= my < by:
            t = (my - ay) / (by - ay)
            ix = ax + t * (bx - ax)
            if ix >= mx - 1e-9 and ix < best_ix:
                best_ix = ix
                best_exact_pos = None
                best_edge = (i, j)

    if best_edge is None:
        # Yedek: en yakin sagdaki veya genel olarak en yakin kose
        candidates = [i for i in range(n_out) if verts[outer_ids[i]][0] >= mx - 1e-9]
        pool = candidates if candidates else list(range(n_out))
        target_pos = min(pool, key=lambda i: _dist2(verts[outer_ids[i]], m_pt))
    elif best_exact_pos is not None:
        target_pos = best_exact_pos
    else:
        i0, i1 = best_edge
        p_pos = i0 if verts[outer_ids[i0]][0] >= verts[outer_ids[i1]][0] else i1
        p_pt = verts[outer_ids[p_pos]]
        i_pt = (best_ix, my)

        # (M, I, P) ucgeni icinde kalan icbukey (reflex) koseleri kontrol et
        target_pos = p_pos
        best_score = None
        for r_pos in range(n_out):
            if r_pos == p_pos:
                continue
            r_pt = verts[outer_ids[r_pos]]
            if _dist2(r_pt, m_pt) <= 1e-12 or _dist2(r_pt, p_pt) <= 1e-12:
                continue
            if r_pt[0] < mx - 1e-9:
                continue
            prev_pt = verts[outer_ids[(r_pos - 1) % n_out]]
            next_pt = verts[outer_ids[(r_pos + 1) % n_out]]
            if _cross(prev_pt, r_pt, next_pt) >= -1e-10:
                continue  # Konveks koseyi atla
            if _point_in_any_triangle(r_pt, m_pt, i_pt, p_pt):
                angle = math.atan2(abs(r_pt[1] - my), max(0.0, r_pt[0] - mx))
                score = (angle, _dist2(r_pt, m_pt))
                if best_score is None or score < best_score:
                    best_score = score
                    target_pos = r_pos

    # Ayni koordinatta birden fazla kopru kopyasi varsa dogru ic aciyi sec
    target_pt = verts[outer_ids[target_pos]]
    same_pos = [
        i for i in range(n_out) if _dist2(verts[outer_ids[i]], target_pt) <= 1e-12
    ]
    if len(same_pos) > 1:
        valid = []
        for pos in same_pos:
            prev_pt = verts[outer_ids[(pos - 1) % n_out]]
            next_pt = verts[outer_ids[(pos + 1) % n_out]]
            if _is_in_cone(prev_pt, target_pt, next_pt, m_pt):
                valid.append(pos)
        if valid:
            target_pos = valid[0]

    # Deligi dis sinira ekle
    return (
        outer_ids[: target_pos + 1]
        + hole_ids[h_max_pos:]
        + hole_ids[: h_max_pos + 1]
        + [outer_ids[target_pos]]
        + outer_ids[target_pos + 1 :]
    )


def _ear_clip_polygon(verts, poly_ids):
    """Basit veya koprulu CCW poligonu ucgen listesine boler."""
    ids = list(poly_ids)
    triangles = []
    max_iters = max(100, len(ids) * len(ids) * 2)
    iters = 0

    while len(ids) > 3 and iters < max_iters:
        iters += 1
        n = len(ids)
        clipped = False

        for pass_idx in (0, 1):
            tol = 1e-10 if pass_idx == 0 else -1e-8
            for i in range(n):
                ia = ids[(i - 1) % n]
                ib = ids[i]
                ic = ids[(i + 1) % n]
                a, b, c = verts[ia], verts[ib], verts[ic]

                if _dist2(a, b) <= 1e-12 or _dist2(b, c) <= 1e-12 or _dist2(c, a) <= 1e-12:
                    ids.pop(i)
                    clipped = True
                    break

                area2 = _cross(a, b, c)
                if pass_idx == 0 and area2 <= tol:
                    continue
                if pass_idx == 1 and area2 < tol:
                    continue

                if area2 > 1e-10:
                    has_inside = False
                    for k in range(n):
                        ik = ids[k]
                        p = verts[ik]
                        # Kopru sebebiyle ciftlenen kose ikizlerini atla
                        if (
                            _dist2(p, a) <= 1e-12
                            or _dist2(p, b) <= 1e-12
                            or _dist2(p, c) <= 1e-12
                        ):
                            continue
                        if _point_in_triangle_ccw(p, a, b, c, eps=1e-10):
                            has_inside = True
                            break
                    if has_inside:
                        continue

                if area2 > 1e-10:
                    triangles.append((ia, ib, ic))
                ids.pop(i)
                clipped = True
                break
            if clipped:
                break

        if not clipped:
            # Acil cikis: kalan acik zincirden en kucuk alanli koseyi kapat
            best_i = 0
            best_area = float("inf")
            for i in range(n):
                a = verts[ids[(i - 1) % n]]
                b = verts[ids[i]]
                c = verts[ids[(i + 1) % n]]
                ar = abs(_cross(a, b, c))
                if ar < best_area:
                    best_area = ar
                    best_i = i
            ia = ids[(best_i - 1) % n]
            ib = ids[best_i]
            ic = ids[(best_i + 1) % n]
            if _cross(verts[ia], verts[ib], verts[ic]) > 1e-10:
                triangles.append((ia, ib, ic))
            ids.pop(best_i)

    if len(ids) == 3:
        ia, ib, ic = ids
        if abs(_cross(verts[ia], verts[ib], verts[ic])) > 1e-10:
            if _cross(verts[ia], verts[ib], verts[ic]) > 0.0:
                triangles.append((ia, ib, ic))
            else:
                triangles.append((ia, ic, ib))

    return triangles


# ---------------------------------------------------------------------------
# Malzeme ve Mesh Son Isleme Yardimcilari
# ---------------------------------------------------------------------------

def _assign_default_shader(shape_name):
    cmds.sets(shape_name, edit=True, forceElement="initialShadingGroup")


def _apply_image_material(transform_name, image_path, mat_prefix="Img3D_Mat"):
    """Olusturulan 3B modele orijinal gorseli Lambert doku olarak atar."""
    if not image_path or not os.path.isfile(image_path):
        return None

    shader = cmds.shadingNode("lambert", asShader=True, name=f"{mat_prefix}_Shader")
    sg = cmds.sets(
        renderable=True, noSurfaceShader=True, empty=True, name=f"{mat_prefix}_SG"
    )
    cmds.connectAttr(f"{shader}.outColor", f"{sg}.surfaceShader", force=True)

    file_node = cmds.shadingNode(
        "file", asTexture=True, isColorManaged=True, name=f"{mat_prefix}_Tex"
    )
    p2d = cmds.shadingNode(
        "place2dTexture", asUtility=True, name=f"{mat_prefix}_P2D"
    )

    p2d_attrs = [
        "coverage",
        "translateFrame",
        "rotateFrame",
        "mirrorU",
        "mirrorV",
        "stagger",
        "wrapU",
        "wrapV",
        "repeatUV",
        "offset",
        "rotateUV",
        "noiseUV",
        "vertexUvOne",
        "vertexUvTwo",
        "vertexUvThree",
        "vertexCameraOne",
    ]
    for attr in p2d_attrs:
        cmds.connectAttr(f"{p2d}.{attr}", f"{file_node}.{attr}", force=True)
    cmds.connectAttr(f"{p2d}.outUV", f"{file_node}.uvCoord", force=True)
    cmds.connectAttr(f"{p2d}.outUvFilterSize", f"{file_node}.uvFilterSize", force=True)
    cmds.connectAttr(f"{file_node}.outColor", f"{shader}.color", force=True)

    cmds.setAttr(f"{file_node}.fileTextureName", os.path.abspath(image_path), type="string")
    cmds.sets(transform_name, edit=True, forceElement=sg)
    return shader


def _post_process_mesh(transform_name, soft_angle=35.0, smooth=False, reduce_pct=0):
    """Yumusatma, kenar normali ve poligon azaltma islemlerini uygular."""
    if reduce_pct and float(reduce_pct) > 0:
        pct = max(5.0, min(90.0, float(reduce_pct)))
        cmds.polyReduce(
            transform_name,
            percentage=pct,
            keepBorder=True,
            keepMapBorder=True,
            ch=False,
        )

    if smooth:
        cmds.polySmooth(transform_name, divisions=1, ch=False)

    cmds.polySoftEdge(transform_name, angle=soft_angle, ch=False)
    cmds.delete(transform_name, constructionHistory=True)
    cmds.xform(transform_name, centerPivots=True)


def _create_mesh_from_arrays(points, poly_counts, poly_connects, u_vals, v_vals, name):
    """OpenMaya 2.0 (MFnMesh) ile yuksek hizda UV'li gercek poligon mesh kurar."""
    m_points = om.MPointArray([om.MPoint(p[0], p[1], p[2]) for p in points])
    m_counts = om.MIntArray(poly_counts)
    m_connects = om.MIntArray(poly_connects)
    m_u = om.MFloatArray(u_vals)
    m_v = om.MFloatArray(v_vals)

    fn_mesh = om.MFnMesh()
    shape_obj = fn_mesh.create(m_points, m_counts, m_connects)
    fn_mesh.setUVs(m_u, m_v)
    fn_mesh.assignUVs(m_counts, m_connects)

    dag_node = om.MFnDagNode(shape_obj)
    if shape_obj.hasFn(om.MFn.kTransform):
        raw_transform = dag_node.fullPathName()
    else:
        transform_obj = dag_node.parent(0)
        raw_transform = om.MFnDagNode(transform_obj).fullPathName()

    transform_name = cmds.rename(raw_transform, name)
    
    shapes = cmds.listRelatives(transform_name, shapes=True, fullPath=True) or []
    if shapes:
        _assign_default_shader(shapes[0])
    return transform_name


# ---------------------------------------------------------------------------
# Mod 2: Derinlik Haritasindan Kapali 3B Kati Model (Depth Mesh)
# ---------------------------------------------------------------------------

def build_depth_mesh(
    json_path,
    width=10.0,
    relief_depth=2.5,
    base_thickness=0.6,
    apply_texture=True,
    smooth=False,
    reduce_pct=0,
    name="DepthModel_3D",
):
    """depth_data.json dosyasindan arka yuzu ve yan duvarlari kapali 3B model uretir."""
    with open(json_path, "r", encoding="utf-8") as f:
        data = json.load(f)

    heights = data["heights"]
    grid_h = len(heights)
    grid_w = len(heights[0])
    aspect = float(data.get("aspect_ratio", grid_w / float(grid_h)))
    height = float(width) / max(0.05, aspect)

    points = []
    u_vals = []
    v_vals = []

    # On yuzey noktalari (satir 0 = goruntunun ustu, +Y)
    for r in range(grid_h):
        v = 1.0 - (r / float(grid_h - 1))
        y = (0.5 - r / float(grid_h - 1)) * height
        row = heights[r]
        for c in range(grid_w):
            u = c / float(grid_w - 1)
            x = (u - 0.5) * float(width)
            z = float(base_thickness) + float(row[c]) * float(relief_depth)
            points.append((x, y, z))
            u_vals.append(u)
            v_vals.append(v)

    def f_idx(r, c):
        return r * grid_w + c

    # Dis cevre dongusu (on taraftan +Z bakildiginda CCW)
    perim_front = []
    for r in range(grid_h):  # Sol kenar: ustten alta
        perim_front.append(f_idx(r, 0))
    for c in range(1, grid_w):  # Alt kenar: soldan saga
        perim_front.append(f_idx(grid_h - 1, c))
    for r in range(grid_h - 2, -1, -1):  # Sag kenar: alttan uste
        perim_front.append(f_idx(r, grid_w - 1))
    for c in range(grid_w - 2, 0, -1):  # Ust kenar: sagdan sola
        perim_front.append(f_idx(0, c))

    # Arka yuzey cevre noktalari (Z = 0)
    perim_back = []
    for idx in perim_front:
        fx, fy, _ = points[idx]
        perim_back.append(len(points))
        points.append((fx, fy, 0.0))
        u_vals.append(u_vals[idx])
        v_vals.append(v_vals[idx])

    back_center_idx = len(points)
    points.append((0.0, 0.0, 0.0))
    u_vals.append(0.5)
    v_vals.append(0.5)

    poly_counts = []
    poly_connects = []

    # On yuzey quadlari (disari normal: +Z)
    for r in range(grid_h - 1):
        for c in range(grid_w - 1):
            v00 = f_idx(r, c)
            v10 = f_idx(r + 1, c)
            v11 = f_idx(r + 1, c + 1)
            v01 = f_idx(r, c + 1)
            poly_counts.append(4)
            poly_connects.extend((v00, v10, v11, v01))

    # Yan duvar quadlari (disari normal)
    perim_len = len(perim_front)
    for i in range(perim_len):
        j = (i + 1) % perim_len
        f0, f1 = perim_front[i], perim_front[j]
        b0, b1 = perim_back[i], perim_back[j]
        poly_counts.append(4)
        poly_connects.extend((f0, b0, b1, f1))

    # Arka kapak ucgenleri (disari normal: -Z)
    for i in range(perim_len):
        j = (i + 1) % perim_len
        poly_counts.append(3)
        poly_connects.extend((back_center_idx, perim_back[j], perim_back[i]))

    mesh_name = _create_mesh_from_arrays(
        points, poly_counts, poly_connects, u_vals, v_vals, name
    )
    _post_process_mesh(mesh_name, soft_angle=60.0, smooth=smooth, reduce_pct=reduce_pct)

    if apply_texture:
        tex_path = data.get("texture_path") or data.get("input_path")
        _apply_image_material(mesh_name, tex_path, mat_prefix=mesh_name)

    v_count = cmds.polyEvaluate(mesh_name, vertex=True)
    f_count = cmds.polyEvaluate(mesh_name, face=True)
    print(f"[MAYA] Derinlik modeli olusturuldu: {mesh_name} ({v_count} vertex, {f_count} face)")
    return mesh_name


# ---------------------------------------------------------------------------
# Mod 1: Kontur Verisinden Delikli 3B Kati Model (Logo / Ikon Extrude)
# ---------------------------------------------------------------------------

def build_contour_mesh(
    json_path,
    size=8.0,
    extrude_depth=0.8,
    apply_texture=True,
    smooth=False,
    reduce_pct=0,
    name="ContourModel_3D",
):
    """contours_data.json dosyasindan delikleri korunmus kapali 3B kati model uretir."""
    with open(json_path, "r", encoding="utf-8") as f:
        data = json.load(f)

    aspect = float(data.get("aspect_ratio", 1.0))
    if aspect >= 1.0:
        uv_sx, uv_sy = 1.0, aspect
    else:
        uv_sx, uv_sy = 1.0 / max(0.05, aspect), 1.0

    created_parts = []

    for s_idx, shape in enumerate(data.get("shapes", [])):
        outer_raw = _dedupe_loop(shape.get("outer", []))
        if len(outer_raw) < 3:
            continue
        outer_area = _signed_area(outer_raw)
        if abs(outer_area) < 1e-8:
            continue
        if outer_area < 0.0:
            outer_raw.reverse()  # Dis sinir CCW olmali

        verts_2d = list(outer_raw)
        outer_ids = list(range(len(verts_2d)))
        all_loops = [list(outer_ids)]

        holes_prepared = []
        for h_raw in shape.get("holes", []):
            h_clean = _dedupe_loop(h_raw)
            if len(h_clean) < 3:
                continue
            h_area = _signed_area(h_clean)
            if abs(h_area) < 1e-8:
                continue
            if h_area > 0.0:
                h_clean.reverse()  # Ic delik CW olmali
            max_x = max(p[0] for p in h_clean)
            holes_prepared.append((max_x, h_clean))

        # Sagdan sola sirala (Eberly kosulu)
        holes_prepared.sort(key=lambda item: item[0], reverse=True)

        merged_ids = list(outer_ids)
        for _, h_pts in holes_prepared:
            start_idx = len(verts_2d)
            verts_2d.extend(h_pts)
            h_ids = list(range(start_idx, start_idx + len(h_pts)))
            all_loops.append(list(h_ids))
            merged_ids = _bridge_hole_into_outer(verts_2d, merged_ids, h_ids)

        triangles = _ear_clip_polygon(verts_2d, merged_ids)
        if not triangles:
            continue

        n = len(verts_2d)
        points = []
        u_vals = []
        v_vals = []

        # On yuzey (Z = extrude_depth)
        for nx, ny in verts_2d:
            points.append((nx * float(size), ny * float(size), float(extrude_depth)))
            u_vals.append(max(0.0, min(1.0, nx * uv_sx + 0.5)))
            v_vals.append(max(0.0, min(1.0, ny * uv_sy + 0.5)))

        # Arka yuzey (Z = 0.0)
        for nx, ny in verts_2d:
            points.append((nx * float(size), ny * float(size), 0.0))
            u_vals.append(max(0.0, min(1.0, nx * uv_sx + 0.5)))
            v_vals.append(max(0.0, min(1.0, ny * uv_sy + 0.5)))

        poly_counts = []
        poly_connects = []

        # On ve arka ucgen kapaklar
        for ia, ib, ic in triangles:
            poly_counts.append(3)
            poly_connects.extend((ia, ib, ic))
            poly_counts.append(3)
            poly_connects.extend((n + ia, n + ic, n + ib))

        # Dis ve ic (delik) yan duvarlar
        for loop in all_loops:
            llen = len(loop)
            for i in range(llen):
                i0 = loop[i]
                i1 = loop[(i + 1) % llen]
                poly_counts.append(4)
                poly_connects.extend((i0, n + i0, n + i1, i1))

        part_name = f"{name}_part{s_idx + 1}"
        part_mesh = _create_mesh_from_arrays(
            points, poly_counts, poly_connects, u_vals, v_vals, part_name
        )
        created_parts.append(part_mesh)

    if not created_parts:
        raise RuntimeError("Kontur verisinden gecerli 3B geometri olusturulamadi.")

    if len(created_parts) == 1:
        mesh_name = cmds.rename(created_parts[0], name)
    else:
        united = cmds.polyUnite(created_parts, ch=False, mergeUVSets=True, name=name)
        mesh_name = united[0]

    _post_process_mesh(mesh_name, soft_angle=30.0, smooth=smooth, reduce_pct=reduce_pct)

    if apply_texture:
        tex_path = data.get("input_path")
        _apply_image_material(mesh_name, tex_path, mat_prefix=mesh_name)

    v_count = cmds.polyEvaluate(mesh_name, vertex=True)
    f_count = cmds.polyEvaluate(mesh_name, face=True)
    print(f"[MAYA] Kontur modeli olusturuldu: {mesh_name} ({v_count} vertex, {f_count} face)")
    return mesh_name


def build_from_json(json_path, **kwargs):
    """JSON icindeki mode alanina gore otomatik olarak dogru olusturucuyu cagirir."""
    with open(json_path, "r", encoding="utf-8") as f:
        mode = json.load(f).get("mode")
    if mode == "contour":
        return build_contour_mesh(json_path, **kwargs)
    if mode == "depth":
        return build_depth_mesh(json_path, **kwargs)
    raise ValueError(f"Bilinmeyen JSON modu: {mode}")