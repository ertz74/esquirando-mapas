"""Lo común de los guiones de fabricación: rutas y definición de zonas."""
import json
import math
import pathlib

RAIZ = pathlib.Path(__file__).resolve().parents[2]
GUIONES = RAIZ / "scripts" / "mapas"
W = RAIZ / "work" / "mapas"


def zona(ident):
    d = json.loads((GUIONES / "zonas-def.json").read_text(encoding="utf-8"))
    for z in d["zonas"] + d.get("propuestas_alpes", []) + d.get("propuestas_mundo", []):
        if z["id"] == ident:
            z = {**d["comun"], **z}
            a, b, c, e = z["rectangulo"]
            m = z["margen_grados"]
            z["con_margen"] = [a - m, b - m, c + m, e + m]
            z["datos"] = W / "datos" / "recortes" / ident
            z["salida"] = W / "out" / ident
            return z
    raise SystemExit(f"No conozco la zona «{ident}»")


def area_km2(r):
    o, s, e, n = r
    return (e - o) * 111.32 * math.cos(math.radians((s + n) / 2)) * (n - s) * 111.13


def tesela_x(lon, z):
    return int((lon + 180) / 360 * 2 ** z)


def tesela_y(lat, z):
    f = math.radians(lat)
    return int((1 - math.asinh(math.tan(f)) / math.pi) / 2 * 2 ** z)


def rango_teselas(rect, z):
    o, s, e, n = rect
    return tesela_x(o, z), tesela_y(n, z), tesela_x(e - 1e-9, z), tesela_y(s + 1e-9, z)
