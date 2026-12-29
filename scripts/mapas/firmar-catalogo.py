#!/usr/bin/env python3
"""Escribe el catálogo de zonas (zonas.json) y lo firma con Ed25519 (openssl).

  firmar-catalogo.py <llave-privada.pem>
Solo entra lo que está en work/mapas/registro/publicadas.json, es decir, lo que ya se subió y se comprobó
bajándolo (lo escribe publicar.py). La llave no se crea aquí ni se enseña.
Salida: work/mapas/out/zonas.json y zonas.json.sig
"""
import datetime
import json
import subprocess
import sys

from comun import GUIONES, W

if len(sys.argv) != 2:
    raise SystemExit(__doc__)
definicion = json.loads((GUIONES / "zonas-def.json").read_text(encoding="utf-8"))
publicadas = json.loads((W / "registro" / "publicadas.json").read_text(encoding="utf-8"))

zonas = []
for z in definicion["zonas"] + definicion.get("propuestas_alpes", []):
    p = publicadas.get(z["id"])
    if p:
        zonas.append({"id": z["id"], "nombre": z["nombre"], "rectangulo": z["rectangulo"], "bytes": p["bytes"],
                      "sha256": p["sha256"], "fecha": p["fecha"], "direcciones": p["direcciones"]})
if len(zonas) != len(publicadas):
    raise SystemExit("Hay zonas publicadas que no están en zonas-def.json: no se firma")
destino = W / "out" / "zonas.json"
destino.parent.mkdir(parents=True, exist_ok=True)
destino.write_text(json.dumps({"version": 1, "creado": datetime.date.today().isoformat(), "zonas": zonas},
                              ensure_ascii=False, indent=1), encoding="utf-8")
subprocess.run(["openssl", "pkeyutl", "-sign", "-rawin", "-inkey", sys.argv[1],
                "-in", str(destino), "-out", f"{destino}.sig"], check=True)
print(f"{len(zonas)} zonas firmadas en {destino}")
