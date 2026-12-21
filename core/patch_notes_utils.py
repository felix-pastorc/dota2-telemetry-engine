import html
import re

from core.stats import normalizar_texto

_RE_CAMBIO_ESTRUCTURAL = re.compile(
    r"\b(?:rework(?:ed)?|replaced|new\s+ability|removed|damage\s+type\s+changed|disabled\s+by\s+break|upgraded\s+with\s+aghanim(?:'s)?)\b",
    re.IGNORECASE,
)


_RE_MECANICA_CLAVE = re.compile(
    r"\b(?:damage|stun|slow|silence|dispel|bkb|debuff immunity|spell immunity|break|cooldown|"
    r"mana|armor|radius|range|duration|lifesteal|illusion|creep|roshan|tower|gold|xp|rework|"
    r"replaced|removed|new ability|aghanim|shard|scepter|talent|pierce|invisible|vision|attack|"
    r"cast|channel|disarm|root|hex|mute|taunt|fear|ethereal|invulnerable|phased|barrier|shield|"
    r"heal|regen|movement speed|attack speed|health|strength|agility|intelligence|cleave|crit|"
    r"bash|evasion|status resistance|magic resistance|leashed|banish|cyclone|forced movement|"
    r"backpack|charge|stack|proc|trigger)\b",
    re.IGNORECASE,
)

_RE_FLAVOR_O_COSMETICO = re.compile(
    r"\b(?:tooltip|overhead effect|on-screen effect|ability icon|visual effect|particle|"
    r"animation|audio|sound effect|for clarity|cosmetic|portrait|model|flavor)\b",
    re.IGNORECASE,
)


def _limpiar_flavor_text_nota(texto):
    """Elimina chistes o paréntesis redundantes sin cifras preservando cambios numéricos/mecánicos."""
    if not texto or not isinstance(texto, str):
        return ""
    t = re.sub(r"\s*\(\s*due to\.\.\.[^)]*\)", "", texto, flags=re.IGNORECASE)
    t = re.sub(r"\s*\(\s*due to [^)\d]*cost (?:decrease|increase)[^)\d]*\)", "", t, flags=re.IGNORECASE)
    t = re.sub(r"\s+([.,;:!?])", r"\1", t)
    return re.sub(r"\s+", " ", t).strip()


def _es_nota_flavor_o_cosmetica(texto):
    """Detecta notas puramente cosméticas/UI o humorísticas sin dígitos ni palabras clave mecánicas."""
    if not texto or not isinstance(texto, str):
        return True
    if re.search(r"\d", texto):
        return False
    if _RE_MECANICA_CLAVE.search(texto):
        return False
    if _RE_FLAVOR_O_COSMETICO.search(texto):
        return True
    return ("..." in texto) or ("!" in texto)


def _limpiar_nota_parche(texto):
    if not texto or not isinstance(texto, str):
        return ""
    t = re.sub(r"<br\s*/?>", " ", texto, flags=re.IGNORECASE)
    t = re.sub(r"<[^>]+>", " ", t)
    t = html.unescape(t)
    return _limpiar_flavor_text_nota(re.sub(r"\s+", " ", t).strip())


def _extraer_notas_heroe_desde_patchnotes(hero_entry, abilities_by_id=None):
    """Extrae notas limpias de un bloque de héroe de Valve patchnotes y detecta si hubo rework/cambio mayor."""
    if not isinstance(hero_entry, dict):
        return [], False

    notas = []
    es_cambio_estructural = False
    ab_map = abilities_by_id if isinstance(abilities_by_id, dict) else {}

    def _agregar_lista_notas(lista_items, prefijo="", revisar_estructural=True):
        nonlocal es_cambio_estructural
        if not isinstance(lista_items, list):
            return
        for item in lista_items:
            if not isinstance(item, dict):
                continue
            indent = item.get("indent_level")
            if isinstance(indent, int) and indent > 1:
                continue
            limpio = _limpiar_nota_parche(item.get("note"))
            if not limpio or _es_nota_flavor_o_cosmetica(limpio):
                continue
            if revisar_estructural and _RE_CAMBIO_ESTRUCTURAL.search(limpio):
                es_cambio_estructural = True
            if prefijo and not limpio.lower().startswith(prefijo.lower()):
                notas.append(f"{prefijo}: {limpio}")
            else:
                notas.append(limpio)

    _agregar_lista_notas(hero_entry.get("hero_notes"))

    for ab in (hero_entry.get("abilities") or []):
        if not isinstance(ab, dict):
            continue
        ab_id = ab.get("ability_id")
        ab_nombre = ""
        if ab_id is not None:
            try:
                ab_nombre = ab_map.get(int(ab_id)) or ab_map.get(str(ab_id)) or ""
            except Exception:
                ab_nombre = ""
        _agregar_lista_notas(ab.get("ability_notes"), prefijo=ab_nombre)

    for sub in (hero_entry.get("subsections") or []):
        if isinstance(sub, dict):
            sub_titulo = _limpiar_nota_parche(sub.get("title") or "")
            _agregar_lista_notas(sub.get("general_notes") or sub.get("notes"), prefijo=sub_titulo)

    _agregar_lista_notas(hero_entry.get("talent_notes"), revisar_estructural=False)
    return notas, es_cambio_estructural


def _buscar_entrada_heroe_patchnotes(hero_id, patchnotes_data):
    if not hero_id or not isinstance(patchnotes_data, dict):
        return None
    try:
        hid_int = int(hero_id)
    except Exception:
        return None
    for h_entry in (patchnotes_data.get("heroes") or []):
        if isinstance(h_entry, dict) and h_entry.get("hero_id") == hid_int:
            return h_entry
    return None


def _recortar_texto_limpio(texto, limite, min_pc=None):
    """Recorta texto sin partir palabras ni dejar separadores colgantes."""
    if not texto or len(texto) <= limite:
        return texto
    corte = texto[:limite - 3]
    umbral_pc = (limite // 2) if min_pc is None else min_pc
    pos_pc = corte.rfind(";")
    if pos_pc >= umbral_pc:
        corte = corte[:pos_pc]
    else:
        pos_sp = corte.rfind(" ")
        if pos_sp > 0:
            corte = corte[:pos_sp]
    return corte.rstrip(" ,;.|") + "..."


def _extraer_notas_items_patchnotes(patchnotes_data, items_by_id):
    """Mapea los cambios de ítems de Valve patchnotes ignorando encabezados generales (ability_id == -1)."""
    if not isinstance(patchnotes_data, dict) or not isinstance(items_by_id, dict):
        return {}

    salida = {}
    for entry in (patchnotes_data.get("items") or []):
        if not isinstance(entry, dict) or entry.get("is_general_note"):
            continue
        aid = entry.get("ability_id")
        if aid is None:
            continue
        try:
            aid_int = int(aid)
        except Exception:
            continue
        if aid_int == -1:
            continue

        meta_it = items_by_id.get(str(aid_int))
        if not isinstance(meta_it, dict):
            continue
        nombre_it = str(meta_it.get("name") or "").strip()
        if not nombre_it:
            continue

        notas = []
        for n_obj in (entry.get("ability_notes") or []):
            if not isinstance(n_obj, dict):
                continue
            limpio = _limpiar_nota_parche(n_obj.get("note"))
            if limpio and not _es_nota_flavor_o_cosmetica(limpio):
                notas.append(limpio)
        if notas:
            clave_norm = normalizar_texto(nombre_it)
            if clave_norm not in salida:
                salida[clave_norm] = {"name": nombre_it, "notes": []}
            salida[clave_norm]["notes"].extend(notas)
    return salida


def _formatear_notas_agrupadas(notas):
    """Agrupa notas consecutivas con el mismo prefijo de habilidad ('Habilidad: [n1; n2]')."""
    if not notas:
        return ""

    def _separar_prefijo(nota):
        if not isinstance(nota, str) or ": " not in nota:
            return None, str(nota or "").strip()
        pref, cuerpo = nota.split(": ", 1)
        pref = pref.strip()
        cuerpo = cuerpo.strip()
        if (
            not pref
            or not cuerpo
            or len(pref) > 45
            or ". " in pref
            or ", " in pref
            or "; " in pref
        ):
            return None, nota.strip()
        return pref, cuerpo

    grupos = []
    pref_actual = None
    cuerpos_actuales = []

    def _volcar_grupo():
        nonlocal pref_actual, cuerpos_actuales
        if not cuerpos_actuales:
            return
        if pref_actual is None:
            grupos.extend(cuerpos_actuales)
        elif len(cuerpos_actuales) == 1:
            grupos.append(f"{pref_actual}: {cuerpos_actuales[0]}")
        else:
            grupos.append(f"{pref_actual}: [{'; '.join(cuerpos_actuales)}]")
        pref_actual = None
        cuerpos_actuales = []

    for nota in notas:
        pref, cuerpo = _separar_prefijo(nota)
        if not cuerpo:
            continue
        if pref is not None and pref == pref_actual:
            cuerpos_actuales.append(cuerpo)
        else:
            _volcar_grupo()
            pref_actual = pref
            cuerpos_actuales = [cuerpo]
    _volcar_grupo()

    return "; ".join(grupos)


def _decodificar_habilidad_herodata(ab_dict):
    """Convierte un nodo de habilidad de Valve herodata a un resumen mecánico compacto."""
    if not isinstance(ab_dict, dict):
        return None
    nombre_ab = str(ab_dict.get("name_loc") or "").strip()
    desc_raw = str(ab_dict.get("desc_loc") or "").strip()
    if not nombre_ab or not desc_raw:
        return None

    def _fmt_vals(vals):
        if not isinstance(vals, list) or not vals:
            return ""
        partes = []
        for v in vals:
            try:
                f = float(v)
                partes.append(str(int(f)) if f.is_integer() else str(round(f, 2)))
            except Exception:
                partes.append(str(v))
        if len(set(partes)) == 1:
            return partes[0]
        return "/".join(partes)

    sv_map = {}
    for sv in (ab_dict.get("special_values") or []):
        if not isinstance(sv, dict):
            continue
        k_sv = str(sv.get("name") or "").strip().lower()
        if not k_sv:
            continue
        vals = sv.get("values_float") or sv.get("values_int") or []
        txt_val = _fmt_vals(vals)
        if txt_val:
            sv_map[k_sv] = txt_val

    for k_fb, campo_fb in (
        ("abilitychanneltime", "channel_times"),
        ("abilitycastpoint", "cast_points"),
        ("abilityduration", "durations"),
        ("abilitycooldown", "cooldowns"),
        ("abilitycastrange", "cast_ranges"),
    ):
        if k_fb not in sv_map:
            txt_fb = _fmt_vals(ab_dict.get(campo_fb))
            if txt_fb:
                sv_map[k_fb] = txt_fb

    desc_interp = re.sub(
        r"%([a-zA-Z0-9_]+)%",
        lambda m: sv_map.get(m.group(1).lower(), ""),
        desc_raw,
    ).replace("%%", "%")
    desc_limpia = _limpiar_nota_parche(desc_interp)
    if len(desc_limpia) <= 360:
        desc_corta = desc_limpia
    else:
        ventana = desc_limpia[:360]
        corte_frase = max(ventana.rfind(". "), ventana.rfind("! "), ventana.rfind("? "))
        if corte_frase >= 180:
            desc_corta = ventana[:corte_frase + 1].strip()
        elif ventana.endswith((".", "!", "?")):
            desc_corta = ventana.strip()
        else:
            desc_corta = _recortar_texto_limpio(desc_limpia, 360, min_pc=180)

    dmg_map = {0: "None", 1: "Physical", 2: "Magical", 4: "Pure"}
    try:
        dmg_val = int(ab_dict.get("damage") or 0)
    except Exception:
        dmg_val = 0
    dmg_str = dmg_map.get(dmg_val, "Mixed")

    imm_map = {1: "Allies", 3: "Yes", 4: "No", 5: "No"}
    try:
        imm_val = int(ab_dict.get("immunity") or 0)
    except Exception:
        imm_val = 0
    bkb_str = imm_map.get(imm_val, "N/A")

    try:
        beh_low = int(ab_dict.get("behavior") or 0) & 0xFFFF
    except Exception:
        beh_low = 0
    etiquetas_beh = []
    for bit, lbl in (
        (2, "Passive"), (4, "No Target"), (8, "Unit Target"), (16, "Point Target"),
        (32, "AoE"), (128, "Channeled"), (512, "Toggle"), (4096, "Autocast"),
    ):
        if beh_low & bit:
            etiquetas_beh.append(lbl)
    if ab_dict.get("ability_is_innate"):
        etiquetas_beh.append("Innate")
    if int(ab_dict.get("type") or 0) == 1:
        etiquetas_beh.append("Ultimate")
    if ab_dict.get("ability_is_granted_by_scepter"):
        etiquetas_beh.append("Scepter")
    if ab_dict.get("ability_is_granted_by_shard"):
        etiquetas_beh.append("Shard")
    behavior_str = " / ".join(etiquetas_beh) if etiquetas_beh else "Active"

    return {
        "ability": nombre_ab,
        "behavior": behavior_str,
        "damage_type": dmg_str,
        "pierces_bkb": bkb_str,
        "summary": desc_corta,
    }


def _apretar_resumen_mecanica(texto):
    t = re.sub(r"\s+", " ", str(texto or "").strip())
    for pat, rep in (
        (r"\bbecoming invulnerable\b", "invulnerable"),
        (r"\breceiving a basic dispel\b", "basic dispel"),
        (r"\bapplying a basic dispel\b", "basic dispel"),
        (r"\bmovement speed\b", "MS"),
        (r"\bdamage over time\b", "DoT"),
        (r"\bmaximum health\b", "max HP"),
        (r"\bmax health\b", "max HP"),
        (r"\bmagical damage\b", "mag dmg"),
        (r"\bphysical damage\b", "phys dmg"),
        (r"\bfixed damage\b", "fixed dmg"),
    ):
        t = re.sub(pat, rep, t, flags=re.IGNORECASE)
    return re.sub(r"\s+", " ", t).strip()


def compactar_mecanicas_heroe(mecanicas, max_summary=110):
    """Convierte la lista de diccionarios de habilidades en líneas compactas de 1 línea por habilidad."""
    if not isinstance(mecanicas, list) or not mecanicas:
        return []
    lineas = []
    for item in mecanicas:
        if isinstance(item, str):
            s = item.strip()
            if s:
                lineas.append(s)
            continue
        if not isinstance(item, dict):
            continue
        ability = str(item.get("ability") or "").strip()
        if not ability:
            continue
        behavior = str(item.get("behavior") or "Active").strip()
        dmg_type = str(item.get("damage_type") or "None").strip()
        bkb = str(item.get("pierces_bkb") or "N/A").strip()
        summary_raw = _apretar_resumen_mecanica(item.get("summary") or "")
        if len(summary_raw) <= max_summary:
            short_sum = summary_raw
        else:
            ventana = summary_raw[:max_summary]
            corte_frase = max(ventana.rfind(". "), ventana.rfind("! "), ventana.rfind("? "))
            if corte_frase >= 75:
                short_sum = ventana[:corte_frase + 1].strip()
            elif ventana.endswith((".", "!", "?")):
                short_sum = ventana.strip()
            else:
                short_sum = _recortar_texto_limpio(summary_raw, max_summary, min_pc=75)
        etiqueta = f"{ability} [{behavior} | {dmg_type} | BKB: {bkb}]"
        lineas.append(f"{etiqueta}: {short_sum}" if short_sum else etiqueta)
    return lineas
