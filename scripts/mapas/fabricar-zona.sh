#!/usr/bin/env bash
# Fabrica el mapa de una zona: fabricar-zona.sh <id de zonas-def.json> [opciones de empaquetar.py]
# Para otra zona basta añadir su rectángulo en zonas-def.json.
# CONSERVAR_ORIGEN=1 guarda los archivos grandes de Geofabrik para las zonas vecinas.
# Necesita una sesión gráfica abierta (MapLibre usa la tarjeta gráfica, sin abrir ventanas).
set -euo pipefail
[ $# -ge 1 ] || { echo "Uso: $0 <zona> [--calidad 80] [--escala 1.5] [--zoom-max 15]"; exit 1; }
ZONA="$1"; shift
AQUI="$(cd "$(dirname "$0")" && pwd)"
RAIZ="$(cd "$AQUI/../.." && pwd)"
W="$RAIZ/work/mapas"
export PYTHONDONTWRITEBYTECODE=1
renice -n 10 -p $$ >/dev/null 2>&1 || true   # deja sitio a lo demás que esté trabajando
[ -n "${DISPLAY:-}" ] || { echo "No hay sesión gráfica (DISPLAY vacío)."; exit 1; }

"$AQUI/preparar.sh"
PY="$W/venv/bin/python"
SALIDA="$W/out/$ZONA"
RECORTE="$W/datos/recortes/$ZONA"
mkdir -p "$SALIDA" "$RECORTE" "$W/tmp/planetiler-$ZONA"

"$PY" "$AQUI/medir.py" vigilar $$ "$SALIDA/vigilancia.json" &
VIGIA=$!
trap 'kill "$VIGIA" 2>/dev/null || true' EXIT
: > "$SALIDA/tiempos.txt"
paso() {
  local nombre="$1" t0; shift
  echo "== $nombre"
  [ "$(df -BM --output=avail "$W" | tail -1 | tr -dc 0-9)" -ge "${MINIMO_MB:-25700}" ] ||
    { echo "Quedan menos sitio libre del mínimo: se para aquí (al repetir, continúa)."; exit 1; }
  t0=$(date +%s)
  "$@"
  echo "$nombre $(($(date +%s) - t0)) s" | tee -a "$SALIDA/tiempos.txt"
}

dibujo() {
  local limites
  limites=$("$PY" -c 'import sys; sys.path.insert(0, sys.argv[1]); from comun import zona
print(",".join(f"{v:.4f}" for v in zona(sys.argv[2])["con_margen"]))' "$AQUI" "$ZONA")
  (cd "$W/tmp/planetiler-$ZONA" && java -Xmx2g -jar "$W/herramientas/planetiler/planetiler.jar" \
    "$AQUI/esquema.yml" --zona="$RECORTE" --output="$SALIDA/dibujo.mbtiles" --force \
    --minzoom=6 --maxzoom=14 --bounds="$limites" --tmpdir="$W/tmp/planetiler-$ZONA/t" \
    --nodemap-type=sparsearray --storage=mmap --threads=4 > "$SALIDA/planetiler.log" 2>&1) ||
    { tail -20 "$SALIDA/planetiler.log"; return 1; }
}

paso datos "$PY" "$AQUI/datos.py" "$ZONA"
paso curvas "$PY" "$AQUI/curvas.py" "$ZONA"
paso letra "$PY" "$AQUI/letra.py"
paso teselas-de-dibujo dibujo
paso imagenes "$PY" "$AQUI/empaquetar.py" "$ZONA" "$@"
# Se rehacen en segundos.
rm -f "$RECORTE/curvas.geojson" "$RECORTE/sombra.png" "$RECORTE/sombra.json" "$SALIDA"/encargos-*.json
rm -rf "$W/tmp/planetiler-$ZONA"
kill "$VIGIA" 2>/dev/null || true
"$PY" "$AQUI/medir.py" "$ZONA" | tee "$SALIDA/medidas.txt"
cat "$SALIDA/vigilancia.json"; echo
