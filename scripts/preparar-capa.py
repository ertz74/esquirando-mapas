#!/usr/bin/env python3
"""Prepara la capa de nieve (pistas y remontes del mundo) y los refugios que van dentro de la app.

Usar el Python de work/mapas/venv (necesita numpy, osmium y pillow). No baja nada de internet.

  preparar-capa.py pistas       crea app/assets/capa/nieve.bin a partir de OpenSkiData
  preparar-capa.py refugios     crea app/assets/capa/refugios.json.gz con lo que haya de OpenStreetMap
  preparar-capa.py comprobar    vuelve a leer nieve.bin, lo compara con el original y dibuja Cerler
  preparar-capa.py todo         las tres cosas
  preparar-capa.py limpiar-refugios [archivos]   quita correos y teléfonos sueltos de refugios ya hechos

El formato está explicado en scripts/FORMATO-CAPA.md.
"""
import collections
import datetime
import gzip
import json
import math
import pathlib
import re
import struct
import sys
import zlib

try:
    import numpy as np
except ImportError:  # «limpiar-refugios» no lo necesita
    np = None

RAIZ = pathlib.Path(__file__).resolve().parents[1]
DATOS = RAIZ / "work" / "mapas" / "datos"
SKI = DATOS / "openskidata"
SALIDA = RAIZ / "app" / "assets" / "capa"
TRABAJO = RAIZ / "work" / "capa"

VERSION = 1
CELDAS_POR_GRADO = 2            # celdas de medio grado
COLUMNAS = 360 * CELDAS_POR_GRADO
ESCALA = 100_000                # coordenadas enteras: 1e-5 grados (1,1 m)
TOLERANCIA_M = 4.0              # simplificación (Douglas-Peucker)
M_GRADO = 111_195.0             # metros por grado de latitud
LIMITE_MB = 25

ALPINA, FONDO, TRAVESIA, REMONTE, ZONA, UN_SENTIDO, ENLACE = 1, 2, 4, 8, 16, 32, 64
USOS = {"downhill": ALPINA, "nordic": FONDO, "skitour": TRAVESIA}
DIFICULTADES = [None, "novice", "easy", "intermediate", "advanced", "expert", "freeride", "extreme"]
CONVENCIONES = ["europe", "north_america", "japan"]
REMONTES = [None, "cable_car", "gondola", "chair_lift", "mixed_lift", "drag_lift", "t-bar", "j-bar",
            "platter", "rope_tow", "magic_carpet", "funicular", "railway"]


def mb(n):
    return f"{n / 2 ** 20:.2f} MB"


def leer_geojson(nombre):
    """OpenSkiData trae un elemento por línea: se lee de uno en uno, sin cargar el archivo."""
    entero = False
    with gzip.open(SKI / f"{nombre}.geojson.gz", "rt", encoding="utf-8") as f:
        for linea in f:
            if linea.startswith('{"geometry"'):
                yield json.loads(linea.rstrip().rstrip(","))
            elif linea.rstrip().endswith("]}"):
                entero = True
    if not entero:
        raise SystemExit(f"{nombre}: el archivo está cortado")


# ------------------------------------------------------------------ geometría

def a_metros(p, lat0):
    """p: matriz (n,2) de (lon, lat) en grados. Plano local en metros."""
    return p * np.array([M_GRADO * math.cos(math.radians(lat0)), M_GRADO])


def dist_a_tramo(p, a, b):
    ab = b - a
    l2 = float(ab @ ab)
    if l2 == 0:
        return np.hypot(*(p - a).T)
    t = np.clip((p - a) @ ab / l2, 0, 1)
    return np.hypot(*(p - a - t[:, None] * ab).T)


def simplificar(p):
    """Douglas-Peucker. Devuelve los índices que se quedan."""
    m = a_metros(p, p[0, 1])
    quedan = {0, len(p) - 1}
    pila = [(0, len(p) - 1)]
    while pila:
        i, j = pila.pop()
        if j - i < 2:
            continue
        d = dist_a_tramo(m[i + 1:j], m[i], m[j])
        k = int(d.argmax())
        if d[k] > TOLERANCIA_M:
            k += i + 1
            quedan.add(k)
            pila += [(i, k), (k, j)]
    return sorted(quedan)


def desvio(original, final):
    """Mayor distancia (m) de un punto original a la línea guardada."""
    lat0 = original[0, 1]
    o, f = a_metros(original, lat0), a_metros(final, lat0)
    if len(f) == 1:
        return float(np.hypot(*(o - f[0]).T).max())
    mejor = np.full(len(o), np.inf)
    for a, b in zip(f[:-1], f[1:]):
        np.minimum(mejor, dist_a_tramo(o, a, b), out=mejor)
    return float(mejor.max())


def preparar_linea(coords, cerrada=False):
    """Coordenadas GeoJSON -> (enteros (lat, lon), desvío máximo en m, puntos antes). None si no vale."""
    p = np.array([c[:2] for c in coords], dtype=float)
    if len(p) < 2 or not np.isfinite(p).all() or (np.abs(p[:, 0]) > 180).any() or (np.abs(p[:, 1]) > 90).any():
        return None
    q = np.rint(p[simplificar(p)] * ESCALA).astype(np.int64)
    distinto = np.ones(len(q), bool)
    distinto[1:] = (np.diff(q, axis=0) != 0).any(axis=1)
    q = q[distinto]
    if len(q) < (3 if cerrada else 2):
        return None
    return q[:, ::-1].astype(np.int32), desvio(p, q / ESCALA), len(p)


# ------------------------------------------------------------------ escritura

def varint(n, b):
    while n > 127:
        b.append(n & 127 | 128)
        n >>= 7
    b.append(n)


def zigzag(n):
    return n * 2 if n >= 0 else -n * 2 - 1


def origen_celda(celda):
    fila, col = divmod(celda, COLUMNAS)
    paso = ESCALA // CELDAS_POR_GRADO
    return fila * paso - 90 * ESCALA, col * paso - 180 * ESCALA


def celdas_de(partes):
    paso = ESCALA // CELDAS_POR_GRADO
    lat = np.concatenate([p[:, 0] for p in partes])
    lon = np.concatenate([p[:, 1] for p in partes])
    f0, f1 = ((int(v) + 90 * ESCALA) // paso for v in (lat.min(), lat.max()))
    c0, c1 = ((int(v) + 180 * ESCALA) // paso for v in (lon.min(), lon.max()))
    return [f * COLUMNAS + min(c, COLUMNAS - 1) for f in range(f0, f1 + 1) for c in range(c0, c1 + 1)]


def bloque(celda, elementos):
    nombres = {"": 0}
    cuerpo = bytearray()
    varint(len(elementos), cuerpo)
    lat0, lon0 = origen_celda(celda)
    for num, (marcas, detalle, nombre, ref, partes) in elementos:
        cuerpo += bytes((marcas, detalle))
        varint(num, cuerpo)
        varint(nombres.setdefault(nombre, len(nombres)), cuerpo)
        varint(nombres.setdefault(ref, len(nombres)), cuerpo)
        varint(len(partes), cuerpo)
        lat, lon = lat0, lon0
        for parte in partes:
            varint(len(parte), cuerpo)
            for y, x in parte.tolist():
                varint(zigzag(y - lat), cuerpo)
                varint(zigzag(x - lon), cuerpo)
                lat, lon = y, x
    cabeza = bytearray()
    varint(len(nombres), cabeza)
    for n in nombres:
        t = n.encode("utf-8")
        varint(len(t), cabeza)
        cabeza += t
    return zlib.compress(bytes(cabeza + cuerpo), 9)


def texto(v, maximo):
    return " ".join(v.split())[:maximo] if isinstance(v, str) else ""


def dentro(puntos, anillo):
    """Puntos (lat, lon) que caen dentro del polígono."""
    y, x = puntos[:, 0:1].astype(float), puntos[:, 1:2].astype(float)
    ay, ax = anillo[:, 0].astype(float), anillo[:, 1].astype(float)
    by, bx = np.roll(ay, -1), np.roll(ax, -1)
    cruza = (ay > y) != (by > y)
    with np.errstate(divide="ignore", invalid="ignore"):
        corte = ax + (y - ay) * (bx - ax) / (by - ay)
    return (cruza & (x < corte)).sum(axis=1) % 2 == 1


class Muestras:
    """Puntos cada 20 m de las pistas en línea, para saber si una pista «en superficie» ya está dibujada."""
    PASO = 1000  # 0,01 grados

    def __init__(self):
        self.cubos = collections.defaultdict(list)

    def anadir(self, marcas, linea):
        cos = math.cos(math.radians(linea[0, 0] / ESCALA))
        for a, b in zip(linea[:-1].astype(float), linea[1:].astype(float)):
            largo = math.hypot(b[0] - a[0], (b[1] - a[1]) * cos) / ESCALA * M_GRADO
            n = max(1, int(largo // 20))
            for t in (np.arange(n) + 0.5) / n:
                y, x = a + (b - a) * t
                self.cubos[int(y) // self.PASO, int(x) // self.PASO].append((y, x, largo / n, marcas))

    def repetida(self, marcas, anillo):
        """True si por dentro del polígono ya pasa una línea larga (40 % de su diagonal)."""
        lo, hi = anillo.min(axis=0), anillo.max(axis=0)
        cerca = [m for i in range(lo[0] // self.PASO, hi[0] // self.PASO + 1)
                 for j in range(lo[1] // self.PASO, hi[1] // self.PASO + 1)
                 for m in self.cubos.get((i, j), ())
                 if m[3] & marcas and lo[0] <= m[0] <= hi[0] and lo[1] <= m[1] <= hi[1]]
        if not cerca:
            return False
        v = np.array(cerca)
        cos = math.cos(math.radians(lo[0] / ESCALA))
        diagonal = math.hypot(hi[0] - lo[0], (hi[1] - lo[1]) * cos) / ESCALA * M_GRADO
        return v[dentro(v[:, :2], anillo), 2].sum() >= 0.4 * diagonal


def pistas():
    fecha = datetime.date.fromtimestamp((SKI / "runs.geojson.gz").stat().st_mtime).isoformat()
    elementos = []
    informe = {"fecha": fecha, "tolerancia_m": TOLERANCIA_M}
    peor = {"pistas": 0.0, "remontes": 0.0}
    puntos = collections.Counter()
    muestras = Muestras()
    zonas = []

    def de_osm(p):
        return any(s.get("type") == "openstreetmap" for s in p.get("sources") or ())

    cuenta = collections.Counter()
    for e in leer_geojson("runs"):
        p, g = e["properties"], e["geometry"]
        cuenta["antes"] += 1
        marcas = 0
        for u in p.get("uses") or ():
            marcas |= USOS.get(u, 0)
        if "connection" in (p.get("uses") or ()):
            # Tramo que une pistas: se guarda para que no queden huecos. Sin otra clase, va con las alpinas.
            marcas = (marcas or ALPINA) | ENLACE
        if not de_osm(p):
            cuenta["quitadas: no vienen de OpenStreetMap"] += 1
        elif p.get("status") not in (None, "operating"):
            cuenta["quitadas: abandonadas o sin construir"] += 1
        elif not marcas:
            cuenta["quitadas: no son de esquí alpino, fondo ni montaña (" + str((p.get("uses") or ["?"])[0]) + ")"] += 1
        else:
            dif = p.get("difficulty")
            conv = p.get("difficultyConvention")
            detalle = (DIFICULTADES.index(dif) if dif in DIFICULTADES else 0) | \
                      (CONVENCIONES.index(conv) if conv in CONVENCIONES else 0) << 4
            if p.get("oneway") is True:
                marcas |= UN_SENTIDO
            nombre, ref = texto(p.get("name"), 100), texto(p.get("ref"), 20)
            if g["type"] == "Polygon":
                r = preparar_linea(g["coordinates"][0], cerrada=True)
                if r:
                    zonas.append((marcas | ZONA, detalle, nombre, ref, r))
                else:
                    cuenta["quitadas: sin forma (menos de 3 puntos)"] += 1
                continue
            lineas = g["coordinates"] if g["type"] == "MultiLineString" else [g["coordinates"]]
            buenas = [r for r in map(preparar_linea, lineas) if r]
            if not buenas:
                cuenta["quitadas: sin longitud"] += 1
                continue
            for q, d, n in buenas:
                peor["pistas"] = max(peor["pistas"], d)
                puntos["antes"] += n
                puntos["después"] += len(q)
                muestras.anadir(marcas, q)
            elementos.append((marcas, detalle, nombre, ref, [b[0] for b in buenas]))
            cuenta["guardadas en línea"] += 1
    for marcas, detalle, nombre, ref, (q, d, n) in zonas:
        if muestras.repetida(marcas & 7, q):
            cuenta["quitadas: superficie de una pista que ya está en línea"] += 1
            continue
        peor["pistas"] = max(peor["pistas"], d)
        puntos["antes"] += n
        puntos["después"] += len(q)
        elementos.append((marcas, detalle, nombre, ref, [q]))
        cuenta["guardadas en superficie (solo contorno)"] += 1
    informe["pistas"] = dict(cuenta)
    del muestras, zonas

    cuenta = collections.Counter()
    for e in leer_geojson("lifts"):
        p, g = e["properties"], e["geometry"]
        cuenta["antes"] += 1
        if not de_osm(p):
            cuenta["quitados: no vienen de OpenStreetMap"] += 1
        elif p.get("status") not in (None, "operating"):
            cuenta["quitados: " + str(p.get("status"))] += 1
        elif g["type"] != "LineString" or not (r := preparar_linea(g["coordinates"])):
            cuenta["quitados: sin forma"] += 1
        else:
            q, d, n = r
            peor["remontes"] = max(peor["remontes"], d)
            puntos["antes"] += n
            puntos["después"] += len(q)
            tipo = p.get("liftType")
            elementos.append((REMONTE, REMONTES.index(tipo) if tipo in REMONTES else 0,
                              texto(p.get("name"), 100), texto(p.get("ref"), 20), [q]))
            cuenta["guardados"] += 1
    informe["remontes"] = dict(cuenta)

    celdas = collections.defaultdict(list)
    for num, e in enumerate(elementos):
        for c in celdas_de(e[4]):
            celdas[c].append((num, e))
    bloques = [(c, bloque(c, celdas[c])) for c in sorted(celdas)]
    cabecera = struct.pack("<4sBBH10sI", b"ESQC", VERSION, CELDAS_POR_GRADO, 0, fecha.encode(), len(bloques))
    pos = len(cabecera) + 12 * len(bloques)
    indice = bytearray()
    for c, b in bloques:
        indice += struct.pack("<III", c, pos, len(b))
        pos += len(b)
    SALIDA.mkdir(parents=True, exist_ok=True)
    temporal = SALIDA / "nieve.bin.tmp"
    with open(temporal, "wb") as f:
        f.write(cabecera + indice)
        for _, b in bloques:
            f.write(b)
    temporal.rename(SALIDA / "nieve.bin")
    informe.update(puntos=dict(puntos), desvio_max_m={k: round(v, 2) for k, v in peor.items()},
                   celdas=len(bloques), bytes=pos, bloque_mayor=max(len(b) for _, b in bloques),
                   elementos_en_celda_mayor=max(len(v) for v in celdas.values()))
    print(json.dumps(informe, ensure_ascii=False, indent=1))


# ------------------------------------------------------------------ lectura (modelo para Dart)

class Capa:
    def __init__(self, ruta=SALIDA / "nieve.bin"):
        self.datos = ruta.read_bytes()
        magia, version, self.por_grado, _, fecha, n = struct.unpack_from("<4sBBH10sI", self.datos, 0)
        assert magia == b"ESQC" and version == VERSION
        self.fecha = fecha.decode()
        self.indice = {c: (p, l) for c, p, l in struct.iter_unpack("<III", self.datos[22:22 + 12 * n])}

    def celda(self, celda):
        if celda not in self.indice:
            return []
        pos, largo = self.indice[celda]
        b = zlib.decompress(self.datos[pos:pos + largo])
        i = 0

        def v():
            nonlocal i
            r = s = 0
            while True:
                x = b[i]
                i += 1
                r |= (x & 127) << s
                s += 7
                if x < 128:
                    return r

        def con_signo():
            u = v()
            return -(u + 1) // 2 if u & 1 else u // 2

        nombres = []
        for _ in range(v()):
            n = v()
            nombres.append(b[i:i + n].decode("utf-8"))
            i += n
        salida = []
        lat0, lon0 = origen_celda(celda)
        for _ in range(v()):
            marcas, detalle = b[i], b[i + 1]
            i += 2
            num, nombre, ref = v(), nombres[v()], nombres[v()]
            lat, lon, partes = lat0, lon0, []
            for _ in range(v()):
                parte = []
                for _ in range(v()):
                    lat += con_signo()
                    lon += con_signo()
                    parte.append((lat / ESCALA, lon / ESCALA))
                partes.append(parte)
            salida.append((num, marcas, detalle, nombre, ref, partes))
        assert i == len(b)
        return salida

    def rectangulo(self, oeste, sur, este, norte):
        g = self.por_grado
        vistos = {}
        for f in range(int((sur + 90) * g), int((norte + 90) * g) + 1):
            for c in range(int((oeste + 180) * g), int((este + 180) * g) + 1):
                for e in self.celda(f * COLUMNAS + c):
                    vistos[e[0]] = e
        return [e for e in vistos.values() if toca(e[5], oeste, sur, este, norte)]


def toca(partes, oeste, sur, este, norte):
    lat = [p[0] for q in partes for p in q]
    lon = [p[1] for q in partes for p in q]
    return max(lon) >= oeste and min(lon) <= este and max(lat) >= sur and min(lat) <= norte


ESTACIONES = {
    "Cerler": (0.52, 42.54, 0.62, 42.60),
    "Baqueira": (0.90, 42.65, 1.02, 42.73),
    "Formigal": (-0.44, 42.73, -0.32, 42.80),
    "Grandvalira": (1.64, 42.52, 1.78, 42.59),
    "Chamonix": (6.80, 45.88, 7.02, 46.00),
    "Val Thorens": (6.53, 45.27, 6.65, 45.34),
    "Verbier": (7.20, 46.06, 7.34, 46.13),
    "Zermatt": (7.68, 45.95, 7.84, 46.04),
    "Cortina": (12.05, 46.49, 12.18, 46.58),
}


def comprobar():
    capa = Capa()
    print(f"nieve.bin: {mb(len(capa.datos))}, {len(capa.indice)} celdas, datos del {capa.fecha}")
    total = sum(len(capa.celda(c)) for c in capa.indice)  # leerlas todas: ninguna rota
    print(f"Leídas todas las celdas sin error ({total} elementos contando repetidos entre celdas)")

    # Original recortado a cada estación, con las mismas reglas de selección.
    originales = {n: {"pistas": [], "remontes": []} for n in ESTACIONES}
    for archivo, clase in (("runs", "pistas"), ("lifts", "remontes")):
        for e in leer_geojson(archivo):
            p, g = e["properties"], e["geometry"]
            if p.get("status") not in (None, "operating"):
                continue
            if clase == "pistas" and not any(u in USOS or u == "connection" for u in p.get("uses") or ()):
                continue
            c = g["coordinates"]
            lineas = [c] if g["type"] == "LineString" else c[:1] if g["type"] == "Polygon" else c
            latlon = [[(x[1], x[0]) for x in q] for q in lineas]
            for nombre, r in ESTACIONES.items():
                if toca(latlon, *r):
                    originales[nombre][clase].append(
                        (g["type"] == "Polygon", texto(p.get("name"), 100), p.get("difficulty"),
                         [np.array([x[:2] for x in q], float) for q in lineas]))

    print("Estación: pistas original/leídas (superficies quitadas), remontes original/leídos, desvío máx. m, fallos")
    for nombre, r in ESTACIONES.items():
        leido = capa.rectangulo(*r)
        fallos = []
        fila = [nombre]
        peor = 0.0
        for clase in ("pistas", "remontes"):
            mios = [e for e in leido if bool(e[1] & REMONTE) == (clase == "remontes")]
            rejilla = collections.defaultdict(list)
            for e in mios:
                rejilla[e[3]].append(e)
            quitadas = 0
            for es_zona, nom, dif, lineas in originales[nombre][clase]:
                candidatos = [e for e in rejilla.get(nom, ()) if bool(e[1] & ZONA) == es_zona
                              and (clase == "remontes" or DIFICULTADES[e[2] & 15] == dif)]
                mejor = math.inf
                for e in candidatos:
                    guardadas = [np.array([(x, y) for y, x in q]) for q in e[5]]
                    if len(guardadas) != len(lineas):
                        continue
                    ini = lineas[0][0]
                    if np.hypot(*(a_metros(guardadas[0][:1] - ini, ini[1])[0])) > 2:
                        continue
                    mejor = min(mejor, max(desvio(o, g) for o, g in zip(lineas, guardadas)))
                if mejor <= TOLERANCIA_M + 1:
                    peor = max(peor, mejor)
                elif es_zona:
                    quitadas += 1
                else:
                    fallos.append((clase, nom, dif))
            fila.append(f"{len(originales[nombre][clase])}/{len(mios)}" + (f" ({quitadas})" if clase == "pistas" else ""))
        print("  " + " · ".join(fila) + f" · {peor:.2f} · {len(fallos)} {fallos[:5] if fallos else ''}")
    dibujar(capa, "Cerler", ESTACIONES["Cerler"])


def dibujar(capa, nombre, rect):
    from PIL import Image, ImageDraw, ImageFont
    o, s, e, n = rect
    elementos = capa.rectangulo(*rect)
    cos = math.cos(math.radians((s + n) / 2))
    # Se encuadra lo alpino y los remontes de la estación.
    pts = [p for x in elementos if x[1] & (ALPINA | REMONTE) for q in x[5] for p in q
           if o <= p[1] <= e and s <= p[0] <= n]
    o, e = min(p[1] for p in pts) - 0.004, max(p[1] for p in pts) + 0.004
    s, n = min(p[0] for p in pts) - 0.003, max(p[0] for p in pts) + 0.003
    alto = 2000
    escala = alto / (n - s)
    ancho = max(1400, int((e - o) * cos * escala))
    img = Image.new("RGB", (ancho, alto), "white")
    d = ImageDraw.Draw(img)

    def xy(p):
        return ((p[1] - o) * cos * escala, (n - p[0]) * escala)

    colores = {0: "#888888", 1: "#1a9e3c", 2: "#1565d8", 3: "#d62f2f", 4: "#111111", 5: "#111111",
               6: "#f08a00", 7: "#f08a00"}
    fuente = next((str(f) for f in (RAIZ / "work" / "mapas" / "herramientas" / "letra").rglob("*.ttf")), None)
    letra = ImageFont.truetype(fuente, 22) if fuente else ImageFont.load_default(22)

    def rotulo(pos, t, color):
        d.text(pos, t, fill=color, font=letra, anchor="mm", stroke_width=4, stroke_fill="white")

    for x in sorted(elementos, key=lambda x: bool(x[1] & REMONTE)):
        _, marcas, detalle, nom, ref, partes = x
        for q in partes:
            linea = [xy(p) for p in q]
            if marcas & REMONTE:
                d.line(linea, fill="#5b3a8e", width=4)
                for p in (linea[0], linea[-1]):
                    d.ellipse([p[0] - 7, p[1] - 7, p[0] + 7, p[1] + 7], fill="#5b3a8e")
            elif marcas & ZONA:
                d.line(linea + linea[:1], fill=colores[detalle & 15], width=2)
            elif marcas & ENLACE:
                d.line(linea, fill=colores[detalle & 15], width=3)
            elif marcas & ALPINA:
                d.line(linea, fill=colores[detalle & 15], width=6, joint="curve")
            else:
                trazo = "#00897b" if marcas & FONDO else "#a0522d"
                for a, b in zip(linea, linea[1:]):
                    largo = math.dist(a, b)
                    for i in range(0, int(largo), 24):
                        t0, t1 = i / largo, min(1, (i + 14) / largo)
                        d.line([(a[0] + (b[0] - a[0]) * t0, a[1] + (b[1] - a[1]) * t0),
                                (a[0] + (b[0] - a[0]) * t1, a[1] + (b[1] - a[1]) * t1)], fill=trazo, width=4)
    puestos = set()
    for x in elementos:
        _, marcas, detalle, nom, ref, partes = x
        t = nom or ref
        if t and (t, marcas & REMONTE) not in puestos and marcas & (ALPINA | REMONTE):
            puestos.add((t, marcas & REMONTE))
            q = max(partes, key=len)
            a, b = xy(q[(len(q) - 1) // 2]), xy(q[len(q) // 2])
            rotulo(((a[0] + b[0]) / 2, (a[1] + b[1]) / 2), t, "#5b3a8e" if marcas & REMONTE else "#000000")
    leyenda = f"{nombre} · datos del {capa.fecha} · verde/azul/rojo/negro: pistas · morado: remontes · " \
              "discontinua marrón: esquí de montaña"
    d.rectangle([0, 0, ancho, 40], fill="#eeeeee")
    d.text((12, 8), leyenda, fill="black", font=letra)
    TRABAJO.mkdir(parents=True, exist_ok=True)
    ruta = TRABAJO / f"{nombre.lower()}.png"
    img.save(ruta)
    print(f"Imagen: {ruta} ({ancho}×{alto})")


# ------------------------------------------------------------------ refugios

# Un correo o un teléfono escrito donde no toca es casi siempre el de una persona: no se guarda.
# El teléfono del refugio solo va en «telefono».
CORREO = re.compile(r"\S*@\S*|\b[\w.+-]+\s*\(at\)\s*[\w-]+\.\w+", re.IGNORECASE)
# Con prefijo «+», precedido de «tel», en grupos como se escriben, o nueve cifras seguidas o más. Los
# códigos de cabaña con guiones («009-01-30-10») no son teléfonos.
TELEFONO_SUELTO = re.compile(
    r"\+\d[\d ./()-]{6,}\d|\b0\d(?:[ .]\d{2}){4}\b"
    r"|(?:\btel\b|\btlf\b|\bphone\b|telefono|teléfono|téléphone|\bmob\b)\.?\s*:?\s*[+(]?\d[\d ./()-]{6,}\d"
    r"|\b0\d{2,3}[ /]\d{3}[ .]?\d{3,4}\b|\b\d{3}[ .]\d{3}[ .]\d{3,4}\b|\b\d{9,}\b", re.IGNORECASE)


def limpiar_refugio(r):
    """La ficha sin correos en ningún campo ni teléfonos fuera de «telefono»."""
    r = dict(r)
    if "@" in r.get("web", ""):
        del r["web"]
    if "@" in r.get("telefono", ""):
        del r["telefono"]
    if "nombre" in r:
        nombre = TELEFONO_SUELTO.sub("", CORREO.sub("", r["nombre"]))
        if nombre != r["nombre"]:
            nombre = " ".join(nombre.split()).strip(" -,;:/()|")
            if nombre:
                r["nombre"] = nombre
            else:
                del r["nombre"]
    return r


def escribir_refugios(ruta, salida):
    crudo = json.dumps(salida, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    ruta.write_bytes(gzip.compress(crudo, 9, mtime=0))


def limpiar_refugios(*rutas):
    """Pasa el filtro por archivos ya hechos, sin cambiar nada más (no hace falta OpenStreetMap)."""
    for ruta in rutas or [SALIDA / "refugios.json.gz"]:
        ruta = pathlib.Path(ruta)
        datos = json.loads(gzip.decompress(ruta.read_bytes()))
        antes = datos["refugios"]
        datos["refugios"] = [limpiar_refugio(r) for r in antes]
        escribir_refugios(ruta, datos)
        print(f"{ruta}: {sum(a != b for a, b in zip(antes, datos['refugios']))} fichas limpiadas de {len(antes)}")


def refugios():
    """Solo de archivos de OpenStreetMap que ya estén en el ordenador: la consulta del mundo
    (work/mapas/datos/refugios/mundo.osm) si existe y, si no, los recortes de las zonas."""
    import osmium
    mundo = DATOS / "refugios" / "mundo.osm"
    archivos = [mundo] if mundo.exists() else sorted((DATOS / "recortes").glob("*/zona.osm.pbf"))
    if not archivos:
        raise SystemExit("No hay ningún recorte de OpenStreetMap: no se hacen refugios")

    def numero(v, minimo, maximo):
        try:
            n = float(str(v).replace(",", ".").replace("m", "").strip())
        except ValueError:
            return None
        return n if minimo <= n <= maximo else None

    lista = {}
    for archivo in archivos:
        for o in osmium.FileProcessor(str(archivo)).with_areas():
            if o.is_relation() or (o.is_area() and o.from_way()):
                continue
            t = o.tags
            turismo = t.get("tourism")
            basico = t.get("amenity") == "shelter" and t.get("shelter_type") == "basic_hut"
            if turismo not in ("alpine_hut", "wilderness_hut") and not basico:
                continue
            if o.is_node():
                lat, lon, clave = o.location.lat, o.location.lon, f"n{o.id}"
            elif o.is_way():
                p = [(n.location.lat, n.location.lon) for n in o.nodes if n.location.valid()]
                if not p:
                    continue
                if len(p) > 1 and p[0] == p[-1]:
                    p = p[:-1]
                lat, lon, clave = sum(x[0] for x in p) / len(p), sum(x[1] for x in p) / len(p), f"w{o.id}"
            else:  # relación (edificio con patio, varias partes…)
                p = [(n.lat, n.lon) for anillo in o.outer_rings() for n in anillo]
                if not p:
                    continue
                lat, lon = sum(x[0] for x in p) / len(p), sum(x[1] for x in p) / len(p)
                clave = f"r{o.orig_id()}"
            nombre = texto(t.get("name"), 100)
            if t.get("disused") == "yes" or t.get("access") in ("private", "no"):
                continue
            bajo = nombre.lower()
            if any(x in bajo for x in ("vivac", "bivouac", "bivacco", "bivac", "biwak")):
                tipo = "vivac"
            elif turismo == "alpine_hut":
                tipo = "guardado"
            elif turismo == "wilderness_hut" or basico:
                tipo = "libre"
            else:
                tipo = "otro"
            alt = numero(t.get("ele", ""), -430, 8900)
            plazas = numero(t.get("capacity") or t.get("beds") or "", 1, 2000)
            web = texto(t.get("website") or t.get("contact:website"), 200)
            tel = texto((t.get("phone") or t.get("contact:phone") or "").split(";")[0], 40)
            fecha = o.timestamp
            r = {"id": clave, "nombre": nombre, "lat": round(lat, 5), "lon": round(lon, 5), "tipo": tipo,
                 "alt": alt, "plazas": int(plazas) if plazas else None, "telefono": tel,
                 "web": web if web.startswith(("http://", "https://")) else "",
                 "fecha": fecha.strftime("%Y-%m") if fecha and fecha.year > 2000 else ""}
            lista[clave] = limpiar_refugio({k: v for k, v in r.items() if v not in (None, "")})
    orden = sorted(lista.values(), key=lambda r: (r.get("nombre", ""), r["id"]))
    salida = {"version": 1, "fecha": datetime.date.fromtimestamp(archivos[0].stat().st_mtime).isoformat(),
              "cobertura": ["mundo"] if mundo.exists() else [a.parent.name for a in archivos], "refugios": orden}
    SALIDA.mkdir(parents=True, exist_ok=True)
    escribir_refugios(SALIDA / "refugios.json.gz", salida)
    print(f"Refugios: {len(orden)} ({dict(collections.Counter(r['tipo'] for r in orden))}), "
          f"con nombre {sum('nombre' in r for r in orden)}, con fecha {sum('fecha' in r for r in orden)}, "
          f"{(SALIDA / 'refugios.json.gz').stat().st_size} bytes")
    if not mundo.exists():  # con el mundo entero serían decenas de miles de líneas
        for r in orden:
            print("  ", r.get("tipo"), r.get("nombre", "(sin nombre)"), r.get("alt", ""), r.get("plazas", ""),
                  r.get("fecha", ""))
    total = sum(f.stat().st_size for f in SALIDA.glob("*") if f.is_file())
    print(f"Capa completa: {mb(total)} (límite {LIMITE_MB} MB)")
    if total > LIMITE_MB * 2 ** 20:
        raise SystemExit("La capa pasa del límite")


if __name__ == "__main__" and sys.argv[1:2] == ["limpiar-refugios"]:
    limpiar_refugios(*sys.argv[2:])
elif __name__ == "__main__":
    que = sys.argv[1] if len(sys.argv) > 1 else ""
    ordenes = {"pistas": [pistas], "refugios": [refugios], "comprobar": [comprobar],
               "todo": [pistas, refugios, comprobar]}
    if que not in ordenes:
        raise SystemExit(__doc__)
    for paso in ordenes[que]:
        paso()
