import re

from core.cyberscore_telemetry import (
    _a_numero_si_valido,
    _safe_int_cs,
    es_diccionario_traduccion_ui,
)


def _pick_tiene_datos_live_reales(pk):
    if not isinstance(pk, dict):
        return False
    bloques = [pk]
    for sub_k in ("live", "live_stats", "player_stats"):
        if isinstance(pk.get(sub_k), dict):
            bloques.append(pk[sub_k])
    for b in bloques:
        nw = _a_numero_si_valido(b.get("net_worth") if b.get("net_worth") is not None else (b.get("networth") if b.get("networth") is not None else b.get("nw"))) or 0.0
        lvl = _a_numero_si_valido(b.get("level") if b.get("level") is not None else b.get("lvl")) or 1.0
        gpm = _a_numero_si_valido(b.get("gold_per_min") if b.get("gold_per_min") is not None else b.get("gpm")) or 0.0
        kills = _a_numero_si_valido(b.get("kills")) or 0.0
        deaths = _a_numero_si_valido(b.get("deaths") if b.get("deaths") is not None else b.get("death")) or 0.0
        assists = _a_numero_si_valido(b.get("assists")) or 0.0
        lh = _a_numero_si_valido(b.get("last_hits") if b.get("last_hits") is not None else b.get("lh")) or 0.0
        its = b.get("items")
        if nw > 0 or lvl > 1 or gpm > 0 or kills > 0 or deaths > 0 or assists > 0 or lh > 0 or (isinstance(its, list) and len(its) > 0):
            return True
    return False


def _es_objeto_jugador_live_valido(obj, require_identity=True):
    if not isinstance(obj, dict) or es_diccionario_traduccion_ui(obj):
        return False
    if "timeSeconds" in obj or "radiant_score" in obj or "dire_score" in obj:
        return False
    if "win_chance" in obj and "hero" not in obj and "player" not in obj:
        return False

    claves_numericas_estrictas = (
        "kills", "deaths", "death", "assists", "networth", "net_worth", "nw",
        "gpm", "gold_per_min", "xpm", "xp_per_min", "level", "lvl",
        "last_hits", "lh", "denies", "dn", "gold",
    )
    for k_num in claves_numericas_estrictas:
        if k_num in obj and obj[k_num] is not None:
            v_num = obj[k_num]
            if isinstance(v_num, bool):
                return False
            if isinstance(v_num, str):
                s_v = v_num.strip()
                if not s_v or not re.fullmatch(r"-?\d+(?:\.\d+)?", s_v):
                    return False

    claves_live_validas = {
        "net_worth", "networth", "nw", "kills", "deaths", "death", "assists",
        "last_hits", "lh", "denies", "dn", "gpm", "gold_per_min", "xpm", "xp_per_min",
        "level", "lvl", "items", "item0",
    }
    if len(set(obj.keys()) & claves_live_validas) < 2:
        return False
    if require_identity and not any(k in obj for k in ("hero", "hero_id", "hero_name", "player", "player_id", "team")):
        return False
    return True


def _desempaquetar_item_jugador_live(item, team_forzado=None):
    """Combina un objeto padre (`picks[*]`) con su sub-diccionario `live`/`live_stats`/`player_stats` si existe."""
    if not isinstance(item, dict):
        return None
    sub_live = None
    for sub_k in ("live", "live_stats", "player_stats"):
        if isinstance(item.get(sub_k), dict):
            sub_live = item[sub_k]
            break

    if sub_live is not None:
        comb = {}
        for k_id in ("team", "order", "pos", "hero", "hero_id", "hero_name", "player", "player_id"):
            if k_id in item and item[k_id] is not None:
                comb[k_id] = item[k_id]
        for sk, sv in sub_live.items():
            if sv is not None or sk not in comb:
                comb[sk] = sv
    else:
        comb = dict(item)

    if team_forzado and not comb.get("team"):
        comb["team"] = team_forzado
    return comb


def _buscar_listas_jugadores_statistics(raiz):
    """
    Busca recursivamente listas de ~10 objetos de jugador con stats reales en `__cyberscore_statistics__`
    (incluyendo sub-dicts `live` en `picks`, pares `radiant_players`/`dire_players` y dicts por ID),
    ignorando diccionarios de traducción UI y devolviendo el mejor candidato con >= 6 héroes activos.
    """
    if not isinstance(raiz, (dict, list)):
        return None

    mejor_lista = None
    mejor_puntaje = (-1, -1, -1, -1)

    def _evaluar_lista(lista_cand):
        nonlocal mejor_lista, mejor_puntaje
        desemp = [_desempaquetar_item_jugador_live(x) for x in lista_cand]
        validos = [x for x in desemp if x is not None and _es_objeto_jugador_live_valido(x)]
        if len(validos) < 6 or len(validos) > 12:
            return
        activos = 0
        con_hero = 0
        con_items_rich = 0
        for p in validos:
            nw = _safe_int_cs(p.get("net_worth") if p.get("net_worth") is not None else (p.get("networth") if p.get("networth") is not None else p.get("nw")))
            lvl = _safe_int_cs(p.get("level") if p.get("level") is not None else p.get("lvl"), default=1)
            gpm = _safe_int_cs(p.get("gold_per_min") if p.get("gold_per_min") is not None else p.get("gpm"))
            if nw > 0 or lvl > 1 or gpm > 0:
                activos += 1
            if isinstance(p.get("hero"), dict) or p.get("hero_id") or p.get("hero_name"):
                con_hero += 1
            its = p.get("items")
            if (isinstance(its, list) and len(its) > 0) or _safe_int_cs(p.get("last_hits")) > 0 or _safe_int_cs(p.get("xpm")) > 0:
                con_items_rich += 1

        if activos < 6:
            return
        puntaje = (1 if len(validos) == 10 else 0, activos, con_hero, con_items_rich)
        if puntaje > mejor_puntaje:
            mejor_puntaje = puntaje
            mejor_lista = validos

    def _combinar_pares_equipo(lista_rad, lista_dir):
        comb = []
        for lado_k, lista_l in (("radiant", lista_rad), ("dire", lista_dir)):
            for p in lista_l:
                item_d = _desempaquetar_item_jugador_live(p, team_forzado=lado_k)
                if item_d is not None:
                    comb.append(item_d)
        if 6 <= len(comb) <= 12:
            _evaluar_lista(comb)

    def _recorrer(obj):
        if isinstance(obj, list):
            if 6 <= len(obj) <= 12 and all(isinstance(x, dict) for x in obj):
                _evaluar_lista(obj)
            for it in obj:
                if isinstance(it, (dict, list)):
                    _recorrer(it)
        elif isinstance(obj, dict):
            for k_rad, k_dir in (("radiant", "dire"), ("radiant_players", "dire_players"), ("players_radiant", "players_dire")):
                if isinstance(obj.get(k_rad), list) and isinstance(obj.get(k_dir), list):
                    _combinar_pares_equipo(obj[k_rad], obj[k_dir])

            tr_obj, td_obj = obj.get("team_radiant"), obj.get("team_dire")
            if isinstance(tr_obj, dict) and isinstance(td_obj, dict):
                for sub_lk in ("players", "live_players", "players_stats", "picks"):
                    if isinstance(tr_obj.get(sub_lk), list) and isinstance(td_obj.get(sub_lk), list):
                        _combinar_pares_equipo(tr_obj[sub_lk], td_obj[sub_lk])

            if 6 <= len(obj) <= 12 and all(isinstance(v, dict) for v in obj.values()):
                _evaluar_lista(list(obj.values()))

            for v in obj.values():
                if isinstance(v, (dict, list)):
                    _recorrer(v)

    _recorrer(raiz)
    return mejor_lista
