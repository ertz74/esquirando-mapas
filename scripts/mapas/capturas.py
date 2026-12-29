"""Imágenes fijas como se verían en la pantalla de un móvil (flutter_map sin retina).

  capturas.py <zona> [archivo.mbtiles] [sufijo]
Las vistas se leen de vistas-<zona>.json: nombre, longitud, latitud y nivel.
El nivel 17 es el 15 ampliado, como hará la app.
"""
import io
import json
import math
import sqlite3
import sys

from PIL import Image

from comun import GUIONES, W, zona

ANCHO, ALTO, DENSIDAD = 1080, 2400, 2.75  # móvil corriente: 393×873 puntos


def vista(db, lado_png, zmax, lon, lat, nivel):
    z = min(nivel, zmax)
    lado = 256 * DENSIDAD * 2 ** (nivel - z)  # píxeles de pantalla por tesela
    n = 2 ** z
    cx = (lon + 180) / 360 * n
    cy = (1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2 * n
    x0, y0 = cx - ANCHO / 2 / lado, cy - ALTO / 2 / lado
    tx0, ty0 = int(x0), int(y0)
    tx1, ty1 = int(cx + ANCHO / 2 / lado), int(cy + ALTO / 2 / lado)
    s = lado_png
    lienzo = Image.new("RGBA", ((tx1 - tx0 + 1) * s, (ty1 - ty0 + 1) * s), (210, 214, 218, 255))
    for x in range(tx0, tx1 + 1):
        for y in range(ty0, ty1 + 1):
            f = db.execute("SELECT tile_data FROM tiles WHERE zoom_level=? AND tile_column=? AND tile_row=?",
                           (z, x, n - 1 - y)).fetchone()
            if f:
                t = Image.open(io.BytesIO(f[0])).convert("RGBA")
                lienzo.alpha_composite(t, ((x - tx0) * s, (y - ty0) * s))
    f = s / lado  # píxeles de la imagen por píxel de pantalla
    caja = ((x0 - tx0) * s, (y0 - ty0) * s, (x0 - tx0) * s + ANCHO * f, (y0 - ty0) * s + ALTO * f)
    return lienzo.resize((ANCHO, ALTO), Image.BILINEAR, box=caja).convert("RGB")


def main():
    ident = sys.argv[1]
    z = zona(ident)
    ruta = sys.argv[2] if len(sys.argv) > 2 else z["salida"] / f"{ident}.mbtiles"
    sufijo = sys.argv[3] if len(sys.argv) > 3 else ""
    db = sqlite3.connect(f"file:{ruta}?mode=ro", uri=True)
    meta = dict(db.execute("SELECT name, value FROM metadata"))
    destino = W / "capturas"
    destino.mkdir(exist_ok=True)
    for v in json.loads((GUIONES / f"vistas-{ident}.json").read_text(encoding="utf-8")):
        img = vista(db, int(meta["tile_size"]), int(meta["maxzoom"]), v["lon"], v["lat"], v["nivel"])
        img.save(destino / f"{v['nombre']}{sufijo}.png")
        print(destino / f"{v['nombre']}{sufijo}.png")


if __name__ == "__main__":
    main()
