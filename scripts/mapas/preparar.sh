#!/usr/bin/env bash
# Prepara las herramientas de fabricación dentro de work/mapas/ (nada en el sistema).
# Se puede repetir: lo que ya está no se vuelve a bajar.
set -euo pipefail
RAIZ="$(cd "$(dirname "$0")/../.." && pwd)"
W="$RAIZ/work/mapas"
H="$W/herramientas"
mkdir -p "$H/maplibre" "$H/planetiler" "$H/letra" "$W/datos" "$W/out" "$W/tmp"
MINIMO_GB=25
libre_mb() { df -BM --output=avail "$W" | tail -1 | tr -dc 0-9; }
[ "$(libre_mb)" -ge "${MINIMO_MB:-$((MINIMO_GB * 1024 + 300))}" ] || { echo "Poco sitio libre: no se baja nada."; exit 1; }
bajar() { curl -fsSL --proto '=https' --proto-redir '=https' --retry 3 -o "$2.part" "$1"; mv "$2.part" "$2"; }

if [ ! -x "$W/venv/bin/python" ]; then python3 -m venv "$W/venv"; fi
"$W/venv/bin/python" -c 'import numpy, contourpy, PIL, osmium' 2>/dev/null ||
  "$W/venv/bin/pip" install --no-cache-dir -q numpy==2.6.0 contourpy==1.4.0 pillow==13.0.0 osmium==4.4.0

if [ ! -d "$H/maplibre/node_modules/@maplibre" ]; then
  # La 6.5.0-pre.1 es la única versión oficial con binario para Node 26.
  [ -f "$H/maplibre/package.json" ] || echo '{"name":"dibujante","private":true}' > "$H/maplibre/package.json"
  (cd "$H/maplibre" && npm install --cache "$W/tmp/npm" @maplibre/maplibre-gl-native@6.5.0-pre.1)
  rm -rf "$W/tmp/npm"
fi

P="$H/planetiler/planetiler.jar"
if [ ! -f "$P" ]; then
  # La 0.10.2 es la última que funciona con el Java 21 de este ordenador (desde la 0.11 piden Java 25).
  V=https://github.com/onthegomap/planetiler/releases/download/v0.10.2
  bajar "$V/planetiler.jar" "$P"
  bajar "$V/planetiler.jar.sha256" "$P.sha256"
  [ "$(sha256sum "$P" | cut -d' ' -f1)" = "$(cut -d' ' -f1 "$P.sha256")" ] || { echo "planetiler dañado"; rm -f "$P"; exit 1; }
fi

N=https://raw.githubusercontent.com/notofonts/notofonts.github.io/main/fonts/NotoSans/hinted/ttf
for f in NotoSans-Regular NotoSans-SemiBold NotoSans-Italic; do
  [ -f "$H/letra/$f.ttf" ] || bajar "$N/$f.ttf" "$H/letra/$f.ttf"
done
echo "Herramientas listas."
