(() => {
  "use strict";

  if (!window.DotaRender) {
    throw new Error("render.js debe cargarse antes de app.js");
  }

  const {
    $, esc, refreshIcons, stripDisplayEmojis, getTeamObj, getTeamName, formatRelativeAge,
    setBadge, renderExtractBanner, renderStatus, renderMarket, renderOverview,
    renderLiveHud, renderCurvePanel, renderRoster, getCounterDetail, renderDelayedSnapshot,
  } = window.DotaRender;

  const FORBIDDEN_KEY_SUBSTRINGS = [
    "odds", "cuota", "bookmaker", "win_chance", "winchance",
    "first_blood", "firstblood", "implied", "devig", "moneyline", "favorite",
  ];
  const MAX_SHORT_FILENAME = 36;

  const appData = {
    current: null,
    status: null,
    busyExtract: false,
    activeJobId: null,
    cancelledJobIds: new Set(),
    extractStartMs: null,
    timerHandle: null,
    freshnessTimer: null,
    pollTimer: null,
    lastProgressText: "",
    lastRevision: -1,
    lastExtractedAt: null,
    lastMatchKey: null,
    lastDiffCount: -1,
    marketRevealed: false,
    autoRevealOnCopy: false,
    curveTab: "econ",
    batchFiles: [],
    hasCopiedCurrent: false,
  };

  function findForbiddenKey(obj, path = "") {
    if (!obj || typeof obj !== "object") return null;
    if (Array.isArray(obj)) {
      for (let i = 0; i < obj.length; i++) {
        const found = findForbiddenKey(obj[i], `${path}[${i}]`);
        if (found) return found;
      }
      return null;
    }
    for (const [k, v] of Object.entries(obj)) {
      const nextPath = path ? `${path}.${k}` : String(k);
      const kLow = String(k).toLowerCase();
      if (FORBIDDEN_KEY_SUBSTRINGS.some((sub) => kLow.includes(sub))) {
        return nextPath;
      }
      const found = findForbiddenKey(v, nextPath);
      if (found) return found;
    }
    return null;
  }

  function parseDecimalInput(raw) {
    const cleaned = String(raw ?? "").trim().replace(/\s+/g, "").replace(",", ".");
    if (!cleaned) return NaN;
    const n = Number(cleaned);
    return Number.isFinite(n) ? n : NaN;
  }

  function shortFilename(name) {
    const s = String(name || "payload.json");
    if (s.length <= MAX_SHORT_FILENAME) return s;
    return `${s.slice(0, 18)}...${s.slice(-15)}`;
  }

  function computeMatchKey(cur) {
    if (!cur?.payload_ciego) return null;
    const meta = cur.payload_ciego.meta_context || {};
    return [
      cur.json_filename || "",
      meta.id_numerico ?? "",
      meta.numero_mapa_actual ?? "",
      meta.titulo || "",
    ].join("|");
  }

  async function apiJson(url, opts = {}) {
    const res = await fetch(url, opts);
    let data = {};
    try { data = await res.json(); } catch { data = {}; }
    if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
    return data;
  }

  function showBanner(kind, title, detail = "", opts = {}) {
    renderExtractBanner(kind, title, detail, opts);
  }

  function showToast(kind, title, detail = "", ttlMs = 4500) {
    const stack = $("toast-stack");
    if (!stack) return;
    const toast = document.createElement("div");
    const cls = kind === "ok" ? "toast-ok" : (kind === "err" ? "toast-err" : "toast-info");
    toast.className = `toast ${cls}`;
    toast.setAttribute("role", kind === "err" ? "alert" : "status");
    const cleanTitle = stripDisplayEmojis(title);
    const cleanDetail = stripDisplayEmojis(detail);
    toast.innerHTML = `
      <div>
        <div class="toast-title">${esc(cleanTitle)}</div>
        ${cleanDetail ? `<div class="toast-detail">${esc(cleanDetail)}</div>` : ""}
      </div>
      <button type="button" class="btn-ghost btn-xs" aria-label="Cerrar notificación">
        <i data-lucide="x" class="ico ico-sm"></i>
      </button>`;
    const dismiss = () => { toast.remove(); };
    toast.querySelector("button")?.addEventListener("click", dismiss);
    stack.appendChild(toast);
    refreshIcons(toast);
    while (stack.children.length > 4) {
      stack.firstElementChild?.remove();
    }
    if (ttlMs > 0) setTimeout(dismiss, ttlMs);
  }

  function updateFreshnessPill() {
    const pill = $("freshness-pill");
    if (!pill) return;
    const hasMatch = Boolean(appData.current?.payload_ciego);
    if (!hasMatch || !appData.lastExtractedAt) {
      pill.classList.add("hidden");
      return;
    }
    const rel = formatRelativeAge(appData.lastExtractedAt);
    if (!rel) {
      pill.classList.add("hidden");
      return;
    }
    pill.classList.remove("hidden");
    pill.textContent = rel.label;
    const intervalSec = Number(appData.status?.watcher?.interval_sec || $("watch-interval")?.value || 60);
    const isLive = String(appData.current?.payload_ciego?.meta_context?.mode || "").toLowerCase() === "live";
    const isStale = isLive && !appData.current?.read_only && rel.sec > intervalSec * 1.5;
    pill.className = `pill tabular ${isStale ? "pill-warn" : "pill-muted"}`;
  }

  function setCopyStatus(msg, stateCls = "", showRevealBtn = false) {
    const el = $("copy-status");
    const revealBtn = $("btn-reveal-after-copy");
    if (el) {
      el.textContent = msg;
      el.className = `copy-status${stateCls ? ` ${stateCls}` : ""}`;
    }
    if (revealBtn) {
      const canReveal = showRevealBtn
        && !appData.marketRevealed
        && Boolean(appData.current?.contexto_privado?.resumen_cuotas_mercado)
        && !appData.current?.read_only;
      revealBtn.classList.toggle("hidden", !canReveal);
    }
  }

  function renderLoadingBanner() {
    const sec = appData.extractStartMs
      ? Math.max(0, Math.floor((Date.now() - appData.extractStartMs) / 1000))
      : 0;
    const progress = appData.lastProgressText || "Conectando con backend / Brave...";
    showBanner("loading", `Extrayendo partida (${sec}s)`, progress, { showCancel: true });
  }

  function startExtractTimer(initialElapsedSec = 0) {
    appData.extractStartMs = Date.now() - Math.max(0, Number(initialElapsedSec || 0)) * 1000;
    renderLoadingBanner();
    if (!appData.timerHandle) {
      appData.timerHandle = setInterval(renderLoadingBanner, 1000);
    }
  }

  function stopExtractTimer() {
    if (appData.timerHandle) {
      clearInterval(appData.timerHandle);
      appData.timerHandle = null;
    }
    appData.extractStartMs = null;
  }

  function schedulePoll(delayMs) {
    if (appData.pollTimer) clearTimeout(appData.pollTimer);
    appData.pollTimer = setTimeout(refreshStatus, delayMs);
  }

  function setMarketRevealed(revealed) {
    appData.marketRevealed = Boolean(revealed);
    renderMarket(appData.current, { revealed: appData.marketRevealed });
    if (appData.marketRevealed) {
      const revealBtn = $("btn-reveal-after-copy");
      if (revealBtn) revealBtn.classList.add("hidden");
    }
  }

  function updateCalculator() {
    const payload = appData.current?.payload_ciego;
    const isTierRisk = payload?.meta_context?.tier_integrity_flag === "tier_3_4_high_risk";

    const pill = $("ev-tier-pill");
    pill.textContent = isTierRisk ? "Tier 3-4 (+10% min)" : "Standard (+5% min)";
    pill.className = `pill ${isTierRisk ? "pill-err" : "pill-muted"}`;

    const radTeam = getTeamObj(payload, "radiant");
    const direTeam = getTeamObj(payload, "dire");
    const radName = getTeamName(radTeam, "");
    const direName = getTeamName(direTeam, "");
    const selSide = $("calc-side");
    const prevSide = selSide.value || "radiant";
    selSide.options[0].textContent = radName ? `Radiant · ${radName}` : "Radiant";
    selSide.options[1].textContent = direName ? `Dire · ${direName}` : "Dire";
    selSide.value = prevSide;

    const selectedLabel = prevSide === "dire"
      ? (direName ? `DIRE (${direName})` : "DIRE")
      : (radName ? `RADIANT (${radName})` : "RADIANT");

    const probRaw = String($("calc-prob").value ?? "").trim();
    const oddsRaw = String($("calc-odds").value ?? "").trim();
    const probPct = parseDecimalInput(probRaw);
    const odds = parseDecimalInput(oddsRaw);
    const bankroll = Math.max(0, parseDecimalInput($("calc-bankroll").value) || 0);
    const kellyFrac = parseDecimalInput($("calc-kelly").value) || 0.25;

    try {
      if (bankroll > 0) localStorage.setItem("dota_v2_bankroll", String(bankroll));
      localStorage.setItem("dota_v2_kelly", String(kellyFrac));
    } catch { /* ignore */ }

    const resEl = $("calc-results");
    if (!probRaw || !oddsRaw) {
      resEl.innerHTML = `<div class="calc-empty">Ingresa probabilidad estimada (%) y ratio de referencia para evaluar valor.</div>`;
      return;
    }

    if (!Number.isFinite(probPct) || probPct <= 0 || probPct >= 100 || !Number.isFinite(odds) || odds <= 1.0) {
      resEl.innerHTML = `<div class="calc-empty">Valores fuera de rango: usa prob. 1-99% y ratio mayor a 1.00 (punto o coma decimal).</div>`;
      return;
    }

    const p = probPct / 100.0;
    const fair = 1.0 / p;
    const minEv5 = fair * 1.05;
    const minEv10 = fair * 1.10;
    const ev = p * odds - 1.0;
    const evPct = ev * 100.0;

    const b = odds - 1.0;
    const rawKelly = b > 0 ? ((p * b - (1.0 - p)) / b) : 0;
    const calcStakeFrac = Math.max(0, rawKelly * kellyFrac);

    let sigText = `NO VALOR · ${selectedLabel}`;
    let sigCls = "sig-no";
    let blocked = true;

    if (isTierRisk) {
      if (ev >= 0.10) {
        sigText = `SEÑAL FAVORABLE (TIER 3-4 OK) · ${selectedLabel}`;
        sigCls = "sig-go";
        blocked = false;
      } else if (ev > 0) {
        sigText = `FRENO TIER 3-4 (< +10% EV) · ${selectedLabel}`;
        sigCls = "sig-no";
        blocked = true;
      }
    } else if (ev >= 0.05) {
      sigText = `SEÑAL FAVORABLE · ${selectedLabel}`;
      sigCls = "sig-go";
      blocked = false;
    } else if (ev > 0) {
      sigText = `MARGEN BAJO (< +5% EV) · ${selectedLabel}`;
      sigCls = "sig-low";
      blocked = true;
    }

    const stakeText = blocked
      ? "0.00 (BLOQUEADO)"
      : `${(calcStakeFrac * 100).toFixed(2)}% · ${(bankroll * calcStakeFrac).toFixed(2)}`;

    resEl.innerHTML = `
      <div class="calc-row"><span>Ratio justo</span><strong>${fair.toFixed(3)}</strong></div>
      <div class="calc-row"><span>Mínimo +5% EV</span><strong>${minEv5.toFixed(3)}</strong></div>
      <div class="calc-row ${isTierRisk ? "is-threshold" : ""}">
        <span>Mínimo +10% EV${isTierRisk ? " (requerido)" : ""}</span><strong>${minEv10.toFixed(3)}</strong>
      </div>
      <div class="calc-row"><span>Valor esperado (%)</span><strong>${evPct >= 0 ? "+" : ""}${evPct.toFixed(2)}%</strong></div>
      <div class="calc-row ${blocked ? "is-blocked" : ""}"><span>Ponderación Kelly (${kellyFrac.toFixed(2)}x)</span><strong>${stakeText}</strong></div>
      <div class="calc-signal ${sigCls}">${esc(sigText)}</div>
    `;
  }

  function renderBatchSwitcher(files) {
    const wrap = $("batch-switcher");
    if (!wrap) return;
    if (!Array.isArray(files) || files.length <= 1) {
      wrap.classList.add("hidden");
      wrap.innerHTML = "";
      return;
    }
    wrap.classList.remove("hidden");
    const activeFn = appData.current?.json_filename || "";
    wrap.innerHTML = `<span class="sub-caption">Lote:</span>` + files.map((f) => `
      <button type="button" class="btn btn-xs ${f === activeFn ? "btn-pri" : "btn-sec"}" data-batch-file="${esc(f)}" title="${esc(f)}">
        ${esc(shortFilename(f))}
      </button>`).join("");
  }

  function renderCurrent(cur) {
    const prevKey = appData.lastMatchKey;
    appData.current = cur;
    const payload = cur?.payload_ciego || null;
    const nextKey = computeMatchKey(cur);
    const matchChanged = Boolean(nextKey !== prevKey);

    appData.lastExtractedAt = cur?.extracted_at_utc || (payload ? new Date().toISOString() : null);
    appData.lastDiffCount = Array.isArray(cur?.watcher_diffs) ? cur.watcher_diffs.length : 0;

    const hasPayload = Boolean(payload);
    $("btn-copy-json").disabled = !hasPayload;
    $("btn-copy-open-gemini").disabled = !hasPayload;
    $("btn-view-json").disabled = !hasPayload;
    $("btn-download-json").disabled = !hasPayload;

    const filePill = $("file-pill");
    const fn = cur?.json_filename || "Sin captura";
    filePill.textContent = fn;
    filePill.title = fn;

    if (matchChanged) {
      appData.lastMatchKey = nextKey;
      appData.hasCopiedCurrent = false;
      appData.marketRevealed = false;
      if (!payload?.draft_meta?.power_curve && !payload?.draft_power_curve) {
        appData.curveTab = "econ";
      }
      $("calc-prob").value = "";
      $("calc-odds").value = "";
      setCopyStatus(
        hasPayload ? `Pendiente de copiar · ${shortFilename(fn)}` : "Sin payload cargado.",
        hasPayload ? "is-warn" : "",
        false
      );
    }

    renderMarket(cur, { revealed: appData.marketRevealed });
    renderOverview(payload, { readOnly: Boolean(cur?.read_only) });
    renderLiveHud(payload, cur?.watcher_diffs, Boolean(appData.status?.watcher?.activo));
    try {
      renderCurvePanel(payload, { activeTab: appData.curveTab });
    } catch (err) {
      console.error("Error renderizando curva:", err);
    }
    renderRoster(payload);
    renderDelayedSnapshot(payload);
    renderBatchSwitcher(appData.batchFiles);
    updateFreshnessPill();
    updateCalculator();
  }

  async function refreshRecentFiles() {
    try {
      const data = await apiJson("/api/matches/recent");
      const files = Array.isArray(data?.files) ? data.files : [];
      const list = $("recent-list");
      list.innerHTML = files.length
        ? files.map((f) => `
          <li class="recent-item">
            <span title="${esc(f.modified_at_utc)}">${esc(f.filename)}</span>
            <button class="btn btn-sec btn-xs" type="button" data-load-file="${esc(f.filename)}">Cargar</button>
          </li>`).join("")
        : `<li class="muted">No hay JSONs guardados aún.</li>`;
    } catch (err) {
      $("recent-list").innerHTML = `<li class="muted">Error: ${esc(err.message)}</li>`;
    }
  }

  async function loadSavedMatch(fn) {
    try {
      const cur = await apiJson(`/api/matches/load/${encodeURIComponent(fn)}`);
      renderCurrent(cur);
      showToast("info", `Historial cargado (solo lectura): ${shortFilename(fn)}`, "Los archivos en disco son ciegos y no contienen referencias externas.");
      schedulePoll(300);
    } catch (err) {
      showToast("err", `Error cargando ${shortFilename(fn)}`, err.message, 6000);
    }
  }

  async function verifyAndCopyPayload({ openGemini = false } = {}) {
    const payload = appData.current?.payload_ciego;
    if (!payload) return false;

    const offendingKey = findForbiddenKey(payload);
    if (offendingKey) {
      const msg = `Bloqueado: clave prohibida detectada (${offendingKey}). No se copió ni se abrió Gemini.`;
      setCopyStatus(msg, "is-err", false);
      showBanner("err", "Seguridad JSON ciego: copiado bloqueado", `Se detectó la clave prohibida "${offendingKey}".`);
      showToast("err", "Copiado bloqueado", `Clave prohibida: ${offendingKey}`, 7000);
      return false;
    }

    const jsonText = JSON.stringify(payload, null, 2);
    try {
      await navigator.clipboard.writeText(jsonText);
      const shortFn = shortFilename(appData.current?.json_filename || "payload.json");
      appData.hasCopiedCurrent = true;
      setCopyStatus(`Copiado (${shortFn}) · 0 refs. externas`, "is-ok", true);
      showToast("ok", "JSON ciego copiado", `${shortFn} · verificado sin referencias externas`);

      if (appData.autoRevealOnCopy && !appData.marketRevealed && !appData.current?.read_only) {
        setMarketRevealed(true);
      }
      if (openGemini) {
        window.open("https://gemini.google.com/app", "_blank", "noopener,noreferrer");
      }
      return true;
    } catch (err) {
      setCopyStatus(`No se pudo copiar (${err.message}). Usa Ver y el botón Copiar.`, "is-err", false);
      showToast("err", "No se pudo acceder al portapapeles", err.message, 6000);
      return false;
    }
  }

  function verifyAndDownloadPayload() {
    const payload = appData.current?.payload_ciego;
    if (!payload) return;
    const offendingKey = findForbiddenKey(payload);
    if (offendingKey) {
      const msg = `Descarga bloqueada: clave prohibida detectada (${offendingKey}).`;
      setCopyStatus(msg, "is-err", false);
      showBanner("err", "Seguridad JSON ciego: descarga bloqueada", `Se detectó la clave prohibida "${offendingKey}".`);
      showToast("err", "Descarga bloqueada", `Clave prohibida: ${offendingKey}`, 7000);
      return;
    }

    const blob = new Blob([JSON.stringify(payload, null, 2)], { type: "application/json" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = appData.current?.json_filename || "analisis_dota_ciego.json";
    a.click();
    URL.revokeObjectURL(url);
    showToast("ok", "Descarga iniciada", shortFilename(a.download));
  }

  async function refreshStatus() {
    let nextDelay = 2500;
    try {
      const st = await apiJson("/api/status");
      appData.status = st;
      const ext = st?.extraccion || {};
      const enCurso = Boolean(ext.en_curso || st?.extraccion_en_curso);
      const isCancelledJob = Boolean(ext.job_id && appData.cancelledJobIds.has(ext.job_id));

      if (enCurso && !isCancelledJob) {
        appData.busyExtract = true;
        if (ext.job_id) appData.activeJobId = ext.job_id;
        const logs = Array.isArray(st?.logs) ? st.logs : [];
        const fallbackLog = logs.length ? logs[logs.length - 1].message : "";
        appData.lastProgressText = stripDisplayEmojis(ext.ultimo_progreso || fallbackLog || appData.lastProgressText);
        if (!appData.timerHandle) {
          startExtractTimer(ext.elapsed_sec || 0);
        } else {
          renderLoadingBanner();
        }
        nextDelay = 1500;
      } else if (appData.busyExtract || (appData.activeJobId && ext.job_id === appData.activeJobId)) {
        appData.busyExtract = false;
        const completedJobId = appData.activeJobId;
        appData.activeJobId = null;
        stopExtractTimer();
        const errMsg = ext.ultimo_error || st?.ultimo_error_extraccion;
        if (errMsg && !isCancelledJob) {
          showBanner("err", "Error al extraer partida", errMsg);
        } else if ((completedJobId || ext.resumen_ultimo) && !isCancelledJob) {
          const r = ext.resumen_ultimo || {};
          const detail = r.filename ? `Guardado: ${r.filename}${r.watch_started ? " · Watch activo" : ""}` : "Captura completada";
          showBanner("ok", `Extraído: ${r.title || "Partida"} (${r.mode || "ok"}, ${r.game_time || "—"})`, detail);
          await refreshRecentFiles();
        }
      }

      renderStatus(st, appData.busyExtract);
      updateFreshnessPill();

      const rev = typeof st?.revision === "number" ? st.revision : -1;
      if (rev !== appData.lastRevision) {
        const cur = await apiJson("/api/current");
        appData.lastRevision = rev;
        renderCurrent(cur);
      }

      if (st?.watcher?.activo && nextDelay > 1500) nextDelay = 1500;
    } catch (err) {
      setBadge("badge-brave", "API: Desconectada", "badge-err");
      if (!appData.busyExtract) {
        showBanner("err", "Error comunicando con el servidor", `${err.message}. Verifica que ${window.location.host} siga activo.`);
      }
    } finally {
      schedulePoll(nextDelay);
    }
  }

  async function runExtract(autoWatch) {
    try {
      if (appData.busyExtract) return;
      const input = ($("input-urls")?.value || "").trim();
      const interval = Number($("watch-interval")?.value || 60);
      if (!input) {
        showBanner("err", "Falta URL de CyberScore", "Pega al menos una URL válida antes de extraer.");
        $("input-urls")?.focus();
        return;
      }

      appData.busyExtract = true;
      appData.batchFiles = [];
      appData.lastProgressText = autoWatch
        ? `Enviando solicitud (Watch cada ${interval}s)...`
        : "Enviando solicitud al backend...";
      renderStatus(appData.status || {}, true);
      startExtractTimer(0);

      const res = await apiJson("/api/extract", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ input_text: input, auto_watch: autoWatch, watch_interval_sec: interval }),
      });

      if (res.accepted && res.job_id) {
        appData.activeJobId = res.job_id;
        appData.lastProgressText = "En cola / ejecutando en Brave...";
        renderLoadingBanner();
        schedulePoll(350);
        return;
      }

      appData.busyExtract = false;
      stopExtractTimer();
      if (Array.isArray(res.files) && res.files.length > 1) {
        appData.batchFiles = res.files;
      }
      if (res.current) renderCurrent(res.current);
      await refreshRecentFiles();
      const r = res.resumen || {};
      showBanner("ok", `Extraído: ${r.title || "Partida"} (${r.mode || "ok"}, ${r.game_time || "—"})`, `Archivo(s): ${res.count || 1}`);
      schedulePoll(1500);
    } catch (err) {
      appData.busyExtract = false;
      appData.activeJobId = null;
      stopExtractTimer();
      renderStatus(appData.status || {}, false);
      showBanner("err", "No se pudo iniciar la extracción", err.message);
    }
  }

  function openCounterPopover(anchorEl, detail) {
    const pop = $("counter-popover");
    const titleEl = $("counter-popover-title");
    const bodyEl = $("counter-popover-body");
    if (!pop || !titleEl || !bodyEl || !detail) return;

    titleEl.textContent = `${detail.hero} (${detail.side})`;
    const parts = [];

    if (detail.counteredBy.length) {
      parts.push(`<div>
        <div class="cp-sec-title">Counters en contra (${detail.counteredBy.length})</div>
        ${detail.counteredBy.map((c) => `
          <div class="cp-row">
            <span class="cp-hero">${esc(c.hero)}</span>
            <span class="cp-stat is-neg">${Number.isFinite(c.synergy) ? `+${c.synergy.toFixed(2)} pp` : "—"}${c.winrate != null ? ` · WR ${c.winrate.toFixed(1)}%` : ""}${c.matches != null ? ` · n=${c.matches}` : ""}</span>
          </div>`).join("")}
      </div>`);
    } else {
      parts.push(`<div class="cp-sec-title" style="color:#4ade80">Sin counters notables confirmados en este mapa.</div>`);
    }

    if (detail.countersTo.length) {
      parts.push(`<div>
        <div class="cp-sec-title">Tiene ventaja contra (${detail.countersTo.length})</div>
        ${detail.countersTo.map((c) => `
          <div class="cp-row">
            <span class="cp-hero">${esc(c.hero)}</span>
            <span class="cp-stat is-pos">${Number.isFinite(c.synergy) ? `+${c.synergy.toFixed(2)} pp` : "—"}${c.winrate != null ? ` · WR ${c.winrate.toFixed(1)}%` : ""}${c.matches != null ? ` · n=${c.matches}` : ""}</span>
          </div>`).join("")}
      </div>`);
    }

    if (detail.synergies.length) {
      parts.push(`<div>
        <div class="cp-sec-title">Sinergias en equipo (${detail.synergies.length})</div>
        ${detail.synergies.map((s) => `
          <div class="cp-row">
            <span class="cp-hero">${esc((s.heroes || []).join(" + "))}</span>
            <span class="cp-stat is-syn">${s.synergy != null ? `+${Number(s.synergy).toFixed(2)} pp` : "—"}${s.winrate != null ? ` · WR ${Number(s.winrate).toFixed(1)}%` : ""}</span>
          </div>`).join("")}
      </div>`);
    }

    if (detail.caveat) {
      parts.push(`<div class="cp-caveat">${esc(detail.caveat)}</div>`);
    }

    bodyEl.innerHTML = parts.join("");
    pop.classList.remove("hidden");

    const rect = anchorEl.getBoundingClientRect();
    const popRect = pop.getBoundingClientRect();
    let left = rect.left;
    let top = rect.bottom + 6;
    if (left + popRect.width > window.innerWidth - 12) {
      left = Math.max(12, window.innerWidth - popRect.width - 12);
    }
    if (top + popRect.height > window.innerHeight - 12) {
      top = Math.max(12, rect.top - popRect.height - 6);
    }
    pop.style.left = `${left}px`;
    pop.style.top = `${top}px`;
  }

  function closeMenusAndPopovers() {
    const sysMenu = $("system-menu");
    if (sysMenu) sysMenu.open = false;
    const pop = $("shortcuts-popover");
    const btn = $("btn-shortcuts-help");
    if (pop) pop.classList.add("hidden");
    if (btn) btn.setAttribute("aria-expanded", "false");
    const cPop = $("counter-popover");
    if (cPop) cPop.classList.add("hidden");
  }

  function bindEvents() {
    $("extract-form").addEventListener("submit", (ev) => {
      ev.preventDefault();
      runExtract(false);
    });

    $("input-urls").addEventListener("keydown", (ev) => {
      if (ev.key === "Enter" && ev.ctrlKey) {
        ev.preventDefault();
        runExtract(true);
      } else if (ev.key === "Enter" && !ev.shiftKey && !ev.ctrlKey && !ev.altKey && !ev.metaKey) {
        ev.preventDefault();
        runExtract(false);
      }
    });

    $("btn-watch-start").addEventListener("click", () => runExtract(true));

    $("btn-watch-stop").addEventListener("click", async () => {
      try {
        await apiJson("/api/watch/stop", { method: "POST" });
        showToast("info", "Watcher detenido", "El seguimiento automático en vivo fue detenido.");
        schedulePoll(150);
      } catch (err) {
        showToast("err", "Error deteniendo Watcher", err.message, 6000);
      }
    });

    $("btn-extract-cancel").addEventListener("click", () => {
      if (appData.activeJobId) appData.cancelledJobIds.add(appData.activeJobId);
      appData.busyExtract = false;
      appData.activeJobId = null;
      stopExtractTimer();
      renderStatus(appData.status || {}, false);
      showBanner("info", "Espera cancelada en interfaz", "No hay endpoint de aborto en backend; la tarea en Brave podría terminar en segundo plano.");
    });

    $("btn-banner-close").addEventListener("click", () => {
      renderExtractBanner("none");
    });

    $("btn-reload-meta").addEventListener("click", async () => {
      const btn = $("btn-reload-meta");
      closeMenusAndPopovers();
      btn.disabled = true;
      showToast("info", "Recargando meta...", "Consultando Valve / Stratz / OpenDota");
      try {
        const res = await apiJson("/api/meta/reload", { method: "POST" });
        showToast("ok", "Meta actualizada", `${res.heroes_immortal} héroes Immortal · ${res.heroes_pro} Pro`);
        schedulePoll(150);
      } catch (err) {
        showToast("err", "Error recargando meta", err.message, 6000);
      } finally {
        btn.disabled = false;
      }
    });

    $("btn-restart-brave").addEventListener("click", async () => {
      const btn = $("btn-restart-brave");
      closeMenusAndPopovers();
      if (appData.busyExtract && !window.confirm("Hay una extracción activa. ¿Reiniciar Brave de todas formas?")) {
        return;
      }
      btn.disabled = true;
      showToast("info", "Reiniciando Brave...", "Reconectando puerto debug");
      try {
        const res = await apiJson("/api/brave/restart", { method: "POST" });
        showToast(
          res.ok ? "ok" : "err",
          res.ok ? "Brave reiniciado y conectado" : "Brave reiniciado pero aún no responde",
          `Puerto ${res.puerto ?? 9222}`
        );
        schedulePoll(150);
      } catch (err) {
        showToast("err", "Error reiniciando Brave", err.message, 6000);
      } finally {
        btn.disabled = false;
      }
    });

    const openDebugRaw = async () => {
      closeMenusAndPopovers();
      try {
        const res = await apiJson("/api/debug/raw");
        $("modal-title").textContent = "Debug Raw (Claves CyberScore)";
        $("modal-pre").textContent = res.available ? JSON.stringify(res.summary, null, 2) : "No hay partida cruda en memoria.";
        $("modal-viewer").showModal();
      } catch (err) {
        showToast("err", "Error en Debug Raw", err.message, 6000);
      }
    };
    $("btn-debug-raw").addEventListener("click", openDebugRaw);
    $("btn-debug-raw-drawer").addEventListener("click", openDebugRaw);

    $("btn-history-jump").addEventListener("click", () => {
      $("bottom-details").open = true;
      $("bottom-panel").scrollIntoView({ behavior: "smooth" });
      refreshRecentFiles();
    });

    $("btn-refresh-recent").addEventListener("click", refreshRecentFiles);

    $("recent-list").addEventListener("click", (ev) => {
      const btn = ev.target.closest("[data-load-file]");
      if (!btn) return;
      loadSavedMatch(btn.getAttribute("data-load-file"));
    });

    $("batch-switcher").addEventListener("click", (ev) => {
      const btn = ev.target.closest("[data-batch-file]");
      if (!btn) return;
      loadSavedMatch(btn.getAttribute("data-batch-file"));
    });

    $("btn-copy-json").addEventListener("click", () => verifyAndCopyPayload({ openGemini: false }));
    $("btn-copy-open-gemini").addEventListener("click", () => verifyAndCopyPayload({ openGemini: true }));

    $("btn-open-gemini").addEventListener("click", () => {
      window.open("https://gemini.google.com/app", "_blank", "noopener,noreferrer");
    });

    $("btn-view-json").addEventListener("click", () => {
      const payload = appData.current?.payload_ciego;
      if (!payload) return;
      $("modal-title").textContent = `JSON ciego · ${appData.current?.json_filename || "payload"}`;
      $("modal-pre").textContent = JSON.stringify(payload, null, 2);
      $("modal-viewer").showModal();
    });

    $("btn-download-json").addEventListener("click", verifyAndDownloadPayload);

    const openAnalysisFolder = async () => {
      try {
        const res = await apiJson("/api/folder/open", { method: "POST" });
        showToast("info", "Carpeta de JSONs abierta", res.path || "analisis/");
      } catch (err) {
        showToast("err", "No se pudo abrir la carpeta", err.message, 6000);
      }
    };
    $("btn-open-folder").addEventListener("click", openAnalysisFolder);
    $("btn-open-folder-recent").addEventListener("click", openAnalysisFolder);

    // Anti-anchoring market controls
    $("btn-toggle-market").addEventListener("click", () => setMarketRevealed(!appData.marketRevealed));
    $("btn-reveal-market").addEventListener("click", () => setMarketRevealed(true));
    $("btn-reveal-after-copy").addEventListener("click", () => setMarketRevealed(true));

    $("chk-auto-reveal").addEventListener("change", (ev) => {
      appData.autoRevealOnCopy = Boolean(ev.target.checked);
      try { localStorage.setItem("dota_v2_auto_reveal", appData.autoRevealOnCopy ? "1" : "0"); } catch { /* ignore */ }
    });

    $("market-box").addEventListener("click", (ev) => {
      const btn = ev.target.closest("[data-fill-odds]");
      if (!btn) return;
      const side = btn.getAttribute("data-fill-side");
      const odd = btn.getAttribute("data-fill-odds");
      if (side) $("calc-side").value = side;
      if (odd) $("calc-odds").value = odd;
      updateCalculator();
      showToast("info", "Referencia cargada en el modelo", `${side === "dire" ? "Dire" : "Radiant"} @ ${odd}`);
      if (!String($("calc-prob").value || "").trim()) {
        $("calc-prob").focus();
      }
    });

    // Curve tabs
    $("tab-curve-econ").addEventListener("click", () => {
      appData.curveTab = "econ";
      renderCurvePanel(appData.current?.payload_ciego || null, { activeTab: "econ" });
    });
    $("tab-curve-draft").addEventListener("click", () => {
      appData.curveTab = "draft";
      renderCurvePanel(appData.current?.payload_ciego || null, { activeTab: "draft" });
    });

    // Counter detail popover
    $("roster-tbody").addEventListener("click", (ev) => {
      const btn = ev.target.closest("[data-counter-key]");
      if (!btn) return;
      ev.stopPropagation();
      const detail = getCounterDetail(btn.getAttribute("data-counter-key"));
      if (detail) openCounterPopover(btn, detail);
    });
    $("btn-counter-pop-close").addEventListener("click", () => {
      $("counter-popover").classList.add("hidden");
    });

    // Shortcuts popover
    $("btn-shortcuts-help").addEventListener("click", (ev) => {
      ev.stopPropagation();
      const pop = $("shortcuts-popover");
      const isOpen = !pop.classList.contains("hidden");
      closeMenusAndPopovers();
      if (!isOpen) {
        pop.classList.remove("hidden");
        $("btn-shortcuts-help").setAttribute("aria-expanded", "true");
      }
    });
    $("btn-shortcuts-close").addEventListener("click", closeMenusAndPopovers);

    document.addEventListener("click", (ev) => {
      const sysMenu = $("system-menu");
      if (sysMenu?.open && !sysMenu.contains(ev.target)) sysMenu.open = false;
      const pop = $("shortcuts-popover");
      const helpBtn = $("btn-shortcuts-help");
      if (pop && !pop.classList.contains("hidden") && !pop.contains(ev.target) && !helpBtn.contains(ev.target)) {
        pop.classList.add("hidden");
        helpBtn.setAttribute("aria-expanded", "false");
      }
      const cPop = $("counter-popover");
      if (cPop && !cPop.classList.contains("hidden") && !cPop.contains(ev.target) && !ev.target.closest("[data-counter-key]")) {
        cPop.classList.add("hidden");
      }
    });

    // Modal viewer
    $("modal-close").addEventListener("click", () => $("modal-viewer").close());
    $("modal-viewer").addEventListener("click", (ev) => {
      if (ev.target === $("modal-viewer")) $("modal-viewer").close();
    });
    $("btn-modal-copy").addEventListener("click", async () => {
      const text = $("modal-pre").textContent || "";
      if (!text) return;
      try {
        await navigator.clipboard.writeText(text);
        showToast("ok", "Contenido copiado del inspector");
      } catch (err) {
        const range = document.createRange();
        range.selectNodeContents($("modal-pre"));
        const sel = window.getSelection();
        sel?.removeAllRanges();
        sel?.addRange(range);
        showToast("info", "Texto seleccionado", "Pulsa Ctrl+C para copiar.");
      }
    });

    $("btn-shutdown").addEventListener("click", async () => {
      closeMenusAndPopovers();
      if (!window.confirm("¿Apagar el servidor local de IA DOTA v2?")) return;
      try {
        await apiJson("/api/shutdown", { method: "POST" });
        if (appData.pollTimer) clearTimeout(appData.pollTimer);
        stopExtractTimer();
        setBadge("badge-brave", "Servidor: Apagado", "badge-muted");
        showBanner("info", "Servidor IA DOTA v2 apagado", "Ya puedes cerrar esta pestaña.");
      } catch (err) {
        showBanner("err", "No se pudo apagar el servidor", err.message);
      }
    });

    for (const id of ["calc-side", "calc-prob", "calc-odds", "calc-bankroll", "calc-kelly"]) {
      $(id).addEventListener("input", updateCalculator);
      $(id).addEventListener("change", updateCalculator);
    }

    // Global keyboard shortcuts
    document.addEventListener("keydown", (ev) => {
      if (ev.key === "Escape") {
        closeMenusAndPopovers();
        return;
      }
      const tag = String(ev.target?.tagName || "").toLowerCase();
      const inField = tag === "input" || tag === "textarea" || tag === "select";

      if (ev.key === "/" && !inField && !ev.ctrlKey && !ev.altKey && !ev.metaKey) {
        ev.preventDefault();
        $("input-urls")?.focus();
        return;
      }
      if (!ev.altKey || ev.ctrlKey || ev.metaKey) return;
      const k = ev.key.toLowerCase();
      if (k === "c") {
        ev.preventDefault();
        if (!$("btn-copy-json").disabled) verifyAndCopyPayload({ openGemini: false });
      } else if (k === "g") {
        ev.preventDefault();
        window.open("https://gemini.google.com/app", "_blank", "noopener,noreferrer");
      } else if (k === "r") {
        ev.preventDefault();
        setMarketRevealed(!appData.marketRevealed);
      } else if (k === "p") {
        ev.preventDefault();
        $("calc-prob")?.focus();
      }
    });
  }

  function init() {
    try {
      const savedBank = localStorage.getItem("dota_v2_bankroll");
      const savedKelly = localStorage.getItem("dota_v2_kelly");
      const savedAutoReveal = localStorage.getItem("dota_v2_auto_reveal");
      if (savedBank) $("calc-bankroll").value = savedBank;
      if (savedKelly) $("calc-kelly").value = savedKelly;
      if (savedAutoReveal === "1") {
        appData.autoRevealOnCopy = true;
        $("chk-auto-reveal").checked = true;
      }
    } catch { /* ignore */ }

    refreshIcons();
    bindEvents();
    setMarketRevealed(false);
    renderCurvePanel(null, { activeTab: appData.curveTab });
    updateCalculator();
    refreshStatus();
    refreshRecentFiles();
    if (!appData.freshnessTimer) {
      appData.freshnessTimer = setInterval(updateFreshnessPill, 1000);
    }
  }

  document.addEventListener("DOMContentLoaded", init);
})();
