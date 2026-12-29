#!/usr/bin/env bash
# Fabrica varias zonas, de una en una, y saca sus imágenes: fabricar-varias.sh <zona> <zona>…
# Se puede repetir tras un corte: los datos ya recortados y las teselas ya dibujadas no se rehacen.
set -euo pipefail
[ $# -ge 1 ] || { echo "Uso: $0 <zona>…"; exit 1; }
AQUI="$(cd "$(dirname "$0")" && pwd)"
W="$AQUI/../../work/mapas"
export PYTHONDONTWRITEBYTECODE=1
"$AQUI/preparar.sh"
nice -n 10 "$W/venv/bin/python" "$AQUI/datos.py" --todas "$@"
for zona in "$@"; do
  echo "#### $zona · libre antes: $(df -BM --output=avail "$W" | tail -1 | tr -d ' ')"
  t0=$(date +%s)
  "$AQUI/fabricar-zona.sh" "$zona"
  nice -n 10 "$W/venv/bin/python" "$AQUI/capturas.py" "$zona"
  echo "#### $zona · total $(($(date +%s) - t0)) s"
done
