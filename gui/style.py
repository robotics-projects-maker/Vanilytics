"""Colores, fuentes y hoja de estilo (tema claro/oscuro según el sistema)."""
from PySide6.QtGui import QColor, QFont, QPalette

FONT_FAMILIES = ["Century Gothic", "Segoe UI", "Arial", "Helvetica", "sans-serif"]

THEMES = {
    "light": dict(
        window="#EDEBE6", bar="#F8F7F4", base="#FFFFFF", ink="#1F1E1B", muted="#5B574E", disabled="#9A968C",
        border="#D6D2C9", border2="#B9B5AB", line="#E5E2DB", hover="#F4F2EC", header="#F1EFEA", track="#E0DDD4",
        green="#1F5F4A", on_green="#FFFFFF", prim_off="#A9B8B1", sel="#DCE9E4", new_row="#FFF0B8",
        danger_b="#C9A29E", danger_off="#C4A9A5", destr="#A32A20", note="#F1EFEA", preview="#E6E3DA",
        warn_bg="#F6D3D0", link="#1F5F4A",
        gA_bg="#D5EBD6", gA_fg="#1B4D1E", gB_bg="#FBE3C2", gB_fg="#6B3F05", gC_bg="#F6D3D0", gC_fg="#7A1F18",
        grade_fg_C="#7A1F18"),
    "dark": dict(
        window="#1E1F22", bar="#26272B", base="#2B2D31", ink="#ECEAE4", muted="#B3AFA5", disabled="#7C786F",
        border="#44464B", border2="#5A5C62", line="#383A3F", hover="#36383D", header="#303237", track="#3C3E43",
        green="#3E9477", on_green="#FFFFFF", prim_off="#3B5249", sel="#34504A", new_row="#5A4C1C",
        danger_b="#8A5550", danger_off="#6E5350", destr="#C0392B", note="#303237", preview="#34363B",
        warn_bg="#5A2B28", link="#6FC2A5",
        gA_bg="#244A29", gA_fg="#BFE6C3", gB_bg="#5A3F17", gB_fg="#F6D9A8", gC_bg="#5A2B28", gC_fg="#F4C2BD",
        grade_fg_C="#F4C2BD"),
}
T = dict(THEMES["light"])            # tokens del tema activo (se actualizan in situ)
GRADE_BG = {}
GRADE_FG = {}
_listeners = []
THEME_LABELS = {"light": "Claro", "dark": "Oscuro", "auto": "Automático"}
_pref = {"value": "auto"}               # preferencia del usuario: auto | light | dark


def get_preference() -> str:
    return _pref["value"]


def load_preference() -> str:
    """Lee la preferencia guardada (por defecto, automático)."""
    from PySide6.QtCore import QSettings
    v = str(QSettings("InspectorVainilla", "GUI").value("theme", "auto"))
    _pref["value"] = v if v in THEME_LABELS else "auto"
    return _pref["value"]


def set_preference(app, value: str):
    """Guarda la preferencia y la aplica de inmediato."""
    from PySide6.QtCore import QSettings
    _pref["value"] = value if value in THEME_LABELS else "auto"
    QSettings("InspectorVainilla", "GUI").setValue("theme", _pref["value"])
    apply_theme(app)


def _set_tokens(mode):
    T.clear()
    T.update(THEMES[mode])
    T["mode"] = mode
    for g in "ABC":
        GRADE_BG[g] = T[f"g{g}_bg"]
        GRADE_FG[g] = T[f"g{g}_fg"]


_set_tokens("light")


def app_font(size=10) -> QFont:
    f = QFont()
    f.setFamilies(FONT_FAMILIES)
    f.setPointSize(size)
    return f


def system_mode(app) -> str:
    """'dark' o 'light' según el esquema de color del sistema operativo."""
    try:
        from PySide6.QtCore import Qt
        cs = app.styleHints().colorScheme()
        if cs == Qt.ColorScheme.Dark:
            return "dark"
        if cs == Qt.ColorScheme.Light:
            return "light"
    except Exception:                                       # noqa: BLE001
        pass
    return "dark" if app.palette().color(QPalette.Window).lightness() < 128 else "light"


def on_theme_change(callback):
    """Registra una función que se llama cuando cambia el tema."""
    _listeners.append(callback)


def apply_theme(app, mode=None):
    """Aplica el tema (por defecto, el del sistema) y se mantiene sincronizado si el sistema cambia."""
    app.setStyle("Fusion")
    try:                          # Qt >= 6.8: la barra de título también sigue el tema elegido
        from PySide6.QtCore import Qt
        cs = Qt.ColorScheme
        app.styleHints().setColorScheme({"auto": cs.Unknown, "light": cs.Light, "dark": cs.Dark}[_pref["value"]])
    except Exception:             # noqa: BLE001
        pass
    mode = mode or (system_mode(app) if _pref["value"] == "auto" else _pref["value"])
    _set_tokens(mode)
    pal = QPalette()
    for role, key in [(QPalette.Window, "window"), (QPalette.WindowText, "ink"), (QPalette.Base, "base"),
                      (QPalette.AlternateBase, "base"), (QPalette.Text, "ink"), (QPalette.Button, "base"),
                      (QPalette.ButtonText, "ink"), (QPalette.ToolTipBase, "base"), (QPalette.ToolTipText, "ink"),
                      (QPalette.Highlight, "sel"), (QPalette.HighlightedText, "ink"),
                      (QPalette.PlaceholderText, "muted"), (QPalette.Link, "link")]:
        pal.setColor(role, QColor(T[key]))
    for role in (QPalette.WindowText, QPalette.Text, QPalette.ButtonText):
        pal.setColor(QPalette.Disabled, role, QColor(T["disabled"]))
    app.setPalette(pal)
    app.setStyleSheet(build_stylesheet())
    if not getattr(app, "_theme_hooked", False):
        app._theme_hooked = True
        try:
            app.styleHints().colorSchemeChanged.connect(lambda *_: apply_theme(app))
        except Exception:                                   # noqa: BLE001
            pass
    for cb in list(_listeners):
        try:
            cb()
        except RuntimeError:                                # ventana ya destruida
            _listeners.remove(cb)


def build_stylesheet():
    t = T
    return f"""
QWidget {{ color: {t['ink']}; }}
QDialog, QMessageBox {{ background: {t['window']}; }}
QToolTip {{ background: {t['base']}; color: {t['ink']}; border: 1px solid {t['border2']}; }}
QComboBox QAbstractItemView {{ background: {t['base']}; color: {t['ink']}; selection-background-color: {t['sel']};
                              selection-color: {t['ink']}; }}
QCheckBox {{ color: {t['ink']}; }}
QScrollArea {{ background: transparent; }}
QMainWindow, QDialog {{ background: {t['window']}; }}
QFrame#toolbar, QFrame#statusbar {{ background: {t['bar']}; border: 0; }}
QFrame#toolbar {{ border-bottom: 1px solid {t['border']}; }}
QFrame#statusbar {{ border-top: 1px solid {t['border']}; }}
QFrame#panel {{ background: {t['base']}; border: 1px solid {t['border']}; border-radius: 8px; }}
QFrame#sep {{ background: {t['line']}; max-height: 1px; min-height: 1px; border: 0; }}
QPushButton {{ background: {t['base']}; border: 1px solid {t['border2']}; border-radius: 6px; padding: 6px 14px; color: {t['ink']}; }}
QPushButton:hover {{ background: {t['hover']}; }}
QPushButton:disabled {{ color: {t['disabled']}; background: {t['hover']}; border-color: {t['border']}; }}
QPushButton#primary {{ background: {t['green']}; color: {t['on_green']}; border: 0; font-weight: 600; padding: 7px 18px; }}
QPushButton#primary:disabled {{ background: {t['prim_off']}; }}
QPushButton#danger {{ color: {t['grade_fg_C']}; border-color: {t['danger_b']}; }}
QPushButton#danger:disabled {{ color: {t['danger_off']}; }}
QPushButton#destructive {{ background: {t['destr']}; color: {t['on_green']}; border: 0; font-weight: 600; }}
QPushButton#filter {{ padding: 3px 9px; border-radius: 5px; min-width: 34px; }}
QPushButton#icon {{ padding: 0; min-width: 0; }}
QPushButton#filter:checked {{ background: {t['green']}; color: {t['on_green']}; border-color: {t['green']}; }}
QPushButton#link {{ border: 0; background: transparent; color: {t['green']}; text-decoration: underline; padding: 2px 6px; }}
QLineEdit {{ background: {t['base']}; border: 1px solid {t['border2']}; border-radius: 6px; padding: 5px 8px; }}
QComboBox {{ background: {t['base']}; border: 1px solid {t['border2']}; border-radius: 6px; padding: 5px 8px; }}
QTableWidget {{ background: {t['base']}; border: 0; gridline-color: transparent; selection-background-color: {t['sel']};
               selection-color: {t['ink']}; alternate-background-color: {t['base']}; }}
QHeaderView::section {{ background: {t['header']}; color: {t['muted']}; border: 0; padding: 6px 4px; font-weight: 600; }}
QListWidget {{ border: 1px solid {t['line']}; border-radius: 6px; background: {t['base']}; }}
QListWidget::item {{ padding: 7px 8px; border-bottom: 1px solid {t['header']}; }}
QListWidget::item:selected {{ background: {t['sel']}; color: {t['ink']}; }}
QTabWidget::pane {{ border: 0; border-top: 1px solid {t['line']}; }}
QTabBar::tab {{ background: transparent; padding: 8px 16px; color: {t['muted']}; border: 1px solid transparent; }}
QTabBar::tab:selected {{ background: {t['base']}; color: {t['ink']}; font-weight: 600; border: 1px solid {t['border']};
                        border-bottom: 1px solid {t['base']}; border-top-left-radius: 6px; border-top-right-radius: 6px; }}
QProgressBar {{ border: 0; background: {t['track']}; border-radius: 3px; max-height: 6px; min-height: 6px; }}
QProgressBar::chunk {{ background: {t['green']}; border-radius: 3px; }}
QLabel#muted {{ color: {t['muted']}; }}
"""
