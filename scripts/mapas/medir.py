"""Vigila la fabricación (memoria y disco) y mide el resultado.

  medir.py vigilar <pid> <salida.json>   (mientras fabricar-zona.sh trabaja)
  medir.py <zona> [archivo.mbtiles]      (peso, teselas y lectura de 1.000 al azar)
  medir.py comparar <a.mbtiles> <b.mbtiles>   (mismo mapa dibujado con otros bloques:
                                              donde difieren puede haber un nombre cortado)
"""
import hashlib
import io
import json
import os
import pathlib
import random
import shutil
import sqlite3
import sys
import time

from PIL import Image, ImageChops

from comun import W, area_km2, rango_teselas, zona


def ocupado(carpeta):
    total = 0
    for raiz, _, archivos in os.walk(carpeta):
        for a in archivos:
            try:
                total += os.lstat(os.path.join(raiz, a)).st_blocks * 512
            except FileNotFoundError:
                pass
    return total


def memoria_arbol(raiz):
    """Suma de la memoria residente del proceso y todos sus descendientes."""
    hijos, rss = {}, {}
    for pid in filter(str.isdigit, os.listdir("/proc")):
        try:
            with open(f"/proc/{pid}/status") as f:
                datos = dict(l.split(":", 1) for l in f if ":" in l)
        except OSError:
            continue
        hijos.setdefault(int(datos["PPid"]), []).append(int(pid))
        rss[int(pid)] = int(datos.get("VmRSS", "0 kB").split()[0]) * 1024
    total, cola = 0, [raiz]
    while cola:
        p = cola.pop()
        if p != os.getpid():
            total += rss.get(p, 0)
        cola += hijos.get(p, [])
    return total


def vigilar(pid, salida):
    antes, libre = ocupado(W), shutil.disk_usage(W).free
    pico_mem = pico_disco = 0
    minimo = libre
    while os.path.exists(f"/proc/{pid}"):
        pico_mem = max(pico_mem, memoria_arbol(pid))
        pico_disco = max(pico_disco, ocupado(W))
        minimo = min(minimo, shutil.disk_usage(W).free)
        with open(salida, "w") as f:
            json.dump({"memoria_pico_gb": pico_mem / 2 ** 30, "carpeta_antes_gb": antes / 2 ** 30,
                       "carpeta_pico_gb": pico_disco / 2 ** 30, "libre_minimo_gb": minimo / 2 ** 30,
                       "libre_antes_gb": libre / 2 ** 30}, f)
        time.sleep(1)


def revisar(z, ruta, db):
    """Todas las teselas: que estén, que se abran y que ninguna venga vacía (de un solo color)."""
    sano = db.execute("PRAGMA integrity_check").fetchone()[0]
    esperadas = 0
    for n in range(z["zoom_min"], z["zoom_max"] + 1):
        x0, y0, x1, y1 = rango_teselas(z["rectangulo"], n)
        esperadas += (x1 - x0 + 1) * (y1 - y0 + 1)
    hay, vacias, rotas, lados, mar = 0, [], 0, set(), 0
    for n, x, y, d in db.execute("SELECT zoom_level, tile_column, tile_row, tile_data FROM tiles"):
        hay += 1
        try:
            img = Image.open(io.BytesIO(d))
            img.load()
        except Exception:
            rotas += 1
            continue
        lados.add(img.size)
        lisa = img.convert("RGBA").getextrema()
        if all(b - a <= 3 for a, b in lisa) and lisa[2][0] > lisa[0][0] + 40:
            mar += 1  # todo azul: mar abierto
        elif all(a == b for a, b in lisa):
            vacias.append(f"{n}/{x}/{2 ** n - 1 - y}")
    h = hashlib.sha256()
    with open(ruta, "rb") as f:
        for trozo in iter(lambda: f.read(1 << 20), b""):
            h.update(trozo)
    anotada = ruta.with_suffix(".sha256").read_text().split()[0]
    print(f"Archivo: {sano}; teselas {hay} de {esperadas}; rotas {rotas}; vacías {len(vacias)} {vacias[:5]}; de mar {mar}; "
          f"tamaños {sorted(lados)}")
    print(f"SHA-256: {h.hexdigest()} ({'coincide' if h.hexdigest() == anotada else 'NO COINCIDE'})")


def medir(ident, ruta=None):
    z = zona(ident)
    ruta = pathlib.Path(ruta or z["salida"] / f"{ident}.mbtiles")
    db = sqlite3.connect(f"file:{ruta}?mode=ro", uri=True)
    claves = db.execute("SELECT zoom_level, tile_column, tile_row FROM tiles").fetchall()
    por_nivel = {n: (c, b) for n, c, b in db.execute(
        "SELECT zoom_level, count(*), sum(length(tile_data)) FROM tiles GROUP BY 1")}
    random.seed(1)
    tiempos = []
    for k in random.sample(claves, min(1000, len(claves))):
        t = time.perf_counter()
        d = db.execute("SELECT tile_data FROM tiles WHERE zoom_level=? AND tile_column=? AND tile_row=?",
                       k).fetchone()[0]
        Image.open(io.BytesIO(d)).load()
        tiempos.append((time.perf_counter() - t) * 1000)
    peso, area = os.path.getsize(ruta), area_km2(z["rectangulo"])
    print(f"Superficie: {area:.0f} km²")
    print(f"Peso: {peso / 2 ** 20:.1f} MB = {peso / 1024 / area:.1f} KB por km²")
    print(f"Teselas: {len(claves)}")
    for n, (c, b) in sorted(por_nivel.items()):
        print(f"  nivel {n}: {c} teselas, {b / 2 ** 20:.1f} MB, {b / c / 1024:.1f} KB de media")
    tiempos.sort()
    print(f"Lectura y descodificación en este ordenador: media {sum(tiempos) / len(tiempos):.2f} ms, "
          f"95 % por debajo de {tiempos[int(len(tiempos) * 0.95)]:.2f} ms, peor {tiempos[-1]:.2f} ms")
    revisar(z, ruta, db)


def comparar(a, b):
    da, db = (sqlite3.connect(f"file:{r}?mode=ro", uri=True) for r in (a, b))
    distintas, total = [], 0
    for z, x, y, d in da.execute("SELECT zoom_level, tile_column, tile_row, tile_data FROM tiles"):
        e = db.execute("SELECT tile_data FROM tiles WHERE zoom_level=? AND tile_column=? AND tile_row=?",
                       (z, x, y)).fetchone()[0]
        total += 1
        dif = ImageChops.difference(Image.open(io.BytesIO(d)).convert("RGB"),
                                    Image.open(io.BytesIO(e)).convert("RGB")).convert("L")
        n = sum(dif.histogram()[60:])  # píxeles claramente distintos
        if n > 80:
            distintas.append((n, z, x, 2 ** z - 1 - y))
    print(f"{len(distintas)} de {total} teselas cambian a la vista")
    for n, z, x, y in sorted(distintas, reverse=True)[:8]:
        print(f"  {z}/{x}/{y}: {n} píxeles")


if __name__ == "__main__":
    if sys.argv[1] == "vigilar":
        vigilar(int(sys.argv[2]), sys.argv[3])
    elif sys.argv[1] == "comparar":
        comparar(sys.argv[2], sys.argv[3])
    else:
        medir(*sys.argv[1:3])
