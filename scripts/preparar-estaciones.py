#!/usr/bin/env python3
"""Prepara la lista de estaciones de esquí que va dentro de la app (app/assets/capa/estaciones.json.gz).

  preparar-estaciones.py                   (usa work/mapas/datos/openskidata/ski_areas.geojson.gz)
  preparar-estaciones.py --sin-webs-mezcladas  quita la web de las estaciones con datos mezclados

No baja nada de internet y solo necesita el Python del sistema. Los nombres de país y de región salen
del paquete «iso-codes» del sistema.

Solo entran las estaciones que funcionan y vienen de OpenStreetMap; las que solo están en Skimap.org
se quitan. En las que OpenSkiData mezcla las dos fuentes no se sabe de cuál sale la web; se pone
igual por decisión del responsable de la app (30-dic-2026). El formato está en scripts/FORMATO-CAPA.md.
"""
import collections
import datetime
import gettext
import gzip
import json
import math
import pathlib
import sys
import urllib.parse

RAIZ = pathlib.Path(__file__).resolve().parents[1]
ORIGEN = RAIZ / "work" / "mapas" / "datos" / "openskidata" / "ski_areas.geojson.gz"
SALIDA = RAIZ / "app" / "assets" / "capa" / "estaciones.json.gz"
ISO = pathlib.Path("/usr/share/iso-codes/json")
LIMITE = 2 * 2 ** 20

IDIOMAS = ["es", "en", "fr", "ca", "pt", "de", "it", "id"]  # el orden de los textos de la app
DIFICULTADES = ["other", "novice", "easy", "intermediate", "advanced", "expert", "freeride", "extreme"]
CONVENCIONES = ["europe", "north_america", "japan"]
REMONTES = ["other", "cable_car", "gondola", "chair_lift", "mixed_lift", "drag_lift", "t-bar", "j-bar",
            "platter", "rope_tow", "magic_carpet", "funicular", "railway"]


def leer():
    entero = False
    with gzip.open(ORIGEN, "rt", encoding="utf-8") as f:
        for linea in f:
            if linea.startswith('{"geometry"'):
                yield json.loads(linea.rstrip().rstrip(","))
            elif linea.rstrip().endswith("]}"):
                entero = True
    if not entero:
        raise SystemExit("El archivo de estaciones está cortado")


def texto(v, maximo):
    return " ".join(v.split())[:maximo] if isinstance(v, str) else ""


def web_valida(v):
    """Solo http y https, con un sitio de verdad y sin usuario dentro."""
    v = texto(v, 300)
    if not v or len(v) > 200 or " " in v:
        return ""
    try:
        u = urllib.parse.urlsplit(v)
        u.port  # noqa: B018  (lanza si el puerto no es un número)
    except ValueError:
        return ""
    bien = u.scheme in ("http", "https") and u.hostname and "." in u.hostname and "@" not in v
    return v if bien else ""


def puntos(geo):
    c = geo["coordinates"]
    if geo["type"] == "Point":
        return []
    anillos = c if geo["type"] == "Polygon" else [a for p in c for a in p]
    return [p for a in anillos for p in a]


def rectangulo(geo, pista):
    """[sur, oeste, norte, este]: el contorno de la estación junto con lo que abarcan sus pistas."""
    lat = [p[1] for p in puntos(geo)]
    lon = [p[0] for p in puntos(geo)]
    if pista:
        x, y = pista["center"][:2]
        giro = math.radians(pista.get("bearing") or 0)
        ancho, alto = pista["rotatedWidthMeters"] / 2, pista["rotatedHeightMeters"] / 2
        dx = abs(math.cos(giro)) * ancho + abs(math.sin(giro)) * alto
        dy = abs(math.sin(giro)) * ancho + abs(math.cos(giro)) * alto
        grado_lat = dy / 111_195
        grado_lon = dx / (111_195 * max(0.1, math.cos(math.radians(y))))
        lat += [y - grado_lat, y + grado_lat]
        lon += [x - grado_lon, x + grado_lon]
    if not lat:
        x, y = geo["coordinates"][:2]
        lat, lon = [y], [x]
    s, n, o, e = min(lat), max(lat), min(lon), max(lon)
    # Como poco, un cuadro de unos 600 m: un solo remonte corto también se tiene que ver.
    if n - s < 0.006:
        s, n = (s + n) / 2 - 0.003, (s + n) / 2 + 0.003
    if e - o < 0.008:
        o, e = (o + e) / 2 - 0.004, (o + e) / 2 + 0.004
    return [round(s, 4), round(o, 4), round(n, 4), round(e, 4)]


def paises_y_regiones():
    paises = {x["alpha_2"]: x for x in json.loads((ISO / "iso_3166-1.json").read_text())["3166-1"]}
    regiones = {x["code"]: x["name"].split(" [")[0] for x in json.loads((ISO / "iso_3166-2.json").read_text())["3166-2"]}
    traductores = []
    for idioma in IDIOMAS:
        traductores.append(None if idioma == "en" else
                           gettext.translation("iso_3166-1", "/usr/share/locale", languages=[idioma]))

    def nombres(codigo):
        p = paises.get(codigo)
        if not p:
            return None
        base = p.get("common_name") or p["name"]
        r = []
        for t in traductores:
            n = base
            if t is not None:
                n = t.gettext(base)
                if n == base:
                    n = t.gettext(p["name"])
            r.append(n)
        return r

    return nombres, regiones


def main():
    webs_mezcladas = "--sin-webs-mezcladas" not in sys.argv
    nombres_de, regiones = paises_y_regiones()
    paises, lista = {}, []
    cuenta = collections.Counter()
    for e in leer():
        p, g = e["properties"], e["geometry"]
        cuenta["antes"] += 1
        fuentes = {s.get("type") for s in p.get("sources") or ()}
        if "openstreetmap" not in fuentes:
            cuenta["quitadas: no vienen de OpenStreetMap"] += 1
            continue
        if p.get("status") != "operating":
            cuenta["quitadas: cerradas, abandonadas o en proyecto"] += 1
            continue
        nombre = texto(p.get("name"), 160)
        if not nombre:
            cuenta["quitadas: sin nombre"] += 1
            continue
        if nombre.startswith("Duplicate of "):
            cuenta["quitadas: marcadas como repetidas en el original"] += 1
            continue
        est = p.get("statistics") or {}
        usos = (est.get("runs") or {}).get("byActivity") or {}

        def km(uso):
            r = [0.0] * len(DIFICULTADES)
            for d, v in ((usos.get(uso) or {}).get("byDifficulty") or {}).items():
                r[DIFICULTADES.index(d) if d in DIFICULTADES else 0] += v.get("lengthInKm") or 0
            return [round(x, 1) for x in r]

        ka, kf = km("downhill"), km("nordic")
        remontes = {}
        for t, v in ((est.get("lifts") or {}).get("byType") or {}).items():
            k = str(REMONTES.index(t) if t in REMONTES else 0)
            remontes[k] = remontes.get(k, 0) + (v.get("count") or 0)
        if "downhill" not in usos and "nordic" not in usos and not remontes:
            cuenta["quitadas: sin pistas ni remontes"] += 1
            continue
        actividades = set(p.get("activities") or ())
        fondo = "nordic" in actividades or "nordic" in usos
        alpino = "downhill" in actividades or "downhill" in usos or not fondo
        partes = [x.strip() for x in nombre.split(", ") if x.strip()]
        r = {"i": p["id"][:12], "n": partes[0]}
        if len(partes) > 1:
            r["o"] = partes[1:6]
        codigos, region = [], ""
        for sitio in p.get("places") or ():
            codigo = sitio.get("iso3166_1Alpha2") or ""
            nombres = nombres_de(codigo)
            if not nombres:
                continue
            if codigo not in codigos:
                codigos.append(codigo)
                paises[codigo] = nombres
            if not region:
                region = regiones.get(sitio.get("iso3166_2")) or \
                    texto((((sitio.get("localized") or {}).get("en") or {}).get("region")), 80)
        if codigos:
            r["p"] = codigos
        if region:
            r["r"] = region
        caja = rectangulo(g, p.get("viewportHint"))
        if g["type"] == "Point":
            lon, lat = g["coordinates"][:2]
        else:
            lat, lon = (caja[0] + caja[2]) / 2, (caja[1] + caja[3]) / 2
        r["g"] = [round(lat, 5), round(lon, 5)]
        r["c"] = caja
        r["t"] = (1 if alpino else 0) | (2 if fondo else 0)
        conv = p.get("runConvention")
        if conv in CONVENCIONES and CONVENCIONES.index(conv):
            r["v"] = CONVENCIONES.index(conv)
        if any(ka):
            r["ka"] = ka
        if any(kf):
            r["kf"] = kf
        if remontes:
            r["m"] = remontes
        bajo, alto = est.get("minElevation"), est.get("maxElevation")
        if bajo is not None and alto is not None and -430 <= bajo <= alto <= 8900:
            r["a"] = [round(bajo), round(alto)]
        mezclada = "skimap.org" in fuentes
        web = next((w for w in map(web_valida, p.get("websites") or ()) if w), "")
        if web:
            cuenta["con web en el original"] += 1
            if not mezclada or webs_mezcladas:
                r["w"] = web
                cuenta["con web guardada"] += 1
        cuenta["guardadas"] += 1
        cuenta["de ellas, con datos mezclados"] += mezclada
        cuenta["de ellas, alpinas"] += bool(r["t"] & 1)
        cuenta["de ellas, de fondo"] += bool(r["t"] & 2)
        lista.append(r)
    lista.sort(key=lambda x: (x["n"].lower(), x["i"]))
    if len({x["i"] for x in lista}) != len(lista):
        raise SystemExit("Hay identificadores repetidos")
    fecha = datetime.date.fromtimestamp(ORIGEN.stat().st_mtime).isoformat()
    salida = {"version": 1, "fecha": fecha, "paises": dict(sorted(paises.items())), "estaciones": lista}
    crudo = json.dumps(salida, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    comprimido = gzip.compress(crudo, 9, mtime=0)
    if len(comprimido) > LIMITE:
        raise SystemExit(f"La lista pesa {len(comprimido)} bytes: pasa de 2 MB")
    SALIDA.parent.mkdir(parents=True, exist_ok=True)
    temporal = SALIDA.with_suffix(".tmp")
    temporal.write_bytes(comprimido)
    temporal.rename(SALIDA)
    for k, v in cuenta.items():
        print(f"{k}: {v}")
    print(f"países: {len(paises)} · comprimido: {len(comprimido)} bytes · sin comprimir: {len(crudo)} bytes")


if __name__ == "__main__":
    main()
