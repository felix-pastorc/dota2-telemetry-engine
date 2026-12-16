import time

import requests

import config
from core.logger import emit_log


def _headers_stratz():
    return {
        "Authorization": f"Bearer {config.STRATZ_API_KEY.strip()}",
        "Content-Type": "application/json",
        "User-Agent": "STRATZ_API",
        "Origin": "https://stratz.com",
        "Referer": "https://stratz.com/",
    }


def _obtener_matchups_fallback_opendota(ids_faltantes, log_cb=None):
    """
    Respaldo competitivo desde OpenDota (/api/heroes/{id}/matchups) cuando Stratz
    devuelve datos vacíos o no está disponible. Solo provee cruces `vs`.
    """
    if not ids_faltantes:
        return {}

    ids_limpios = sorted({
        int(x) for x in ids_faltantes
        if isinstance(x, (int, str)) and str(x).isdigit() and int(x) > 0
    })
    if not ids_limpios:
        return {}

    emit_log(f"   🔄 Consultando respaldo OpenDota Matchups para {len(ids_limpios)} héroes...", log_cb=log_cb)
    datos_od = {}
    for idx, hid in enumerate(ids_limpios):
        if idx > 0:
            time.sleep(0.25)
        try:
            resp = requests.get(
                f"https://api.opendota.com/api/heroes/{hid}/matchups",
                headers={"User-Agent": "Mozilla/5.0"},
                timeout=10,
            )
            if resp.status_code != 200:
                continue
            lista = resp.json()
            if not isinstance(lista, list):
                continue

            rivales = {}
            for item in lista:
                if not isinstance(item, dict):
                    continue
                hid2 = int(item.get("hero_id") or 0)
                mc = int(item.get("games_played") or 0)
                wc = int(item.get("wins") or 0)
                if hid2 > 0 and mc > 0:
                    rivales[hid2] = {
                        "matchCount": mc,
                        "winCount": wc,
                        "wr_matchup": round((wc / mc) * 100.0, 2),
                        "origen": "opendota",
                    }
            if rivales:
                datos_od[hid] = {"vs": rivales, "with": {}}
        except Exception as e:
            emit_log(f"   ⚠️ Error OpenDota Matchups para héroe {hid}: {e}", log_cb=log_cb, level="warning")
    return datos_od


def _parsear_respuesta_stratz_matchup(hero_stats, sub_ids):
    """Parsea nodos GraphQL `heroStats.h_<id>` (vs/with) de Stratz agregando winrate y synergy."""
    datos_lote = {}
    total_rivales = 0

    for hid in sub_ids:
        nodo = hero_stats.get(f"h_{hid}")
        lista_nodos = [nodo] if isinstance(nodo, dict) else (nodo if isinstance(nodo, list) else [])
        if not lista_nodos:
            continue

        acum_vs = {}
        acum_with = {}
        for item_nodo in lista_nodos:
            if not isinstance(item_nodo, dict):
                continue
            for campo, destino in (("vs", acum_vs), ("with", acum_with)):
                for cruce in (item_nodo.get(campo) or []):
                    if not isinstance(cruce, dict):
                        continue
                    hid2 = cruce.get("heroId2")
                    mc = int(cruce.get("matchCount") or 0)
                    wc = int(cruce.get("winCount") or 0)
                    syn_raw = cruce.get("synergy")
                    if hid2 and mc > 0:
                        hid2_int = int(hid2)
                        if hid2_int not in destino:
                            destino[hid2_int] = {
                                "matchCount": 0,
                                "winCount": 0,
                                "syn_sum": 0.0,
                                "syn_mc": 0,
                            }
                        destino[hid2_int]["matchCount"] += mc
                        destino[hid2_int]["winCount"] += wc
                        if isinstance(syn_raw, (int, float)) and not isinstance(syn_raw, bool):
                            destino[hid2_int]["syn_sum"] += float(syn_raw) * mc
                            destino[hid2_int]["syn_mc"] += mc

        if acum_vs or acum_with:
            datos_lote[hid] = {
                "vs": {
                    k: {
                        "matchCount": v["matchCount"],
                        "winCount": v["winCount"],
                        "wr_matchup": round((v["winCount"] / v["matchCount"]) * 100.0, 2),
                        "synergy": round(v["syn_sum"] / v["syn_mc"], 2) if v["syn_mc"] > 0 else None,
                        "origen": "stratz",
                    }
                    for k, v in acum_vs.items()
                },
                "with": {
                    k: {
                        "matchCount": v["matchCount"],
                        "winCount": v["winCount"],
                        "wr_matchup": round((v["winCount"] / v["matchCount"]) * 100.0, 2),
                        "synergy": round(v["syn_sum"] / v["syn_mc"], 2) if v["syn_mc"] > 0 else None,
                        "origen": "stratz",
                    }
                    for k, v in acum_with.items()
                },
            }
            total_rivales += len(datos_lote[hid]["vs"])

    return datos_lote, total_rivales


def consultar_lote_stratz_matchups(sub_ids, take_val, log_cb=None):
    """Ejecuta una consulta GraphQL de matchups Stratz por lote con reintento ante 429/5xx."""
    if not sub_ids or not config.STRATZ_API_KEY:
        return False, {}, 0.0, False

    args_take = f", take: {take_val}" if take_val is not None else ""
    bloques_alias = [
        (
            f"h_{hid}: matchUp(heroId: {hid}, bracketBasicIds: [DIVINE_IMMORTAL]{args_take}) "
            f"{{ heroId vs {{ heroId2 matchCount winCount synergy }} with {{ heroId2 matchCount winCount synergy }} }}"
        )
        for hid in sub_ids
    ]
    query_matchups = "query GetDraftMatchups {\n  heroStats {\n    " + "\n    ".join(bloques_alias) + "\n  }\n}"

    for intento in range(2):
        try:
            response = requests.post(
                config.STRATZ_URL,
                json={"query": query_matchups},
                headers=_headers_stratz(),
                timeout=20,
            )
            if response.status_code == 429 or response.status_code >= 500:
                detalle_err = response.text[:200].replace("\n", " ")
                emit_log(
                    f"   ⚠️ Stratz Matchups (take={take_val}) HTTP {response.status_code}: {detalle_err}",
                    log_cb=log_cb,
                    level="warning",
                )
                if intento == 0:
                    emit_log("   ⏳ Esperando 2.0s antes de reintentar Stratz Matchups...", log_cb=log_cb)
                    time.sleep(2.0)
                    continue
                return False, {}, 0.0, False

            if response.status_code != 200:
                detalle_err = response.text[:200].replace("\n", " ")
                emit_log(
                    f"   ⚠️ Stratz Matchups (take={take_val}) HTTP {response.status_code}: {detalle_err}",
                    log_cb=log_cb,
                    level="warning",
                )
                return False, {}, 0.0, False

            res_json = response.json()
            if res_json.get("errors"):
                emit_log(
                    f"   ⚠️ Error GraphQL Stratz (take={take_val}): {res_json['errors'][0].get('message')}",
                    log_cb=log_cb,
                    level="warning",
                )
                return False, {}, 0.0, False

            hero_stats = (res_json.get("data") or {}).get("heroStats") or {}
            datos_lote, total_rivales = _parsear_respuesta_stratz_matchup(hero_stats, sub_ids)
            promedio_rivales = (total_rivales / len(sub_ids)) if sub_ids else 0.0
            exito = len(datos_lote) > 0
            return exito, datos_lote, promedio_rivales, (not exito)
        except Exception as e:
            emit_log(
                f"   ⚠️ Error de red consultando matchups en Stratz (take={take_val}): {e}",
                log_cb=log_cb,
                level="warning",
            )
            if intento == 0:
                emit_log("   ⏳ Esperando 2.0s antes de reintentar Stratz Matchups...", log_cb=log_cb)
                time.sleep(2.0)
                continue
            return False, {}, 0.0, False
    return False, {}, 0.0, False
