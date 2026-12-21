import time

import requests

import config
from core.logger import emit_log
from core.matchups_fetchers import (  # noqa: F401
    _headers_stratz,
    _obtener_matchups_fallback_opendota,
    _parsear_respuesta_stratz_matchup,
    consultar_lote_stratz_matchups,
)

_CACHE_MATCHUPS_STRATZ = {}


def obtener_matchups_draft_stratz(ids_heroes_radiant, ids_heroes_dire, log_cb=None):
    """
    Consulta matchups `vs` y sinergias `with` en Stratz DIVINE_IMMORTAL en una sola petición
    por lote (con caché en memoria, reintento HTTP 429/5xx y respaldo en OpenDota),
    completando de forma simétrica los cruces faltantes.
    """
    ids_rad_limpios = sorted({
        int(x) for x in ids_heroes_radiant
        if isinstance(x, (int, str)) and str(x).isdigit() and int(x) > 0
    })
    ids_dire_limpios = sorted({
        int(x) for x in ids_heroes_dire
        if isinstance(x, (int, str)) and str(x).isdigit() and int(x) > 0
    })
    if not ids_rad_limpios or not ids_dire_limpios:
        return {}

    todos_ids = set(ids_rad_limpios + ids_dire_limpios)
    ahora = time.time()
    mapa_matchups = {}

    for hid in todos_ids:
        entrada_cache = _CACHE_MATCHUPS_STRATZ.get(hid)
        if (
            isinstance(entrada_cache, dict)
            and (ahora - float(entrada_cache.get("ts") or 0.0)) < config.TIEMPO_EXPIRACION_META_SEG
            and isinstance(entrada_cache.get("vs"), dict)
            and isinstance(entrada_cache.get("with"), dict)
            and (entrada_cache["vs"] or entrada_cache["with"])
        ):
            muestra_stratz = next(
                (v for v in entrada_cache["vs"].values() if isinstance(v, dict) and v.get("origen") == "stratz"),
                None,
            )
            if muestra_stratz is None or "synergy" in muestra_stratz:
                mapa_matchups[hid] = {
                    "vs": {k: dict(v) for k, v in entrada_cache["vs"].items()},
                    "with": {k: dict(v) for k, v in entrada_cache["with"].items()},
                }

    ids_rad_faltantes = [hid for hid in ids_rad_limpios if hid not in mapa_matchups]
    ids_dire_faltantes = [hid for hid in ids_dire_limpios if hid not in mapa_matchups]
    faltantes_total = set(ids_rad_faltantes + ids_dire_faltantes)

    if not faltantes_total:
        emit_log(f"⚔️ Matchups y sinergias de {len(todos_ids)} héroes cargados desde caché.", log_cb=log_cb)
    elif config.STRATZ_API_KEY:
        en_cache = len(todos_ids) - len(faltantes_total)
        emit_log(
            f"⚔️ Consultando matchups (vs + with) en Stratz para {len(faltantes_total)} héroes ({en_cache} en caché)...",
            log_cb=log_cb,
        )

    datos_nuevos_stratz = {}
    if config.STRATZ_API_KEY:
        for idx_lote, lote_ids in enumerate([lote for lote in (ids_rad_faltantes, ids_dire_faltantes) if lote]):
            if idx_lote > 0:
                time.sleep(0.7)
            exito, datos_lote, _, resp_vacia = consultar_lote_stratz_matchups(lote_ids, 150, log_cb=log_cb)
            if exito:
                datos_nuevos_stratz.update(datos_lote)
                continue
            if resp_vacia:
                emit_log(
                    "   ⚠️ Stratz Matchups devolvió datos vacíos ([]). Activando respaldo OpenDota...",
                    log_cb=log_cb,
                    level="warning",
                )
                continue

            emit_log("   🔄 Probando fallback de matchups sin parámetro take...", log_cb=log_cb)
            exito_sin, datos_sin, prom_sin, _ = consultar_lote_stratz_matchups(lote_ids, None, log_cb=log_cb)
            if exito_sin and prom_sin >= 30.0:
                datos_nuevos_stratz.update(datos_sin)
                continue

            emit_log("   🔄 Dividiendo consulta de matchups en sub-lotes pequeños (2 héroes)...", log_cb=log_cb)
            datos_fallback_sub = {}
            for i in range(0, len(lote_ids), 2):
                sub_ids = lote_ids[i:i + 2]
                obtenido = False
                for take_cand in (150, 100, 50):
                    exito_sub, datos_sub, _, vacia_sub = consultar_lote_stratz_matchups(sub_ids, take_cand, log_cb=log_cb)
                    if exito_sub:
                        datos_fallback_sub.update(datos_sub)
                        obtenido = True
                        break
                    if vacia_sub:
                        break
                if not obtenido and exito_sin:
                    for hid in sub_ids:
                        if hid in datos_sin:
                            datos_fallback_sub[hid] = datos_sin[hid]

            if datos_fallback_sub:
                datos_nuevos_stratz.update(datos_fallback_sub)
            elif exito_sin:
                datos_nuevos_stratz.update(datos_sin)

    ts_guardado = time.time()
    for hid_nuevo, bloque_m in datos_nuevos_stratz.items():
        if bloque_m.get("vs") or bloque_m.get("with"):
            _CACHE_MATCHUPS_STRATZ[hid_nuevo] = {
                "ts": ts_guardado,
                "vs": {k: dict(v) for k, v in (bloque_m.get("vs") or {}).items()},
                "with": {k: dict(v) for k, v in (bloque_m.get("with") or {}).items()},
            }
            mapa_matchups[hid_nuevo] = bloque_m

    ids_aun_faltantes = sorted(todos_ids - set(mapa_matchups.keys()))
    if ids_aun_faltantes:
        datos_od = _obtener_matchups_fallback_opendota(ids_aun_faltantes, log_cb=log_cb)
        ts_od = time.time()
        for hid_od, bloque_od in datos_od.items():
            if bloque_od.get("vs"):
                _CACHE_MATCHUPS_STRATZ[hid_od] = {
                    "ts": ts_od,
                    "vs": {k: dict(v) for k, v in bloque_od["vs"].items()},
                    "with": {},
                }
                mapa_matchups[hid_od] = bloque_od

    for _, bloque_a in list(mapa_matchups.items()):
        for hid_b, datos_vs in list((bloque_a.get("vs") or {}).items()):
            if hid_b in todos_ids:
                mapa_matchups.setdefault(hid_b, {"vs": {}, "with": {}})
                for hid_a_k, b_a in list(mapa_matchups.items()):
                    if hid_b in (b_a.get("vs") or {}) and hid_a_k not in mapa_matchups[hid_b]["vs"]:
                        d_v = b_a["vs"][hid_b]
                        mc = d_v["matchCount"]
                        wc_inv = max(0, mc - d_v["winCount"])
                        syn_vs = d_v.get("synergy")
                        mapa_matchups[hid_b]["vs"][hid_a_k] = {
                            "matchCount": mc,
                            "winCount": wc_inv,
                            "wr_matchup": round((wc_inv / mc) * 100.0, 2) if mc > 0 else 50.0,
                            "synergy": round(-float(syn_vs), 2) if syn_vs is not None else None,
                            "origen": d_v.get("origen", "stratz"),
                        }
        for hid_b in list((bloque_a.get("with") or {}).keys()):
            if hid_b in todos_ids:
                mapa_matchups.setdefault(hid_b, {"vs": {}, "with": {}})

    for hid_a, bloque_a in list(mapa_matchups.items()):
        for hid_b, datos_with in list((bloque_a.get("with") or {}).items()):
            if hid_b in todos_ids:
                mapa_matchups.setdefault(hid_b, {"vs": {}, "with": {}})
                if hid_a not in mapa_matchups[hid_b]["with"]:
                    mc = datos_with["matchCount"]
                    wc = datos_with["winCount"]
                    syn_with = datos_with.get("synergy")
                    mapa_matchups[hid_b]["with"][hid_a] = {
                        "matchCount": mc,
                        "winCount": wc,
                        "wr_matchup": round((wc / mc) * 100.0, 2) if mc > 0 else 50.0,
                        "synergy": round(float(syn_with), 2) if syn_with is not None else None,
                        "origen": datos_with.get("origen", "stratz"),
                    }

    if mapa_matchups:
        cruces_vs = sum(
            1 for ha in ids_rad_limpios for hb in ids_dire_limpios
            if hb in ((mapa_matchups.get(ha) or {}).get("vs") or {})
        )
        emit_log(
            f"   ✅ Matchups listos ({len(mapa_matchups)} héroes | {cruces_vs}/{len(ids_rad_limpios) * len(ids_dire_limpios)} cruces vs 5v5).",
            log_cb=log_cb,
        )
    else:
        emit_log("   ⚠️ No se pudieron obtener matchups de Stratz ni OpenDota.", log_cb=log_cb, level="warning")

    return mapa_matchups


def _es_entrada_stratz_valida(entrada):
    return (
        isinstance(entrada, dict)
        and int(entrada.get("matchCount") or 0) > 0
        and isinstance(entrada.get("synergy"), (int, float))
        and not isinstance(entrada.get("synergy"), bool)
    )


def construir_draft_matchups_stratz(heroes_rad_info, heroes_dire_info, timeout_seg=10, log_cb=None):
    """
    Consulta Stratz GraphQL (DIVINE_IMMORTAL) con reintentos 429/5xx (reutilizando
    `consultar_lote_stratz_matchups`) y respaldo en OpenDota (`/api/heroes/{id}/matchups`)
    para los héroes faltantes o cuando falta `STRATZ_API_KEY`.
    Filtra counters relevantes (`abs(synergy) >= 2.0`) y sinergias del mismo equipo (`synergy >= 2.0`),
    respetando `config.MIN_MUESTRA_MATCHUP`.
    """
    _ = timeout_seg

    def _limpiar_lista_heroes(lista):
        vistos = set()
        salida = []
        for h in (lista or []):
            if not isinstance(h, dict):
                continue
            try:
                hid_int = int(h.get("hero_id"))
            except (TypeError, ValueError):
                continue
            if hid_int > 0 and hid_int not in vistos:
                vistos.add(hid_int)
                salida.append((hid_int, str(h.get("heroe") or f"Hero_{hid_int}").strip()))
        return salida

    rad_validos = _limpiar_lista_heroes(heroes_rad_info)
    dire_validos = _limpiar_lista_heroes(heroes_dire_info)
    if not rad_validos or not dire_validos:
        return None

    wr_base_by_hid = {}
    for h in list(heroes_rad_info or []) + list(heroes_dire_info or []):
        if not isinstance(h, dict):
            continue
        try:
            hid_int = int(h.get("hero_id"))
        except (TypeError, ValueError):
            continue
        if hid_int > 0:
            wr_b = float(h.get("wr_base_immortal") or 0.0)
            wr_base_by_hid[hid_int] = wr_b if wr_b > 0 else 50.0

    todos_ids = sorted({hid for hid, _ in (rad_validos + dire_validos)})
    ahora = time.time()
    mapa_stratz = {}
    for hid in todos_ids:
        entrada_cache = _CACHE_MATCHUPS_STRATZ.get(hid)
        if (
            isinstance(entrada_cache, dict)
            and (ahora - float(entrada_cache.get("ts") or 0.0)) < config.TIEMPO_EXPIRACION_META_SEG
            and isinstance(entrada_cache.get("vs"), dict)
            and isinstance(entrada_cache.get("with"), dict)
        ):
            tiene_stratz = any(
                isinstance(v, dict) and v.get("origen") == "stratz" and "synergy" in v
                for v in list(entrada_cache["vs"].values()) + list(entrada_cache["with"].values())
            )
            tiene_od = (not config.STRATZ_API_KEY) and any(
                isinstance(v, dict) and v.get("origen") == "opendota"
                for v in entrada_cache["vs"].values()
            )
            if tiene_stratz or tiene_od:
                mapa_stratz[hid] = {
                    "vs": {k: dict(v) for k, v in entrada_cache["vs"].items()},
                    "with": {k: dict(v) for k, v in entrada_cache["with"].items()},
                }

    faltantes = [hid for hid in todos_ids if hid not in mapa_stratz]
    if faltantes and config.STRATZ_API_KEY:
        datos_nuevos_stratz = {}
        exito, datos_lote, _, resp_vacia = consultar_lote_stratz_matchups(faltantes, 150, log_cb=log_cb)
        if exito:
            datos_nuevos_stratz.update(datos_lote)
        elif not resp_vacia:
            emit_log("   🔄 draft_matchups_stratz: probando fallback sin parámetro take...", log_cb=log_cb)
            exito_sin, datos_sin, prom_sin, _ = consultar_lote_stratz_matchups(faltantes, None, log_cb=log_cb)
            if exito_sin and prom_sin >= 30.0:
                datos_nuevos_stratz.update(datos_sin)
            else:
                emit_log("   🔄 draft_matchups_stratz: dividiendo consulta en sub-lotes de 2 héroes...", log_cb=log_cb)
                for i in range(0, len(faltantes), 2):
                    sub_ids = faltantes[i:i + 2]
                    obtenido = False
                    for take_cand in (150, 100, 50):
                        exito_sub, datos_sub, _, vacia_sub = consultar_lote_stratz_matchups(sub_ids, take_cand, log_cb=log_cb)
                        if exito_sub:
                            datos_nuevos_stratz.update(datos_sub)
                            obtenido = True
                            break
                        if vacia_sub:
                            break
                    if not obtenido and exito_sin:
                        for hid in sub_ids:
                            if hid in datos_sin:
                                datos_nuevos_stratz[hid] = datos_sin[hid]

        ts_now = time.time()
        for hid_nuevo, bloque_m in datos_nuevos_stratz.items():
            if bloque_m.get("vs") or bloque_m.get("with"):
                _CACHE_MATCHUPS_STRATZ[hid_nuevo] = {
                    "ts": ts_now,
                    "vs": {k: dict(v) for k, v in (bloque_m.get("vs") or {}).items()},
                    "with": {k: dict(v) for k, v in (bloque_m.get("with") or {}).items()},
                }
                mapa_stratz[hid_nuevo] = bloque_m

    ids_aun_faltantes = [hid for hid in todos_ids if hid not in mapa_stratz]
    if ids_aun_faltantes:
        datos_od = _obtener_matchups_fallback_opendota(ids_aun_faltantes, log_cb=log_cb)
        ts_od = time.time()
        for hid_od, bloque_od in datos_od.items():
            if bloque_od.get("vs"):
                _CACHE_MATCHUPS_STRATZ[hid_od] = {
                    "ts": ts_od,
                    "vs": {k: dict(v) for k, v in bloque_od["vs"].items()},
                    "with": {},
                }
                mapa_stratz[hid_od] = bloque_od

    if not mapa_stratz:
        emit_log("   ⚠️ draft_matchups_stratz sin datos de Stratz ni OpenDota; devolviendo null.", log_cb=log_cb, level="warning")
        return None

    def _eval_matchup_entry(entrada, hid_self):
        if _es_entrada_stratz_valida(entrada):
            mc_v = int(entrada["matchCount"])
            wr_v = float(entrada["winCount"]) / mc_v
            return float(entrada["synergy"]), wr_v, mc_v, "stratz"
        if isinstance(entrada, dict) and entrada.get("origen") == "opendota":
            mc_v = int(entrada.get("matchCount") or 0)
            if mc_v > 0:
                wr_pct = float(entrada.get("wr_matchup") if entrada.get("wr_matchup") is not None else (float(entrada.get("winCount") or 0) / mc_v * 100.0))
                syn_od = wr_pct - wr_base_by_hid.get(hid_self, 50.0)
                return syn_od, wr_pct / 100.0, mc_v, "opendota"
        return None

    min_muestra = max(1, int(config.MIN_MUESTRA_MATCHUP or 120))
    usados_stratz = False
    usados_opendota = False
    notable_counters_vs = []
    for id_r, nom_r in rad_validos:
        vs_r = (mapa_stratz.get(id_r) or {}).get("vs") or {}
        for id_d, nom_d in dire_validos:
            d_rd, d_dr = vs_r.get(id_d), ((mapa_stratz.get(id_d) or {}).get("vs") or {}).get(id_r)
            ev_rd = _eval_matchup_entry(d_rd, id_r)
            ev_dr = _eval_matchup_entry(d_dr, id_d)
            if ev_rd is None and ev_dr is None:
                continue
            if ev_rd is not None and ev_dr is not None:
                syn_rad = round((ev_rd[0] - ev_dr[0]) / 2.0, 2)
                wr_rad = round((ev_rd[1] + (1.0 - ev_dr[1])) * 50.0, 1)
                mc = max(ev_rd[2], ev_dr[2])
                origs = {ev_rd[3], ev_dr[3]}
            elif ev_rd is not None:
                syn_rad, wr_rad, mc = round(ev_rd[0], 2), round(ev_rd[1] * 100.0, 1), ev_rd[2]
                origs = {ev_rd[3]}
            else:
                syn_rad, wr_rad, mc = round(-ev_dr[0], 2), round((1.0 - ev_dr[1]) * 100.0, 1), ev_dr[2]
                origs = {ev_dr[3]}

            if "stratz" in origs:
                usados_stratz = True
            if "opendota" in origs:
                usados_opendota = True

            if mc >= min_muestra and abs(syn_rad) >= 2.0:
                if syn_rad > 0:
                    ch, cs, th, ts_side, syn_out, wr_out = nom_r, "Radiant", nom_d, "Dire", syn_rad, wr_rad
                else:
                    ch, cs, th, ts_side, syn_out, wr_out = nom_d, "Dire", nom_r, "Radiant", round(-syn_rad, 2), round(100.0 - wr_rad, 1)
                notable_counters_vs.append({
                    "counter_hero": ch, "counter_side": cs, "target_hero": th, "target_side": ts_side,
                    "advantage": f"{ch} ({cs}) > {th} ({ts_side})", "synergy": syn_out, "winrate": wr_out, "matches": mc,
                })

    notable_counters_vs.sort(key=lambda x: (x["synergy"], x["matches"]), reverse=True)
    conteo_target, counters_filtrados = {}, []
    for item_c in notable_counters_vs:
        tgt = item_c["target_hero"]
        if conteo_target.get(tgt, 0) >= 2:
            continue
        conteo_target[tgt] = conteo_target.get(tgt, 0) + 1
        counters_filtrados.append(item_c)
        if len(counters_filtrados) >= 6:
            break

    notable_synergies_with = []
    for side_label, lista_lado in (("Radiant", rad_validos), ("Dire", dire_validos)):
        for i in range(len(lista_lado)):
            id_a, nom_a = lista_lado[i]
            with_a = (mapa_stratz.get(id_a) or {}).get("with") or {}
            for j in range(i + 1, len(lista_lado)):
                id_b, nom_b = lista_lado[j]
                d_ab, d_ba = with_a.get(id_b), ((mapa_stratz.get(id_b) or {}).get("with") or {}).get(id_a)
                ab_ok, ba_ok = _es_entrada_stratz_valida(d_ab), _es_entrada_stratz_valida(d_ba)
                if not ab_ok and not ba_ok:
                    continue
                if ab_ok and ba_ok:
                    syn_val = round((float(d_ab["synergy"]) + float(d_ba["synergy"])) / 2.0, 2)
                    wr_val = round(((d_ab["winCount"] / d_ab["matchCount"]) + (d_ba["winCount"] / d_ba["matchCount"])) * 50.0, 1)
                    mc = max(int(d_ab["matchCount"]), int(d_ba["matchCount"]))
                else:
                    d_one = d_ab if ab_ok else d_ba
                    syn_val, wr_val, mc = round(float(d_one["synergy"]), 2), round((d_one["winCount"] / d_one["matchCount"]) * 100.0, 1), int(d_one["matchCount"])
                if mc >= min_muestra and syn_val >= 2.0:
                    notable_synergies_with.append({"side": side_label, "heroes": [nom_a, nom_b], "synergy": syn_val, "winrate": wr_val, "matches": mc})

    notable_synergies_with.sort(key=lambda x: (x["synergy"], x["matches"]), reverse=True)
    all_counters_compact = [
        {
            "counter_hero": c["counter_hero"],
            "counter_side": c["counter_side"],
            "target_hero": c["target_hero"],
            "target_side": c["target_side"],
            "synergy": c["synergy"],
            "winrate": c["winrate"],
            "matches": c["matches"],
        }
        for c in notable_counters_vs
    ]
    if not usados_stratz and not usados_opendota:
        for b_m in mapa_stratz.values():
            for v_m in (b_m.get("vs") or {}).values():
                if isinstance(v_m, dict):
                    if v_m.get("origen") == "stratz":
                        usados_stratz = True
                    elif v_m.get("origen") == "opendota":
                        usados_opendota = True
    if usados_stratz and usados_opendota:
        source_tag = "stratz_divine_immortal_plus_opendota_fallback"
        caveat_txt = "DIVINE_IMMORTAL pubs (Stratz) + respaldo OpenDota en héroes faltantes; sin filtro de rol (ponderar bajo en flex picks)"
    elif usados_opendota:
        source_tag = "opendota_fallback"
        caveat_txt = "Respaldo OpenDota /heroes/{id}/matchups (solo cruces vs, sin filtro de rol; sinergia aproximada sobre WR base)"
    else:
        source_tag = "stratz_divine_immortal"
        caveat_txt = "DIVINE_IMMORTAL pubs sin filtro de rol; synergy = ventaja relativa sobre WR base pub (ponderar bajo en flex picks)"
    return {
        "source": source_tag,
        "caveat": caveat_txt,
        "notable_counters_vs": counters_filtrados,
        "all_counters_vs": all_counters_compact,
        "notable_synergies_with": notable_synergies_with[:4],
    }


def calcular_key_deltas_draft(heroes_rad_info, heroes_dire_info, mapa_matchups):
    """Calcula para cada héroe del draft hasta 4 deltas relevantes (`abs(score) >= 1.2`)."""
    if not mapa_matchups:
        return {}
    deltas_por_hid = {}

    def _evaluar_equipo(equipo_propio, equipo_rival):
        for h_a in equipo_propio:
            id_a = h_a["hero_id"]
            wr_base_a = h_a["wr_base_immortal"] if h_a["wr_base_immortal"] > 0 else 50.0
            bloque_a = mapa_matchups.get(id_a) or {}
            vs_dict, with_dict = bloque_a.get("vs") or {}, bloque_a.get("with") or {}
            aliados = [h for h in equipo_propio if h["hero_id"] != id_a]
            candidatos = []

            for tipo_c, lista_c, dict_c in (("vs", equipo_rival, vs_dict), ("with", aliados, with_dict)):
                for h_b in lista_c:
                    datos_c = dict_c.get(h_b["hero_id"])
                    if not datos_c:
                        continue
                    mc = int(datos_c.get("matchCount") or 0)
                    es_od = (datos_c.get("origen") == "opendota")
                    if mc <= 0 or (es_od and mc < 15):
                        continue
                    if not es_od and datos_c.get("synergy") is not None:
                        delta_pp = round(float(datos_c["synergy"]), 2)
                    elif tipo_c == "vs":
                        delta_pp = round(float(datos_c["wr_matchup"]) - wr_base_a, 2)
                    else:
                        wr_base_al = h_b["wr_base_immortal"] if h_b["wr_base_immortal"] > 0 else 50.0
                        delta_pp = round(float(datos_c["wr_matchup"]) - (wr_base_a + wr_base_al - 50.0), 2)
                    score = delta_pp * (float(mc) / (float(mc) + 300.0))
                    if abs(score) >= 1.2:
                        candidatos.append({
                            "_score": abs(score), "type": tipo_c, "target": h_b["heroe"],
                            "delta_pp": delta_pp, "n": mc, "source": "opendota_pro" if es_od else "sub8500_immortal",
                        })

            candidatos.sort(key=lambda x: x["_score"], reverse=True)
            deltas_por_hid[id_a] = [{k: v for k, v in c.items() if k != "_score"} for c in candidatos[:4]]

    _evaluar_equipo(heroes_rad_info, heroes_dire_info)
    _evaluar_equipo(heroes_dire_info, heroes_rad_info)
    return deltas_por_hid
