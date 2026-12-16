(() => {
  "use strict";

  const $ = (id) => document.getElementById(id);
  const esc = (v) => String(v ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");

  function getTeamObj(payload, side) {
    const teams = Array.isArray(payload?.teams) ? payload.teams : [];
    return teams.find((t) => String(t?.side || "").toLowerCase() === side) || null;
  }

  function setBadge(id, text, cls) {
    const el = $(id);
    if (!el) return;
    el.textContent = text;
    el.className = `badge ${cls}`;
  }

  function renderExtractBanner(kind, title, detail) {
    const banner = $("extract-banner");
    const spinner = $("extract-spinner");
    const titleEl = $("extract-banner-title");
    const detailEl = $("extract-banner-detail");
    if (!banner || !spinner || !titleEl || !detailEl) return;

    if (!kind || kind === "none") {
      banner.className = "extract-banner hidden";
      spinner.classList.add("hidden");
      titleEl.textContent = "";
      detailEl.textContent = "";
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
    titleEl.textContent = String(title || "");
    detailEl.textContent = String(detail || "");
    detailEl.classList.toggle("hidden", !detail);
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
    const patchTxt = p.patch ? `${p.patch} (${p.patch_age_days ?? "?"}d · ${p.patch_regime || "?"})` : "Parche: —";
    const patchCls = p.patch_regime === "early" ? "badge-warn" : (p.patch ? "badge-ok" : "badge-muted");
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
    $("log-count").textContent = `${logs.length} líneas`;
    $("logs-box").textContent = logs.length
      ? logs.map((l) => `[${l.ts || "--:--:--"}] ${l.message || ""}`).join("\n")
      : "Sin logs aún.";
  }

  function renderMarket(cur) {
    const box = $("market-box");
    const ciego = cur?.payload_ciego;
    const mkt = cur?.contexto_privado?.resumen_cuotas_mercado;

    if (!ciego) {
      box.className = "market-box muted";
      box.textContent = "Sin datos de cuotas en memoria.";
      return;
    }
    if (cur?.read_only || !mkt || mkt.mensaje) {
      box.className = "market-box muted";
      box.textContent = cur?.read_only
        ? "JSON cargado desde historial (solo lectura): los archivos guardados son ciegos y no contienen cuotas de mercado."
        : (mkt?.mensaje || "Sin cuotas registradas para esta captura.");
      return;
    }

    const row = (titulo, left, right) =>
      `<div class="mkt-row"><div class="mkt-title">${esc(titulo)}</div><div class="mkt-vals"><span>${esc(left)}</span><span>${esc(right)}</span></div></div>`;

    const serieR = mkt.promedio_cuota_radiant != null
      ? `Rad ${mkt.promedio_cuota_radiant} (${mkt.prob_radiant ?? "—"}%)`
      : "Rad —";
    const serieD = mkt.promedio_cuota_dire != null
      ? `Dire ${mkt.promedio_cuota_dire} (${mkt.prob_dire ?? "—"}%)`
      : "Dire —";
    const mapR = mkt.promedio_cuota_mapa_radiant
      ? `Rad ${mkt.promedio_cuota_mapa_radiant} (${mkt.prob_mapa_radiant ?? "—"}%)`
      : "Rad —";
    const mapD = mkt.promedio_cuota_mapa_dire
      ? `Dire ${mkt.promedio_cuota_mapa_dire} (${mkt.prob_mapa_dire ?? "—"}%)`
      : "Dire —";

    box.className = "market-box";
    box.innerHTML = [
      row(`Serie (${mkt.formato_serie || "?"} · ${mkt.marcador_serie || "0-0"})`, serieR, serieD),
      row(`Mapa Actual (${mkt.fuente_cuota_mapa_texto || mkt.fuente_cuota_mapa || "—"})`, mapR, mapD),
      `<div class="muted" style="font-size:11px">Favorito: ${esc(mkt.favorito_del_mercado || "—")}</div>`,
    ].join("");
  }

  function renderOverview(payload) {
    const meta = payload?.meta_context || {};
    const tierBanner = $("tier-alert");
    if (meta.tier_integrity_flag === "tier_3_4_high_risk") {
      tierBanner.classList.remove("hidden");
      tierBanner.textContent = "⚠️ ALERTA INTEGRIDAD TIER 3-4: Alto riesgo de varianza / match-fixing. Exige margen mínimo +10% EV o pasa el mapa.";
    } else {
      tierBanner.classList.add("hidden");
    }

    const rad = getTeamObj(payload, "radiant");
    const dire = getTeamObj(payload, "dire");
    $("match-title").textContent = payload ? `${rad?.name || "Radiant"} vs ${dire?.name || "Dire"}` : "Esperando extracción...";
    $("match-sub").textContent = payload
      ? `${meta.tournament || "Torneo"} · ${meta.stage || "Etapa"} · ${meta.lectura_serie || ""}`
      : "Pega una URL de CyberScore o carga un JSON guardado.";

    const mode = String(meta.mode || "—");
    const modePill = $("match-mode-pill");
    modePill.textContent = mode.toUpperCase();
    modePill.className = `pill ${mode === "live" ? "pill-live" : (mode === "ended" ? "pill-warn" : "pill-muted")}`;

    const alerts = Array.isArray(payload?.stat_alerts) ? payload.stat_alerts : [];
    $("stat-alerts").innerHTML = alerts.map((a) => `<span class="alert-chip">${esc(a)}</span>`).join("");

    const maps = Array.isArray(payload?.series_maps_breakdown) ? payload.series_maps_breakdown : [];
    $("series-breakdown").innerHTML = maps.map((m) => {
      const dr = Array.isArray(m.draft_radiant) && m.draft_radiant.length ? `<div><b>Rad:</b> ${esc(m.draft_radiant.join(", "))}</div>` : "";
      const dd = Array.isArray(m.draft_dire) && m.draft_dire.length ? `<div><b>Dire:</b> ${esc(m.draft_dire.join(", "))}</div>` : "";
      return `
        <div class="map-card">
          <div class="map-card-title">Mapa ${esc(m.numero_mapa ?? "?")} · ${esc(m.estado || "—")}</div>
          <div>${esc(m.radiant_en_mapa || "Rad")} vs ${esc(m.dire_en_mapa || "Dire")} (${esc(m.marcador_kills || "0 - 0")})</div>
          <div>Ganador: <b>${esc(m.ganador_mapa || "Pendiente")}</b> ${m.duracion ? `· ${esc(m.duracion)}` : ""}</div>
          ${dr}${dd}
        </div>`;
    }).join("");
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

    $("live-clock").textContent = `${ls.game_time || "00:00"} · ${ls.phase || "live"}`;
    const k = ls.kills || {};
    const g = ls.gold_lead || {};
    const xp = ls.xp_lead || null;
    const rosh = ls.objectives?.roshan || {};
    const roshTxt = rosh.roshan_status
      ? `${rosh.roshan_status}${rosh.respawn_timer_sec ? ` (${rosh.respawn_timer_sec}s)` : ""}`
      : "—";

    const metrics = [
      { lbl: "Kills (Rad - Dire)", val: `${k.radiant ?? 0} - ${k.dire ?? 0}`, sub: ls.kills_per_min != null ? `${ls.kills_per_min} kills/min` : "" },
      { lbl: "Gold Lead", val: g.summary || `${g.radiant_diff ?? 0}`, sub: `3m: ${g.trend_3m || "—"} | 5m: ${g.trend_5m || "—"}` },
      { lbl: "XP Lead", val: xp ? (xp.summary || `${xp.radiant_diff ?? 0}`) : "Sin curva XP", sub: xp?.trend_3m ? `3m: ${xp.trend_3m}` : "" },
      { lbl: "Roshan", val: roshTxt, sub: rosh.first_roshan ? `1st: ${rosh.first_roshan}` : (g.peak_radiant || "") },
    ];
    $("live-hud-metrics").innerHTML = metrics.map((m) => `
      <div class="hud-box">
        <div class="hud-lbl">${esc(m.lbl)}</div>
        <div class="hud-val">${esc(m.val)}</div>
        <div class="hud-sub">${esc(m.sub)}</div>
      </div>`).join("");

    const str = ls.structures || {};
    const tRem = str.towers_remaining || {};
    const fmtSide = (lado, det, nTow) => det
      ? `<div class="struct-box"><b>${lado} (Torres: ${nTow ?? "?"})</b><br>TOP: ${esc(det.top)}<br>MID: ${esc(det.mid)}<br>BOT: ${esc(det.bot)}</div>`
      : `<div class="struct-box"><b>${lado}</b><br>Sin datos de estructuras</div>`;
    $("live-structures").innerHTML = fmtSide("Radiant", str.radiant, tRem.radiant) + fmtSide("Dire", str.dire, tRem.dire);

    const feedWrap = $("watcher-feed-wrap");
    const diffs = Array.isArray(watcherDiffs) ? watcherDiffs : [];
    if (diffs.length || watcherActive) {
      feedWrap.classList.remove("hidden");
      $("watcher-feed").innerHTML = diffs.length
        ? diffs.map((d) => `<li><b>[${esc(d.game_time || d.ts || "")}]</b> ${esc(d.summary)}</li>`).join("")
        : `<li class="muted">Watcher activo; esperando próximos cambios...</li>`;
    } else {
      feedWrap.classList.add("hidden");
    }
  }

  function renderRoster(payload) {
    const tbody = $("roster-tbody");
    const srcPill = $("roster-source");
    if (!payload) {
      srcPill.textContent = "—";
      tbody.innerHTML = `<tr><td colspan="10" class="muted center">Sin datos de alineación.</td></tr>`;
      return;
    }

    const heroesLive = Array.isArray(payload?.live_state?.heroes_live) ? payload.live_state.heroes_live : [];
    const liveIdx = new Map();
    for (const h of heroesLive) {
      liveIdx.set(`${String(h.side || "").toLowerCase()}|${String(h.hero || "").toLowerCase()}`, h);
    }

    srcPill.textContent = heroesLive.length ? "Live 5v5" : "Pre-Match Lineup";
    const rows = [];

    for (const [sideKey, sideLabel, rowCls] of [["radiant", "RADIANT", "side-rad"], ["dire", "DIRE", "side-dire"]]) {
      const team = getTeamObj(payload, sideKey);
      const lineup = Array.isArray(team?.lineup) ? [...team.lineup] : [];
      lineup.sort((a, b) => (a.pos ?? 9) - (b.pos ?? 9));
      rows.push(`<tr class="team-sep"><td colspan="10">${esc(sideLabel)} · ${esc(team?.name || sideLabel)}</td></tr>`);

      const sourceRows = lineup.length
        ? lineup
        : heroesLive.filter((h) => String(h.side || "").toLowerCase() === sideKey).sort((a, b) => (a.pos ?? 9) - (b.pos ?? 9));

      for (const item of sourceRows) {
        const heroNom = item.hero || "—";
        const hl = liveIdx.get(`${sideKey}|${String(heroNom).toLowerCase()}`) || (item.kda !== undefined ? item : null);
        const standIn = /suplente|stand-?in/i.test(String(item.condicion_plantilla || ""))
          ? `<span class="standin-badge">STAND-IN</span>` : "";
        const rank = item.leaderboard_rank ? `#${item.leaderboard_rank}` : "—";
        const patchSt = item.patch_status ? `<div class="muted" style="font-size:10px">${esc(item.patch_status)}</div>` : "";
        const nw = hl?.nw != null ? Number(hl.nw).toLocaleString("en-US") : "—";

        let bb = "—";
        if (hl?.buyback_ready === true) bb = "🟢";
        else if (hl?.buyback_ready === false) bb = hl.buyback_cd ? `🔴 ${hl.buyback_cd}s` : "🔴";

        const itemsHtml = Array.isArray(hl?.key_items) && hl.key_items.length
          ? hl.key_items.map((it) => `<span class="item-chip">${esc(it)}</span>`).join("")
          : `<span class="muted">—</span>`;

        rows.push(`
          <tr class="${rowCls}">
            <td>${esc(item.pos ?? hl?.pos ?? "—")}</td>
            <td>${esc(item.player || "—")}${standIn}</td>
            <td>${esc(rank)}</td>
            <td><strong>${esc(heroNom)}</strong>${patchSt}</td>
            <td>${esc(hl?.lvl ?? "—")}</td>
            <td>${esc(hl?.kda ?? "—")}</td>
            <td>${esc(nw)}</td>
            <td>${esc(hl?.gpm ?? "—")}</td>
            <td>${esc(bb)}</td>
            <td>${itemsHtml}</td>
          </tr>`);
      }
    }
    tbody.innerHTML = rows.join("");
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
    $("delayed-snap-warning").textContent = snap.warning || "Snapshot diferido de Steam.";
    const builds = Array.isArray(snap.confirmed_builds) ? snap.confirmed_builds : [];
    $("delayed-snap-builds").innerHTML = builds.map((b) => `
      <div class="delayed-item">
        <div><b>[${esc(b.side)} P${esc(b.pos ?? "?")}] ${esc(b.hero)}</b> · Lvl ${esc(b.lvl)} · ${esc(b.kda)} · NW ${esc(b.nw)}</div>
        <div style="margin-top:4px">${(b.completed_items || []).map((it) => `<span class="item-chip">${esc(it)}</span>`).join("") || '<span class="muted">Sin ítems mayores</span>'}</div>
      </div>`).join("");
  }

  window.DotaRender = {
    $,
    esc,
    getTeamObj,
    setBadge,
    renderExtractBanner,
    renderStatus,
    renderMarket,
    renderOverview,
    renderLiveHud,
    renderRoster,
    renderDelayedSnapshot,
  };
})();
