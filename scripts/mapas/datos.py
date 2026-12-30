"""Baja (una sola vez) los datos de una zona y los recorta a su rectángulo.

  datos.py <zona>
  datos.py --todas <zona> <zona>…   recorta región por región, bajando cada una una sola vez

Fuentes: Geofabrik (OpenStreetMap), Copernicus GLO-30 y OpenSkiData.
Los archivos grandes de Geofabrik se borran tras recortarlos (se rehacen solos);
con CONSERVAR_ORIGEN=1 se guardan para recortar las zonas vecinas.
"""
import concurrent.futures as cf
import gzip
import hashlib
import math
import os
import shutil
import subprocess
import sys
import time

import osmium

from comun import GUIONES, W, zona

MINIMO_GB = 25


def libre_gb():
    return shutil.disk_usage(W).free / 2 ** 30


def bajar(url, destino, extra=()):
    largo = 0
    cabeceras = subprocess.run(["curl", "-fsSIL", "--proto", "=https", *extra, url],
                               capture_output=True, text=True, check=True).stdout
    for linea in cabeceras.splitlines():
        if linea.lower().startswith("content-length:"):
            largo = int(linea.split(":")[1])
    if libre_gb() - largo / 2 ** 30 < MINIMO_GB:
        raise SystemExit(f"No se baja {url}: quedarían menos de {MINIMO_GB} GB libres "
                         f"(hay {libre_gb():.1f} y pesa {largo / 2 ** 20:.0f} MB)")
    cuenta = os.environ.get("CUENTA_DESCARGA")
    if cuenta:  # lo bajado de verdad, con tope de 25 GB
        antes = int(open(cuenta).read()) if os.path.exists(cuenta) else 0
        if antes + largo > 25e9:
            raise SystemExit(f"TOPE: con {url} se pasaría de 25 GB bajados (van {antes / 1e9:.1f})")
        with open(cuenta, "w") as f:
            f.write(str(antes + largo))
    print(f"  bajando {url} ({largo / 2 ** 20:.0f} MB)", flush=True)
    parcial = destino.with_name(destino.name + ".part")
    subprocess.run(["curl", "-fsSL", "--proto", "=https", "--proto-redir", "=https",
                    "--retry", "3", "-C", "-", *extra, "-o", str(parcial), url], check=True)
    parcial.rename(destino)


def md5(ruta):
    h = hashlib.md5()
    with open(ruta, "rb") as f:
        for trozo in iter(lambda: f.read(1 << 20), b""):
            h.update(trozo)
    return h.hexdigest()


def altitud(z):
    """Cuadros de 1 grado de Copernicus que cubren el rectángulo con margen."""
    o, s, e, n = z["con_margen"]
    carpeta = W / "datos" / "altitud"
    carpeta.mkdir(parents=True, exist_ok=True)
    cuadros = []
    for lat in range(math.floor(s), math.floor(n) + 1):
        for lon in range(math.floor(o), math.floor(e) + 1):
            nombre = (f"Copernicus_DSM_COG_10_{'N' if lat >= 0 else 'S'}{abs(lat):02d}_00_"
                      f"{'E' if lon >= 0 else 'W'}{abs(lon):03d}_00_DEM")
            ruta = carpeta / f"{nombre}.tif"
            if not ruta.exists():
                url = f"https://copernicus-dem-30m.s3.amazonaws.com/{nombre}/{nombre}.tif"
                cab = subprocess.run(["curl", "-sSI", url], capture_output=True, text=True, check=True).stdout
                if " 404" in cab.splitlines()[0]:
                    print(f"  sin altitud (mar): {nombre}")
                    continue
                bajar(url, ruta)
                etag = [l.split('"')[1] for l in cab.splitlines() if l.lower().startswith("etag")]
                if etag and "-" not in etag[0] and md5(ruta) != etag[0]:
                    ruta.unlink()
                    raise SystemExit(f"Altitud dañada: {nombre}")
            cuadros.append((lat, lon, ruta))
    return cuadros


def pistas():
    """OpenSkiData: mundo entero, comprimido. Como mucho una descarga al día."""
    carpeta = W / "datos" / "openskidata"
    carpeta.mkdir(parents=True, exist_ok=True)
    for nombre in ("runs", "lifts", "ski_areas"):
        ruta = carpeta / f"{nombre}.geojson.gz"
        if ruta.exists():
            continue
        bajar(f"https://tiles.openskimap.org/geojson/{nombre}.geojson", ruta,
              ("-H", "Accept-Encoding: gzip"))
        with gzip.open(ruta) as f:  # comprueba que llegó entero
            while f.read(1 << 22):
                pass


def rango_cumbre(alt):
    return "1" if alt >= 3000 else "2" if alt >= 2500 else "3"


def recortar(origen, encargos):
    """encargos: [(destino, rectángulo)]. La región se lee una sola vez para todas las zonas."""
    # enteros, como van en el archivo: más rápido
    rects = [tuple(round(v * 1e7) for v in r) for _, r in encargos]
    O, S = min(r[0] for r in rects), min(r[1] for r in rects)
    E, N = max(r[2] for r in rects), max(r[3] for r in rects)
    n = len(encargos)
    nodos = [set() for _ in range(n)]
    vias = [set() for _ in range(n)]
    relaciones = [set() for _ in range(n)]
    rutas = [{} for _ in range(n)]
    fronteras = [set() for _ in range(n)]
    alguno, alguna = set(), set()
    # Primera pasada: qué toca cada rectángulo.
    for obj in osmium.FileProcessor(str(origen)):
        if obj.is_node():
            p = obj.location
            x, y = p.x, p.y
            if O <= x <= E and S <= y <= N:
                for k, (o, s, e, nn) in enumerate(rects):
                    if o <= x <= e and s <= y <= nn:
                        nodos[k].add(obj.id)
                        alguno.add(obj.id)
        elif obj.is_way():
            refs = [r.ref for r in obj.nodes]
            if not alguno.isdisjoint(refs):
                alguna.add(obj.id)
                for k in range(n):
                    if not nodos[k].isdisjoint(refs):
                        vias[k].add(obj.id)
        else:
            miembros = [m.ref for m in obj.members if m.type == "w" and m.ref in alguna]
            if not miembros:
                continue
            t = obj.tags
            tipo = t.get("type")
            for k in range(n):
                suyas = [v for v in miembros if v in vias[k]]
                if not suyas:
                    continue
                if tipo == "boundary" and t.get("admin_level") == "2":
                    fronteras[k].update(suyas)
                elif tipo == "route" and t.get("route") in ("hiking", "foot") and t.get("ref"):
                    for v in suyas:
                        rutas[k].setdefault(v, set()).add(t.get("ref"))
                elif tipo == "multipolygon":
                    relaciones[k].add(obj.id)
    del alguno, alguna
    # Segunda pasada: escribir (lo que falte para cerrar formas lo añade el propio escritor).
    salidas = [osmium.BackReferenceWriter(str(d), ref_src=str(origen), overwrite=True) for d, _ in encargos]
    # Sin etiquetas no hay que mirarlos: el escritor ya trae los que hagan falta.
    for obj in osmium.FileProcessor(str(origen)).with_filter(osmium.filter.EmptyTagFilter()):
        if obj.is_node():
            suyas = [k for k in range(n) if obj.id in nodos[k]]
            if not suyas:
                continue
            t = obj.tags
            nodo = obj
            if t.get("natural") in ("peak", "volcano"):
                try:
                    alt = round(float(t.get("ele", "").replace(",", ".")))
                except ValueError:
                    alt = 0
                extra = {"esq:rango": rango_cumbre(alt)}
                if alt:
                    extra["esq:alt"] = str(alt)
                nodo = obj.replace(tags={**dict(t), **extra})
            for k in suyas:
                salidas[k].add_node(nodo)
        elif obj.is_way():
            for k in range(n):
                if obj.id not in vias[k]:
                    continue
                extra = {}
                if obj.id in rutas[k]:
                    extra["esq:ruta"] = " ".join(sorted(rutas[k][obj.id])[:3])
                if obj.id in fronteras[k]:
                    extra["esq:frontera"] = "yes"
                salidas[k].add_way(obj.replace(tags={**dict(obj.tags), **extra}) if extra else obj)
        else:
            for k in range(n):
                if obj.id in relaciones[k]:
                    salidas[k].add_relation(obj)
    for s in salidas:
        s.close()


def recortar_rapido(jar, origen, encargos):
    """Lo mismo que recortar(), con Cortar.java: una lectura para todas las zonas."""
    textos = [d.with_name(d.name.removesuffix(".osm.pbf") + ".opl.gz") for d, _ in encargos]
    orden = []
    for t, (_, r) in zip(textos, encargos):
        orden += [str(t), *(str(v) for v in r)]
    subprocess.run(["java", "-Xmx2g", "-cp", str(jar), str(GUIONES / "Cortar.java"), str(origen), *orden], check=True)
    for t, (destino, _) in zip(textos, encargos):
        mezcla = osmium.MergeInputReader()
        mezcla.add_file(str(t))
        destino.unlink(missing_ok=True)
        with osmium.SimpleWriter(str(destino)) as sal:
            mezcla.apply(sal, simplify=True)
        t.unlink()


def comprobar_rectangulo(z):
    """Si el rectángulo ha cambiado, los recortes guardados ya no valen."""
    marca = z["datos"] / "rectangulo.txt"
    ahora = " ".join(f"{v:.4f}" for v in z["con_margen"]) + " " + " ".join(z["geofabrik"])
    if marca.exists() and marca.read_text() == ahora:
        return
    z["datos"].mkdir(parents=True, exist_ok=True)
    for viejo in z["datos"].glob("*.osm.pbf"):
        viejo.unlink()
    marca.write_text(ahora)


def bajar_region(region):
    carpeta = W / "datos" / "geofabrik"
    carpeta.mkdir(parents=True, exist_ok=True)
    origen = carpeta / f"{region.rsplit('/', 1)[-1]}-latest.osm.pbf"
    if not origen.exists():
        url = f"https://download.geofabrik.de/{region}-latest.osm.pbf"
        suma = subprocess.run(["curl", "-fsSL", "--proto", "=https", url + ".md5"],
                              capture_output=True, text=True, check=True).stdout.split()[0]
        bajar(url, origen)
        if md5(origen) != suma:
            origen.unlink()
            raise SystemExit(f"Descarga dañada: {url}")
        print("  suma MD5 correcta", flush=True)
    return origen


def recortar_partes(origen, idents):
    corto = origen.name.removesuffix("-latest.osm.pbf")
    zonas = [zona(i) for i in idents]
    temporales = [z["datos"] / f"{corto}.tmp.osm.pbf" for z in zonas]
    t = time.time()
    jar = W / "herramientas" / "planetiler" / "planetiler.jar"
    if jar.exists():
        recortar_rapido(jar, origen, [(tmp, z["con_margen"]) for tmp, z in zip(temporales, zonas)])
    else:
        recortar(origen, [(tmp, z["con_margen"]) for tmp, z in zip(temporales, zonas)])
    for z, tmp in zip(zonas, temporales):
        tmp.rename(z["datos"] / f"{corto}.osm.pbf")
    tam = " · ".join(f"{z['id']} {(z['datos'] / f'{corto}.osm.pbf').stat().st_size / 2 ** 20:.1f} MB"
                     for z in zonas)
    print(f"  {corto}: recortado en {time.time() - t:.0f} s: {tam}", flush=True)


def todas(idents):
    zonas = {i: zona(i) for i in idents}
    regiones = []
    for z in zonas.values():
        comprobar_rectangulo(z)
        regiones += [r for r in z["geofabrik"] if r not in regiones]
    pendientes = []
    for region in regiones:
        corto = region.rsplit("/", 1)[-1]
        faltan = [i for i, z in zonas.items() if region in z["geofabrik"]
                  and not (z["datos"] / f"{corto}.osm.pbf").exists()
                  and not (z["datos"] / "zona.osm.pbf").exists()]
        if faltan:
            pendientes.append((region, faltan))

    def una(encargo):
        region, faltan = encargo
        origen = bajar_region(region)
        with cf.ProcessPoolExecutor(1) as obrero:  # aparte: así la memoria se libera al acabar
            obrero.submit(recortar_partes, origen, faltan).result()
        if not os.environ.get("CONSERVAR_ORIGEN"):
            origen.unlink()

    with cf.ThreadPoolExecutor(2) as dos:  # dos regiones a la vez
        list(dos.map(una, pendientes))
    for z in zonas.values():
        altitud(z)
        osm(z)


def osm(z):
    comprobar_rectangulo(z)
    destino = z["datos"] / "zona.osm.pbf"
    if destino.exists():
        return
    z["datos"].mkdir(parents=True, exist_ok=True)
    partes = []
    for region in z["geofabrik"]:
        parte = z["datos"] / f"{region.rsplit('/', 1)[-1]}.osm.pbf"
        if not parte.exists():
            origen = bajar_region(region)
            recortar_partes(origen, [z["id"]])
            if not os.environ.get("CONSERVAR_ORIGEN"):
                origen.unlink()
        partes.append(parte)
    mezcla = osmium.MergeInputReader()
    for p in partes:
        mezcla.add_file(str(p))
    temporal = z["datos"] / "zona.tmp.osm.pbf"
    temporal.unlink(missing_ok=True)
    with osmium.SimpleWriter(str(temporal)) as sal:
        mezcla.apply(sal, simplify=True)
    temporal.rename(destino)
    print(f"  zona unida: {destino.stat().st_size / 2 ** 20:.1f} MB")


if __name__ == "__main__":
    if sys.argv[1] == "--todas":
        pistas()
        todas(sys.argv[2:])
        sys.exit()
    zz = zona(sys.argv[1])
    altitud(zz)
    if not os.environ.get("SIN_PISTAS"):  # la capa de pistas es del mundo entero: no hace falta por zona
        pistas()
    osm(zz)
