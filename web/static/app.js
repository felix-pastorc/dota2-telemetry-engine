(() => {
  "use strict";

  if (!window.DotaRender) {
    throw new Error("render.js debe cargarse antes de app.js");
  }

  const {
    $, esc, getTeamObj, setBadge, renderExtractBanner,
    renderStatus, renderMarket, renderOverview, renderLiveHud, renderRoster, renderDelayedSnapshot,
  } = window.DotaRender;

  const FORBIDDEN_KEYS = new Set(["odds", "cuota", "cuotas", "bookmaker", "win_chance", "first_blood"]);

  const appData = {
    current: null,
    status: null,
    busyExtract: false,
    activeJobId: null,
    extractStartMs: null,
    timerHandle: null,
    pollTimer: null,
    lastProgressText: "",
    lastRevision: -1,
    lastExtractedAt: null,
    lastDiffCount: -1,
  };

  function hasForbiddenKey(obj) {
    if (!obj || typeof obj !== "object") return false;
    if (Array.isArray(obj)) return obj.some(hasForbiddenKey);
    for (const [k, v] of Object.entries(obj)) {
      if (FORBIDDEN_KEYS.has(String(k).toLowerCase())) return true;
      if (hasForbiddenKey(v)) return true;
    }
    return false;
  }

  async function apiJson(url, opts = {}) {
    const res = await fetch(url, opts);
    let data = {};
    try { data = await res.json(); } catch { data = {}; }
    if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
    return data;
  }

  function showBanner(kind, title, detail = "") {
    renderExtractBanner(kind, title, detail);
  }

  function renderLoadingBanner() {
    const sec = appData.extractStartMs
      ? Math.max(0, Math.floor((Date.now() - appData.extractStartMs) / 1000))
      : 0;
    const progress = appData.lastProgressText || "Conectando con backend / Brave...";
    showBanner("loading", `⏳ Extrayendo partida... (${sec}s)`, progress);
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

  function updateCalculator() {
    const payload = appData.current?.payload_ciego;
    const isTierRisk = payload?.meta_context?.tier_integrity_flag === "tier_3_4_high_risk";

    const pill = $("ev-tier-pill");
    pill.textContent = isTierRisk ? "TIER 3-4 (+10% min)" : "Standard (+5% min)";
    pill.className = `pill ${isTierRisk ? "pill-err" : "pill-muted"}`;

    const radTeam = getTeamObj(payload, "radiant");
    const direTeam = getTeamObj(payload, "dire");
    const selSide = $("calc-side");
    const prevSide = selSide.value || "radiant";
    selSide.options[0].textContent = radTeam?.name ? `Radiant · ${radTeam.name}` : "Radiant";
    selSide.options[1].textContent = direTeam?.name ? `Dire · ${direTeam.name}` : "Dire";
    selSide.value = prevSide;

    const probPct = parseFloat($("calc-prob").value);
    const odds = parseFloat($("calc-odds").value);
    const bankroll = Math.max(0, parseFloat($("calc-bankroll").value) || 0);
    const kellyFrac = parseFloat($("calc-kelly").value) || 0.25;

    try {
      localStorage.setItem("dota_v2_bankroll", String(bankroll || 1000));
      localStorage.setItem("dota_v2_kelly", String(kellyFrac));
    } catch { /* ignore */ }

    const resEl = $("calc-results");
    if (!Number.isFinite(probPct) || probPct <= 0 || probPct >= 100 || !Number.isFinite(odds) || odds <= 1.0) {
      resEl.innerHTML = `<div class="muted">Ingresa probabilidad (1-99%) y cuota (&gt; 1.00).</div>`;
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
    const stakeFrac = Math.max(0, rawKelly * kellyFrac);
    const stakePct = stakeFrac * 100.0;
    const stakeAmt = bankroll * stakeFrac;

    let sigText = "NO VALOR";
    let sigCls = "sig-no";
    if (isTierRisk) {
      if (ev >= 0.10) { sigText = "ENTRAR +EV (TIER 3-4 OK)"; sigCls = "sig-go"; }
      else if (ev > 0) { sigText = "FRENO TIER 3-4 (< +10% EV)"; }
    } else if (ev >= 0.05) {
      sigText = "ENTRAR +EV";
      sigCls = "sig-go";
    } else if (ev > 0) {
      sigText = "MARGEN BAJO (< +5% EV)";
      sigCls = "sig-low";
    }

    resEl.innerHTML = `
      <div class="calc-row"><span>Cuota Justa</span><strong>${fair.toFixed(3)}</strong></div>
      <div class="calc-row"><span>Mínimo +5% EV</span><strong>${minEv5.toFixed(3)}</strong></div>
      <div class="calc-row" style="${isTierRisk ? "color:var(--amber);font-weight:700" : ""}">
        <span>Mínimo +10% EV ${isTierRisk ? "★" : ""}</span><strong>${minEv10.toFixed(3)}</strong>
      </div>
      <div class="calc-row"><span>EV % Actual</span><strong>${evPct >= 0 ? "+" : ""}${evPct.toFixed(2)}%</strong></div>
      <div class="calc-row"><span>Stake Kelly (${kellyFrac}x)</span><strong>${stakePct.toFixed(2)}% · ${stakeAmt.toFixed(2)}</strong></div>
      <div class="calc-signal ${sigCls}">${sigText}</div>
    `;
  }

  function renderCurrent(cur) {
    appData.current = cur;
    const payload = cur?.payload_ciego || null;
    appData.lastExtractedAt = cur?.extracted_at_utc || null;
    appData.lastDiffCount = Array.isArray(cur?.watcher_diffs) ? cur.watcher_diffs.length : 0;

    const hasPayload = Boolean(payload);
    $("btn-copy-json").disabled = !hasPayload;
    $("btn-view-json").disabled = !hasPayload;
    $("btn-download-json").disabled = !hasPayload;
    $("file-pill").textContent = cur?.json_filename || "Sin captura";

    renderMarket(cur);
    renderOverview(payload);
    renderLiveHud(payload, cur?.watcher_diffs, Boolean(appData.status?.watcher?.activo));
    renderRoster(payload);
    renderDelayedSnapshot(payload);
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

  async function refreshStatus() {
    let nextDelay = 2500;
    try {
      const st = await apiJson("/api/status");
      appData.status = st;
      const ext = st?.extraccion || {};
      const enCurso = Boolean(ext.en_curso || st?.extraccion_en_curso);

      if (enCurso) {
        appData.busyExtract = true;
        if (ext.job_id) appData.activeJobId = ext.job_id;
        const logs = Array.isArray(st?.logs) ? st.logs : [];
        const fallbackLog = logs.length ? logs[logs.length - 1].message : "";
        appData.lastProgressText = ext.ultimo_progreso || fallbackLog || appData.lastProgressText;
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
        if (errMsg) {
          showBanner("err", "❌ Error al extraer partida", errMsg);
        } else if (completedJobId || ext.resumen_ultimo) {
          const r = ext.resumen_ultimo || {};
          const detail = r.filename ? `Guardado: ${r.filename}${r.watch_started ? " · Watch activo" : ""}` : "Captura completada";
          showBanner("ok", `✅ Extraído: ${r.title || "Partida"} (${r.mode || "ok"}, ${r.game_time || "—"})`, detail);
          await refreshRecentFiles();
        }
      }

      renderStatus(st, appData.busyExtract);

      const rev = typeof st?.revision === "number" ? st.revision : -1;
      if (rev !== appData.lastRevision) {
        const cur = await apiJson("/api/current");
        appData.lastRevision = rev;
        renderCurrent(cur);
      }

      if (st?.watcher?.activo && nextDelay > 1500) nextDelay = 1500;
    } catch (err) {
      setBadge("badge-brave", "API: Desconectada", "badge-err");
      showBanner("err", "❌ Error comunicando con el servidor", err.message);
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
        showBanner("err", "❌ Falta URL de CyberScore", "Pega al menos una URL válida antes de extraer.");
        return;
      }

      appData.busyExtract = true;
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
      if (res.current) renderCurrent(res.current);
      await refreshRecentFiles();
      const r = res.resumen || {};
      showBanner("ok", `✅ Extraído: ${r.title || "Partida"} (${r.mode || "ok"}, ${r.game_time || "—"})`, `Archivo(s): ${res.count || 1}`);
      schedulePoll(1500);
    } catch (err) {
      appData.busyExtract = false;
      appData.activeJobId = null;
      stopExtractTimer();
      renderStatus(appData.status || {}, false);
      showBanner("err", "❌ No se pudo iniciar la extracción", err.message);
    }
  }

  function bindEvents() {
    $("extract-form").addEventListener("submit", (ev) => {
      ev.preventDefault();
      runExtract(false);
    });

    $("input-urls").addEventListener("keydown", (ev) => {
      if (ev.key === "Enter" && !ev.shiftKey && !ev.ctrlKey && !ev.altKey && !ev.metaKey) {
        ev.preventDefault();
        runExtract(false);
      }
    });

    $("btn-watch-start").addEventListener("click", () => runExtract(true));

    $("btn-watch-stop").addEventListener("click", async () => {
      try {
        await apiJson("/api/watch/stop", { method: "POST" });
        showBanner("info", "⏹️ Watcher detenido", "El seguimiento automático en vivo fue detenido.");
        schedulePoll(150);
      } catch (err) {
        showBanner("err", "❌ Error deteniendo Watcher", err.message);
      }
    });

    $("btn-reload-meta").addEventListener("click", async () => {
      showBanner("loading", "🔄 Recargando Meta Immortal + Pro + Valve...", "Consultando APIs externas");
      try {
        const res = await apiJson("/api/meta/reload", { method: "POST" });
        showBanner("ok", "✅ Meta actualizada", `${res.heroes_immortal} héroes Immortal · ${res.heroes_pro} Pro`);
        schedulePoll(150);
      } catch (err) {
        showBanner("err", "❌ Error recargando Meta", err.message);
      }
    });

    $("btn-restart-brave").addEventListener("click", async () => {
      showBanner("loading", "♻️ Reiniciando navegador Brave...", "Reconectando puerto debug");
      try {
        const res = await apiJson("/api/brave/restart", { method: "POST" });
        showBanner(
          res.ok ? "ok" : "err",
          res.ok ? "✅ Brave reiniciado y conectado" : "⚠️ Brave reiniciado pero no responde aún",
          `Puerto ${res.puerto ?? 9222}`
        );
        schedulePoll(150);
      } catch (err) {
        showBanner("err", "❌ Error reiniciando Brave", err.message);
      }
    });

    $("btn-debug-raw").addEventListener("click", async () => {
      try {
        const res = await apiJson("/api/debug/raw");
        $("modal-title").textContent = "Debug Raw (Claves CyberScore)";
        $("modal-pre").textContent = res.available ? JSON.stringify(res.summary, null, 2) : "No hay partida cruda en memoria.";
        $("modal-viewer").showModal();
      } catch (err) {
        showBanner("err", "❌ Error en Debug Raw", err.message);
      }
    });

    $("btn-history-jump").addEventListener("click", () => {
      $("bottom-details").open = true;
      $("bottom-panel").scrollIntoView({ behavior: "smooth" });
      refreshRecentFiles();
    });

    $("btn-refresh-recent").addEventListener("click", refreshRecentFiles);

    $("recent-list").addEventListener("click", async (ev) => {
      const btn = ev.target.closest("[data-load-file]");
      if (!btn) return;
      const fn = btn.getAttribute("data-load-file");
      try {
        const cur = await apiJson(`/api/matches/load/${encodeURIComponent(fn)}`);
        renderCurrent(cur);
        showBanner("info", `📂 Cargado desde historial (solo lectura): ${fn}`, "Los archivos en disco son ciegos y no contienen cuotas.");
        schedulePoll(300);
      } catch (err) {
        showBanner("err", `❌ Error cargando ${fn}`, err.message);
      }
    });

    $("btn-copy-json").addEventListener("click", async () => {
      const payload = appData.current?.payload_ciego;
      if (!payload) return;
      const blindOk = !hasForbiddenKey(payload);
      try {
        await navigator.clipboard.writeText(JSON.stringify(payload, null, 2));
        $("copy-status").textContent = blindOk ? "Copiado · 0 cuotas verificadas" : "⚠️ Alerta: clave de cuota detectada";
        $("copy-status").style.color = blindOk ? "var(--green)" : "var(--red)";
      } catch (err) {
        $("copy-status").textContent = `No se pudo copiar automáticamente (${err.message}). Usa Ver JSON.`;
      }
    });

    $("btn-view-json").addEventListener("click", () => {
      const payload = appData.current?.payload_ciego;
      if (!payload) return;
      $("modal-title").textContent = `JSON Ciego · ${appData.current?.json_filename || "payload"}`;
      $("modal-pre").textContent = JSON.stringify(payload, null, 2);
      $("modal-viewer").showModal();
    });

    $("btn-download-json").addEventListener("click", () => {
      const payload = appData.current?.payload_ciego;
      if (!payload) return;
      const blob = new Blob([JSON.stringify(payload, null, 2)], { type: "application/json" });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = appData.current?.json_filename || "analisis_dota_ciego.json";
      a.click();
      URL.revokeObjectURL(url);
    });

    $("modal-close").addEventListener("click", () => $("modal-viewer").close());

    $("btn-shutdown").addEventListener("click", async () => {
      if (!window.confirm("¿Apagar el servidor local de IA DOTA v2?")) return;
      try {
        await apiJson("/api/shutdown", { method: "POST" });
        if (appData.pollTimer) clearTimeout(appData.pollTimer);
        stopExtractTimer();
        setBadge("badge-brave", "Servidor: Apagado", "badge-muted");
        showBanner("info", "🛑 Servidor IA DOTA v2 apagado", "Ya puedes cerrar esta pestaña. Haz clic en el icono IA DOTA v2 para volver a abrirlo.");
      } catch (err) {
        showBanner("err", "❌ No se pudo apagar el servidor", err.message);
      }
    });

    for (const id of ["calc-side", "calc-prob", "calc-odds", "calc-bankroll", "calc-kelly"]) {
      $(id).addEventListener("input", updateCalculator);
      $(id).addEventListener("change", updateCalculator);
    }
  }

  function init() {
    try {
      const savedBank = localStorage.getItem("dota_v2_bankroll");
      const savedKelly = localStorage.getItem("dota_v2_kelly");
      if (savedBank) $("calc-bankroll").value = savedBank;
      if (savedKelly) $("calc-kelly").value = savedKelly;
    } catch { /* ignore */ }
    bindEvents();
    updateCalculator();
    refreshStatus();
    refreshRecentFiles();
  }

  document.addEventListener("DOMContentLoaded", init);
})();
