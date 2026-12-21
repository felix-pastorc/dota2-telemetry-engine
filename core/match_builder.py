from datetime import datetime, timezone
import re
import statistics

import config
from core import meta_apis, patch_sync
from core.cyberscore_parser import (
    _enriquecer_match_con_cyberscore_statistics,
    _es_valor_etapa_torneo_ui,
    _sanitizar_sin_cuotas_ni_win_chance,
    decodificar_estructuras_en_vivo,
    es_diccionario_traduccion_ui,
    extraer_curva_xp_cyberscore,
    extraer_jugadores_live_cyberscore,
    extraer_orden_picks_cyberscore,
    formatear_tiempo_y_fase,
    formatear_ventaja_oro,
    limpiar_falsos_ceros_heroes_live,
    obtener_segundos_reloj_cyberscore,
)
from core.match_sections import (
    construir_lineups_y_alerts,
    construir_live_state_bloque,
)
from core.meta_apis import (
    calcular_key_deltas_draft,
    construir_draft_matchups_stratz,
    construir_lane_matchups,
    obtener_matchups_draft_stratz,
)
from core.patch_sync import (
    construir_patch_grounding,
    sincronizar_parche_valve,
)
from core.series_odds import (  # noqa: F401
    construir_resumen_cuotas_mercado,
    resolver_serie_y_mapas,
)
from core.stats import (
    _tupla_version_parche,
    limpiar_y_resumir_historial,
    normalizar_texto,
)
from core.steam_live import enriquecer_con_steam_live


def estructurar_datos_para_apuestas(match, meta_immortal, meta_pro, serie_manual=None, estado_patch=None, log_cb=None):
    """
    Construye el JSON ciego simétrico para Gemini (sin cuotas, sin veredictos ni first_blood)
    y retorna aparte `contexto_privado` con las cuotas para visualización humana.
    """
    if not match or not isinstance(match, dict):
        return None

    match = dict(match)
    if isinstance(match.get("__cyberscore_statistics__"), (dict, list)):
        _enriquecer_match_con_cyberscore_statistics(match, match["__cyberscore_statistics__"])

    torneo_data = match.get("tournament")
    if isinstance(torneo_data, dict):
        nombre_torneo = torneo_data.get("name") or torneo_data.get("title") or "Torneo no especificado"
    elif isinstance(torneo_data, str):
        nombre_torneo = torneo_data
    else:
        nombre_torneo = "Torneo no especificado"

    patch_data = match.get("patch")
    estado_patch_ef = estado_patch or patch_sync._ULTIMO_ESTADO_PARCHE or sincronizar_parche_valve(
        game_versions_stratz=meta_apis._ULTIMAS_VERSIONES_STRATZ,
        patch_cyberscore=patch_data,
        log_cb=log_cb,
    )

    nombre_cs_patch = ""
    if isinstance(patch_data, dict):
        nombre_cs_patch = str(patch_data.get("name") or patch_data.get("title") or "").strip()
    elif isinstance(patch_data, str):
        nombre_cs_patch = patch_data.strip()

    tupla_cs = _tupla_version_parche(nombre_cs_patch)
    tupla_ef = _tupla_version_parche(str(estado_patch_ef.get("patch") or ""))
    if tupla_cs and (tupla_ef is None or tupla_cs > tupla_ef):
        estado_patch_ef = sincronizar_parche_valve(
            game_versions_stratz=meta_apis._ULTIMAS_VERSIONES_STRATZ,
            patch_cyberscore=patch_data,
            log_cb=log_cb,
        )

    dias_patch_act = int(estado_patch_ef.get("patch_age_days", 15))
    dias_major_act = int(estado_patch_ef.get("major_patch_age_days", 15))

    team_radiant = match.get("team_radiant") if isinstance(match.get("team_radiant"), dict) else {}
    team_dire = match.get("team_dire") if isinstance(match.get("team_dire"), dict) else {}

    nombre_rad = team_radiant.get("name") or "Radiant"
    nombre_dire = team_dire.get("name") or "Dire"
    slug_rad = (team_radiant.get("slug") or "").lower()
    slug_dire = (team_dire.get("slug") or "").lower()
    id_rad = match.get("team_radiant_id") or team_radiant.get("id")
    id_dire = match.get("team_dire_id") or team_dire.get("id")

    equipo_radiant_slug = re.sub(r"[^A-Za-z0-9_\-]", "_", nombre_rad.replace(" ", "_"))
    equipo_dire_slug = re.sub(r"[^A-Za-z0-9_\-]", "_", nombre_dire.replace(" ", "_"))

    reloj_cs = obtener_segundos_reloj_cyberscore(match)
    tiempo_str, fase_juego = formatear_tiempo_y_fase(match)
    info_oro = formatear_ventaja_oro(match, nombre_rad, nombre_dire)
    num_mapa, marcador_serie, lectura_serie, desglose_mapas = resolver_serie_y_mapas(
        match, id_rad, id_dire, nombre_rad, nombre_dire, serie_manual
    )

    score_kills_rad = int(match.get("score_team_radiant") or 0)
    score_kills_dire = int(match.get("score_team_dire") or 0)

    raw_ach = match.get("achievements")
    objetivos_limpios = {}
    _ach_whitelist = {
        "first_10kills", "first_building_kill", "first_roshan",
        "first_tower", "first_barracks", "first_aegis",
    }
    if isinstance(raw_ach, dict) and not es_diccionario_traduccion_ui(raw_ach):
        for k_ach, v_ach in raw_ach.items():
            if str(k_ach).strip().lower() not in _ach_whitelist:
                continue
            if v_ach == "radiant":
                objetivos_limpios[k_ach] = f"{nombre_rad} (Radiant)"
            elif v_ach == "dire":
                objetivos_limpios[k_ach] = f"{nombre_dire} (Dire)"
            else:
                objetivos_limpios[k_ach] = v_ach

    formato_serie = f"BO{int(match.get('best_of') or 1)}"
    wins_rad_serie, wins_dire_serie = 0, 0
    m_wins_serie = re.search(r"(\d+)\s*-\s*(\d+)", str(marcador_serie or ""))
    if m_wins_serie:
        wins_rad_serie = int(m_wins_serie.group(1))
        wins_dire_serie = int(m_wins_serie.group(2))

    resumen_cuotas = construir_resumen_cuotas_mercado(
        match.get("odds"), id_rad, id_dire, slug_rad, slug_dire,
        nombre_rad, nombre_dire, formato_serie, num_mapa, marcador_serie,
        wins_rad_serie, wins_dire_serie, log_cb=log_cb,
    )

    bans_por_equipo = {"radiant": [], "dire": []}
    for b in (match.get("bans") or []):
        if not isinstance(b, dict):
            continue
        b_hero = b.get("hero")
        b_hero_name = (b_hero.get("name") or b_hero.get("title")) if isinstance(b_hero, dict) else (b_hero if isinstance(b_hero, str) else None)
        if b_hero_name and b.get("team") in ("radiant", "dire"):
            bans_por_equipo[b["team"]].append(b_hero_name)

    picks_raw = [p for p in (match.get("picks") or []) if isinstance(p, dict)]
    lineup_por_lado, ranks_por_lado, heroes_rad_info, heroes_dire_info, stat_alerts = construir_lineups_y_alerts(
        picks_raw, meta_immortal, meta_pro, estado_patch_ef,
        nombre_rad, nombre_dire, dias_patch_act, dias_major_act,
    )

    ids_rad = [h["hero_id"] for h in heroes_rad_info]
    ids_dire = [h["hero_id"] for h in heroes_dire_info]
    deltas_por_hid = {}
    if config.CONSULTAR_MATCHUPS_PUBS_STRATZ:
        mapa_matchups = obtener_matchups_draft_stratz(ids_rad, ids_dire, log_cb=log_cb)
        deltas_por_hid = calcular_key_deltas_draft(heroes_rad_info, heroes_dire_info, mapa_matchups)
    draft_matchups_stratz = construir_draft_matchups_stratz(heroes_rad_info, heroes_dire_info, log_cb=log_cb)
    lane_matchups = construir_lane_matchups(heroes_rad_info, heroes_dire_info)

    steam_info = enriquecer_con_steam_live(
        match, reloj_cs, heroes_rad_info, heroes_dire_info, nombre_rad, nombre_dire, log_cb=log_cb
    )
    pick_order_source = steam_info.get("pick_order_source", "unavailable")
    pick_order_by_team = steam_info.get("pick_order_by_team")
    orden_picks_hid = steam_info.get("team_pick_order_by_hid") or {}
    orden_picks_hero_norm = {}

    steam_picks_completos = (
        pick_order_source == "steam_scoreboard"
        and isinstance(pick_order_by_team, dict)
        and len(pick_order_by_team.get("radiant") or []) >= 5
        and len(pick_order_by_team.get("dire") or []) >= 5
    )
    if not steam_picks_completos:
        cs_pick_by_team, cs_ord_hid, cs_ord_hero = extraer_orden_picks_cyberscore(match)
        if cs_pick_by_team and (cs_pick_by_team.get("radiant") or cs_pick_by_team.get("dire")):
            pick_order_source = "cyberscore_picks"
            pick_order_by_team = cs_pick_by_team
            orden_picks_hid = cs_ord_hid
            orden_picks_hero_norm = cs_ord_hero
        else:
            pick_order_source = "unavailable"
            pick_order_by_team = None
            orden_picks_hid = {}
            orden_picks_hero_norm = {}

    deltas_pub_candidatos = []
    for lado_k in ("radiant", "dire"):
        for item_p in lineup_por_lado[lado_k]:
            hid_tmp = item_p.pop("hero_id_tmp", None)
            h_norm_tmp = normalizar_texto(item_p.get("hero") or "")
            if hid_tmp:
                if hid_tmp in deltas_por_hid:
                    deltas_h = deltas_por_hid[hid_tmp]
                    deltas_pro = [d for d in deltas_h if d.get("source") == "opendota_pro"]
                    if deltas_pro:
                        item_p["key_deltas"] = deltas_pro
                    for d_pub in deltas_h:
                        if d_pub.get("source") == "sub8500_immortal":
                            deltas_pub_candidatos.append((
                                abs(float(d_pub.get("delta_pp") or 0.0)),
                                item_p["hero"], d_pub.get("type", ""), d_pub.get("target", ""),
                                float(d_pub.get("delta_pp") or 0.0),
                            ))
                if hid_tmp in orden_picks_hid:
                    item_p["team_pick_order"] = orden_picks_hid[hid_tmp]
            if item_p["team_pick_order"] is None and h_norm_tmp in orden_picks_hero_norm:
                item_p["team_pick_order"] = orden_picks_hero_norm[h_norm_tmp]
            if pick_order_source == "unavailable" and item_p.get("team_pick_order") is None:
                item_p.pop("team_pick_order", None)
        lineup_por_lado[lado_k].sort(key=lambda x: x["pos"] if isinstance(x.get("pos"), int) else 99)

    if config.CONSULTAR_MATCHUPS_PUBS_STRATZ and deltas_pub_candidatos:
        deltas_pub_candidatos.sort(key=lambda x: x[0], reverse=True)
        stratz_pub_resumen = ", ".join(
            f"{h_o} {t_d} {t_t} ({val_d:+.1f}pp)" for _, h_o, t_d, t_t, val_d in deltas_pub_candidatos[:3]
        )
    else:
        stratz_pub_resumen = ""

    hist_consolidado = match.get("historiales_consolidados") or {}
    rad_rows = hist_consolidado.get("radiant") or []
    dire_rows = hist_consolidado.get("dire") or []
    h2h_rows = hist_consolidado.get("h2h") or []

    def _ranks_equipo(lado_k, team_dict):
        ranks = [r for r in (ranks_por_lado[lado_k] or []) if isinstance(r, int) and r > 0]
        if ranks:
            return ranks
        if isinstance(team_dict.get("team_players"), list):
            return [
                int(tp["player"]["leaderboard_rank"])
                for tp in team_dict["team_players"]
                if isinstance(tp, dict) and isinstance(tp.get("player"), dict)
                and isinstance(tp["player"].get("leaderboard_rank"), int)
                and tp["player"]["leaderboard_rank"] > 0
            ]
        return []

    def _promedio_rank_equipo(lado_k, team_dict):
        ranks = _ranks_equipo(lado_k, team_dict)
        return round(sum(ranks) / len(ranks), 1) if ranks else None

    def _mediana_rank_equipo(lado_k, team_dict):
        ranks = _ranks_equipo(lado_k, team_dict)
        if not ranks:
            return None
        med = statistics.median(ranks)
        return int(med) if float(med).is_integer() else round(float(med), 1)

    def _formatear_season_record(team_dict):
        w_raw = team_dict.get("win_count")
        l_raw = team_dict.get("lose_count")
        wr_raw = team_dict.get("winrate")
        w_val = int(w_raw or 0) if not isinstance(w_raw, bool) else 0
        l_val = int(l_raw or 0) if not isinstance(l_raw, bool) else 0
        wr_val = wr_raw if (wr_raw is not None and not isinstance(wr_raw, bool)) else 0
        if (w_val + l_val) == 0 and (wr_raw is None or wr_val == 0):
            return None
        return f"{wr_val}% ({w_val}W - {l_val}L)"

    teams_json = [
        {
            "team_name": nombre_rad, "side": "Radiant",
            "season_record": _formatear_season_record(team_radiant),
            "avg_leaderboard_rank": _promedio_rank_equipo("radiant", team_radiant),
            "median_leaderboard_rank": _mediana_rank_equipo("radiant", team_radiant),
            "recent_form": limpiar_y_resumir_historial(rad_rows, id_rad, nombre_rad, estado_patch_ef),
            "lineup": lineup_por_lado["radiant"],
        },
        {
            "team_name": nombre_dire, "side": "Dire",
            "season_record": _formatear_season_record(team_dire),
            "avg_leaderboard_rank": _promedio_rank_equipo("dire", team_dire),
            "median_leaderboard_rank": _mediana_rank_equipo("dire", team_dire),
            "recent_form": limpiar_y_resumir_historial(dire_rows, id_dire, nombre_dire, estado_patch_ef),
            "lineup": lineup_por_lado["dire"],
        },
    ]

    head_to_head_resumen = limpiar_y_resumir_historial(
        h2h_rows, id_rad, nombre_rad, estado_patch_ef, max_pre_parche_antiguas=2
    )
    head_to_head_resumen["perspective_team"] = nombre_rad

    median_rank_rad = teams_json[0]["median_leaderboard_rank"]
    median_rank_dir = teams_json[1]["median_leaderboard_rank"]
    sin_rank = sum(1 for j in (lineup_por_lado["radiant"] + lineup_por_lado["dire"]) if j.get("leaderboard_rank") in (None, 0))
    es_tier_riesgo = (
        (median_rank_rad is None) or (median_rank_dir is None)
        or (median_rank_rad > 500) or (median_rank_dir > 500) or (sin_rank >= 6)
    )
    tier_integrity_flag = "tier_3_4_high_risk" if es_tier_riesgo else "ok"
    if tier_integrity_flag == "tier_3_4_high_risk":
        stat_alerts.insert(
            0,
            "ALERTA INTEGRIDAD TIER 3/4: Jugadores sin rango Immortal o liga de baja jerarquía (alto riesgo de varianza extrema / 322)",
        )

    estructuras_vivo = decodificar_estructuras_en_vivo(
        match, steam_scoreboard_sync=steam_info.get("steam_scoreboard_sync")
    )

    cs_heroes_live, cs_nw_dist, cs_live_source = extraer_jugadores_live_cyberscore(
        match, heroes_rad_info, heroes_dire_info
    )
    steam_heroes_live = steam_info.get("heroes_live")
    if cs_live_source == "cyberscore_live_plus" and cs_heroes_live is not None:
        heroes_live_final, nw_dist_final, live_players_source = cs_heroes_live, cs_nw_dist, "cyberscore_live_plus"
    elif steam_heroes_live is not None:
        heroes_live_final, nw_dist_final, live_players_source = steam_heroes_live, steam_info.get("nw_distribution"), "steam_synced"
    elif cs_heroes_live is not None:
        heroes_live_final, nw_dist_final, live_players_source = cs_heroes_live, cs_nw_dist, (cs_live_source or "cyberscore_live")
    else:
        heroes_live_final, nw_dist_final, live_players_source = None, None, None

    if isinstance(heroes_live_final, list) and heroes_live_final:
        heroes_live_final = limpiar_falsos_ceros_heroes_live(heroes_live_final, reloj_cs, live_players_source)

    _items_sinteticos_norm = {"aghanimsblessing", "aghanimsshard", "moonshardconsumed"}
    heroes_con_items_reales = sum(
        1 for h_live in (heroes_live_final or [])
        if isinstance(h_live, dict)
        and any(it and normalizar_texto(str(it)) not in _items_sinteticos_norm for it in (h_live.get("key_items") or []))
    )
    if live_players_source == "cyberscore_live" and heroes_con_items_reales >= 6:
        live_players_source = "cyberscore_live_plus"
    steam_live_status_raw = steam_info.get("steam_live_status", "unavailable")
    if live_players_source in ("steam_synced", "cyberscore_live_plus") or heroes_con_items_reales >= 6:
        delayed_snap_final = None
        if steam_live_status_raw == "delayed_snapshot" and live_players_source == "cyberscore_live_plus":
            steam_live_status_final = "superseded_by_cyberscore_live_plus"
        else:
            steam_live_status_final = steam_live_status_raw
    else:
        delayed_snap_final = steam_info.get("steam_delayed_snapshot")
        steam_live_status_final = steam_live_status_raw
    xp_info = extraer_curva_xp_cyberscore(match, nombre_rad, nombre_dire)

    gold_diff_pre = int(info_oro.get("diferencia_exacta_oro") or 0)
    if gold_diff_pre == 0 and isinstance(heroes_live_final, list) and heroes_live_final:
        r_nw_pre = sum(int(h.get("nw") or 0) for h in heroes_live_final if h.get("side") == "Radiant")
        d_nw_pre = sum(int(h.get("nw") or 0) for h in heroes_live_final if h.get("side") == "Dire")
        if r_nw_pre > 0 and d_nw_pre > 0:
            gold_diff_pre = r_nw_pre - d_nw_pre

    es_pre_horn_inactivo = (
        reloj_cs is not None and reloj_cs <= 0
        and (score_kills_rad + score_kills_dire) == 0 and abs(gold_diff_pre) < 500
    )
    status_match = str(match.get("status") or "").strip().lower()
    estados_live_validos = {"online", "ended", "ended_series", "pause", "pause_in_match"}
    tiene_torre_caida = (
        isinstance(match.get("towers_state"), list)
        and len(match.get("towers_state")) > 0
        and isinstance(match["towers_state"][-1], dict)
        and (
            "0" in str(match["towers_state"][-1].get("value_radiant") or "")
            or "0" in str(match["towers_state"][-1].get("value_dire") or "")
        )
    )
    tiene_actividad_en_vivo = (
        (reloj_cs is not None and reloj_cs > 0)
        or (score_kills_rad + score_kills_dire) > 0
        or abs(gold_diff_pre) >= 500
        or (not es_pre_horn_inactivo and heroes_live_final is not None)
        or (not es_pre_horn_inactivo and delayed_snap_final is not None)
        or (tiene_torre_caida and status_match in {"online", "pause", "pause_in_match"})
    )
    if es_pre_horn_inactivo:
        es_modo_live, mode_str = False, "pre_match_post_draft"
        heroes_live_final, nw_dist_final, delayed_snap_final, live_players_source = None, None, None, None
    else:
        es_modo_live = (status_match in estados_live_validos) and tiene_actividad_en_vivo
        mode_str = "ended" if status_match in ("ended", "ended_series") else ("live" if es_modo_live else "pre_match_post_draft")

    live_state = (
        construir_live_state_bloque(
            match, nombre_rad, nombre_dire, reloj_cs, tiempo_str, fase_juego,
            score_kills_rad, score_kills_dire, info_oro, estructuras_vivo,
            objetivos_limpios, nw_dist_final, heroes_live_final, delayed_snap_final,
            live_players_source, steam_info, xp_info,
        )
        if es_modo_live
        else None
    )

    live_key_items = []
    if isinstance(heroes_live_final, list):
        for h_live in heroes_live_final:
            if isinstance(h_live, dict):
                live_key_items.extend(h_live.get("key_items") or [])
    if isinstance(delayed_snap_final, dict):
        for h_snap in (delayed_snap_final.get("confirmed_builds") or []):
            if isinstance(h_snap, dict):
                live_key_items.extend(h_snap.get("completed_items") or [])

    if status_match in ("ended", "ended_series"):
        match_stage = "ended"
    elif es_modo_live and status_match in ("pause", "pause_in_match"):
        match_stage = "paused"
    elif es_modo_live:
        match_stage = "live"
    elif (len(lineup_por_lado["radiant"]) + len(lineup_por_lado["dire"])) < 10:
        match_stage = "pre_draft"
    elif es_pre_horn_inactivo or (reloj_cs is not None and reloj_cs <= 0):
        match_stage = "pre_horn"
    else:
        match_stage = "post_draft"

    patch_grounding = construir_patch_grounding(
        heroes_rad_info + heroes_dire_info,
        estado_patch_ef,
        live_key_items=live_key_items,
        mode=mode_str,
        log_cb=log_cb,
    )

    missing_signals = []
    if pick_order_source == "unavailable":
        missing_signals.append("pick_order")
    if draft_matchups_stratz is None:
        missing_signals.append("draft_matchups_stratz")
    if all(j.get("hero_immortal_meta") is None for j in (lineup_por_lado["radiant"] + lineup_por_lado["dire"])):
        missing_signals.append("hero_immortal_meta")
    if live_state is not None:
        if "xp_lead" not in live_state:
            missing_signals.append("xp_lead")
        if live_state.get("gold_lead") is None:
            missing_signals.append("gold_lead")
        hl_check = live_state.get("heroes_live")
        if not isinstance(hl_check, list) or not hl_check:
            missing_signals.append("heroes_live")
        else:
            if not any(("lh" in h or "dn" in h) for h in hl_check if isinstance(h, dict)):
                missing_signals.append("lh_dn")
            if not any("xpm" in h for h in hl_check if isinstance(h, dict)):
                missing_signals.append("xpm")
            if not any("ult_ready" in h for h in hl_check if isinstance(h, dict)):
                missing_signals.append("ult_ready")
            if not any(bool(h.get("key_items")) for h in hl_check if isinstance(h, dict)):
                missing_signals.append("key_items")

    etapa_torneo_raw = match.get("tournament_stage")
    etapa_torneo_limpia = None if _es_valor_etapa_torneo_ui(etapa_torneo_raw) else etapa_torneo_raw

    meta_context = {
        "schema_version": config.PAYLOAD_SCHEMA_VERSION,
        "extracted_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "id_numerico": match.get("id"),
        "titulo": match.get("title") or f"{nombre_rad} vs {nombre_dire}",
        "torneo": nombre_torneo,
        "etapa_torneo": etapa_torneo_limpia,
        "formato": formato_serie,
        "numero_mapa_actual": num_mapa,
        "marcador_serie": marcador_serie,
        "lectura_serie": lectura_serie,
        "patch": estado_patch_ef["patch"],
        "major_patch": estado_patch_ef["major_patch"],
        "patch_type": estado_patch_ef["patch_type"],
        "patch_age_days": dias_patch_act,
        "major_patch_age_days": dias_major_act,
        "patch_regime": estado_patch_ef["patch_regime"],
        "mode": mode_str,
        "match_stage": match_stage,
        "feed_delay_sec": steam_info.get("feed_delay_sec") if live_players_source == "steam_synced" else None,
        "steam_live_status": steam_live_status_final,
        "tier_integrity_flag": tier_integrity_flag,
        "missing_signals": missing_signals,
    }
    if live_players_source:
        meta_context["live_players_source"] = live_players_source

    payload_ciego = _sanitizar_sin_cuotas_ni_win_chance({
        "meta_context": meta_context,
        "stat_alerts": stat_alerts,
        "series_maps_breakdown": desglose_mapas,
        "head_to_head": head_to_head_resumen,
        "patch_grounding": patch_grounding,
        "draft_meta": {
            "bans": bans_por_equipo,
            "pick_order_source": pick_order_source,
            "pick_order_by_team": pick_order_by_team,
            "lane_matchups": lane_matchups,
            "draft_matchups_stratz": draft_matchups_stratz,
        },
        "teams": teams_json,
        "live_state": live_state,
    })

    gold_summary_priv = info_oro.get("lectura_rapida")
    if live_state and isinstance(live_state.get("gold_lead"), dict) and live_state["gold_lead"].get("radiant_diff") is not None:
        gl_priv = live_state["gold_lead"]
        if not gold_summary_priv or gl_priv.get("source") != "cyberscore_networth_curve":
            rd_priv = int(gl_priv["radiant_diff"])
            if rd_priv == 0:
                gold_summary_priv = "Empate de oro (0)"
            else:
                gold_summary_priv = f"+{abs(rd_priv):,} de oro a favor de {gl_priv.get('leader') or (nombre_rad if rd_priv > 0 else nombre_dire)}"

    contexto_privado = {
        "equipo_radiant": nombre_rad,
        "equipo_dire": nombre_dire,
        "resumen_cuotas_mercado": resumen_cuotas,
        "minuto_partida": tiempo_str,
        "kills_str": f"{score_kills_rad} - {score_kills_dire}",
        "gold_summary": gold_summary_priv,
        "live_players_source": live_players_source,
        "steam_matched": steam_info.get("matched_game", False),
        "steam_synced": live_players_source == "steam_synced",
        "steam_delay_sec": steam_info.get("steam_delay_sec"),
        "steam_live_status": steam_live_status_final,
        "steam_snapshot_type": delayed_snap_final.get("snapshot_type") if isinstance(delayed_snap_final, dict) else None,
        "stratz_pub_deltas_resumen": stratz_pub_resumen,
    }

    return payload_ciego, contexto_privado, equipo_radiant_slug, equipo_dire_slug
