#!/usr/bin/env python3
"""Sube zonas y catálogo a las «releases» de GitHub y los comprueba bajándolos de su dirección pública.

  publicar.py zona <versión> <zona>…    p. ej. publicar.py zona mapas-pirineos cerdanya-canigo
  publicar.py catalogo <llave.pem>      firma y publica una versión nueva del catálogo

Necesita gh con la sesión abierta. Nunca sustituye ni borra un archivo entero ya subido: cada catálogo
es una versión nueva y la app lo pide siempre en «releases/latest».
"""
import base64
import datetime
import hashlib
import json
import pathlib
import sqlite3
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request

from comun import GUIONES, W

REPO = "ertz74/esquirando-mapas"
WEB = f"https://github.com/{REPO}/releases"
# Los de app_config.dart (sitiosDescarga) que sirven GitHub.
SITIOS = {"github.com", "objects.githubusercontent.com", "release-assets.githubusercontent.com"}
REGISTRO = W / "registro" / "publicadas.json"


def gh(*args, mal=False):
    r = subprocess.run(["gh", *args], capture_output=True, text=True)
    if r.returncode and not mal:
        raise SystemExit(f"gh {' '.join(args[:3])}: {r.stderr.strip()}")
    return r


class SinSeguir(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


def bajar(url, destino=None):
    """Sigue las redirecciones a mano (solo a sitios permitidos). Devuelve (sha256, bytes, sitios)."""
    abrir = urllib.request.build_opener(SinSeguir).open
    sitios = []
    for _ in range(6):
        u = urllib.parse.urlsplit(url)
        if u.scheme != "https" or u.hostname not in SITIOS:
            raise SystemExit(f"Redirección a un sitio que la app no admite: {u.hostname}")
        sitios.append(u.hostname)
        try:
            r = abrir(urllib.request.Request(url, headers={"User-Agent": "cliente-mapas/1.0"}), timeout=60)
        except urllib.error.HTTPError as e:
            if e.code in (301, 302, 303, 307, 308):
                url = urllib.parse.urljoin(url, e.headers["Location"])
                continue
            raise
        h, n = hashlib.sha256(), 0
        with r, open(destino or "/dev/null", "wb") as f:
            while trozo := r.read(1 << 20):
                h.update(trozo)
                n += len(trozo)
                f.write(trozo)
        return h.hexdigest(), n, sitios
    raise SystemExit("Demasiadas redirecciones")


def con_reintentos(f, veces=4):
    for i in range(veces):
        try:
            return f()
        except (urllib.error.URLError, OSError) as e:
            if i == veces - 1:
                raise
            print(f"  reintento ({e})", flush=True)
            time.sleep(10 * (i + 1))


def asegurar_version(tag, titulo):
    if gh("release", "view", tag, "-R", REPO, mal=True).returncode:
        gh("release", "create", tag, "-R", REPO, "--title", titulo, "--latest=false", "--notes",
           "Mapas de montaña de Esquirando. Fuentes, créditos y licencias: ver la portada del repositorio.")


def zona(tag, ident):
    ruta = W / "out" / ident / f"{ident}.mbtiles"
    h = hashlib.sha256()
    with open(ruta, "rb") as f:
        while trozo := f.read(1 << 20):
            h.update(trozo)
    suma, largo = h.hexdigest(), ruta.stat().st_size
    if ruta.with_suffix(".sha256").read_text().split()[0] != suma:
        raise SystemExit(f"{ident}: la suma no es la anotada al fabricarlo")
    fecha = dict(sqlite3.connect(f"file:{ruta}?mode=ro", uri=True).execute("SELECT name, value FROM metadata"))["version"]
    asegurar_version(tag, "Mapas: " + tag.removeprefix("mapas-"))
    subidos = json.loads(gh("release", "view", tag, "-R", REPO, "--json", "assets").stdout)["assets"]
    ya = next((a for a in subidos if a["name"] == ruta.name), None)
    if ya and ya["state"] != "uploaded":  # un archivo mío a medio subir
        gh("release", "delete-asset", tag, ruta.name, "-R", REPO, "--yes")
        ya = None
    if not ya:
        for i in range(3):
            r = gh("release", "upload", tag, str(ruta), "-R", REPO, mal=True)
            if not r.returncode:
                break
            print(f"  {ident}: fallo al subir ({r.stderr.strip()[:200]})", flush=True)
            gh("release", "delete-asset", tag, ruta.name, "-R", REPO, "--yes", mal=True)
            time.sleep(20)
        else:
            raise SystemExit(f"{ident}: no se pudo subir")
    url = f"{WEB}/download/{tag}/{ruta.name}"
    bajada, n, sitios = con_reintentos(lambda: bajar(url))
    if (bajada, n) != (suma, largo):
        raise SystemExit(f"{ident}: lo que se baja no coincide con lo fabricado")
    registro = json.loads(REGISTRO.read_text()) if REGISTRO.exists() else {}
    registro[ident] = {"bytes": largo, "sha256": suma, "fecha": fecha, "direcciones": [url]}
    REGISTRO.parent.mkdir(parents=True, exist_ok=True)
    REGISTRO.write_text(json.dumps(registro, indent=1))
    print(f"  {ident}: subido y comprobado ({largo} bytes, por {' → '.join(sitios)})", flush=True)


def publica_de(llave):
    der = subprocess.run(["openssl", "pkey", "-in", llave, "-pubout", "-outform", "DER"],
                         capture_output=True, check=True).stdout
    return base64.b64encode(der[-32:]).decode()


def catalogo(llave):
    subprocess.run([sys.executable, str(GUIONES / "firmar-catalogo.py"), llave], check=True)
    json_, firma = W / "out" / "zonas.json", W / "out" / "zonas.json.sig"
    hechas = gh("release", "list", "-R", REPO, "--limit", "200", "--json", "tagName").stdout
    n = 1 + sum(r["tagName"].startswith("catalogo-") for r in json.loads(hechas))
    tag = f"catalogo-{n}"
    # Se crea en borrador con los dos archivos y se publica entero: nunca queda a medias.
    gh("release", "create", tag, str(json_), str(firma), "-R", REPO, "--draft", "--title",
       f"Catálogo de zonas ({datetime.date.today().isoformat()})", "--notes", "Lista firmada de las zonas.")
    gh("release", "edit", tag, "-R", REPO, "--draft=false", "--latest")
    with tempfile.TemporaryDirectory() as tmp:
        t = pathlib.Path(tmp)
        for intento in range(6):
            _, _, sitios = con_reintentos(lambda: bajar(f"{WEB}/latest/download/zonas.json", t / "z.json"))
            con_reintentos(lambda: bajar(f"{WEB}/latest/download/zonas.json.sig", t / "z.sig"))
            if (t / "z.json").read_bytes() == json_.read_bytes():
                break
            time.sleep(10)
        else:
            raise SystemExit("«latest» no da el catálogo nuevo")
        der = bytes.fromhex("302a300506032b6570032100") + base64.b64decode(publica_de(llave))
        (t / "p.der").write_bytes(der)
        subprocess.run(["openssl", "pkeyutl", "-verify", "-rawin", "-pubin", "-keyform", "DER", "-inkey",
                        str(t / "p.der"), "-in", str(t / "z.json"), "-sigfile", str(t / "z.sig")],
                       check=True, capture_output=True)
        for z in json.loads((t / "z.json").read_bytes())["zonas"]:
            suyos = json.loads(gh("release", "view", z["direcciones"][0].split("/")[-2], "-R", REPO,
                                  "--json", "assets").stdout)["assets"]
            nombre = z["direcciones"][0].split("/")[-1]
            if not any(a["name"] == nombre and a["size"] == z["bytes"] and a["state"] == "uploaded" for a in suyos):
                raise SystemExit(f"El catálogo apunta a algo que falta: {nombre}")
    print(f"  catálogo {tag} publicado, bajado y con la firma buena (por {' → '.join(sitios)})", flush=True)


if __name__ == "__main__":
    if len(sys.argv) >= 4 and sys.argv[1] == "zona":
        for i in sys.argv[3:]:
            zona(sys.argv[2], i)
    elif len(sys.argv) == 3 and sys.argv[1] == "catalogo":
        catalogo(sys.argv[2])
    else:
        raise SystemExit(__doc__)
