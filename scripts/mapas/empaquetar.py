"""Dibuja todas las teselas de una zona y las guarda como WebP en un MBTiles.

  empaquetar.py <zona> [--escala 1] [--calidad 80] [--zoom-max 15] [--procesos 4]
"""
import argparse
import concurrent.futures as cf
import datetime
import hashlib
import io
import json
import math
import sqlite3
import subprocess
import threading

from PIL import Image

from comun import GUIONES, W, rango_teselas, zona

BLOQUE = 8


def encargos(rect, zmin, zmax, lado_bloque=BLOQUE):
    for z in range(zmin, zmax + 1):
        x0, y0, x1, y1 = rango_teselas(rect, z)
        for bx in range(x0 // lado_bloque * lado_bloque, x1 + 1, lado_bloque):
            for by in range(y0 // lado_bloque * lado_bloque, y1 + 1, lado_bloque):
                a, b = max(bx, x0), max(by, y0)
                yield {"z": z, "x0": a, "y0": b,
                       "nx": min(bx + lado_bloque, x1 + 1) - a, "ny": min(by + lado_bloque, y1 + 1) - b}


def borrar_parcial(parcial):
    for extra in ("", "-wal", "-shm"):
        parcial.with_name(parcial.name + extra).unlink(missing_ok=True)


def huella(z, zmax, a):
    """Resume todo lo que cambia el dibujo: si es igual, lo ya dibujado vale."""
    h = hashlib.sha256()
    for nombre in ("estilo.json", "esquema.yml", "dibujar.mjs", "curvas.py"):
        h.update((GUIONES / nombre).read_bytes())
    datos = (z["datos"] / "zona.osm.pbf").stat()
    h.update(repr((z["rectangulo"], z["margen_grados"], z["zoom_min"], zmax, a.escala, a.calidad, a.bloque,
                   datos.st_size, int(datos.st_mtime))).encode())
    return h.hexdigest()


def main():
    p = argparse.ArgumentParser()
    p.add_argument("zona")
    p.add_argument("--escala", type=float)
    p.add_argument("--calidad", type=int, default=80)
    p.add_argument("--zoom-max", type=int)
    p.add_argument("--procesos", type=int, default=3)
    p.add_argument("--bloque", type=int, default=BLOQUE, help="teselas por lado en cada dibujo")
    p.add_argument("--nombre", help="nombre del archivo de salida, sin extensión")
    a = p.parse_args()
    z = zona(a.zona)
    zmax = a.zoom_max or z["zoom_max"]
    a.escala = a.escala or z["escala"]
    escala = int(a.escala) if a.escala == int(a.escala) else a.escala
    lado = int(256 * escala)
    z["salida"].mkdir(parents=True, exist_ok=True)
    destino = z["salida"] / f"{a.nombre or a.zona}.mbtiles"
    parcial = destino.with_suffix(".part")
    marca = huella(z, zmax, a)
    hecha = destino.with_suffix(".huella")
    if destino.exists() and hecha.exists() and hecha.read_text() == marca:
        print("  esta zona ya estaba fabricada con estos mismos datos y estilo: no se repite")
        return
    anterior = destino.with_suffix(".part-huella")
    if not anterior.exists() or anterior.read_text() != marca:  # cambió algo: lo cortado no sirve
        borrar_parcial(parcial)
    anterior.write_text(marca)

    db = sqlite3.connect(parcial, check_same_thread=False)
    db.executescript("""PRAGMA page_size=4096; PRAGMA journal_mode=WAL; PRAGMA synchronous=NORMAL;
      CREATE TABLE IF NOT EXISTS metadata(name TEXT, value TEXT);
      CREATE TABLE IF NOT EXISTS tiles(zoom_level INTEGER, tile_column INTEGER, tile_row INTEGER, tile_data BLOB);
      CREATE UNIQUE INDEX IF NOT EXISTS tile_index ON tiles(zoom_level, tile_column, tile_row);
      DELETE FROM metadata;""")
    ya = set(db.execute("SELECT zoom_level, tile_column, tile_row FROM tiles"))
    cerrojo = threading.Lock()
    codificador = cf.ThreadPoolExecutor(8)
    lista = list(encargos(z["rectangulo"], z["zoom_min"], zmax, a.bloque))
    total = sum(t["nx"] * t["ny"] for t in lista)
    hechas = [0]
    # Un bloque está hecho si tiene todas sus teselas.
    pendientes_de = [t for t in lista
                     if any((t["z"], t["x0"] + i, 2 ** t["z"] - 1 - t["y0"] - j) not in ya
                            for i in range(t["nx"]) for j in range(t["ny"]))]
    if ya:
        print(f"  se continúa: quedan {len(pendientes_de)} de {len(lista)} bloques")

    oeste, sur, este, norte = z["con_margen"]

    def recortar(img, zz, x, y):
        """Transparente fuera de la zona: ahí la app enseña su mapa del mundo."""
        n = 2 ** zz
        px = lambda lon: round(((lon + 180) / 360 * n - x) * lado)
        py = lambda lat: round(((1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2 * n - y) * lado)
        x0, y0, x1, y1 = max(px(oeste), 0), max(py(norte), 0), min(px(este), lado), min(py(sur), lado)
        if (x0, y0, x1, y1) == (0, 0, lado, lado):
            return img
        fuera = Image.new("RGBA", img.size, (0, 0, 0, 0))
        if x1 > x0 and y1 > y0:
            fuera.paste(img.crop((x0, y0, x1, y1)), (x0, y0))
        return fuera

    def guardar(img, zz, x, y):
        img = recortar(img, zz, x, y)
        s = io.BytesIO()
        if img.getextrema()[3][0] == 255:
            img = img.convert("RGB")
        img.save(s, "WEBP", quality=a.calidad, method=4)
        with cerrojo:
            db.execute("INSERT OR REPLACE INTO tiles VALUES(?,?,?,?)", (zz, x, 2 ** zz - 1 - y, s.getvalue()))

    def trabajar(i):
        conf = z["salida"] / f"encargos-{i}.json"
        conf.write_text(json.dumps({
            "maplibre": str(W / "herramientas" / "maplibre"),
            "vectorial": str(z["salida"] / "dibujo.mbtiles"),
            "sombra": str(z["datos"] / "sombra.png"), "esquinas": str(z["datos"] / "sombra.json"),
            "glifos": str(W / "herramientas" / "letra" / "glifos"),
            "estilo": str(GUIONES / "estilo.json"), "escala": escala,
            "rectangulo": z["con_margen"], "encargos": pendientes_de[i::a.procesos]}))
        proc = subprocess.Popen(["node", "--no-warnings", str(GUIONES / "dibujar.mjs"), str(conf)],
                                stdout=subprocess.PIPE)
        pendientes = []
        while linea := proc.stdout.readline():
            c = json.loads(linea)
            buf = proc.stdout.read(c["bytes"])
            grande = Image.frombuffer("RGBA", (c["ancho"], c["alto"]), buf, "raw", "RGBA", 0, 1)
            for cf_ in pendientes:  # no acumular más de un bloque en memoria
                cf_.result()
            pendientes = []
            with cerrojo:
                db.commit()
            for dx in range(c["nx"]):
                for dy in range(c["ny"]):
                    px, py = c["borde"] + dx * lado, c["borde"] + dy * lado
                    pendientes.append(codificador.submit(
                        guardar, grande.crop((px, py, px + lado, py + lado)),
                        c["z"], c["x0"] + dx, c["y0"] + dy))
            hechas[0] += c["nx"] * c["ny"]
        for cf_ in pendientes:
            cf_.result()
        if proc.wait():
            raise SystemExit(f"El dibujante {i} ha fallado ({proc.returncode})")
        conf.unlink()

    with cf.ThreadPoolExecutor(a.procesos) as dibujantes:
        list(dibujantes.map(trabajar, range(a.procesos)))
    escritas = db.execute("SELECT count(*) FROM tiles").fetchone()[0]
    if escritas != total:
        raise SystemExit(f"Faltan teselas: {escritas} de {total}")

    o, s, e, n = z["rectangulo"]
    hoy = datetime.date.today().isoformat()
    meta = {
        "name": z["nombre"], "format": "webp", "type": "baselayer", "version": hoy,
        "bounds": f"{o},{s},{e},{n}", "center": f"{(o + e) / 2},{(s + n) / 2},12",
        "minzoom": z["zoom_min"], "maxzoom": zmax, "tile_size": lado,
        "attribution": "© OpenStreetMap contributors (ODbL) · produced using Copernicus WorldDEM-30 "
                       "© DLR e.V. 2010-2014 and © Airbus Defence and Space GmbH 2014-2018 provided under "
                       "COPERNICUS by the European Union and ESA; all rights reserved",
        "description": "The organisations in charge of the Copernicus programme by law or by delegation "
                       "do not incur any liability for any use of the Copernicus WorldDEM-30. "
                       f"Esquirando, datos de {hoy}.",
    }
    db.executemany("INSERT INTO metadata VALUES(?,?)", [(k, str(v)) for k, v in meta.items()])
    db.commit()
    db.execute("PRAGMA journal_mode=DELETE")
    db.close()
    parcial.rename(destino)
    h = hashlib.sha256(destino.read_bytes()).hexdigest()
    destino.with_suffix(".sha256").write_text(f"{h}  {destino.name}\n")
    hecha.write_text(marca)
    anterior.unlink()
    print(f"  {total} teselas, {destino.stat().st_size / 2 ** 20:.1f} MB")


if __name__ == "__main__":
    main()
