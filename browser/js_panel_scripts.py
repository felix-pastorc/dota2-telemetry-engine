SCRIPT_CLICK_PANEL_ESTADISTICAS_CS = """
const intentoNum = Number(arguments[0] || 0);
window.scrollTo(0, 0);

const elMatchStats = document.querySelector('.match-statistics');
const iframes = Array.from(document.querySelectorAll('iframe'));
const streamIframe = iframes.find(f => {
    const src = (f.getAttribute('src') || '').toLowerCase();
    const r = f.getBoundingClientRect();
    return (r.width >= 120 && r.height >= 80) && (
        src.includes('twitch') || src.includes('youtube') || src.includes('kick') ||
        src.includes('player') || src.includes('vk') || src.includes('trovo') ||
        (r.top + window.scrollY) < 880
    );
}) || null;

const contenedoresStream = new Set();
if (streamIframe) {
    let cur = streamIframe.parentElement;
    for (let d = 0; d < 6 && cur && cur !== document.body; d++) {
        contenedoresStream.add(cur);
        cur = cur.parentElement;
    }
}

const esExcluido = (el) => {
    if (!el || el.nodeType !== 1) return true;
    if (el.closest('.match-tabs')) return true;
    const tag = el.tagName;
    const href = (el.getAttribute('href') || '').trim();
    const hrefLow = href.toLowerCase();
    if (tag === 'A' && href && !href.startsWith('#') && !href.startsWith('?')) return true;
    if (hrefLow.startsWith('mailto:') || hrefLow.startsWith('tel:')) return true;
    if (
        hrefLow.includes('/players/') || hrefLow.includes('/teams/') ||
        hrefLow.includes('/tournaments/') || hrefLow.includes('/head-to-head/') ||
        hrefLow.includes('/tournament-stage/') || hrefLow.includes('/analytics/') ||
        hrefLow.includes('/comments/')
    ) return true;
    const texto = (el.innerText || el.textContent || '').replace(/\\s+/g, ' ').trim();
    const txtUp = texto.toUpperCase();
    if (/^(?:LIVE\\+\\s*)?MAP\\s*\\d+$/.test(txtUp) || txtUp === 'RESUMEN' || txtUp === 'SUMMARY') return true;
    if (
        txtUp.includes('CARA A CARA') || txtUp.includes('ETAPA DEL TORNEO') ||
        txtUp.includes('JUGADORES') || txtUp.includes('ANALÍTICA') ||
        txtUp.includes('COMENTARIOS') || txtUp.includes('СOMENTARIOS') ||
        txtUp.includes('TRANSMISIÓN') || txtUp.includes('TRANSMISION') ||
        txtUp === 'STREAM' || txtUp === 'BROADCAST' ||
        txtUp.includes('SPOILER') || txtUp.includes('FAVORIT') || txtUp.includes('CHAT')
    ) return true;
    if (el.parentElement && el.parentElement.children && el.parentElement.children.length > 5) {
        const clsP = String(el.parentElement.className || '').toLowerCase();
        if (clsP.includes('stream') || clsP.includes('channel') || clsP.includes('video')) return true;
    }
    return false;
};

const esEnZonaSuperior = (el, rect) => {
    const yAbs = rect.top + window.scrollY;
    if (yAbs >= 140 && yAbs <= 860) return true;
    if (elMatchStats && elMatchStats.contains(el)) return true;
    for (const c of contenedoresStream) {
        if (c.contains(el)) return true;
    }
    return false;
};

const tieneReactOnClick = (el) => {
    try {
        const ks = Object.keys(el);
        for (let i = 0; i < ks.length; i++) {
            if (ks[i].startsWith('__reactProps$') && el[ks[i]] && typeof el[ks[i]].onClick === 'function') return true;
        }
    } catch (e) {}
    return false;
};

const patronesPrio1 = [
    'estadísticas detalladas', 'estadisticas detalladas',
    'indicadores y elementos', 'detailed statistics',
    'estadísticas', 'estadisticas', 'indicadores',
    'statistics', 'detailed', 'stats', 'ítems', 'items', 'elementos', 'live+'
];

const todos = document.querySelectorAll('button, div, span, a, li, label, [role="tab"], [role="button"]');
const candPrio1 = [];
const candPrio2 = [];

for (let i = 0; i < todos.length; i++) {
    const el = todos[i];
    if (esExcluido(el)) continue;
    const rect = el.getBoundingClientRect();
    if (rect.width < 16 || rect.height < 16 || rect.width > 520 || rect.height > 120) continue;
    const st = window.getComputedStyle(el);
    if (st.display === 'none' || st.visibility === 'hidden' || st.opacity === '0') continue;
    if (!esEnZonaSuperior(el, rect)) continue;

    const texto = (el.innerText || el.textContent || '').replace(/\\s+/g, ' ').trim();
    const aria = (el.getAttribute('aria-label') || '').trim();
    const titleAttr = (el.getAttribute('title') || '').trim();
    const etiqueta = (texto || aria || titleAttr).trim();
    const etqLow = etiqueta.toLowerCase();
    const clsLow = String(el.className || '').toLowerCase();
    const yAbs = Math.round(rect.top + window.scrollY);

    let prioTxt = -1;
    if (etqLow && etqLow.length <= 55) {
        for (let p = 0; p < patronesPrio1.length; p++) {
            if (etqLow.includes(patronesPrio1[p])) { prioTxt = p; break; }
        }
    }

    const esClickeable = (
        el.tagName === 'BUTTON' || el.getAttribute('role') === 'tab' ||
        el.getAttribute('role') === 'button' || st.cursor === 'pointer' || tieneReactOnClick(el)
    );

    if (prioTxt >= 0 && esClickeable) {
        const tieneHijoMatch = Array.from(el.querySelectorAll('button, [role="tab"], [role="button"], span, div')).some(h => {
            if (h === el) return false;
            const ht = (h.innerText || '').replace(/\\s+/g, ' ').trim().toLowerCase();
            return ht && ht === etqLow && (h.tagName === 'BUTTON' || window.getComputedStyle(h).cursor === 'pointer' || tieneReactOnClick(h));
        });
        if (!tieneHijoMatch) {
            candPrio1.push({ el, score: (prioTxt * 10) + (etqLow.length), desc: el.tagName + ' | ' + etiqueta.slice(0, 45) + ' | cls=' + clsLow.slice(0, 45) + ' | y=' + yAbs });
            continue;
        }
    }

    if (streamIframe && esClickeable) {
        let cercaIframe = false;
        for (const c of contenedoresStream) { if (c.contains(el)) { cercaIframe = true; break; } }
        const enBarraStats = Boolean(elMatchStats && elMatchStats.contains(el) && yAbs >= 160 && yAbs <= 420);
        if (!cercaIframe && !enBarraStats) continue;

        const rIf = streamIframe.getBoundingClientRect();
        const cercaCabeceraIframe = (
            rect.bottom <= (rIf.top + 80) && rect.top >= (rIf.top - 110) &&
            rect.right >= (rIf.left - 80) && rect.left <= (rIf.right + 80)
        );
        const tieneIcono = Boolean(el.querySelector('svg, img'));
        if (!cercaCabeceraIframe && !tieneIcono && !clsLow.includes('stat') && !clsLow.includes('switch') && !clsLow.includes('toggle') && !clsLow.includes('close')) continue;

        let peso = 100;
        if (cercaCabeceraIframe) peso -= 40;
        if (clsLow.includes('stat') || clsLow.includes('item') || clsLow.includes('close') || clsLow.includes('toggle') || clsLow.includes('switch')) peso -= 25;
        if (clsLow.includes('active') || el.getAttribute('aria-selected') === 'true') peso += 35;
        if (tieneIcono) peso -= 10;
        if (etqLow.length > 0 && etqLow.length <= 24) peso -= 5;
        candPrio2.push({ el, score: peso, desc: el.tagName + ' | ' + (etiqueta || '<icono>') + ' | cls=' + clsLow.slice(0, 45) + ' | y=' + yAbs });
    }
}

candPrio1.sort((a, b) => a.score - b.score);
candPrio2.sort((a, b) => a.score - b.score);

let elegido = null;
let tipo = '';
if (candPrio1.length > 0) {
    elegido = candPrio1[Math.min(intentoNum, candPrio1.length - 1)];
    tipo = 'prio1_texto';
} else if (candPrio2.length > 0) {
    elegido = candPrio2[Math.min(intentoNum, candPrio2.length - 1)];
    tipo = 'prio2_iframe_switcher';
}

if (!elegido) return { clicked: false, reason: 'no_candidates', has_iframe: Boolean(streamIframe) };

try {
    elegido.el.scrollIntoView({ behavior: 'instant', block: 'center' });
    elegido.el.click();
    return { clicked: true, tipo: tipo, desc: elegido.desc, has_iframe_before: Boolean(streamIframe), total_prio1: candPrio1.length, total_prio2: candPrio2.length };
} catch (e) {
    return { clicked: false, reason: String(e || 'click_error') };
}
"""

SCRIPT_SONDEO_ITEMS_REACT_CS = """
let conItems = 0;
const iframesVisibles = Array.from(document.querySelectorAll('iframe')).filter(f => {
    const r = f.getBoundingClientRect();
    return r.width >= 120 && r.height >= 80 && (r.top + window.scrollY) < 880;
}).length;

const nodosDOM = document.querySelectorAll('*');
const cola = [];
const vistosF = new WeakSet();
const props = [];
for (let i = 0; i < nodosDOM.length; i++) {
    const el = nodosDOM[i];
    const ks = Object.keys(el);
    for (let j = 0; j < ks.length; j++) {
        if (ks[j].startsWith('__reactFiber$') || ks[j].startsWith('__reactContainer$')) {
            if (el[ks[j]]) cola.push(el[ks[j]]);
        } else if (ks[j].startsWith('__reactProps$') && el[ks[j]]) {
            props.push(el[ks[j]]);
        }
    }
}
while (cola.length > 0) {
    const f = cola.pop();
    if (!f || typeof f !== 'object' || vistosF.has(f)) continue;
    vistosF.add(f);
    if (f.memoizedProps && typeof f.memoizedProps === 'object') props.push(f.memoizedProps);
    if (f.pendingProps && typeof f.pendingProps === 'object') props.push(f.pendingProps);
    let st = f.memoizedState;
    let sCount = 0;
    while (st && typeof st === 'object' && sCount < 35) {
        props.push(st.memoizedState !== undefined ? st.memoizedState : st);
        st = st.next;
        sCount++;
    }
    if (f.child) cola.push(f.child);
    if (f.sibling) cola.push(f.sibling);
    if (f.return) cola.push(f.return);
    if (f.alternate) cola.push(f.alternate);
}

const idsVistos = new Set();
const profW = new WeakMap();
function contar(obj, prof) {
    if (!obj || typeof obj !== 'object' || prof > 12) return;
    if (obj instanceof Node || obj instanceof Window) return;
    const prev = profW.get(obj);
    if (prev !== undefined && prev <= prof) return;
    profW.set(obj, prof);
    if (Array.isArray(obj.items) && obj.items.length > 0 && (obj.player || obj.hero || obj.team || obj.id)) {
        const uid = String(obj.id || (obj.player && obj.player.id) || (obj.team + '_' + obj.order) || '');
        if (uid && !idsVistos.has(uid)) {
            idsVistos.add(uid);
            conItems++;
        }
    }
    const ks = Object.keys(obj);
    for (let i = 0; i < ks.length; i++) {
        const k = ks[i];
        if (k === 'stateNode' || k === 'return' || k === 'child' || k === 'sibling' || k === 'alternate' || k === '_owner' || k === '_store' || k.startsWith('__react')) continue;
        try {
            const v = obj[k];
            if (v && typeof v === 'object' && !(v instanceof Node)) contar(v, prof + 1);
        } catch (e) {}
    }
}
for (let i = 0; i < props.length; i++) contar(props[i], 0);
return { con_items: conItems, iframes_visibles: iframesVisibles };
"""
