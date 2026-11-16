/* Centro de control — Monitoreo. Sin dependencias salvo Chart.js (gráficos de barras/dona). */
const $ = (id) => document.getElementById(id);
const $$ = (sel, ctx = document) => [...ctx.querySelectorAll(sel)];
const DEMO = new URLSearchParams(location.search).has('demo');
const COLORES = ['#38bdf8', '#f59e0b', '#22c55e', '#ef4444', '#a78bfa', '#64748b'];
const NIVEL = {
  alta: { txt: 'CRÍTICA', ico: '!' },
  media: { txt: 'ADVERTENCIA', ico: '▲' },
  baja: { txt: 'INFO', ico: 'i' },
};
let gHoras, gTipos;
let offsetMs = 0;                 // servidor - navegador, para que todos los relojes marquen lo mismo
let histLat = [];
let ultimoDato = null;

/* ---------- Reloj sincronizado ---------- */
const fmtHora = new Intl.DateTimeFormat('es-BO', {
  hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false, timeZone: 'America/La_Paz',
});
function tick() {
  const t = fmtHora.format(new Date(Date.now() + offsetMs));
  $('reloj').textContent = t;
  $$('.cam:not([hidden]) .reloj-sync').forEach((el) => { if (el.textContent !== t) el.textContent = t; });
}

/* ---------- Sparklines SVG (responsivas, con transición suave) ---------- */
const sparks = new Map();
function resample(arr, n) {
  if (arr.length === n) return arr.slice();
  if (!arr.length) return new Array(n).fill(0);
  return Array.from({ length: n }, (_, i) => {
    const p = n === 1 ? 0 : (i * (arr.length - 1)) / (n - 1), a = Math.floor(p), b = Math.min(a + 1, arr.length - 1);
    return arr[a] + (arr[b] - arr[a]) * (p - a);
  });
}
function trazar(svg, vals, max) {
  const n = vals.length;
  if (n < 2) { svg.querySelector('.linea').setAttribute('d', ''); svg.querySelector('.area').setAttribute('d', ''); return; }
  const x = (i) => (i / (n - 1)) * 100, y = (v) => 36 - (v / max) * 32;
  let d = `M${x(0)},${y(vals[0])}`;
  for (let i = 1; i < n; i++) {
    const mx = (x(i - 1) + x(i)) / 2;
    d += ` C${mx},${y(vals[i - 1])} ${mx},${y(vals[i])} ${x(i)},${y(vals[i])}`;
  }
  svg.querySelector('.linea').setAttribute('d', d);
  svg.querySelector('.area').setAttribute('d', `${d} L100,40 L0,40 Z`);
}
function sparkline(id, destino) {
  const svg = $(id);
  if (!svg) return;
  const st = sparks.get(id) || { actual: [], raf: 0 };
  sparks.set(id, st);
  const n = destino.length;
  const desde = resample(st.actual.length ? st.actual : new Array(n).fill(0), n);
  const max = Math.max(1, ...destino, ...desde);
  const t0 = performance.now(), dur = matchMedia('(prefers-reduced-motion: reduce)').matches ? 0 : 600;
  cancelAnimationFrame(st.raf);
  const paso = (t) => {
    const k = dur ? Math.min(1, (t - t0) / dur) : 1, e = 1 - Math.pow(1 - k, 3);
    st.actual = desde.map((v, i) => v + (destino[i] - v) * e);
    trazar(svg, st.actual, max);
    if (k < 1) st.raf = requestAnimationFrame(paso);
  };
  st.raf = requestAnimationFrame(paso);
}

/* ---------- Datos de tránsito ---------- */
function consulta() {
  const p = new URLSearchParams();
  if ($('f-camara').value) p.set('camara_id', $('f-camara').value);
  if ($('f-fecha').value) p.set('fecha', $('f-fecha').value);
  return p.toString();
}

function pintarAlertas(alertas) {
  const cont = $('lista-alertas');
  if (!cont) return;
  const lista = alertas.length || !DEMO ? alertas : [
    { severidad: 'alta', regla: 'Flujo alto en 5 min (demo)', valor: 74, umbral: 60, hora: '--', camara: 'CAM-01', camara_id: null },
    { severidad: 'media', regla: 'Flujo elevado (demo)', valor: 52, umbral: 50, hora: '--', camara: 'CAM-02', camara_id: null },
    { severidad: 'baja', regla: 'Cámara reconectada (demo)', valor: 0, umbral: 0, hora: '--', camara: 'CAM-04', camara_id: null },
  ];
  const orden = { alta: 0, media: 1, baja: 2 };
  lista.sort((a, b) => orden[a.severidad] - orden[b.severidad]);
  cont.replaceChildren();
  if (!lista.length) {
    const p = document.createElement('p'); p.className = 'vacio'; p.textContent = 'Sin alertas activas'; cont.appendChild(p);
  }
  lista.forEach((a) => {
    const n = NIVEL[a.severidad] || NIVEL.baja;
    const el = document.createElement('div'); el.className = 'al ' + a.severidad; el.setAttribute('role', 'listitem');
    const ico = document.createElement('div'); ico.className = 'ico'; ico.textContent = n.ico; ico.setAttribute('aria-hidden', 'true');
    const cuerpo = document.createElement('div');
    const nivel = document.createElement('div'); nivel.className = 'nivel'; nivel.textContent = n.txt;
    const txt = document.createElement('div'); txt.className = 'txt';
    txt.textContent = a.umbral ? `${a.regla}: ${a.valor} vehículos (umbral ${a.umbral})` : a.regla;
    const meta = document.createElement('div'); meta.className = 'meta'; meta.textContent = `${a.hora} · ${a.camara}`;
    cuerpo.append(nivel, txt, meta); el.append(ico, cuerpo); cont.appendChild(el);
  });
  const criticas = new Set(lista.filter((a) => a.severidad === 'alta' && a.camara_id).map((a) => String(a.camara_id)));
  $$('.cam[data-cam]').forEach((c) => c.classList.toggle('critica', criticas.has(c.dataset.cam)));
}

function dibujar(d) {
  $('k-total').textContent = d.kpis.total;
  $('k-hora').textContent = d.kpis.ultima_hora ?? '—';
  $('k-pico').textContent = d.kpis.hora_pico ?? '—';
  $('k-peatones').textContent = d.kpis.peatones;
  $('k-alertas').textContent = d.kpis.alertas_activas;
  $('k-alertas').parentElement.classList.toggle('peligro', d.kpis.alertas_activas > 0);

  Object.entries(d.series).forEach(([g, vals]) => {
    $('n-' + g).textContent = d.totales_grupo[g].toLocaleString('es-BO');
    const max = Math.max(0, ...vals);
    $('p-' + g).textContent = max ? d.labels[vals.indexOf(max)] : '—';
    sparkline('sp-' + g, vals);
  });

  gHoras.data.labels = d.labels;
  gHoras.data.datasets[0].data = d.totales;
  gHoras.update();
  gTipos.data.labels = Object.keys(d.por_tipo);
  gTipos.data.datasets[0].data = Object.values(d.por_tipo);
  gTipos.update();
  pintarAlertas(d.alertas);
}

async function cargar() {
  if (document.hidden) return;
  try {
    const r = await fetch('/api/dashboard/datos?' + consulta());
    if (r.redirected) { location.href = '/login'; return; }
    dibujar(await r.json());
  } catch (e) { console.error('Error al actualizar datos', e); }
}

/* ---------- Telemetría técnica ---------- */
const media = (xs) => (xs.length ? xs.reduce((a, b) => a + b, 0) / xs.length : null);
function demoTelemetria(t) {
  const base = t.camaras.length ? t.camaras : [1, 2, 3, 4].map((i) => ({ id: i, nombre: `CAM-0${i}` }));
  t.camaras = base.slice(0, 4).map((c, i) => ({
    ...c, en_linea: i !== 3, estado: i === 3 ? 'caido' : 'estable', edad_s: 2,
    latencia_ms: i === 3 ? null : Math.round(22 + Math.random() * 14), fps: i === 3 ? null : +(24 + Math.random() * 2).toFixed(1),
    buffer_pct: i === 3 ? null : Math.round(38 + Math.random() * 20),
  }));
  return t;
}

function setTxt(el, txt) { if (el.textContent !== txt) el.textContent = txt; }
function pintarCamaras(t) {
  const porId = new Map(t.camaras.map((c) => [String(c.id), c]));
  $$('.cam:not([hidden])').forEach((fig, i) => {      // las cámaras ocultas no se actualizan
    const c = porId.get(fig.dataset.cam) || (DEMO && !fig.dataset.cam ? t.camaras[i] : null);
    const lat = fig.querySelector('.lat'), fps = fig.querySelector('.fps'), fl = fig.querySelector('.flujo'), rec = fig.querySelector('.rec-txt');
    if (!c || !lat) { fig.classList.remove('on'); return; }
    const on = c.en_linea === true;
    fig.classList.toggle('on', on);
    setTxt(rec, on ? 'REC' : (c.en_linea === false ? 'OFF' : 'SIN DATOS'));
    setTxt(lat, c.latencia_ms != null ? `~${c.latencia_ms}ms` : '~—ms');
    lat.className = 'chip lat ' + (c.latencia_ms == null ? '' : c.latencia_ms > 1000 ? 'bad' : c.latencia_ms > 400 ? 'warn' : 'ok');
    setTxt(fps, c.fps != null ? `${c.fps.toFixed(1)} fps` : '— fps');
    setTxt(fl, { estable: 'Estable', degradado: 'Degradado', caido: 'Caído', sin_datos: 'Sin datos' }[c.estado]);
    fl.className = 'chip flujo ' + ({ estable: 'ok', degradado: 'warn', caido: 'bad' }[c.estado] || '');
  });
}

const ICONO_CAM = '<svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3 8l9-4 9 4-9 4zM12 12v8M7 10v6"/></svg>';
function pintarEstado(t) {
  const cont = $('estado-cams');
  cont.replaceChildren();
  t.camaras.forEach((c) => {
    const d = document.createElement('div');
    d.className = 'ec ' + (c.estado === 'caido' ? 'off' : c.estado === 'degradado' ? 'deg' : c.estado === 'estable' ? 'on' : '');
    d.title = `${c.nombre}: ${c.estado.replace('_', ' ')}`;
    const circ = document.createElement('div'); circ.className = 'circ'; circ.innerHTML = ICONO_CAM;   // icono estático, sin datos externos
    const nom = document.createElement('span'); nom.textContent = c.nombre.split(' ')[0];
    d.append(circ, nom); cont.appendChild(d);
  });
  if (!t.camaras.length) { const p = document.createElement('p'); p.className = 'vacio'; p.textContent = 'No hay cámaras activas'; cont.appendChild(p); }
  $('n-on').textContent = t.camaras.filter((c) => c.en_linea === true).length;
  $('n-off').textContent = t.camaras.filter((c) => c.en_linea !== true).length;
}

function pintarTelemetria(t) {
  const act = t.camaras.filter((c) => c.en_linea === true);
  const fps = media(act.filter((c) => c.fps != null).map((c) => c.fps));
  const buf = media(act.filter((c) => c.buffer_pct != null).map((c) => c.buffer_pct));
  const lat = media(act.filter((c) => c.latencia_ms != null).map((c) => c.latencia_ms));
  $('t-fps').textContent = fps != null ? `${fps.toFixed(1)} fps` : '—';
  $('t-buf').textContent = buf != null ? `${Math.round(buf)} %` : '—';
  const barra = $('t-buf-bar');
  barra.style.width = (buf ?? 0) + '%';
  barra.style.background = buf == null ? '#64748b' : buf > 85 ? 'var(--rojo)' : buf > 60 ? 'var(--ambar)' : 'var(--verde)';
  barra.parentElement.setAttribute('aria-valuenow', Math.round(buf ?? 0));
  $('t-lat').textContent = lat != null ? `${Math.round(lat)} ms` : '—';
  $('t-lin').textContent = t.camaras.length ? `${act.length} / ${t.camaras.length}` : '—';

  let g = 'sin_datos';
  if (t.camaras.length && t.camaras.some((c) => c.estado !== 'sin_datos')) {
    g = t.camaras.some((c) => c.estado === 'caido') ? 'caido' : t.camaras.some((c) => c.estado === 'degradado') ? 'degradado' : 'estable';
  }
  const fl = $('t-flujo');
  fl.textContent = { estable: 'Estable', degradado: 'Degradado', caido: 'Con fallos', sin_datos: 'Sin datos' }[g];
  fl.className = 'est ' + g;

  if (lat != null) { histLat.push(Math.round(lat)); histLat = histLat.slice(-40); sparkline('sp-lat', histLat); }
  const edades = t.camaras.map((c) => c.edad_s).filter((e) => e != null);
  $('t-ultimo').textContent = edades.length ? `hace ${Math.min(...edades)} s` : '—';
}

async function cargarTelemetria() {
  if (document.hidden) return;
  try {
    const r = await fetch('/api/dashboard/telemetria');
    if (r.redirected) { location.href = '/login'; return; }
    let t = await r.json();
    if (DEMO) t = demoTelemetria(t);
    offsetMs = t.servidor_ms - Date.now();
    pintarCamaras(t); pintarEstado(t); pintarTelemetria(t);
  } catch (e) { console.error('Error al actualizar telemetría', e); }
}

/* ---------- Vista previa de cámaras: solo se transmite lo que está visible ---------- */
const GIF_VACIO = 'data:image/gif;base64,R0lGODlhAQABAAAAACH5BAEKAAEALAAAAAABAAEAAAICTAEAOw==';
function iniciarStream(fig) {
  const img = fig.querySelector('img');
  if (!img || fig._on) return;
  fig._on = true;
  const sin = fig.querySelector('.cam-sin span');
  sin.textContent = 'Conectando…';
  img.src = fig.dataset.src + (fig._reintentos ? (fig.dataset.src.includes('?') ? '&' : '?') + 't=' + Date.now() : '');
}
function detenerStream(fig) {
  const img = fig.querySelector('img');
  if (!img || !fig._on) return;
  fig._on = false;
  clearTimeout(fig._retry);
  img.src = GIF_VACIO;                                 // cierra la conexión MJPEG y libera memoria
  fig.classList.remove('vivo');
  fig.querySelector('.cam-sin span').textContent = 'En pausa (no visible)';
}
function sincronizarStream(fig) {
  if (!fig.dataset.src) return;
  const debe = fig._vis !== false && fig._enPantalla !== false && !document.hidden;
  if (debe) iniciarStream(fig); else detenerStream(fig);
}
function prepararStreams() {
  const io = 'IntersectionObserver' in window ? new IntersectionObserver((ents) => {
    ents.forEach((en) => { en.target._enPantalla = en.isIntersecting; sincronizarStream(en.target); });
  }, { threshold: 0.05 }) : null;
  $$('.cam').forEach((fig) => {
    if (io) io.observe(fig);
    const img = fig.querySelector('img');
    if (!img || !fig.dataset.src) return;
    const res = fig.querySelector('.res'), sin = fig.querySelector('.cam-sin span');
    img.addEventListener('load', () => {
      if (!fig._on) return;                            // carga del GIF vacío al pausar
      fig._reintentos = 0;
      fig.classList.add('vivo');
      if (img.naturalHeight > 1) setTxt(res, img.naturalHeight + 'p');
    });
    img.addEventListener('error', () => {
      if (!fig._on) return;
      fig.classList.remove('vivo'); setTxt(res, '—'); sin.textContent = 'Sin señal del stream';
      fig._on = false; fig._reintentos = (fig._reintentos || 0) + 1;
      clearTimeout(fig._retry);
      fig._retry = setTimeout(() => sincronizarStream(fig), Math.min(30000, 5000 * fig._reintentos));
    });
  });
}

/* ---------- Distribución de la cuadrícula: 1×1, 1×2 o 2×2 ---------- */
const VISTA = { layout: 4, foco: null, previo: null };
function guardarVista() {
  try { localStorage.setItem('cc-vista', JSON.stringify({ layout: VISTA.layout, foco: VISTA.foco })); } catch (e) { /* sin almacenamiento */ }
}
function calcularVisibles() {
  const todas = $$('.cam'), R = todas.filter((f) => f.dataset.cam), V = todas.filter((f) => !f.dataset.cam), n = VISTA.layout;
  const i = Math.max(0, R.findIndex((f) => f.dataset.cam === String(VISTA.foco)));
  const rot = R.slice(i).concat(R.slice(0, i));
  return R.length >= n ? rot.slice(0, n) : R.concat(V.slice(0, n - R.length));
}
function aplicarVista() {
  const visibles = calcularVisibles(), cont = $('cams');
  cont.className = 'cams l' + VISTA.layout;
  $$('.cam').forEach((fig) => {
    const idx = visibles.indexOf(fig);
    fig.hidden = idx < 0;
    fig.style.order = idx < 0 ? '' : idx;
    fig._vis = idx >= 0;
    sincronizarStream(fig);
  });
  $$('.seg [data-layout]').forEach((b) => b.setAttribute('aria-pressed', String(Number(b.dataset.layout) === VISTA.layout)));
  const reales = $$('.cam[data-cam]').length;
  $('foco-wrap').hidden = reales <= VISTA.layout;
  if (VISTA.foco != null) $('f-foco').value = String(VISTA.foco);
  guardarVista();
  tick();
  cargarTelemetria();
}
function iniciarVista() {
  let g = {};
  try { g = JSON.parse(localStorage.getItem('cc-vista') || '{}'); } catch (e) { /* ignorar */ }
  VISTA.layout = [1, 2, 4].includes(g.layout) ? g.layout : 4;
  const ids = $$('.cam[data-cam]').map((f) => f.dataset.cam);
  VISTA.foco = ids.includes(String(g.foco)) ? String(g.foco) : (ids[0] ?? null);
  $$('.seg [data-layout]').forEach((b) => b.addEventListener('click', () => {
    VISTA.layout = Number(b.dataset.layout); VISTA.previo = null; aplicarVista();
  }));
  $('f-foco').addEventListener('change', (e) => { VISTA.foco = e.target.value; aplicarVista(); });
  $$('.cam[data-cam]').forEach((fig) => fig.addEventListener('dblclick', () => {     // doble clic: ampliar / volver
    if (VISTA.layout === 1 && VISTA.previo) { VISTA.layout = VISTA.previo; VISTA.previo = null; }
    else { VISTA.previo = VISTA.layout === 1 ? 4 : VISTA.layout; VISTA.layout = 1; VISTA.foco = fig.dataset.cam; }
    aplicarVista();
  }));
  prepararStreams();
  aplicarVista();
}

/* ---------- Arranque ---------- */
document.addEventListener('DOMContentLoaded', () => {
  Chart.defaults.color = '#8fa3c2';
  Chart.defaults.borderColor = '#22324f';
  Chart.defaults.font.family = 'system-ui, -apple-system, "Segoe UI", sans-serif';
  gHoras = new Chart($('g-horas'), {
    type: 'bar',
    data: { labels: [], datasets: [{ label: 'Vehículos', data: [], backgroundColor: '#3b82f6', borderRadius: 4 }] },
    options: { responsive: true, maintainAspectRatio: false, plugins: { legend: { display: false } }, scales: { y: { beginAtZero: true } } },
  });
  gTipos = new Chart($('g-tipos'), {
    type: 'doughnut',
    data: { labels: [], datasets: [{ data: [], backgroundColor: COLORES, borderColor: '#101a2e' }] },
    options: { responsive: true, maintainAspectRatio: false, plugins: { legend: { position: 'bottom' } } },
  });

  if (DEMO) $('tag-demo').hidden = false;
  const cuerpo = $('tel-cuerpo'), btn = $('tel-btn');
  const abierto = localStorage.getItem('tel-abierto') !== '0';
  cuerpo.hidden = !abierto; btn.setAttribute('aria-expanded', String(abierto));
  btn.addEventListener('click', () => {
    const ab = cuerpo.hidden;
    cuerpo.hidden = !ab; btn.setAttribute('aria-expanded', String(ab));
    localStorage.setItem('tel-abierto', ab ? '1' : '0');
  });

  $('f-camara').addEventListener('change', cargar);
  $('f-fecha').addEventListener('change', cargar);
  document.addEventListener('visibilitychange', () => {   // pestaña oculta: se corta el video y se detiene el sondeo
    $$('.cam').forEach(sincronizarStream);
    if (!document.hidden) { cargar(); cargarTelemetria(); }
  });
  tick(); setInterval(tick, 250);
  iniciarVista();
  cargar();
  setInterval(cargar, 5000);              // tránsito: cada 5 s
  setInterval(cargarTelemetria, 3000);    // estado técnico: cada 3 s
});
