import re

from core.logger import emit_log
from core.stats import normalizar_texto
from core.steam_live import _steam_scoreboard_es_valido


def _violaciones_invariante_torres(mask):
    """Cuenta violaciones físicas de Dota 2 en un bitmask de torres (T1<=T2<=T3 y T4 invulnerables con 3 T3 vivas)."""
    violaciones = 0
    for base in (0, 3, 6):
        t1 = (mask >> base) & 1
        t2 = (mask >> (base + 1)) & 1
        t3 = (mask >> (base + 2)) & 1
        if t1 > t2:
            violaciones += 1
        if t2 > t3:
            violaciones += 1
    t3_all = ((mask >> 2) & 1) and ((mask >> 5) & 1) and ((mask >> 8) & 1)
    if t3_all and (not ((mask >> 9) & 1) or not ((mask >> 10) & 1)):
        violaciones += 2
    return violaciones


def _decodificar_mascara_torres(mask):
    m = int(mask) & 0x7FF
    return {
        "top": [t for i, t in enumerate(("T1", "T2", "T3")) if m & (1 << i)],
        "mid": [t for i, t in enumerate(("T1", "T2", "T3")) if m & (1 << (3 + i))],
        "bot": [t for i, t in enumerate(("T1", "T2", "T3")) if m & (1 << (6 + i))],
        "ancient": [t for i, t in enumerate(("T4", "T4")) if m & (1 << (9 + i))],
    }


def _decodificar_mascara_barracas(mask):
    m = int(mask) & 0x3F
    return {
        "top": [b for i, b in enumerate(("melee", "ranged")) if m & (1 << i)],
        "mid": [b for i, b in enumerate(("melee", "ranged")) if m & (1 << (2 + i))],
        "bot": [b for i, b in enumerate(("melee", "ranged")) if m & (1 << (4 + i))],
    }


def _parsear_bitmask_estructura(valor, longitud_esperada, invertir_bits=False):
    if valor is None or isinstance(valor, bool):
        return None
    if isinstance(valor, int):
        return valor
    s = str(valor).strip()
    if not s:
        return None
    if re.fullmatch(r"[01]+", s) and len(s) == longitud_esperada:
        return int(s[::-1] if invertir_bits else s, 2)
    if s.isdigit():
        return int(s)
    return None


def decodificar_estructuras_en_vivo(match, steam_scoreboard_sync=None):
    """
    Decodifica estructuras por carril (top, mid, bot, ancient) para Radiant y Dire
    validando la orientación de bits con las invariantes del motor de Dota 2.
    """
    towers_hist = match.get("towers_state") if isinstance(match.get("towers_state"), list) else []
    barracks_hist = match.get("barracks_state") if isinstance(match.get("barracks_state"), list) else []
    sb_steam_valido = _steam_scoreboard_es_valido(steam_scoreboard_sync)

    score_msb = 0
    score_lsb = 0
    for snap in towers_hist:
        if not isinstance(snap, dict):
            continue
        for campo in ("value_radiant", "value_dire"):
            s = str(snap.get(campo) or "").strip()
            if len(s) == 11 and re.fullmatch(r"[01]{11}", s) and "0" in s:
                score_msb += _violaciones_invariante_torres(int(s, 2))
                score_lsb += _violaciones_invariante_torres(int(s[::-1], 2))

    usar_lsb_first = (score_lsb < score_msb)

    t_rad_mask = None
    t_dir_mask = None
    if towers_hist and isinstance(towers_hist[-1], dict):
        ult_t = towers_hist[-1]
        t_rad_mask = _parsear_bitmask_estructura(ult_t.get("value_radiant"), 11, usar_lsb_first)
        t_dir_mask = _parsear_bitmask_estructura(ult_t.get("value_dire"), 11, usar_lsb_first)

    if (t_rad_mask is None or t_dir_mask is None) and sb_steam_valido:
        sr = steam_scoreboard_sync.get("radiant") or {}
        sd = steam_scoreboard_sync.get("dire") or {}
        if t_rad_mask is None and sr.get("tower_state") is not None:
            t_rad_mask = int(sr["tower_state"])
        if t_dir_mask is None and sd.get("tower_state") is not None:
            t_dir_mask = int(sd["tower_state"])

    b_rad_mask = None
    b_dir_mask = None
    if barracks_hist and isinstance(barracks_hist[-1], dict):
        ult_b = barracks_hist[-1]
        b_rad_mask = _parsear_bitmask_estructura(ult_b.get("value_radiant"), 6, usar_lsb_first)
        b_dir_mask = _parsear_bitmask_estructura(ult_b.get("value_dire"), 6, usar_lsb_first)

    if (b_rad_mask is None or b_dir_mask is None) and sb_steam_valido:
        sr = steam_scoreboard_sync.get("radiant") or {}
        sd = steam_scoreboard_sync.get("dire") or {}
        if b_rad_mask is None and sr.get("barracks_state") is not None:
            b_rad_mask = int(sr["barracks_state"])
        if b_dir_mask is None and sd.get("barracks_state") is not None:
            b_dir_mask = int(sd["barracks_state"])

    raw_ach = match.get("achievements") if isinstance(match.get("achievements"), dict) else {}
    if t_rad_mask is None and t_dir_mask is None and raw_ach.get("first_building_kill") is None:
        t_rad_mask = 2047
        t_dir_mask = 2047

    if t_rad_mask is not None and b_rad_mask is None:
        t3_rad_vivas = ((t_rad_mask >> 2) & 1) and ((t_rad_mask >> 5) & 1) and ((t_rad_mask >> 8) & 1)
        if t3_rad_vivas:
            b_rad_mask = 63
    if t_dir_mask is not None and b_dir_mask is None:
        t3_dir_vivas = ((t_dir_mask >> 2) & 1) and ((t_dir_mask >> 5) & 1) and ((t_dir_mask >> 8) & 1)
        if t3_dir_vivas:
            b_dir_mask = 63

    if t_rad_mask is None and t_dir_mask is None and b_rad_mask is None and b_dir_mask is None:
        return None

    def _armar_lado(tm, bm):
        torres = _decodificar_mascara_torres(tm) if tm is not None else {"top": [], "mid": [], "bot": [], "ancient": []}
        barracas = _decodificar_mascara_barracas(bm) if bm is not None else {"top": [], "mid": [], "bot": []}
        n_torres = (len(torres["top"]) + len(torres["mid"]) + len(torres["bot"]) + len(torres["ancient"])) if tm is not None else None
        n_rax = (len(barracas["top"]) + len(barracas["mid"]) + len(barracas["bot"])) if bm is not None else None

        def _fmt_linea(t_list, b_list):
            t_txt = ",".join(t_list) if t_list else "none"
            b_txt = ",".join(b_list) if b_list else "none"
            return f"{t_txt} | rax: {b_txt}"

        detalle = {
            "top": _fmt_linea(torres["top"], barracas["top"]),
            "mid": _fmt_linea(torres["mid"], barracas["mid"]),
            "bot": _fmt_linea(torres["bot"], barracas["bot"]),
            "ancient": ",".join(torres["ancient"]) if torres["ancient"] else "none",
        }
        return detalle, n_torres, n_rax

    rad_det, n_t_rad, n_b_rad = _armar_lado(t_rad_mask, b_rad_mask)
    dir_det, n_t_dir, n_b_dir = _armar_lado(t_dir_mask, b_dir_mask)
    diff_torres = (n_t_rad - n_t_dir) if (n_t_rad is not None and n_t_dir is not None) else None

    return {
        "towers_remaining": {
            "radiant": n_t_rad,
            "dire": n_t_dir,
            "diff_radiant": diff_torres,
        },
        "barracks_remaining": {
            "radiant": n_b_rad,
            "dire": n_b_dir,
        },
        "radiant": rad_det,
        "dire": dir_det,
    }


def extraer_orden_picks_cyberscore(match):
    """
    Extrae el orden cronológico de picks desde CyberScore (`draft_order`, `pick_order`, `pick_number`)
    como respaldo cuando Steam GetLiveLeagueGames aún no expone el orden de draft.
    Ignora `'order'` y `'sort'` en `picks[*]` porque representan el slot del jugador en lobby.
    """
    if not isinstance(match, dict):
        return None, {}, {}

    rad_entradas = []
    dir_entradas = []

    draft_order_raw = match.get("draft_order")
    if isinstance(draft_order_raw, dict):
        for lado_k, destino in (("radiant", rad_entradas), ("dire", dir_entradas)):
            lista_lado = draft_order_raw.get(lado_k)
            if isinstance(lista_lado, list):
                for idx, item in enumerate(lista_lado):
                    if isinstance(item, dict):
                        h_obj = item.get("hero") if isinstance(item.get("hero"), dict) else {}
                        hid = item.get("hero_id") or h_obj.get("id_steam") or h_obj.get("id")
                        nom = str(h_obj.get("name") or h_obj.get("title") or item.get("hero_name") or item.get("name") or "").strip()
                    else:
                        hid, nom = None, str(item or "").strip()
                    if nom or hid:
                        destino.append((idx, hid, nom))
    elif isinstance(draft_order_raw, list) and draft_order_raw:
        for idx, item in enumerate(draft_order_raw):
            if not isinstance(item, dict):
                continue
            if item.get("is_pick") is False or str(item.get("type") or "").lower() == "ban":
                continue
            lado = item.get("team")
            if lado not in ("radiant", "dire"):
                continue
            h_obj = item.get("hero") if isinstance(item.get("hero"), dict) else {}
            hid = item.get("hero_id") or h_obj.get("id_steam") or h_obj.get("id")
            nom = str(h_obj.get("name") or h_obj.get("title") or item.get("hero_name") or "").strip()
            ord_val = idx
            for k_ord in ("pick_order", "draft_order", "order", "pick_number", "sort"):
                v_o = item.get(k_ord)
                if isinstance(v_o, (int, float)) and not isinstance(v_o, bool):
                    ord_val = int(v_o)
                    break
            if nom or hid:
                (rad_entradas if lado == "radiant" else dir_entradas).append((ord_val, hid, nom))

    if not rad_entradas and not dir_entradas:
        picks_raw = match.get("picks") if isinstance(match.get("picks"), list) else []
        temp_rad = []
        temp_dir = []
        for idx, pk in enumerate(picks_raw):
            if not isinstance(pk, dict):
                continue
            lado = pk.get("team")
            if lado not in ("radiant", "dire"):
                continue
            ord_val = None
            for k_ord in ("pick_order", "draft_order", "pick_number"):
                v_o = pk.get(k_ord)
                if isinstance(v_o, (int, float)) and not isinstance(v_o, bool):
                    ord_val = int(v_o)
                    break
                if isinstance(v_o, str) and v_o.strip().isdigit():
                    ord_val = int(v_o.strip())
                    break
            if ord_val is None:
                continue
            h_obj = pk.get("hero") if isinstance(pk.get("hero"), dict) else {}
            hid = pk.get("hero_id") or h_obj.get("id_steam")
            nom = str(h_obj.get("name") or h_obj.get("title") or "").strip()
            if nom or hid:
                (temp_rad if lado == "radiant" else temp_dir).append((ord_val, idx, hid, nom))

        ordenes_rad = {x[0] for x in temp_rad}
        ordenes_dir = {x[0] for x in temp_dir}
        if len(ordenes_rad) >= 2:
            temp_rad.sort(key=lambda x: (x[0], x[1]))
            rad_entradas = [(o, hid, nom) for o, _, hid, nom in temp_rad]
        if len(ordenes_dir) >= 2:
            temp_dir.sort(key=lambda x: (x[0], x[1]))
            dir_entradas = [(o, hid, nom) for o, _, hid, nom in temp_dir]

    if not rad_entradas and not dir_entradas:
        return None, {}, {}

    pick_order_by_team = {
        "radiant": [nom for _, _, nom in rad_entradas if nom],
        "dire": [nom for _, _, nom in dir_entradas if nom],
    }
    orden_by_hid = {}
    orden_by_hero_norm = {}
    for lista_ent in (rad_entradas, dir_entradas):
        for pos_seq, (_, hid, nom) in enumerate(lista_ent, start=1):
            if hid is not None:
                try:
                    orden_by_hid[int(hid)] = pos_seq
                except Exception:
                    pass
            if nom:
                orden_by_hero_norm[normalizar_texto(nom)] = pos_seq
    return pick_order_by_team, orden_by_hid, orden_by_hero_norm


def inspeccionar_claves_match_raw(match_raw):
    """
    Devuelve un resumen compacto de claves de primer y segundo nivel de `match_raw`
    y verifica explícitamente presencia de curvas XP, orden de picks y stats live de jugadores.
    """
    if not isinstance(match_raw, dict):
        return None

    nivel_1 = {}
    nivel_2 = {}
    for k, v in sorted(match_raw.items(), key=lambda x: str(x[0])):
        k_str = str(k)
        if k_str.startswith("__"):
            continue
        if isinstance(v, dict):
            nivel_1[k_str] = f"dict[{len(v)}]"
            nivel_2[k_str] = sorted(str(sk) for sk in v.keys())[:25]
        elif isinstance(v, list):
            tipo_e = type(v[0]).__name__ if v else "vacío"
            nivel_1[k_str] = f"list[{len(v)}:{tipo_e}]"
            if v and isinstance(v[0], dict):
                claves_elem = sorted({str(sk) for elem in v[:5] if isinstance(elem, dict) for sk in elem.keys()})
                nivel_2[f"{k_str}[*]"] = claves_elem[:25]
                if k_str == "picks":
                    for sub_k in ("hero", "player", "live", "live_stats", "player_stats"):
                        sub_v = v[0].get(sub_k)
                        if isinstance(sub_v, dict):
                            nivel_2[f"picks[*].{sub_k}"] = sorted(str(sk) for sk in sub_v.keys())[:25]
        else:
            nivel_1[k_str] = type(v).__name__

    xp_keys = [k for k in ("experience", "xp", "exp", "xp_graph", "experience_graph", "exp_diff") if k in match_raw and match_raw.get(k)]
    pick_ord_keys_top = [k for k in ("draft_order", "pick_order") if k in match_raw and match_raw.get(k)]
    picks_list = match_raw.get("picks") if isinstance(match_raw.get("picks"), list) else []
    picks_ord_campos = sorted({
        k_o for pk in picks_list if isinstance(pk, dict)
        for k_o in ("order", "sort", "pick_order", "draft_order", "pick_number")
        if pk.get(k_o) is not None
    })
    player_live_keys = [k for k in ("players", "live_players", "players_stats") if k in match_raw and match_raw.get(k)]
    picks_live_campos = sorted({
        k_l for pk in picks_list if isinstance(pk, dict)
        for k_l in ("net_worth", "networth", "nw", "kills", "deaths", "assists", "last_hits", "gpm", "gold_per_min", "items", "live", "live_stats", "player_stats")
        if pk.get(k_l) is not None
    })

    return {
        "nivel_1": nivel_1,
        "nivel_2": nivel_2,
        "hallazgos": {
            "xp_curve": xp_keys,
            "pick_order_top": pick_ord_keys_top,
            "pick_order_in_picks": picks_ord_campos,
            "live_players_top": player_live_keys,
            "live_fields_in_picks": picks_live_campos,
            "cyberscore_statistics": isinstance(match_raw.get("__cyberscore_statistics__"), dict),
            "cyberscore_graph_series": isinstance(match_raw.get("__cyberscore_graph_series__"), list),
        },
    }


def imprimir_debug_claves_match_raw(match_raw, log_cb=None):
    """Emite las claves de primer y segundo nivel de la última partida capturada."""
    resumen = inspeccionar_claves_match_raw(match_raw)
    if not resumen:
        emit_log("   ⚠️ No hay ninguna partida capturada en memoria para inspeccionar.", log_cb=log_cb, level="warning")
        return resumen
    emit_log("\n🔍 DEBUG CLAVES `match_raw` (Nivel 1):", log_cb=log_cb)
    for k, t in resumen["nivel_1"].items():
        emit_log(f"   • {k}: {t}", log_cb=log_cb)
    emit_log("\n🔍 DEBUG CLAVES `match_raw` (Nivel 2):", log_cb=log_cb)
    for k, cols in resumen["nivel_2"].items():
        emit_log(f"   • {k} -> {cols}", log_cb=log_cb)
    h = resumen["hallazgos"]
    emit_log("\n🧪 VERIFICACIÓN DATOS EXTRA EN CYBERSCORE:", log_cb=log_cb)
    emit_log(f"   • Curva XP (experience/xp/exp): {h['xp_curve'] or 'No expuesta'}", log_cb=log_cb)
    emit_log(f"   • Orden de picks (top / en picks): {h['pick_order_top'] or 'Ninguna'} / {h['pick_order_in_picks'] or 'Ninguna'}", log_cb=log_cb)
    emit_log(f"   • Jugadores en vivo (top / en picks): {h['live_players_top'] or 'Ninguna'} / {h['live_fields_in_picks'] or 'Ninguna'}", log_cb=log_cb)
    emit_log(f"   • Endpoint single__statistics capturado: {'Sí' if h.get('cyberscore_statistics') else 'No'}", log_cb=log_cb)
    emit_log(f"   • Serie gráfico XP/XPM capturada: {'Sí' if h.get('cyberscore_graph_series') else 'No'}", log_cb=log_cb)
    return resumen


def parsear_entrada_urls(texto_usuario):
    """
    Extrae todas las URLs http(s) aunque vengan rodeadas de texto sucio o saltos
    de línea, asociando cualquier marcador manual 0-0 / 1-0 / 1-1 / 2-1 posterior.
    """
    if not texto_usuario or not isinstance(texto_usuario, str):
        return []

    coincidencias = list(re.finditer(r'https?://[^\s<>"]+', texto_usuario))
    tareas = []
    for i, m in enumerate(coincidencias):
        url_limpia = m.group(0).rstrip(".,;)'\"]>")
        inicio_seg = m.end()
        fin_seg = coincidencias[i + 1].start() if (i + 1) < len(coincidencias) else len(texto_usuario)
        segmento_posterior = texto_usuario[inicio_seg:fin_seg]
        m_serie = re.search(r"(?<!\d)([0-3]-[0-3])(?!\d)", segmento_posterior)
        serie_manual = m_serie.group(1).replace("-", " - ") if m_serie else None
        tareas.append({"url": url_limpia, "serie_manual": serie_manual})
    return tareas


def obtener_id_corto_url(url):
    if not url:
        return "Ninguna"
    m = re.search(r"-(\d+)/?$", url.strip())
    if m:
        return m.group(1)
    m_num = re.search(r"/(\d+)/?$", url.strip())
    if m_num:
        return m_num.group(1)
    return url if len(url) <= 28 else f"...{url[-25:]}"
