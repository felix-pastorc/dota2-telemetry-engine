import config
from core import patch_sync
from core.cyberscore_stats_finder import (  # noqa: F401
    _buscar_listas_jugadores_statistics,
    _desempaquetar_item_jugador_live,
    _es_objeto_jugador_live_valido,
    _pick_tiene_datos_live_reales,
)
from core.cyberscore_telemetry import (
    _a_numero_si_valido,
    _safe_int_cs,
)
from core.stats import normalizar_texto
from core.steam_live import _filtrar_key_items


def _obtener_excluidos_cs_norm(items_map=None):
    """Construye el set normalizado de ítems menores/consumibles/pregame a excluir de `key_items`."""
    excluidos = {normalizar_texto(x) for x in (config.ITEMS_MENORES_IGNORAR | config.CYBERSCORE_ITEMS_MENORES_IGNORAR)}
    mapa = items_map if isinstance(items_map, dict) else (
        patch_sync._PATCH_CACHE_DATA.get("items_by_id") if isinstance(patch_sync._PATCH_CACHE_DATA, dict) else {}
    )
    if isinstance(mapa, dict):
        for meta_it in mapa.values():
            if not isinstance(meta_it, dict):
                continue
            if meta_it.get("is_pregame"):
                nom = str(meta_it.get("name") or "").strip()
                slug = str(meta_it.get("slug") or "").strip()
                if nom:
                    excluidos.add(normalizar_texto(nom))
                if slug:
                    excluidos.add(normalizar_texto(slug))
                    if slug.startswith("item_"):
                        excluidos.add(normalizar_texto(slug[5:]))
    return excluidos


def _extraer_key_items_cyberscore(p_live, items_map, excluidos_cs_norm=None):
    """
    Extrae key_items limpios desde un objeto jugador de CyberScore (`single__statistics` u overview),
    excluyendo ítems neutrales, mochila (slots fuera de 1..6), consumibles/menores, pregame y recetas,
    y añadiendo Aghanim's Blessing / Aghanim's Shard / Moon Shard (consumed) según flags.
    """
    excluidos_efectivos = set(excluidos_cs_norm) if excluidos_cs_norm is not None else set()
    excluidos_efectivos |= _obtener_excluidos_cs_norm(items_map)

    key_items = []
    if any(f"item{i}" in p_live for i in range(6)) or (
        isinstance(p_live.get("items"), list)
        and len(p_live["items"]) > 0
        and all(isinstance(x, int) for x in p_live["items"])
    ):
        if items_map:
            for it_nom in _filtrar_key_items(p_live):
                if "recipe" not in it_nom.lower() and normalizar_texto(it_nom) not in excluidos_efectivos:
                    key_items.append(it_nom)
    elif isinstance(p_live.get("items"), list):
        items_lista = list(p_live["items"])
        if any(isinstance(it, dict) and isinstance(it.get("slot"), int) and not isinstance(it.get("slot"), bool) for it in items_lista):
            items_lista.sort(
                key=lambda it: it.get("slot") if (isinstance(it, dict) and isinstance(it.get("slot"), int) and not isinstance(it.get("slot"), bool)) else 99
            )
        for it in items_lista:
            if isinstance(it, str):
                it_s = it.strip()
                if it_s and "recipe" not in it_s.lower() and normalizar_texto(it_s) not in excluidos_efectivos:
                    key_items.append(it_s)
            elif isinstance(it, dict):
                gi = it.get("game_item") if isinstance(it.get("game_item"), dict) else it
                if gi.get("is_neutral") is True or it.get("is_neutral") is True:
                    continue
                if gi.get("is_pregame") is True or it.get("is_pregame") is True:
                    continue
                slot_val = it.get("slot")
                if isinstance(slot_val, int) and not isinstance(slot_val, bool):
                    if slot_val == 10 or not (1 <= slot_val <= 6):
                        continue
                it_nom = str(gi.get("name") or gi.get("title") or "").strip()
                if it_nom and "recipe" not in it_nom.lower() and normalizar_texto(it_nom) not in excluidos_efectivos:
                    key_items.append(it_nom)

    norm_existentes = {normalizar_texto(x) for x in key_items}
    if p_live.get("has_aghs_scepter") is True:
        if "aghanimsscepter" not in norm_existentes and "aghanimsblessing" not in norm_existentes:
            key_items.append("Aghanim's Blessing")
            norm_existentes.add("aghanimsblessing")
    if p_live.get("has_aghs_shard") is True:
        if "aghanimsshard" not in norm_existentes:
            key_items.append("Aghanim's Shard")
            norm_existentes.add("aghanimsshard")
    if p_live.get("has_moonshard") is True:
        if "moonshardconsumed" not in norm_existentes:
            key_items.append("Moon Shard (consumed)")
            norm_existentes.add("moonshardconsumed")

    return key_items


def limpiar_falsos_ceros_heroes_live(heroes_live, reloj_cs, fuente_live):
    """
    Regla estricta de 'Cero Falsos Ceros': limpia claves sintéticas en 0/[] cuando el reloj
    demuestra que no hay telemetría real para ese campo, y omite `ult_ready` en CyberScore.
    """
    if not isinstance(heroes_live, list) or not heroes_live:
        return heroes_live

    es_fuente_cs = str(fuente_live or "").startswith("cyberscore_")
    reloj_seg = int(reloj_cs) if isinstance(reloj_cs, (int, float)) and not isinstance(reloj_cs, bool) else 0

    copia_heroes = [dict(h) for h in heroes_live if isinstance(h, dict)]
    if not copia_heroes:
        return heroes_live

    todos_lh_dn_cero = all(_safe_int_cs(h.get("lh")) == 0 and _safe_int_cs(h.get("dn")) == 0 for h in copia_heroes)
    todos_xpm_cero = all(_safe_int_cs(h.get("xpm")) == 0 for h in copia_heroes)
    todos_gpm_cero = all(_safe_int_cs(h.get("gpm")) == 0 for h in copia_heroes)
    todos_gold_cero = all(_safe_int_cs(h.get("gold")) == 0 for h in copia_heroes)
    todos_lvl_uno = all(_safe_int_cs(h.get("lvl")) <= 1 for h in copia_heroes)
    todos_items_vacios = all(not (h.get("key_items") or []) for h in copia_heroes)
    todos_xp_cero = all(_safe_int_cs(h.get("xp")) == 0 for h in copia_heroes)
    hay_lvl_mayor_1 = any(_safe_int_cs(h.get("lvl")) >= 2 for h in copia_heroes)
    hay_nw_early = any(_safe_int_cs(h.get("nw")) >= 800 for h in copia_heroes)

    for h in copia_heroes:
        if todos_lh_dn_cero and (reloj_seg > 180 or (reloj_seg >= 60 and hay_nw_early)):
            h.pop("lh", None)
            h.pop("dn", None)
        if todos_xpm_cero and (reloj_seg > 180 or hay_lvl_mayor_1):
            h.pop("xpm", None)
        if todos_gpm_cero and (reloj_seg > 180 or (reloj_seg >= 60 and hay_nw_early)):
            h.pop("gpm", None)
        if todos_gold_cero and (reloj_seg > 180 or (reloj_seg >= 60 and hay_nw_early)):
            h.pop("gold", None)
        if todos_lvl_uno and (reloj_seg > 180 or (reloj_seg >= 120 and hay_nw_early)):
            h.pop("lvl", None)
        if reloj_seg > 300 and todos_items_vacios:
            h.pop("key_items", None)
        if es_fuente_cs:
            h.pop("ult_ready", None)
            if _safe_int_cs(h.get("respawn_sec")) <= 0:
                h.pop("respawn_sec", None)
            if reloj_seg > 300 and _safe_int_cs(h.get("nw")) >= 4000 and not (h.get("key_items") or []):
                h.pop("key_items", None)
        if todos_xp_cero:
            h.pop("xp", None)

    return copia_heroes


def extraer_jugadores_live_cyberscore(match, heroes_rad_info, heroes_dire_info):
    """
    Extrae telemetría individual en vivo desde CyberScore priorizando `__cyberscore_statistics__`
    (`cyberscore_live_plus`) y haciendo fallback a overview (`live_players`/`players_stats`/`players`/`picks`).
    Retorna `(heroes_live, nw_distribution, source_tag)` solo si >= 6 héroes tienen datos reales.
    """
    if not isinstance(match, dict):
        return None, None, None

    mapa_info = {}
    for lado_lbl, lista_h in (("Radiant", heroes_rad_info), ("Dire", heroes_dire_info)):
        for h in (lista_h or []):
            if h.get("hero_id"):
                mapa_info[int(h["hero_id"])] = (lado_lbl, h.get("pos"), h.get("heroe"))
            if h.get("heroe"):
                mapa_info[normalizar_texto(h["heroe"])] = (lado_lbl, h.get("pos"), h.get("heroe"))

    mapa_pick_uuid, mapa_player_id, mapa_team_order, mapa_team_pos = {}, {}, {}, {}
    if isinstance(match.get("picks"), list):
        for pk in match["picks"]:
            if not isinstance(pk, dict):
                continue
            pl_obj = pk.get("player") if isinstance(pk.get("player"), dict) else {}
            h_pk = pk.get("hero") if isinstance(pk.get("hero"), dict) else {}
            hid_pk = pk.get("hero_id") or h_pk.get("id_steam")
            hnom_pk = str(h_pk.get("name") or h_pk.get("title") or pk.get("hero_name") or "").strip()
            lado_pk = "Radiant" if pk.get("team") in ("radiant", 0, "0") else ("Dire" if pk.get("team") in ("dire", 1, "1") else None)
            pos_pk = pl_obj.get("role") if pl_obj.get("role") is not None else pk.get("pos")
            if isinstance(pos_pk, float):
                pos_pk = int(pos_pk)

            ref_pk = None
            try:
                if hid_pk is not None:
                    ref_pk = mapa_info.get(int(hid_pk))
            except Exception:
                ref_pk = None
            if not ref_pk and hnom_pk:
                ref_pk = mapa_info.get(normalizar_texto(hnom_pk))
            if not ref_pk and lado_pk and hnom_pk:
                ref_pk = (lado_pk, pos_pk, hnom_pk)

            uid_pk = pk.get("id")
            if uid_pk not in (None, "", 0, "0") and not isinstance(uid_pk, bool) and ref_pk:
                s_uid_pk = str(uid_pk).strip()
                if s_uid_pk and not s_uid_pk.isdigit():
                    mapa_pick_uuid[s_uid_pk.lower()] = ref_pk

            pid = pk.get("player_id") or pl_obj.get("id")
            if pid is not None and ref_pk:
                mapa_player_id[str(pid)] = ref_pk

            if ref_pk:
                ord_cand = pk.get("order")
                if isinstance(ord_cand, (int, float)) and not isinstance(ord_cand, bool):
                    mapa_team_order[(ref_pk[0], int(ord_cand))] = ref_pk
                elif isinstance(ord_cand, str) and ord_cand.strip().isdigit():
                    mapa_team_order[(ref_pk[0], int(ord_cand.strip()))] = ref_pk
                if isinstance(pos_pk, int) and (ref_pk[0], pos_pk) not in mapa_team_pos:
                    mapa_team_pos[(ref_pk[0], pos_pk)] = ref_pk

    items_map = patch_sync._PATCH_CACHE_DATA.get("items_by_id") if isinstance(patch_sync._PATCH_CACHE_DATA, dict) else {}
    excluidos_cs_norm = _obtener_excluidos_cs_norm(items_map)

    def _construir_desde_candidatos(candidatos, desde_statistics=False):
        if not candidatos:
            return None, None, None
        rad_items, dire_items, rad_nws, dire_nws = [], [], [], []
        for entry in candidatos:
            if len(entry) == 3:
                p_live, lado_raw, pk_ctx = entry
            else:
                p_live, lado_raw = entry
                pk_ctx = p_live

            padre_tiene_id = isinstance(pk_ctx, dict) and any(
                k in pk_ctx for k in ("hero", "hero_id", "hero_name", "player", "player_id", "team")
            )
            if not _es_objeto_jugador_live_valido(p_live, require_identity=not padre_tiene_id):
                continue

            h_obj = p_live.get("hero") if isinstance(p_live.get("hero"), dict) else (pk_ctx.get("hero") if isinstance(pk_ctx.get("hero"), dict) else {})
            pl_obj = p_live.get("player") if isinstance(p_live.get("player"), dict) else (pk_ctx.get("player") if isinstance(pk_ctx.get("player"), dict) else {})
            hid_raw = p_live.get("hero_id") or pk_ctx.get("hero_id") or h_obj.get("id_steam")
            try:
                hid_int = int(hid_raw) if hid_raw is not None else None
            except Exception:
                hid_int = None

            h_nom_raw = str(h_obj.get("name") or h_obj.get("title") or p_live.get("hero_name") or pk_ctx.get("hero_name") or "").strip()
            lado_cand = "Radiant" if lado_raw in ("radiant", 0, "0") else ("Dire" if lado_raw in ("dire", 1, "1") else None)
            ord_cand = _safe_int_cs(p_live.get("order") if p_live.get("order") is not None else (pk_ctx.get("order") if isinstance(pk_ctx, dict) else None), default=None)
            pos_cand_raw = pl_obj.get("role") if pl_obj.get("role") is not None else (p_live.get("pos") if p_live.get("pos") is not None else (pk_ctx.get("pos") if isinstance(pk_ctx, dict) else None))
            pos_cand = _safe_int_cs(pos_cand_raw, default=None)

            uid_raw = p_live.get("id") if p_live.get("id") not in (None, "", 0, "0") else (pk_ctx.get("id") if isinstance(pk_ctx, dict) else None)
            uid_key_cand = str(uid_raw).strip().lower() if (uid_raw not in (None, "", 0, "0") and not isinstance(uid_raw, bool) and not str(uid_raw).strip().isdigit()) else None
            pid_raw = p_live.get("player_id") or (pk_ctx.get("player_id") if isinstance(pk_ctx, dict) else None) or pl_obj.get("id")

            info_ref = (
                (mapa_pick_uuid.get(uid_key_cand) if uid_key_cand else None)
                or (mapa_info.get(hid_int) if hid_int is not None else None)
                or (mapa_info.get(normalizar_texto(h_nom_raw)) if h_nom_raw else None)
                or (mapa_player_id.get(str(pid_raw)) if pid_raw is not None else None)
                or (mapa_team_order.get((lado_cand, ord_cand)) if (lado_cand and ord_cand is not None) else None)
                or (mapa_team_pos.get((lado_cand, pos_cand)) if (lado_cand and pos_cand is not None) else None)
            )

            if lado_raw in ("radiant", 0, "0"):
                lado_lbl = "Radiant"
            elif lado_raw in ("dire", 1, "1"):
                lado_lbl = "Dire"
            elif info_ref:
                lado_lbl = info_ref[0]
            else:
                continue

            pos_val = (info_ref[1] if info_ref and info_ref[1] is not None else None) or pl_obj.get("role") or p_live.get("pos") or p_live.get("order") or (pk_ctx.get("order") if isinstance(pk_ctx, dict) else None)
            if isinstance(pos_val, float):
                pos_val = int(pos_val)

            h_nombre = (info_ref[2] if info_ref else None) or h_nom_raw or (f"Hero_{hid_int}" if hid_int else None)
            if not h_nombre:
                continue

            lvl = _safe_int_cs(p_live.get("level") if p_live.get("level") is not None else p_live.get("lvl"), default=1)
            nw = _safe_int_cs(p_live.get("net_worth") if p_live.get("net_worth") is not None else (p_live.get("networth") if p_live.get("networth") is not None else p_live.get("nw")))
            kills = _safe_int_cs(p_live.get("kills"))
            deaths = _safe_int_cs(p_live.get("deaths") if p_live.get("deaths") is not None else p_live.get("death"))
            assists = _safe_int_cs(p_live.get("assists"))
            lh = _safe_int_cs(p_live.get("last_hits") if p_live.get("last_hits") is not None else p_live.get("lh"))
            dn = _safe_int_cs(p_live.get("denies") if p_live.get("denies") is not None else p_live.get("dn"))
            gpm = _safe_int_cs(p_live.get("gold_per_min") if p_live.get("gold_per_min") is not None else p_live.get("gpm"))
            xpm = _safe_int_cs(p_live.get("xp_per_min") if p_live.get("xp_per_min") is not None else p_live.get("xpm"))
            gold_act = _safe_int_cs(p_live.get("gold"))
            xp_act = _safe_int_cs(p_live.get("xp"))

            item_jug = {
                "side": lado_lbl, "pos": pos_val, "hero": h_nombre, "lvl": lvl, "nw": nw,
                "kda": f"{kills}/{deaths}/{assists}", "lh": lh, "dn": dn, "gpm": gpm, "xpm": xpm,
                "gold": gold_act, "key_items": _extraer_key_items_cyberscore(p_live, items_map, excluidos_cs_norm),
            }
            if xp_act > 0:
                item_jug["xp"] = xp_act

            bb_cost = _safe_int_cs(p_live.get("buyback_cost"))
            bb_cd = _safe_int_cs(p_live.get("buyback_cooldown"))
            tiene_gold_real = ("gold" in p_live and p_live.get("gold") is not None and _a_numero_si_valido(p_live.get("gold")) is not None)
            if bb_cost > 0:
                if tiene_gold_real:
                    item_jug["buyback_ready"] = bool((bb_cd or 0) == 0 and gold_act >= bb_cost)
                if bb_cd > 0:
                    item_jug["buyback_cd"] = int(bb_cd)

            resp_sec = _safe_int_cs(p_live.get("respawn_seconds") if p_live.get("respawn_seconds") is not None else (p_live.get("respawn_sec") if p_live.get("respawn_sec") is not None else p_live.get("respawn_timer")))
            if resp_sec > 0:
                item_jug["respawn_sec"] = int(resp_sec)

            nw_entry = {"hero": h_nombre, "pos": pos_val, "nw": nw}
            (rad_items if lado_lbl == "Radiant" else dire_items).append(item_jug)
            (rad_nws if lado_lbl == "Radiant" else dire_nws).append(nw_entry)

        todos = rad_items + dire_items
        if sum(1 for h in todos if _safe_int_cs(h.get("nw")) > 0 or _safe_int_cs(h.get("lvl"), 1) > 1 or _safe_int_cs(h.get("gpm")) > 0) < 6 or not (rad_items or dire_items):
            return None, None, None

        rad_items.sort(key=lambda x: (x["pos"] if isinstance(x["pos"], int) else 99, -x["nw"]))
        dire_items.sort(key=lambda x: (x["pos"] if isinstance(x["pos"], int) else 99, -x["nw"]))
        rad_nws.sort(key=lambda x: x["nw"], reverse=True)
        dire_nws.sort(key=lambda x: x["nw"], reverse=True)

        tiene_detalle_plus = any(bool(h.get("key_items")) or _safe_int_cs(h.get("lh")) > 0 or _safe_int_cs(h.get("xpm")) > 0 for h in todos)
        items_sint_norm = {"aghanimsblessing", "aghanimsshard", "moonshardconsumed"}
        heroes_con_items_reales = sum(1 for h in todos if any(it and normalizar_texto(str(it)) not in items_sint_norm for it in (h.get("key_items") or [])))
        source_tag = "cyberscore_live_plus" if ((desde_statistics and tiene_detalle_plus) or heroes_con_items_reales >= 6) else "cyberscore_live"
        return (rad_items + dire_items), {"radiant_top2": rad_nws[:2], "dire_top2": dire_nws[:2]}, source_tag

    stats_cs = match.get("__cyberscore_statistics__")
    if isinstance(stats_cs, (dict, list)):
        lista_stats = _buscar_listas_jugadores_statistics(stats_cs)
        if lista_stats:
            res_h, res_nw, res_src = _construir_desde_candidatos([(p, p.get("team")) for p in lista_stats], desde_statistics=True)
            if res_h is not None:
                return res_h, res_nw, res_src

    for k_p in ("live_players", "players_stats", "players"):
        val_p = match.get(k_p)
        if isinstance(val_p, list) and val_p:
            cand_lista = []
            for p in val_p:
                if not isinstance(p, dict):
                    continue
                sub_b = next((p[sub_k] for sub_k in ("live", "live_stats", "player_stats") if isinstance(p.get(sub_k), dict)), None)
                cand_lista.append((sub_b if sub_b is not None else p, p.get("team"), p))
            res_h, res_nw, res_src = _construir_desde_candidatos(cand_lista, desde_statistics=False)
            if res_h is not None:
                return res_h, res_nw, res_src
        elif isinstance(val_p, dict) and val_p:
            lista_dict = _buscar_listas_jugadores_statistics(val_p)
            if lista_dict:
                res_h, res_nw, res_src = _construir_desde_candidatos([(p, p.get("team")) for p in lista_dict], desde_statistics=False)
                if res_h is not None:
                    return res_h, res_nw, res_src

    pares_match = {k_par: match[k_par] for k_par in ("radiant_players", "dire_players", "players_radiant", "players_dire", "team_radiant", "team_dire") if k_par in match}
    if pares_match:
        lista_pares = _buscar_listas_jugadores_statistics(pares_match)
        if lista_pares:
            res_h, res_nw, res_src = _construir_desde_candidatos([(p, p.get("team")) for p in lista_pares], desde_statistics=False)
            if res_h is not None:
                return res_h, res_nw, res_src

    if isinstance(match.get("picks"), list) and match["picks"]:
        candidatos_picks = []
        for pk in match["picks"]:
            if not isinstance(pk, dict):
                continue
            bloque_live = next((pk[sub_k] for sub_k in ("live", "live_stats", "player_stats") if isinstance(pk.get(sub_k), dict)), None) or pk
            candidatos_picks.append((bloque_live, pk.get("team"), pk))
        res_h, res_nw, res_src = _construir_desde_candidatos(candidatos_picks, desde_statistics=False)
        if res_h is not None:
            return res_h, res_nw, res_src

    return None, None, None
