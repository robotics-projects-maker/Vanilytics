"""Apertura de cámara: elige entre los dispositivos que detecta el sistema (webcam integrada o USB),
captura la Vista Frontal y luego la Vista Posterior de la misma vaina y la guarda con su código.

Usa Qt Multimedia (QMediaDevices): lista los dispositivos por nombre y detecta si se conecta un USB.
"""
import re

from PySide6.QtCore import QSettings, Qt, QTimer
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (QComboBox, QDialog, QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPushButton,
                               QStackedWidget, QVBoxLayout, QWidget)

try:
    from PySide6.QtMultimedia import QCamera, QMediaCaptureSession, QMediaDevices, QVideoSink
    HAS_MULTIMEDIA = True
except Exception:                                   # pragma: no cover - depende de la instalación
    HAS_MULTIMEDIA = False

from .style import T

INVALID = re.compile(r'[\\/:*?"<>|]')
FACE_NAME = {"F": "Vista Frontal", "P": "Vista Posterior"}


class CameraDialog(QDialog):
    def __init__(self, session, parent=None, fixed_code=None, faces=("F", "P")):
        super().__init__(parent)
        self.session = session
        self.fixed = fixed_code
        self.faces = list(faces)
        self.setWindowTitle("Apertura de cámara")
        self.setModal(True)
        self.resize(900, 560)

        self.saved_codes = []            # vainas guardadas en esta ventana (modo normal)
        self.captured_paths = {}         # modo «faltante»: cara -> archivo guardado
        self.continued = False
        self.batch = None                # el lote se crea al guardar la primera vaina (no gasta número si no se guarda nada)
        self.shots = {}
        self.step = 0                    # índice en self.faces; == len(faces) -> revisar
        self.last_image = None
        self.camera = None

        self._build()
        if HAS_MULTIMEDIA:
            self._init_camera()
        else:
            self.preview.setText("Qt Multimedia no está disponible en esta instalación.")
        self._refresh_ui()

    # ------------------------------------------------------------------ interfaz
    def _build(self):
        root = QHBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(16)

        self.stack = QStackedWidget()
        self.preview = QLabel("Sin imagen")
        self.preview.setAlignment(Qt.AlignCenter)
        self.preview.setMinimumSize(520, 390)
        self.preview.setStyleSheet(f"background:{T['preview']}; color:{T['muted']}; border-radius:6px;")
        self.stack.addWidget(self.preview)
        review = QWidget()
        rl = QHBoxLayout(review)
        self.thumbs = {}
        for face in ("F", "P"):
            box = QVBoxLayout()
            img = QLabel()
            img.setAlignment(Qt.AlignCenter)
            img.setMinimumSize(200, 300)
            cap = QLabel(FACE_NAME[face])
            cap.setAlignment(Qt.AlignCenter)
            box.addWidget(img, 1)
            box.addWidget(cap)
            rl.addLayout(box)
            self.thumbs[face] = img
        review.setStyleSheet(f"background:{T['note']}; border-radius:6px;")
        self.stack.addWidget(review)
        root.addWidget(self.stack, 3)

        side = QVBoxLayout()
        side.setSpacing(8)
        side.addWidget(QLabel("<b>Dispositivo de cámara</b>"))
        row = QHBoxLayout()
        self.combo = QComboBox()
        self.btn_reload = QPushButton("Actualizar")
        self.btn_reload.clicked.connect(self._reload_devices)
        row.addWidget(self.combo, 1)
        row.addWidget(self.btn_reload)
        side.addLayout(row)
        self.lbl_dev = QLabel("")
        self.lbl_dev.setObjectName("muted")
        self.lbl_dev.setWordWrap(True)
        side.addWidget(self.lbl_dev)

        self.lbl_step = QLabel("")
        self.lbl_step.setObjectName("muted")
        side.addSpacing(6)
        side.addWidget(self.lbl_step)
        side.addWidget(QLabel("<b>Código de la vaina</b>"))
        self.code = QLineEdit()
        self.code.setEnabled(self.fixed is None)
        self.code.textChanged.connect(lambda: self.lbl_dup.setVisible(False))
        side.addWidget(self.code)
        hint = QLabel("Código sugerido; puedes cambiarlo por el de tu inventario.")
        hint.setObjectName("muted")
        hint.setWordWrap(True)
        hint.setVisible(self.fixed is None)
        side.addWidget(hint)
        self.lbl_dup = QLabel("")
        self.lbl_dup.setWordWrap(True)
        self.lbl_dup.setStyleSheet(f"color:{T['gC_fg']}; background:{T['warn_bg']}; border-radius:6px; padding:6px 10px;")
        self.lbl_dup.setVisible(False)
        side.addWidget(self.lbl_dup)

        self.btn_capture = QPushButton()
        self.btn_capture.setObjectName("primary")
        self.btn_capture.clicked.connect(self._capture)
        self.btn_save = QPushButton("Guardar vaina" if self.fixed is None else "Guardar toma")
        self.btn_save.setObjectName("primary")
        self.btn_save.clicked.connect(self._save)
        self.btn_repeat = QPushButton("Repetir tomas")
        self.btn_repeat.clicked.connect(self._repeat)
        for b in (self.btn_capture, self.btn_save, self.btn_repeat):
            side.addWidget(b)
        side.addStretch(1)

        foot = QHBoxLayout()
        self.lbl_count = QLabel("")
        self.btn_undo = QPushButton("Quitar la última")
        self.btn_undo.clicked.connect(self._undo)
        self.btn_close = QPushButton("Cerrar")
        self.btn_close.clicked.connect(self.reject)
        foot.addWidget(self.lbl_count, 1)
        foot.addWidget(self.btn_undo)
        side.addLayout(foot)
        side.addWidget(self.btn_close)
        if self.fixed is not None:
            self.lbl_count.setVisible(False)
            self.btn_undo.setVisible(False)
        root.addLayout(side, 2)

    # ------------------------------------------------------------------ dispositivos
    def _init_camera(self):
        self.devices = QMediaDevices(self)
        self.devices.videoInputsChanged.connect(self._reload_devices)
        self.watchdog = QTimer(self)     # aviso si la cámara no entrega imagen
        self.watchdog.setSingleShot(True)
        self.watchdog.timeout.connect(self._no_frames)
        self.sink = QVideoSink(self)
        self.sink.videoFrameChanged.connect(self._on_frame)
        self.cap_session = QMediaCaptureSession(self)
        self.cap_session.setVideoSink(self.sink)
        self.combo.currentIndexChanged.connect(self._device_changed)
        self._reload_devices()

    def _reload_devices(self, *_):
        if not HAS_MULTIMEDIA:
            return
        settings = QSettings("InspectorVainilla", "GUI")
        wanted = self.combo.currentData() and self.combo.currentText() or settings.value("camera", "")
        self.combo.blockSignals(True)
        self.combo.clear()
        for dev in QMediaDevices.videoInputs():
            self.combo.addItem(dev.description(), dev)
        idx = self.combo.findText(wanted) if wanted else -1
        self.combo.setCurrentIndex(idx if idx >= 0 else (0 if self.combo.count() else -1))
        self.combo.blockSignals(False)
        n = self.combo.count()
        self.lbl_dev.setText(f"{n} dispositivo(s) detectado(s)." if n else
                             "No se detectó ninguna cámara. Conéctala y pulsa «Actualizar».")
        self._device_changed()

    def _device_changed(self, *_):
        if self.camera is not None:
            self.camera.stop()
            self.camera.deleteLater()
            self.camera = None
        self.last_image = None
        self.watchdog.stop()
        dev = self.combo.currentData()
        if dev is None:
            self.preview.setPixmap(QPixmap())
            self.preview.setText("Sin cámara")
        else:
            QSettings("InspectorVainilla", "GUI").setValue("camera", self.combo.currentText())
            self.camera = QCamera(dev, self)
            self.camera.errorOccurred.connect(lambda _e, msg: self.lbl_dev.setText(f"Error de cámara: {msg}"))
            self.cap_session.setCamera(self.camera)
            self.camera.start()
            self.watchdog.start(5000)
        self._refresh_ui()

    def _no_frames(self):
        if self.last_image is None and self.camera is not None:
            self.lbl_dev.setText("La cámara no entrega imagen. Revisa que ninguna otra aplicación la esté usando "
                                 "y que Windows permita el acceso (Configuración → Privacidad → Cámara), "
                                 "o elige otro dispositivo.")

    def _on_frame(self, frame):
        img = frame.toImage()
        if img.isNull():
            return
        first = self.last_image is None
        self.last_image = img
        if first:                       # primer cuadro: ahora sí se puede capturar
            self.watchdog.stop()
            self._refresh_ui()
        if self.stack.currentIndex() == 0:
            self.preview.setPixmap(QPixmap.fromImage(img).scaled(
                self.preview.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation))

    # ------------------------------------------------------------------ flujo
    def _default_code(self):
        return self.session.next_code()

    def _refresh_ui(self):
        reviewing = self.step >= len(self.faces)
        self.stack.setCurrentIndex(1 if reviewing else 0)
        if self.fixed is not None:
            self.code.setText(self.fixed)
        elif not self.code.text():
            self.code.setText(self._default_code())
        total = len(self.faces) + 1
        if reviewing:
            self.lbl_step.setText(f"Paso {total} de {total} · Revisar y guardar")
        else:
            face = self.faces[self.step]
            self.lbl_step.setText(f"Paso {self.step + 1} de {total} · {FACE_NAME[face]}")
            self.btn_capture.setText(f"Capturar {FACE_NAME[face]}")
        self.btn_capture.setVisible(not reviewing)
        self.btn_capture.setEnabled(self.last_image is not None)
        self.btn_save.setVisible(reviewing)
        self.btn_repeat.setVisible(reviewing)
        self.combo.setEnabled(not reviewing)
        self.lbl_count.setText(f"Capturadas en esta sesión: <b>{len(self.saved_codes)}</b>")
        self.btn_undo.setEnabled(bool(self.saved_codes))

    def _capture(self):
        if self.last_image is None:
            return
        face = self.faces[self.step]
        self.shots[face] = self.last_image.copy()
        self.step += 1
        if self.step >= len(self.faces):
            for f, lab in self.thumbs.items():
                if f in self.shots:
                    lab.setPixmap(QPixmap.fromImage(self.shots[f]).scaled(
                        260, 330, Qt.KeepAspectRatio, Qt.SmoothTransformation))
                else:
                    lab.setPixmap(QPixmap())
                    lab.setText("—")
        self._refresh_ui()

    def _repeat(self):
        self.step, self.shots = 0, {}
        self.lbl_dup.setVisible(False)
        self._refresh_ui()

    def _clean_code(self):
        return INVALID.sub("", self.code.text()).strip()

    def _save(self):
        code = self._clean_code()
        if not code:
            return self._warn("Escribe un código para la vaina.")
        self.session.run_dir.mkdir(parents=True, exist_ok=True)
        paths = {f: self.session.run_dir / f"{code}-{f}.jpg" for f in self.faces}
        if self.fixed is None and self.session.has_code(code):
            return self._warn("Ese código ya está en el listado actual. Elige otro.")
        for f, p in paths.items():
            self.shots[f].save(str(p), "JPG", 95)
        if self.fixed is not None:
            self.captured_paths = paths
            return self.accept()
        added = self.session.add_entries({code: paths}, src="camara", batch=self.batch)
        if self.batch is None and added:
            self.batch = added[0].batch
        self.saved_codes.append(code)
        self._ask_next(code)

    def _warn(self, text):
        self.lbl_dup.setText(text)
        self.lbl_dup.setVisible(True)

    def _ask_next(self, code):
        box = QMessageBox(self)
        box.setWindowTitle("Vaina guardada")
        box.setText(f"<b>Vaina {code} guardada</b>")
        box.setInformativeText(f"Capturadas en esta sesión: {len(self.saved_codes)}. ¿Qué deseas hacer?")
        again = box.addButton("Capturar otra muestra", QMessageBox.ActionRole)
        cont = box.addButton("Continuar", QMessageBox.AcceptRole)
        box.exec()
        self.step, self.shots = 0, {}
        self.code.setText("")
        if box.clickedButton() is cont:
            self.continued = True
            self.accept()
        else:
            self._refresh_ui()

    def _undo(self):
        if self.saved_codes:
            self.session.remove([self.saved_codes.pop()], delete_photos=True)
            self.code.setText("")
            self._refresh_ui()

    def done(self, r):
        if self.camera is not None:
            self.camera.stop()
        super().done(r)
