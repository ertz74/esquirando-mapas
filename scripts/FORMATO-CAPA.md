# Formato de la capa incluida en la app (`app/assets/capa/`)

La crea `scripts/preparar-capa.py` (`todo`, `pistas`, `refugios` o `comprobar`) con el Python de
`work/mapas/venv`. El lector de referencia es la clase `Capa` de ese guion: el de Dart tiene que hacer lo mismo.

Créditos: OpenSkiData / OpenSkiMap.org, © OpenStreetMap contributors (ODbL). Solo entra lo que viene de
OpenStreetMap; no se usa `ski_areas` (mezcla datos de Skimap.org).

## `nieve.bin` — pistas y remontes

Enteros **little endian**. Coordenadas en grados × 100 000 (1e-5 ≈ 1,1 m).

### Cabecera (22 bytes)
| Posición | Tipo | Contenido |
|---|---|---|
| 0 | 4 letras | `ESQC` |
| 4 | u8 | versión (1). Si es otra, no leer |
| 5 | u8 | celdas por grado (2: celdas de medio grado) |
| 6 | u16 | reservado (0) |
| 8 | 10 letras | **fecha de los datos** `AAAA-MM-DD` (día de la descarga). Se enseña en pantalla |
| 18 | u32 | número de celdas `n` |

### Índice (`n` × 12 bytes, ordenado por celda)
`u32 celda`, `u32 posición` (desde el principio del archivo), `u32 largo`. Solo hay celdas con algo.

```
fila    = floor((lat +  90) * 2)        // 0…359
columna = floor((lon + 180) * 2)        // 0…719
celda   = fila * 720 + columna
```

### Cada celda: un bloque zlib (`zlib.decode` de `dart:io`)
`v` = entero sin signo de longitud variable (7 bits por byte, el bit alto dice «sigue»; primero los bajos).
`s` = `v` en zigzag: `u.isOdd ? -((u + 1) >> 1) : u >> 1`.

```
v nNombres ; por cada uno: v bytes, texto UTF-8     (el nombre 0 es siempre "")
v nElementos ; por cada uno:
  u8 marcas   bit0 pista alpina (1) · bit1 fondo (2) · bit2 esquí de montaña (4)
              bit3 remonte (8) · bit4 superficie (16) · bit5 un solo sentido (32) · bit6 enlace (64)
  u8 detalle  pistas: 4 bits bajos = dificultad, 4 altos = convención de colores
              remontes: tipo
  v  número   único en todo el archivo
  v  nombre   índice en la tabla de la celda
  v  ref      índice (número o código de la pista o remonte; "" si no hay)
  v  nPartes
     por cada parte: v nPuntos ; por cada punto: s dLat, s dLon
```

Las diferencias `dLat`, `dLon` son respecto al punto anterior **del mismo elemento** (también al pasar de una
parte a otra). El primer punto de cada elemento es respecto a la esquina suroeste de la celda:
`lat0 = fila * 50000 - 9000000`, `lon0 = columna * 50000 - 18000000`.

- **Dificultad:** 0 sin dato · 1 novice · 2 easy · 3 intermediate · 4 advanced · 5 expert · 6 freeride · 7 extreme.
- **Convención:** 0 Europa · 1 Norteamérica · 2 Japón (cambia los colores).
- **Tipo de remonte:** 0 otro · 1 cable_car · 2 gondola · 3 chair_lift · 4 mixed_lift · 5 drag_lift · 6 t-bar ·
  7 j-bar · 8 platter · 9 rope_tow · 10 magic_carpet · 11 funicular · 12 railway (cremallera).
  `funicular` y `railway` incluyen algunos que no son de estación de esquí.
- **Superficie** (bit 16): la parte es el contorno cerrado de una pista dibujada como área (sin repetir el
  primer punto). Se pinta como contorno o relleno suave, no como línea de bajada.
- El orden de los puntos es el de OpenStreetMap (en las pistas de un sentido, el de la marcha).
- **Enlace** (bit 64): tramo que une pistas (`connection` en OpenSkiData). Lleva además su clase (alpina si el
  original no dice otra), así que sin mirar este bit ya se ve sin huecos. Para distinguirlo, pintarlo más
  fino; suele venir sin nombre y sin dificultad (0). No rotularlo ni contarlo como pista.
- Una pista puede ser a la vez de dos clases (p. ej. 1 + 4). Varios tramos comparten nombre: al rotular,
  una vez por nombre y pantalla.

### Cómo leer una zona
1. Cargar el asset **una vez** (unos 10 MB) y el índice en un mapa `celda → (posición, largo)`.
2. Calcular las celdas del rectángulo visible y descomprimir solo esas (la mayor ocupa 110 KB comprimida y
   tiene unos 3 300 elementos: hacerlo en otro hilo y guardar las últimas celdas usadas).
3. Un elemento está repetido en todas las celdas que toca su rectángulo: **quitar repetidos por `número`**.
4. Para «lo más cercano» (`referencia`, `remontes`) basta la celda del punto y, si el radio se sale, las vecinas.

No se enseñan líneas de una zona muy grande a la vez: por debajo del nivel de zoom 11, no pintar la capa.

## `refugios.json.gz`

JSON comprimido con gzip (`gzip.decode`):

```
{"version":1, "fecha":"AAAA-MM-DD", "cobertura":["benasque-aran-luchon"] o ["mundo"], "refugios":[ … ]}
```

Cada refugio tiene las claves de `Refugio.deJson` (`modelos.dart`): `id` (`n…`, `w…`, `r…` de OpenStreetMap),
`nombre`, `lat`, `lon`, `tipo` (`guardado`, `libre`, `vivac`, `otro`), `alt`, `plazas`, `telefono`, `web`,
`fecha` (`AAAA-MM`, último cambio del dato). Las claves sin dato **no están** (`nombre` también puede faltar:
la app pone «Refugio sin nombre»). `libre` incluye cabañas de pastores abiertas.

`cobertura` dice qué zonas hay dentro: si no es `mundo`, la app no debe decir que fuera de ellas no hay refugios.

### Refugios de todo el mundo
Una sola consulta a <https://overpass-api.de/api/interpreter> (hecha el 29-dic-2026), guardada en
`work/mapas/datos/refugios/mundo.osm`; después, `preparar-capa.py refugios` la usa sola.

```
[out:xml][timeout:600][maxsize:536870912];
(
  nwr["tourism"~"^(alpine_hut|wilderness_hut)$"];
  nwr["amenity"="shelter"]["shelter_type"="basic_hut"];
);
(._; >;);
out meta;
```

## `estaciones.json.gz` — estaciones de esquí

La crea `scripts/preparar-estaciones.py` (Python del sistema y paquete `iso-codes`; no baja nada) a partir de
`work/mapas/datos/openskidata/ski_areas.geojson.gz`. Créditos: los mismos que `nieve.bin`. Límite: 2 MB.

Entran solo las estaciones `operating`, con nombre, con pistas (alpinas o de fondo) o remontes y con
OpenStreetMap entre sus fuentes. Las que solo están en Skimap.org no entran. OpenSkiData junta en muchas los
datos de las dos fuentes sin decir de cuál sale cada campo: de esas **se guarda la web** desde el 30-dic-2026, por decisión del responsable de la app
(se quita con `--sin-webs-mezcladas`). Los kilómetros, remontes y altitudes los calcula OpenSkiData con datos de OpenStreetMap.

JSON comprimido con gzip:

```
{"version":1, "fecha":"AAAA-MM-DD",
 "paises":{"ES":["España","Spain",…]},          // 8 nombres: es, en, fr, ca, pt, de, it, id
 "estaciones":[ … ]}                             // ordenadas por nombre
```

| Clave | Contenido (las que no tienen dato no están) |
|---|---|
| `i` | identificador (12 primeras letras del de OpenSkiData) |
| `n`, `o` | nombre; lista de otros nombres |
| `p`, `r` | países (códigos de dos letras) y región del primero |
| `g` | posición `[lat, lon]` |
| `c` | rectángulo `[sur, oeste, norte, este]` |
| `t` | bit 0 alpino, bit 1 fondo |
| `v` | convención de colores: 0 Europa (no se escribe), 1 Norteamérica, 2 Japón |
| `ka`, `kf` | kilómetros de pistas alpinas y de fondo, 8 cifras por dificultad (0 sin dato … 7 extrema) |
| `m` | remontes: `{"tipo": cuántos}`, con los tipos de `nieve.bin` |
| `a` | altitudes `[más baja, más alta]` en metros |
| `w` | web oficial (`http` o `https`) |
