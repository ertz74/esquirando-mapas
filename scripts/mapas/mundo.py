#!/usr/bin/env python3
"""Fabrica y publica las zonas del mundo, una región cada vez y reanudable.

  mundo.py <espana|andes|norteamerica|europa|asia|oceania|africa> [--sin-subir zona,zona…]
  mundo.py catalogo          firma, comprueba con el lector de la app (si se da) y publica

Agrupa las zonas que comparten archivo de Geofabrik para bajarlo una sola vez. Apunta en
work/mapas/registro/avance.txt y cuenta los bytes bajados en registro/descargado-mundo.txt (tope 25 GB).
"""
import json
import math
import os
import shutil
import subprocess
import sys
import time

import tanda
from comun import GUIONES, W, area_km2, zona

BLOQUES = (("espana", 0, 6), ("andes", 6, 12), ("norteamerica", 12, 27), ("europa", 27, 49), ("asia", 49, 54),
           ("oceania", 54, 58), ("africa", 58, 59))
MINIMO = 28.0
os.environ["CUENTA_DESCARGA"] = str(W / "registro" / "descargado-mundo.txt")


def ocupado_mio(idents):
    return sum(f.stat().st_size for i in idents for f in (W / "datos" / "recortes" / i).glob("*")) / 2 ** 30


def otros_en_marcha():
    return any(not subprocess.run(["pgrep", *a], capture_output=True).returncode
               for a in (["-f", "GradleWrapperMain"], ["qemu-system"]))


def esperar(idents, para):
    """Sin gradle ni emulador y con 28 GiB (contando lo que ya ocupan mis propios recortes)."""
    desde, dicho = time.time(), 0
    while True:
        otros, hay = otros_en_marcha(), tanda.libre()
        if not otros and hay + ocupado_mio(idents) >= MINIMO and hay >= 26:
            return
        motivo = "hay gradle o un emulador en marcha" if otros else f"solo {hay:.1f} GiB libres"
        if time.time() - dicho > 1800:
            tanda.apunta(f"espero antes de {para}: {motivo}")
            dicho = time.time()
        if time.time() - desde > (8 * 3600 if otros else 2700):
            tanda.apunta(f"PARADA antes de {para}: {motivo}")
            raise SystemExit(3)
        time.sleep(30)


def grupos(idents):
    """Zonas unidas por algún archivo de Geofabrik común."""
    r = []
    for i in idents:
        regiones, suyas = set(zona(i)["geofabrik"]), [i]
        for g in r[:]:
            if g[0] & regiones:
                regiones |= g[0]
                suyas = g[1] + suyas
                r.remove(g)
        r.append((regiones, suyas))
    return [g[1] for g in r]


def cuadros(i):
    o, s, e, n = zona(i)["con_margen"]
    return {f"{'N' if la >= 0 else 'S'}{abs(la):02d}_00_{'E' if lo >= 0 else 'W'}{abs(lo):03d}"
            for la in range(math.floor(s), math.floor(n) + 1) for lo in range(math.floor(o), math.floor(e) + 1)}


def fabricar_una(i, grupo):
    z, t = zona(i), time.time()
    with open(W / "registro" / f"fabricar-{i}.log", "w") as f:
        def paso(orden, **kw):
            return subprocess.run(orden, stdout=f, stderr=f, **kw).returncode
        codigo = (f"import sys; sys.path.insert(0, {str(GUIONES)!r}); import datos, nombres_mundo; from comun import zona\n"
                  "z = zona(sys.argv[1]); datos.altitud(z); datos.osm(z)\n"
                  "nombres_mundo.preparar(sys.argv[1])")
        if paso([*tanda.CUADRO, sys.executable, "-c", codigo, i]) or \
           paso([*tanda.CUADRO, str(GUIONES / "fabricar-zona.sh"), i], env={**os.environ, "SIN_PISTAS": "1"}):
            tanda.apunta(f"{i}: FALLÓ la fabricación (ver registro/fabricar-{i}.log)")
            return False
    (z["salida"] / "dibujo.mbtiles").unlink(missing_ok=True)
    kb = tanda.mbtiles(i).stat().st_size / 1024 / area_km2(z["rectangulo"])
    _, nombre = tanda.captura(i)
    medidas = (z["salida"] / "medidas.txt").read_text()
    sano = "Archivo: ok" in medidas and "rotas 0" in medidas and "NO COINCIDE" not in medidas
    tanda.apunta(f"{i}: fabricada {tanda.mbtiles(i).stat().st_size / 2 ** 20:.0f} MB, {kb:.1f} KB/km², "
                 f"{'sana' if sano else 'REVISAR medidas'}, {time.time() - t:.0f} s, captura con {nombre} "
                 f"(libres {tanda.libre():.1f} GiB)")
    return sano


def region(nombre, sin_subir):
    d = json.loads((GUIONES / "zonas-def.json").read_text())["propuestas_mundo"]
    a, b = next((a, b) for n, a, b in BLOQUES if n == nombre)
    tanda.VERSION = f"mapas-{nombre}"
    todas = [z["id"] for z in d[a:b]]
    pendientes = [i for i in todas if i not in tanda.publicadas()]
    for grupo in grupos(pendientes):
        faltan = [i for i in grupo if not tanda.mbtiles(i).exists()]
        if faltan:
            esperar(faltan, faltan[0])
            os.environ["MINIMO_INICIO"] = "26.2"
            tanda.recortar(faltan)
        for k, i in enumerate(grupo):
            if not tanda.mbtiles(i).exists():
                esperar(grupo[k:], i)
                if not fabricar_una(i, grupo):
                    continue
            if i in sin_subir:
                tanda.apunta(f"{i}: queda sin subir hasta mirar la captura")
            else:
                tanda.subir([i])
            quedan = set().union(*(cuadros(j) for j in grupo[k + 1:])) if grupo[k + 1:] else set()
            for c in (W / "datos" / "altitud").glob("*.tif"):
                if not any(q in c.name.replace("_00_DEM", "") for q in quedan):
                    c.unlink()
    hechas = sum(i in tanda.publicadas() for i in todas)
    cuenta = W / "registro" / "descargado-mundo.txt"
    bajado = int(cuenta.read_text()) / 1e9 if cuenta.exists() else 0
    tanda.apunta(f"REGIÓN {nombre}: {hechas} de {len(todas)} publicadas; bajados en total {bajado:.2f} GB")


if __name__ == "__main__":
    os.environ["PYTHONDONTWRITEBYTECODE"] = "1"
    sys.dont_write_bytecode = True
    if sys.argv[1] == "catalogo":
        tanda.catalogo()
    else:
        region(sys.argv[1], sys.argv[3].split(",") if sys.argv[2:3] == ["--sin-subir"] else [])
