(() => {
  "use strict";

  const $ = (id) => document.getElementById(id);
  const esc = (v) => String(v ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");

  let econChartInstance = null;
  let econChartResizeObserver = null;
  let counterDetailIndex = new Map();

  function normHero(s) {
    return String(s || "").toLowerCase().replace(/[^a-z0-9]/g, "");
  }

  function parseGameTimeSec(raw) {
    if (raw == null) return null;
    if (typeof raw === "number" && Number.isFinite(raw)) return Math.round(raw);
    const s = String(raw).trim();
    if (!s) return null;
    const mMin = s.match(/^(\d+)\s*m$/i);
    if (mMin) return parseInt(mMin[1], 10) * 60;
    const mClock = s.match(/^(-?)(\d+):(\d{2})/);
    if (mClock) {
      const sec = parseInt(mClock[2], 10) * 60 + parseInt(mClock[3], 10);
      return mClock[1] === "-" ? -sec : sec;
    }
    return null;
  }

  function fmtSecToClock(sec) {
    const neg = sec < 0;
    const abs = Math.abs(Math.round(sec));
    const m = Math.floor(abs / 60);
    const s = abs % 60;
    return `${neg ? "-" : ""}${m}:${String(s).padStart(2, "0")}`;
  }

  function classifyHeroMeta(item, patchName) {
    const h = item?.hero_pro_30d_rolling;
    if (!h || typeof h !== "object") {
      return {
        tier: "nodata",
        label: "Sin datos",
        badgeCls: "meta-tier-nodata",
        fillCls: "",
        ebWr: null,
        wilson: null,
        reliability: "NO_FIABLE",
        tooltip: "Sin datos de meta pro 30d para este héroe.",
      };
    }

    const picks = Number(h.picks ?? 0);
    const bans = Number(h.bans ?? 0);
    const rankPicks = h.ranking_picks != null ? Number(h.ranking_picks) : 999;
    const rankDisp = h.ranking_disputa != null ? Number(h.ranking_disputa) : 999;
    const ebWr = (h.eb_wr != null && Number.isFinite(Number(h.eb_wr))) ? Number(h.eb_wr) : null;
    const rawRel = String(h.reliability || "").toUpperCase();
    const reliability = rawRel || (picks < 8 ? "NO_FIABLE" : (picks < 20 ? "BAJA" : (picks < 50 ? "MODERADA" : "SOLIDA")));

    const rawW = Array.isArray(h.wilson_95) ? h.wilson_95 : (Array.isArray(h.wilson_ci_95) ? h.wilson_ci_95 : null);
    const wilson = (
      rawW && rawW.length === 2
      && Number.isFinite(Number(rawW[0])) && Number.isFinite(Number(rawW[1]))
      && Number(rawW[1]) > Number(rawW[0])
    )
      ? [Number(rawW[0]), Number(rawW[1])]
      : null;

    const patchTxt = patchName ? ` · Parche ${patchName}` : "";
    const wTxt = wilson ? ` · Wilson 95%: ${wilson[0].toFixed(1)}–${wilson[1].toFixed(1)}%` : "";
    const dispTxt = rankDisp < 999 ? ` · Disputa #${rankDisp}` : "";
    const picksTxt = `${picks}P / ${bans}B`;

    if (reliability === "NO_FIABLE" || ebWr == null) {
      return {
        tier: "nodata",
        label: "Sin datos",
        badgeCls: "meta-tier-nodata",
        fillCls: "",
        ebWr,
        wilson,
        reliability,
        tooltip: `Muestra insuficiente (${picksTxt} pro 30d, fiabilidad ${reliability}${patchTxt}). No es un veredicto confiable.`,
      };
    }

    let tier = "neutral";
    let label = "NEUTRO";
    let badgeCls = "meta-tier-neutral";
    let fillCls = "meta-fill-neutral";
    let noteTxt = "";
    if (ebWr >= 53 || (ebWr >= 51.5 && rankDisp <= 25)) {
      tier = "meta";
      label = "META";
      badgeCls = "meta-tier-meta";
      fillCls = "meta-fill-meta";
    } else if (ebWr >= 50) {
      tier = "solid";
      label = "SÓLIDO";
      badgeCls = "meta-tier-solid";
      fillCls = "meta-fill-solid";
    } else if (ebWr >= 47) {
      tier = "neutral";
      label = "NEUTRO";
      badgeCls = "meta-tier-neutral";
      fillCls = "meta-fill-neutral";
    } else {
      tier = "weak";
      label = "FLOJO";
      badgeCls = "meta-tier-weak";
      fillCls = "meta-fill-weak";
      if (rankDisp <= 30) {
        noteTxt = " · Muy disputado pero con WR bajo";
      }
    }

    return {
      tier,
      label,
      badgeCls,
      fillCls,
      ebWr,
      wilson,
      reliability,
      rankPicks,
      rankDisp,
      tooltip: `${label} · EB WR ${ebWr.toFixed(2)}%${wTxt} · ${picksTxt} pro 30d${dispTxt} · Fiabilidad ${reliability}${patchTxt}${noteTxt}`,
    };
  }

  function renderMetaCell(metaInfo) {
    if (metaInfo.tier === "nodata" || metaInfo.ebWr == null) {
      return `
        <div class="meta-cell" title="${esc(metaInfo.tooltip)}">
          <span class="meta-badge meta-tier-nodata">Sin datos</span>
        </div>`;
    }

    // Center bar at 50% with visual domain [35%, 65%]
    const clampPct = (v) => Math.max(0, Math.min(100, ((v - 35) / 30) * 100));
    const wrPos = clampPct(metaInfo.ebWr);
    const left = Math.min(50, wrPos);
    const width = Math.max(2, Math.abs(wrPos - 50));

    let ciHtml = "";
    if (metaInfo.wilson) {
      const cL = clampPct(metaInfo.wilson[0]);
      const cR = clampPct(metaInfo.wilson[1]);
      ciHtml = `<span class="meta-ci" style="left:${cL.toFixed(1)}%;width:${Math.max(1, cR - cL).toFixed(1)}%"></span>`;
    }

    return `
      <div class="meta-cell" title="${esc(metaInfo.tooltip)}">
        <div class="meta-top">
          <span class="meta-badge ${metaInfo.badgeCls}">${esc(metaInfo.label)}</span>
          <span class="meta-wr">${metaInfo.ebWr.toFixed(1)}%</span>
        </div>
        <div class="meta-track">
          ${ciHtml}
          <span class="meta-fill ${metaInfo.fillCls}" style="left:${left.toFixed(1)}%;width:${width.toFixed(1)}%"></span>
          <span class="meta-mid"></span>
        </div>
      </div>`;
  }

  function buildHeroCountersIndex(payload) {
    const idx = new Map();
    const dm = payload?.draft_meta?.draft_matchups_stratz;
    const hasStratz = Boolean(dm && (Array.isArray(dm.counters_vs) || Array.isArray(dm.all_counters_vs) || Array.isArray(dm.notable_counters_vs)));
    const caveat = dm?.caveat || "";
    const rawCounters = hasStratz
      ? (Array.isArray(dm.counters_vs) ? dm.counters_vs : (Array.isArray(dm.all_counters_vs) ? dm.all_counters_vs : dm.notable_counters_vs))
      : [];
    const rawSyns = Array.isArray(dm?.notable_synergies_with) ? dm.notable_synergies_with : [];

    for (const sideKey of ["radiant", "dire"]) {
      const team = getTeamObj(payload, sideKey);
      const lineup = Array.isArray(team?.lineup) ? team.lineup : [];
      for (const item of lineup) {
        const heroNom = item?.hero || "";
        const hNorm = normHero(heroNom);
        if (!hNorm) continue;
        const key = `${sideKey}|${hNorm}`;

        const counteredBy = [];
        const countersTo = [];
        const seenBy = new Set();

        for (const c of rawCounters) {
          const cSide = String(c?.counter_side || "").toLowerCase();
          const tSide = String(c?.target_side || "").toLowerCase();
          const cHero = c?.counter_hero || "";
          const tHero = c?.target_hero || "";
          if (tSide === sideKey && normHero(tHero) === hNorm) {
            const cn = normHero(cHero);
            if (!seenBy.has(cn)) {
              seenBy.add(cn);
              counteredBy.push({
                hero: cHero,
                synergy: Number(c.synergy),
                winrate: c.winrate != null ? Number(c.winrate) : null,
                matches: c.matches != null ? Number(c.matches) : null,
                source: "Stratz",
              });
            }
          }
          if (cSide === sideKey && normHero(cHero) === hNorm) {
            countersTo.push({
              hero: tHero,
              synergy: Number(c.synergy),
              winrate: c.winrate != null ? Number(c.winrate) : null,
              matches: c.matches != null ? Number(c.matches) : null,
              source: "Stratz",
            });
          }
        }

        const keyDeltas = Array.isArray(item?.key_deltas) ? item.key_deltas : [];
        let hasKeyDelta = false;
        for (const d of keyDeltas) {
          if (String(d?.type || "").toLowerCase() === "vs") {
            hasKeyDelta = true;
            const val = Number(d.delta_pp);
            const target = String(d.target || "");
            const tn = normHero(target);
            if (Number.isFinite(val) && val < 0 && tn && !seenBy.has(tn)) {
              seenBy.add(tn);
              counteredBy.push({
                hero: target,
                synergy: Math.abs(val),
                winrate: null,
                matches: d.matches != null ? Number(d.matches) : null,
                source: "OpenDota pro",
              });
            }
          }
        }

        const synergies = rawSyns.filter((syn) => {
          const sSide = String(syn?.side || "").toLowerCase();
          if (sSide !== sideKey || !Array.isArray(syn.heroes)) return false;
          return syn.heroes.some((h) => normHero(h) === hNorm);
        });

        idx.set(key, {
          key,
          hero: heroNom,
          side: sideKey === "radiant" ? "Radiant" : "Dire",
          hasData: hasStratz || hasKeyDelta,
          counteredBy,
          countersTo,
          synergies,
          caveat,
        });
      }
    }

    counterDetailIndex = idx;
    return idx;
  }

  function getCounterDetail(key) {
    return counterDetailIndex.get(key) || null;
  }

  function renderCounterCell(entry) {
    if (!entry || !entry.hasData) {
      return `<span class="counter-nodata" title="Sin datos de matchups Stratz para esta partida">—</span>`;
    }
    const n = entry.counteredBy.length;
    const cls = n === 0 ? "is-zero" : (n === 1 ? "is-one" : "is-multi");
    const pipLitCls = n === 1 ? "is-lit-amber" : "is-lit-dire";
    const litCount = Math.min(n, 5);
    const pips = Array.from({ length: 5 }, (_, i) =>
      `<span class="counter-pip${i < litCount ? ` ${pipLitCls}` : ""}"></span>`
    ).join("");
    const names = entry.counteredBy.map((c) => c.hero).join(", ");
    const tip = n === 0
      ? `Sin counters notables en Stratz para ${entry.hero} (clic para ver detalles)`
      : `${n} counter(s) contra ${entry.hero}: ${names} (clic para ver detalles)`;

    return `
      <button type="button" class="counter-btn ${cls}" data-counter-key="${esc(entry.key)}" title="${esc(tip)}" aria-label="${esc(tip)}">
        ${n === 0 ? `<i data-lucide="shield-check" class="ico ico-sm"></i>` : ""}
        <span>${n}</span>
        <span class="counter-pips" aria-hidden="true">${pips}</span>
      </button>`;
  }

  function refreshIcons(root) {
    if (window.lucide && typeof window.lucide.createIcons === "function") {
      try {
        window.lucide.createIcons(root ? { attrs: { class: "ico" }, nameAttr: "data-lucide", nodes: root.querySelectorAll("[data-lucide]") } : undefined);
      } catch {
        try { window.lucide.createIcons(); } catch { /* ignore */ }
      }
    }
  }

  function stripDisplayEmojis(text) {
    return String(text ?? "")
      .replace(/[\u{1F300}-\u{1FAFF}\u{2600}-\u{27BF}\u{FE0F}]/gu, "")
      .replace(/\s{2,}/g, " ")
      .trim();
  }

  function getTeamObj(payload, side) {
    const teams = Array.isArray(payload?.teams) ? payload.teams : [];
    return teams.find((t) => String(t?.side || "").toLowerCase() === side) || null;
  }

  function getTeamName(team, fallback) {
    return team?.team_name || team?.name || fallback;
  }

  function formatNumber(val, fallback = "—") {
    if (val == null || val === "" || Number.isNaN(Number(val))) return fallback;
    return Number(val).toLocaleString("en-US");
  }

  function formatSignedK(val) {
    const n = Number(val);
    if (!Number.isFinite(n)) return "—";
    const sign = n > 0 ? "+" : (n < 0 ? "-" : "");
    const abs = Math.abs(n);
    if (abs >= 1000) return `${sign}${(abs / 1000).toFixed(1)}k`;
    return `${sign}${Math.round(abs).toLocaleString("en-US")}`;
  }

  function formatRelativeAge(isoUtc) {
    if (!isoUtc) return null;
    const ms = Date.parse(isoUtc);
    if (!Number.isFinite(ms)) return null;
    const sec = Math.max(0, Math.floor((Date.now() - ms) / 1000));
    if (sec < 60) return { label: `Actualizado hace ${sec}s`, sec };
    const min = Math.floor(sec / 60);
    if (min < 60) return { label: `Actualizado hace ${min}m ${sec % 60}s`, sec };
    const hrs = Math.floor(min / 60);
    return { label: `Actualizado hace ${hrs}h ${min % 60}m`, sec };
  }

  function formatPatchStatus(rawStatus) {
    const s = String(rawStatus || "").trim().toLowerCase();
    if (!s) return null;
    if (s.includes("major") || s.includes("rework")) return { label: "Rework", cls: "patch-tag-rework", raw: rawStatus };
    if (s.includes("moderate")) return { label: "Cambio medio", cls: "patch-tag-mod", raw: rawStatus };
    if (s.includes("minor")) return { label: "Cambio menor", cls: "patch-tag-min", raw: rawStatus };
    if (s.includes("untouched") || s.includes("none")) return { label: "Sin cambios", cls: "", raw: rawStatus };
    return { label: s.replace(/_/g, " "), cls: "", raw: rawStatus };
  }

  function setBadge(id, text, cls) {
    const el = $(id);
    if (!el) return;
    el.textContent = stripDisplayEmojis(text);
    el.className = `badge ${cls}`;
  }

  function renderExtractBanner(kind, title, detail, opts = {}) {
    const banner = $("extract-banner");
    const spinner = $("extract-spinner");
    const titleEl = $("extract-banner-title");
    const detailEl = $("extract-banner-detail");
    const cancelBtn = $("btn-extract-cancel");
    const closeBtn = $("btn-banner-close");
    if (!banner || !spinner || !titleEl || !detailEl) return;

    if (!kind || kind === "none") {
      banner.className = "extract-banner hidden";
      spinner.classList.add("hidden");
      titleEl.textContent = "";
      detailEl.textContent = "";
      if (cancelBtn) cancelBtn.classList.add("hidden");
      if (closeBtn) closeBtn.classList.add("hidden");
      return;
    }

    const clsMap = {
      loading: "banner-loading",
      ok: "banner-ok",
      err: "banner-err",
      info: "banner-info",
    };
    banner.className = `extract-banner ${clsMap[kind] || "banner-info"}`;
    spinner.classList.toggle("hidden", kind !== "loading");
    titleEl.textContent = stripDisplayEmojis(title || "");
    const cleanDetail = stripDisplayEmojis(detail || "");
    detailEl.textContent = cleanDetail;
    detailEl.classList.toggle("hidden", !cleanDetail);

    const showCancel = Boolean(opts.showCancel ?? (kind === "loading"));
    if (cancelBtn) cancelBtn.classList.toggle("hidden", !showCancel);
    if (closeBtn) closeBtn.classList.toggle("hidden", kind === "loading");
  }

  function renderStatus(st, busyExtract) {
    const braveOk = Boolean(st?.brave?.conectado);
    const braveBusy = Boolean(st?.brave?.ocupado);
    setBadge(
      "badge-brave",
      braveBusy ? "Brave: Ocupado" : (braveOk ? "Brave: ON" : "Brave: OFF"),
      braveBusy ? "badge-warn" : (braveOk ? "badge-ok" : "badge-err")
    );

    const p = st?.parche || {};
    const regimeUpper = String(p.patch_regime || "").toUpperCase();
    const isVolatileRegime = regimeUpper.startsWith("EARLY") || regimeUpper.includes("TRANSITION");
    const patchTxt = p.patch ? `${p.patch} (${p.patch_age_days ?? "?"}d · ${p.patch_regime || "?"})` : "Parche: —";
    const patchCls = isVolatileRegime ? "badge-warn" : (p.patch ? "badge-ok" : "badge-muted");
    setBadge("badge-patch", patchTxt, patchCls);

    setBadge("badge-steam", st?.steam?.activo ? "Steam: ON" : "Steam: OFF", st?.steam?.activo ? "badge-ok" : "badge-muted");

    const m = st?.meta || {};
    if (m.cargando) setBadge("badge-meta", "Meta: Cargando...", "badge-warn");
    else if (m.cargada) setBadge("badge-meta", `Meta: ${m.mins_desde_carga ?? 0}m`, "badge-ok");
    else setBadge("badge-meta", m.error ? "Meta: Error" : "Meta: Sin cargar", m.error ? "badge-err" : "badge-muted");

    const w = st?.watcher || {};
    if (w.activo) {
      const cd = w.next_run_in_sec != null ? `${w.next_run_in_sec}s` : `${w.interval_sec}s`;
      setBadge("badge-watcher", `Watcher: ON (${cd})`, "badge-live");
    } else {
      setBadge("badge-watcher", "Watcher: OFF", "badge-muted");
    }

    $("btn-watch-stop").disabled = !w.activo;
    const lockUi = Boolean(busyExtract || braveBusy);
    $("btn-extract").disabled = lockUi;
    $("btn-watch-start").disabled = lockUi;

    const logs = Array.isArray(st?.logs) ? st.logs : [];
    const logsBox = $("logs-box");
    const wasAtBottom = logsBox ? (logsBox.scrollHeight - logsBox.scrollTop - logsBox.clientHeight < 28) : true;
    $("log-count").textContent = `${logs.length} líneas`;
    if (logsBox) {
      logsBox.textContent = logs.length
        ? logs.map((l) => `[${l.ts || "--:--:--"}] ${stripDisplayEmojis(l.message || "")}`).join("\n")
        : "Sin logs aún.";
      if (wasAtBottom) logsBox.scrollTop = logsBox.scrollHeight;
    }
  }

  function renderMarket(cur, opts = {}) {
    const revealed = Boolean(opts.revealed);
    const box = $("market-box");
    const veil = $("market-veil");
    const toggleBtn = $("btn-toggle-market");
    const ciego = cur?.payload_ciego;
    const mkt = cur?.contexto_privado?.resumen_cuotas_mercado;

    if (toggleBtn) {
      toggleBtn.innerHTML = revealed
        ? `<i data-lucide="eye-off" class="ico ico-sm"></i><span>Ocultar</span>`
        : `<i data-lucide="eye" class="ico ico-sm"></i><span>Mostrar referencia</span>`;
    }

    if (!revealed) {
      if (veil) veil.classList.remove("hidden");
      if (box) box.classList.add("hidden");
      refreshIcons(toggleBtn?.parentElement);
      return;
    }

    if (veil) veil.classList.add("hidden");
    if (box) box.classList.remove("hidden");

    if (!ciego) {
      box.className = "market-box muted";
      box.textContent = "Sin datos de referencia externa en memoria.";
      refreshIcons(toggleBtn?.parentElement);
      return;
    }
    if (cur?.read_only || !mkt || mkt.mensaje) {
      box.className = "market-box muted";
      box.textContent = cur?.read_only
        ? "JSON cargado desde historial (solo lectura): los archivos guardados son ciegos y no contienen referencias externas de mercado."
        : (stripDisplayEmojis(mkt?.mensaje) || "Sin referencias externas registradas para esta captura.");
      refreshIcons(toggleBtn?.parentElement);
      return;
    }

    const radTeam = getTeamObj(ciego, "radiant");
    const direTeam = getTeamObj(ciego, "dire");
    const radShort = getTeamName(radTeam, "Radiant");
    const direShort = getTeamName(direTeam, "Dire");

    const buildOddBtn = (side, label, oddVal, probVal) => {
      const hasVal = oddVal != null && Number.isFinite(Number(oddVal)) && Number(oddVal) > 1.0;
      const cls = side === "radiant" ? "odd-chip odd-chip-rad" : "odd-chip odd-chip-dire";
      if (!hasVal) {
        return `<div class="${cls}" style="opacity:0.55;cursor:default"><span class="odd-side">${esc(label)}</span><span>—</span></div>`;
      }
      const numOdd = Number(oddVal).toFixed(2);
      const probTxt = probVal != null ? `${esc(probVal)}%` : "";
      return `
        <button type="button" class="${cls}" data-fill-odds="${numOdd}" data-fill-side="${side}" title="Cargar ${esc(label)} @ ${numOdd} en el modelo">
          <span class="odd-side">${esc(label)}</span>
          <span>${numOdd}${probTxt ? ` <span class="odd-meta">(${probTxt})</span>` : ""}</span>
        </button>`;
    };

    const html = [
      `<div class="mkt-group">
        <div class="mkt-title">Serie (${esc(mkt.formato_serie || "?")} · ${esc(mkt.marcador_serie || "0-0")}) — clic para cargar referencia</div>
        <div class="mkt-btn-pair">
          ${buildOddBtn("radiant", `Rad · ${radShort}`, mkt.promedio_cuota_radiant, mkt.prob_radiant)}
          ${buildOddBtn("dire", `Dire · ${direShort}`, mkt.promedio_cuota_dire, mkt.prob_dire)}
        </div>
      </div>`,
      `<div class="mkt-group">
        <div class="mkt-title">Mapa actual (${esc(mkt.fuente_cuota_mapa_texto || mkt.fuente_cuota_mapa || "—")})</div>
        <div class="mkt-btn-pair">
          ${buildOddBtn("radiant", `Rad · ${radShort}`, mkt.promedio_cuota_mapa_radiant, mkt.prob_mapa_radiant)}
          ${buildOddBtn("dire", `Dire · ${direShort}`, mkt.promedio_cuota_mapa_dire, mkt.prob_mapa_dire)}
        </div>
      </div>`,
      `<div class="odd-meta">Favorito del mercado: <strong style="color:var(--text)">${esc(mkt.favorito_del_mercado || "—")}</strong></div>`,
    ].join("");

    box.className = "market-box";
    box.innerHTML = html;
    refreshIcons(toggleBtn?.parentElement);
  }

  function renderOverview(payload, opts = {}) {
    const readOnly = Boolean(opts.readOnly);
    const meta = payload?.meta_context || {};
    const tierBanner = $("tier-alert");
    if (meta.tier_integrity_flag === "tier_3_4_high_risk") {
      tierBanner.classList.remove("hidden");
      tierBanner.innerHTML = `<i data-lucide="shield-alert" class="ico"></i><span>Alerta integridad Tier 3-4: alto riesgo de varianza / match-fixing. Exige margen mínimo +10% EV o pasa el mapa.</span>`;
      refreshIcons(tierBanner);
    } else {
      tierBanner.classList.add("hidden");
    }

    const rad = getTeamObj(payload, "radiant");
    const dire = getTeamObj(payload, "dire");
    const radName = getTeamName(rad, "Radiant");
    const direName = getTeamName(dire, "Dire");
    const torneo = meta.torneo || meta.tournament || "Torneo";
    const etapa = meta.etapa_torneo || meta.stage || "Etapa";
    $("match-title").textContent = payload ? `${radName} vs ${direName}` : "Esperando extracción";
    $("match-sub").textContent = payload
      ? `${torneo} · ${etapa}${meta.lectura_serie ? ` · ${meta.lectura_serie}` : ""}`
      : "Pega una URL de CyberScore o carga un JSON desde Historial.";

    const mode = String(meta.mode || "—");
    const modePill = $("match-mode-pill");
    modePill.textContent = mode === "—" ? "—" : mode.toUpperCase();
    modePill.className = `pill ${mode === "live" ? "pill-live" : (mode === "ended" ? "pill-warn" : "pill-muted")}`;

    const roPill = $("readonly-pill");
    if (roPill) roPill.classList.toggle("hidden", !readOnly);

    const alerts = Array.isArray(payload?.stat_alerts) ? payload.stat_alerts : [];
    const alertsEl = $("stat-alerts");
    alertsEl.innerHTML = alerts
      .map((a) => `<span class="alert-chip"><i data-lucide="alert-triangle" class="ico ico-sm"></i><span>${esc(stripDisplayEmojis(a))}</span></span>`)
      .join("");
    if (alerts.length) refreshIcons(alertsEl);

    const maps = Array.isArray(payload?.series_maps_breakdown) ? payload.series_maps_breakdown : [];
    $("series-breakdown").innerHTML = maps.map((m) => {
      const dr = Array.isArray(m.draft_radiant) && m.draft_radiant.length
        ? `<div class="map-row-draft"><strong>Rad:</strong> ${esc(m.draft_radiant.join(", "))}</div>` : "";
      const dd = Array.isArray(m.draft_dire) && m.draft_dire.length
        ? `<div class="map-row-draft"><strong>Dire:</strong> ${esc(m.draft_dire.join(", "))}</div>` : "";
      return `
        <div class="map-row">
          <div class="map-row-title">
            <span>Mapa ${esc(m.numero_mapa ?? "?")}</span>
            <span class="pill pill-muted">${esc(m.estado || "—")}</span>
          </div>
          <div class="map-row-meta">${esc(m.radiant_en_mapa || "Rad")} vs ${esc(m.dire_en_mapa || "Dire")}${m.marcador_kills ? ` (${esc(m.marcador_kills)})` : ""}</div>
          <div class="map-row-meta">Ganador: <strong style="color:var(--text)">${esc(m.ganador_mapa || "Pendiente")}</strong>${m.duracion ? ` · ${esc(m.duracion)}` : ""}</div>
          ${dr}${dd}
        </div>`;
    }).join("");
  }

  function parseLaneStructures(laneVal) {
    if (laneVal && typeof laneVal === "object") {
      const towList = Array.isArray(laneVal.towers) ? laneVal.towers.map((x) => String(x || "").toLowerCase()) : [];
      const raxList = Array.isArray(laneVal.rax) ? laneVal.rax.map((x) => String(x || "").toLowerCase()) : [];
      return {
        t1: towList.includes("t1"),
        t2: towList.includes("t2"),
        t3: towList.includes("t3"),
        melee: raxList.includes("melee"),
        ranged: raxList.includes("ranged"),
      };
    }
    const raw = String(laneVal || "").toLowerCase();
    const parts = raw.split("|");
    const towPart = parts[0] || "";
    const raxPart = parts[1] || "";
    return {
      t1: towPart.includes("t1"),
      t2: towPart.includes("t2"),
      t3: towPart.includes("t3"),
      melee: raxPart.includes("melee"),
      ranged: raxPart.includes("ranged"),
    };
  }

  function parseAncientTowers(ancVal) {
    if (Array.isArray(ancVal)) {
      return ancVal.filter((x) => /t4/i.test(String(x || ""))).length;
    }
    const matches = String(ancVal || "").toUpperCase().match(/T4/g);
    return matches ? matches.length : 0;
  }

  function renderStructuresMinimap(structures, radName, direName) {
    const container = $("live-structures");
    if (!container) return;
    if (!structures || (!structures.radiant && !structures.dire)) {
      container.innerHTML = "";
      container.classList.add("hidden");
      return;
    }
    container.classList.remove("hidden");

    const rad = structures.radiant || {};
    const dire = structures.dire || {};
    const tRem = structures.towers_remaining || {};
    const bRem = structures.barracks_remaining || {};

    const radTop = parseLaneStructures(rad.top);
    const radMid = parseLaneStructures(rad.mid);
    const radBot = parseLaneStructures(rad.bot);
    const radT4 = parseAncientTowers(rad.ancient);

    const dirTop = parseLaneStructures(dire.top);
    const dirMid = parseLaneStructures(dire.mid);
    const dirBot = parseLaneStructures(dire.bot);
    const dirT4 = parseAncientTowers(dire.ancient);

    const drawNode = (x, y, alive, color, r = 3.6, isRax = false) => {
      const fill = alive ? color : "#1c2332";
      const stroke = alive ? "#090b10" : "#3a455d";
      if (isRax) {
        return `<rect x="${(x - r).toFixed(1)}" y="${(y - r).toFixed(1)}" width="${(r * 2).toFixed(1)}" height="${(r * 2).toFixed(1)}" rx="1" fill="${fill}" stroke="${stroke}" stroke-width="0.9"/>`;
      }
      return `<circle cx="${x}" cy="${y}" r="${r}" fill="${fill}" stroke="${stroke}" stroke-width="0.9"/>`;
    };

    const radColor = "#22c55e";
    const dirColor = "#f43f5e";

    const svg = `
      <svg class="minimap-svg" viewBox="0 0 100 100" role="img" aria-label="Minimapa esquemático de torres y barracas">
        <rect x="1" y="1" width="98" height="98" rx="4" fill="#0d1118" stroke="#242b3b" stroke-width="1"/>
        <!-- River diagonal -->
        <line x1="18" y1="18" x2="82" y2="82" stroke="#1e293b" stroke-width="5" stroke-linecap="round"/>
        <!-- Lanes guide -->
        <path d="M12 86 L12 12 L86 12" fill="none" stroke="#1c2332" stroke-width="2"/>
        <path d="M14 88 L88 88 L88 14" fill="none" stroke="#1c2332" stroke-width="2"/>
        <line x1="16" y1="84" x2="84" y2="16" stroke="#1c2332" stroke-width="2"/>

        <!-- Radiant Base Ancient / T4 -->
        <rect x="10" y="80" width="9" height="9" rx="1.5" fill="rgba(34,197,94,0.2)" stroke="${radColor}" stroke-width="1"/>
        ${drawNode(17, 79, radT4 >= 1, radColor, 2.4)}
        ${drawNode(21, 83, radT4 >= 2, radColor, 2.4)}

        <!-- Radiant TOP -->
        ${drawNode(12, 34, radTop.t1, radColor)}
        ${drawNode(12, 53, radTop.t2, radColor)}
        ${drawNode(12, 68, radTop.t3, radColor)}
        ${drawNode(10.5, 73, radTop.melee, radColor, 2, true)}
        ${drawNode(15.5, 73, radTop.ranged, radColor, 2, true)}

        <!-- Radiant MID -->
        ${drawNode(40, 60, radMid.t1, radColor)}
        ${drawNode(30, 70, radMid.t2, radColor)}
        ${drawNode(23, 77, radMid.t3, radColor)}
        ${drawNode(20, 74, radMid.melee, radColor, 2, true)}
        ${drawNode(25, 79, radMid.ranged, radColor, 2, true)}

        <!-- Radiant BOT -->
        ${drawNode(72, 88, radBot.t1, radColor)}
        ${drawNode(50, 88, radBot.t2, radColor)}
        ${drawNode(32, 88, radBot.t3, radColor)}
        ${drawNode(27, 85.5, radBot.melee, radColor, 2, true)}
        ${drawNode(27, 90.5, radBot.ranged, radColor, 2, true)}

        <!-- Dire Base Ancient / T4 -->
        <rect x="81" y="11" width="9" height="9" rx="1.5" fill="rgba(244,63,94,0.2)" stroke="${dirColor}" stroke-width="1"/>
        ${drawNode(79, 17, dirT4 >= 1, dirColor, 2.4)}
        ${drawNode(83, 21, dirT4 >= 2, dirColor, 2.4)}

        <!-- Dire TOP -->
        ${drawNode(28, 12, dirTop.t1, dirColor)}
        ${drawNode(50, 12, dirTop.t2, dirColor)}
        ${drawNode(68, 12, dirTop.t3, dirColor)}
        ${drawNode(73, 9.5, dirTop.melee, dirColor, 2, true)}
        ${drawNode(73, 14.5, dirTop.ranged, dirColor, 2, true)}

        <!-- Dire MID -->
        ${drawNode(60, 40, dirMid.t1, dirColor)}
        ${drawNode(70, 30, dirMid.t2, dirColor)}
        ${drawNode(77, 23, dirMid.t3, dirColor)}
        ${drawNode(75, 20, dirMid.melee, dirColor, 2, true)}
        ${drawNode(80, 25, dirMid.ranged, dirColor, 2, true)}

        <!-- Dire BOT -->
        ${drawNode(88, 66, dirBot.t1, dirColor)}
        ${drawNode(88, 47, dirBot.t2, dirColor)}
        ${drawNode(88, 32, dirBot.t3, dirColor)}
        ${drawNode(84.5, 27, dirBot.melee, dirColor, 2, true)}
        ${drawNode(89.5, 27, dirBot.ranged, dirColor, 2, true)}
      </svg>`;

    const compactLane = (val) => {
      if (val && typeof val === "object") {
        const t = Array.isArray(val.towers) && val.towers.length ? val.towers.join(",") : "0";
        const r = Array.isArray(val.rax) && val.rax.length
          ? val.rax.map((x) => String(x || "").replace(/melee/gi, "M").replace(/ranged/gi, "R")).join(",")
          : "0";
        return `${t} / ${r}`;
      }
      return String(val || "—")
        .replace(/melee/gi, "M")
        .replace(/ranged/gi, "R")
        .replace(/none/gi, "0")
        .replace(/\s*\|\s*rax:\s*/i, " / ");
    };

    const formatAncient = (val) => {
      if (Array.isArray(val)) return val.length ? val.join(",") : "0";
      return val || "—";
    };

    const sideHtml = (cls, name, det, nTow, nRax) => `
      <div>
        <div class="struct-side-head ${cls}">
          <span>${esc(name)}</span>
          <span class="tabular">T:${nTow ?? "?"} · R:${nRax ?? "?"}</span>
        </div>
        <div class="struct-lane-row"><span>TOP</span><span>${esc(compactLane(det.top))}</span></div>
        <div class="struct-lane-row"><span>MID</span><span>${esc(compactLane(det.mid))}</span></div>
        <div class="struct-lane-row"><span>BOT</span><span>${esc(compactLane(det.bot))}</span></div>
        <div class="struct-lane-row"><span>T4</span><span>${esc(formatAncient(det.ancient))}</span></div>
      </div>`;

    container.innerHTML = `
      <div class="minimap-wrap" title="Círculos = torres · Cuadrados = barracas">
        ${svg}
      </div>
      <div class="struct-lanes-grid">
        ${sideHtml("is-rad", radName || "Radiant", rad, tRem.radiant, bRem.radiant)}
        ${sideHtml("is-dire", direName || "Dire", dire, tRem.dire, bRem.dire)}
      </div>`;
  }

  function disposeEconChart() {
    if (econChartInstance) {
      econChartInstance.dispose();
      econChartInstance = null;
    }
    if (econChartResizeObserver) {
      econChartResizeObserver.disconnect();
      econChartResizeObserver = null;
    }
  }

  function ensureEconChartInstance(chartEl) {
    if (!econChartInstance) {
      econChartInstance = window.echarts.init(chartEl, null, { renderer: "canvas" });
      if (typeof ResizeObserver !== "undefined") {
        econChartResizeObserver = new ResizeObserver(() => {
          econChartInstance?.resize();
        });
        econChartResizeObserver.observe(chartEl);
      }
    }
    return econChartInstance;
  }

  function buildLiveGoldSeries(liveState) {
    if (!liveState || typeof liveState !== "object") return { points: [], xpMap: new Map(), cpCount: 0, peaks: [] };
    const g = liveState.gold_lead || {};
    const xp = liveState.xp_lead || {};
    const pointMap = new Map();
    const xpMap = new Map();
    const peaks = [];

    const cpObj = (g.checkpoints && typeof g.checkpoints === "object") ? g.checkpoints : {};
    const cpKeys = Object.keys(cpObj);
    for (const k of cpKeys) {
      const sec = parseGameTimeSec(k);
      const val = Number(cpObj[k]);
      if (sec != null && Number.isFinite(val)) {
        pointMap.set(sec, { sec, label: k, val: Math.round(val), kind: "checkpoint" });
      }
    }

    const xpCpObj = (xp.checkpoints && typeof xp.checkpoints === "object") ? xp.checkpoints : {};
    for (const k of Object.keys(xpCpObj)) {
      const sec = parseGameTimeSec(k);
      const val = Number(xpCpObj[k]);
      if (sec != null && Number.isFinite(val)) xpMap.set(sec, Math.round(val));
    }

    if (g.peak_radiant && typeof g.peak_radiant === "object" && g.peak_radiant.diff != null) {
      const sec = parseGameTimeSec(g.peak_radiant.time);
      const val = Math.abs(Number(g.peak_radiant.diff));
      if (sec != null && Number.isFinite(val)) {
        if (!pointMap.has(sec)) {
          pointMap.set(sec, { sec, label: g.peak_radiant.time, val: Math.round(val), kind: "peak" });
        }
        peaks.push({ name: "Peak Rad", coord: [sec, Math.round(val)], color: "#22c55e" });
      }
    }

    if (g.peak_dire && typeof g.peak_dire === "object" && g.peak_dire.diff != null) {
      const sec = parseGameTimeSec(g.peak_dire.time);
      const val = -Math.abs(Number(g.peak_dire.diff));
      if (sec != null && Number.isFinite(val)) {
        if (!pointMap.has(sec)) {
          pointMap.set(sec, { sec, label: g.peak_dire.time, val: Math.round(val), kind: "peak" });
        }
        peaks.push({ name: "Peak Dire", coord: [sec, Math.round(val)], color: "#f43f5e" });
      }
    }

    const nowSec = parseGameTimeSec(liveState.game_time);
    const nowDiff = g.radiant_diff != null ? Number(g.radiant_diff) : NaN;
    if (nowSec != null && nowSec >= 0 && Number.isFinite(nowDiff) && !pointMap.has(nowSec)) {
      pointMap.set(nowSec, { sec: nowSec, label: fmtSecToClock(nowSec), val: Math.round(nowDiff), kind: "now" });
    }

    if (pointMap.size > 0 && !pointMap.has(0)) {
      pointMap.set(0, { sec: 0, label: "0:00", val: 0, kind: "base" });
    }

    const points = Array.from(pointMap.values()).sort((a, b) => a.sec - b.sec);
    return { points, xpMap, cpCount: cpKeys.length, peaks };
  }

  function extractDraftPowerCurve(payload) {
    const raw = payload?.draft_meta?.power_curve || payload?.draft_power_curve;
    if (!raw || typeof raw !== "object") return null;
    const rad = raw.radiant;
    const dire = raw.dire;
    if (!rad || !dire) return null;
    const valsR = [Number(rad.early), Number(rad.mid), Number(rad.late)];
    const valsD = [Number(dire.early), Number(dire.mid), Number(dire.late)];
    if (!valsR.every(Number.isFinite) || !valsD.every(Number.isFinite)) return null;
    return { labels: ["Early", "Mid", "Late"], radiant: valsR, dire: valsD };
  }

  function renderCurvePanel(payload, opts = {}) {
    const hasDraftCurve = Boolean(extractDraftPowerCurve(payload));
    const activeTab = (opts.activeTab === "draft" && hasDraftCurve) ? "draft" : "econ";
    const wrap = $("live-econ-chart-wrap");
    const chartEl = $("live-econ-chart");
    const emptyEl = $("curve-empty-state");
    const metaPill = $("curve-meta-pill");
    const tabEcon = $("tab-curve-econ");
    const tabDraft = $("tab-curve-draft");

    if (tabEcon) {
      tabEcon.classList.toggle("is-active", activeTab === "econ");
      tabEcon.setAttribute("aria-selected", activeTab === "econ" ? "true" : "false");
    }
    if (tabDraft) {
      tabDraft.classList.toggle("hidden", !hasDraftCurve);
      tabDraft.classList.toggle("is-active", activeTab === "draft");
      tabDraft.setAttribute("aria-selected", activeTab === "draft" ? "true" : "false");
    }
    if (!wrap || !chartEl || !emptyEl || !metaPill) return;

    const radName = getTeamName(getTeamObj(payload, "radiant"), "Radiant");
    const direName = getTeamName(getTeamObj(payload, "dire"), "Dire");

    if (activeTab === "draft") {
      const draftCurve = extractDraftPowerCurve(payload);
      if (!draftCurve || !window.echarts) {
        disposeEconChart();
        wrap.classList.add("hidden");
        emptyEl.classList.remove("hidden");
        metaPill.textContent = "No incluido en JSON";
        metaPill.className = "pill pill-muted tabular";
        emptyEl.textContent = payload
          ? "El JSON actual no incluye métricas de poder del draft por fase (early / mid / late)."
          : "Carga o extrae una partida para consultar la curva de poder del draft.";
        return;
      }

      emptyEl.classList.add("hidden");
      wrap.classList.remove("hidden");
      metaPill.textContent = "Early / Mid / Late";
      metaPill.className = "pill pill-live tabular";
      const chart = ensureEconChartInstance(chartEl);
      chart.setOption({
        animation: false,
        backgroundColor: "transparent",
        tooltip: {
          trigger: "axis",
          backgroundColor: "#171923",
          borderColor: "rgba(255,255,255,0.14)",
          textStyle: { color: "#f1f5f9", fontFamily: "Cascadia Mono, Consolas, monospace", fontSize: 11 },
        },
        legend: {
          top: 0,
          right: 6,
          textStyle: { color: "#94a3b8", fontSize: 11 },
        },
        grid: { left: 42, right: 16, top: 30, bottom: 26 },
        xAxis: {
          type: "category",
          data: draftCurve.labels,
          axisLine: { lineStyle: { color: "rgba(255,255,255,0.12)" } },
          axisLabel: { color: "#94a3b8", fontSize: 11 },
        },
        yAxis: {
          type: "value",
          splitLine: { lineStyle: { color: "rgba(255,255,255,0.06)" } },
          axisLabel: { color: "#94a3b8", fontSize: 10.5 },
        },
        series: [
          { name: radName, type: "line", data: draftCurve.radiant, smooth: 0.3, symbolSize: 7, lineStyle: { color: "#22c55e", width: 2.2 }, itemStyle: { color: "#22c55e" } },
          { name: direName, type: "line", data: draftCurve.dire, smooth: 0.3, symbolSize: 7, lineStyle: { color: "#f43f5e", width: 2.2 }, itemStyle: { color: "#f43f5e" } },
        ],
      }, true);
      chart.resize();
      return;
    }

    // Tab "econ"
    const liveState = payload?.live_state;
    const { points, xpMap, cpCount, peaks } = buildLiveGoldSeries(liveState);

    if (!payload || !liveState || points.length < 2 || !window.echarts) {
      disposeEconChart();
      wrap.classList.add("hidden");
      emptyEl.classList.remove("hidden");
      metaPill.textContent = payload ? "Sin serie en vivo" : "Sin datos";
      metaPill.className = "pill pill-muted tabular";
      emptyEl.textContent = payload
        ? "Esta captura aún no tiene serie temporal en vivo de oro/XP (checkpoints cada 5 min o picos registrados)."
        : "Carga o extrae una partida para visualizar la evolución de oro/XP en vivo y los picos de ventaja.";
      return;
    }

    emptyEl.classList.add("hidden");
    wrap.classList.remove("hidden");
    metaPill.textContent = cpCount > 0
      ? `${cpCount} checkpoint${cpCount === 1 ? "" : "s"} 5m · ${points.length} pts`
      : `Parcial (${points.length} pts · <5m)`;
    metaPill.className = "pill pill-live tabular";

    const chart = ensureEconChartInstance(chartEl);
    const hasXp = xpMap.size > 0;
    const xpCoords = hasXp
      ? Array.from(xpMap.entries()).sort((a, b) => a[0] - b[0]).map(([s, v]) => [s, v])
      : [];

    const peakRadSec = peaks.find((p) => p.name === "Peak Rad")?.coord[0];
    const peakDireSec = peaks.find((p) => p.name === "Peak Dire")?.coord[0];
    const maxSec = Math.max(points[points.length - 1].sec, 60);

    // Compute exact y bounds and pick single-sign vs zero-split coloring
    const allVals = points.map((p) => p.val).concat(xpCoords.map((p) => p[1]), [0]);
    const rawMax = Math.max(...allVals);
    const rawMin = Math.min(...allVals);
    const span = Math.max(400, rawMax - rawMin);
    const allNonNeg = points.every((p) => p.val >= 0);
    const allNonPos = points.every((p) => p.val <= 0);
    const yMax = allNonPos
      ? Math.max(100, Math.ceil((rawMax + span * 0.14) / 100) * 100)
      : Math.ceil((rawMax + span * 0.28) / 100) * 100;
    const yMin = allNonNeg
      ? Math.min(-100, Math.floor((rawMin - span * 0.14) / 100) * 100)
      : Math.floor((rawMin - span * 0.28) / 100) * 100;
    const zeroOffset = Math.max(0.01, Math.min(0.99, yMax / Math.max(1, yMax - yMin)));

    let goldLineColor;
    let goldAreaColor;
    if (allNonNeg) {
      goldLineColor = "#22c55e";
      goldAreaColor = {
        type: "linear",
        x: 0, y: 0, x2: 0, y2: 1,
        colorStops: [
          { offset: 0, color: "rgba(34, 197, 94, 0.28)" },
          { offset: 1, color: "rgba(34, 197, 94, 0.02)" },
        ],
      };
    } else if (allNonPos) {
      goldLineColor = "#f43f5e";
      goldAreaColor = {
        type: "linear",
        x: 0, y: 0, x2: 0, y2: 1,
        colorStops: [
          { offset: 0, color: "rgba(244, 63, 94, 0.02)" },
          { offset: 1, color: "rgba(244, 63, 94, 0.28)" },
        ],
      };
    } else {
      goldLineColor = {
        type: "linear",
        x: 0, y: 0, x2: 0, y2: 1,
        colorStops: [
          { offset: 0, color: "#22c55e" },
          { offset: zeroOffset, color: "#22c55e" },
          { offset: zeroOffset, color: "#f43f5e" },
          { offset: 1, color: "#f43f5e" },
        ],
      };
      goldAreaColor = {
        type: "linear",
        x: 0, y: 0, x2: 0, y2: 1,
        colorStops: [
          { offset: 0, color: "rgba(34, 197, 94, 0.28)" },
          { offset: zeroOffset, color: "rgba(34, 197, 94, 0.03)" },
          { offset: zeroOffset, color: "rgba(244, 63, 94, 0.03)" },
          { offset: 1, color: "rgba(244, 63, 94, 0.28)" },
        ],
      };
    }

    const goldData = points.map((p) => {
      const isPeakRad = peakRadSec != null && p.sec === peakRadSec && p.val > 0;
      const isPeakDire = peakDireSec != null && p.sec === peakDireSec && p.val < 0;
      const isPositive = allNonNeg ? true : (allNonPos ? false : p.val >= 0);
      const ptColor = isPositive ? "#22c55e" : "#f43f5e";
      const showLbl = isPeakRad || isPeakDire;
      return {
        value: [p.sec, p.val],
        symbolSize: showLbl ? 8 : 5,
        itemStyle: {
          color: ptColor,
          borderColor: "#0b0c12",
          borderWidth: 1.5,
        },
        label: showLbl
          ? {
              show: true,
              position: isPositive ? "top" : "bottom",
              distance: 6,
              color: "#f1f5f9",
              backgroundColor: "rgba(15, 16, 22, 0.88)",
              borderColor: isPositive ? "rgba(34, 197, 94, 0.45)" : "rgba(244, 63, 94, 0.45)",
              borderWidth: 1,
              borderRadius: 4,
              padding: [2, 5],
              fontSize: 10,
              fontFamily: "Cascadia Mono, Consolas, monospace",
              formatter: () => `${isPositive ? "R" : "D"} ${formatSignedK(p.val)}`,
            }
          : { show: false },
      };
    });

    const series = [
      {
        name: "Oro (Rad−Dire)",
        type: "line",
        data: goldData,
        smooth: 0.22,
        symbol: "circle",
        lineStyle: { color: goldLineColor, width: 2.3 },
        areaStyle: { color: goldAreaColor },
        markLine: {
          silent: true,
          symbol: "none",
          label: { show: false },
          lineStyle: { color: "rgba(241,245,249,0.22)", type: "dashed", width: 1 },
          data: [{ yAxis: 0 }],
        },
      },
    ];

    if (hasXp) {
      series.push({
        name: "XP (Rad−Dire)",
        type: "line",
        data: xpCoords,
        smooth: 0.22,
        symbolSize: 5,
        lineStyle: { color: "#a78bfa", width: 1.8, type: "solid" },
        itemStyle: { color: "#a78bfa" },
      });
    }

    chart.setOption({
      animation: false,
      backgroundColor: "transparent",
      tooltip: {
        trigger: "axis",
        backgroundColor: "#171923",
        borderColor: "rgba(255,255,255,0.14)",
        textStyle: { color: "#f1f5f9", fontFamily: "Cascadia Mono, Consolas, monospace", fontSize: 11 },
        formatter: (params) => {
          const list = Array.isArray(params) ? params : [params];
          if (!list.length) return "";
          const rawVal = list[0]?.data?.value ?? list[0]?.value;
          const sec = Array.isArray(rawVal) ? rawVal[0] : 0;
          const lines = [`<strong>${fmtSecToClock(sec)}</strong>`];
          for (const item of list) {
            const rv = item?.data?.value ?? item?.value;
            const v = Number(Array.isArray(rv) ? rv[1] : rv);
            const leader = v > 0 ? radName : (v < 0 ? direName : "Empate");
            lines.push(`${item.seriesName}: ${formatSignedK(v)} (${leader})`);
          }
          return lines.join("<br/>");
        },
      },
      legend: {
        show: hasXp,
        top: 0,
        right: 6,
        textStyle: { color: "#94a3b8", fontSize: 11 },
      },
      grid: { left: 52, right: 24, top: hasXp ? 32 : 22, bottom: 26 },
      xAxis: {
        type: "value",
        min: 0,
        max: maxSec,
        axisLine: { lineStyle: { color: "rgba(255,255,255,0.12)" } },
        splitLine: { lineStyle: { color: "rgba(255,255,255,0.05)" } },
        axisLabel: {
          color: "#94a3b8",
          fontSize: 10.5,
          fontFamily: "Cascadia Mono, Consolas, monospace",
          formatter: (v) => fmtSecToClock(v),
        },
      },
      yAxis: {
        type: "value",
        min: yMin,
        max: yMax,
        splitLine: { lineStyle: { color: "rgba(255,255,255,0.06)" } },
        axisLabel: {
          color: "#94a3b8",
          fontSize: 10.5,
          fontFamily: "Cascadia Mono, Consolas, monospace",
          formatter: (v) => formatSignedK(v),
        },
      },
      series,
    }, true);
    chart.resize();
  }

  function renderEconChart(liveState, _radName, _direName) {
    renderCurvePanel({ live_state: liveState }, { activeTab: "econ" });
  }

  function renderLiveHud(payload, watcherDiffs, watcherActive) {
    const hud = $("live-hud-card");
    const ls = payload?.live_state;
    const mode = String(payload?.meta_context?.mode || "").toLowerCase();
    if (!ls || (mode !== "live" && !ls.gold_lead && !ls.kills)) {
      hud.classList.add("hidden");
      return;
    }
    hud.classList.remove("hidden");

    const radName = getTeamName(getTeamObj(payload, "radiant"), "Radiant");
    const direName = getTeamName(getTeamObj(payload, "dire"), "Dire");

    $("live-clock").textContent = `${ls.game_time || "00:00"} · ${ls.phase || "live"}`;
    const k = ls.kills || {};
    const g = ls.gold_lead || {};
    const xp = ls.xp_lead || null;
    const rosh = ls.objectives?.roshan || {};
    const roshTimer = rosh.timer_remaining_sec ?? rosh.respawn_timer_sec ?? rosh.roshan_state_end_seconds;
    const roshTxt = rosh.roshan_status
      ? `${rosh.roshan_status}${roshTimer ? ` (${roshTimer}s)` : ""}`
      : "—";

    const formatPeak = (peakObj, label) => {
      if (!peakObj) return "";
      if (typeof peakObj === "string") return stripDisplayEmojis(peakObj);
      if (typeof peakObj === "object" && peakObj.diff != null) {
        const sign = Number(peakObj.diff) >= 0 ? "+" : "";
        return `Peak ${label}: ${sign}${formatNumber(peakObj.diff)}${peakObj.time ? ` (${peakObj.time})` : ""}`;
      }
      return "";
    };

    const formatTrendDiff = (numVal, legacyStr) => {
      if (numVal != null && Number.isFinite(Number(numVal))) {
        const d = Number(numVal);
        if (Math.abs(d) <= 500) return "estable";
        return `${d > 0 ? radName : direName} ${formatSignedK(Math.abs(d))}`;
      }
      return legacyStr ? stripDisplayEmojis(legacyStr) : "—";
    };

    const radGoldDiff = Number(g.radiant_diff ?? 0);
    const goldValCls = radGoldDiff > 0 ? "is-rad" : (radGoldDiff < 0 ? "is-dire" : "");
    const peakParts = [formatPeak(g.peak_radiant, "Rad"), formatPeak(g.peak_dire, "Dire")].filter(Boolean);
    const goldSub = peakParts.length
      ? peakParts.join(" · ")
      : `3m: ${formatTrendDiff(g.trend_3m_radiant_diff, g.trend_3m)}`;

    const xpDiff = xp ? Number(xp.radiant_diff ?? 0) : null;
    const xpValCls = xpDiff != null ? (xpDiff > 0 ? "is-rad" : (xpDiff < 0 ? "is-dire" : "")) : "";
    const roshCls = String(rosh.roshan_status || "").toLowerCase() === "alive" ? "is-gold" : "";
    const roshSub = rosh.first_roshan
      ? `1ro: ${rosh.first_roshan}`
      : (rosh.roshan_phase ? `Fase ${rosh.roshan_phase}` : "");

    const metrics = [
      {
        lbl: "Kills (Rad - Dire)",
        val: `${k.radiant ?? 0} - ${k.dire ?? 0}`,
        cls: "",
        sub: ls.kills_per_min != null ? `${ls.kills_per_min} kills/min` : "",
      },
      {
        lbl: "Gold lead",
        val: g.radiant_diff != null ? `${formatSignedK(g.radiant_diff)} (${g.leader || "—"})` : (stripDisplayEmojis(g.summary) || "—"),
        cls: goldValCls,
        sub: goldSub,
      },
      {
        lbl: "XP lead",
        val: xp ? (xp.radiant_diff != null ? formatSignedK(xp.radiant_diff) : stripDisplayEmojis(xp.summary || "0")) : "Sin curva XP",
        cls: xpValCls,
        sub: xp ? ((xp.trend_3m_radiant_diff != null || xp.trend_3m) ? `3m: ${formatTrendDiff(xp.trend_3m_radiant_diff, xp.trend_3m)}` : "") : "",
      },
      {
        lbl: "Roshan",
        val: roshTxt,
        cls: roshCls,
        sub: roshSub,
      },
    ];

    $("live-hud-metrics").innerHTML = metrics.map((m) => `
      <div class="hud-cell">
        <div class="hud-lbl">${esc(m.lbl)}</div>
        <div class="hud-val ${m.cls}" title="${esc(m.val)}">${esc(m.val)}</div>
        <div class="hud-sub" title="${esc(m.sub)}">${esc(m.sub || "—")}</div>
      </div>`).join("");

    renderStructuresMinimap(ls.structures, radName, direName);

    const feedWrap = $("watcher-feed-wrap");
    const diffs = Array.isArray(watcherDiffs) ? watcherDiffs : [];
    if (diffs.length || watcherActive) {
      feedWrap.classList.remove("hidden");
      $("watcher-feed").innerHTML = diffs.length
        ? diffs.map((d) => `<li><span class="w-ts">[${esc(d.game_time || d.ts || "")}]</span><span>${esc(stripDisplayEmojis(d.summary))}</span></li>`).join("")
        : `<li class="muted">Watcher activo; esperando próximos cambios...</li>`;
    } else {
      feedWrap.classList.add("hidden");
    }
  }

  function renderRoster(payload) {
    const tbody = $("roster-tbody");
    const table = $("roster-table");
    const srcPill = $("roster-source");
    if (!payload) {
      srcPill.textContent = "—";
      counterDetailIndex = new Map();
      if (table) table.classList.add("is-prematch");
      tbody.innerHTML = `<tr><td colspan="12" class="muted center empty-cell">Sin datos de alineación.</td></tr>`;
      return;
    }

    const patchName = payload?.meta_context?.patch || "";
    const countersIdx = buildHeroCountersIndex(payload);
    const heroesLive = Array.isArray(payload?.live_state?.heroes_live) ? payload.live_state.heroes_live : [];
    const hasLive = heroesLive.length > 0;
    if (table) table.classList.toggle("is-prematch", !hasLive);

    const liveIdx = new Map();
    for (const h of heroesLive) {
      liveIdx.set(`${String(h.side || "").toLowerCase()}|${String(h.hero || "").toLowerCase()}`, h);
    }

    srcPill.textContent = hasLive ? "Live 5v5" : "Pre-match lineup";
    const rows = [];

    for (const [sideKey, sideLabel, sepCls, dotCls] of [
      ["radiant", "Radiant", "team-sep team-sep-rad", "side-dot side-dot-rad"],
      ["dire", "Dire", "team-sep team-sep-dire", "side-dot side-dot-dire"],
    ]) {
      const team = getTeamObj(payload, sideKey);
      const lineup = Array.isArray(team?.lineup) ? [...team.lineup] : [];
      lineup.sort((a, b) => (a.pos ?? 9) - (b.pos ?? 9));
      rows.push(`<tr class="${sepCls}"><td colspan="${hasLive ? 12 : 6}"><span class="${dotCls}"></span>${esc(sideLabel)} · ${esc(getTeamName(team, sideLabel))}</td></tr>`);

      const sourceRows = lineup.length
        ? lineup
        : heroesLive.filter((h) => String(h.side || "").toLowerCase() === sideKey).sort((a, b) => (a.pos ?? 9) - (b.pos ?? 9));

      for (const item of sourceRows) {
        const heroNom = item.hero || "—";
        const hl = liveIdx.get(`${sideKey}|${String(heroNom).toLowerCase()}`) || (item.kda !== undefined ? item : null);
        const standIn = /suplente|stand-?in/i.test(String(item.condicion_plantilla || ""))
          ? `<span class="standin-badge">Stand-in</span>` : "";
        const rank = item.leaderboard_rank ? `#${item.leaderboard_rank}` : "—";

        const ps = formatPatchStatus(item.patch_status);
        const patchHtml = ps
          ? `<span class="patch-tag ${ps.cls}" title="${esc(ps.raw)}">${esc(ps.label)}</span>`
          : "";

        const metaHtml = renderMetaCell(classifyHeroMeta(item, patchName));
        const counterEntry = countersIdx.get(`${sideKey}|${normHero(heroNom)}`);
        const counterHtml = renderCounterCell(counterEntry);

        const nw = hl?.nw != null ? formatNumber(hl.nw) : "—";

        let bbHtml = `<span class="muted">—</span>`;
        if (hl?.buyback_ready === true) bbHtml = `<span class="bb-pill bb-ok">BB OK</span>`;
        else if (hl?.buyback_ready === false) {
          bbHtml = hl.buyback_cd
            ? `<span class="bb-pill bb-cd">CD ${esc(hl.buyback_cd)}s</span>`
            : `<span class="bb-pill bb-no">Sin BB</span>`;
        }

        const itemsHtml = Array.isArray(hl?.key_items) && hl.key_items.length
          ? hl.key_items.map((it) => `<span class="item-chip">${esc(it)}</span>`).join("")
          : `<span class="muted">—</span>`;

        rows.push(`
          <tr>
            <td class="col-pos">${esc(item.pos ?? hl?.pos ?? "—")}</td>
            <td>${esc(item.player || "—")}${standIn}</td>
            <td class="num">${esc(rank)}</td>
            <td><span class="hero-name">${esc(heroNom)}</span>${patchHtml}</td>
            <td>${metaHtml}</td>
            <td>${counterHtml}</td>
            <td class="num col-live">${esc(hl?.lvl ?? "—")}</td>
            <td class="col-live tabular">${esc(hl?.kda ?? "—")}</td>
            <td class="num col-live">${esc(nw)}</td>
            <td class="num col-live">${esc(hl?.gpm ?? "—")}</td>
            <td class="col-live">${bbHtml}</td>
            <td class="col-live">${itemsHtml}</td>
          </tr>`);
      }
    }
    tbody.innerHTML = rows.join("");
    refreshIcons(tbody);
  }

  function renderDelayedSnapshot(payload) {
    const card = $("delayed-snap-card");
    const snap = payload?.live_state?.steam_delayed_snapshot;
    if (!snap) {
      card.classList.add("hidden");
      return;
    }
    card.classList.remove("hidden");
    $("delayed-snap-time").textContent = `Min ${snap.snapshot_game_time || "?"} (-${snap.delay_sec ?? 0}s)`;
    $("delayed-snap-warning").textContent = stripDisplayEmojis(snap.warning || "Snapshot diferido de Steam.");
    const builds = Array.isArray(snap.confirmed_builds) ? snap.confirmed_builds : [];
    $("delayed-snap-builds").innerHTML = builds.map((b) => `
      <div class="delayed-item">
        <div><strong>[${esc(b.side)} P${esc(b.pos ?? "?")}] ${esc(b.hero)}</strong> · Lvl ${esc(b.lvl)} · ${esc(b.kda)} · NW ${esc(formatNumber(b.nw))}</div>
        <div style="margin-top:4px">${(b.completed_items || []).map((it) => `<span class="item-chip">${esc(it)}</span>`).join("") || '<span class="muted">Sin ítems mayores</span>'}</div>
      </div>`).join("");
  }

  window.DotaRender = {
    $,
    esc,
    refreshIcons,
    stripDisplayEmojis,
    getTeamObj,
    getTeamName,
    formatNumber,
    formatSignedK,
    formatRelativeAge,
    formatPatchStatus,
    setBadge,
    renderExtractBanner,
    renderStatus,
    renderMarket,
    renderOverview,
    renderLiveHud,
    renderStructuresMinimap,
    renderCurvePanel,
    renderEconChart,
    renderRoster,
    getCounterDetail,
    renderDelayedSnapshot,
  };
})();
