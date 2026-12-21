import json

from core.cyberscore_stats_finder import _pick_tiene_datos_live_reales
from core.cyberscore_telemetry import (
    _a_numero_si_valido,
    _es_valor_etapa_torneo_ui,
    _sanitizar_sin_cuotas_ni_win_chance,
    es_diccionario_traduccion_ui,
)
from core.stats import _parsear_tiempo_mmss_o_seg, normalizar_texto

_CAMPOS_NUMERICOS_MONOTONICOS = {
    "game_time", "score_team_radiant", "score_team_dire",
    "level", "lvl", "kills", "deaths", "death", "assists",
    "last_hits", "lh", "denies", "dn", "xp",
}

_CAMPOS_LIVE_VOLATILES = {
    "gold", "gpm", "gold_per_min", "xpm", "xp_per_min",
    "net_worth", "networth", "nw",
    "buyback_cost", "buyback_cooldown",
    "respawn_seconds", "respawn_sec", "respawn_timer",
    "roshan_state_end_seconds", "roshan_state", "roshan_phase",
    "towers_state", "barracks_state",
    "alive", "items",
}


def es_valor_mas_rico(actual, nuevo, clave="", preferir_nuevo_live=False):
    if nuevo is None or nuevo == [] or nuevo == {} or nuevo == "":
        return False
    if clave == "networth" and isinstance(nuevo, str):
        return False
    if clave == "tournament_stage" and _es_valor_etapa_torneo_ui(nuevo):
        return False
    if isinstance(nuevo, dict) and es_diccionario_traduccion_ui(nuevo):
        return False
    if actual is None or actual == [] or actual == {} or actual == "":
        return True
    if clave == "tournament_stage" and _es_valor_etapa_torneo_ui(actual) and isinstance(nuevo, str) and nuevo.strip():
        return True
    if isinstance(actual, dict) and es_diccionario_traduccion_ui(actual):
        return True
    if isinstance(actual, str) and isinstance(nuevo, (dict, list)):
        return True
    if isinstance(actual, (int, float)) and not isinstance(actual, bool) and isinstance(nuevo, (dict, list)) and len(nuevo) > 0:
        return True
    if isinstance(actual, (dict, list)) and isinstance(nuevo, (int, float, str)) and not isinstance(nuevo, bool):
        if clave in ("networth", "experience", "xp", "exp", "xp_graph", "experience_graph", "picks", "bans", "towers_state", "barracks_state"):
            return False

    if preferir_nuevo_live and clave == "items" and isinstance(nuevo, list) and len(nuevo) > 0:
        return True

    if preferir_nuevo_live and clave in _CAMPOS_LIVE_VOLATILES and isinstance(nuevo, bool):
        return (not isinstance(actual, bool)) or (nuevo != actual)

    num_act = _a_numero_si_valido(actual)
    num_new = _a_numero_si_valido(nuevo)
    if num_new is not None:
        if num_act is None:
            return (clave in _CAMPOS_NUMERICOS_MONOTONICOS) or (preferir_nuevo_live and clave in _CAMPOS_LIVE_VOLATILES)
        if clave in _CAMPOS_NUMERICOS_MONOTONICOS:
            return (num_new > num_act) or (num_act == 0 and num_new != 0)
        if preferir_nuevo_live and clave in _CAMPOS_LIVE_VOLATILES:
            if clave in ("gpm", "gold_per_min", "xpm", "xp_per_min", "net_worth", "networth", "nw"):
                return num_new > 0 and num_new != num_act
            return num_new != num_act
        if num_act == 0 and num_new != 0:
            return True
        return False

    if isinstance(actual, str) and isinstance(nuevo, str):
        if actual.lower() in ["torneo", "tournament", "unknown"] and nuevo.lower() not in ["torneo", "tournament", "unknown"]:
            return True
        return len(nuevo) > len(actual)
    if isinstance(actual, list) and isinstance(nuevo, list):
        if len(nuevo) > len(actual):
            return True
        if len(nuevo) == len(actual) and len(nuevo) > 0 and isinstance(nuevo[-1], dict) and isinstance(actual[-1], dict):
            if clave in ("towers_state", "barracks_state"):
                def _bits_estado(elem):
                    return (str(elem.get("value_radiant") or "").strip() + str(elem.get("value_dire") or "").strip())

                bits_new = _bits_estado(nuevo[-1])
                bits_act = _bits_estado(actual[-1])
                if not bits_new or not any(ch in ("0", "1") for ch in bits_new):
                    return False
                if not bits_act or not any(ch in ("0", "1") for ch in bits_act):
                    return True
                if len(bits_new) < len(bits_act):
                    return False
                ones_new = bits_new.count("1")
                ones_act = bits_act.count("1")
                if ones_new < ones_act:
                    return True
                if ones_new > ones_act:
                    return False
                return bool(preferir_nuevo_live and nuevo != actual)
            if clave in ("networth", "experience", "xp", "exp", "xp_graph", "experience_graph"):
                def _ts_ultimo(elem):
                    t_r = elem.get("timeSeconds") if elem.get("timeSeconds") is not None else elem.get("time")
                    return _parsear_tiempo_mmss_o_seg(t_r)
                t_new = _ts_ultimo(nuevo[-1])
                t_act = _ts_ultimo(actual[-1])
                if t_new is not None and t_act is not None:
                    if t_new > t_act:
                        return True
                    if t_new < t_act:
                        return False
                    return bool(preferir_nuevo_live and nuevo != actual)
                return bool(preferir_nuevo_live and nuevo != actual)
            return len(json.dumps(nuevo, default=str)) > len(json.dumps(actual, default=str))
    if isinstance(actual, dict) and isinstance(nuevo, dict):
        return len(json.dumps(nuevo, default=str)) > len(json.dumps(actual, default=str))
    return False


def _fusionar_picks_cyberscore(picks_actual, picks_nuevo, preferir_nuevo_live=False):
    """
    Fusiona listas `picks` preservando siempre la identidad real de `player` y `hero`
    del overview cuando llegan objetos enriquecidos con stats/items desde React o `single__statistics`.
    """
    actual_limpio = [dict(x) for x in (picks_actual or []) if isinstance(x, dict) and not es_diccionario_traduccion_ui(x)]
    nuevo_limpio = [dict(x) for x in (picks_nuevo or []) if isinstance(x, dict) and not es_diccionario_traduccion_ui(x)]

    if not nuevo_limpio and not actual_limpio:
        return []
    if not nuevo_limpio:
        return actual_limpio

    def _info_claves_pick(pk):
        h_obj = pk.get("hero") if isinstance(pk.get("hero"), dict) else {}
        pl_obj = pk.get("player") if isinstance(pk.get("player"), dict) else {}
        team_s = str(pk.get("team") or "").strip().lower()
        if team_s not in ("radiant", "dire"):
            team_s = "radiant" if pk.get("team") in (0, "0") else ("dire" if pk.get("team") in (1, "1") else "")

        raw_uid = pk.get("id")
        pick_uuid = None
        if raw_uid not in (None, "", 0, "0") and not isinstance(raw_uid, bool):
            s_uid = str(raw_uid).strip()
            if s_uid and not s_uid.isdigit():
                pick_uuid = s_uid.lower()

        pid_raw = pk.get("player_id") or pl_obj.get("id")
        pid_key = str(pid_raw) if pid_raw not in (None, "", 0) else None

        hid_raw = pk.get("hero_id") or h_obj.get("id_steam")
        hid_key = (team_s, str(hid_raw)) if (team_s and hid_raw not in (None, "", 0)) else None

        h_nom = str(h_obj.get("name") or h_obj.get("title") or pk.get("hero_name") or "").strip()
        h_nom_norm = normalizar_texto(h_nom)
        hnom_key = (team_s, h_nom_norm) if (team_s and h_nom_norm) else None

        ord_raw = pk.get("order")
        ord_key = None
        if team_s and isinstance(ord_raw, (int, float)) and not isinstance(ord_raw, bool):
            ord_key = (team_s, "order", int(ord_raw))
        elif team_s and isinstance(ord_raw, str) and ord_raw.strip().isdigit():
            ord_key = (team_s, "order", int(ord_raw.strip()))

        role_raw = pl_obj.get("role") if pl_obj.get("role") is not None else pk.get("pos")
        role_key = None
        if team_s and isinstance(role_raw, (int, float)) and not isinstance(role_raw, bool):
            role_key = (team_s, "role", int(role_raw))
        elif team_s and isinstance(role_raw, str) and role_raw.strip().isdigit():
            role_key = (team_s, "role", int(role_raw.strip()))

        return pick_uuid, pid_key, hid_key, hnom_key, ord_key, role_key, h_nom_norm

    def _progreso_monotonico_pick(pk):
        if not isinstance(pk, dict):
            return (0, 0)
        bloques = [pk]
        for sub_k in ("live", "live_stats", "player_stats"):
            if isinstance(pk.get(sub_k), dict):
                bloques.append(pk[sub_k])
        max_lvl, max_kda = 0, 0
        for b in bloques:
            lvl_v = int(_a_numero_si_valido(b.get("level") if b.get("level") is not None else b.get("lvl")) or 0)
            k_v = int(_a_numero_si_valido(b.get("kills")) or 0)
            d_v = int(_a_numero_si_valido(b.get("deaths") if b.get("deaths") is not None else b.get("death")) or 0)
            a_v = int(_a_numero_si_valido(b.get("assists")) or 0)
            max_lvl = max(max_lvl, lvl_v)
            max_kda = max(max_kda, k_v + d_v + a_v)
        return (max_lvl, max_kda)

    def _fusionar_un_pick(base_pk, extra_pk):
        res = dict(base_pk)
        extra_san = _sanitizar_sin_cuotas_ni_win_chance(extra_pk)
        usar_live = preferir_nuevo_live and _pick_tiene_datos_live_reales(extra_san)

        prog_base = _progreso_monotonico_pick(res)
        prog_extra = _progreso_monotonico_pick(extra_san)
        extra_es_mas_antiguo = (
            prog_extra[0] > 0 and prog_base[0] > 0
            and (prog_extra[0] < prog_base[0] or (prog_extra[0] == prog_base[0] and prog_extra[1] < prog_base[1]))
        )
        preferir_volatiles_extra = bool(usar_live and not extra_es_mas_antiguo)

        for sub_dict_k in ("player", "hero", "live", "live_stats", "player_stats"):
            if isinstance(extra_san.get(sub_dict_k), dict):
                sub_prefer_live = preferir_volatiles_extra and sub_dict_k in ("live", "live_stats", "player_stats")
                if isinstance(res.get(sub_dict_k), dict):
                    merged_sub = dict(res[sub_dict_k])
                    for sk, sv in extra_san[sub_dict_k].items():
                        if sk == "items" and isinstance(sv, list) and len(sv) > 0:
                            act_sub_its = merged_sub.get("items")
                            if not (isinstance(act_sub_its, list) and len(act_sub_its) > 0) or preferir_volatiles_extra:
                                merged_sub[sk] = list(sv)
                        elif es_valor_mas_rico(merged_sub.get(sk), sv, sk, preferir_nuevo_live=sub_prefer_live):
                            merged_sub[sk] = sv
                    res[sub_dict_k] = merged_sub
                else:
                    res[sub_dict_k] = dict(extra_san[sub_dict_k])

        for k, v in extra_san.items():
            if k in ("player", "hero", "live", "live_stats", "player_stats"):
                continue
            if k == "items" and isinstance(v, list) and len(v) > 0:
                act_its = res.get("items")
                if not (isinstance(act_its, list) and len(act_its) > 0) or preferir_volatiles_extra:
                    res["items"] = list(v)
                continue
            if isinstance(v, bool):
                if k in ("has_aghs_scepter", "has_aghs_shard", "has_moonshard"):
                    if res.get(k) is None or v is True:
                        res[k] = v
                elif preferir_volatiles_extra and k in _CAMPOS_LIVE_VOLATILES:
                    res[k] = v
                elif res.get(k) is None:
                    res[k] = v
            elif es_valor_mas_rico(res.get(k), v, k, preferir_nuevo_live=preferir_volatiles_extra):
                res[k] = v
        return res

    if actual_limpio:
        resultado = [dict(x) for x in actual_limpio]
        entrada_nuevo = nuevo_limpio
    else:
        resultado = []
        entrada_nuevo = sorted(nuevo_limpio, key=lambda x: 0 if _info_claves_pick(x)[6] else 1)

    idx_pick_uuid, idx_pid, idx_hid, idx_hnom, idx_ord, idx_role = {}, {}, {}, {}, {}, {}

    def _indexar_pick(idx, pk):
        uid_k, pid_k, hid_k, hnom_k, ord_k, role_k, _ = _info_claves_pick(pk)
        if uid_k and uid_k not in idx_pick_uuid:
            idx_pick_uuid[uid_k] = idx
        if pid_k and pid_k not in idx_pid:
            idx_pid[pid_k] = idx
        if hid_k and hid_k not in idx_hid:
            idx_hid[hid_k] = idx
        if hnom_k and hnom_k not in idx_hnom:
            idx_hnom[hnom_k] = idx
        if ord_k and ord_k not in idx_ord:
            idx_ord[ord_k] = idx
        if role_k and role_k not in idx_role:
            idx_role[role_k] = idx

    for idx, pk in enumerate(resultado):
        _indexar_pick(idx, pk)

    for pk_new in entrada_nuevo:
        uid_k, pid_k, hid_k, hnom_k, ord_k, role_k, h_norm_new = _info_claves_pick(pk_new)
        idx_match = None
        if uid_k and uid_k in idx_pick_uuid:
            idx_match = idx_pick_uuid[uid_k]
        elif pid_k and pid_k in idx_pid:
            idx_match = idx_pid[pid_k]
        elif hid_k and hid_k in idx_hid:
            idx_match = idx_hid[hid_k]
        elif hnom_k and hnom_k in idx_hnom:
            idx_match = idx_hnom[hnom_k]
        elif ord_k and ord_k in idx_ord:
            idx_match = idx_ord[ord_k]
        elif role_k and role_k in idx_role:
            idx_match = idx_role[role_k]

        if idx_match is not None:
            uid_base, _, _, _, _, _, h_norm_base = _info_claves_pick(resultado[idx_match])
            if (uid_base and uid_k and uid_base != uid_k) or (h_norm_base and h_norm_new and h_norm_base != h_norm_new):
                idx_match = None

        if idx_match is not None:
            resultado[idx_match] = _fusionar_un_pick(resultado[idx_match], pk_new)
            _indexar_pick(idx_match, resultado[idx_match])
        else:
            actual_tiene_heroes = any(_info_claves_pick(x)[6] for x in resultado)
            if not (actual_tiene_heroes and not h_norm_new):
                resultado.append(_sanitizar_sin_cuotas_ni_win_chance(pk_new))
                _indexar_pick(len(resultado) - 1, resultado[-1])

    return resultado
