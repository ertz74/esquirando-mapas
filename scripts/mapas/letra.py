"""Convierte la letra Noto Sans (TTF) en los «glifos» que entiende MapLibre."""
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from comun import W

TAM, AUMENTO, BORDE, RADIO, CORTE = 24, 4, 3, 8, 0.25
RANGOS = (0, 256, 512, 768, 7680, 8192)
LETRAS = ("NotoSans-Regular", "NotoSans-SemiBold", "NotoSans-Italic")


def num(n):
    s = bytearray()
    while True:
        b, n = n & 127, n >> 7
        s.append(b | (128 if n else 0))
        if not n:
            return bytes(s)


def entero(campo, v):
    return num(campo << 3) + num(v)


def datos(campo, d):
    return num(campo << 3 | 2) + num(len(d)) + d


def zigzag(v):
    return v * 2 if v >= 0 else -v * 2 - 1


def glifo(fuente, ascenso, c):
    letra = chr(c)
    avance = round(fuente.getlength(letra) / AUMENTO)
    x0, y0, x1, y1 = fuente.getbbox(letra, anchor="ls")  # y negativa hacia arriba
    if x1 <= x0 or y1 <= y0:
        return datos(3, entero(1, c) + entero(3, 0) + entero(4, 0) + entero(5, 0)
                     + entero(6, zigzag(-ascenso)) + entero(7, avance))
    izq, arriba = x0 // AUMENTO, y0 // AUMENTO
    ancho = -(-x1 // AUMENTO) - izq
    alto = -(-y1 // AUMENTO) - arriba
    tot_w, tot_h = ancho + 2 * BORDE, alto + 2 * BORDE
    img = Image.new("L", (tot_w * AUMENTO, tot_h * AUMENTO), 0)
    ImageDraw.Draw(img).text(((BORDE - izq) * AUMENTO, (BORDE - arriba) * AUMENTO), letra,
                             font=fuente, fill=255, anchor="ls")
    dentro = np.asarray(img) > 127
    p = np.pad(dentro, 1)
    filo_fuera = ~dentro & (p[:-2, 1:-1] | p[2:, 1:-1] | p[1:-1, :-2] | p[1:-1, 2:])
    filo_dentro = dentro & ~(p[:-2, 1:-1] & p[2:, 1:-1] & p[1:-1, :-2] & p[1:-1, 2:])
    cy, cx = np.mgrid[0:tot_h, 0:tot_w]
    centro = (np.stack([cy.ravel(), cx.ravel()], 1) + 0.5) * AUMENTO - 0.5
    interior = dentro[np.clip(centro[:, 0].round().astype(int), 0, dentro.shape[0] - 1),
                      np.clip(centro[:, 1].round().astype(int), 0, dentro.shape[1] - 1)]
    dist = np.zeros(len(centro))
    for filo, sel, signo in ((filo_dentro, ~interior, 1), (filo_fuera, interior, -1)):
        borde = np.argwhere(filo).astype(np.float32)
        if len(borde) and sel.any():
            q = centro[sel].astype(np.float32)
            d2 = ((q[:, None, :] - borde[None, :, :]) ** 2).sum(2).min(1)
            dist[sel] = signo * np.sqrt(d2) / AUMENTO
    v = np.clip(np.round(255 - 255 * (dist / RADIO + CORTE)), 0, 255).astype(np.uint8)
    return datos(3, entero(1, c) + datos(2, v.tobytes()) + entero(3, ancho) + entero(4, alto)
                 + entero(5, zigzag(izq)) + entero(6, zigzag(-arriba - ascenso)) + entero(7, avance))


def generar():
    base = W / "herramientas" / "letra"
    for nombre in LETRAS:
        destino = base / "glifos" / nombre
        if (destino / f"{RANGOS[-1]}-{RANGOS[-1] + 255}.pbf").exists():
            continue
        destino.mkdir(parents=True, exist_ok=True)
        fuente = ImageFont.truetype(str(base / f"{nombre}.ttf"), TAM * AUMENTO,
                                    layout_engine=ImageFont.Layout.BASIC)
        ascenso = round(fuente.getmetrics()[0] / AUMENTO)
        for r in RANGOS:
            intervalo = f"{r}-{r + 255}"
            cuerpo = datos(1, nombre.encode()) + datos(2, intervalo.encode())
            cuerpo += b"".join(glifo(fuente, ascenso, c) for c in range(max(r, 32), r + 256))
            (destino / f"{intervalo}.pbf").write_bytes(datos(1, cuerpo))
        print(f"  glifos de {nombre}")


if __name__ == "__main__":
    generar()
