"""Curvas de nivel (GeoJSON) y sombreado (PNG en Mercator) a partir de Copernicus.

  curvas.py <zona>
"""
import json
import math
import sys

import contourpy
import numpy as np
from PIL import Image

from comun import W, zona
from datos import altitud

AMPLIAR = 2            # puntos de sombra por cada punto de altitud
TEXTURA_MAX = 10000    # lado mayor de la imagen de sombra
FRANJA = 512


def mosaico(z):
    """Devuelve (lons, lats, alturas) del rectángulo con margen; lats de norte a sur."""
    cuadros = altitud(z)
    imagenes = {(la, lo): np.asarray(Image.open(r), dtype=np.float32) for la, lo, r in cuadros}
    alto, ancho = max(a.shape for a in imagenes.values())
    # Al norte de 50°, 60° o 70° Copernicus trae menos puntos a lo ancho: se igualan.
    imagenes = {k: a if a.shape == (alto, ancho) else
                np.asarray(Image.fromarray(a, "F").resize((ancho, alto), Image.BILINEAR)) for k, a in imagenes.items()}
    o, s, e, n = z["con_margen"]
    # Píxeles contados desde el meridiano 0 y el ecuador (sur positivo hacia abajo).
    c0, c1 = math.floor(o * ancho), math.ceil(e * ancho) + 1
    f0, f1 = math.floor(-n * alto), math.ceil(-s * alto) + 1
    todo = np.zeros((f1 - f0, c1 - c0), np.float32)
    for (la, lo), a in imagenes.items():
        x, y = lo * ancho - c0, -(la + 1) * alto - f0
        xa, ya = max(x, 0), max(y, 0)
        xb, yb = min(x + a.shape[1], todo.shape[1]), min(y + a.shape[0], todo.shape[0])
        if xb > xa and yb > ya:
            todo[ya:yb, xa:xb] = a[ya - y:yb - y, xa - x:xb - x]
    lons = np.arange(c0, c1) / ancho
    lats = -np.arange(f0, f1) / alto
    return lons, lats, todo


def suavizar(a):
    for eje in (0, 1):
        p = np.pad(a, [(1, 1) if i == eje else (0, 0) for i in range(2)], mode="edge")
        n = p.shape[eje]
        a = (p.take(range(0, n - 2), eje) + 2 * a + p.take(range(2, n), eje)) / 4
    return a


def curvas(z, lons, lats, h, crudo):
    paso, maestra = z["curva_m"], z["maestra_m"]
    gen = contourpy.contour_generator(lons, lats, h)
    n = 0
    with open(z["datos"] / "curvas.geojson", "w") as f:
        f.write('{"type":"FeatureCollection","features":[')
        for nivel in range(paso * max(1, math.ceil(float(h.min()) / paso)), int(h.max()) + 1, paso):
            m = 2 if nivel % 500 == 0 else 1 if nivel % maestra == 0 else 0
            for linea in gen.lines(float(nivel)):
                # Fuera los anillos diminutos (árboles, rocas sueltas).
                if len(linea) < 8 and np.allclose(linea[0], linea[-1]):
                    continue
                coords = ",".join(f"[{x:.5f},{y:.5f}]" for x, y in linea.tolist())
                f.write(("," if n else "") + '{"type":"Feature","properties":{"ele":%d,"m":%d},'
                        '"geometry":{"type":"LineString","coordinates":[%s]}}' % (nivel, m, coords))
                n += 1
        curvas_hechas = n
        # El mar: en Copernicus es exactamente 0. (OpenStreetMap solo trae la línea de costa.)
        mar = contourpy.contour_generator(lons, lats, (crudo == 0).astype(np.float32), fill_type="OuterOffset")
        for puntos, cortes in zip(*mar.filled(0.5, 2.0)):
            if len(puntos) < 40:
                continue
            anillos = ",".join("[" + ",".join(f"[{x:.5f},{y:.5f}]" for x, y in puntos[a:b].tolist()) + "]"
                               for a, b in zip(cortes[:-1], cortes[1:]))
            f.write(("," if n else "") + '{"type":"Feature","properties":{"mar":1},'
                    '"geometry":{"type":"Polygon","coordinates":[%s]}}' % anillos)
            n += 1
        f.write("]}")
    print(f"  {curvas_hechas} curvas, {n - curvas_hechas} trozos de mar")


def ampliar(h):
    """Altitud con el doble de puntos (bicúbica): sin esto, a 30 m se ven bandas en la sombra."""
    alto, ancho = h.shape
    factor = min(AMPLIAR, TEXTURA_MAX / max(alto, ancho))
    nuevo = (round(ancho * factor), round(alto * factor))
    return np.asarray(Image.fromarray(h, "F").resize(nuevo, Image.BICUBIC), dtype=np.float32)


def sombreado(z, lons, lats, h):
    h = ampliar(h)
    for _ in range(3):
        h = suavizar(h)
    alto, ancho = h.shape
    dy = 111130 * abs(lats[0] - lats[-1]) / (alto - 1)
    dx = 111320 * math.cos(math.radians(lats.mean())) * (lons[-1] - lons[0]) / (ancho - 1)
    az, al = math.radians(315), math.radians(45)
    luz = np.array([math.sin(az) * math.cos(al), math.cos(az) * math.cos(al), math.sin(al)], np.float32)
    exag = 1.4

    # Filas repartidas como en Mercator, que es como se dibuja el mapa.
    merc = lambda f: np.arcsinh(np.tan(np.radians(f)))
    lat_m = np.degrees(np.arctan(np.sinh(np.linspace(merc(lats[0]), merc(lats[-1]), alto))))
    lat_h = np.linspace(lats[0], lats[-1], alto)
    pos = np.interp(-lat_m, -lat_h, np.arange(alto)).astype(np.float32)

    rgba = np.zeros((alto, ancho, 4), np.uint8)
    for a in range(0, alto, FRANJA):  # por franjas, para no llenar la memoria
        p = pos[a:a + FRANJA]
        i = np.clip(p.astype(np.int32), 0, alto - 2)
        t = (p - i)[:, None]
        ini = max(int(i[0]) - 1, 0)
        fin = min(int(i[-1]) + 3, alto)
        gy, gx = np.gradient(h[ini:fin], np.float32(dy), np.float32(dx))
        gy = -gy  # las filas van de norte a sur
        norm = np.sqrt((gx * exag) ** 2 + (gy * exag) ** 2 + 1)
        d = (-gx * exag * luz[0] - gy * exag * luz[1] + luz[2]) / norm - luz[2]  # 0 en llano
        d = d[i - ini] * (1 - t) + d[i - ini + 1] * t
        trozo = rgba[a:a + FRANJA]
        sombra = d < 0
        trozo[sombra, :3] = (50, 60, 80)
        trozo[~sombra, :3] = (255, 252, 235)
        alfa = np.where(sombra, np.clip(-d * 0.75, 0, 0.45), np.clip(d * 0.7, 0, 0.3))
        trozo[..., 3] = np.rint(alfa * 255).astype(np.uint8)
    Image.fromarray(rgba, "RGBA").save(z["datos"] / "sombra.png", compress_level=3)
    print(f"  sombreado: {ancho}×{alto} puntos")
    esquinas = [[float(lons[0]), float(lats[0])], [float(lons[-1]), float(lats[0])],
                [float(lons[-1]), float(lats[-1])], [float(lons[0]), float(lats[-1])]]
    (z["datos"] / "sombra.json").write_text(json.dumps(esquinas))


if __name__ == "__main__":
    zz = zona(sys.argv[1])
    zz["datos"].mkdir(parents=True, exist_ok=True)
    lo, la, al = mosaico(zz)
    print(f"  altitud: {al.shape[1]}×{al.shape[0]} puntos, de {al.min():.0f} a {al.max():.0f} m")
    s = suavizar(al)
    curvas(zz, lo, la, s, al)
    for _ in range(5):  # el sombreado, más suave: con 30 m salen cuadros
        s = suavizar(s)
    sombreado(zz, lo, la, s)
