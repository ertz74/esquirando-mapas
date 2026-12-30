"""Dice qué archivos de Geofabrik cubren un rectángulo, con el índice de Geofabrik ya guardado
(work/mapas/datos/indice/geofabrik-index-v1.json). Se escoge siempre la región más pequeña.

  regiones.py <oeste> <sur> <este> <norte>
"""
import json
import sys

import numpy as np

from comun import W

_cache = None
# Recortes que juntan varios países: repiten lo que ya dan los de cada país y pesan mucho más.
COMPUESTAS = {"alps", "dach", "britain-and-ireland", "south-africa-and-lesotho", "us", "us-midwest", "us-northeast",
              "us-pacific", "us-south", "us-west", "sea", "great-britain"}


def dentro(anillo, x, y):
    a = np.asarray(anillo, float)[:, :2]
    x0, y0 = a[:, 0], a[:, 1]
    x1, y1 = np.roll(x0, -1), np.roll(y0, -1)
    r = np.zeros(x.shape, bool)
    for i in np.nonzero((np.minimum(y0, y1) <= y.max()) & (np.maximum(y0, y1) >= y.min()))[0]:
        if y0[i] == y1[i]:
            continue
        cruza = (y0[i] > y) != (y1[i] > y)
        r ^= cruza & (x < (x1[i] - x0[i]) * (y - y0[i]) / (y1[i] - y0[i]) + x0[i])
    return r


def indice():
    global _cache
    if _cache is None:
        d = json.loads((W / "datos" / "indice" / "geofabrik-index-v1.json").read_text())
        fs = [f for f in d["features"] if f.get("geometry") and f["properties"].get("urls", {}).get("pbf")]
        padres = {f["properties"].get("parent") for f in fs}
        _cache = []
        for f in fs:
            p, g = f["properties"], f["geometry"]
            polis = g["coordinates"] if g["type"] == "MultiPolygon" else [g["coordinates"]]
            ruta = p["urls"]["pbf"].split("download.geofabrik.de/")[1].removesuffix("-latest.osm.pbf")
            _cache.append((p["id"], ruta, p["id"] not in padres, polis))
    return _cache


def mascara(polis, x, y):
    m = np.zeros(x.shape, bool)
    for poli in polis:
        a = np.asarray(poli[0], float)
        if a[:, 0].max() < x.min() or a[:, 0].min() > x.max() or a[:, 1].max() < y.min() or a[:, 1].min() > y.max():
            continue
        dentro_ = dentro(poli[0], x, y)
        for hueco in poli[1:]:
            dentro_ &= ~dentro(hueco, x, y)
        m |= dentro_
    return m


def regiones(rect, minimo=0.004):
    """[rutas] de las regiones sin subregiones que hacen falta (voraz: la que más terreno nuevo aporta)."""
    o, s, e, n = rect
    xs, ys = np.meshgrid(np.linspace(o, e, 90), np.linspace(s, n, 70))
    x, y = xs.ravel(), ys.ravel()
    cand = [(ruta, mascara(p, x, y)) for i, ruta, hoja, p in indice() if hoja and i not in COMPUESTAS]
    cand = [(r, m) for r, m in cand if m.any()]
    cubierto = np.zeros(x.shape, bool)
    elegidas = []
    while cand:
        ruta, m = max(cand, key=lambda c: (c[1] & ~cubierto).sum())
        if (m & ~cubierto).sum() < minimo * x.size:
            break
        elegidas.append(ruta)
        cubierto |= m
        cand = [c for c in cand if c[0] != ruta]
    return sorted(elegidas)


if __name__ == "__main__":
    print(regiones([float(v) for v in sys.argv[1:5]]))
