# Mapas de Esquirando

Mapas de montaña por zonas de todo el mundo para la app Esquirando, para usarlos sin conexión, y los datos de
pistas, remontes y refugios con los que se hacen.

**Esquirando es independiente** de OpenStreetMap, la OpenStreetMap Foundation, OpenSkiMap, Geofabrik, Natural
Earth, el programa Copernicus, la Unión Europea, la ESA, el DLR y Airbus. Ninguna de estas organizaciones la
avala ni la patrocina.

Los mapas y los datos vienen de mapas hechos por voluntarios y **no son planos oficiales**: puede haber fallos,
cierres y refugios que ya no abren. Compruébalo antes de salir. No sirven por sí solos para orientarse con
seguridad en la montaña.

## Qué hay
- **Releases `mapas-…`:** un archivo MBTiles por zona (teselas WebP de 384 px, niveles 7 a 15).
- **Release más reciente:** `zonas.json`, la lista de zonas con su tamaño y su suma SHA-256, y `zonas.json.sig`,
  su firma Ed25519.
- **`capa/`:** pistas y remontes (`nieve.bin`), refugios (`refugios.json.gz`) y la lista de estaciones de esquí
  (`estaciones.json.gz`, hecha con `scripts/preparar-estaciones.py` a partir de `ski_areas.geojson.gz` de
  OpenSkiData). El formato está en `scripts/FORMATO-CAPA.md`.
- **`scripts/`:** los guiones que fabrican todo lo anterior.

## Créditos (literales)
- © OpenStreetMap contributors (ODbL)
- produced using Copernicus WorldDEM-30 © DLR e.V. 2010-2014 and © Airbus Defence and Space GmbH 2014-2018
  provided under COPERNICUS by the European Union and ESA; all rights reserved
- The organisations in charge of the Copernicus programme by law or by delegation do not incur any liability
  for any use of the Copernicus WorldDEM-30
- Data from OpenSkiData / OpenSkiMap.org, © OpenStreetMap contributors (ODbL), Skimap.org, Who's On First,
  © Mapterhorn

## Licencias
- **Datos de OpenStreetMap, y la capa de pistas, remontes, refugios y estaciones derivada de ellos:** Open Database License
  (ODbL) 1.0 — <https://opendatacommons.org/licenses/odbl/1-0/> ·
  <https://www.openstreetmap.org/copyright>. Los archivos de `capa/` se ofrecen bajo esa misma licencia.
- **Altitud (curvas de nivel, sombreado y mar):** Copernicus DEM GLO-30, licencia en
  <https://documentation.dataspace.copernicus.eu/APIs/SentinelHub/Data/DEM/resources/license/License-COPDEM-30.pdf>
- **Recorte de datos:** <https://download.geofabrik.de> (ODbL 1.0).
- **Pistas y remontes:** <https://openskidata.org> (ODbL). Solo se usa lo que viene de OpenStreetMap.
- **Letra de los mapas:** Noto Sans, SIL Open Font License 1.1.
