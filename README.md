# Vanilytics

Prototipo de bajo costo para la **detección automática de defectos superficiales en vainas de vainilla** con visión artificial clásica (sin redes neuronales): segmentación de la vaina, detección de manchas por color en CIELAB, medidas de geometría y clasificación en grados **A / B / C**.

Incluye la aplicación de escritorio **Inspector de Vainilla** (PySide6) y el módulo `vanilla` para usarlo desde Python o la línea de comandos.

## Resultados

![Interfaz del Inspector de Vainilla](docs/img/interfaz.png)

Una vaina representativa de cada clase (rojo: defecto detectado; azul: cinta de identificación excluida). Fotos de 40 vainas de prueba.

| Grado A | Grado B | Grado C (enrollada) | Grado C (daño alto) |
|:---:|:---:|:---:|:---:|
| <img src="docs/img/grado_A.jpg" width="220"> | <img src="docs/img/grado_B.jpg" width="220"> | <img src="docs/img/grado_C_enrollada.jpg" width="220"> | <img src="docs/img/grado_C_dano.jpg" width="220"> |
| **30MS** · daño 0,17 % · larga, delgada y casi recta | **11MS** · daño 1,14 % · forma buena, daño intermedio | **1MS** · daño 1,04 % · arco/cuerda 1,65: va a C por forma | **29MS** · daño 3,47 % · forma normal, daño alto |

Con las 40 vainas de prueba: 7 A, 20 B y 13 C (solo por daño serían 9, 24 y 7).

## Qué hace
- Analiza dos fotos por vaina: `<código>-F` (frontal) y `<código>-P` (posterior), p. ej. `12MS-F.jpg`, `12MS-P.jpg`.
- Calcula el **% de daño** por cara y combinado, y el número de defectos.
- Mide **largo (cuerda y arco), diámetro y curvatura** (en cm si la resolución tiene escala conocida).
- Asigna el **grado A/B/C** con un puntaje multiparámetro (ver [docs/calidad.md](docs/calidad.md)).
- Exporta CSV/JSON, imágenes anotadas y tomas combinadas por grado.
- Captura con una o dos cámaras USB desde la propia aplicación.

> Los parámetros de grado y la escala píxel→cm son **provisionales**: deben calibrarse con tus propias tomas y con el criterio de un especialista.

## Instalación
Requiere Python 3.10 o superior.

```bash
git clone https://github.com/robotics-projects-maker/Vanilytics.git
cd Vanilytics
python -m venv .venv
.venv\Scripts\activate          # Windows   (Linux/macOS: source .venv/bin/activate)
pip install -r requirements.txt
```

## Uso
Aplicación de escritorio:
```bash
python run_gui.py
```

Línea de comandos:
```bash
python main.py --input data/input --output data/output
python main.py --input foto.jpg --output data/output
python main.py --help
```

Desde Python:
```python
from vanilla import Config, analyze_pods
caras, vainas = analyze_pods("data/input", Config())
print(vainas[0]["codigo"], vainas[0]["pct_dano_combinado"], vainas[0]["grado"])
```

## Versión portable para Windows
En la sección **Releases** hay un `.zip` con Python y las bibliotecas incluidas: se descomprime y se ejecuta `InspectorDeVainilla.exe`, sin instalar nada.

## Estructura
| Ruta | Función |
|---|---|
| `vanilla/config.py` | Todos los parámetros (segmentación, defectos, grado, escala) |
| `vanilla/segmentation.py` | Segmentación de la vaina (Otsu en L*) |
| `vanilla/defects.py` | Detección de defectos (ΔE en CIELAB, umbral robusto por vaina) |
| `vanilla/geometry.py` | Eje, largo (cuerda/arco), diámetros y curvatura |
| `vanilla/grading.py` | Grado A/B/C (`ThresholdGrader`, reemplazable) |
| `vanilla/pairing.py` | Une las caras F/P y calcula el resultado por vaina |
| `vanilla/batch.py`, `report.py` | Procesamiento por carpeta y exportación |
| `gui/` | Aplicación de escritorio |
| `tests/` | Pruebas (`python -m pytest tests`) |

## Pruebas
```bash
pip install -r requirements-dev.txt
QT_QPA_PLATFORM=offscreen python -m pytest -q tests      # en Windows: set QT_QPA_PLATFORM=offscreen
```

## Limitaciones conocidas
- Parámetros calibrados con 40 vainas fotografiadas con celular sobre fondo claro; el prototipo con cámaras fijas requiere recalibrar iluminación, escala y cortes.
- La cinta de identificación y el pedúnculo pueden dejar falsos positivos en algunos casos.
- Los cm de fotos de 1204×1600 son estimados; con 1920×1080 a 29 cm la escala es 89,6 px/cm (medida con regla).

## Licencia
[MIT](LICENSE).
