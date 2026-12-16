import json
import os
from datetime import datetime, timezone

import requests

import config
from core.logger import emit_log, registrar_error_log
from core.patch_sync_helpers import (  # noqa: F401
    _CACHE_OPENDOTA_PATCHES,
    _calcular_regimen_parche,
    _construir_estado_patch_desde_timestamps,
    _obtener_versiones_opendota,
    _resolver_fallback_parche_desde_apis,
)
from core.stats import _tupla_version_parche

_ABILITIES_BY_ID = {}
_PATCH_CACHE_DATA = {}
_ULTIMO_ESTADO_PARCHE = None
_ULTIMO_AVISO_CYCLE_RULES = None


def _leer_json_seguro(ruta):
    if not ruta or not os.path.isfile(ruta):
        return None
    try:
        with open(ruta, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


def _guardar_json_seguro(ruta, datos, log_cb=None):
    try:
        os.makedirs(os.path.dirname(ruta), exist_ok=True)
        with open(ruta, "w", encoding="utf-8") as f:
            json.dump(datos, f, indent=2, ensure_ascii=False)
        return True
    except Exception as e:
        registrar_error_log(f"Error guardando JSON en {ruta}: {e}", log_cb=log_cb)
        return False


def verificar_vigencia_cycle_rules(estado_patch, ruta_rules=None, log_cb=None):
    """Advierte si el major_patch vigente no aparece en el campo `cycle` de cycle_rules.json."""
    global _ULTIMO_AVISO_CYCLE_RULES
    if not isinstance(estado_patch, dict):
        return True
    major_p = str(estado_patch.get("major_patch") or "").strip()
    if not major_p or major_p in ("?", "Desconocido", "unknown"):
        return True
    ruta = ruta_rules or config.ARCHIVO_CYCLE_RULES
    datos = _leer_json_seguro(ruta)
    if not isinstance(datos, dict):
        return True
    cycle_str = str(datos.get("cycle") or "").strip()
    if major_p not in cycle_str:
        if _ULTIMO_AVISO_CYCLE_RULES != (major_p, cycle_str):
            _ULTIMO_AVISO_CYCLE_RULES = (major_p, cycle_str)
            emit_log(
                f"   ⚠️ ADVERTENCIA cycle_rules.json: el ciclo mayor vigente ({major_p}) no figura en "
                f"\"cycle\": \"{cycle_str or '?'}\" de {ruta}. Actualiza cache/cycle_rules.json.",
                log_cb=log_cb,
                level="warning",
            )
        return False
    return True


def cargar_o_crear_cycle_rules(estado_patch=None, log_cb=None):
    """Carga las reglas globales vigentes desde cache/cycle_rules.json o las autogenera si no existe."""
    datos = _leer_json_seguro(config.ARCHIVO_CYCLE_RULES)
    reglas = None
    if isinstance(datos, dict) and isinstance(datos.get("active_cycle_rules"), list):
        reglas = [str(x).strip() for x in datos["active_cycle_rules"] if str(x).strip()]
    elif isinstance(datos, list):
        reglas = [str(x).strip() for x in datos if str(x).strip()]

    if reglas:
        if estado_patch is not None:
            verificar_vigencia_cycle_rules(estado_patch, log_cb=log_cb)
        return reglas

    payload_inicial = {
        "cycle": "7.41/7.42",
        "active_cycle_rules": list(config.CYCLE_RULES_DEFAULT),
    }
    _guardar_json_seguro(config.ARCHIVO_CYCLE_RULES, payload_inicial, log_cb=log_cb)
    if estado_patch is not None:
        verificar_vigencia_cycle_rules(estado_patch, log_cb=log_cb)
    return list(config.CYCLE_RULES_DEFAULT)


def _descargar_y_actualizar_patch_cache(
    cache_disco, patch_str, major_str, patch_type, ts_patch, ts_major,
    versiones_ciclo, cycle_existente, faltantes_ciclo, forzar_refresh, log_cb=None,
):
    headers_valve = {"User-Agent": "Mozilla/5.0"}
    emit_log(f"   🧩 Sincronizando datos oficiales de parche Valve ({patch_str})...", log_cb=log_cb)
    nuevo_cache = dict(cache_disco)
    if cache_disco.get("version") != patch_str or not isinstance(nuevo_cache.get("hero_ability_reference"), dict):
        nuevo_cache["hero_ability_reference"] = {}
    nuevo_cache.update({
        "version": patch_str, "major_version": major_str, "patch_type": patch_type,
        "patch_timestamp": ts_patch, "major_patch_timestamp": ts_major,
    })

    cycle_actualizado = {} if forzar_refresh else dict(cycle_existente)
    for ver_dl in faltantes_ciclo:
        try:
            r_ver = requests.get(config.VALVE_PATCHNOTES_URL.format(version=ver_dl), headers=headers_valve, timeout=12)
            if r_ver.status_code == 200 and isinstance(r_ver.json(), dict):
                d_ver = r_ver.json()
                cycle_actualizado[ver_dl] = {
                    "patch_number": d_ver.get("patch_number") or ver_dl,
                    "heroes": d_ver.get("heroes") or [],
                    "items": d_ver.get("items") or [],
                }
        except Exception as e:
            emit_log(f"   ⚠️ Fallo descargando patchnotes {ver_dl}: {e}", log_cb=log_cb, level="warning")

    nuevo_cache["patchnotes_cycle"] = {v: cycle_actualizado[v] for v in versiones_ciclo if v in cycle_actualizado}
    pn_cur_disk = cache_disco.get("patchnotes_current")
    pn_maj_disk = cache_disco.get("patchnotes_major")

    if patch_str in nuevo_cache["patchnotes_cycle"]:
        nuevo_cache["patchnotes_current"] = nuevo_cache["patchnotes_cycle"][patch_str]
    elif forzar_refresh or not isinstance(pn_cur_disk, dict) or "items" not in pn_cur_disk:
        try:
            r_cur = requests.get(config.VALVE_PATCHNOTES_URL.format(version=patch_str), headers=headers_valve, timeout=12)
            if r_cur.status_code == 200 and isinstance(r_cur.json(), dict):
                d_cur = r_cur.json()
                nuevo_cache["patchnotes_current"] = {
                    "patch_number": d_cur.get("patch_number") or patch_str,
                    "heroes": d_cur.get("heroes") or [],
                    "items": d_cur.get("items") or [],
                }
                nuevo_cache["patchnotes_cycle"][patch_str] = nuevo_cache["patchnotes_current"]
        except Exception as e:
            emit_log(f"   ⚠️ Fallo descargando patchnotes {patch_str}: {e}", log_cb=log_cb, level="warning")

    if patch_type == "major":
        nuevo_cache["patchnotes_major"] = nuevo_cache.get("patchnotes_current") or {}
    elif major_str in nuevo_cache["patchnotes_cycle"]:
        nuevo_cache["patchnotes_major"] = nuevo_cache["patchnotes_cycle"][major_str]
    elif cache_disco.get("major_version") != major_str or not isinstance(pn_maj_disk, dict) or "items" not in pn_maj_disk:
        try:
            r_maj = requests.get(config.VALVE_PATCHNOTES_URL.format(version=major_str), headers=headers_valve, timeout=12)
            if r_maj.status_code == 200 and isinstance(r_maj.json(), dict):
                d_maj = r_maj.json()
                nuevo_cache["patchnotes_major"] = {
                    "patch_number": d_maj.get("patch_number") or major_str,
                    "heroes": d_maj.get("heroes") or [],
                    "items": d_maj.get("items") or [],
                }
        except Exception as e:
            emit_log(f"   ⚠️ Fallo descargando patchnotes mayor {major_str}: {e}", log_cb=log_cb, level="warning")

    if forzar_refresh or not isinstance(nuevo_cache.get("heroes_by_id"), dict) or not nuevo_cache.get("heroes_by_id") or cache_disco.get("version") != patch_str:
        try:
            r_heroes = requests.get(config.VALVE_HEROLIST_URL, headers=headers_valve, timeout=12)
            if r_heroes.status_code == 200:
                lista_h = ((r_heroes.json().get("result") or {}).get("data") or {}).get("heroes") or []
                heroes_map = {
                    str(h["id"]): {"id": int(h["id"]), "name": h.get("name_english_loc") or h.get("name_loc") or "", "npc": h.get("name") or ""}
                    for h in lista_h if isinstance(h, dict) and h.get("id") is not None
                }
                if heroes_map:
                    nuevo_cache["heroes_by_id"] = heroes_map
        except Exception as e:
            emit_log(f"   ⚠️ Fallo descargando herolist de Valve: {e}", log_cb=log_cb, level="warning")

    if forzar_refresh or not isinstance(nuevo_cache.get("items_by_id"), dict) or not nuevo_cache.get("items_by_id") or cache_disco.get("version") != patch_str:
        try:
            r_items = requests.get(config.VALVE_ITEMLIST_URL, headers=headers_valve, timeout=12)
            if r_items.status_code == 200:
                lista_i = ((r_items.json().get("result") or {}).get("data") or {}).get("itemabilities") or []
                items_map = {}
                for it in lista_i:
                    if isinstance(it, dict) and it.get("id") is not None:
                        slug = str(it.get("name") or "")
                        items_map[str(it["id"])] = {
                            "id": int(it["id"]),
                            "name": it.get("name_english_loc") or it.get("name_loc") or slug,
                            "slug": slug,
                            "is_pregame": bool(it.get("is_pregame_suggested")),
                            "is_recipe": slug.startswith("item_recipe_"),
                            "neutral_tier": int(it.get("neutral_item_tier", -1) or -1),
                        }
                if items_map:
                    nuevo_cache["items_by_id"] = items_map
        except Exception as e:
            emit_log(f"   ⚠️ Fallo descargando itemlist de Valve: {e}", log_cb=log_cb, level="warning")

    nuevo_cache["cached_at_utc"] = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
    _guardar_json_seguro(config.ARCHIVO_PATCH_CACHE, nuevo_cache, log_cb=log_cb)
    return nuevo_cache


def sincronizar_parche_valve(game_versions_stratz=None, patch_cyberscore=None, forzar_refresh=False, log_cb=None):
    """
    Sincroniza el parche vigente usando Valve Official Datafeeds y cache/patch_cache.json.
    Solo re-descarga patchnotes/herolist/itemlist si cambia la versión detectada.
    """
    global _PATCH_CACHE_DATA, _ULTIMO_ESTADO_PARCHE

    cargar_o_crear_cycle_rules(log_cb=log_cb)
    cache_disco = _leer_json_seguro(config.ARCHIVO_PATCH_CACHE) or {}
    if not isinstance(cache_disco, dict):
        cache_disco = {}

    patches_valve = []
    try:
        resp = requests.get(config.VALVE_PATCHLIST_URL, headers={"User-Agent": "Mozilla/5.0"}, timeout=10)
        if resp.status_code == 200:
            data = resp.json()
            if isinstance(data, dict) and isinstance(data.get("patches"), list):
                patches_valve = data["patches"]
    except Exception as e:
        emit_log(
            f"   ⚠️ No se pudo consultar Valve patchnoteslist ({e}). Usando caché/respaldo...",
            log_cb=log_cb,
            level="warning",
        )

    validos = []
    for p in patches_valve:
        if not isinstance(p, dict):
            continue
        ver = str(p.get("patch_number") or p.get("patch_name") or "").strip()
        tupla = _tupla_version_parche(ver)
        if tupla:
            validos.append({"version": ver, "tupla": tupla, "timestamp": p.get("patch_timestamp")})

    if validos:
        actual_v = max(validos, key=lambda x: x["tupla"])
        patch_str, tupla_act = actual_v["version"], actual_v["tupla"]
        major_str = f"{tupla_act[0]}.{tupla_act[1]}"
        patch_type = "letter" if tupla_act[2] else "major"
        ts_patch = actual_v["timestamp"]

        mismo_ciclo = [x for x in validos if x["tupla"][0] == tupla_act[0] and x["tupla"][1] == tupla_act[1]]
        versiones_ciclo = list(dict.fromkeys(x["version"] for x in sorted(mismo_ciclo, key=lambda x: x["tupla"], reverse=True)))
        mayor_exacto = next((x for x in mismo_ciclo if x["tupla"][2] == ""), None) or min(mismo_ciclo, key=lambda x: x["tupla"])
        ts_major = mayor_exacto["timestamp"]

        pn_cur_disk = cache_disco.get("patchnotes_current")
        pn_maj_disk = cache_disco.get("patchnotes_major")
        cycle_disk_raw = cache_disco.get("patchnotes_cycle")
        cycle_existente = {}
        if isinstance(cycle_disk_raw, dict):
            for ver_k, pn_val in cycle_disk_raw.items():
                t_k = _tupla_version_parche(str(ver_k))
                if t_k and (t_k[0], t_k[1]) == (tupla_act[0], tupla_act[1]) and isinstance(pn_val, dict) and "items" in pn_val and "heroes" in pn_val:
                    cycle_existente[str(ver_k)] = pn_val

        for pn_d, ver_fb in ((pn_cur_disk, cache_disco.get("version")), (pn_maj_disk, cache_disco.get("major_version"))):
            if isinstance(pn_d, dict) and "items" in pn_d and "heroes" in pn_d:
                v_d = str(pn_d.get("patch_number") or ver_fb or "").strip()
                t_d = _tupla_version_parche(v_d)
                if t_d and (t_d[0], t_d[1]) == (tupla_act[0], tupla_act[1]) and v_d not in cycle_existente:
                    cycle_existente[v_d] = pn_d

        faltantes_ciclo = [v for v in versiones_ciclo if forzar_refresh or v not in cycle_existente]
        necesita_descarga = (
            forzar_refresh
            or cache_disco.get("version") != patch_str
            or not isinstance(pn_cur_disk, dict) or "items" not in pn_cur_disk
            or not isinstance(cache_disco.get("heroes_by_id"), dict)
            or not isinstance(cache_disco.get("items_by_id"), dict)
            or not isinstance(cycle_disk_raw, dict)
            or bool(faltantes_ciclo)
            or (patch_type == "letter" and (cache_disco.get("major_version") != major_str or not isinstance(pn_maj_disk, dict) or "items" not in pn_maj_disk))
        )
        if necesita_descarga:
            cache_disco = _descargar_y_actualizar_patch_cache(
                cache_disco, patch_str, major_str, patch_type, ts_patch, ts_major,
                versiones_ciclo, cycle_existente, faltantes_ciclo, forzar_refresh, log_cb=log_cb,
            )

        _PATCH_CACHE_DATA = cache_disco
        estado = _construir_estado_patch_desde_timestamps(
            patch=patch_str, major_patch=major_str, patch_type=patch_type,
            ts_patch=ts_patch, ts_major=ts_major, fuente="Valve Datafeed", modo_fallback=False,
        )
        _ULTIMO_ESTADO_PARCHE = estado
        verificar_vigencia_cycle_rules(estado, log_cb=log_cb)
        return estado

    if cache_disco.get("version") and _tupla_version_parche(str(cache_disco.get("version"))):
        _PATCH_CACHE_DATA = cache_disco
        v_disk = str(cache_disco["version"])
        t_disk = _tupla_version_parche(v_disk)
        estado = _construir_estado_patch_desde_timestamps(
            patch=v_disk,
            major_patch=str(cache_disco.get("major_version") or f"{t_disk[0]}.{t_disk[1]}"),
            patch_type=str(cache_disco.get("patch_type") or ("letter" if t_disk[2] else "major")),
            ts_patch=cache_disco.get("patch_timestamp"),
            ts_major=cache_disco.get("major_patch_timestamp"),
            fuente="Valve Caché Disco",
            modo_fallback=True,
        )
        _ULTIMO_ESTADO_PARCHE = estado
        verificar_vigencia_cycle_rules(estado, log_cb=log_cb)
        return estado

    _PATCH_CACHE_DATA = cache_disco
    estado = _resolver_fallback_parche_desde_apis(game_versions_stratz, patch_cyberscore)
    _ULTIMO_ESTADO_PARCHE = estado
    verificar_vigencia_cycle_rules(estado, log_cb=log_cb)
    return estado


from core.patch_grounding import (  # noqa: E402,F401
    _RE_CAMBIO_ESTRUCTURAL,
    _buscar_entrada_heroe_patchnotes,
    _decodificar_habilidad_herodata,
    _es_heroe_reciente_mecanicas,
    _extraer_notas_heroe_desde_patchnotes,
    _extraer_notas_items_patchnotes,
    _formatear_notas_agrupadas,
    _heroe_tocado_mayor_en_parche_letra,
    _limpiar_nota_parche,
    _obtener_bloques_parche_ciclo,
    _recortar_texto_limpio,
    clasificar_heroe_en_parche_actual,
    construir_patch_grounding,
    obtener_hero_ability_reference,
)
