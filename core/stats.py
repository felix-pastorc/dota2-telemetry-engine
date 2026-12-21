import math
import re
from datetime import datetime, timezone


def normalizar_texto(texto):
    """Normaliza cadenas a minúsculas alfanuméricas para cruces deterministas."""
    if not texto or not isinstance(texto, str):
        return ""
    return re.sub(r"[^a-z0-9]", "", texto.lower())


def empirical_bayes_wr(wins, games, prior=0.50, k=12):
    """Calcula el winrate suavizado por Empirical Bayes en porcentaje [0, 100]."""
    n = max(0, int(games or 0))
    w = max(0.0, min(float(n), float(wins or 0)))
    k_val = max(0.0, float(k))
    denom = float(n) + k_val
    if denom <= 0.0:
        return round(float(prior) * 100.0, 2)
    return round(((w + (k_val * float(prior))) / denom) * 100.0, 2)


def wilson_ci_95(wins, games):
    """Calcula el intervalo de confianza de Wilson al 95% en porcentaje [low, high], o None si n <= 0."""
    n = max(0, int(games or 0))
    if n <= 0:
        return None
    w = max(0.0, min(float(n), float(wins or 0)))
    p = w / float(n)
    z = 1.959963984540054
    z2 = z * z
    denom = 1.0 + (z2 / float(n))
    center = (p + (z2 / (2.0 * float(n)))) / denom
    half = (z * math.sqrt((p * (1.0 - p) / float(n)) + (z2 / (4.0 * float(n) * float(n))))) / denom
    low = max(0.0, min(100.0, (center - half) * 100.0))
    high = max(0.0, min(100.0, (center + half) * 100.0))
    return [round(low, 1), round(high, 1)]


def clasificar_fiabilidad(n):
    """Clasifica la fiabilidad estadística según tamaño de muestra n."""
    muestra = max(0, int(n or 0))
    if muestra < 8:
        return "NO_FIABLE"
    if muestra < 20:
        return "BAJA"
    if muestra < 50:
        return "MODERADA"
    return "SOLIDA"


def _tupla_version_parche(nombre_parche):
    """Convierte nombres tipo '7.42' o '7.41f' en tupla comparable (7, 42, '')."""
    if not nombre_parche or not isinstance(nombre_parche, str):
        return None
    m = re.search(r"(\d+)\.(\d+)([a-zA-Z]*)", nombre_parche.strip())
    if not m:
        return None
    return (int(m.group(1)), int(m.group(2)), m.group(3).lower())


tupla_version_parche = _tupla_version_parche


def _parsear_fecha_utc(valor, min_epoch=None):
    """Convierte timestamps Unix (s/ms) o cadenas ISO/fecha a datetime UTC."""
    if valor is None or isinstance(valor, bool):
        return None

    if isinstance(valor, (int, float)):
        ts = float(valor)
        if ts > 1e12:
            ts /= 1000.0
        if min_epoch is not None and ts < min_epoch:
            return None
        try:
            return datetime.fromtimestamp(ts, tz=timezone.utc)
        except Exception:
            return None

    if isinstance(valor, str):
        s = valor.strip()
        if not s:
            return None
        if re.fullmatch(r"\d+(?:\.\d+)?", s):
            return _parsear_fecha_utc(float(s), min_epoch=min_epoch)
        try:
            iso = s[:-1] + "+00:00" if s.endswith(("Z", "z")) else s
            dt = datetime.fromisoformat(iso)
            return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)
        except Exception:
            pass
        for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d", "%d.%m.%Y %H:%M", "%d.%m.%Y", "%Y/%m/%d"):
            try:
                return datetime.strptime(s, fmt).replace(tzinfo=timezone.utc)
            except Exception:
                continue
    return None


parsear_fecha_utc = _parsear_fecha_utc


def _parsear_tiempo_mmss_o_seg(t_raw):
    """Convierte enteros/floats o cadenas 'MM:SS' / '-MM:SS' a segundos enteros."""
    if t_raw is None or isinstance(t_raw, bool):
        return None
    if isinstance(t_raw, (int, float)):
        return int(t_raw)
    if isinstance(t_raw, str):
        s = t_raw.strip()
        if not s:
            return None
        m_t = re.fullmatch(r"(-?)(\d+):(\d{2})", s)
        if m_t:
            seg = (int(m_t.group(2)) * 60) + int(m_t.group(3))
            return -seg if m_t.group(1) == "-" else seg
        if re.fullmatch(r"-?\d+(?:\.\d+)?", s):
            return int(float(s))
    return None


def _formatear_segundos_mmss(seg):
    """Formatea segundos no negativos como 'M:SS'."""
    total = max(0, int(round(float(seg or 0.0))))
    return f"{total // 60}:{total % 60:02d}"


def _resolver_power_devig(cuota_a, cuota_b, iteraciones=40):
    """
    Resuelve el exponente k del método Power (q_a**k + q_b**k = 1) por bisección
    y retorna las probabilidades implícitas exactas en [0, 1] junto con k.
    """
    if cuota_a is None or cuota_b is None or cuota_a <= 1.0 or cuota_b <= 1.0:
        return 0.5, 0.5, 1.0
    q_a = 1.0 / float(cuota_a)
    q_b = 1.0 / float(cuota_b)
    s = q_a + q_b
    if abs(s - 1.0) < 1e-12:
        k = 1.0
    elif s > 1.0:
        low, high = 1.0, 2.0
        while ((q_a ** high) + (q_b ** high)) > 1.0 and high < 1024.0:
            high *= 2.0
        for _ in range(iteraciones):
            mid = (low + high) / 2.0
            if ((q_a ** mid) + (q_b ** mid)) > 1.0:
                low = mid
            else:
                high = mid
        k = (low + high) / 2.0
    else:
        low, high = 0.0, 1.0
        for _ in range(iteraciones):
            mid = (low + high) / 2.0
            if ((q_a ** mid) + (q_b ** mid)) > 1.0:
                low = mid
            else:
                high = mid
        k = (low + high) / 2.0

    p_a_exact = max(0.0, min(1.0, q_a ** k))
    p_b_exact = max(0.0, min(1.0, 1.0 - p_a_exact))
    return p_a_exact, p_b_exact, k


def calcular_prob_power_devig(cuota_a, cuota_b, iteraciones=40):
    """
    Calcula probabilidades reales implícitas eliminando el vig mediante el método Power
    (q_a**k + q_b**k = 1), resolviendo k por bisección para evitar el sesgo favorito-longshot.
    """
    if cuota_a is None or cuota_b is None or cuota_a <= 1.0 or cuota_b <= 1.0:
        return 50.0, 50.0
    p_a_exact, p_b_exact, _ = _resolver_power_devig(cuota_a, cuota_b, iteraciones=iteraciones)
    p_a = round(p_a_exact * 100.0, 1)
    p_b = round(p_b_exact * 100.0, 1)
    if round(p_a + p_b, 1) != 100.0:
        p_b = round(100.0 - p_a, 1)
    return p_a, p_b


def _prob_ganar_serie_dp(p, need_r, need_d):
    """Probabilidad binomial exacta por DP de que Radiant gane la serie necesitando `need_r` mapas vs `need_d`."""
    if need_r <= 0:
        return 1.0
    if need_d <= 0:
        return 0.0
    dp = [[0.0] * (need_d + 1) for _ in range(need_r + 1)]
    for j in range(1, need_d + 1):
        dp[0][j] = 1.0
    for i in range(1, need_r + 1):
        for j in range(1, need_d + 1):
            dp[i][j] = (p * dp[i - 1][j]) + ((1.0 - p) * dp[i][j - 1])
    return dp[need_r][need_d]


def estimar_cuota_mapa(cuota_rad, cuota_dire, formato="BO3", wins_rad=0, wins_dire=0):
    """
    Estima las cuotas implícitas del mapa actual a partir de cuotas de serie usando Power Devig,
    resolviendo según el formato (BO1, BO3, BO5) y marcador de serie (`wins_rad` vs `wins_dire`)
    mientras preserva la estructura de margen Power (k) al reconstruir las cuotas de mapa.
    """
    if cuota_rad is None or cuota_dire is None or cuota_rad <= 1.0 or cuota_dire <= 1.0:
        return 0.0, 0.0

    calcular_prob_power_devig(cuota_rad, cuota_dire)
    p_series_rad, _, k_margin = _resolver_power_devig(cuota_rad, cuota_dire)

    if isinstance(formato, int):
        best_of = formato
    else:
        m_bo = re.search(r"(\d+)", str(formato or "BO3"))
        best_of = int(m_bo.group(1)) if m_bo else 3

    if best_of <= 1 or best_of % 2 == 0:
        return round(float(cuota_rad), 2), round(float(cuota_dire), 2)

    target_wins = (best_of // 2) + 1
    w_r = max(0, int(wins_rad or 0))
    w_d = max(0, int(wins_dire or 0))
    need_r = target_wins - w_r
    need_d = target_wins - w_d

    if need_r <= 0 or need_d <= 0 or (need_r == 1 and need_d == 1):
        return round(float(cuota_rad), 2), round(float(cuota_dire), 2)

    if best_of == 3:
        if need_r == 2 and need_d == 2:
            low, high = 0.0, 1.0
            for _ in range(45):
                mid = (low + high) / 2.0
                if (3.0 * (mid ** 2) - 2.0 * (mid ** 3)) < p_series_rad:
                    low = mid
                else:
                    high = mid
            p_map = (low + high) / 2.0
        elif need_r == 1 and need_d == 2:
            p_map = 1.0 - math.sqrt(max(0.0, 1.0 - p_series_rad))
        elif need_r == 2 and need_d == 1:
            p_map = math.sqrt(max(0.0, p_series_rad))
        else:
            p_map = p_series_rad
    else:
        low, high = 0.0, 1.0
        for _ in range(50):
            mid = (low + high) / 2.0
            if _prob_ganar_serie_dp(mid, need_r, need_d) < p_series_rad:
                low = mid
            else:
                high = mid
        p_map = (low + high) / 2.0

    if p_map <= 1e-6 or p_map >= (1.0 - 1e-6):
        return round(float(cuota_rad), 2), round(float(cuota_dire), 2)

    if k_margin > 0.0:
        q_map_r = p_map ** (1.0 / k_margin)
        q_map_d = (1.0 - p_map) ** (1.0 / k_margin)
    else:
        margen = (1.0 / float(cuota_rad)) + (1.0 / float(cuota_dire))
        q_map_r = p_map * margen
        q_map_d = (1.0 - p_map) * margen

    if q_map_r > 0.0 and q_map_d > 0.0:
        return round(max(1.01, 1.0 / q_map_r), 2), round(max(1.01, 1.0 / q_map_d), 2)
    return round(float(cuota_rad), 2), round(float(cuota_dire), 2)


def extraer_par_cuotas_alineado(odd, id_rad_actual, id_dire_actual, slug_rad, slug_dire):
    """Alinea el par de cuotas (Radiant, Dire) de un objeto bookmaker de CyberScore."""
    if not isinstance(odd, dict):
        return None, None

    values_list = odd.get("values")
    if not isinstance(values_list, list) or len(values_list) < 2:
        return None, None

    try:
        v0 = float(values_list[0])
        v1 = float(values_list[1])
        if v0 <= 1.0 or v1 <= 1.0:
            return None, None
    except Exception:
        return None, None

    odd_team1_id = str(odd.get("team_radiant_id") or "")
    id_rad_str = str(id_rad_actual or "")
    id_dire_str = str(id_dire_actual or "")

    if odd_team1_id and id_rad_str and id_dire_str:
        if odd_team1_id == id_rad_str:
            return v0, v1
        elif odd_team1_id == id_dire_str:
            return v1, v0

    link_str = (odd.get("link") or "").lower()
    if link_str and slug_rad and slug_dire and slug_rad in link_str and slug_dire in link_str:
        if link_str.find(slug_dire) < link_str.find(slug_rad):
            return v1, v0
        else:
            return v0, v1

    return v0, v1


def _extraer_fecha_y_parche_partida(m):
    """Extrae la marca temporal UTC y/o el parche de una partida pasada si están presentes."""
    if not isinstance(m, dict):
        return None, None

    dt_utc = None
    for campo in (
        "start_time", "date_start", "started_at", "begin_at",
        "date", "created_at", "match_date", "end_time",
        "finished_at", "updated_at", "timestamp", "time",
    ):
        dt_utc = _parsear_fecha_utc(m.get(campo), min_epoch=1_000_000_000)
        if dt_utc is not None:
            break

    m_patch = m.get("patch")
    nombre_patch = None
    if isinstance(m_patch, dict):
        nombre_patch = str(m_patch.get("name") or m_patch.get("title") or "").strip() or None
    elif isinstance(m_patch, str):
        nombre_patch = m_patch.strip() or None

    return dt_utc, nombre_patch


def limpiar_y_resumir_historial(
    lista_partidas,
    id_equipo_ref,
    nombre_equipo_ref,
    estado_patch=None,
    max_pre_parche_antiguas=0,
):
    """
    Resume la forma reciente con regularización Empirical Bayes (k=20) y calcula métricas
    separadas para CICLO_ACTUAL. Excluye (o limita a max_pre_parche_antiguas) partidas
    PRE-PARCHE_MAYOR con > 60 días, omite marcador_kills en series BO y marca forfeits 0-0.
    """
    if not isinstance(lista_partidas, list) or not lista_partidas:
        return {
            "record": "0W - 0L",
            "n": 0,
            "eb_wr": 50.0,
            "wilson_95": None,
            "reliability": "NO_FIABLE",
            "all_current_cycle": True,
            "ultimas_partidas": [],
        }

    candidatas = []
    ids_vistos = set()
    id_ref_str = str(id_equipo_ref or "")
    nom_ref_low = (nombre_equipo_ref or "").lower()
    ahora_utc = datetime.now(timezone.utc)

    major_str = (estado_patch or {}).get("major_patch") or ""
    tupla_major = _tupla_version_parche(major_str)
    major_xy = (tupla_major[0], tupla_major[1]) if tupla_major else None
    ts_major = (estado_patch or {}).get("major_patch_timestamp") or (estado_patch or {}).get("patch_timestamp")

    for m in lista_partidas:
        if not isinstance(m, dict):
            continue

        m_id_raw = m.get("id")
        m_id_key = str(m_id_raw) if m_id_raw is not None else None
        if m_id_key and m_id_key in ids_vistos:
            continue

        m_rad = m.get("team_radiant") if isinstance(m.get("team_radiant"), dict) else {}
        m_dire = m.get("team_dire") if isinstance(m.get("team_dire"), dict) else {}
        nom_rad = m_rad.get("name") or "Radiant"
        nom_dire = m_dire.get("name") or "Dire"

        if nom_rad == "Radiant" and nom_dire == "Dire":
            continue

        if m_id_key:
            ids_vistos.add(m_id_key)

        m_torneo = m.get("tournament")
        torneo_nom = m_torneo.get("name") if isinstance(m_torneo, dict) else (m_torneo if isinstance(m_torneo, str) else "Torneo")

        fue_radiant = (str(m.get("team_radiant_id") or m_rad.get("id") or "") == id_ref_str and id_ref_str != "") or (nom_rad.lower() == nom_ref_low)

        bo_s = m.get("best_of_score")
        ganador_lado = m.get("winner")
        marcador_serie_hist = None
        es_empate = False
        if isinstance(bo_s, list) and len(bo_s) == 2 and (bo_s[0] > 0 or bo_s[1] > 0):
            marcador_serie_hist = f"{bo_s[0]} - {bo_s[1]}"
            if bo_s[0] > bo_s[1]:
                ganador_lado = "radiant"
            elif bo_s[1] > bo_s[0]:
                ganador_lado = "dire"
            elif bo_s[0] == bo_s[1] and bo_s[0] > 0:
                es_empate = True
                ganador_lado = "draw"
        elif str(ganador_lado or "").strip().lower() in ("draw", "empate"):
            es_empate = True

        if es_empate:
            equipo_ganador_nom = "Empate"
            res_codigo = "D"
        elif ganador_lado not in ("radiant", "dire"):
            continue
        else:
            equipo_ganador_nom = nom_rad if ganador_lado == "radiant" else nom_dire
            gano_equipo = (fue_radiant and ganador_lado == "radiant") or (not fue_radiant and ganador_lado == "dire")
            res_codigo = "W" if gano_equipo else "L"

        dt_partida_utc, nombre_patch_m = _extraer_fecha_y_parche_partida(m)
        tupla_patch_m = _tupla_version_parche(nombre_patch_m) if nombre_patch_m else None

        etiqueta_parche = None
        if tupla_patch_m and major_xy:
            etiqueta_parche = "CICLO_ACTUAL" if (tupla_patch_m[0], tupla_patch_m[1]) >= major_xy else "PRE-PARCHE_MAYOR"
        elif dt_partida_utc is not None and ts_major is not None:
            etiqueta_parche = "CICLO_ACTUAL" if dt_partida_utc.timestamp() >= float(ts_major) else "PRE-PARCHE_MAYOR"

        kr_int = int(m.get("score_team_radiant") or 0)
        kd_int = int(m.get("score_team_dire") or 0)
        es_forfeit = (not marcador_serie_hist and kr_int == 0 and kd_int == 0)

        item_hist = {
            "torneo": torneo_nom,
            "enfrentamiento": f"{nom_rad} vs {nom_dire}",
            "resultado": res_codigo,
        }
        if not marcador_serie_hist:
            item_hist["marcador_kills"] = f"{kr_int} - {kd_int}"
        else:
            item_hist["marcador_serie_bo"] = marcador_serie_hist
        if es_forfeit:
            item_hist["nota"] = "forfeit_o_sin_kills"
        if dt_partida_utc is not None:
            item_hist["fecha_partida"] = dt_partida_utc.strftime("%Y-%m-%d %H:%M UTC")
        if etiqueta_parche is not None and etiqueta_parche != "CICLO_ACTUAL":
            item_hist["etiqueta_parche"] = etiqueta_parche

        es_pre_parche_antigua = (
            etiqueta_parche == "PRE-PARCHE_MAYOR"
            and dt_partida_utc is not None
            and ((ahora_utc - dt_partida_utc).total_seconds() / 86400.0) > 60.0
        )

        ts_orden = dt_partida_utc.timestamp() if dt_partida_utc is not None else -1.0
        id_orden = int(m_id_key) if (m_id_key and m_id_key.isdigit()) else 0
        candidatas.append((ts_orden, id_orden, res_codigo, etiqueta_parche, es_pre_parche_antigua, item_hist))

    candidatas.sort(key=lambda x: (x[0], x[1]), reverse=True)
    filtradas = []
    conteo_antiguas = 0
    for cand in candidatas:
        if cand[4]:
            if conteo_antiguas >= max_pre_parche_antiguas:
                continue
            conteo_antiguas += 1
        filtradas.append(cand)

    seleccionadas = filtradas[:8]
    victorias = sum(1 for x in seleccionadas if x[2] == "W")
    empates = sum(1 for x in seleccionadas if x[2] == "D")
    partidas_limpias = [x[5] for x in seleccionadas]

    act_ciclo = [x for x in seleccionadas if x[3] == "CICLO_ACTUAL"]
    n_act = len(act_ciclo)
    vic_act = sum(1 for x in act_ciclo if x[2] == "W")
    emp_act = sum(1 for x in act_ciclo if x[2] == "D")

    total = len(partidas_limpias)
    derrotas = total - victorias - empates
    der_act = n_act - vic_act - emp_act
    puntos_tot = float(victorias) + (0.5 * float(empates))
    puntos_act = float(vic_act) + (0.5 * float(emp_act))

    record_str = f"{victorias}W - {empates}D - {derrotas}L" if empates > 0 else f"{victorias}W - {derrotas}L"
    record_act_str = f"{vic_act}W - {emp_act}D - {der_act}L" if emp_act > 0 else f"{vic_act}W - {der_act}L"

    resumen = {
        "record": record_str,
        "n": total,
        "eb_wr": empirical_bayes_wr(puntos_tot, total, prior=0.50, k=20),
        "wilson_95": wilson_ci_95(puntos_tot, total),
        "reliability": clasificar_fiabilidad(total),
    }
    if n_act == total:
        resumen["all_current_cycle"] = True
    else:
        resumen["current_cycle_record"] = record_act_str
        resumen["current_cycle_n"] = n_act
        resumen["current_cycle_eb_wr"] = empirical_bayes_wr(puntos_act, n_act, prior=0.50, k=20)
    resumen["ultimas_partidas"] = partidas_limpias
    return resumen
