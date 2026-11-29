/* Calibración de una cámara: sentidos de circulación (flechas) y línea de conteo, en coordenadas 0..1. */
const $ = (id) => document.getElementById(id);
const cid = document.querySelector('[data-cid]').dataset.cid;
const img = $('calib-img'), cv = $('calib-canvas'), ctx = cv.getContext('2d');
let sentidos = [], linea = null, herramienta = 'sentido', inicio = null, cursor = null;

function dibujarFlecha(a, b, color, texto) {
  const W = cv.width, H = cv.height, x1 = a[0] * W, y1 = a[1] * H, x2 = b[0] * W, y2 = b[1] * H;
  ctx.strokeStyle = color; ctx.fillStyle = color; ctx.lineWidth = Math.max(2, W / 320);
  ctx.beginPath(); ctx.moveTo(x1, y1); ctx.lineTo(x2, y2); ctx.stroke();
  const ang = Math.atan2(y2 - y1, x2 - x1), h = Math.max(10, W / 50);
  ctx.beginPath(); ctx.moveTo(x2, y2);
  ctx.lineTo(x2 - h * Math.cos(ang - 0.4), y2 - h * Math.sin(ang - 0.4));
  ctx.lineTo(x2 - h * Math.cos(ang + 0.4), y2 - h * Math.sin(ang + 0.4)); ctx.closePath(); ctx.fill();
  if (texto) { ctx.font = `${Math.max(12, W / 55)}px sans-serif`; ctx.fillText(texto, x1 + 6, y1 - 6); }
}
function repintar() {
  ctx.clearRect(0, 0, cv.width, cv.height);
  sentidos.forEach((s) => dibujarFlecha(s.p1, s.p2, '#22d3ee', s.nombre));
  if (linea) {
    ctx.setLineDash([10, 6]); dibujarFlecha(linea.p1, linea.p2, '#facc15', 'Línea de conteo'); ctx.setLineDash([]);
  }
  if (inicio && cursor) dibujarFlecha(inicio, cursor, herramienta === 'linea' ? '#facc15' : '#a5f3fc');
}
function lista() {
  const ul = $('calib-lista'); ul.replaceChildren();
  if (!sentidos.length) { const li = document.createElement('li'); li.className = 'vacio'; li.textContent = 'Ninguno: se usará la dirección relativa a la cámara.'; ul.appendChild(li); }
  sentidos.forEach((s, i) => {
    const li = document.createElement('li'); const t = document.createElement('span'); t.textContent = s.nombre;
    const b = document.createElement('button'); b.type = 'button'; b.className = 'mini peligro-btn'; b.textContent = 'Quitar';
    b.addEventListener('click', () => { sentidos.splice(i, 1); lista(); repintar(); });
    li.append(t, b); ul.appendChild(li);
  });
  $('calib-linea').textContent = linea ? 'Personalizada (se guardará al guardar la calibración).' : 'Predeterminada: horizontal a media altura.';
}
function ajustarCanvas() {
  cv.width = img.naturalWidth || 800; cv.height = img.naturalHeight || 450;
  repintar();
}
function punto(e) {
  const r = cv.getBoundingClientRect();
  return [Math.min(1, Math.max(0, (e.clientX - r.left) / r.width)), Math.min(1, Math.max(0, (e.clientY - r.top) / r.height))];
}
cv.addEventListener('click', (e) => {
  const p = punto(e);
  if (!inicio) { inicio = p; cursor = p; $('calib-ayuda').textContent = 'Ahora haz clic en el punto final.'; return; }
  const largo = Math.hypot(p[0] - inicio[0], p[1] - inicio[1]);
  if (largo < 0.03) { $('calib-ayuda').textContent = 'El trazo es muy corto; intenta de nuevo.'; inicio = null; repintar(); return; }
  if (herramienta === 'linea') linea = { p1: inicio, p2: p };
  else {
    const nombre = $('calib-nombre').value.trim();
    if (!nombre) { $('calib-ayuda').textContent = 'Escribe primero el nombre del sentido.'; inicio = null; repintar(); return; }
    if (sentidos.length >= 8) { $('calib-ayuda').textContent = 'Máximo 8 sentidos.'; inicio = null; return; }
    sentidos.push({ nombre, p1: inicio, p2: p }); $('calib-nombre').value = '';
  }
  inicio = cursor = null; $('calib-ayuda').textContent = 'Listo. Puedes dibujar otro o guardar.'; lista(); repintar();
});
cv.addEventListener('mousemove', (e) => { if (inicio) { cursor = punto(e); repintar(); } });
document.addEventListener('keydown', (e) => { if (e.key === 'Escape') { inicio = cursor = null; repintar(); } });
document.querySelectorAll('[data-tool]').forEach((b) => b.addEventListener('click', () => {
  herramienta = b.dataset.tool; inicio = cursor = null;
  document.querySelectorAll('[data-tool]').forEach((x) => x.setAttribute('aria-pressed', String(x === b)));
}));
$('calib-borrar-linea').addEventListener('click', () => { linea = null; lista(); repintar(); });
$('calib-actualizar').addEventListener('click', () => { img.src = `/api/video/${cid}/cuadro?_=${Date.now()}`; });
img.addEventListener('load', ajustarCanvas);
img.addEventListener('error', () => { $('calib-msg').textContent = 'Todavía no hay imagen de la cámara (¿está conectada y el motor de visión activo?).'; });
$('calib-guardar').addEventListener('click', async () => {
  const r = await fetch(`/api/video/${cid}/calibracion`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ linea, sentidos }) });
  const d = await r.json();
  $('calib-msg').textContent = r.ok ? 'Calibración guardada y aplicada en vivo.' : (d.error || 'No se pudo guardar');
});
(async () => {
  const r = await fetch(`/api/video/${cid}/calibracion`);
  if (r.ok) { const d = await r.json(); sentidos = d.sentidos || []; linea = d.linea || null; }
  lista(); ajustarCanvas();
})();
