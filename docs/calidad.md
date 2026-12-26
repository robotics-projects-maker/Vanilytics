# Evaluación de calidad A/B/C

El grado combina cuatro parámetros medidos en las dos caras de la vaina (frontal F y posterior P, promediadas):

| Parámetro | Símbolo | Mejor | Ideal | Límite |
|---|---|---|---|---|
| % de daño superficial | D | menos | 0,6 % | 2,0 % |
| Largo (arco del eje) | ℓ | más | 14 cm | 9 cm |
| Curvatura global | c | menos | 20° | 60° |
| Diámetro medio | w | más | 8 mm | 5 mm |

**Puntaje por parámetro** (rampa lineal, de 0 a 1): `s = 1` en el ideal, `s = 0` en el límite.

**Puntaje total**: `S = 0,35·s_D + 0,25·s_ℓ + 0,25·s_c + 0,15·s_w`

**Reglas** (en este orden):
1. Vaina enrollada (arco / cuerda > 1,3) → **C**.
2. D > 0,9 · corte B (1,8 %) → **C**.
3. **A** si D ≤ 0,9 · corte A (0,54 %), s_ℓ, s_c y s_w ≥ 0,5 y S ≥ 0,85.
4. **B** si S ≥ 0,60.
5. En otro caso → **C**.

Si faltan las medidas de forma (foto sin escala conocida o sin eje), el grado se decide solo por D con los cortes A/B y la banda conservadora del 10 %.

> **Todos los valores son PROVISIONALES.** Se ajustaron con 40 vainas fotografiadas con celular (centímetros estimados). Deben recalibrarse con la cámara a altura fija y con el criterio de un especialista. Se cambian en `vanilla/config.py` (`q_*`, `coil_ratio_max`, `cut_A_max`, `cut_B_max`); con `quality_use_geometry=False` el grado vuelve a depender solo del daño.

## Largo: arco y cuerda
La **cuerda** es la recta de punta a punta; el **arco** es la longitud medida a lo largo del eje. En una vaina curva el arco es mayor. La razón arco/cuerda no depende de la escala y sirve para detectar vainas enrolladas.

## Resultado con las 40 vainas de prueba
Solo por daño: 9 A / 24 B / 7 C. Con la fórmula: 7 A / 20 B / 13 C (las 6 vainas que cambian pasan a C; 35MS y 37MS eran A con poco daño pero muy enrolladas).
