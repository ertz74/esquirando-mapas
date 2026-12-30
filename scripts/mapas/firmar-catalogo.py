#!/usr/bin/env python3
"""Escribe el catálogo de zonas (zonas.json) y lo firma con Ed25519 (openssl).

  firmar-catalogo.py <llave-privada.pem>
Solo entra lo que está en work/mapas/registro/publicadas.json, es decir, lo que ya se subió y se comprobó
bajándolo (lo escribe publicar.py). La llave no se crea aquí ni se enseña.
Salida: work/mapas/out/zonas.json y zonas.json.sig

Campos opcionales que entiende la app (la versión sigue siendo 1; quien no los conoce los ignora):
  "serie"    número que siempre sube (segundos desde 1970): la app no vuelve a un catálogo anterior
  "macizos"  {"macizo": [8 nombres: es, en, fr, ca, pt, de, it, id]}   (nombres-macizos.json)
  "paises"   lo mismo para países, si la app no los sabe (no hace falta escribirlo)
  en cada zona: "macizo" ("pirineos", "alpes" o una clave de "macizos") y "paises" (dos letras; salen
  de las rutas de Geofabrik, o de "paises" en zonas-def.json si se pone).
"""
import datetime
import json
import subprocess
import sys
import time

from comun import GUIONES, W

if len(sys.argv) != 2:
    raise SystemExit(__doc__)
definicion = json.loads((GUIONES / "zonas-def.json").read_text(encoding="utf-8"))
publicadas = json.loads((W / "registro" / "publicadas.json").read_text(encoding="utf-8"))

PAIS = {"indonesia": "ID", "andorra": "AD", "argentina": "AR", "australia": "AU", "austria": "AT", "bulgaria": "BG", "canada": "CA",
        "chile": "CL", "china": "CN", "czech-republic": "CZ", "france": "FR", "georgia": "GE", "germany": "DE",
        "italy": "IT", "japan": "JP", "liechtenstein": "LI", "morocco": "MA", "nepal": "NP", "new-zealand": "NZ",
        "norway": "NO", "poland": "PL", "romania": "RO", "russia": "RU", "north-caucasus-fed-district": "RU",
        "slovakia": "SK", "slovenia": "SI", "spain": "ES", "sweden": "SE", "switzerland": "CH",
        "united-kingdom": "GB", "us": "US"}


def paises(z):
    if "paises" in z:
        return z["paises"]
    r = []
    for ruta in z.get("geofabrik", []):
        p = next((PAIS[t] for t in ruta.split("/") if t in PAIS), None)
        if p and p not in r:
            r.append(p)
    return r


def macizo(z, grupo):
    if grupo == "zonas":
        return "pirineos"
    if grupo == "propuestas_alpes":
        return "alpes"
    m = z.get("macizo", "")
    # Hay dos Sierra Nevada: la de España y la de California.
    return "Sierra Nevada de California" if m == "Sierra Nevada" and "US" in paises(z) else m


nombres = json.loads((GUIONES / "nombres-macizos.json").read_text(encoding="utf-8"))
zonas, usados = [], {}
for grupo in ("zonas", "propuestas_alpes", "propuestas_mundo"):
    for z in definicion.get(grupo, []):
        p = publicadas.get(z["id"])
        if not p:
            continue
        m = macizo(z, grupo)
        if m in nombres:
            usados[m] = nombres[m]
        zonas.append({"id": z["id"], "nombre": z["nombre"], "macizo": m, "paises": paises(z),
                      "rectangulo": z["rectangulo"], "bytes": p["bytes"], "sha256": p["sha256"],
                      "fecha": p["fecha"], "direcciones": p["direcciones"]})
if len(zonas) != len(publicadas):
    raise SystemExit("Hay zonas publicadas que no están en zonas-def.json: no se firma")
destino = W / "out" / "zonas.json"
destino.parent.mkdir(parents=True, exist_ok=True)
destino.write_text(json.dumps({"version": 1, "creado": datetime.date.today().isoformat(),
                               "serie": int(time.time()), "macizos": usados, "zonas": zonas},
                              ensure_ascii=False, indent=1), encoding="utf-8")
subprocess.run(["openssl", "pkeyutl", "-sign", "-rawin", "-inkey", sys.argv[1],
                "-in", str(destino), "-out", f"{destino}.sig"], check=True)
print(f"{len(zonas)} zonas firmadas en {destino}")
