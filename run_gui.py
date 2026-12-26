"""Inspector de Vainilla (interfaz de escritorio, PySide6).

Uso:  python run_gui.py
"""
import sys

from PySide6.QtWidgets import QApplication

from gui.main_window import MainWindow
from gui.style import app_font, apply_theme, load_preference


def main():
    app = QApplication(sys.argv)
    app.setApplicationName("Inspector de Vainilla")
    app.setFont(app_font())
    load_preference()           # tema guardado (por defecto: automático, sigue al sistema)
    apply_theme(app)
    win = MainWindow()
    win.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
