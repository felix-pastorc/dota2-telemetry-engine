import json

from core.cyberscore_pick_merge import (  # noqa: F401
    _CAMPOS_LIVE_VOLATILES,
    _CAMPOS_NUMERICOS_MONOTONICOS,
    _fusionar_picks_cyberscore,
    es_valor_mas_rico,
)
from core.cyberscore_players import (  # noqa: F401
    _buscar_listas_jugadores_statistics,
    _desempaquetar_item_jugador_live,
    _es_objeto_jugador_live_valido,
    _extraer_key_items_cyberscore,
    _obtener_excluidos_cs_norm,
    _pick_tiene_datos_live_reales,
    extraer_jugadores_live_cyberscore,
    limpiar_falsos_ceros_heroes_live,
)
from core.cyberscore_structures import (  # noqa: F401
    _decodificar_mascara_barracas,
    _decodificar_mascara_torres,
    _parsear_bitmask_estructura,
    _violaciones_invariante_torres,
    decodificar_estructuras_en_vivo,
    extraer_orden_picks_cyberscore,
    imprimir_debug_claves_match_raw,
    inspeccionar_claves_match_raw,
    obtener_id_corto_url,
    parsear_entrada_urls,
)
from core.cyberscore_telemetry import (  # noqa: F401
    _CLAVES_PROHIBIDAS_CIEGO_SUBSTR,
    _VALORES_UI_ETAPA_TORNEO,
    _a_numero_si_valido,
    _analizar_curva_diferencial,
    _construir_xp_lead_desde_serie,
    _es_valor_etapa_torneo_ui,
    _extraer_serie_grafico_xp_recursivo,
    _normalizar_serie_xp_grafico,
    _safe_int_cs,
    _sanitizar_sin_cuotas_ni_win_chance,
    clasificar_magnitud_ventaja_oro,
    es_diccionario_traduccion_ui,
    extraer_curva_xp_cyberscore,
    formatear_tiempo_y_fase,
    formatear_ventaja_oro,
    obtener_segundos_reloj_cyberscore,
)


def extraer_json_balanceado(texto, pos_inicio):
    idx_start = texto.find("{", pos_inicio)
    if idx_start == -1:
        return None
    contador, en_cadena, escape = 0, False, False
    for i in range(idx_start, len(texto)):
        char = texto[i]
        if escape:
            escape = False
            continue
        if char == "\\":
            escape = True
            continue
        if char == '"':
            en_cadena = not en_cadena
            continue
        if not en_cadena:
            if char == "{":
                contador += 1
            elif char == "}":
                contador -= 1
                if contador == 0:
                    return texto[idx_start: i + 1]
    return None


def recolectar_diccionarios_recursivo(obj, lista_out=None):
    if lista_out is None:
        lista_out = []
    if isinstance(obj, dict):
        lista_out.append(obj)
        for v in obj.values():
            if isinstance(v, (dict, list)):
                recolectar_diccionarios_recursivo(v, lista_out)
    elif isinstance(obj, list):
        for item in obj:
            if isinstance(item, (dict, list)):
                recolectar_diccionarios_recursivo(item, lista_out)
    return lista_out


def _enriquecer_match_con_cyberscore_statistics(match_dict, stats_data):
    """
    Enriquece `match_dict` con `networth`, `towers_state`, `barracks_state`, reloj y curvas XP
    de `single__statistics` cuando sean más ricos, ignorando siempre `odds` y `win_chance`.
    """
    if not isinstance(match_dict, dict) or not isinstance(stats_data, (dict, list)):
        return

    if isinstance(stats_data, list):
        fuentes = [{"picks": stats_data}]
    else:
        fuentes = [stats_data]
        for subk in ("data", "item", "match"):
            sub = stats_data.get(subk)
            if isinstance(sub, dict):
                fuentes.append(sub)
            elif isinstance(sub, list):
                fuentes.append({"picks": sub})

    claves_enriquecer = (
        "networth", "towers_state", "barracks_state", "game_time",
        "roshan_phase", "roshan_state", "roshan_state_end_seconds",
        "score_team_radiant", "score_team_dire",
        "experience", "xp", "exp", "xp_graph", "experience_graph",
    )
    for src in fuentes:
        for k in claves_enriquecer:
            if k not in src:
                continue
            val = _sanitizar_sin_cuotas_ni_win_chance(src.get(k))
            if es_valor_mas_rico(match_dict.get(k), val, k, preferir_nuevo_live=True):
                match_dict[k] = val

        for k_pl in ("live_players", "players_stats", "players"):
            val_pl = src.get(k_pl)
            if isinstance(val_pl, list) and val_pl:
                val_pl_san = _sanitizar_sin_cuotas_ni_win_chance(val_pl)
                if es_valor_mas_rico(match_dict.get(k_pl), val_pl_san, k_pl, preferir_nuevo_live=True):
                    match_dict[k_pl] = val_pl_san

        if isinstance(src.get("picks"), list) and src["picks"]:
            picks_san = _sanitizar_sin_cuotas_ni_win_chance(src["picks"])
            match_dict["picks"] = _fusionar_picks_cyberscore(
                match_dict.get("picks"), picks_san, preferir_nuevo_live=True
            )

        serie_xp = _extraer_serie_grafico_xp_recursivo(src)
        if serie_xp:
            actual_serie = match_dict.get("__cyberscore_graph_series__")
            if not isinstance(actual_serie, list) or len(serie_xp) > len(actual_serie):
                match_dict["__cyberscore_graph_series__"] = serie_xp

    lista_jug_descubierta = _buscar_listas_jugadores_statistics(stats_data)
    if lista_jug_descubierta:
        jug_san = _sanitizar_sin_cuotas_ni_win_chance(lista_jug_descubierta)
        match_dict["picks"] = _fusionar_picks_cyberscore(
            match_dict.get("picks"), jug_san, preferir_nuevo_live=True
        )


def _consolidar_objetos_cyberscore(todos_los_objetos, match_id):
    """
    Consolida bloques interceptados de CyberScore filtrando diccionarios i18n/UI,
    recolectando objetos sueltos de jugador desde React Fiber (`jugadores_sueltos_live`)
    y fusionando `picks` y telemetría live de forma no destructiva.
    """
    match_id_str = str(match_id)
    diccionario_maestro = {}
    historiales_rows = []
    partidas_individuales_vistas = {}
    jugadores_sueltos_live = []

    claves_telemetria_live = {
        "live_players", "players", "players_stats", "networth",
        "towers_state", "barracks_state", "roshan_state", "roshan_phase",
        "roshan_state_end_seconds", "experience", "xp", "exp",
        "xp_graph", "experience_graph", "game_time",
        "score_team_radiant", "score_team_dire",
    }
    claves_exclusivas_match = claves_telemetria_live | {"picks", "bans", "odds", "draft_order", "achievements"}

    ids_subobjetos_partidas_ajenas = set()
    for raiz in (todos_los_objetos or []):
        for d in recolectar_diccionarios_recursivo(raiz):
            if es_diccionario_traduccion_ui(d):
                continue
            id_m = str(d.get("id") or d.get("match_id") or "")
            es_match_ajeno = (
                bool(id_m)
                and id_m != match_id_str
                and any(k in d for k in ("team_radiant", "team_dire", "team_radiant_id", "score_team_radiant", "best_of_score"))
            )
            if es_match_ajeno:
                for k_sub in ("picks", "bans", "live_players", "players", "players_stats"):
                    v_sub = d.get(k_sub)
                    if isinstance(v_sub, list):
                        for it_sub in v_sub:
                            if isinstance(it_sub, dict):
                                ids_subobjetos_partidas_ajenas.add(id(it_sub))

    for raiz in (todos_los_objetos or []):
        for d in recolectar_diccionarios_recursivo(raiz):
            if es_diccionario_traduccion_ui(d):
                continue

            es_objeto_jugador_individual = (
                ("team_radiant" not in d and "team_dire" not in d and "picks" not in d and "bans" not in d
                 and "live_players" not in d and "players" not in d and "players_stats" not in d)
                and (
                    "hero" in d or "player" in d or "hero_id" in d or "player_id" in d
                    or ("team" in d and str(d.get("team")).strip().lower() in ("radiant", "dire", "0", "1"))
                    or ("last_hits" in d and "denies" in d)
                    or ("buyback_cost" in d)
                )
            )
            if es_objeto_jugador_individual and str(d.get("id") or d.get("match_id") or "") != match_id_str:
                if id(d) not in ids_subobjetos_partidas_ajenas:
                    tiene_items_no_vacios = (
                        isinstance(d.get("items"), list)
                        and len(d["items"]) > 0
                        and any(isinstance(it_x, (dict, str, int)) for it_x in d["items"])
                    )
                    team_str_d = str(d.get("team") or "").strip().lower()
                    tiene_identidad_cs = (
                        any(k in d for k in ("player", "player_id", "hero", "hero_id", "hero_name"))
                        or (isinstance(d.get("id"), str) and not d["id"].strip().isdigit() and len(d["id"].strip()) >= 6)
                    ) and team_str_d in ("radiant", "dire", "0", "1")
                    if (
                        (_es_objeto_jugador_live_valido(d) and _pick_tiene_datos_live_reales(d))
                        or (tiene_items_no_vacios and tiene_identidad_cs and "timeSeconds" not in d and "radiant_score" not in d)
                    ):
                        jugadores_sueltos_live.append(d)
                continue

            if "rows" in d and isinstance(d["rows"], list) and len(d["rows"]) > 0:
                primer_elem = d["rows"][0]
                if isinstance(primer_elem, dict) and any(k in primer_elem for k in ["team_radiant", "score_team_radiant", "winner", "team_dire"]):
                    historiales_rows.append(d["rows"])

            id_obj = str(d.get("id") or d.get("match_id") or "")
            es_mismo_id = (id_obj == match_id_str)

            if id_obj and not es_mismo_id and ("score_team_radiant" in d or "best_of_score" in d) and ("team_radiant" in d or "team_radiant_id" in d):
                actual_guardado = partidas_individuales_vistas.get(id_obj)
                if not actual_guardado or len(json.dumps(d, default=str)) > len(json.dumps(actual_guardado, default=str)):
                    partidas_individuales_vistas[id_obj] = d

            tiene_claves_exclusivas_match = any(k in d for k in claves_exclusivas_match)
            tiene_telemetria_live_obj = any(k in d for k in claves_telemetria_live)

            if es_mismo_id or (not id_obj and tiene_claves_exclusivas_match):
                if es_mismo_id and "team_radiant" not in d and not tiene_claves_exclusivas_match and "team_radiant" in diccionario_maestro:
                    continue
                for k, v in d.items():
                    if k == "achievements" and es_diccionario_traduccion_ui(v):
                        continue
                    if k == "tournament_stage" and _es_valor_etapa_torneo_ui(v):
                        continue
                    if not es_mismo_id and k in [
                        "id", "slug", "title", "status", "score_team_radiant", "score_team_dire",
                        "team_radiant", "team_dire", "team_radiant_id", "team_dire_id", "winner",
                        "best_of_score", "game_map_number", "related_matches",
                        "tournament_stage", "tournament_playoffs_round", "tournament_stage_type",
                        "premium_live_status", "premium_live_type",
                    ]:
                        continue

                    if k == "picks" and isinstance(v, list):
                        picks_con_live = tiene_telemetria_live_obj or any(
                            _pick_tiene_datos_live_reales(pk) for pk in v if isinstance(pk, dict)
                        )
                        diccionario_maestro["picks"] = _fusionar_picks_cyberscore(
                            diccionario_maestro.get("picks"), v, preferir_nuevo_live=picks_con_live
                        )
                    elif k in ("team_radiant", "team_dire", "tournament", "achievements") and isinstance(v, dict) and isinstance(diccionario_maestro.get(k), dict):
                        for sub_k, sub_v in v.items():
                            if es_valor_mas_rico(diccionario_maestro[k].get(sub_k), sub_v, sub_k):
                                diccionario_maestro[k][sub_k] = sub_v
                    elif es_valor_mas_rico(
                        diccionario_maestro.get(k),
                        v,
                        k,
                        preferir_nuevo_live=(tiene_telemetria_live_obj and (k in _CAMPOS_NUMERICOS_MONOTONICOS or k in _CAMPOS_LIVE_VOLATILES)),
                    ):
                        diccionario_maestro[k] = v

        serie_graph = _extraer_serie_grafico_xp_recursivo(raiz)
        if serie_graph:
            actual_graph = diccionario_maestro.get("__cyberscore_graph_series__")
            if not isinstance(actual_graph, list) or len(serie_graph) > len(actual_graph):
                diccionario_maestro["__cyberscore_graph_series__"] = serie_graph

    if jugadores_sueltos_live:
        if isinstance(diccionario_maestro.get("picks"), list) and diccionario_maestro["picks"]:
            diccionario_maestro["picks"] = _fusionar_picks_cyberscore(
                diccionario_maestro["picks"], jugadores_sueltos_live, preferir_nuevo_live=True
            )
        else:
            picks_sueltos_fus = _fusionar_picks_cyberscore([], jugadores_sueltos_live, preferir_nuevo_live=True)
            con_identidad_hero = sum(
                1 for pk in picks_sueltos_fus
                if isinstance(pk.get("hero"), dict) or pk.get("hero_id") or pk.get("hero_name")
            )
            if con_identidad_hero >= 6:
                diccionario_maestro["picks"] = picks_sueltos_fus

    return diccionario_maestro, historiales_rows, partidas_individuales_vistas


def _contar_picks_con_items_cyberscore(match_dict):
    if not isinstance(match_dict, dict):
        return 0
    cont = 0
    for pk in (match_dict.get("picks") or []):
        if not isinstance(pk, dict):
            continue
        its = pk.get("items")
        if not (isinstance(its, list) and len(its) > 0):
            for sub_k in ("live", "live_stats", "player_stats"):
                sub = pk.get(sub_k)
                if isinstance(sub, dict) and isinstance(sub.get("items"), list) and len(sub["items"]) > 0:
                    its = sub["items"]
                    break
        if isinstance(its, list) and len(its) > 0:
            cont += 1
    if cont < 6 and isinstance(match_dict.get("__cyberscore_statistics__"), (dict, list)):
        lista_st = _buscar_listas_jugadores_statistics(match_dict["__cyberscore_statistics__"]) or []
        cont_st = sum(
            1 for p in lista_st
            if isinstance(p, dict) and isinstance(p.get("items"), list) and len(p["items"]) > 0
        )
        cont = max(cont, cont_st)
    return cont
