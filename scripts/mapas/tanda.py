#!/usr/bin/env python3
"""Fabrica y publica zonas por tandas con poco disco (se usa con work/mapas/venv/bin/python).

  tanda.py fabricar <zona>…   baja cada región de Geofabrik UNA vez para todas las zonas pedidas, la recorta,
                              la borra, fabrica cada zona, la mide y saca work/mapas/capturas/<zona>.png
  tanda.py subir <zona>…      sube (publicar.py la baja y compara la SHA-256) y solo entonces borra lo local
  tanda.py catalogo           firma y publica el catálogo

Se puede repetir tras un corte. Todo queda apuntado en work/mapas/registro/avance.txt.
"""
import datetime
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import time

from PIL import Image

from comun import GUIONES, RAIZ, W, area_km2, zona

UMBRAL_KB = 60
VERSION = "mapas-alpes"
AVANCE = W / "registro" / "avance.txt"
PY = sys.executable
CUADRO = ["systemd-run", "--user", "--scope", "-q", "-p", "MemoryMax=4G", "nice", "-n", "10"]


def apunta(texto):
    linea = f"{datetime.datetime.now():%d-%m %H:%M} {texto}"
    print(linea, flush=True)
    with open(AVANCE, "a", encoding="utf-8") as f:
        f.write(linea + "\n")


def libre():
    return shutil.disk_usage(W).free / 2 ** 30


def publicadas():
    r = W / "registro" / "publicadas.json"
    return json.loads(r.read_text()) if r.exists() else {}


def mbtiles(i):
    return W / "out" / i / f"{i}.mbtiles"


def parte(i, region):
    return W / "datos" / "recortes" / i / f"{region.rsplit('/', 1)[-1]}.osm.pbf"


def guion(codigo, *args):
    subprocess.run([*CUADRO, PY, "-c", f"import sys; sys.path.insert(0, {str(GUIONES)!r}); " + codigo, *args],
                   check=True)


def recortar(idents):
    zonas = {i: zona(i) for i in idents}
    for i in idents:
        guion("import datos; from comun import zona; datos.comprobar_rectangulo(zona(sys.argv[1]))", i)
    faltan = {}
    for i, z in zonas.items():
        if (z["datos"] / "zona.osm.pbf").exists():
            continue
        for r in z["geofabrik"]:
            if not parte(i, r).exists():
                faltan.setdefault(r, []).append(i)
    for region, suyas in sorted(faltan.items()):
        espera = time.time()
        while libre() < float(os.environ.get("MINIMO_INICIO", 26.2)) and time.time() - espera < 2400:  # sitio para el archivo grande sin bajar de 25
            time.sleep(20)
        apunta(f"{region}: se baja y se recorta para {' '.join(suyas)} (libres {libre():.1f} GB)")
        guion("import datos; datos.bajar_region(sys.argv[1])", region)
        guion("import datos; datos.recortar_partes(datos.bajar_region(sys.argv[1]), sys.argv[2:])",
              region, *suyas)  # una sola lectura para todas (Cortar.java)
        (W / "datos" / "geofabrik" / f"{region.rsplit('/', 1)[-1]}-latest.osm.pbf").unlink()


def centro_de_nieve(rect):
    """La estación con más pistas del rectángulo (o el centro) para mirar de cerca."""
    import gzip
    o, s, e, n = rect
    mejor, punto = -1, ((o + e) / 2, (s + n) / 2, "centro")
    for f in json.load(gzip.open(W / "datos" / "openskidata" / "ski_areas.geojson.gz"))["features"]:
        c = f["geometry"]["coordinates"]
        while isinstance(c[0], list):
            c = c[0]
        if not (o + 0.05 < c[0] < e - 0.05 and s + 0.05 < c[1] < n - 0.05):
            continue
        p = f["properties"]
        km = sum(v.get("lengthInKm", 0) for v in
                 (p.get("statistics") or {}).get("runs", {}).get("byActivity", {})
                 .get("downhill", {}).get("byDifficulty", {}).values())
        if km > mejor:
            mejor, punto = km, (c[0], c[1], p.get("name") or "estación")
    return punto


def captura(i):
    from capturas import vista
    z = zona(i)
    db = sqlite3.connect(f"file:{mbtiles(i)}?mode=ro", uri=True)
    o, s, e, n = z["rectangulo"]
    lon, lat, nombre = centro_de_nieve(z["rectangulo"])
    lienzo = Image.new("RGB", (880, 978), "white")
    for k, (x, y, nivel) in enumerate((((o + e) / 2, (s + n) / 2, 11), (lon, lat, 14))):
        lienzo.paste(vista(db, 384, 15, x, y, nivel).resize((440, 978), Image.LANCZOS), (k * 440, 0))
    destino = W / "capturas" / f"{i}.png"
    lienzo.save(destino)
    return destino, nombre


def esperar_compilacion():
    """Si otra tarea está compilando (Gradle), se espera: memoria y disco son de todos."""
    while not subprocess.run(["pgrep", "-f", "GradleWrapperMain"], capture_output=True).returncode:
        time.sleep(20)


def fabricar(idents):
    hechas = publicadas()
    idents = [i for i in idents if i not in hechas and not mbtiles(i).exists()]
    if not idents:
        return
    esperar_compilacion()
    recortar(idents)
    for k, i in enumerate(idents):
        esperar_compilacion()
        espera = time.time()
        while libre() < float(os.environ.get("MINIMO_INICIO", 25.5)) and time.time() - espera < 2400:  # otra tarea puede estar ocupando disco un rato
            time.sleep(20)
        if libre() < float(os.environ.get("MINIMO_INICIO", 25.5)):
            apunta(f"PARADA antes de {i}: solo {libre():.1f} GB libres")
            raise SystemExit(3)
        t = time.time()
        z = zona(i)
        with open(W / "registro" / f"fabricar-{i}.log", "w") as f:
            r = subprocess.run([*CUADRO, str(GUIONES / "fabricar-zona.sh"), i], stdout=f, stderr=f,
                               env={**os.environ, "SIN_PISTAS": "1"})
        if r.returncode:
            apunta(f"{i}: FALLÓ la fabricación (ver registro/fabricar-{i}.log)")
            continue
        (z["salida"] / "dibujo.mbtiles").unlink(missing_ok=True)
        kb = mbtiles(i).stat().st_size / 1024 / area_km2(z["rectangulo"])
        destino, nombre = captura(i)
        medidas = (z["salida"] / "medidas.txt").read_text()
        sano = "Archivo: ok" in medidas and "rotas 0" in medidas and "NO COINCIDE" not in medidas
        apunta(f"{i}: fabricada {mbtiles(i).stat().st_size / 2 ** 20:.0f} MB, {area_km2(z['rectangulo']):.0f} km², "
               f"{kb:.1f} KB/km², {'sana' if sano else 'REVISAR medidas'}, {time.time() - t:.0f} s, "
               f"captura con {nombre} (libres {libre():.1f} GB)")
        # Los cuadros de altitud que no necesita ninguna de las tres siguientes se borran.
        quedan = set()
        for j in idents[k + 1:k + 4]:
            o, s, e, n = zona(j)["con_margen"]
            quedan |= {(la, lo) for la in range(int(s), int(n) + 1) for lo in range(int(o), int(e) + 1)}
        for c in (W / "datos" / "altitud").glob("*.tif"):
            trozos = c.stem.split("_")
            if (int(trozos[4][1:]), int(trozos[6][1:])) not in quedan:
                c.unlink()


def subir(idents):
    for i in idents:
        z = zona(i)
        if i not in publicadas():
            kb = mbtiles(i).stat().st_size / 1024 / area_km2(z["rectangulo"])
            if kb > UMBRAL_KB:
                apunta(f"{i}: NO se sube, pesa {kb:.1f} KB/km² (umbral {UMBRAL_KB})")
                continue
            t = time.time()
            subprocess.run(["nice", "-n", "10", PY, str(GUIONES / "publicar.py"), "zona", VERSION, i], check=True)
            apunta(f"{i}: subida, bajada y SHA-256 igual ({time.time() - t:.0f} s)")
        mbtiles(i).unlink(missing_ok=True)
        (z["salida"] / "dibujo.mbtiles").unlink(missing_ok=True)
        shutil.rmtree(z["datos"], ignore_errors=True)


def catalogo():
    subprocess.run([PY, str(GUIONES / "publicar.py"), "catalogo", str(RAIZ / "private" / "llave-catalogo.pem")],
                   check=True)
    apunta(f"catálogo publicado con {len(publicadas())} zonas")


if __name__ == "__main__":
    os.environ["PYTHONDONTWRITEBYTECODE"] = "1"
    {"fabricar": lambda: fabricar(sys.argv[2:]), "subir": lambda: subir(sys.argv[2:]), "catalogo": catalogo}[sys.argv[1]]()
