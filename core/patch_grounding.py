import requests

import config
from core import patch_sync
from core.logger import emit_log
from core.patch_notes_utils import (  # noqa: F401
    _RE_CAMBIO_ESTRUCTURAL,
    _buscar_entrada_heroe_patchnotes,
    _decodificar_habilidad_herodata,
    _extraer_notas_heroe_desde_patchnotes,
    _extraer_notas_items_patchnotes,
    _formatear_notas_agrupadas,
    _limpiar_nota_parche,
    _recortar_texto_limpio,
    compactar_mecanicas_heroe,
)
from core.stats import _tupla_version_parche, normalizar_texto


def _heroe_tocado_mayor_en_parche_letra(hero_id, patch_cache=None):
    cache = patch_cache if isinstance(patch_cache, dict) else patch_sync._PATCH_CACHE_DATA
    entrada = _buscar_entrada_heroe_patchnotes(hero_id, cache.get("patchnotes_current"))
    if not entrada:
        return False
    notas, es_estructural = _extraer_notas_heroe_desde_patchnotes(entrada, patch_sync._ABILITIES_BY_ID)
    return bool(notas) and (len(notas) >= 6 or es_estructural)


def _obtener_bloques_parche_ciclo(estado_patch=None, patch_cache=None):
    """
    Retorna lista ordenada de más reciente a base `[(version, dict_patchnotes), ...]`
    con todas las versiones del ciclo mayor vigente (sin límite de edad de 30 días).
    """
    cache = patch_cache if isinstance(patch_cache, dict) else patch_sync._PATCH_CACHE_DATA
    if not isinstance(cache, dict):
        return []
    estado = estado_patch if isinstance(estado_patch, dict) else (patch_sync._ULTIMO_ESTADO_PARCHE or {})

    ref_ver = str(
        estado.get("major_patch")
        or estado.get("patch")
        or cache.get("major_version")
        or cache.get("version")
        or ""
    ).strip()
    tupla_ref = _tupla_version_parche(ref_ver)
    ciclo_xy = (tupla_ref[0], tupla_ref[1]) if tupla_ref else None

    cycle_dict = cache.get("patchnotes_cycle")
    if isinstance(cycle_dict, dict) and cycle_dict:
        bloques = []
        for ver_k, pn_data in cycle_dict.items():
            if not isinstance(pn_data, dict):
                continue
            ver_s = str(pn_data.get("patch_number") or ver_k or "").strip()
            t_v = _tupla_version_parche(ver_s) or _tupla_version_parche(str(ver_k))
            if not t_v:
                continue
            if ciclo_xy and (t_v[0], t_v[1]) != ciclo_xy:
                continue
            bloques.append((t_v, ver_s or str(ver_k), pn_data))
        if bloques:
            bloques.sort(key=lambda x: x[0], reverse=True)
            return [(ver_s, pn_data) for _, ver_s, pn_data in bloques]

    bloques_fb = []
    vistas_fb = set()
    pn_cur = cache.get("patchnotes_current")
    if isinstance(pn_cur, dict) and (pn_cur.get("heroes") or pn_cur.get("items")):
        ver_cur = str(estado.get("patch") or pn_cur.get("patch_number") or cache.get("version") or "actual").strip()
        bloques_fb.append((ver_cur, pn_cur))
        vistas_fb.add(ver_cur.lower())

    pn_maj = cache.get("patchnotes_major")
    if isinstance(pn_maj, dict) and (pn_maj.get("heroes") or pn_maj.get("items")):
        ver_maj = str(estado.get("major_patch") or pn_maj.get("patch_number") or cache.get("major_version") or "").strip()
        if ver_maj and ver_maj.lower() not in vistas_fb:
            bloques_fb.append((ver_maj, pn_maj))
            vistas_fb.add(ver_maj.lower())

    return bloques_fb


def clasificar_heroe_en_parche_actual(hero_id, estado_patch=None, patch_cache=None):
    """
    Clasifica un héroe en el ciclo mayor vigente (acumulando todas sus versiones, sin límite de 30d):
    untouched | minor_touch (1-3) | moderate_touch (4-5) | major_rework_or_shift (estructural o >=6 notas).
    """
    cache = patch_cache if isinstance(patch_cache, dict) else patch_sync._PATCH_CACHE_DATA
    estado = estado_patch if isinstance(estado_patch, dict) else (patch_sync._ULTIMO_ESTADO_PARCHE or {})
    bloques_ciclo = _obtener_bloques_parche_ciclo(estado, cache)

    total_notas = 0
    hubo_estructural = False
    for _, pn_data in bloques_ciclo:
        entrada = _buscar_entrada_heroe_patchnotes(hero_id, pn_data)
        notas_v, estr_v = _extraer_notas_heroe_desde_patchnotes(entrada, patch_sync._ABILITIES_BY_ID)
        total_notas += len(notas_v)
        if estr_v:
            hubo_estructural = True

    if total_notas == 0:
        return "untouched"
    if hubo_estructural or total_notas >= 6:
        return "major_rework_or_shift"
    if total_notas >= 4:
        return "moderate_touch"
    return "minor_touch"


def _es_heroe_reciente_mecanicas(hero_id, nombre=""):
    """Indica si un héroe requiere referencia mecánica de habilidades (post-2024: Ringmaster, Kez, Largo o hero_id >= 145)."""
    if normalizar_texto(nombre) in config.NUEVOS_HEROES_NOMBRES:
        return True
    try:
        return hero_id is not None and int(hero_id) >= config.NUEVOS_HEROES_MIN_ID
    except (TypeError, ValueError):
        return False


def obtener_hero_ability_reference(hero_id, patch_cache=None, guardar_cache=True, log_cb=None):
    """Descarga y cachea bajo demanda en patch_cache.json el resumen mecánico de habilidades desde Valve herodata."""
    try:
        hid_int = int(hero_id)
    except (TypeError, ValueError):
        return None
    if hid_int <= 0:
        return None

    cache = patch_cache if isinstance(patch_cache, dict) else patch_sync._PATCH_CACHE_DATA
    ref_map = cache.get("hero_ability_reference")
    if isinstance(ref_map, dict):
        existente = ref_map.get(str(hid_int))
        if isinstance(existente, list) and existente:
            return existente

    try:
        resp = requests.get(
            config.VALVE_HERODATA_URL.format(hero_id=hid_int),
            headers={"User-Agent": "Mozilla/5.0"},
            timeout=10,
        )
        if resp.status_code != 200:
            emit_log(
                f"   ⚠️ No se pudo consultar herodata Valve para hero_id={hid_int} (HTTP {resp.status_code}).",
                log_cb=log_cb,
                level="warning",
            )
            return None
        data = resp.json()
        heroes_lista = (((data.get("result") or {}).get("data") or {}).get("heroes") or []) if isinstance(data, dict) else []
        if not heroes_lista or not isinstance(heroes_lista[0], dict):
            return None

        resumen = []
        for ab in (heroes_lista[0].get("abilities") or []):
            dec = _decodificar_habilidad_herodata(ab)
            if dec:
                resumen.append(dec)
        if not resumen:
            return None

        cache.setdefault("hero_ability_reference", {})[str(hid_int)] = resumen
        if guardar_cache and cache is patch_sync._PATCH_CACHE_DATA:
            patch_sync._guardar_json_seguro(config.ARCHIVO_PATCH_CACHE, cache, log_cb=log_cb)
        return resumen
    except Exception as e:
        emit_log(
            f"   ⚠️ Fallo obteniendo herodata Valve para hero_id={hid_int}: {e}",
            log_cb=log_cb,
            level="warning",
        )
        return None


def construir_patch_grounding(heroes_draft, estado_patch, patch_cache=None, live_key_items=None, mode=None, log_cb=None):
    """Construye el bloque compacto patch_grounding acumulando todas las versiones del ciclo mayor vigente."""
    cache = patch_cache if isinstance(patch_cache, dict) else patch_sync._PATCH_CACHE_DATA
    reglas = patch_sync.cargar_o_crear_cycle_rules(estado_patch, log_cb=log_cb)
    bloques_ciclo = _obtener_bloques_parche_ciclo(estado_patch, cache)
    prefijar_version = len(bloques_ciclo) > 1

    cambios_por_heroe = {}
    new_hero_mechanics = {}
    vistos = set()

    for h in (heroes_draft or []):
        if not isinstance(h, dict):
            continue
        hid = h.get("hero_id")
        nombre = (h.get("heroe") or "").strip()
        if not nombre or nombre in vistos:
            continue
        vistos.add(nombre)

        fragmentos = []
        for ver_p, pn_data in bloques_ciclo:
            entrada_v = _buscar_entrada_heroe_patchnotes(hid, pn_data)
            notas_v, _ = _extraer_notas_heroe_desde_patchnotes(entrada_v, patch_sync._ABILITIES_BY_ID)
            if notas_v:
                texto_v = _formatear_notas_agrupadas(notas_v)
                fragmentos.append(f"[{ver_p}] {texto_v}" if prefijar_version else texto_v)

        if fragmentos:
            cambios_por_heroe[nombre] = _recortar_texto_limpio(" | ".join(fragmentos), 1800, min_pc=900)

        if _es_heroe_reciente_mecanicas(hid, nombre) and hid:
            mecanicas = patch_sync.obtener_hero_ability_reference(
                hid,
                patch_cache=cache,
                guardar_cache=(patch_cache is None),
            )
            if mecanicas:
                mecanicas_compactas = compactar_mecanicas_heroe(mecanicas)
                if mecanicas_compactas:
                    new_hero_mechanics[nombre] = mecanicas_compactas

    items_by_id = cache.get("items_by_id") if isinstance(cache.get("items_by_id"), dict) else {}
    core_items_norm = {normalizar_texto(x) for x in config.CORE_TEAMFIGHT_ITEMS}
    excluidos_norm = {normalizar_texto(x) for x in config.PATCH_GROUNDING_ITEMS_EXCLUIDOS}
    items_maps_ciclo = [
        (ver_p, _extraer_notas_items_patchnotes(pn_data, items_by_id))
        for ver_p, pn_data in bloques_ciclo
    ]

    def _item_tiene_cambios(clave_n):
        return any(bool((imap.get(clave_n) or {}).get("notes")) for _, imap in items_maps_ciclo)

    live_items_norm = set()
    for it_live in (live_key_items or []):
        raw_live = str(it_live or "").strip()
        if not raw_live or "recipe" in raw_live.lower():
            continue
        norm_live = normalizar_texto(raw_live)
        if not norm_live:
            continue
        if (norm_live in core_items_norm) or (norm_live not in excluidos_norm):
            live_items_norm.add(norm_live)

    tactical_priority_norm = [
        normalizar_texto(x)
        for x in getattr(config, "HIGH_IMPACT_TACTICAL_ITEMS", sorted(config.CORE_TEAMFIGHT_ITEMS))
    ]
    objetivo_items_norm = {k for k in live_items_norm if _item_tiene_cambios(k)}
    limite_extra = 6 if mode in ("live", "ended") else 8
    extras_agregados = 0
    for tac_norm in tactical_priority_norm:
        if extras_agregados >= limite_extra:
            break
        if tac_norm in objetivo_items_norm:
            continue
        if _item_tiene_cambios(tac_norm):
            objetivo_items_norm.add(tac_norm)
            extras_agregados += 1

    cambios_por_item = {}
    for clave_norm in sorted(objetivo_items_norm):
        nombre_it = None
        frags_it = []
        for ver_p, items_map_v in items_maps_ciclo:
            bloque_v = items_map_v.get(clave_norm)
            if not bloque_v or not bloque_v.get("notes"):
                continue
            if not nombre_it:
                nombre_it = bloque_v["name"]
            t_v = "; ".join(bloque_v["notes"])
            frags_it.append(f"[{ver_p}] {t_v}" if prefijar_version else t_v)
        if nombre_it and frags_it:
            cambios_por_item[nombre_it] = _recortar_texto_limpio(" | ".join(frags_it), 600, min_pc=300)

    return {
        "active_cycle_rules": reglas,
        "drafted_hero_changes_current_cycle": cambios_por_heroe,
        "key_item_changes_current_cycle": cambios_por_item,
        "new_hero_mechanics": new_hero_mechanics,
    }
