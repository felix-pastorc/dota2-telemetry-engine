import re

from core.stats import _formatear_segundos_mmss, _parsear_tiempo_mmss_o_seg

_VALORES_UI_ETAPA_TORNEO = {
    "etapa del torneo",
    "seleccionar etapa",
    "tournament stage",
    "select stage",
    "стадия турнира",
    "выберите стадию",
}

_CLAVES_PROHIBIDAS_CIEGO_SUBSTR = (
    "win_chance", "winchance", "odds", "cuota", "bookmaker",
    "first_blood", "firstblood", "implied", "devig", "moneyline", "favorite",
)


def _es_valor_etapa_torneo_ui(val):
    if not isinstance(val, str):
        return False
    limpio = re.sub(r"\s+", " ", val).strip().rstrip(":").lower()
    return bool(limpio) and limpio in _VALORES_UI_ETAPA_TORNEO


def es_diccionario_traduccion_ui(d):
    if not isinstance(d, dict):
        return False
    claves_ui = {
        "notFoundText", "cols", "filter", "placeholder", "emptyText", "label", "aboutItemsTitle",
        "blockTitle", "blockTitle2", "acronyms", "noData", "noData2", "noData3",
        "roshanPhaseNumber", "chartGold", "chartExp", "has_buyback", "no_buyback", "last_hits_denies",
        "MatchPlayerStatistics", "MatchStatistics", "ArchiveSbFilter", "SinglePageNavbar",
        "PastGamesH2H", "DraftBot", "DraftBotAnalytics", "GameItemInfo", "Breadcrumbs",
        "chartTime", "chartScore", "chartWinChance", "tournament-stage",
    }
    if any(k in d for k in claves_ui):
        return True
    if d.get("title") in ["Logros del equipo", "Team achievements", "Achievements"]:
        return True
    if _es_valor_etapa_torneo_ui(d.get("tournament_stage")) and "team_radiant" not in d and "picks" not in d:
        return True
    if isinstance(d.get("players"), str) and d.get("players").strip():
        return True
    for k_stat in ("kills", "deaths", "assists", "networth", "xp", "xpm", "gpm"):
        val_s = d.get(k_stat)
        if isinstance(val_s, str):
            s_limpio = val_s.strip()
            if s_limpio and not re.fullmatch(r"-?\d+(?:\.\d+)?", s_limpio):
                return True
    return False


def _a_numero_si_valido(val):
    if val is None or isinstance(val, bool):
        return None
    if isinstance(val, (int, float)):
        return float(val)
    if isinstance(val, str):
        s = val.strip()
        if s and re.fullmatch(r"-?\d+(?:\.\d+)?", s):
            return float(s)
    return None


def _safe_int_cs(val, default=0):
    if val is None or isinstance(val, bool):
        return default
    if isinstance(val, (int, float)):
        return int(round(val))
    if isinstance(val, str):
        s = val.strip()
        if re.fullmatch(r"-?\d+(?:\.\d+)?", s):
            return int(round(float(s)))
    return default


def _sanitizar_sin_cuotas_ni_win_chance(obj):
    """Copia recursivamente estructuras descartando cualquier campo de cuotas o win_chance."""
    if isinstance(obj, dict):
        limpio = {}
        for k, v in obj.items():
            k_low = str(k).lower()
            if any(sub in k_low for sub in _CLAVES_PROHIBIDAS_CIEGO_SUBSTR):
                continue
            limpio[k] = _sanitizar_sin_cuotas_ni_win_chance(v)
        return limpio
    if isinstance(obj, list):
        return [_sanitizar_sin_cuotas_ni_win_chance(it) for it in obj]
    return obj


def _extraer_serie_grafico_xp_recursivo(raiz):
    """
    Busca recursivamente series temporales de gráfico con `{timeSeconds, networth, xpm/xp, ...}`
    descartando `win_chance` y devolviendo la lista más rica con datos de XP/XPM.
    """
    mejor_serie = None
    mejor_puntaje = (-1, -1)

    xp_keys = ("xp", "xpm", "experience", "exp", "xp_diff", "exp_diff")

    def _recorrer(obj):
        nonlocal mejor_serie, mejor_puntaje
        if isinstance(obj, list):
            if len(obj) >= 2 and all(isinstance(x, dict) for x in obj[:min(len(obj), 10)]):
                puntos_validos = 0
                puntos_xp_nonzero = 0
                for x in obj:
                    if not isinstance(x, dict):
                        continue
                    t_val = x.get("timeSeconds") if x.get("timeSeconds") is not None else x.get("time")
                    has_t = isinstance(t_val, (int, float)) and not isinstance(t_val, bool)
                    has_xp = any(k_xp in x for k_xp in xp_keys)
                    if has_t and has_xp:
                        puntos_validos += 1
                        xp_v = None
                        for k_xp in xp_keys:
                            cand_xp = x.get(k_xp)
                            if cand_xp is not None:
                                xp_v = cand_xp
                                break
                        if isinstance(xp_v, (int, float)) and not isinstance(xp_v, bool) and xp_v != 0:
                            puntos_xp_nonzero += 1
                if puntos_validos >= 2:
                    puntaje = (puntos_xp_nonzero, puntos_validos)
                    if puntaje > mejor_puntaje:
                        mejor_puntaje = puntaje
                        mejor_serie = [_sanitizar_sin_cuotas_ni_win_chance(x) for x in obj if isinstance(x, dict)]
            for it in obj:
                if isinstance(it, (dict, list)):
                    _recorrer(it)
        elif isinstance(obj, dict):
            for v in obj.values():
                if isinstance(v, (dict, list)):
                    _recorrer(v)

    _recorrer(raiz)
    return mejor_serie


def obtener_segundos_reloj_cyberscore(match):
    """Extrae el reloj de partida en segundos desde CyberScore si hay juego iniciado o en curso."""
    if not isinstance(match, dict):
        return None

    status = str(match.get("status") or "").strip().lower()
    en_vivo = status in ("online", "pause", "pause_in_match")
    gt = match.get("game_time")
    if isinstance(gt, (int, float)) and not isinstance(gt, bool) and gt != 0:
        return int(gt)

    nw_raw = match.get("networth")
    if isinstance(nw_raw, list) and len(nw_raw) > 0:
        ultimo_nw = nw_raw[-1]
        if isinstance(ultimo_nw, dict):
            t_nw_raw = (
                ultimo_nw.get("timeSeconds")
                if isinstance(ultimo_nw.get("timeSeconds"), (int, float)) and not isinstance(ultimo_nw.get("timeSeconds"), bool)
                else ultimo_nw.get("time")
            )
            t_nw = _parsear_tiempo_mmss_o_seg(t_nw_raw)
            if t_nw is not None and (t_nw != 0 or en_vivo):
                return int(t_nw)

    fallback = match.get("__fallback_dom__") or {}
    tiempos_dom = fallback.get("posibles_tiempos") or []
    if en_vivo and tiempos_dom:
        m_t = re.search(r"(-?)(\d+):(\d{2})", str(tiempos_dom[0]))
        if m_t:
            seg = (int(m_t.group(2)) * 60) + int(m_t.group(3))
            return -seg if m_t.group(1) == "-" else seg

    if en_vivo and isinstance(gt, (int, float)) and not isinstance(gt, bool):
        return int(gt)
    return None


def formatear_tiempo_y_fase(match):
    segundos_totales = obtener_segundos_reloj_cyberscore(match)

    if segundos_totales is not None:
        es_negativo = segundos_totales < 0
        seg_abs = abs(segundos_totales)
        minutos = seg_abs // 60
        segundos = seg_abs % 60
        prefijo = "-" if es_negativo else ""
        t_str = f"{prefijo}{minutos}:{segundos:02d}"

        if es_negativo:
            fase = "Pre-partida / Salida a Runas (< 0:00)"
        elif minutos < 12:
            fase = "Early Game / Fase de Líneas (0 - 12 min)"
        elif minutos < 28:
            fase = "Mid Game / Rotaciones y Objetivos (12 - 28 min)"
        elif minutos < 42:
            fase = "Late Game / High Ground y Roshan (28 - 42 min)"
        else:
            fase = "Ultra Late Game / Partida crítica (> 42 min)"
        return t_str, fase

    return "0:00 (En fase de Draft / Pre-inicio)", "Pre-Game / Draft"


def clasificar_magnitud_ventaja_oro(abs_nw):
    """Clasifica la magnitud textual de una ventaja absoluta de oro."""
    if abs_nw < 2000:
        return "Partida pareja / Ventaja mínima (< 2k)"
    if abs_nw < 6000:
        return "Ventaja ligera (2k - 6k)"
    if abs_nw < 12000:
        return "Ventaja moderada-clara (6k - 12k)"
    return "Ventaja dominante / Snowball (> 12k)"


def _analizar_curva_diferencial(serie_raw, nombre_rad, nombre_dire, sufijo_metrica="de oro"):
    """Analiza una serie temporal de ventaja (oro o XP) desde perspectiva Radiant."""
    diff_actual = None
    last_time_sec = None
    trend_3m = "Sin datos de tendencia"
    trend_5m = "Sin datos de tendencia"
    trend_3m_diff = None
    trend_5m_diff = None
    checkpoints = {}
    peak_radiant = None
    peak_dire = None

    if isinstance(serie_raw, list) and len(serie_raw) > 0:
        puntos = []
        for snap in serie_raw:
            if not isinstance(snap, dict):
                continue
            t_raw = (
                snap.get("timeSeconds")
                if isinstance(snap.get("timeSeconds"), (int, float)) and not isinstance(snap.get("timeSeconds"), bool)
                else snap.get("time")
            )
            t_sec = _parsear_tiempo_mmss_o_seg(t_raw)
            if t_sec is None:
                continue

            if "diff" in snap and isinstance(snap.get("diff"), (int, float)) and not isinstance(snap.get("diff"), bool):
                diff_val = int(round(snap["diff"]))
            elif "radiant" in snap and "dire" in snap:
                diff_val = int(round(float(snap.get("radiant") or 0) - float(snap.get("dire") or 0)))
            else:
                raw_v = snap.get("value")
                if raw_v is None and sufijo_metrica == "de oro":
                    raw_v = snap.get("networth")
                if raw_v is None:
                    continue
                val_raw = int(round(float(raw_v)))
                eq_lider = str(snap.get("team") or "").strip().lower()
                if val_raw < 0:
                    diff_val = val_raw
                elif eq_lider == "radiant":
                    diff_val = val_raw
                elif eq_lider == "dire":
                    diff_val = -val_raw
                else:
                    diff_val = val_raw
            puntos.append((t_sec, diff_val))

        if puntos:
            puntos.sort(key=lambda x: x[0])
            t_actual, diff_actual = puntos[-1]
            last_time_sec = t_actual

            def _calcular_tendencia(minutos_ventana):
                t_obj = t_actual - (minutos_ventana * 60)
                punto_prev = None
                for t_p, d_p in reversed(puntos):
                    if t_p <= t_obj:
                        punto_prev = d_p
                        break
                if punto_prev is None:
                    return "Sin datos de tendencia", None
                delta = diff_actual - punto_prev
                if delta > 500:
                    return f"📈 {nombre_rad} ganó +{delta:,} {sufijo_metrica} en los últimos {minutos_ventana} min", int(delta)
                if delta < -500:
                    return f"📈 {nombre_dire} ganó +{abs(delta):,} {sufijo_metrica} en los últimos {minutos_ventana} min", int(delta)
                return f"⚖️ Intercambio {sufijo_metrica} estable en los últimos {minutos_ventana} min", int(delta)

            trend_3m, trend_3m_diff = _calcular_tendencia(3)
            trend_5m, trend_5m_diff = _calcular_tendencia(5)

            for m_cp in (5, 10, 15, 20, 25, 30, 35, 40, 45, 50, 55, 60, 65, 70, 75):
                marca_seg = m_cp * 60
                if t_actual < marca_seg:
                    continue
                mejor_cp = None
                mejor_dist = 46
                for t_p, d_p in puntos:
                    dist = abs(t_p - marca_seg)
                    if dist <= 45 and dist < mejor_dist:
                        mejor_dist = dist
                        mejor_cp = d_p
                if mejor_cp is not None:
                    checkpoints[f"{m_cp}m"] = mejor_cp

            max_t, max_val = max(puntos, key=lambda x: (x[1], -x[0]))
            if max_val > 0:
                peak_radiant = {"diff": max_val, "time": _formatear_segundos_mmss(max_t)}

            min_t, min_val = min(puntos, key=lambda x: (x[1], x[0]))
            if min_val < 0:
                peak_dire = {"diff": min_val, "time": _formatear_segundos_mmss(min_t)}

    elif isinstance(serie_raw, (int, float)) and not isinstance(serie_raw, bool) and serie_raw != 0:
        diff_actual = int(round(serie_raw))

    return {
        "diff_actual": diff_actual,
        "last_time_sec": last_time_sec,
        "trend_3m": trend_3m,
        "trend_5m": trend_5m,
        "trend_3m_diff": trend_3m_diff,
        "trend_5m_diff": trend_5m_diff,
        "checkpoints": checkpoints,
        "peak_radiant": peak_radiant,
        "peak_dire": peak_dire,
    }


def formatear_ventaja_oro(match, nombre_rad, nombre_dire):
    curva = _analizar_curva_diferencial(match.get("networth"), nombre_rad, nombre_dire, sufijo_metrica="de oro")
    nw_diff = curva["diff_actual"]
    tendencia_str = curva["trend_3m"]

    if nw_diff is None:
        return {
            "diferencia_exacta_oro": None,
            "equipo_con_ventaja": None,
            "lectura_rapida": None,
            "magnitud_ventaja": None,
            "tendencia_ultimos_3_min": tendencia_str,
            "trend_3m": tendencia_str,
            "trend_5m": curva["trend_5m"],
            "trend_3m_diff": None,
            "trend_5m_diff": None,
            "checkpoints": curva["checkpoints"],
            "peak_radiant": curva["peak_radiant"],
            "peak_dire": curva["peak_dire"],
            "last_time_sec": None,
            "has_curve": False,
        }

    if nw_diff != 0:
        abs_nw = abs(nw_diff)
        equipo_ventaja = nombre_rad if nw_diff > 0 else nombre_dire
        return {
            "diferencia_exacta_oro": nw_diff,
            "equipo_con_ventaja": equipo_ventaja,
            "lectura_rapida": f"+{abs_nw:,} de oro a favor de {equipo_ventaja}",
            "magnitud_ventaja": clasificar_magnitud_ventaja_oro(abs_nw),
            "tendencia_ultimos_3_min": tendencia_str,
            "trend_3m": tendencia_str,
            "trend_5m": curva["trend_5m"],
            "trend_3m_diff": curva["trend_3m_diff"],
            "trend_5m_diff": curva["trend_5m_diff"],
            "checkpoints": curva["checkpoints"],
            "peak_radiant": curva["peak_radiant"],
            "peak_dire": curva["peak_dire"],
            "last_time_sec": curva["last_time_sec"],
            "has_curve": True,
        }

    return {
        "diferencia_exacta_oro": 0,
        "equipo_con_ventaja": "Empate",
        "lectura_rapida": "Empate de oro (0)",
        "magnitud_ventaja": "Neutral",
        "tendencia_ultimos_3_min": tendencia_str,
        "trend_3m": tendencia_str,
        "trend_5m": curva["trend_5m"],
        "trend_3m_diff": curva["trend_3m_diff"],
        "trend_5m_diff": curva["trend_5m_diff"],
        "checkpoints": curva["checkpoints"],
        "peak_radiant": curva["peak_radiant"],
        "peak_dire": curva["peak_dire"],
        "last_time_sec": curva["last_time_sec"],
        "has_curve": True,
    }


def _normalizar_serie_xp_grafico(serie_raw):
    """
    Convierte una serie temporal de gráfico `{timeSeconds, networth, xpm/xp, team}` a
    puntos `[{"time": seg, "diff": diff_xp}]`, ignorando `win_chance` y devolviendo None
    si todos los valores son 0.
    """
    if not isinstance(serie_raw, list) or not serie_raw:
        return None
    puntos_norm = []
    tiene_valor_no_cero = False
    for snap in serie_raw:
        if not isinstance(snap, dict):
            continue
        t_raw = (
            snap.get("timeSeconds")
            if isinstance(snap.get("timeSeconds"), (int, float)) and not isinstance(snap.get("timeSeconds"), bool)
            else snap.get("time")
        )
        t_sec = _parsear_tiempo_mmss_o_seg(t_raw)
        if t_sec is None:
            continue

        if "diff" in snap and isinstance(snap.get("diff"), (int, float)) and not isinstance(snap.get("diff"), bool):
            diff_xp = int(round(snap["diff"]))
        elif "radiant" in snap and "dire" in snap:
            diff_xp = int(round(float(snap.get("radiant") or 0) - float(snap.get("dire") or 0)))
        else:
            val_raw = None
            for k_val in ("xp", "xpm", "experience", "exp", "xp_diff", "exp_diff", "value"):
                v_cand = snap.get(k_val)
                if isinstance(v_cand, (int, float)) and not isinstance(v_cand, bool):
                    val_raw = float(v_cand)
                    break
            if val_raw is None:
                continue
            v_int = int(round(val_raw))
            eq = str(snap.get("team") or "").strip().lower()
            if v_int < 0:
                diff_xp = v_int
            elif eq == "dire":
                diff_xp = -v_int
            elif eq == "radiant":
                diff_xp = v_int
            else:
                diff_xp = v_int

        if diff_xp != 0:
            tiene_valor_no_cero = True
        puntos_norm.append({"time": t_sec, "diff": diff_xp})

    if not puntos_norm or not tiene_valor_no_cero:
        return None
    return puntos_norm


def _construir_xp_lead_desde_serie(serie_norm, nombre_rad, nombre_dire):
    """Construye el bloque `xp_lead` suprimiendo checkpoints/tendencias si <= 2 puntos son != 0."""
    if not serie_norm:
        return None
    curva = _analizar_curva_diferencial(serie_norm, nombre_rad, nombre_dire, sufijo_metrica="de XP")
    if curva["diff_actual"] is None:
        return None
    puntos_no_cero = sum(1 for p in serie_norm if _safe_int_cs(p.get("diff")) != 0)
    diff_xp = curva["diff_actual"]
    lider_xp = nombre_rad if diff_xp > 0 else (nombre_dire if diff_xp < 0 else "Empate")
    if puntos_no_cero <= 2:
        return {
            "radiant_diff": diff_xp,
            "leader": lider_xp,
            "trend_3m": "Sin datos de tendencia",
            "trend_5m": "Sin datos de tendencia",
            "checkpoints": {},
            "peak_radiant": curva["peak_radiant"],
            "peak_dire": curva["peak_dire"],
        }
    return {
        "radiant_diff": diff_xp,
        "leader": lider_xp,
        "trend_3m": curva["trend_3m"],
        "trend_5m": curva["trend_5m"],
        "checkpoints": curva["checkpoints"],
        "peak_radiant": curva["peak_radiant"],
        "peak_dire": curva["peak_dire"],
    }


def extraer_curva_xp_cyberscore(match, nombre_rad, nombre_dire):
    """Extrae curva de experiencia desde CyberScore (claves estándar o serie de gráfico XP/XPM)."""
    if not isinstance(match, dict):
        return None

    fuentes_dict = [match]
    stats_cs = match.get("__cyberscore_statistics__")
    if isinstance(stats_cs, dict):
        fuentes_dict.append(stats_cs)
        for subk in ("data", "item", "match"):
            if isinstance(stats_cs.get(subk), dict):
                fuentes_dict.append(stats_cs[subk])

    for src in fuentes_dict:
        for k_xp in ("experience", "xp", "exp", "xp_graph", "experience_graph", "exp_diff"):
            xp_raw = src.get(k_xp)
            if isinstance(xp_raw, list) and len(xp_raw) > 0:
                serie_adaptada = _normalizar_serie_xp_grafico(xp_raw)
                res_xp = _construir_xp_lead_desde_serie(serie_adaptada, nombre_rad, nombre_dire)
                if res_xp is not None:
                    return res_xp
            elif isinstance(xp_raw, (int, float)) and not isinstance(xp_raw, bool) and xp_raw != 0:
                diff_xp = int(round(xp_raw))
                lider_xp = nombre_rad if diff_xp > 0 else nombre_dire
                return {
                    "radiant_diff": diff_xp,
                    "leader": lider_xp,
                    "trend_3m": "Sin datos de tendencia",
                    "trend_5m": "Sin datos de tendencia",
                    "checkpoints": {},
                    "peak_radiant": None,
                    "peak_dire": None,
                }

    candidatos_series = []
    if isinstance(match.get("__cyberscore_graph_series__"), list):
        candidatos_series.append(match["__cyberscore_graph_series__"])
    for src in fuentes_dict:
        s_rec = _extraer_serie_grafico_xp_recursivo(src)
        if s_rec:
            candidatos_series.append(s_rec)

    for serie_g in candidatos_series:
        serie_norm = _normalizar_serie_xp_grafico(serie_g)
        res_xp = _construir_xp_lead_desde_serie(serie_norm, nombre_rad, nombre_dire)
        if res_xp is not None:
            return res_xp
    return None
