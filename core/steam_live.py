import time
import requests

import config
from core import patch_sync
from core.logger import emit_log
from core.stats import _formatear_segundos_mmss, normalizar_texto


def _steam_scoreboard_es_valido(sb):
    """Un scoreboard de Steam solo es válido si duration > 0 y tiene 5 jugadores válidos por equipo."""
    if not isinstance(sb, dict):
        return False
    try:
        dur = float(sb.get("duration") or 0.0)
    except Exception:
        return False
    if dur <= 0.0:
        return False
    rad_players = ((sb.get("radiant") or {}).get("players") or []) if isinstance(sb.get("radiant"), dict) else []
    dir_players = ((sb.get("dire") or {}).get("players") or []) if isinstance(sb.get("dire"), dict) else []
    rad_valid = [p for p in rad_players if isinstance(p, dict) and int(p.get("hero_id") or 0) > 0]
    dir_valid = [p for p in dir_players if isinstance(p, dict) and int(p.get("hero_id") or 0) > 0]
    return len(rad_valid) == 5 and len(dir_valid) == 5


def _normalizar_nombre_equipo_steam(nombre):
    s = normalizar_texto(nombre)
    for sufijo in ("team", "gaming", "esports", "esport", "club", "dota2", "dota"):
        if len(s) > len(sufijo) + 2:
            if s.startswith(sufijo):
                s = s[len(sufijo):]
            if s.endswith(sufijo):
                s = s[:-len(sufijo)]
    return s


def _filtrar_key_items(player_steam):
    """Mapea item0..item5 desde itemlist de Valve filtrando recetas, consumibles e ítems menores."""
    if not isinstance(player_steam, dict):
        return []
    items_map = patch_sync._PATCH_CACHE_DATA.get("items_by_id") if isinstance(patch_sync._PATCH_CACHE_DATA, dict) else {}
    if not isinstance(items_map, dict):
        items_map = {}

    raw_ids = []
    tiene_slots = any(f"item{i}" in player_steam for i in range(6))
    if tiene_slots:
        for i in range(6):
            val = player_steam.get(f"item{i}")
            if isinstance(val, int) and val > 0:
                raw_ids.append(val)
    elif isinstance(player_steam.get("items"), list):
        for val in player_steam["items"][:6]:
            if isinstance(val, int) and val > 0:
                raw_ids.append(val)

    key_items = []
    for iid in raw_ids:
        meta_it = items_map.get(str(iid))
        if not meta_it:
            continue
        slug = str(meta_it.get("slug") or "")
        if meta_it.get("is_recipe") or slug.startswith("item_recipe_"):
            continue
        if meta_it.get("is_pregame") or slug in config.ITEMS_MENORES_IGNORAR:
            continue
        raw_neutral = meta_it.get("neutral_tier")
        try:
            neutral_tier = int(raw_neutral) if raw_neutral is not None else -1
        except (TypeError, ValueError):
            neutral_tier = -1
        if neutral_tier >= 0:
            continue
        nombre_it = str(meta_it.get("name") or slug).strip()
        if nombre_it:
            key_items.append(nombre_it)
    return key_items


def enriquecer_con_steam_live(match, reloj_cs, heroes_rad_info, heroes_dire_info, nombre_rad, nombre_dire, log_cb=None):
    """
    Consulta Steam GetLiveLeagueGames solo si STEAM_API_KEY está configurada y la partida está online.
    Extrae orden real de picks (picks por equipo), valida scoreboard completo (duration > 0 y 5v5),
    y aplica política de retraso:
    - synced: abs(delay) <= 120s
    - too_early_snapshot: 120s < delay <= 1080s pero reloj_steam < 240s -> None
    - delayed_snapshot: 120s < delay <= 1080s y reloj_steam >= 240s (early_laning_reference < 720s | mid_late_confirmed_builds >= 720s)
    - omitted_dotatv_delay: delay > 1080s
    """
    resultado = {
        "feed_delay_sec": None,
        "steam_delay_sec": None,
        "steam_live_status": "unavailable",
        "heroes_live": None,
        "nw_distribution": None,
        "team_totals_steam": None,
        "steam_delayed_snapshot": None,
        "roshan_respawn_timer": None,
        "steam_scoreboard_sync": None,
        "pick_order_source": "unavailable",
        "pick_order_by_team": None,
        "team_pick_order_by_hid": {},
        "matched_game": False,
    }

    status_actual = str(match.get("status") or "").strip().lower()
    if not config.STEAM_API_KEY or status_actual not in ("online", "pause", "pause_in_match"):
        return resultado

    games = []
    for intento in range(2):
        try:
            resp = requests.get(
                config.STEAM_LIVE_GAMES_URL,
                params={"key": config.STEAM_API_KEY},
                headers={"User-Agent": "Mozilla/5.0"},
                timeout=15,
            )
            if resp.status_code >= 500:
                if intento == 0:
                    time.sleep(1.5)
                    continue
                emit_log(
                    f"   ⚠️ Steam WebAPI respondió HTTP {resp.status_code}. Continuando sin telemetría Steam.",
                    log_cb=log_cb,
                    level="warning",
                )
                resultado["steam_live_status"] = "network_error"
                return resultado
            if resp.status_code != 200:
                return resultado
            payload = resp.json()
            games = ((payload.get("result") or {}).get("games") or []) if isinstance(payload, dict) else []
            if not isinstance(games, list) or not games:
                return resultado
            break
        except requests.exceptions.Timeout as e:
            if intento == 0:
                time.sleep(1.5)
                continue
            err_msg = str(e).replace(config.STEAM_API_KEY, "***")
            emit_log(
                f"   ⚠️ Timeout en Steam WebAPI ({err_msg}). Continuando sin telemetría Steam.",
                log_cb=log_cb,
                level="warning",
            )
            resultado["steam_live_status"] = "network_error"
            return resultado
        except Exception as e:
            err_msg = str(e).replace(config.STEAM_API_KEY, "***")
            emit_log(
                f"   ⚠️ Steam WebAPI no disponible ({err_msg}). Continuando sin telemetría Steam.",
                log_cb=log_cb,
                level="warning",
            )
            resultado["steam_live_status"] = "network_error"
            return resultado

    rad_norm = normalizar_texto(nombre_rad)
    dir_norm = normalizar_texto(nombre_dire)
    rad_base = _normalizar_nombre_equipo_steam(nombre_rad)
    dir_base = _normalizar_nombre_equipo_steam(nombre_dire)

    ids_rad_cs = {int(h["hero_id"]) for h in heroes_rad_info if h.get("hero_id")}
    ids_dir_cs = {int(h["hero_id"]) for h in heroes_dire_info if h.get("hero_id")}
    todos_ids_cs = ids_rad_cs | ids_dir_cs

    pos_por_hid = {}
    nombre_hero_por_hid = {}
    for h in (heroes_rad_info + heroes_dire_info):
        hid = h.get("hero_id")
        if hid:
            pos_por_hid[int(hid)] = h.get("pos")
            nombre_hero_por_hid[int(hid)] = h.get("heroe")

    heroes_valve = patch_sync._PATCH_CACHE_DATA.get("heroes_by_id") if isinstance(patch_sync._PATCH_CACHE_DATA, dict) else {}
    if not isinstance(heroes_valve, dict):
        heroes_valve = {}

    def _nombre_heroe(hid):
        return nombre_hero_por_hid.get(hid) or (heroes_valve.get(str(hid)) or {}).get("name") or f"Hero_{hid}"

    def _extraer_picks_lado(lado_dict):
        ids_ordenados = []
        vistos = set()
        for pk in (lado_dict.get("picks") or []):
            hid_raw = pk.get("hero_id") if isinstance(pk, dict) else pk
            try:
                hid_int = int(hid_raw or 0)
            except Exception:
                hid_int = 0
            if hid_int > 0 and hid_int not in vistos:
                vistos.add(hid_int)
                ids_ordenados.append(hid_int)
        return ids_ordenados

    juego_elegido = None
    lados_invertidos = False

    for g in games:
        if not isinstance(g, dict):
            continue
        sb = g.get("scoreboard") if isinstance(g.get("scoreboard"), dict) else {}
        r_team = g.get("radiant_team") if isinstance(g.get("radiant_team"), dict) else {}
        d_team = g.get("dire_team") if isinstance(g.get("dire_team"), dict) else {}

        r_nom_s = normalizar_texto(r_team.get("team_name") or "")
        d_nom_s = normalizar_texto(d_team.get("team_name") or "")
        r_base_s = _normalizar_nombre_equipo_steam(r_team.get("team_name") or "")
        d_base_s = _normalizar_nombre_equipo_steam(d_team.get("team_name") or "")

        sb_rad_dict = sb.get("radiant") if isinstance(sb.get("radiant"), dict) else {}
        sb_dir_dict = sb.get("dire") if isinstance(sb.get("dire"), dict) else {}
        sb_rad_players = sb_rad_dict.get("players") or []
        sb_dir_players = sb_dir_dict.get("players") or []

        s_rad_hids = {int(p["hero_id"]) for p in sb_rad_players if isinstance(p, dict) and p.get("hero_id")}
        s_dir_hids = {int(p["hero_id"]) for p in sb_dir_players if isinstance(p, dict) and p.get("hero_id")}
        if not s_rad_hids and not s_dir_hids:
            s_rad_hids = set(_extraer_picks_lado(sb_rad_dict))
            s_dir_hids = set(_extraer_picks_lado(sb_dir_dict))
        if not s_rad_hids and not s_dir_hids:
            for p in (g.get("players") or []):
                if not isinstance(p, dict) or not p.get("hero_id"):
                    continue
                if p.get("team") == 0:
                    s_rad_hids.add(int(p["hero_id"]))
                elif p.get("team") == 1:
                    s_dir_hids.add(int(p["hero_id"]))

        coinc_directa_nombre = bool(
            rad_norm and dir_norm
            and ((r_nom_s == rad_norm and d_nom_s == dir_norm) or (r_base_s == rad_base and d_base_s == dir_base))
        )
        coinc_inversa_nombre = bool(
            rad_norm and dir_norm
            and ((r_nom_s == dir_norm and d_nom_s == rad_norm) or (r_base_s == dir_base and d_base_s == rad_base))
        )
        coinc_heroes_total = len((s_rad_hids | s_dir_hids) & todos_ids_cs)

        if coinc_directa_nombre or coinc_inversa_nombre or (len(todos_ids_cs) >= 6 and coinc_heroes_total >= 6):
            juego_elegido = g
            if coinc_inversa_nombre and not coinc_directa_nombre:
                lados_invertidos = True
            elif len(ids_rad_cs) > 0 and len(ids_dir_cs) > 0:
                score_dir = len(s_rad_hids & ids_rad_cs) + len(s_dir_hids & ids_dir_cs)
                score_inv = len(s_rad_hids & ids_dir_cs) + len(s_dir_hids & ids_rad_cs)
                lados_invertidos = (score_inv > score_dir)
            break

    if not juego_elegido:
        return resultado

    resultado["matched_game"] = True
    sb = juego_elegido.get("scoreboard") if isinstance(juego_elegido.get("scoreboard"), dict) else None
    if not sb:
        resultado["steam_live_status"] = "initializing"
        return resultado

    lado_rad_sb = sb.get("dire" if lados_invertidos else "radiant") or {}
    lado_dir_sb = sb.get("radiant" if lados_invertidos else "dire") or {}

    picks_rad_ids = _extraer_picks_lado(lado_rad_sb)
    picks_dir_ids = _extraer_picks_lado(lado_dir_sb)
    if len(picks_rad_ids) == 4 and len(ids_rad_cs) == 5 and set(picks_rad_ids).issubset(ids_rad_cs):
        picks_rad_ids.append(next(iter(ids_rad_cs - set(picks_rad_ids))))
    if len(picks_dir_ids) == 4 and len(ids_dir_cs) == 5 and set(picks_dir_ids).issubset(ids_dir_cs):
        picks_dir_ids.append(next(iter(ids_dir_cs - set(picks_dir_ids))))
    if len(picks_rad_ids) >= 5 and len(picks_dir_ids) >= 5:
        resultado["pick_order_source"] = "steam_scoreboard"
        resultado["pick_order_by_team"] = {
            "radiant": [_nombre_heroe(hid) for hid in picks_rad_ids],
            "dire": [_nombre_heroe(hid) for hid in picks_dir_ids],
        }
        orden_map = {}
        for idx, hid in enumerate(picks_rad_ids, start=1):
            orden_map[hid] = idx
        for idx, hid in enumerate(picks_dir_ids, start=1):
            orden_map[hid] = idx
        resultado["team_pick_order_by_hid"] = orden_map

    sb_normalizado = {
        "duration": sb.get("duration"),
        "roshan_respawn_timer": sb.get("roshan_respawn_timer"),
        "radiant": lado_rad_sb,
        "dire": lado_dir_sb,
    }
    if not _steam_scoreboard_es_valido(sb_normalizado):
        resultado["steam_live_status"] = "initializing"
        return resultado

    if reloj_cs is None:
        return resultado

    try:
        reloj_steam = float(sb.get("duration") or 0.0)
        reloj_cs_f = float(reloj_cs)
    except Exception:
        return resultado

    steam_delay_sec = int(round(max(0.0, reloj_cs_f - reloj_steam)))
    desfase_abs = abs(reloj_cs_f - reloj_steam)
    resultado["steam_delay_sec"] = steam_delay_sec

    if desfase_abs <= 120.0:
        modo_tiempo = "synced"
    elif 120.0 < (reloj_cs_f - reloj_steam) <= 1080.0:
        modo_tiempo = "delayed_snapshot"
    else:
        resultado["feed_delay_sec"] = None
        resultado["steam_live_status"] = "omitted_dotatv_delay"
        return resultado

    def _procesar_jugadores_lado(lista_players, etiqueta_lado):
        items_lado = []
        nws_lado = []
        for p in (lista_players or []):
            if not isinstance(p, dict):
                continue
            hid = int(p.get("hero_id") or 0)
            if hid <= 0:
                continue
            h_nombre = _nombre_heroe(hid)
            lvl = int(p.get("level") or 1)
            nw = int(p.get("net_worth") or 0)
            kills = int(p.get("kills") or 0)
            deaths_raw = p.get("death") if p.get("death") is not None else p.get("deaths")
            deaths = int(deaths_raw or 0)
            assists = int(p.get("assists") or 0)
            kda_str = f"{kills}/{deaths}/{assists}"
            lh = int(p.get("last_hits") or 0)
            dn = int(p.get("denies") or 0)
            gpm = int(p.get("gold_per_min") or 0)
            xpm = int(p.get("xp_per_min") or 0)
            gold_act = int(p.get("gold") or 0)
            ult_state = p.get("ultimate_state")
            ult_cd = p.get("ultimate_cooldown")
            ult_ready = (ult_state == 3) or (lvl >= 6 and ult_cd == 0 and ult_state in (None, 0, 3))
            respawn_sec = int(p.get("respawn_timer") or 0)
            pos = pos_por_hid.get(hid)
            k_items = _filtrar_key_items(p)

            items_lado.append({
                "side": etiqueta_lado,
                "pos": pos,
                "hero": h_nombre,
                "lvl": lvl,
                "nw": nw,
                "kda": kda_str,
                "lh": lh,
                "dn": dn,
                "gpm": gpm,
                "xpm": xpm,
                "gold": gold_act,
                "key_items": k_items,
                "ult_ready": bool(ult_ready),
                "respawn_sec": respawn_sec,
            })
            nws_lado.append({"hero": h_nombre, "pos": pos, "nw": nw})

        items_lado.sort(key=lambda x: (x["pos"] if isinstance(x["pos"], int) else 99, -x["nw"]))
        nws_lado.sort(key=lambda x: x["nw"], reverse=True)
        return items_lado, nws_lado

    rad_items, rad_nws = _procesar_jugadores_lado(lado_rad_sb.get("players") or [], "Radiant")
    dir_items, dir_nws = _procesar_jugadores_lado(lado_dir_sb.get("players") or [], "Dire")
    todos_jugadores = rad_items + dir_items
    nw_dist = {
        "radiant_top2": rad_nws[:2],
        "dire_top2": dir_nws[:2],
    }

    if modo_tiempo == "synced":
        def _extraer_kills_lado_steam(lado_sb, items_lado):
            sc = lado_sb.get("score") if isinstance(lado_sb, dict) else None
            if isinstance(sc, (int, float)) and not isinstance(sc, bool):
                return int(sc)
            total_k = 0
            for h_it in (items_lado or []):
                try:
                    total_k += int(str(h_it.get("kda") or "0/0/0").split("/", 1)[0])
                except Exception:
                    pass
            return total_k

        rad_nw_s = sum(int(h.get("nw") or 0) for h in rad_items)
        dir_nw_s = sum(int(h.get("nw") or 0) for h in dir_items)
        rad_lvl_s = sum(int(h.get("lvl") or 0) for h in rad_items)
        dir_lvl_s = sum(int(h.get("lvl") or 0) for h in dir_items)
        rad_kills_s = _extraer_kills_lado_steam(lado_rad_sb, rad_items)
        dir_kills_s = _extraer_kills_lado_steam(lado_dir_sb, dir_items)

        resultado["feed_delay_sec"] = steam_delay_sec
        resultado["steam_live_status"] = "synced"
        resultado["steam_scoreboard_sync"] = sb_normalizado
        roshan_timer = sb.get("roshan_respawn_timer")
        resultado["roshan_respawn_timer"] = int(roshan_timer) if isinstance(roshan_timer, (int, float)) else 0
        resultado["heroes_live"] = todos_jugadores
        resultado["nw_distribution"] = nw_dist
        resultado["team_totals_steam"] = {
            "steam_game_time": _formatear_segundos_mmss(reloj_steam),
            "radiant_nw": rad_nw_s,
            "dire_nw": dir_nw_s,
            "nw_diff_radiant": rad_nw_s - dir_nw_s,
            "radiant_total_lvl": rad_lvl_s,
            "dire_total_lvl": dir_lvl_s,
            "lvl_diff_radiant": rad_lvl_s - dir_lvl_s,
            "steam_kills": {"radiant": rad_kills_s, "dire": dir_kills_s},
        }
        return resultado

    if reloj_steam < 240.0:
        resultado["feed_delay_sec"] = None
        resultado["steam_live_status"] = "too_early_snapshot"
        resultado["steam_delayed_snapshot"] = None
        return resultado

    excluidos_snap_norm = {normalizar_texto(x) for x in config.DELAYED_SNAPSHOT_ITEMS_EXCLUIDOS}
    snap_time_str = _formatear_segundos_mmss(reloj_steam)
    es_early_ref = (reloj_steam < 720.0)
    snapshot_type = "early_laning_reference" if es_early_ref else "mid_late_confirmed_builds"
    if es_early_ref:
        warning_txt = (
            f"Snapshot diferido por DotaTV; refleja fase de líneas/early, NO el estado actual "
            f"(min {snap_time_str}, delay -{steam_delay_sec}s)"
        )
    else:
        warning_txt = (
            f"Snapshot diferido por DotaTV; refleja estado/builds al min {snap_time_str}, NO el estado actual "
            f"(delay -{steam_delay_sec}s)"
        )

    confirmed_builds = []
    for h in todos_jugadores:
        completed_items = [
            it for it in (h.get("key_items") or [])
            if it and "recipe" not in str(it).lower()
            and normalizar_texto(str(it)) not in excluidos_snap_norm
        ]
        entrada_snap = {
            "side": h["side"],
            "pos": h["pos"],
            "hero": h["hero"],
            "lvl": h["lvl"],
            "nw": h["nw"],
            "kda": h["kda"],
        }
        if es_early_ref:
            entrada_snap["lh"] = h["lh"]
            entrada_snap["dn"] = h["dn"]
        entrada_snap["completed_items"] = completed_items
        confirmed_builds.append(entrada_snap)

    resultado["feed_delay_sec"] = None
    resultado["steam_live_status"] = "delayed_snapshot"
    resultado["steam_delayed_snapshot"] = {
        "snapshot_type": snapshot_type,
        "snapshot_game_time": snap_time_str,
        "delay_sec": steam_delay_sec,
        "warning": warning_txt,
        "confirmed_builds": confirmed_builds,
    }
    return resultado
