"""
Furkan Solmaz - 2B Goruntuden 3B Model Olusturma (B-Projesi)
Autodesk Maya 2026 PySide6 Kullanici Arayuzu.
"""

import os
import re
import sys
import subprocess

from PySide6 import QtCore, QtGui, QtWidgets
from shiboken6 import wrapInstance

import maya.cmds as cmds
import maya.OpenMayaUI as omui

PLUGIN_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_ROOT = os.path.dirname(PLUGIN_DIR)
ENGINE_SCRIPT = os.path.join(PROJECT_ROOT, "engine", "process_image.py")
TRIPOSR_SCRIPT = os.path.join(PROJECT_ROOT, "engine", "generate_3d_ai.py")
CLOUD_SCRIPT = os.path.join(PROJECT_ROOT, "engine", "generate_3d_cloud.py")
DEFAULT_VENV_PYTHON = os.path.expanduser("~/maya_ai_venv/bin/python")
DEFAULT_OUTPUT_ROOT = os.path.join(
    PROJECT_ROOT, "maya_sahneleri_ve_modeller", "uretilen_ciktilar"
)
DEFAULT_HF_CACHE = os.path.expanduser(
    "~/.cache/huggingface/hub/models--depth-anything--Depth-Anything-V2-Small-hf/snapshots"
)

if PLUGIN_DIR not in sys.path:
    sys.path.insert(0, PLUGIN_DIR)

import mesh_builder  # noqa: E402

_window_instance = None


def _get_maya_main_window():
    ptr = omui.MQtUtil.mainWindow()
    if ptr is not None:
        return wrapInstance(int(ptr), QtWidgets.QWidget)
    return None


def _sanitize_maya_name(raw_name, fallback="Model_3D"):
    tr_map = str.maketrans("çğıİöşüÇĞÖŞÜ ", "cgiIosuCGOSU_")
    clean = raw_name.strip().translate(tr_map)
    clean = re.sub(r"[^A-Za-z0-9_]", "_", clean)
    clean = re.sub(r"_+", "_", clean).strip("_")
    if not clean:
        return fallback
    if clean[0].isdigit():
        clean = f"M_{clean}"
    return clean


def _has_cached_depth_model():
    if not os.path.isdir(DEFAULT_HF_CACHE):
        return False
    try:
        return any(
            os.path.isdir(os.path.join(DEFAULT_HF_CACHE, entry))
            for entry in os.listdir(DEFAULT_HF_CACHE)
        )
    except OSError:
        return False


def _enable_viewport_textures():
    """Aktif 3B gorunum penceresinde dokulu gorunumu (6 tusu) acar."""
    try:
        panel = cmds.getPanel(withFocus=True)
        if not panel or cmds.getPanel(typeOf=panel) != "modelPanel":
            panels = cmds.getPanel(type="modelPanel") or []
            panel = panels[0] if panels else None
        if panel:
            cmds.modelEditor(
                panel,
                edit=True,
                displayAppearance="smoothShaded",
                displayTextures=True,
            )
    except Exception:
        pass


class EngineWorker(QtCore.QThread):
    """process_image.py, generate_3d_ai.py veya generate_3d_cloud.py betigini arka planda calistirir."""

    log_received = QtCore.Signal(str)
    succeeded = QtCore.Signal(str)
    failed = QtCore.Signal(str)

    def __init__(self, cmd, env, output_key="OUTPUT_JSON:", parent=None):
        super().__init__(parent)
        self._cmd = cmd
        self._env = env
        self._output_key = output_key
        self._proc = None

    def stop(self):
        if self._proc and self._proc.poll() is None:
            try:
                self._proc.terminate()
            except OSError:
                pass

    def run(self):
        output_path = None
        last_lines = []
        try:
            self._proc = subprocess.Popen(
                self._cmd,
                cwd=PROJECT_ROOT,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                env=self._env,
                bufsize=1,
            )
            assert self._proc.stdout is not None
            for raw_line in self._proc.stdout:
                line = raw_line.rstrip()
                if not line:
                    continue
                self.log_received.emit(line)
                last_lines.append(line)
                if len(last_lines) > 10:
                    last_lines.pop(0)
                if line.startswith(self._output_key):
                    output_path = line.split(self._output_key, 1)[1].strip()

            rc = self._proc.wait()
            if rc != 0:
                detail = "\n".join(last_lines[-5:]) or f"Cikis kodu: {rc}"
                self.failed.emit(f"Isleme hatasi (kod {rc}):\n{detail}")
                return
            if not output_path or not os.path.isfile(output_path):
                self.failed.emit(
                    f"Motor tamamlandi ancak cikti dosyasi bulunamadi ({self._output_key})."
                )
                return
            self.succeeded.emit(output_path)
        except Exception as exc:
            self.failed.emit(str(exc))


class ImageTo3DWindow(QtWidgets.QDialog):
    WINDOW_TITLE = "2B -> 3B Model Olusturucu"

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle(self.WINDOW_TITLE)
        self.setObjectName("FurkanImageTo3DWindow")
        self.setWindowFlags(self.windowFlags() | QtCore.Qt.WindowType.Window)
        self.resize(540, 820)

        self._worker = None
        self._last_json_path = None
        self._last_obj_path = None
        self._last_mode = None
        self._last_model_name = None
        self._last_output_dir = None

        self._build_ui()
        self._connect_signals()
        self._update_mode_ui()

    def _build_ui(self):
        main_layout = QtWidgets.QVBoxLayout(self)
        main_layout.setSpacing(10)

        # Baslik
        title_lbl = QtWidgets.QLabel("2B Goruntuden 3B Model Olusturucu")
        title_font = title_lbl.font()
        title_font.setPointSize(14)
        title_font.setBold(True)
        title_lbl.setFont(title_font)
        main_layout.addWidget(title_lbl)

        subtitle_lbl = QtWidgets.QLabel(
            "OpenCV + Depth Anything + TripoSR (Yerel / Sert Yuzey) + Coklu Aci (Bulut API)"
        )
        subtitle_lbl.setStyleSheet("color: #aaaaaa;")
        main_layout.addWidget(subtitle_lbl)

        # 1) Gorsel ve Mod Secimi
        grp_input = QtWidgets.QGroupBox("1. Gorsel ve Yontem Secimi")
        lay_input = QtWidgets.QVBoxLayout(grp_input)

        file_row = QtWidgets.QHBoxLayout()
        self.txt_image_path = QtWidgets.QLineEdit()
        self.txt_image_path.setPlaceholderText("Bilgisayardan bir 2B gorsel secin (.png, .jpg)...")
        self.btn_browse_image = QtWidgets.QPushButton("Gorsel Sec...")
        file_row.addWidget(self.txt_image_path, 1)
        file_row.addWidget(self.btn_browse_image)
        lay_input.addLayout(file_row)

        mode_form = QtWidgets.QFormLayout()
        self.cmb_mode = QtWidgets.QComboBox()
        self.cmb_mode.addItem("Mod 1 — Logo / Ikon / Cizim (OpenCV Kontur)")
        self.cmb_mode.addItem("Mod 2 — Fotograf / Arazi / Obje (AI Derinlik)")
        self.cmb_mode.addItem("Mod 3 — 360° AI 3B Model (TripoSR - Yerel)")
        self.cmb_mode.addItem("Mod 4 — Mekanik / Sert Yuzey (Filtreli TripoSR - Yerel)")
        self.cmb_mode.addItem("Mod 5 — Coklu Aci / Yuksek Detay (Bulut API)")
        self.txt_model_name = QtWidgets.QLineEdit("Model_3D")
        mode_form.addRow("Donusturme Modu:", self.cmb_mode)
        mode_form.addRow("Maya Model Adi:", self.txt_model_name)
        lay_input.addLayout(mode_form)

        # Onizleme kutulari
        preview_row = QtWidgets.QHBoxLayout()
        self.lbl_preview_in = self._make_preview_label("Giris Gorseli")
        self.lbl_preview_out = self._make_preview_label("Kontur / Derinlik / Temiz Onizleme")
        preview_row.addWidget(self.lbl_preview_in, 1)
        preview_row.addWidget(self.lbl_preview_out, 1)
        lay_input.addLayout(preview_row)

        main_layout.addWidget(grp_input)

        # 2) Moda Ozel Ayarlar
        grp_mode = QtWidgets.QGroupBox("2. Mod Ayarlari")
        lay_mode = QtWidgets.QVBoxLayout(grp_mode)
        self.stack_params = QtWidgets.QStackedWidget()

        # Sayfa 0: Contour
        page_contour = QtWidgets.QWidget()
        form_c = QtWidgets.QFormLayout(page_contour)
        self.spn_threshold = QtWidgets.QSpinBox()
        self.spn_threshold.setRange(0, 254)
        self.spn_threshold.setValue(0)
        self.spn_threshold.setSpecialValueText("0 (Otomatik Otsu)")
        self.spn_threshold.setMinimumWidth(165)
        self.spn_threshold.setToolTip("Parlak/golgeli logolarda 180-225 arasi deneyin.")

        self.spn_simplify = QtWidgets.QDoubleSpinBox()
        self.spn_simplify.setRange(0.0005, 0.02)
        self.spn_simplify.setSingleStep(0.0005)
        self.spn_simplify.setDecimals(4)
        self.spn_simplify.setValue(0.0015)

        self.spn_min_area = QtWidgets.QDoubleSpinBox()
        self.spn_min_area.setRange(10.0, 5000.0)
        self.spn_min_area.setSingleStep(25.0)
        self.spn_min_area.setValue(150.0)

        self.spn_contour_size = QtWidgets.QDoubleSpinBox()
        self.spn_contour_size.setRange(1.0, 50.0)
        self.spn_contour_size.setValue(8.0)

        self.spn_extrude_depth = QtWidgets.QDoubleSpinBox()
        self.spn_extrude_depth.setRange(0.1, 20.0)
        self.spn_extrude_depth.setSingleStep(0.1)
        self.spn_extrude_depth.setValue(0.9)

        self.chk_contour_invert = QtWidgets.QCheckBox("Siyah-beyaz maskeyi ters cevir (Invert)")

        form_c.addRow("Esik Degeri (Threshold):", self.spn_threshold)
        form_c.addRow("Kontur Sadelestirme:", self.spn_simplify)
        form_c.addRow("Min. Sekil Alani (px^2):", self.spn_min_area)
        form_c.addRow("Model Boyutu:", self.spn_contour_size)
        form_c.addRow("Kalinlik (Extrude):", self.spn_extrude_depth)
        form_c.addRow("", self.chk_contour_invert)
        self.stack_params.addWidget(page_contour)

        # Sayfa 1: Depth
        page_depth = QtWidgets.QWidget()
        form_d = QtWidgets.QFormLayout(page_depth)
        self.spn_resolution = QtWidgets.QSpinBox()
        self.spn_resolution.setRange(32, 320)
        self.spn_resolution.setSingleStep(16)
        self.spn_resolution.setValue(160)

        self.spn_blur = QtWidgets.QSpinBox()
        self.spn_blur.setRange(0, 15)
        self.spn_blur.setValue(3)

        self.spn_depth_width = QtWidgets.QDoubleSpinBox()
        self.spn_depth_width.setRange(1.0, 50.0)
        self.spn_depth_width.setValue(10.0)

        self.spn_relief_depth = QtWidgets.QDoubleSpinBox()
        self.spn_relief_depth.setRange(0.1, 20.0)
        self.spn_relief_depth.setSingleStep(0.2)
        self.spn_relief_depth.setValue(2.5)

        self.spn_base_thickness = QtWidgets.QDoubleSpinBox()
        self.spn_base_thickness.setRange(0.1, 10.0)
        self.spn_base_thickness.setSingleStep(0.1)
        self.spn_base_thickness.setValue(0.6)

        self.chk_depth_invert = QtWidgets.QCheckBox("Derinligi ters cevir (Invert)")

        form_d.addRow("Izgara Cozunurlugu:", self.spn_resolution)
        form_d.addRow("Derinlik Yumusatma (Blur):", self.spn_blur)
        form_d.addRow("Model Genisligi:", self.spn_depth_width)
        form_d.addRow("Kabartma Derinligi:", self.spn_relief_depth)
        form_d.addRow("Taban Kalinligi:", self.spn_base_thickness)
        form_d.addRow("", self.chk_depth_invert)
        self.stack_params.addWidget(page_depth)

        # Sayfa 2: TripoSR (Mod 3 - Yerel)
        page_triposr = QtWidgets.QWidget()
        form_t = QtWidgets.QFormLayout(page_triposr)
        self.spn_tripo_res = QtWidgets.QSpinBox()
        self.spn_tripo_res.setRange(128, 320)
        self.spn_tripo_res.setSingleStep(32)
        self.spn_tripo_res.setValue(224)
        self.spn_tripo_res.setToolTip(
            "Yuksek deger = daha detayli mesh ama daha uzun sure. Hizli test icin 192."
        )

        self.spn_tripo_scale = QtWidgets.QDoubleSpinBox()
        self.spn_tripo_scale.setRange(0.5, 20.0)
        self.spn_tripo_scale.setSingleStep(0.5)
        self.spn_tripo_scale.setValue(3.0)

        self.chk_tripo_no_rembg = QtWidgets.QCheckBox(
            "Arka plan silmeyi kapat (Gorsel zaten seffafsa)"
        )

        info_lbl = QtWidgets.QLabel(
            "Not: TripoSR yerel CPU'da calisir. Model otomatik dik cevrilir."
        )
        info_lbl.setStyleSheet("color: #aaaaaa; font-size: 11px;")

        form_t.addRow("Mesh Cozunurlugu:", self.spn_tripo_res)
        form_t.addRow("Maya Olcegi (Scale):", self.spn_tripo_scale)
        form_t.addRow("", self.chk_tripo_no_rembg)
        form_t.addRow("", info_lbl)
        self.stack_params.addWidget(page_triposr)

        # Sayfa 3: TripoSR Hard-Surface (Mod 4 - Yerel Filtreli)
        page_hs = QtWidgets.QWidget()
        form_hs = QtWidgets.QFormLayout(page_hs)
        self.spn_hs_res = QtWidgets.QSpinBox()
        self.spn_hs_res.setRange(128, 320)
        self.spn_hs_res.setSingleStep(32)
        self.spn_hs_res.setValue(256)

        self.spn_hs_scale = QtWidgets.QDoubleSpinBox()
        self.spn_hs_scale.setRange(0.5, 20.0)
        self.spn_hs_scale.setSingleStep(0.5)
        self.spn_hs_scale.setValue(3.0)

        self.spn_hs_passes = QtWidgets.QSpinBox()
        self.spn_hs_passes.setRange(1, 5)
        self.spn_hs_passes.setValue(3)

        self.spn_hs_sigma = QtWidgets.QDoubleSpinBox()
        self.spn_hs_sigma.setRange(10.0, 150.0)
        self.spn_hs_sigma.setSingleStep(5.0)
        self.spn_hs_sigma.setValue(80.0)

        self.spn_hs_sharpen = QtWidgets.QDoubleSpinBox()
        self.spn_hs_sharpen.setRange(0.0, 1.5)
        self.spn_hs_sharpen.setSingleStep(0.05)
        self.spn_hs_sharpen.setDecimals(2)
        self.spn_hs_sharpen.setValue(0.35)

        self.spn_hs_threshold = QtWidgets.QDoubleSpinBox()
        self.spn_hs_threshold.setRange(0.0, 100.0)
        self.spn_hs_threshold.setSingleStep(1.0)
        self.spn_hs_threshold.setDecimals(1)
        self.spn_hs_threshold.setValue(30.0)
        self.spn_hs_threshold.setSpecialValueText("0.0 (Varsayilan)")

        self.chk_hs_no_rembg = QtWidgets.QCheckBox(
            "Arka plan silmeyi kapat (Gorsel zaten seffafsa)"
        )

        hs_info_lbl = QtWidgets.QLabel(
            "Not: Bilateral filtre ile pas/leke gurultusu azaltilir; internet istemez."
        )
        hs_info_lbl.setStyleSheet("color: #aaaaaa; font-size: 11px;")

        form_hs.addRow("Mesh Cozunurlugu:", self.spn_hs_res)
        form_hs.addRow("Maya Olcegi (Scale):", self.spn_hs_scale)
        form_hs.addRow("Bilateral Tekrar:", self.spn_hs_passes)
        form_hs.addRow("Renk Yumusatma (Sigma):", self.spn_hs_sigma)
        form_hs.addRow("Kenar Keskinlestirme:", self.spn_hs_sharpen)
        form_hs.addRow("MC Esigi (Threshold):", self.spn_hs_threshold)
        form_hs.addRow("", self.chk_hs_no_rembg)
        form_hs.addRow("", hs_info_lbl)
        self.stack_params.addWidget(page_hs)

        # Sayfa 4: Bulut Coklu-Aci API (Mod 5 - InstantMesh)
        page_cloud = QtWidgets.QWidget()
        form_cl = QtWidgets.QFormLayout(page_cloud)
        self.txt_cloud_space = QtWidgets.QLineEdit("TencentARC/InstantMesh")
        self.txt_cloud_token = QtWidgets.QLineEdit()
        self.txt_cloud_token.setEchoMode(QtWidgets.QLineEdit.EchoMode.Password)
        self.txt_cloud_token.setPlaceholderText("Opsiyonel Hugging Face token (hf_...)")

        self.spn_cloud_steps = QtWidgets.QSpinBox()
        self.spn_cloud_steps.setRange(30, 100)
        self.spn_cloud_steps.setSingleStep(5)
        self.spn_cloud_steps.setValue(75)

        self.spn_cloud_seed = QtWidgets.QSpinBox()
        self.spn_cloud_seed.setRange(0, 999999)
        self.spn_cloud_seed.setValue(42)

        self.spn_cloud_scale = QtWidgets.QDoubleSpinBox()
        self.spn_cloud_scale.setRange(0.5, 20.0)
        self.spn_cloud_scale.setSingleStep(0.5)
        self.spn_cloud_scale.setValue(3.0)

        self.chk_cloud_no_rembg = QtWidgets.QCheckBox(
            "Arka plan silmeyi kapat (Gorsel zaten seffafsa)"
        )
        self.chk_cloud_rotate_x = QtWidgets.QCheckBox(
            "Yatay gelirse dik cevir (Rotate X: -90)"
        )
        self.chk_cloud_rotate_x.setChecked(False)

        cl_info_lbl = QtWidgets.QLabel(
            "Not: Internet gerekir. InstantMesh modelleri normalde dik gelir (X: 0)."
        )
        cl_info_lbl.setStyleSheet("color: #aaaaaa; font-size: 11px;")

        form_cl.addRow("HF Space ID:", self.txt_cloud_space)
        form_cl.addRow("HF Token (opsiyonel):", self.txt_cloud_token)
        form_cl.addRow("Difuzyon Adimi (Steps):", self.spn_cloud_steps)
        form_cl.addRow("Seed:", self.spn_cloud_seed)
        form_cl.addRow("Maya Olcegi (Scale):", self.spn_cloud_scale)
        form_cl.addRow("", self.chk_cloud_no_rembg)
        form_cl.addRow("", self.chk_cloud_rotate_x)
        form_cl.addRow("", cl_info_lbl)
        self.stack_params.addWidget(page_cloud)

        lay_mode.addWidget(self.stack_params)
        main_layout.addWidget(grp_mode)

        # 3) Ortak 3B ve Doku Ayarlari
        grp_common = QtWidgets.QGroupBox("3. Ortak 3B Model Ayarlari")
        form_common = QtWidgets.QFormLayout(grp_common)
        self.chk_texture = QtWidgets.QCheckBox("Orijinal gorseli doku (Lambert) olarak ata")
        self.chk_texture.setChecked(True)
        self.chk_vertex_color = QtWidgets.QCheckBox(
            "Modeli renkli getir (OBJ Vertex Color - Mod 3/4/5)"
        )
        self.chk_vertex_color.setChecked(False)
        self.chk_vertex_color.setToolTip(
            "Kapaliysa model duz gri gelir. Aciksa .obj icindeki RGB vertex renkleri uygulanir."
        )
        self.chk_smooth = QtWidgets.QCheckBox("Yumusatma uygula (polySmooth)")
        self.spn_reduce = QtWidgets.QSpinBox()
        self.spn_reduce.setRange(0, 90)
        self.spn_reduce.setSuffix(" %")
        self.spn_reduce.setSpecialValueText("0 % (Kapali)")
        self.spn_reduce.setMinimumWidth(130)

        form_common.addRow("", self.chk_texture)
        form_common.addRow("", self.chk_vertex_color)
        form_common.addRow("", self.chk_smooth)
        form_common.addRow("Poligon Azaltma:", self.spn_reduce)
        main_layout.addWidget(grp_common)

        # 4) Python ortami
        grp_env = QtWidgets.QGroupBox("Python AI Ortami (venv)")
        env_row = QtWidgets.QHBoxLayout(grp_env)
        self.txt_python_path = QtWidgets.QLineEdit(DEFAULT_VENV_PYTHON)
        self.btn_browse_python = QtWidgets.QPushButton("Sec...")
        env_row.addWidget(self.txt_python_path, 1)
        env_row.addWidget(self.btn_browse_python)
        main_layout.addWidget(grp_env)

        # Eylem butonlari
        btn_row = QtWidgets.QHBoxLayout()
        self.btn_generate = QtWidgets.QPushButton("3B Model Olustur")
        self.btn_generate.setMinimumHeight(36)
        self.btn_generate.setStyleSheet(
            "QPushButton { background-color: #2d7d46; color: white; font-weight: bold; border-radius: 4px; }"
            "QPushButton:hover { background-color: #359153; }"
            "QPushButton:disabled { background-color: #555555; color: #aaaaaa; }"
        )
        self.btn_rebuild = QtWidgets.QPushButton("Hizli Yenile (3B Ayar)")
        self.btn_rebuild.setMinimumHeight(36)
        self.btn_rebuild.setEnabled(False)
        self.btn_rebuild.setToolTip(
            "AI/OpenCV calistirmadan sadece boyut, derinlik, smooth veya poligon azaltmayi yeniden uygular."
        )
        btn_row.addWidget(self.btn_generate, 2)
        btn_row.addWidget(self.btn_rebuild, 1)
        main_layout.addLayout(btn_row)

        self.progress = QtWidgets.QProgressBar()
        self.progress.setTextVisible(False)
        self.progress.setRange(0, 1)
        self.progress.setValue(0)
        main_layout.addWidget(self.progress)

        self.txt_log = QtWidgets.QPlainTextEdit()
        self.txt_log.setReadOnly(True)
        self.txt_log.setMaximumHeight(110)
        self.txt_log.setPlaceholderText("Islem gunlugu burada gorunecek...")
        main_layout.addWidget(self.txt_log)

    def _make_preview_label(self, placeholder):
        lbl = QtWidgets.QLabel(placeholder)
        lbl.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
        lbl.setMinimumSize(180, 120)
        lbl.setMaximumHeight(140)
        lbl.setStyleSheet(
            "background-color: #2b2b2b; border: 1px solid #444444; color: #888888;"
        )
        return lbl

    def _connect_signals(self):
        self.btn_browse_image.clicked.connect(self._on_browse_image)
        self.btn_browse_python.clicked.connect(self._on_browse_python)
        self.cmb_mode.currentIndexChanged.connect(self._update_mode_ui)
        self.btn_generate.clicked.connect(self._on_generate_clicked)
        self.btn_rebuild.clicked.connect(self._on_rebuild_clicked)

    def _current_mode(self):
        mode_map = {
            0: "contour",
            1: "depth",
            2: "triposr",
            3: "triposr_hs",
            4: "cloud",
        }
        return mode_map.get(self.cmb_mode.currentIndex(), "contour")

    def _is_obj_mode(self, mode):
        return mode in ("triposr", "triposr_hs", "cloud")

    def _update_mode_ui(self):
        idx = self.cmb_mode.currentIndex()
        self.stack_params.setCurrentIndex(idx)
        mode = self._current_mode()
        self.chk_texture.setEnabled(not self._is_obj_mode(mode))
        self.chk_vertex_color.setEnabled(self._is_obj_mode(mode))
        has_data = (
            (not self._is_obj_mode(mode) and self._last_json_path is not None)
            or (self._is_obj_mode(mode) and self._last_obj_path is not None)
        )
        same_mode = has_data and self._last_mode == mode
        self.btn_rebuild.setEnabled(same_mode and self._worker is None)

    def _set_busy(self, busy):
        self.btn_generate.setEnabled(not busy)
        self.btn_browse_image.setEnabled(not busy)
        self.cmb_mode.setEnabled(not busy)
        if busy:
            self.btn_rebuild.setEnabled(False)
            self.progress.setRange(0, 0)
        else:
            self.progress.setRange(0, 1)
            self.progress.setValue(0)
            self._update_mode_ui()

    def _append_log(self, text):
        self.txt_log.appendPlainText(text)
        sb = self.txt_log.verticalScrollBar()
        sb.setValue(sb.maximum())

    def _show_pixmap(self, label, image_path):
        if not image_path or not os.path.isfile(image_path):
            return
        pix = QtGui.QPixmap(image_path)
        if pix.isNull():
            return
        scaled = pix.scaled(
            label.width() - 6,
            label.height() - 6,
            QtCore.Qt.AspectRatioMode.KeepAspectRatio,
            QtCore.Qt.TransformationMode.SmoothTransformation,
        )
        label.setPixmap(scaled)

    def _on_browse_image(self):
        start_dir = os.path.join(PROJECT_ROOT, "test_gorselleri")
        if not os.path.isdir(start_dir):
            start_dir = PROJECT_ROOT
        path, _ = QtWidgets.QFileDialog.getOpenFileName(
            self,
            "2B Gorsel Sec",
            start_dir,
            "Gorseller (*.png *.jpg *.jpeg *.webp *.bmp)",
        )
        if not path:
            return
        self.txt_image_path.setText(path)
        self._show_pixmap(self.lbl_preview_in, path)
        stem = os.path.splitext(os.path.basename(path))[0]
        self.txt_model_name.setText(_sanitize_maya_name(f"{stem}_3D"))
        self.lbl_preview_out.clear()
        self.lbl_preview_out.setText("Kontur / Derinlik / Temiz Onizleme")
        self._last_json_path = None
        self._last_obj_path = None
        self._last_mode = None
        self._last_model_name = None
        self._update_mode_ui()

    def _on_browse_python(self):
        path, _ = QtWidgets.QFileDialog.getOpenFileName(
            self, "Sanal Ortam Python Sec", os.path.expanduser("~")
        )
        if path:
            self.txt_python_path.setText(path)

    def _validate_inputs(self):
        image_path = self.txt_image_path.text().strip()
        python_path = self.txt_python_path.text().strip()
        if not image_path or not os.path.isfile(image_path):
            QtWidgets.QMessageBox.warning(
                self, "Eksik Gorsel", "Lutfen gecerli bir 2B gorsel dosyasi secin."
            )
            return None
        if not python_path or not os.path.isfile(python_path):
            QtWidgets.QMessageBox.warning(
                self,
                "Python Bulunamadi",
                f"Sanal ortam Python dosyasi bulunamadi:\n{python_path}",
            )
            return None
        mode = self._current_mode()
        if mode in ("triposr", "triposr_hs"):
            script = TRIPOSR_SCRIPT
        elif mode == "cloud":
            script = CLOUD_SCRIPT
            if not self.txt_cloud_space.text().strip():
                QtWidgets.QMessageBox.warning(
                    self, "Eksik Space ID", "Lutfen bir Hugging Face Space ID girin."
                )
                return None
        else:
            script = ENGINE_SCRIPT

        if not os.path.isfile(script):
            QtWidgets.QMessageBox.critical(
                self,
                "Motor Eksik",
                f"Gerekli motor betigi bulunamadi:\n{script}",
            )
            return None
        return image_path, python_path

    def _on_generate_clicked(self):
        validated = self._validate_inputs()
        if not validated:
            return
        image_path, python_path = validated

        mode = self._current_mode()
        model_name = _sanitize_maya_name(self.txt_model_name.text())
        self.txt_model_name.setText(model_name)

        output_dir = os.path.join(DEFAULT_OUTPUT_ROOT, f"{model_name}_{mode}")
        os.makedirs(output_dir, exist_ok=True)

        env = os.environ.copy()
        for key in (
    "PYTHONHOME", "PYTHONPATH", "LD_LIBRARY_PATH", "DYLD_LIBRARY_PATH",
    "SSL_CERT_FILE", "SSL_CERT_DIR", "REQUESTS_CA_BUNDLE", "CURL_CA_BUNDLE",
):
            env.pop(key, None)
        env["PYTHONUNBUFFERED"] = "1"
        env["PYTHONIOENCODING"] = "utf-8"
        env["PYTHONUNBUFFERED"] = "1"
        env["PYTHONIOENCODING"] = "utf-8"

        if mode == "triposr":
            cmd = [
                python_path,
                TRIPOSR_SCRIPT,
                "--input",
                image_path,
                "--output-dir",
                output_dir,
                "--name",
                model_name,
                "--resolution",
                str(self.spn_tripo_res.value()),
            ]
            if self.chk_tripo_no_rembg.isChecked():
                cmd.append("--no-remove-bg")
            output_key = "OUTPUT_OBJ:"
        elif mode == "triposr_hs":
            cmd = [
                python_path,
                TRIPOSR_SCRIPT,
                "--input",
                image_path,
                "--output-dir",
                output_dir,
                "--name",
                model_name,
                "--resolution",
                str(self.spn_hs_res.value()),
                "--hard-surface",
                "--filter-passes",
                str(self.spn_hs_passes.value()),
                "--sigma-color",
                f"{self.spn_hs_sigma.value():.1f}",
                "--edge-sharpen",
                f"{self.spn_hs_sharpen.value():.2f}",
            ]
            if self.spn_hs_threshold.value() > 0.0:
                cmd.extend(["--mc-threshold", f"{self.spn_hs_threshold.value():.1f}"])
            if self.chk_hs_no_rembg.isChecked():
                cmd.append("--no-remove-bg")
            output_key = "OUTPUT_OBJ:"
        elif mode == "cloud":
            space_id = self.txt_cloud_space.text().strip()
            cmd = [
                python_path,
                CLOUD_SCRIPT,
                "--input",
                image_path,
                "--output-dir",
                output_dir,
                "--name",
                model_name,
                "--space",
                space_id,
                "--steps",
                str(self.spn_cloud_steps.value()),
                "--seed",
                str(self.spn_cloud_seed.value()),
            ]
            if self.chk_cloud_no_rembg.isChecked():
                cmd.append("--no-remove-bg")
            token = self.txt_cloud_token.text().strip()
            if token:
                env["HF_TOKEN"] = token
            output_key = "OUTPUT_OBJ:"
        else:
            cmd = [
                python_path,
                ENGINE_SCRIPT,
                "--mode",
                mode,
                "--input",
                image_path,
                "--output-dir",
                output_dir,
            ]
            if mode == "contour":
                cmd.extend(
                    [
                        "--threshold",
                        str(self.spn_threshold.value()),
                        "--simplify",
                        f"{self.spn_simplify.value():.4f}",
                        "--min-area",
                        str(self.spn_min_area.value()),
                    ]
                )
                if self.chk_contour_invert.isChecked():
                    cmd.append("--invert")
            else:
                cmd.extend(
                    [
                        "--resolution",
                        str(self.spn_resolution.value()),
                        "--blur",
                        str(self.spn_blur.value()),
                    ]
                )
                if self.chk_depth_invert.isChecked():
                    cmd.append("--invert")
                if _has_cached_depth_model():
                    env["HF_HUB_OFFLINE"] = "1"
                    env["TRANSFORMERS_OFFLINE"] = "1"
            output_key = "OUTPUT_JSON:"

        self.txt_log.clear()
        self._append_log(f"[UI] Baslatiliyor: mode={mode}, model={model_name}")
        if mode == "depth" and "HF_HUB_OFFLINE" in env:
            self._append_log("[UI] Yerel AI model onbellegi bulundu (cevrimdisi hizli mod).")
        elif mode == "triposr":
            self._append_log("[UI] TripoSR calisiyor, lutfen bekleyin...")
        elif mode == "triposr_hs":
            self._append_log("[UI] Mod 4 (Bilateral filtreli TripoSR) calisiyor...")
        elif mode == "cloud":
            self._append_log("[UI] Mod 5 (Bulut API) calisiyor, kuyruk suresi degisebilir...")

        self._last_mode = mode
        self._last_model_name = model_name
        self._last_output_dir = output_dir
        self._set_busy(True)

        self._worker = EngineWorker(cmd, env, output_key=output_key, parent=self)
        self._worker.log_received.connect(self._append_log)
        self._worker.succeeded.connect(self._on_engine_succeeded)
        self._worker.failed.connect(self._on_engine_failed)
        self._worker.start()

    def _on_engine_succeeded(self, output_path):
        self._worker = None
        if self._is_obj_mode(self._last_mode):
            self._last_obj_path = output_path
        else:
            self._last_json_path = output_path
        self._set_busy(False)

        if self._last_output_dir:
            if self._last_mode == "contour":
                preview_name = "preview_contour.png"
            elif self._last_mode == "depth":
                preview_name = "depth_map.png"
            else:
                preview_stem = self._last_model_name or _sanitize_maya_name(
                    self.txt_model_name.text()
                )
                preview_name = f"{preview_stem}_input_clean.png"
            preview_path = os.path.join(self._last_output_dir, preview_name)
            self._show_pixmap(self.lbl_preview_out, preview_path)

        if self._is_obj_mode(self._last_mode):
            self._import_obj_to_maya(output_path, self._last_mode)
        else:
            self._build_maya_model(output_path, self._last_mode)

    def _on_engine_failed(self, error_msg):
        self._worker = None
        self._set_busy(False)
        self._append_log(f"[HATA] {error_msg}")
        QtWidgets.QMessageBox.critical(self, "Isleme Hatasi", error_msg)

    def _on_rebuild_clicked(self):
        mode = self._current_mode()
        if self._is_obj_mode(mode):
            if not self._last_obj_path or not os.path.isfile(self._last_obj_path):
                QtWidgets.QMessageBox.warning(
                    self, "Veri Yok", "Once '3B Model Olustur' ile bir gorsel isleyin."
                )
                return
            self._import_obj_to_maya(self._last_obj_path, mode)
        else:
            if not self._last_json_path or not os.path.isfile(self._last_json_path):
                QtWidgets.QMessageBox.warning(
                    self, "Veri Yok", "Once '3B Model Olustur' ile bir gorsel isleyin."
                )
                return
            self._build_maya_model(self._last_json_path, self._last_mode)

    def _import_obj_to_maya(self, obj_path, mode):
        model_name = _sanitize_maya_name(self.txt_model_name.text())
        if mode == "triposr":
            scale_val = self.spn_tripo_scale.value()
            rotate_x_neg90 = True
        elif mode == "triposr_hs":
            scale_val = self.spn_hs_scale.value()
            rotate_x_neg90 = True
        else:
            scale_val = self.spn_cloud_scale.value()
            rotate_x_neg90 = self.chk_cloud_rotate_x.isChecked()

        apply_vertex_color = self.chk_vertex_color.isChecked()
        smooth = self.chk_smooth.isChecked()
        reduce_pct = self.spn_reduce.value()

        try:
            self._append_log(f"[MAYA] .obj sahneye aktariliyor ({mode}): {model_name}...")
            imported_nodes = cmds.file(
                obj_path,
                i=True,
                type="OBJ",
                ignoreVersion=True,
                returnNewNodes=True,
                options="mo=1",
            )
            top_transforms = [
                n
                for n in imported_nodes
                if cmds.objExists(n)
                and cmds.nodeType(n) == "transform"
                and not cmds.listRelatives(n, parent=True)
            ]
            if not top_transforms:
                raise RuntimeError("OBJ dosyasindan gecerli bir mesh bulunamadi.")

            if len(top_transforms) == 1:
                node = top_transforms[0]
                target_name = f"{model_name}_#" if cmds.objExists(model_name) else model_name
                node = cmds.rename(node, target_name)
            else:
                target_name = f"{model_name}_#" if cmds.objExists(model_name) else model_name
                node = cmds.group(top_transforms, name=target_name)

            # Kullanici kutucugu isaretlediyse OBJ vertex renklerini uygula (smooth/reduce oncesi)
            if apply_vertex_color:
                try:
                    import maya.api.OpenMaya as om2

                    mesh_shapes = (
                        cmds.listRelatives(
                            node, allDescendents=True, type="mesh", fullPath=True
                        )
                        or []
                    )
                    mesh_shapes = [
                        s
                        for s in mesh_shapes
                        if not cmds.getAttr(f"{s}.intermediateObject")
                    ]
                    if len(mesh_shapes) == 1:
                        colors = om2.MColorArray()
                        with open(obj_path, "r", encoding="utf-8") as f:
                            for line in f:
                                if line.startswith("v "):
                                    parts = line.split()
                                    if len(parts) >= 7:
                                        colors.append(
                                            om2.MColor(
                                                (
                                                    float(parts[4]),
                                                    float(parts[5]),
                                                    float(parts[6]),
                                                    1.0,
                                                )
                                            )
                                        )
                        if not colors:
                            self._append_log(
                                "[MAYA][Uyari] OBJ dosyasinda vertex renk verisi bulunamadi."
                            )
                        else:
                            shape = mesh_shapes[0]
                            sel = om2.MSelectionList()
                            sel.add(shape)
                            fn = om2.MFnMesh(sel.getDagPath(0))
                            if len(colors) == fn.numVertices:
                                existing_sets = (
                                    cmds.polyColorSet(
                                        shape, query=True, allColorSets=True
                                    )
                                    or []
                                )
                                if "colorSet1" not in existing_sets:
                                    cmds.polyColorSet(
                                        shape,
                                        create=True,
                                        colorSet="colorSet1",
                                        representation="RGBA",
                                    )
                                cmds.polyColorSet(
                                    shape, currentColorSet=True, colorSet="colorSet1"
                                )
                                fn.setVertexColors(
                                    colors, om2.MIntArray(range(len(colors)))
                                )
                                cmds.setAttr(f"{shape}.displayColors", 1)
                                try:
                                    cmds.polyOptions(
                                        shape, colorMaterialChannel="diffuse"
                                    )
                                except Exception:
                                    pass
                                self._append_log(
                                    f"[MAYA] Vertex renkleri uygulandi ({len(colors)} vertex)."
                                )
                            else:
                                self._append_log(
                                    f"[MAYA][Uyari] Vertex sayisi uyusmadi (OBJ={len(colors)}, Maya={fn.numVertices})."
                                )
                except Exception as color_exc:
                    self._append_log(
                        f"[MAYA][Uyari] Vertex renkleri atlandi: {color_exc}"
                    )
            else:
                self._append_log(
                    "[MAYA] Vertex renkleri kapali; model duz gri olarak aktarildi."
                )

            if rotate_x_neg90:
                cmds.setAttr(f"{node}.rotateX", -90.0)
            cmds.xform(node, centerPivots=True)
            cmds.setAttr(f"{node}.scaleX", scale_val)
            cmds.setAttr(f"{node}.scaleY", scale_val)
            cmds.setAttr(f"{node}.scaleZ", scale_val)

            # Zemine oturt (alt sinir Y=0)
            bbox = cmds.exactWorldBoundingBox(node)
            min_y = bbox[1]
            cur_ty = cmds.getAttr(f"{node}.translateY")
            cmds.setAttr(f"{node}.translateY", cur_ty - min_y)

            if smooth:
                cmds.polySmooth(node, divisions=1, constructionHistory=False)
            if reduce_pct > 0:
                cmds.polyReduce(
                    node,
                    percentage=reduce_pct,
                    constructionHistory=False,
                )

            cmds.select(node, replace=True)
            cmds.viewFit(node)
            v_cnt = cmds.polyEvaluate(node, vertex=True)
            f_cnt = cmds.polyEvaluate(node, face=True)
            self._append_log(
                f"[TAMAM] '{node}' sahneye eklendi ({v_cnt} vertex, {f_cnt} face)."
            )
        except Exception as exc:
            self._append_log(f"[MAYA HATA] {exc}")
            QtWidgets.QMessageBox.critical(self, "Maya OBJ Aktarim Hatasi", str(exc))

    def _build_maya_model(self, json_path, mode):
        model_name = _sanitize_maya_name(self.txt_model_name.text())
        self.txt_model_name.setText(model_name)
        apply_tex = self.chk_texture.isChecked()
        smooth = self.chk_smooth.isChecked()
        reduce_pct = self.spn_reduce.value()

        try:
            self._append_log(f"[MAYA] 3B geometri olusturuluyor: {model_name}...")
            if mode == "contour":
                created = mesh_builder.build_contour_mesh(
                    json_path,
                    size=self.spn_contour_size.value(),
                    extrude_depth=self.spn_extrude_depth.value(),
                    apply_texture=apply_tex,
                    smooth=smooth,
                    reduce_pct=reduce_pct,
                    name=model_name,
                )
            else:
                created = mesh_builder.build_depth_mesh(
                    json_path,
                    width=self.spn_depth_width.value(),
                    relief_depth=self.spn_relief_depth.value(),
                    base_thickness=self.spn_base_thickness.value(),
                    apply_texture=apply_tex,
                    smooth=smooth,
                    reduce_pct=reduce_pct,
                    name=model_name,
                )
            cmds.select(created, replace=True)
            cmds.viewFit(created)
            _enable_viewport_textures()
            v_cnt = cmds.polyEvaluate(created, vertex=True)
            f_cnt = cmds.polyEvaluate(created, face=True)
            self._append_log(
                f"[TAMAM] '{created}' sahneye eklendi ({v_cnt} vertex, {f_cnt} face)."
            )
        except Exception as exc:
            self._append_log(f"[MAYA HATA] {exc}")
            QtWidgets.QMessageBox.critical(self, "Maya Geometri Hatasi", str(exc))

    def closeEvent(self, event):
        if self._worker and self._worker.isRunning():
            self._worker.stop()
            self._worker.wait(2000)
        super().closeEvent(event)


def show_ui():
    """Eklenti penceresini Maya icinde tek ornek olarak acar."""
    global _window_instance
    if _window_instance is not None:
        try:
            _window_instance.close()
            _window_instance.deleteLater()
        except Exception:
            pass
        _window_instance = None

    parent = _get_maya_main_window()
    _window_instance = ImageTo3DWindow(parent=parent)
    _window_instance.show()
    _window_instance.raise_()
    _window_instance.activateWindow()
    return _window_instance


if __name__ == "__main__":
    show_ui()