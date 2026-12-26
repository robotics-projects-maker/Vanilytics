"""Ventanas emergentes de la aplicación."""
from pathlib import Path

from PySide6.QtGui import QFont
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QFileDialog, QHBoxLayout, QLabel, QLineEdit,
                               QPushButton, QVBoxLayout)

from vanilla.pipeline import IMG_EXT

from .style import THEME_LABELS, T


def fmt_cut(x: float) -> str:
    """Siempre con al menos un decimal: 2 -> '2.0', 0.65 -> '0.65'."""
    return f"{x:.1f}" if float(x).is_integer() else f"{x:g}"


def _title(text):
    lab = QLabel(text)
    f = lab.font()
    f.setBold(True)
    f.setPointSize(f.pointSize() + 2)
    lab.setFont(f)
    lab.setWordWrap(True)
    return lab


def _note(text):
    lab = QLabel(text)
    lab.setObjectName("muted")
    lab.setWordWrap(True)
    return lab


def _buttons(*specs):
    """specs: (texto, slot, object_name|None). Devuelve un layout alineado a la derecha."""
    row = QHBoxLayout()
    row.addStretch()
    out = []
    for text, slot, name in specs:
        b = QPushButton(text)
        if name:
            b.setObjectName(name)
        b.clicked.connect(slot)
        row.addWidget(b)
        out.append(b)
    return row, out


class _Base(QDialog):
    def __init__(self, parent=None, width=460):
        super().__init__(parent)
        self.setModal(True)
        self.setMinimumWidth(width)
        self.lay = QVBoxLayout(self)
        self.lay.setContentsMargins(20, 18, 20, 18)
        self.lay.setSpacing(12)


# --------------------------------------------------------------------------- códigos incompletos
class IncompleteDialog(_Base):
    """Advertencia de códigos con una sola toma. Resultado: 'continuar' | 'agregar'."""

    def __init__(self, incompletos, parent=None):
        super().__init__(parent, 500)
        self.setWindowTitle("Códigos incompletos")
        self.choice = None
        self.lay.addWidget(_title(f"Se encontraron {len(incompletos)} códigos incompletos"))
        self.lay.addWidget(_note("Un registro necesita la Vista Frontal y la Vista Posterior. "
                                 "Sin las dos tomas, el código no se registra."))
        for inc in incompletos:
            row = QHBoxLayout()
            code = QLabel(f"<b>{inc.code}</b>")
            code.setMinimumWidth(70)
            row.addWidget(code)
            row.addWidget(QLabel(inc.text), 1)
            self.lay.addLayout(row)
        row, _ = _buttons(("Continuar", lambda: self._set("continuar"), None),
                          ("Agregar faltantes", lambda: self._set("agregar"), "primary"))
        self.lay.addLayout(row)
        self.lay.addWidget(_note("Con «Continuar», esos códigos se excluyen por completo: no aparecen en el "
                                 "listado ni en los resultados."))

    def _set(self, choice):
        self.choice = choice
        self.accept()


class AddMissingDialog(_Base):
    """Permite completar los códigos incompletos con un archivo o con la cámara."""

    def __init__(self, incompletos, open_camera, parent=None):
        super().__init__(parent, 560)
        self.setWindowTitle("Agregar tomas faltantes")
        self.incompletos = {i.code: i for i in incompletos}
        self.completed = {}                    # código -> {"F": Path, "P": Path}
        self.open_camera = open_camera         # fn(code, face) -> Path | None
        self.labels, self.btns = {}, {}
        self.lay.addWidget(_title("Agregar las tomas faltantes"))
        for inc in incompletos:
            if inc.missing == "FP":
                continue                        # sin sufijo: no se puede completar con una sola toma
            row = QHBoxLayout()
            row.addWidget(QLabel(f"<b>{inc.code}</b>"))
            lab = QLabel(inc.text)
            self.labels[inc.code] = lab
            row.addWidget(lab, 1)
            b1, b2 = QPushButton("Cargar archivo…"), QPushButton("Con cámara")
            b1.clicked.connect(lambda _=False, i=inc: self._from_file(i))
            b2.clicked.connect(lambda _=False, i=inc: self._from_camera(i))
            self.btns[inc.code] = (b1, b2)
            row.addWidget(b1)
            row.addWidget(b2)
            self.lay.addLayout(row)
        self.btn_ok = QPushButton()
        self.btn_ok.setObjectName("primary")
        self.btn_ok.clicked.connect(self.accept)
        row = QHBoxLayout()
        row.addStretch()
        row.addWidget(self.btn_ok)
        self.lay.addLayout(row)
        self.lay.addWidget(_note("Los códigos que sigan incompletos se excluyen."))
        self._update()

    def _update(self):
        self.btn_ok.setText(f"Listo ({len(self.completed)} completados)")

    def _complete(self, inc, face, path):
        files = dict(inc.files)
        files[face] = Path(path)
        self.completed[inc.code] = files
        self.labels[inc.code].setText("completo")
        for b in self.btns[inc.code]:
            b.setEnabled(False)
        self._update()

    def _from_file(self, inc):
        face = inc.missing
        path, _ = QFileDialog.getOpenFileName(
            self, f"Imagen de la {'Vista Frontal' if face == 'F' else 'Vista Posterior'} de {inc.code}", "",
            "Imágenes (" + " ".join("*" + e for e in sorted(IMG_EXT)) + ")")
        if path:
            self._complete(inc, face, path)

    def _from_camera(self, inc):
        path = self.open_camera(inc.code, inc.missing)
        if path:
            self._complete(inc, inc.missing, path)


# --------------------------------------------------------------------------- repetidos
class DuplicateDialog(_Base):
    """Resultado: 'omitir' | 'reemplazar' (None si se cierra)."""

    def __init__(self, repetidos, n_total, parent=None):
        super().__init__(parent, 460)
        self.setWindowTitle("Códigos repetidos")
        self.choice = None
        self.lay.addWidget(_title("Códigos que ya existen en el listado"))
        self.lay.addWidget(QLabel(", ".join(repetidos)))
        self.lay.addWidget(_note(f"La carpeta nueva trae {n_total} códigos: los demás se añadirán normalmente. "
                                 "¿Qué hacer con los repetidos?"))
        row, _ = _buttons(("Omitir los repetidos", lambda: self._set("omitir"), None),
                          ("Reemplazar", lambda: self._set("reemplazar"), "primary"))
        self.lay.addLayout(row)

    def _set(self, c):
        self.choice = c
        self.accept()


# --------------------------------------------------------------------------- procesar ahora
class ProcessNowDialog(_Base):
    def __init__(self, n, cuts, parent=None):
        super().__init__(parent, 460)
        self.setWindowTitle("Procesar")
        a, b = cuts
        self.lay.addWidget(_title("Se añadió 1 vaina nueva. ¿Procesar ahora?" if n == 1
                                  else f"Se añadieron {n} vainas nuevas. ¿Procesar ahora?"))
        self.lay.addWidget(_note(f"Cortes actuales: Grado A hasta {fmt_cut(a)} %, Grado B hasta {fmt_cut(b)} %, "
                                 f"Grado C por encima de {fmt_cut(b)} %."))
        self.lay.addWidget(_note("Solo se analizan las vainas nuevas; los resultados anteriores se conservan."))
        row, _ = _buttons(("Cancelar", self.reject, None), ("Procesar", self.accept, "primary"))
        self.lay.addLayout(row)


# --------------------------------------------------------------------------- eliminar
class DeleteDialog(_Base):
    def __init__(self, codes, n_camera, parent=None):
        super().__init__(parent, 440)
        self.setWindowTitle("Eliminar")
        n = len(codes)
        self.lay.addWidget(_title(f"¿Eliminar {n} {'vaina' if n == 1 else 'vainas'}?"))
        self.lay.addWidget(QLabel(", ".join(codes[:8]) + ("…" if n > 8 else "")))
        self.lay.addWidget(_note("Se quitan del listado y de los resultados. "
                                 "No se borran los archivos de la carpeta original."))
        self.chk = QCheckBox(f"Borrar también las fotos guardadas de las {n_camera} capturadas con cámara")
        self.chk.setVisible(n_camera > 0)
        self.lay.addWidget(self.chk)
        row, _ = _buttons(("Cancelar", self.reject, None), ("Eliminar", self.accept, "destructive"))
        self.lay.addLayout(row)

    @property
    def delete_photos(self):
        return self.chk.isChecked()


# --------------------------------------------------------------------------- tema
class ThemeDialog(_Base):
    """Elegir tema: Claro, Oscuro o Automático (según el sistema)."""
    ORDER = ["light", "dark", "auto"]

    def __init__(self, current, parent=None):
        super().__init__(parent, 360)
        self.setWindowTitle("Tema")
        self.lay.addWidget(_title("Seleccione el tema"))
        self.combo = QComboBox()
        for k in self.ORDER:
            self.combo.addItem(THEME_LABELS[k], k)
        self.combo.setCurrentIndex(self.ORDER.index(current if current in self.ORDER else "auto"))
        self.lay.addWidget(self.combo)
        self.lay.addWidget(_note("Por defecto. Tema de Windows actual"))
        row, _ = _buttons(("Cancelar", self.reject, None), ("Aceptar", self.accept, "primary"))
        self.lay.addLayout(row)

    @property
    def choice(self):
        return self.combo.currentData()


# --------------------------------------------------------------------------- exportar
class ExportDialog(_Base):
    def __init__(self, session, parent=None):
        super().__init__(parent, 540)
        self.setWindowTitle("Exportar resultados")
        self.lay.addWidget(_title("Exportar resultados"))
        self.lay.addWidget(QLabel("<b>Guardar como</b>"))
        row = QHBoxLayout()
        default = Path.home() / "Documents" / "resultados_vainas.zip"
        self.path = QLineEdit(str(default))
        b = QPushButton("Examinar…")
        b.clicked.connect(self._browse)
        row.addWidget(self.path, 1)
        row.addWidget(b)
        self.lay.addLayout(row)
        self.lay.addWidget(_note("Contenido del archivo (según los grados con los cortes actuales):"))
        tree = QLabel(session.export_tree())
        mono = QFont("Consolas")
        mono.setStyleHint(QFont.Monospace)
        tree.setFont(mono)
        tree.setStyleSheet(f"background:{T['note']}; border-radius:8px; padding:12px 14px;")
        self.lay.addWidget(tree)
        a, b_ = session.cuts
        self.lay.addWidget(_note(f"cortes_utilizados.txt registra los cortes de esta sesión: A ≤ {fmt_cut(a)} %, "
                                 f"B ≤ {fmt_cut(b_)} %, C > {fmt_cut(b_)} %."))
        row, _ = _buttons(("Cancelar", self.reject, None), ("Guardar", self.accept, "primary"))
        self.lay.addLayout(row)

    def _browse(self):
        p, _ = QFileDialog.getSaveFileName(self, "Guardar resultados", self.path.text(), "Zip (*.zip)")
        if p:
            self.path.setText(p if p.lower().endswith(".zip") else p + ".zip")

    @property
    def target(self):
        return self.path.text().strip()
