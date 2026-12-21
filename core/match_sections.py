from core.cyberscore_parser import clasificar_magnitud_ventaja_oro
from core.meta_apis import calcular_winrate_blended_heroe
from core.patch_sync import _heroe_tocado_mayor_en_parche_letra, clasificar_heroe_en_parche_actual
from core.stats import (
    _formatear_segundos_mmss,
    clasificar_fiabilidad,
    empirical_bayes_wr,
    normalizar_texto,
    wilson_ci_95,
)


def construir_lineups_y_alerts(
    picks_raw, meta_immortal, meta_pro, estado_patch_ef,
    nombre_rad, nombre_dire, dias_patch_act, dias_major_act,
):
    """Construye los lineups de Radiant/Dire, ranks, info de cruces y stat_alerts."""
    lineup_por_lado = {"radiant": [], "dire": []}
    ranks_por_lado = {"radiant": [], "dire": []}
    heroes_rad_info = []
    heroes_dire_info = []
    stat_alerts = []

    for pick in picks_raw:
        lado = pick.get("team")
        if lado not in ("radiant", "dire"):
            continue

        tipo_jugador = pick.get("type") or "default"
        j_data = pick.get("player") if isinstance(pick.get("player"), dict) else {}
        h_data = pick.get("hero") if isinstance(pick.get("hero"), dict) else {}

        nombre_jugador = (j_data.get("game_name") or j_data.get("name") or "Jugador").strip()
        pos_raw = j_data.get("role")
        try:
            pos_int = int(pos_raw)
            pos_jugador = pos_int if 1 <= pos_int <= 5 else None
        except Exception:
            pos_jugador = None

        rank_immortal = j_data.get("leaderboard_rank")
        h_name = (h_data.get("name") or h_data.get("title") or "Héroe").strip()
        h_key = normalizar_texto(h_name)
        raw_h_stats = h_data.get("stats")
        tiene_h_stats = isinstance(raw_h_stats, dict)
        h_stats = raw_h_stats if tiene_h_stats else {}

        if isinstance(rank_immortal, int) and rank_immortal > 0:
            ranks_por_lado[lado].append(rank_immortal)

        meta_pr = meta_pro.get(h_key, {
            "hero_id": None, "ranking_picks_pro": 999, "ranking_contest_pro": 999,
            "picks_pro": 0, "wins_pro": 0, "bans_pro": 0,
            "eb_wr": 50.0, "wilson_95": [0.0, 0.0], "reliability": "NO_FIABLE",
            "fallback_immortal": {"hero_id": None, "winrate": 0.0, "partidas_semana": 0},
        })
        meta_im = meta_immortal.get(h_key)
        es_fallback_opendota = False
        if not meta_im or (meta_im.get("partidas_semana", 0) == 0 and meta_im.get("partidas_24h", 0) == 0):
            meta_im = meta_pr.get("fallback_immortal", {
                "hero_id": None, "winrate": 0.0, "winrate_combinado": 0.0,
                "wr_24h": 0.0, "partidas_24h": 0, "wr_semana": 0.0,
                "partidas_semana": 0, "criterio_mezcla": "Fallback OpenDota Immortal",
            })
            es_fallback_opendota = True

        hero_id_oficial = meta_im.get("hero_id") or h_data.get("id_steam") or meta_pr.get("hero_id")
        try:
            hero_id_oficial = int(hero_id_oficial) if hero_id_oficial is not None else None
        except Exception:
            hero_id_oficial = None

        patch_status = clasificar_heroe_en_parche_actual(hero_id_oficial, estado_patch_ef)

        dias_blend = dias_major_act
        if (
            _heroe_tocado_mayor_en_parche_letra(hero_id_oficial)
            and estado_patch_ef.get("patch_type") == "letter"
            and dias_patch_act < dias_major_act
        ):
            dias_blend = dias_patch_act

        if not es_fallback_opendota:
            wr_imm_final, _ = calcular_winrate_blended_heroe(
                meta_im.get("wr_24h", 0.0), meta_im.get("partidas_24h", 0),
                meta_im.get("wr_semana", meta_im.get("winrate", 0.0)), meta_im.get("partidas_semana", 0),
                dias_blend,
            )
        else:
            wr_imm_final = meta_im.get("winrate_combinado", meta_im.get("winrate", 0.0))

        partidas_heroe = int(h_stats.get("games_count") or h_stats.get("matches") or 0)
        wins_heroe = int(h_stats.get("wins_count") or 0)
        try:
            wr_heroe_jugador = float(h_stats.get("winrate") if h_stats.get("winrate") is not None else 0.0)
        except Exception:
            wr_heroe_jugador = 0.0
        if wins_heroe == 0 and partidas_heroe > 0 and wr_heroe_jugador > 0.0:
            wins_heroe = int(round((wr_heroe_jugador / 100.0) * partidas_heroe))
        wins_heroe = max(0, min(partidas_heroe, wins_heroe))

        if hero_id_oficial:
            wr_sem_heroe = float(meta_im.get("wr_semana") or 0.0)
            info_cruce = {
                "hero_id": hero_id_oficial, "heroe": h_name, "pos": pos_jugador,
                "jugador": nombre_jugador,
                "wr_base_immortal": wr_imm_final if wr_imm_final > 0 else (wr_sem_heroe or 50.0),
            }
            (heroes_rad_info if lado == "radiant" else heroes_dire_info).append(info_cruce)

        eb_wr_jug = empirical_bayes_wr(wins_heroe, partidas_heroe, prior=0.50, k=12)
        w95_jug = wilson_ci_95(wins_heroe, partidas_heroe)
        _ = clasificar_fiabilidad(partidas_heroe)

        condicion_plantilla = "SUPLENTE (STAND-IN)" if tipo_jugador == "stand_in" else "Titular"
        nom_eq_pick = nombre_rad if lado == "radiant" else nombre_dire

        if not tiene_h_stats:
            player_hero_pro_val = None
        elif partidas_heroe >= 8:
            player_hero_pro_val = {"games": partidas_heroe, "wins": wins_heroe, "eb_wr": eb_wr_jug}
            if w95_jug[0] > 60.0 or (partidas_heroe >= 20 and w95_jug[0] >= 55.0):
                stat_alerts.append(
                    f"Especialista: {nombre_jugador} ({nom_eq_pick}) en {h_name} "
                    f"({wins_heroe}W/{partidas_heroe}G, Wilson inf {w95_jug[0]}%)"
                )
            elif w95_jug[1] < 40.0:
                stat_alerts.append(
                    f"Debilidad: {nombre_jugador} ({nom_eq_pick}) en {h_name} "
                    f"({wins_heroe}W/{partidas_heroe}G, Wilson sup {w95_jug[1]}%)"
                )
        elif partidas_heroe >= 1:
            player_hero_pro_val = {"games": partidas_heroe, "wins": wins_heroe, "sample": "low"}
        else:
            player_hero_pro_val = {"games": 0, "wins": 0, "sample": "none"}

        if condicion_plantilla == "SUPLENTE (STAND-IN)":
            stat_alerts.append(f"Suplente (Stand-in): {nombre_jugador} ({nom_eq_pick}) jugando {h_name}")

        if dias_patch_act <= 3 and patch_status == "major_rework_or_shift":
            stat_alerts.append(
                f"Historial obsoleto por parche: {h_name} ({nom_eq_pick}) "
                f"tiene major_rework_or_shift en {estado_patch_ef['patch']} (edad {dias_patch_act}d)"
            )

        picks_pro_val = int(meta_pr.get("picks_pro", 0) or 0)
        wins_pro_val = int(meta_pr.get("wins_pro", 0) or 0)
        raw_w95_pro = meta_pr.get("wilson_95")
        if isinstance(raw_w95_pro, (list, tuple)) and len(raw_w95_pro) == 2:
            w95_pro = [float(raw_w95_pro[0]), float(raw_w95_pro[1])]
        else:
            w95_pro = wilson_ci_95(wins_pro_val, picks_pro_val)
        rel_pro = meta_pr.get("reliability") or clasificar_fiabilidad(picks_pro_val)

        lineup_por_lado[lado].append({
            "team_pick_order": None,
            "pos": pos_jugador,
            "player": nombre_jugador,
            "condicion_plantilla": condicion_plantilla,
            "leaderboard_rank": rank_immortal,
            "hero": h_name,
            "hero_id_tmp": hero_id_oficial,
            "patch_status": patch_status,
            "player_hero_pro": player_hero_pro_val,
            "hero_pro_30d_rolling": {
                "picks": picks_pro_val,
                "bans": meta_pr.get("bans_pro", 0),
                "ranking_picks": meta_pr.get("ranking_picks_pro", 999),
                "ranking_disputa": meta_pr.get("ranking_contest_pro", 999),
                "eb_wr": meta_pr.get("eb_wr", 50.0),
                "wilson_95": w95_pro,
                "reliability": rel_pro,
            },
        })

    for lado_k, info_lado in (("radiant", heroes_rad_info), ("dire", heroes_dire_info)):
        jugadores_lado = lineup_por_lado[lado_k]
        if len(jugadores_lado) != 5:
            continue
        sin_pos_items = [j for j in jugadores_lado if j.get("pos") is None]
        con_pos_vals = [j["pos"] for j in jugadores_lado if isinstance(j.get("pos"), int) and 1 <= j["pos"] <= 5]
        if len(sin_pos_items) == 1 and len(con_pos_vals) == 4 and len(set(con_pos_vals)) == 4:
            missing_pos = next(iter({1, 2, 3, 4, 5} - set(con_pos_vals)))
            item_inferido = sin_pos_items[0]
            item_inferido["pos"] = missing_pos
            item_inferido["pos_inferred"] = True
            hid_inf = item_inferido.get("hero_id_tmp")
            hero_norm_inf = normalizar_texto(item_inferido.get("hero") or "")
            for info_h in info_lado:
                if info_h.get("pos") is None and (
                    (hid_inf is not None and info_h.get("hero_id") == hid_inf)
                    or (hero_norm_inf and normalizar_texto(info_h.get("heroe") or "") == hero_norm_inf)
                ):
                    info_h["pos"] = missing_pos
                    break

    return lineup_por_lado, ranks_por_lado, heroes_rad_info, heroes_dire_info, stat_alerts


def construir_live_state_bloque(
    match, nombre_rad, nombre_dire, reloj_cs, tiempo_str, fase_juego,
    score_kills_rad, score_kills_dire, info_oro, estructuras_vivo,
    objetivos_limpios, nw_dist_final, heroes_live_final, delayed_snap_final,
    live_players_source, steam_info, xp_info,
):
    """Construye el bloque `live_state` (Roshan, kills/min, gold_lead, team_totals y xp_lead)."""
    def _ultimo_valor_campo(val):
        if isinstance(val, list):
            return val[-1] if val else None
        return val

    roshan_phase_val = _ultimo_valor_campo(match.get("roshan_phase"))
    roshan_state_val = _ultimo_valor_campo(match.get("roshan_state"))
    roshan_end_val = _ultimo_valor_campo(match.get("roshan_state_end_seconds"))
    roshan_respawn_val = steam_info.get("roshan_respawn_timer")
    first_roshan_val = objetivos_limpios.pop("first_roshan", None)

    try:
        end_sec_num = int(roshan_end_val or 0)
    except Exception:
        end_sec_num = 0
    try:
        respawn_sec_num = int(roshan_respawn_val or 0)
    except Exception:
        respawn_sec_num = 0

    es_rosh_vivo = (
        (roshan_state_val is True)
        or (isinstance(roshan_state_val, (int, float)) and not isinstance(roshan_state_val, bool) and int(roshan_state_val) == 1)
        or (isinstance(roshan_state_val, str) and roshan_state_val.strip().lower() == "alive")
    )
    end_sec_activo = (end_sec_num > 0) and not (es_rosh_vivo and reloj_cs is not None and end_sec_num <= reloj_cs)

    if first_roshan_val is None and not end_sec_activo and respawn_sec_num == 0:
        roshan_bloque = {"roshan_status": "alive" if es_rosh_vivo else "alive_unclaimed", "first_roshan": None}
    elif respawn_sec_num > 0 or end_sec_activo:
        roshan_bloque = {"roshan_status": "respawning", "first_roshan": first_roshan_val}
        if respawn_sec_num > 0:
            roshan_bloque["respawn_timer_sec"] = respawn_sec_num
        if end_sec_activo:
            roshan_bloque["roshan_state_end_seconds"] = end_sec_num
    else:
        estado_rosh = "alive" if (es_rosh_vivo or roshan_respawn_val == 0) else "unknown"
        roshan_bloque = {"roshan_status": estado_rosh, "first_roshan": first_roshan_val}

    if roshan_phase_val not in (None, "", 0, False):
        roshan_bloque["roshan_phase"] = roshan_phase_val
    objetivos_limpios["roshan"] = roshan_bloque

    kills_per_min = (
        round((score_kills_rad + score_kills_dire) / max(1.0, float(reloj_cs) / 60.0), 2)
        if (reloj_cs is not None and reloj_cs > 60)
        else None
    )

    gold_lead_bloque = {
        "radiant_diff": info_oro["diferencia_exacta_oro"],
        "leader": info_oro["equipo_con_ventaja"],
        "summary": info_oro["lectura_rapida"],
        "magnitude": info_oro["magnitud_ventaja"],
        "trend_3m": info_oro["tendencia_ultimos_3_min"],
        "trend_5m": info_oro["trend_5m"],
        "checkpoints": info_oro["checkpoints"],
        "peak_radiant": info_oro["peak_radiant"],
        "peak_dire": info_oro["peak_dire"],
    }

    team_totals_steam = None
    team_totals_live = None
    if isinstance(heroes_live_final, list) and len(heroes_live_final) > 0:
        rad_nw = sum(int(h.get("nw") or 0) for h in heroes_live_final if h.get("side") == "Radiant")
        dir_nw = sum(int(h.get("nw") or 0) for h in heroes_live_final if h.get("side") == "Dire")
        rad_lvl = sum(int(h.get("lvl") or 0) for h in heroes_live_final if h.get("side") == "Radiant")
        dir_lvl = sum(int(h.get("lvl") or 0) for h in heroes_live_final if h.get("side") == "Dire")
        rad_xp = sum(int(h.get("xp") or 0) for h in heroes_live_final if h.get("side") == "Radiant")
        dir_xp = sum(int(h.get("xp") or 0) for h in heroes_live_final if h.get("side") == "Dire")

        if info_oro["diferencia_exacta_oro"] == 0 and not info_oro.get("checkpoints"):
            if rad_nw > 0 and dir_nw > 0:
                nw_diff_fb = rad_nw - dir_nw
                if nw_diff_fb != 0:
                    abs_nw_fb = abs(nw_diff_fb)
                    equipo_ventaja_fb = nombre_rad if nw_diff_fb > 0 else nombre_dire
                    summary_fb = f"+{abs_nw_fb:,} de oro a favor de {equipo_ventaja_fb}"
                    mag_fb = clasificar_magnitud_ventaja_oro(abs_nw_fb)
                else:
                    equipo_ventaja_fb = "Empate / Sin ventaja registrada"
                    summary_fb = "Empate de oro (0)"
                    mag_fb = "Neutral"
                gold_lead_bloque["radiant_diff"] = nw_diff_fb
                gold_lead_bloque["leader"] = equipo_ventaja_fb
                gold_lead_bloque["summary"] = summary_fb
                gold_lead_bloque["magnitude"] = mag_fb
                gold_lead_bloque["source"] = f"{live_players_source}_sum"

        if live_players_source == "steam_synced":
            raw_tt_steam = steam_info.get("team_totals_steam")
            if isinstance(raw_tt_steam, dict):
                team_totals_steam = dict(raw_tt_steam)
                team_totals_steam.setdefault("source", "steam_synced")
            else:
                sb_sync = steam_info.get("steam_scoreboard_sync") if isinstance(steam_info.get("steam_scoreboard_sync"), dict) else {}

                def _kills_lado_fb(lado_nombre, sb_key):
                    sb_lado = sb_sync.get(sb_key) if isinstance(sb_sync.get(sb_key), dict) else {}
                    sc_fb = sb_lado.get("score")
                    if isinstance(sc_fb, (int, float)) and not isinstance(sc_fb, bool):
                        return int(sc_fb)
                    tot = 0
                    for h in heroes_live_final:
                        if h.get("side") == lado_nombre:
                            try:
                                tot += int(str(h.get("kda") or "0/0/0").split("/", 1)[0])
                            except Exception:
                                pass
                    return tot

                dur_sb = sb_sync.get("duration")
                steam_gt_str = _formatear_segundos_mmss(dur_sb) if isinstance(dur_sb, (int, float)) and not isinstance(dur_sb, bool) else tiempo_str
                team_totals_steam = {
                    "source": "steam_synced", "steam_game_time": steam_gt_str,
                    "radiant_nw": rad_nw, "dire_nw": dir_nw, "nw_diff_radiant": rad_nw - dir_nw,
                    "radiant_total_lvl": rad_lvl, "dire_total_lvl": dir_lvl, "lvl_diff_radiant": rad_lvl - dir_lvl,
                    "steam_kills": {"radiant": _kills_lado_fb("Radiant", "radiant"), "dire": _kills_lado_fb("Dire", "dire")},
                }
            if rad_xp > 0 or dir_xp > 0:
                team_totals_steam["radiant_xp"] = rad_xp
                team_totals_steam["dire_xp"] = dir_xp
                team_totals_steam["xp_diff_radiant"] = rad_xp - dir_xp
        else:
            team_totals_live = {
                "source": live_players_source,
                "radiant_nw": rad_nw, "dire_nw": dir_nw, "nw_diff_radiant": rad_nw - dir_nw,
            }
            if rad_lvl > 0 or dir_lvl > 0:
                team_totals_live["radiant_total_lvl"] = rad_lvl
                team_totals_live["dire_total_lvl"] = dir_lvl
                team_totals_live["lvl_diff_radiant"] = rad_lvl - dir_lvl
            if rad_xp > 0 or dir_xp > 0:
                team_totals_live["radiant_xp"] = rad_xp
                team_totals_live["dire_xp"] = dir_xp
                team_totals_live["xp_diff_radiant"] = rad_xp - dir_xp

    live_state = {
        "game_time": tiempo_str, "phase": fase_juego,
        "kills": {"radiant": score_kills_rad, "dire": score_kills_dire},
        "kills_per_min": kills_per_min, "gold_lead": gold_lead_bloque,
        "structures": estructuras_vivo, "objectives": objetivos_limpios,
        "nw_distribution": nw_dist_final, "heroes_live": heroes_live_final,
        "steam_delayed_snapshot": delayed_snap_final,
    }
    if team_totals_live is not None:
        live_state["team_totals_live"] = team_totals_live
    if team_totals_steam is not None:
        live_state["team_totals_steam"] = team_totals_steam
    if xp_info is not None:
        live_state["xp_lead"] = xp_info
    return live_state
