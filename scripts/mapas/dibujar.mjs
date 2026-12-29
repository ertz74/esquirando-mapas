// Dibuja bloques de teselas sin ventana con MapLibre Native y los manda en bruto por la salida.
//   node dibujar.mjs <zona.json>   (los encargos llegan en ese mismo archivo)
import fs from 'node:fs';
import path from 'node:path';
import zlib from 'node:zlib';
import {createRequire} from 'node:module';
import {DatabaseSync} from 'node:sqlite';

const conf = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
const require = createRequire(path.join(conf.maplibre, 'package.json'));
const mbgl = require('@maplibre/maplibre-gl-native');

const db = new DatabaseSync(conf.vectorial, {readOnly: true});
const pedir = db.prepare('SELECT tile_data FROM tiles WHERE zoom_level=? AND tile_column=? AND tile_row=?');
const sombra = fs.readFileSync(conf.sombra);
const vacio = Buffer.alloc(0);
mbgl.on('message', (m) => { if (m.severity === 'ERROR') process.stderr.write(m.text + '\n'); });

const mapa = new mbgl.Map({
  ratio: conf.escala,
  request: (req, cb) => {
    const [esquema, resto] = req.url.split('://');
    if (esquema === 'v') {
      const [z, x, y] = resto.split('/').map(Number);
      const f = pedir.get(z, x, 2 ** z - 1 - y);
      return cb(null, {data: f ? zlib.gunzipSync(f.tile_data) : vacio});
    }
    if (esquema === 'g') {
      const [letra, rango] = decodeURIComponent(resto).split('/');
      const r = path.join(conf.glifos, letra, rango + '.pbf');
      return cb(null, {data: fs.existsSync(r) ? fs.readFileSync(r) : vacio});
    }
    if (esquema === 'somb') return cb(null, {data: sombra});
    cb(new Error('pedido desconocido ' + req.url));
  },
});

const estilo = JSON.parse(fs.readFileSync(conf.estilo, 'utf8'));
estilo.sources.somb.coordinates = JSON.parse(fs.readFileSync(conf.esquinas, 'utf8'));
const [o, s, e, n] = conf.rectangulo;
estilo.sources.papel.data = {type: 'Feature', properties: {},
  geometry: {type: 'Polygon', coordinates: [[[o, s], [e, s], [e, n], [o, n], [o, s]]]}};
mapa.load(estilo);

// Iconos propios, dibujados aquí mismo.
function icono(nombre, lado, pintar) {
  const k = 4, t = lado * conf.escala, px = Buffer.alloc(t * t * 4);
  for (let y = 0; y < t; y++) for (let x = 0; x < t; x++) {
    let r = 0, g = 0, b = 0, a = 0;
    for (let j = 0; j < k; j++) for (let i = 0; i < k; i++) {
      const c = pintar((x + (i + 0.5) / k) / t, (y + (j + 0.5) / k) / t);
      if (c) { r += c[0]; g += c[1]; b += c[2]; a += 255; }
    }
    px.set([r, g, b, a].map((v) => Math.round(v / (k * k))), (y * t + x) * 4);
  }
  mapa.addImage(nombre, px, {width: t, height: t, pixelRatio: conf.escala, sdf: false});
}
const tri = (u, v, m) => v >= 0.1 + m && v <= 0.9 - m && Math.abs(u - 0.5) <= (v - 0.1 - m * 1.2) * 0.58;
icono('cumbre', 12, (u, v) => tri(u, v, 0.14) ? [43, 33, 24] : tri(u, v, 0) ? [255, 255, 255] : null);
const casa = (color) => (u, v) => {
  const d = Math.hypot(u - 0.5, v - 0.5);
  if (d > 0.5) return null;
  if (d > 0.43) return color;
  const tejado = v > 0.2 && v <= 0.46 && Math.abs(u - 0.5) <= (v - 0.2) * 1.25;
  const cuerpo = v > 0.46 && v < 0.76 && Math.abs(u - 0.5) < 0.23 && !(v > 0.58 && Math.abs(u - 0.5) < 0.07);
  return tejado || cuerpo ? color : [255, 255, 255];
};
icono('refugio', 18, casa([170, 30, 16]));
icono('cabana', 14, casa([110, 90, 70]));
icono('collado', 10, (u, v) => {
  const curva = (a) => Math.abs(v - (a + 1.4 * (u - 0.5) ** 2)) < 0.11 && u > 0.08 && u < 0.92;
  return curva(0.3) ? [74, 58, 42] : null;
});
for (const [nombre, color, raya] of [['puntos', [150, 135, 112], false], ['rayas', [140, 130, 115], true]]) {
  const t = 16 * conf.escala, px = Buffer.alloc(t * t * 4);
  for (let y = 0; y < t; y++) for (let x = 0; x < t; x++) {
    const u = Math.floor(x / conf.escala), v = Math.floor(y / conf.escala);
    const si = raya ? ((u + 2 * v) % 16 < 2 && u % 8 < 4) : ((u % 8 === 1 && v % 8 === 2) || (u % 8 === 5 && v % 8 === 6));
    if (si) px.set([...color, 255], (y * t + x) * 4);
  }
  mapa.addImage(nombre, px, {width: t, height: t, pixelRatio: conf.escala, sdf: false});
}

const dibuja = (op) => new Promise((ok, mal) => mapa.render(op, (err, buf) => err ? mal(err) : ok(buf)));
const escribir = (d) => new Promise((ok) => { if (process.stdout.write(d)) ok(); else process.stdout.once('drain', ok); });
const BORDE = 256;
for (const t of conf.encargos) {
  const mundo = 2 ** t.z;
  const lon = (t.x0 + t.nx / 2) / mundo * 360 - 180;
  const lat = Math.atan(Math.sinh(Math.PI * (1 - 2 * (t.y0 + t.ny / 2) / mundo))) * 180 / Math.PI;
  const width = t.nx * 256 + 2 * BORDE, height = t.ny * 256 + 2 * BORDE;
  const buf = await dibuja({zoom: t.z - 1, center: [lon, lat], width, height});
  await escribir(JSON.stringify({...t, ancho: width * conf.escala, alto: height * conf.escala,
    borde: BORDE * conf.escala, bytes: buf.length}) + '\n');
  await escribir(buf);
}
mapa.release();
