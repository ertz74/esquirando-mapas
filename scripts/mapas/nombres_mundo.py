"""Deja en zona.osm.pbf nombres que se puedan leer y prepara las letras que faltan.

  nombres_mundo.py <zona>
Un nombre en otro alfabeto se cambia por su forma latina si OpenStreetMap la tiene; si no, se deja el original
(se dibuja con su letra Noto). El devanagari se pasa a letras latinas porque MapLibre no lo compone bien.
"""
import re
import sys
import unicodedata

import osmium
from PIL import ImageFont

import letra
from comun import W, zona

CLAVES = ("name:en", "int_name", "name:ja-Latn", "name:ja_rm", "name:zh_pinyin", "name:ka-Latn", "name:ru-Latn",
          "name:ne-Latn", "name:bo-Latn", "name:fr", "name:es", "name:de")
ETIQUETAS = ("name", "ref", "esq:ruta")
NOTO = "/usr/share/fonts/truetype/noto/NotoSans"
CJK = "/usr/share/fonts/opentype/noto/NotoSansCJK-{}.ttc"
ESCRITURAS = (((0x530, 0x58F), "Armenian"), ((0x600, 0x6FF), "Arabic"), ((0x750, 0x77F), "Arabic"),
              ((0xFB50, 0xFDFF), "Arabic"), ((0xFE70, 0xFEFF), "Arabic"), ((0xE00, 0xE7F), "Thai"),
              ((0x10A0, 0x10FF), "Georgian"), ((0x1C90, 0x1CBF), "Georgian"), ((0x2D00, 0x2D2F), "Georgian"),
              ((0x2D30, 0x2D7F), "Tifinagh"))
CHINO = ((0x2E80, 0x9FFF), (0xAC00, 0xD7AF), (0xF900, 0xFAFF), (0xFF00, 0xFFEF))

VOCAL = dict(zip("अआइईउऊऋएऐओऔऍऑ", "a ā i ī u ū ṛ e ai o au e o".split()))
SIGNO = dict(zip("ािीुूृेैोौॅॉ", "ā i ī u ū ṛ e ai o au e o".split()))
CONS = dict(zip("कखगघङचछजझञटठडढणतथदधनपफबभमयरलवशषसहळ",
                "k kh g gh ng ch chh j jh ny t th d dh n t th d dh n p ph b bh m y r l w sh sh s h l".split()))


def latina(c):
    return not c.isalpha() or c <= "\u024f" or "\u1e00" <= c <= "\u1eff"


def devanagari(t):
    """Transliteración sencilla, con la «a» final muda como en nepalí e hindi."""
    salida = []
    for palabra in unicodedata.normalize("NFD", t).split(" "):
        r, pendiente = "", False
        for c in palabra:
            if c in CONS:
                r += ("a" if pendiente else "") + CONS[c]
                pendiente = True
                continue
            if c in SIGNO:
                r += SIGNO[c]
            elif c == "्" or c == "़":
                pass
            elif c in "ंँ":
                r += ("a" if pendiente else "") + "n"
            elif c == "ः":
                r += ("a" if pendiente else "") + "h"
            else:
                r += ("a" if pendiente and c in VOCAL else "") + VOCAL.get(
                    c, str(unicodedata.digit(c)) if c.isdigit() else c)
            pendiente = False
        salida.append(r[:1].upper() + r[1:])
    return " ".join(salida)


def legible(tags):
    n = tags["name"]
    if all(latina(c) for c in n):
        return n
    for k in CLAVES:
        v = tags.get(k, "")
        if v and all(latina(c) for c in v):
            return v
    trozo = re.match(r"^[^\u0370-\U0010ffff]{3,}", n)  # «Imlil ⵉⵎⵍⵉⵍ»
    if trozo and any(c.isalpha() for c in trozo[0]):
        return trozo[0].strip(" -/(")
    if any("\u0900" <= c <= "\u097f" for c in n):
        return devanagari(n)
    if any("\u0f00" <= c <= "\u0fff" for c in n):  # el tibetano sin componer no se entiende
        return tags.get("name:zh") or ""
    return n


def fuente_de(c, estilo):
    negrita = "SemiBold" in estilo
    for (a, b), nombre in ESCRITURAS:
        if a <= c <= b:
            peso = "Bold" if negrita and nombre != "Tifinagh" else "Regular"
            return f"{NOTO}{nombre}-{peso}.ttf"
    if any(a <= c <= b for a, b in CHINO):
        return CJK.format("Bold" if negrita else "Regular")
    return str(W / "herramientas" / "letra" / f"{estilo}.ttf")


def glifos(codigos):
    """Los rangos de siempre ya están; los demás se escriben solo con las letras de esta zona."""
    tam, aum = letra.TAM, letra.AUMENTO
    rangos = {}
    for c in codigos:
        r = c // 256 * 256
        if 32 <= c < 65536 and r not in letra.RANGOS:
            rangos.setdefault(r, []).append(c)
    abiertas = {}

    def abrir(ruta):
        if ruta not in abiertas:
            abiertas[ruta] = ImageFont.truetype(ruta, tam * aum, layout_engine=ImageFont.Layout.BASIC)
        return abiertas[ruta]

    def tiene(fuente, c):
        def dibujo(x):
            m = fuente.getmask(chr(x))
            return m.size, bytes(m)
        return chr(c).isspace() or unicodedata.category(chr(c))[0] in "CZM" or dibujo(c) != dibujo(0x10FFFD)

    def con_letra(c, estilo):
        """La fuente que de verdad tiene esa letra; si ninguna, no se dibuja (nunca un cuadradito)."""
        for ruta in (fuente_de(c, estilo), CJK.format("Regular"), "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"):
            if tiene(abrir(ruta), c):
                return abrir(ruta)
        return None

    for estilo in letra.LETRAS:
        destino = W / "herramientas" / "letra" / "glifos" / estilo
        principal = abrir(str(W / "herramientas" / "letra" / f"{estilo}.ttf"))
        ascenso = round(principal.getmetrics()[0] / aum)
        for r, suyas in rangos.items():
            cuerpo = letra.datos(1, estilo.encode()) + letra.datos(2, f"{r}-{r + 255}".encode())
            cuerpo += b"".join(letra.glifo(f, ascenso, c) for c in sorted(suyas) if (f := con_letra(c, estilo)))
            (destino / f"{r}-{r + 255}.pbf").write_bytes(letra.datos(1, cuerpo))


def preparar(ident):
    z = zona(ident)
    letra.generar()
    origen, hecho = z["datos"] / "zona.osm.pbf", z["datos"] / "nombres.hecho"
    if hecho.exists():  # otra zona puede haber reescrito las letras: se rehacen las de esta
        glifos({int(c) for c in hecho.read_text().split()})
        return
    codigos, cambiados, quitados = set(), 0, 0
    temporal = z["datos"] / "zona.nombres.tmp.osm.pbf"
    temporal.unlink(missing_ok=True)
    with osmium.SimpleWriter(str(temporal)) as sal:
        for o in osmium.FileProcessor(str(origen)):
            if len(o.tags):
                tags = dict(o.tags)
                if "name" in tags:
                    n = legible(tags)
                    if n != tags["name"]:
                        cambiados += 1
                        quitados += not n
                        if n:
                            tags["name"] = n
                        else:
                            del tags["name"]
                        o = o.replace(tags=tags)
                for k in ETIQUETAS:
                    codigos.update(map(ord, tags.get(k, "")))
            sal.add(o)
    temporal.rename(origen)
    if any(0x600 <= c <= 0x6FF for c in codigos):  # formas unidas del árabe
        codigos.update(range(0xFE70, 0xFF00))
        codigos.update(range(0xFB50, 0xFC00))
    hecho.write_text(" ".join(map(str, sorted(codigos))))
    glifos(codigos)
    otros = sum(1 for c in codigos if c >= 0x400 and not 0x1E00 <= c <= 0x22FF)
    print(f"  nombres pasados a letra latina: {cambiados - quitados}; quitados: {quitados}; letras no latinas: {otros}")


if __name__ == "__main__":
    preparar(sys.argv[1])
