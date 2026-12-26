"""Parámetros ajustables del inspector de vainas de vainilla.

Todos los valores marcados como PROVISIONAL deben calibrarse con la
distribución real de datos y la revisión de un especialista.
"""
from dataclasses import dataclass


@dataclass
class Config:
    # ---------------- Segmentación de la vaina ----------------
    blur_ksize: int = 5               # suavizado previo al umbral de Otsu (impar)
    min_piece_area: int = 150         # área mínima (px) de un fragmento para considerarlo
    link_distance: int = 120          # un fragmento se une a la vaina si está a <= px del mayor
    hole_max_area: int = 1500         # huecos internos <= px se rellenan (lesiones pálidas)

    # ---------------- Exclusión de cinta de identificación ----------------
    tape_hole_max_area: int = 30000   # hueco interno entre hole_max_area y esto = etiqueta/cinta
    tape_close_ksize: int = 201       # cierre para detectar el puente entre fragmentos
    tape_open_ksize: int = 25         # apertura que descarta cuñas delgadas (no son cinta)
    tape_max_area: int = 25000        # un puente mayor que esto es un relleno, no cinta
    tape_band_max_area: int = 8000    # fragmentos < px junto al puente = bandas grises de la cinta
    tape_box_pad: int = 10            # holgura de la caja de bandas
    tape_margin_px: int = 50          # margen que se excluye alrededor de la cinta (reflejos del borde de la película)

    # ---------------- Exclusión de pedúnculo / restos ajenos ----------------
    foreign_chroma_min: float = 8.0   # croma suavizado mínimo (la piel ronda 3; el pedúnculo 10-20)
    foreign_l_min: float = 18.0       # L* suavizado mínimo (los restos son más claros que la piel ~10)
    foreign_min_area: int = 800       # área mínima (px) para considerarlo resto ajeno
    foreign_bg_frac: float = 0.35     # fracción mínima del contorno que limita con el fondo (sobresale)
    foreign_max_pod_frac: float = 0.5  # una zona que cubre más de esta fracción de la vaina ES la vaina (verde sin curar), no un resto
    foreign_search_px: int = 60       # solo se buscan restos a <= px de la vaina
    foreign_margin_px: int = 15       # margen que se excluye alrededor del resto

    # ---------------- Detección de defectos ----------------
    edge_px: int = 3                  # franja de borde sin evaluar (artefacto de antialiasing)
    profile_max_dist: int = 30        # distancia al borde (px) hasta la que se modela el perfil transversal
    texture_sigma: float = 2.0        # suaviza el rugoso natural (arrugas) de la piel
    baseline_sigma: float = 20.0      # escala del color "local esperado" de la vaina
    mad_k: float = 3.5                # umbral robusto: mediana + k * 1.4826 * MAD
    delta_e_floor: float = 5.0        # piso absoluto de ΔE (una vaina sana no marca defectos)
    min_blob_px: int = 25             # tamaño mínimo de una mancha para contarla
    glare_edge_dist: float = 16.0     # manchas alargadas pegadas al borde (< px) = reflejo, no daño
    glare_elongation: float = 3.0     # relación largo/ancho mínima para considerarlo reflejo

    # ---------------- Grado por % de daño (PROVISIONAL) ----------------
    cut_A_max: float = 0.6            # % daño <= este valor -> A
    cut_B_max: float = 2.0            # % daño <= este valor -> B; mayor -> C
    ambiguity_band: float = 0.10      # si el % está a menos de 10 % relativo bajo un corte,
                                      # se asigna el grado inferior (regla conservadora)

    # ---------------- Grado multiparámetro (PROVISIONAL) ----------------
    # Puntaje por parámetro entre 0 (límite malo) y 1 (ideal), con rampa lineal entre ambos valores (ideal, límite):
    # S = w_D·s_D + w_ℓ·s_ℓ + w_c·s_c + w_w·s_w.  D usa los cortes A/B de arriba como (ideal, límite).
    # Se calibraron con 40 vainas fotografiadas con celular (cm estimados): REVISAR con la cámara a 29 cm y con el
    # criterio del especialista.
    quality_use_geometry: bool = True  # False: el grado vuelve a depender solo del % de daño
    q_length_cm: tuple = (14.0, 9.0)   # largo (ARCO de la vaina): ideal, límite (más es mejor)
    q_curv_deg: tuple = (20.0, 60.0)   # curvatura global: ideal, límite (menos es mejor)
    q_width_mm: tuple = (8.0, 5.0)     # diámetro medio: ideal, límite (más es mejor)
    q_weights: tuple = (0.35, 0.25, 0.25, 0.15)   # pesos de (daño, largo, curvatura, diámetro)
    q_gate: float = 0.5                # para ser A, largo, curvatura y diámetro deben puntuar >= esto
    q_score_A: float = 0.85            # puntaje mínimo para A
    q_score_B: float = 0.60            # puntaje mínimo para B (menos -> C)
    coil_ratio_max: float = 1.3        # razón arco/cuerda mayor -> vaina enrollada -> C directo (no depende de la escala)

    # ---------------- Geometría (PROVISIONAL) ----------------
    # Escalas píxel→cm: (ancho, alto, altura_cámara_cm, px_por_cm, estimada). Se elige la que coincide con la
    # resolución de la imagen (en cualquier orientación) y con ``camera_height_cm`` (None = sirve cualquier altura).
    # Si ninguna coincide, las medidas quedan en px.
    #  - 1920×1080 a 29 cm: 89.6 px/cm (regla, 4 fotos con la misma lectura; el cuadrado de 5 cm da ~1–2 % más).
    #  - 1920×1080 a 22 cm: 122 px/cm (regla, 4 fotos: 121–123 px/cm; ±2 %).
    #  - 1204×1600 (celular en soporte): ESTIMADA (~60 px/cm, ±10–15 %) a partir del largo y ancho típicos de
    #    las vainas; reemplazar con una foto de calibración (regla + cuadrado) y poner estimada=False.
    camera_height_cm: float = 29.0    # altura actual de la cámara (lente–superficie); cámbiala si mueves la cámara
    scales: tuple = ((1920, 1080, 29.0, 89.6, False), (1920, 1080, 22.0, 122.0, False),
                     (1204, 1600, None, 60.0, True))
    geo_diff_alert_pct: float = 8.0   # diferencia relativa de longitud entre caras que activa el aviso
                                      # (con 40 vainas: mediana 3.6 %, p90 8.7 %)
    geo_curv_alert_deg: float = 15.0  # diferencia ABSOLUTA de la curvatura global entre caras (grados). Con 40 vainas: mediana 5.8, p90 19; AJUSTAR
    geo_width_alert_pct: float = 25.0 # diferencia relativa de ancho entre caras. Con 40 vainas: mediana 7, p90 26; AJUSTAR
