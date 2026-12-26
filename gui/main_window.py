"""Ventana principal del Inspector de Vainilla."""
import math
from pathlib import Path

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QIcon, QImage, QPainter, QPixmap, QPolygonF
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QComboBox, QFileDialog, QFrame, QGridLayout, QHBoxLayout, QHeaderView,
                               QLabel, QLineEdit, QListWidget, QListWidgetItem, QMainWindow, QMessageBox,
                               QProgressBar, QPushButton, QScrollArea, QStackedWidget, QTableWidget,
                               QTableWidgetItem, QTabWidget, QVBoxLayout, QWidget)

from vanilla.batch import analyze_pod
from vanilla.naming import VISTA
from vanilla.steps import stage_images

from .camera_dialog import CameraDialog
from .dialogs import (AddMissingDialog, DeleteDialog, DuplicateDialog, ExportDialog, IncompleteDialog,
                      ProcessNowDialog, ThemeDialog, fmt_cut)
from .session import Session, scan_folder
from .style import GRADE_BG, GRADE_FG, T, get_preference, on_theme_change, set_preference
from .widgets import BarsWidget, CheckHeader, ImageLabel, Task


def _frame(name="panel"):
    f = QFrame()
    f.setObjectName(name)
    return f


def _sep():
    s = QFrame()
    s.setObjectName("sep")
    return s


def _muted(text=""):
    lab = QLabel(text)
    lab.setObjectName("muted")
    return lab


class StepsView(QScrollArea):
    """Etapas del análisis: para cada vista, mosaico de imágenes con texto propio y columnas adaptables
    (según la forma de la foto y el espacio disponible)."""
    GAP = 10

    def __init__(self):
        super().__init__()
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.NoFrame)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOn)       # ancho estable: evita reconstrucciones en bucle
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.holder = QWidget()
        self.vbox = QVBoxLayout(self.holder)
        self.vbox.setContentsMargins(14, 12, 14, 12)
        self.vbox.setSpacing(14)
        self.setWidget(self.holder)
        self._faces = None
        self._text = ""
        self._last_w = 0

    def _clear(self):
        while self.vbox.count():
            it = self.vbox.takeAt(0)
            w = it.widget()
            if w is not None:
                w.setParent(None)
                w.deleteLater()
            elif it.layout():
                self._drop(it.layout())

    def _drop(self, lay):
        while lay.count():
            it = lay.takeAt(0)
            w = it.widget()
            if w is not None:
                w.setParent(None)
                w.deleteLater()
            elif it.layout():
                self._drop(it.layout())

    def show_text(self, text):
        self._faces = None
        self._clear()
        lab = QLabel(text)
        lab.setObjectName("muted")
        lab.setAlignment(Qt.AlignCenter)
        lab.setWordWrap(True)
        self.vbox.addWidget(lab)
        self.vbox.addStretch(1)

    def show_faces(self, faces):
        """faces: [(rótulo, [(título, QPixmap), ...])]."""
        self._faces = faces
        self._rebuild()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if self._faces is not None and abs(self.viewport().width() - self._last_w) > 4:
            self._rebuild()

    @staticmethod
    def pick_cols(n, aspect, avail_w, view_h, gap, title_h=52):
        """Menor número de columnas con el que una vista completa cabe en la altura visible
        (tiles lo más grandes posible); si ninguna cabe, 5 columnas."""
        for cols in (1, 2, 3, 5):
            cols = min(cols, n)
            tw = (avail_w - (cols - 1) * gap) / cols
            rows = -(-n // cols)
            if rows * (tw / aspect + title_h + gap) <= view_h * 1.25:
                return cols
        return min(5, n)

    def _rebuild(self):
        self._clear()
        self._last_w = self.viewport().width()
        avail = max(self._last_w - 30, 240)
        dpr = self.devicePixelRatioF()
        view_h = self.viewport().height() - 60
        # mismo número de columnas en todas las vistas (el que necesite la más exigente)
        cols = max(self.pick_cols(len(t), t[0][1].width() / max(t[0][1].height(), 1), avail, view_h, self.GAP)
                   for _, t in self._faces)
        tw = int((avail - (cols - 1) * self.GAP) / cols)
        fm = self.fontMetrics()
        for label, tiles in self._faces:
            self.vbox.addWidget(QLabel(f"<b>{label}</b>"))
            grid = QGridLayout()
            grid.setSpacing(self.GAP)
            grid.setAlignment(Qt.AlignTop | Qt.AlignLeft)
            title_h = max(fm.boundingRect(0, 0, tw, 1000, Qt.TextWordWrap, f"{k + 1}. {t}").height()
                          for k, (t, _) in enumerate(tiles)) + 6
            for k, (title, pix) in enumerate(tiles):
                pm = pix.scaledToWidth(int(tw * dpr), Qt.SmoothTransformation)
                pm.setDevicePixelRatio(dpr)
                ih = int(round(pm.height() / dpr))
                cell = QWidget()
                cell.setFixedSize(tw, title_h + ih)
                t = QLabel(f"{k + 1}. {title}", cell)
                t.setWordWrap(True)
                t.setAlignment(Qt.AlignLeft | Qt.AlignBottom)
                t.setGeometry(0, 0, tw, title_h)
                img = QLabel(cell)
                img.setPixmap(pm)
                img.setGeometry(0, title_h, tw, ih)
                grid.addWidget(cell, k // cols, k % cols)
            self.vbox.addLayout(grid)
        self.vbox.addStretch(1)


def _num(v):
    try:
        v = float(v)
    except (TypeError, ValueError):
        return None
    return None if v != v else v


def _fmt_geo(key, v, cm=False, approx=False) -> str:
    """Valor geométrico para mostrar: giro con signo y grados, curvatura en grados, ℓ y w en cm (si hay
    escala; si no, en píxeles)."""
    v = _num(v)
    if v is None:
        return "—"
    if key.startswith("giro"):
        return f"{v:+.0f}°"
    if key == "curvatura":
        return f"{v:.0f}°"
    return (f"{'≈ ' if approx else ''}{v:.1f} cm" if approx else f"{v:.2f} cm") if cm else f"{v:.0f} px"


class MainWindow(QMainWindow):
    def __init__(self, session: Session = None):
        super().__init__()
        self.session = session or Session()
        self.sel = None
        self.filtro = "Todos"
        self.query = ""
        self.gej = "C"
        self.stats_view = "ej"        # "ej" = Ejemplos, "dist" = Distribución
        self.lote_sel = None          # None = todos los lotes
        self.marked = set()
        self.exported = False
        self.busy = False
        self._loading = False
        self._tasks = []
        self.steps_cache = {}
        self.last_dir = str(Path.home())
        self.setWindowTitle("Inspector de Vainilla")
        self.resize(1280, 800)
        self._build()
        self.retheme()
        on_theme_change(self.retheme)

    # ================================================================== construcción
    def _build(self):
        central = QWidget()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        root.addWidget(self._build_toolbar())
        body = QHBoxLayout()
        body.setContentsMargins(16, 12, 16, 12)
        body.setSpacing(12)
        self.left = self._build_left()
        self.right = self._build_right()
        body.addWidget(self.left)
        body.addWidget(self.right, 1)
        self.body = QWidget()
        self.body.setLayout(body)
        root.addWidget(self.body, 1)
        root.addWidget(self._build_status())

    def _build_toolbar(self):
        bar = _frame("toolbar")
        lay = QHBoxLayout(bar)
        lay.setContentsMargins(16, 10, 16, 10)
        lay.setSpacing(12)
        self.btn_exam = QPushButton("Examinar…")
        self.btn_exam.clicked.connect(self.on_examinar)
        self.btn_cam = QPushButton("Apertura de cámara")
        self.btn_cam.clicked.connect(self.on_camera)
        self.lbl_summary = _muted()
        lay.addWidget(self.btn_exam)
        lay.addWidget(self.btn_cam)
        lay.addWidget(self.lbl_summary)
        lay.addStretch(1)
        self.ed_a, self.ed_b = QLineEdit(), QLineEdit()
        for ed in (self.ed_a, self.ed_b):
            ed.setFixedWidth(64)
            ed.setAlignment(Qt.AlignRight)
            ed.editingFinished.connect(self.on_cuts)
        lay.addWidget(_muted("Corte A (≤ %)"))
        lay.addWidget(self.ed_a)
        lay.addWidget(_muted("Corte B (≤ %)"))
        lay.addWidget(self.ed_b)
        self.btn_proc = QPushButton("Procesar")
        self.btn_proc.setObjectName("primary")
        self.btn_proc.clicked.connect(self.start_processing)
        lay.addWidget(self.btn_proc)
        return bar

    def _filter_buttons(self, labels, current, slot):
        btns = {}
        for lab in labels:
            b = QPushButton(lab)
            b.setObjectName("filter")
            b.setCheckable(True)
            b.setChecked(lab == current)
            b.clicked.connect(lambda _=False, l=lab: slot(l))
            btns[lab] = b
        return btns

    def _build_left(self):
        panel = _frame()
        panel.setFixedWidth(540)
        lay = QVBoxLayout(panel)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        head = QHBoxLayout()
        head.setContentsMargins(12, 10, 12, 10)
        t = QLabel("<b>Vainas (ordenadas por % combinado)</b>")
        head.addWidget(t, 1)
        head.addWidget(_muted("Grado"))
        self.filter_btns = self._filter_buttons(["Todos", "A", "B", "C"], self.filtro, self.set_filter)
        for b in self.filter_btns.values():
            head.addWidget(b)
        lay.addLayout(head)
        lay.addWidget(_sep())

        srch = QHBoxLayout()
        srch.setContentsMargins(12, 8, 12, 8)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Buscar")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self.on_search)
        srch.addWidget(self.search)
        lay.addLayout(srch)
        lay.addWidget(_sep())

        mark = QHBoxLayout()
        mark.setContentsMargins(12, 6, 12, 6)
        self.lbl_marked = _muted("0 marcadas")
        self.lbl_legend = QLabel()
        self.lbl_legend.setObjectName("muted")
        self.btn_clearmark = QPushButton("Quitar marca")
        self.btn_clearmark.setObjectName("link")
        self.btn_clearmark.clicked.connect(self.on_clear_highlight)
        self.btn_delete = QPushButton("Eliminar marcadas (0)")
        self.btn_delete.setObjectName("danger")
        self.btn_delete.clicked.connect(self.on_delete)
        for w in (self.lbl_marked, self.lbl_legend, self.btn_clearmark):
            mark.addWidget(w)
        mark.addStretch(1)
        mark.addWidget(self.btn_delete)
        lay.addLayout(mark)
        lay.addWidget(_sep())

        self.table = QTableWidget(0, 7)
        self.header = CheckHeader(self.table)
        self.table.setHorizontalHeader(self.header)
        self.table.setHorizontalHeaderLabels(["", "Código", "Lote", "% Front.", "% Post.", "% Comb.", "Grado"])
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setShowGrid(False)
        self.table.setFocusPolicy(Qt.NoFocus)
        hh = self.header
        hh.setSectionResizeMode(QHeaderView.Stretch)
        hh.setSectionResizeMode(0, QHeaderView.Fixed)
        self.table.setColumnWidth(0, 34)
        hh.setSectionResizeMode(2, QHeaderView.Fixed)
        self.table.setColumnWidth(2, 54)
        hh.setSectionResizeMode(6, QHeaderView.Fixed)
        self.table.setColumnWidth(6, 56)
        self.filter_btns["Todos"].setMinimumWidth(60)
        self.table.verticalHeader().setDefaultSectionSize(30)
        self.table.itemSelectionChanged.connect(self.on_table_select)
        self.table.itemChanged.connect(self.on_item_changed)
        self.header.toggled.connect(self.on_mark_all)
        lay.addWidget(self.table, 1)
        lay.addWidget(_sep())

        ex = QVBoxLayout()
        ex.setContentsMargins(12, 8, 12, 10)
        ex.setSpacing(6)
        exh = QHBoxLayout()
        self.view_btns = self._filter_buttons(["Ejemplos", "Distribución"], "Ejemplos", self.set_stats_view)
        for b in self.view_btns.values():
            b.setMinimumWidth(80)
            exh.addWidget(b)
        exh.addStretch(1)
        self.ctl_ej = QWidget()
        cl = QHBoxLayout(self.ctl_ej)
        cl.setContentsMargins(0, 0, 0, 0)
        cl.addWidget(_muted("Grado"))
        self.ex_btns = self._filter_buttons(["A", "B", "C"], self.gej, self.set_example_grade)
        for b in self.ex_btns.values():
            cl.addWidget(b)
        self.ctl_dist = QWidget()
        dl = QHBoxLayout(self.ctl_dist)
        dl.setContentsMargins(0, 0, 0, 0)
        dl.addWidget(_muted("Lote"))
        self.combo_lote = QComboBox()
        self.combo_lote.setMinimumWidth(130)
        self.combo_lote.currentIndexChanged.connect(self.on_lote_changed)
        dl.addWidget(self.combo_lote)
        exh.addWidget(self.ctl_ej)
        exh.addWidget(self.ctl_dist)
        ex.addLayout(exh)
        self.stats_stack = QStackedWidget()
        self.ex_list = QListWidget()
        self.ex_list.itemSelectionChanged.connect(self.on_example_select)
        self.stats_stack.addWidget(self.ex_list)
        dist = QWidget()
        dv = QVBoxLayout(dist)
        dv.setContentsMargins(0, 0, 0, 0)
        dv.setSpacing(2)
        self.lbl_dist = QLabel()
        self.bars = BarsWidget()
        dv.addWidget(self.lbl_dist)
        dv.addWidget(self.bars, 1)
        self.stats_stack.addWidget(dist)
        self.stats_stack.setFixedHeight(190)
        ex.addWidget(self.stats_stack)
        lay.addLayout(ex)
        return panel

    def _kv(self, title, big=True):
        box = QVBoxLayout()
        box.setSpacing(0)
        box.addWidget(_muted(title))
        val = QLabel("")
        f = val.font()
        f.setBold(True)
        f.setPointSize(f.pointSize() + (6 if big else 0))
        val.setFont(f)
        box.addWidget(val)
        return box, val

    def _build_right(self):
        panel = _frame()
        lay = QVBoxLayout(panel)
        lay.setContentsMargins(0, 0, 0, 0)
        self.tabs = QTabWidget()
        lay.addWidget(self.tabs)

        # ---- Toma combinada
        self.stack_toma = QStackedWidget()
        self.empty_toma = QLabel("")
        self.empty_toma.setAlignment(Qt.AlignCenter)
        self.empty_toma.setWordWrap(True)
        self.empty_toma.setObjectName("muted")
        self.stack_toma.addWidget(self.empty_toma)
        viewer = QWidget()
        vl = QVBoxLayout(viewer)
        vl.setContentsMargins(16, 12, 16, 12)
        head = QHBoxLayout()
        head.setSpacing(24)
        b, self.v_code = self._kv("Código")
        head.addLayout(b)
        self.v_grade = QLabel("")
        head.addWidget(self.v_grade)
        b, self.v_pc = self._kv("% daño combinado")
        head.addLayout(b)
        b, self.v_def = self._kv("Defectos totales")
        head.addLayout(b)
        head.addStretch(1)
        self.v_note = _muted()
        self.v_note.setWordWrap(True)
        self.v_note.setMaximumWidth(260)
        head.addWidget(self.v_note)
        vl.addLayout(head)
        vl.addWidget(_sep())
        row = QHBoxLayout()
        self.img_f, self.img_p = ImageLabel(), ImageLabel()
        self.cap_f, self.cap_p = QLabel(), QLabel()
        for col, cap, img in ((0, self.cap_f, self.img_f), (1, self.cap_p, self.img_p)):
            cap.setAlignment(Qt.AlignCenter)
            box = QVBoxLayout()
            box.setSpacing(4)
            box.addWidget(cap)
            box.addWidget(img, 1)
            row.addLayout(box, 3)
        side = QVBoxLayout()
        side.setSpacing(12)
        det = _frame()
        grid = QGridLayout(det)
        grid.addWidget(QLabel("<b>Detalle por cara</b>"), 0, 0, 1, 3)
        grid.addWidget(_muted(""), 1, 0)
        grid.addWidget(_muted("%"), 1, 1)
        grid.addWidget(_muted("Def."), 1, 2)
        self.det = {}
        for r, (key, name) in enumerate([("F", "Frontal"), ("P", "Posterior"), ("C", "<b>Combinado</b>")], start=2):
            grid.addWidget(QLabel(name), r, 0)
            a, c = QLabel(), QLabel()
            grid.addWidget(a, r, 1)
            grid.addWidget(c, r, 2)
            self.det[key] = (a, c)
        side.addWidget(det)
        leg = _frame()
        ll = QVBoxLayout(leg)
        ll.addWidget(QLabel("<b>Leyenda</b>"))
        ll.addWidget(QLabel('<span style="color:#E03030">■</span> Defecto detectado'))
        ll.addWidget(QLabel('<span style="color:#3B82F6">■</span> Excluido (cinta / tallo)'))
        side.addWidget(leg)
        side.addStretch(1)
        side_w = QWidget()
        side_w.setLayout(side)
        side_w.setFixedWidth(220)
        row.addWidget(side_w)
        vl.addLayout(row, 1)
        self.stack_toma.addWidget(viewer)
        self.tabs.addTab(self.stack_toma, "Toma combinada")

        # ---- Etapas (5)
        self.steps_view = StepsView()
        self.tabs.addTab(self.steps_view, "Etapas (5)")

        # ---- Geometría
        self.stack_geo = QStackedWidget()
        self.empty_geo = QLabel("")
        self.empty_geo.setAlignment(Qt.AlignCenter)
        self.empty_geo.setObjectName("muted")
        self.empty_geo.setWordWrap(True)
        self.stack_geo.addWidget(self.empty_geo)
        self.stack_geo.addWidget(self._build_geometry())
        self.tabs.addTab(self.stack_geo, "Geometría")
        self.tabs.currentChanged.connect(lambda _i: self._show_selected())
        return panel

    # (clave, nombre en la tabla, tiene diferencia entre caras)
    GEO_ROWS = [("longitud_px", "ℓ  Longitud (punta a punta)", True),
                ("ancho_1_px", "w₁  Ancho", False), ("ancho_2_px", "w₂  Ancho", False),
                ("ancho_3_px", "w₃  Ancho", False), ("ancho_medio_px", "w  Ancho (promedio)", True),
                ("giro_0", "c₀  Giro, punta inicial", False), ("giro_1", "c₁  Giro", False),
                ("giro_2", "c₂  Giro", False), ("giro_3", "c₃  Giro", False),
                ("giro_4", "c₄  Giro, punta final", False), ("curvatura", "c  Curvatura (global)", True)]
    GEO_DIF = {"longitud_px": "dif_longitud_pct", "ancho_medio_px": "dif_ancho_pct",
               "curvatura": "dif_curvatura_deg"}
    GEO_BOLD = ("longitud_px", "ancho_medio_px", "curvatura")
    CM_KEY = {"longitud_px": "longitud_cm", "ancho_1_px": "ancho_1_cm", "ancho_2_px": "ancho_2_cm",
              "ancho_3_px": "ancho_3_cm", "ancho_medio_px": "ancho_medio_cm"}

    def _build_geometry(self):
        w = QWidget()
        vl = QVBoxLayout(w)
        vl.setContentsMargins(16, 12, 16, 12)
        head = QHBoxLayout()
        head.setSpacing(24)
        b, self.g_code = self._kv("Código")
        head.addLayout(b)
        self.g_alert = QLabel("")
        self.g_alert.setWordWrap(True)
        head.addWidget(self.g_alert, 1)
        vl.addLayout(head)
        vl.addWidget(_sep())
        row = QHBoxLayout()
        self.gimg, self.gcap = {}, {}
        for face in ("F", "P"):
            box = QVBoxLayout()
            box.setSpacing(4)
            cap = QLabel()
            cap.setAlignment(Qt.AlignCenter)
            img = ImageLabel()
            box.addWidget(cap)
            box.addWidget(img, 1)
            row.addLayout(box, 3)
            self.gimg[face], self.gcap[face] = img, cap
        side = QVBoxLayout()
        side.setSpacing(12)
        tab = _frame()
        grid = QGridLayout(tab)
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(3)
        grid.addWidget(QLabel("<b>Medidas</b> (ℓ y w en cm; c en grados)"), 0, 0, 1, 5)
        for c, t in enumerate(["", "Front.", "Post.", "Vaina", "Dif."], start=0):
            grid.addWidget(_muted(t), 1, c)
        self.gcells = {}
        for r, (key, name, _dif) in enumerate(self.GEO_ROWS, start=2):
            lab = QLabel(f"<b>{name}</b>" if key in self.GEO_BOLD else name)
            grid.addWidget(lab, r, 0)
            cells = [QLabel() for _ in range(4)]
            for c, lb in enumerate(cells, start=1):
                grid.addWidget(lb, r, c)
            self.gcells[key] = cells
        r = len(self.GEO_ROWS) + 2
        grid.addWidget(QLabel("Forma de la curva"), r, 0)
        self.g_forma = (QLabel(), QLabel())
        grid.addWidget(self.g_forma[0], r, 1)
        grid.addWidget(self.g_forma[1], r, 2)
        grid.addWidget(QLabel("Pedúnculo recortado"), r + 1, 0)
        self.g_trim = (QLabel(), QLabel())
        grid.addWidget(self.g_trim[0], r + 1, 1)
        grid.addWidget(self.g_trim[1], r + 1, 2)
        nota = _muted("Vaina = promedio de las dos caras; Dif. = diferencia entre caras (ℓ y w en %, c en grados). "
                      "c = promedio de |c₀…c₄|. Escala: 89.6 px/cm en 1920×1080 a 29 cm (±2 %); en 1204×1600 es ESTIMADA "
                      "(≈60 px/cm, ±10–15 %) y se marca con ≈; con otra resolución se muestra en px. Intervienen en el grado junto con el % de daño.")
        nota.setWordWrap(True)
        grid.addWidget(nota, r + 2, 0, 1, 5)
        side.addWidget(tab)
        leg = _frame()
        ll = QVBoxLayout(leg)
        ll.setSpacing(2)
        ll.addWidget(QLabel("<b>Leyenda</b>"))
        for color, txt in (("#378ADD", "<b>ℓ</b>  Longitud, recta punta a punta"),
                           ("#D85A30", "<b>w₁₋₃</b>  Ancho, borde a borde"),
                           ("#1D9E75", "<b>c₀₋₄</b>  Giro local del eje (±10 % de la longitud)"),
                           ("#1D9E75", "<b>c</b>  Curvatura = promedio de |c₀…c₄|"),
                           ("#888780", "Gris: ancho no válido"),
                           ("#E03030", "Defecto detectado"), ("#3B82F6", "Excluido (cinta / pedúnculo)")):
            ll.addWidget(QLabel(f'<span style="color:{color}">■</span> {txt}'))
        ll.addWidget(_muted("Giro + sigue la curva principal; − va en sentido contrario."))
        side.addWidget(leg)
        side.addStretch(1)
        side_w = QWidget()
        side_w.setLayout(side)
        side_w.setFixedWidth(400)
        row.addWidget(side_w)
        vl.addLayout(row, 1)
        return w

    def _fill_geometry(self, row):
        g, gc = row["geo"], row["geo_c"]
        self.g_code.setText(row["code"])
        alerta = row["geo_alerta"]
        if alerta:
            self.g_alert.setText(f"<b>Revisar:</b> {alerta}. Puede haber un extremo mal detectado o la máscara rota "
                                 "en una de las fotos.")
            self.g_alert.setStyleSheet(f"background:{GRADE_BG['C']}; color:{GRADE_FG['C']}; border-radius:6px; padding:6px 10px;")
        else:
            self.g_alert.setText("Las dos caras coinciden dentro del margen.")
            self.g_alert.setStyleSheet("")
        for face in ("F", "P"):
            self.gimg[face].set_image(self.session.geometry_image(row["code"], face))
            self.gcap[face].setText(f"<b>{VISTA[face]}</b><br>{row['code']}-{face}")
        for key, _name, has_dif in self.GEO_ROWS:
            f, p = g["frontal"].get(key, ""), g["posterior"].get(key, "")
            ok = [v for v in (_num(f), _num(p)) if v is not None]
            vaina = gc.get(key) if key in gc else (sum(ok) / len(ok) if ok else None)
            dif = gc.get(self.GEO_DIF[key]) if has_dif else None
            cm = self.CM_KEY.get(key)
            approx = any(str(g[s].get("escala_estimada", "")) == "1" for s in ("frontal", "posterior"))
            if cm and _num(g["frontal"].get(cm, "")) is None and _num(g["posterior"].get(cm, "")) is None:
                cm = None                           # sin escala (otra resolución): se muestra en px
            if cm:
                f, p = g["frontal"].get(cm, ""), g["posterior"].get(cm, "")
                ok = [v for v in (_num(f), _num(p)) if v is not None]
                vaina = gc.get(cm) if cm in gc else (sum(ok) / len(ok) if ok else None)
            cells = self.gcells[key]
            cells[0].setText(_fmt_geo(key, f, cm=bool(cm), approx=approx))
            cells[1].setText(_fmt_geo(key, p, cm=bool(cm), approx=approx))
            cells[2].setText(f"<b>{_fmt_geo(key, vaina, cm=bool(cm), approx=approx)}</b>")
            cells[3].setText("" if not has_dif else "—" if dif is None or dif != dif else
                             f"{dif:.1f}°" if key == "curvatura" else f"{dif:.1f} %")
        for lab, suf in zip(self.g_forma, ("frontal", "posterior")):
            lab.setText("en S" if g[suf].get("forma_s") == "S" else "simple")
        for lab, suf in zip(self.g_trim, ("frontal", "posterior")):
            lab.setText(_fmt_geo("recorte_extremos_px", g[suf].get("recorte_extremos_px", "")))

    def _build_status(self):
        bar = _frame("statusbar")
        bar.setFixedHeight(44)
        lay = QHBoxLayout(bar)
        lay.setContentsMargins(16, 0, 16, 0)
        lay.setSpacing(12)
        self.lbl_status = _muted()
        self.progress = QProgressBar()
        self.progress.setFixedWidth(160)
        self.progress.setTextVisible(False)
        self.progress.setRange(0, 100)
        self.btn_theme = QPushButton()
        self.btn_theme.setObjectName("icon")
        self.btn_theme.setFixedSize(34, 30)
        self.btn_theme.setToolTip("Tema de la interfaz")
        self.btn_theme.clicked.connect(self.on_theme)
        self.btn_export = QPushButton("Exportar resultados")
        self.btn_export.clicked.connect(self.on_export)
        lay.addWidget(self.lbl_status)
        lay.addWidget(self.progress)
        lay.addStretch(1)
        lay.addWidget(self.btn_theme)
        lay.addWidget(self.btn_export)
        return bar

    # ================================================================== tema
    def on_theme(self):
        dlg = ThemeDialog(get_preference(), self)
        if dlg.exec() and dlg.choice != get_preference():
            set_preference(QApplication.instance(), dlg.choice)

    @staticmethod
    def _gear_icon(color, size=20, teeth=8):
        """Engranaje dibujado con el color del texto del tema (nítido en cualquier densidad)."""
        dpr = 2
        pm = QPixmap(size * dpr, size * dpr)
        pm.setDevicePixelRatio(dpr)
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing)
        c = size / 2
        ro, ri = size * 0.46, size * 0.34
        pts = []
        for i in range(teeth * 4):
            a = 2 * math.pi * i / (teeth * 4)
            r = ro if (i % 4) in (0, 1) else ri
            pts.append(QPointF(c + r * math.cos(a), c + r * math.sin(a)))
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(color))
        p.drawPolygon(QPolygonF(pts))
        p.setCompositionMode(QPainter.CompositionMode_Clear)
        p.drawEllipse(QPointF(c, c), size * 0.14, size * 0.14)
        p.end()
        return QIcon(pm)

    def retheme(self):
        """Se llama al iniciar y cuando cambia el tema (del sistema o elegido por el usuario)."""
        self.btn_theme.setIcon(self._gear_icon(T["ink"]))
        self.lbl_legend.setText(f'<span style="background:{T["new_row"]};">&nbsp;&nbsp;&nbsp;</span>'
                                '&nbsp;Último lote añadido')
        self.refresh()

    # ================================================================== refresco
    def refresh(self):
        s = self.session
        rows = s.rows()
        codes = {r["code"] for r in rows}
        self.marked &= codes
        if self.sel not in codes:
            self.sel = None
        a, b = s.cuts
        self.ed_a.setText(fmt_cut(a))
        self.ed_b.setText(fmt_cut(b))
        self._fill_table(rows)
        self._fill_stats()
        n_all, n_pend = len(s.entries), len(s.pending)
        self.lbl_summary.setText("Sin imágenes cargadas" if not n_all else
                                 f"{n_all} vainas · {2 * n_all} imágenes"
                                 + (f" · {n_pend} pendientes de procesar" if s.has_processed() and n_pend else ""))
        c = s.grade_counts()
        if not n_all:
            status = "Esperando imágenes"
        elif not s.has_processed():
            status = "Imágenes cargadas · ajusta los cortes y pulsa Procesar"
        elif n_pend:
            status = f"{n_pend} vainas nuevas pendientes · pulsa Procesar (solo se analizan las nuevas)"
        else:
            status = (f"Listo · A: {c['A']} · B: {c['B']} · C: {c['C']} · "
                      + ("resultados exportados" if self.exported else "cambiar los cortes recalcula los grados"))
        if not self.busy:
            self.lbl_status.setText(status)
            self.progress.setValue(100 if n_all and not n_pend else 0)
        self.btn_proc.setEnabled(bool(n_pend) and not self.busy)
        self.btn_export.setEnabled(bool(rows) and not self.busy)
        self.lbl_marked.setText(f"{len(self.marked)} marcadas")
        self.btn_delete.setText(f"Eliminar marcadas ({len(self.marked)})")
        self.btn_delete.setEnabled(bool(self.marked))
        hl = bool(s.hl) and s.has_processed()
        self.lbl_legend.setVisible(hl)
        self.btn_clearmark.setVisible(hl)
        self._show_selected()

    def _fill_table(self, rows):
        vis = self._visible(rows)
        hl = self.session.hl
        self._loading = True
        self.table.clearSpans()
        self.table.setRowCount(len(vis))
        if not vis and rows:
            self.table.setRowCount(1)
            msg = QTableWidgetItem(f"Sin coincidencias para «{self.query.strip()}»" if self.query.strip()
                                   else f"Sin vainas de grado {self.filtro}")
            msg.setFlags(Qt.NoItemFlags)
            msg.setTextAlignment(Qt.AlignCenter)
            self.table.setItem(0, 0, msg)
            self.table.setSpan(0, 0, 1, 7)
        sel_row = -1
        for i, r in enumerate(vis):
            chk = QTableWidgetItem()
            chk.setFlags(Qt.ItemIsUserCheckable | Qt.ItemIsEnabled)
            chk.setCheckState(Qt.Checked if r["code"] in self.marked else Qt.Unchecked)
            chk.setData(Qt.UserRole, r["code"])
            self.table.setItem(i, 0, chk)
            vals = self._cells(r)
            for j, v in enumerate(vals, start=1):
                it = QTableWidgetItem(v)
                it.setData(Qt.UserRole, r["code"])
                it.setTextAlignment(Qt.AlignCenter if j in (2, 6) else (Qt.AlignLeft | Qt.AlignVCenter) if j == 1
                                    else (Qt.AlignRight | Qt.AlignVCenter))
                if j in (1, 5):
                    f = it.font()
                    f.setBold(True)
                    it.setFont(f)
                if j == 6:
                    it.setBackground(QColor(GRADE_BG[r["grade"]]))
                    it.setForeground(QColor(GRADE_FG[r["grade"]]))
                elif hl and r["batch"] == hl:
                    it.setBackground(QColor(T['new_row']))
                self.table.setItem(i, j, it)
            if hl and r["batch"] == hl:
                chk.setBackground(QColor(T['new_row']))
            if r["code"] == self.sel:
                sel_row = i
        self.table.clearSelection()
        if sel_row >= 0:
            self.table.selectRow(sel_row)
        self.header.set_checked(bool(vis) and all(r["code"] in self.marked for r in vis))
        self._loading = False

    @staticmethod
    def _cells(r):
        """Texto de cada columna de datos, tal como se ve en la tabla."""
        return [r["code"], f"L{r['batch']}", f"{r['pF']:.2f}", f"{r['pP']:.2f}", f"{r['pC']:.2f}", r["grade"]]

    def _visible(self, rows):
        """Filtro por grado y búsqueda por coincidencia en Código, Lote y Grado (no en los porcentajes)."""
        q = self.query.strip().casefold()
        return [r for r in rows if (self.filtro == "Todos" or r["grade"] == self.filtro)
                and (not q or any(q in c.casefold() for c in (r["code"], f"L{r['batch']}", r["grade"])))]

    def _drop_hidden_selection(self):
        """Si la vaina seleccionada ya no está en la lista filtrada, el panel derecho se limpia."""
        if self.sel is not None and self.sel not in {r["code"] for r in self._visible(self.session.rows())}:
            self.sel = None

    def on_search(self, text):
        self.query = text
        self._drop_hidden_selection()
        self.refresh()

    def _fill_stats(self):
        """Ejemplos y Distribución: se recalculan con las vainas procesadas y los cortes vigentes."""
        self._loading = True
        is_ej = self.stats_view == "ej"
        self.ctl_ej.setVisible(is_ej)
        self.ctl_dist.setVisible(not is_ej)
        self.stats_stack.setCurrentIndex(0 if is_ej else 1)
        # ---- ejemplos
        self.ex_list.clear()
        exs = self.session.examples(self.gej)
        if not exs:
            self.ex_list.addItem(QListWidgetItem(f"Sin vainas de grado {self.gej} por ahora"))
            self.ex_list.item(0).setFlags(Qt.NoItemFlags)
        for rol, r in exs:
            it = QListWidgetItem(f"{rol} · {r['code']} · Comb. {r['pC']:.2f} % · {r['def']} defectos · L{r['batch']}")
            it.setData(Qt.UserRole, r["code"])
            self.ex_list.addItem(it)
            if r["code"] == self.sel:
                it.setSelected(True)
        # ---- distribución
        lotes = self.session.lotes()
        if self.lote_sel not in lotes:
            self.lote_sel = None
        self.combo_lote.blockSignals(True)
        self.combo_lote.clear()
        self.combo_lote.addItem("Todos los lotes", None)
        for n in lotes:
            self.combo_lote.addItem(f"L{n}", n)
        self.combo_lote.setCurrentIndex(0 if self.lote_sel is None else lotes.index(self.lote_sel) + 1)
        self.combo_lote.blockSignals(False)
        counts = self.session.grade_counts(self.lote_sel)
        total = sum(counts.values())
        a, b = self.session.cuts
        pend = len(self.session.pending)
        donde = "todos los lotes" if self.lote_sel is None else f"lote L{self.lote_sel}"
        txt = f"<b>{total} vainas</b> · {donde}"
        if pend and self.session.has_processed():
            txt += f" · {pend} pendientes no incluidas"
        self.lbl_dist.setText(txt)
        self.bars.set_data(counts, {"A": f"≤ {fmt_cut(a)} %", "B": f"{fmt_cut(a)} – {fmt_cut(b)} %",
                                    "C": f"> {fmt_cut(b)} %"}, "Sin vainas procesadas todavía")
        self._loading = False

    def set_stats_view(self, label):
        self.stats_view = "ej" if label == "Ejemplos" else "dist"
        for k, b in self.view_btns.items():
            b.setChecked(k == label)
        self._fill_stats()

    def on_lote_changed(self, _i):
        if self._loading:
            return
        self.lote_sel = self.combo_lote.currentData()
        self._fill_stats()

    def set_filter(self, label):
        self.filtro = label
        for k, b in self.filter_btns.items():
            b.setChecked(k == label)
        self._drop_hidden_selection()
        self.refresh()

    def set_example_grade(self, label):
        self.gej = label
        for k, b in self.ex_btns.items():
            b.setChecked(k == label)
        self._fill_stats()

    def on_table_select(self):
        if self._loading:
            return
        items = self.table.selectedItems()
        if not items:
            return
        code = items[0].data(Qt.UserRole)
        if code is None:
            return
        self.sel = code
        self._loading = True
        self.ex_list.clearSelection()
        self._loading = False
        self._show_selected()

    def on_example_select(self):
        if self._loading:
            return
        items = self.ex_list.selectedItems()
        if not items:
            return
        self.sel = items[0].data(Qt.UserRole)
        self._loading = True
        self.table.clearSelection()
        for i in range(self.table.rowCount()):
            if self.table.item(i, 1).data(Qt.UserRole) == self.sel:
                self.table.selectRow(i)
                self.table.scrollToItem(self.table.item(i, 1))
        self._loading = False
        self._show_selected()

    def _show_selected(self):
        s = self.session
        row = s.row(self.sel) if self.sel else None
        if row is None:
            msg = ("Sin resultados todavía\n\nCarga imágenes con Examinar o Apertura de cámara, ajusta los "
                   "cortes y pulsa Procesar." if not s.has_processed() else "")
            self.empty_toma.setText(msg)
            self.stack_toma.setCurrentIndex(0)
            self.steps_view.show_text(msg)
            self.empty_geo.setText(msg)
            self.stack_geo.setCurrentIndex(0)
            return
        g = row["grade"]
        self.v_code.setText(row["code"])
        self.v_grade.setText(f"Grado {g}")
        self.v_grade.setStyleSheet(f"background:{GRADE_BG[g]}; color:{GRADE_FG[g]}; border-radius:8px; "
                                   "padding:6px 18px; font-size:20px; font-weight:600;")
        self.v_pc.setText(f"{row['pC']:.2f} %")
        self.v_def.setText(str(row["def"]))
        self.v_note.setText(row["note"])
        self.img_f.set_image(s.view_image(row["code"], "F"))
        self.img_p.set_image(s.view_image(row["code"], "P"))
        for cap, face, key_p, key_d in ((self.cap_f, "F", "pF", "dF"), (self.cap_p, "P", "pP", "dP")):
            cap.setText(f"<b>{VISTA[face]}</b><br>{row['code']}-{face}<br>"
                        f"Daño {row[key_p]:.2f} %<br>{row[key_d]} defectos")
        self.det["F"][0].setText(f"{row['pF']:.2f}")
        self.det["F"][1].setText(str(row["dF"]))
        self.det["P"][0].setText(f"{row['pP']:.2f}")
        self.det["P"][1].setText(str(row["dP"]))
        self.det["C"][0].setText(f"<b>{row['pC']:.2f}</b>")
        self.det["C"][1].setText(f"<b>{row['def']}</b>")
        self.stack_toma.setCurrentIndex(1)
        self._fill_geometry(row)
        self.stack_geo.setCurrentIndex(1)
        if self.tabs.currentIndex() == 1:
            self._load_steps(row["code"])

    def _load_steps(self, code):
        if code in self.steps_cache:
            return self.steps_view.show_faces(self.steps_cache[code])
        self.steps_view.show_text(f"Calculando las etapas de {code}…")
        entry = next(e for e in self.session.processed if e.code == code)

        def work(_report):
            pod = analyze_pod(code, entry.files, self.session.cfg)
            return code, [(f"{lab} · {an.name} · daño {an.metrics['pct_dano']:.2f} %", stage_images(an))
                          for lab, an in pod.faces]

        def done(res):
            c, faces = res
            out = []
            for lab, tiles in faces:                 # QPixmap solo se crea en el hilo de la interfaz
                out.append((lab, [(t, QPixmap.fromImage(QImage(im.data, im.shape[1], im.shape[0],
                                                               im.strides[0], QImage.Format_RGB888).copy()))
                                  for t, im in tiles]))
            self.steps_cache[c] = out
            if self.sel == c and self.tabs.currentIndex() == 1:
                self.steps_view.show_faces(out)

        self._run(Task(work), done, lambda m: self.steps_view.show_text(f"No se pudo calcular: {m}"))

    # ================================================================== marcar y eliminar
    def on_item_changed(self, item):
        if self._loading or item.column() != 0:
            return
        code = item.data(Qt.UserRole)
        (self.marked.add if item.checkState() == Qt.Checked else self.marked.discard)(code)
        vis = [it for it in (self.table.item(i, 0) for i in range(self.table.rowCount()))
               if it is not None and it.data(Qt.UserRole) is not None]
        self.header.set_checked(bool(vis) and all(it.checkState() == Qt.Checked for it in vis))
        self.lbl_marked.setText(f"{len(self.marked)} marcadas")
        self.btn_delete.setText(f"Eliminar marcadas ({len(self.marked)})")
        self.btn_delete.setEnabled(bool(self.marked))

    def on_mark_all(self, checked):
        for i in range(self.table.rowCount()):
            code = self.table.item(i, 0).data(Qt.UserRole)
            if code is not None:
                (self.marked.add if checked else self.marked.discard)(code)
        self.refresh()

    def on_delete(self):
        codes = sorted(self.marked)
        cam = {e.code for e in self.session.entries if e.src == "camara"}
        dlg = DeleteDialog(codes, len([c for c in codes if c in cam]), self)
        if dlg.exec():
            self.session.remove(codes, delete_photos=dlg.delete_photos)
            for c in codes:
                self.steps_cache.pop(c, None)
            self.marked.clear()
            self.refresh()

    def on_clear_highlight(self):
        self.session.clear_highlight()
        self.refresh()

    # ================================================================== cortes
    def on_cuts(self):
        try:
            a = float(self.ed_a.text().replace(",", "."))
            b = float(self.ed_b.text().replace(",", "."))
            if not 0 <= a < b:
                raise ValueError
        except ValueError:
            QMessageBox.warning(self, "Cortes no válidos", "Escribe dos números con 0 ≤ corte A < corte B.")
            self.refresh()
            return
        if (a, b) != self.session.cuts:
            self.session.set_cuts(a, b)
            self.exported = False
        self.refresh()

    # ================================================================== cargar
    def on_examinar(self):
        folder = QFileDialog.getExistingDirectory(self, "Seleccionar carpeta con imágenes", self.last_dir)
        if not folder:
            return
        self.last_dir = folder
        scan = scan_folder(folder)
        if not scan.complete and not scan.incomplete:
            QMessageBox.information(self, "Sin imágenes", "No se encontraron imágenes en la carpeta.")
            return
        complete = dict(scan.complete)
        if scan.incomplete:
            d = IncompleteDialog(scan.incomplete, self)
            d.exec()
            if d.choice is None:
                return
            if d.choice == "agregar":
                a = AddMissingDialog(scan.incomplete, self._camera_for_missing, self)
                a.exec()
                complete.update(a.completed)
        replace = False
        dups = self.session.duplicates(complete)
        if dups:
            dd = DuplicateDialog(dups, len(complete), self)
            dd.exec()
            if dd.choice is None:
                return
            if dd.choice == "omitir":
                complete = {c: f for c, f in complete.items() if c not in dups}
            else:
                replace = True
                for c in dups:
                    self.steps_cache.pop(c, None)
        if not complete:
            return
        had = self.session.has_processed()
        self.session.add_entries(complete, src="carpeta", replace=replace)
        self.exported = False
        self.refresh()
        if had:
            self._ask_process_now()

    def _camera_for_missing(self, code, face):
        dlg = CameraDialog(self.session, self, fixed_code=code, faces=[face])
        dlg.exec()
        return dlg.captured_paths.get(face)

    def on_camera(self):
        dlg = CameraDialog(self.session, self)
        dlg.exec()
        if dlg.saved_codes:
            self.exported = False
            self.refresh()
            if dlg.continued and self.session.has_processed():
                self._ask_process_now()

    def _ask_process_now(self):
        n = len(self.session.pending)
        if n and ProcessNowDialog(n, self.session.cuts, self).exec():
            self.start_processing()

    # ================================================================== procesamiento
    def _run(self, task, on_done, on_fail=None):
        self._tasks.append(task)
        task.done.connect(on_done)
        task.failed.connect(on_fail or (lambda m: QMessageBox.critical(self, "Error", m)))
        task.finished.connect(lambda: self._tasks.remove(task) if task in self._tasks else None)
        task.start()

    def _set_busy(self, busy):
        self.busy = busy
        self.body.setEnabled(not busy)
        self.btn_exam.setEnabled(not busy)
        self.btn_cam.setEnabled(not busy)
        self.ed_a.setEnabled(not busy)
        self.ed_b.setEnabled(not busy)

    def start_processing(self):
        if self.busy or not self.session.pending:
            return
        self._set_busy(True)
        self.progress.setValue(0)
        task = Task(lambda report: self.session.process_pending(progress=report))

        def on_progress(i, n, code):
            self.progress.setValue(int(100 * i / max(n, 1)))
            self.lbl_status.setText(f"Procesando {code}… ({i + 1} de {n})" if code else "Terminando…")

        def on_done(failed):
            self._set_busy(False)
            self.exported = False
            rows = self.session.rows()
            if self.sel is None and rows:
                self.sel = rows[0]["code"]
            self.refresh()
            if failed:
                QMessageBox.warning(self, "Algunas vainas no se pudieron procesar",
                                    "\n".join(f"{c}: {m}" for c, m in failed))

        def on_fail(msg):
            self._set_busy(False)
            self.refresh()
            QMessageBox.critical(self, "Error al procesar", msg)

        task.progress.connect(on_progress)
        self._run(task, on_done, on_fail)

    # ================================================================== exportar
    def on_export(self):
        dlg = ExportDialog(self.session, self)
        if not dlg.exec():
            return
        try:
            target = Path(dlg.target)
            target.parent.mkdir(parents=True, exist_ok=True)
            n, faltan = self.session.export_zip(target)
        except Exception as e:                      # noqa: BLE001
            QMessageBox.critical(self, "No se pudo exportar", f"{type(e).__name__}: {e}")
            return
        self.exported = True
        self.refresh()
        msg = f"{n} vainas guardadas en:\n{target}"
        if faltan:
            msg += ("\n\nNo se encontró la foto original de: " + ", ".join(faltan[:12])
                    + (" …" if len(faltan) > 12 else "")
                    + "\n(se movió o se borró de su carpeta; esas vainas se exportaron sin su Raw)")
        QMessageBox.information(self, "Resultados exportados", msg)

    def closeEvent(self, e):
        for t in list(self._tasks):
            t.wait(3000)
        self.session.close()
        super().closeEvent(e)
