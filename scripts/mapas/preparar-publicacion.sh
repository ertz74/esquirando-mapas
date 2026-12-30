#!/usr/bin/env bash
# Monta en work/publicar/esquirando-mapas la carpeta exacta que se sube al repositorio de mapas.
set -euo pipefail
RAIZ="$(cd "$(dirname "$0")/../.." && pwd)"
D="$RAIZ/work/publicar/esquirando-mapas"
mkdir -p "$D/scripts/mapas" "$D/capa"
cp "$RAIZ"/scripts/mapas/{*.py,*.sh,*.json,*.yml,*.mjs,*.java} "$D/scripts/mapas/"
cp "$RAIZ"/scripts/{preparar-capa.py,preparar-estaciones.py,FORMATO-CAPA.md} "$D/scripts/"
cp "$RAIZ"/app/assets/capa/{nieve.bin,refugios.json.gz,estaciones.json.gz} "$D/capa/"
cp "$RAIZ/scripts/mapas/LEEME-repositorio.md" "$D/README.md"
echo "Listo: $D"
