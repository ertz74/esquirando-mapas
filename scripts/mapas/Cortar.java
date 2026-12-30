// Recorta una región de Geofabrik para VARIAS zonas en una sola lectura (mucho más rápido que en Python
// y con poca memoria). Mismas reglas que recortar() de datos.py. Escribe texto OPL, que datos.py pasa a PBF.
//   java -Xmx2g -cp planetiler.jar Cortar.java <origen.osm.pbf> <salida.opl> <o> <s> <e> <n> [<salida.opl> …]
import com.carrotsearch.hppc.cursors.LongCursor;
import com.onthegomap.planetiler.reader.osm.OsmElement;
import com.onthegomap.planetiler.reader.osm.OsmInputFile;
import java.io.BufferedWriter;
import java.io.FileOutputStream;
import java.io.OutputStream;
import java.io.OutputStreamWriter;
import java.io.Writer;
import java.nio.charset.StandardCharsets;
import java.nio.file.Path;
import java.util.ArrayDeque;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.TreeSet;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;
import java.util.function.Consumer;
import java.util.zip.GZIPOutputStream;
import org.roaringbitmap.longlong.Roaring64Bitmap;

public class Cortar {
  static final class Zona {
    double o, s, e, n;
    Writer sal;
    Roaring64Bitmap dentro = new Roaring64Bitmap(), vias = new Roaring64Bitmap(), extraVias = new Roaring64Bitmap(),
      nodos = new Roaring64Bitmap(), relaciones = new Roaring64Bitmap(), fronteras = new Roaring64Bitmap();
    Map<Long, TreeSet<String>> rutas = new HashMap<>();
  }

  /** Comprimido al mínimo: el texto sin comprimir ocupa diez veces el recorte y el disco es pequeño. */
  static OutputStream rapido(String ruta) throws java.io.IOException {
    return new GZIPOutputStream(new FileOutputStream(ruta), 1 << 16) {
      {
        def.setLevel(1);
      }
    };
  }

  /** Recorre el archivo en orden, descifrando los bloques en varios hilos. */
  static void recorrer(Path origen, Consumer<OsmElement> f) throws Exception {
    var hilos = Executors.newFixedThreadPool(4);
    var cola = new ArrayDeque<Future<List<OsmElement>>>();
    Runnable uno = () -> {
      try {
        for (var el : cola.removeFirst().get()) f.accept(el);
      } catch (Exception ex) {
        throw new RuntimeException(ex);
      }
    };
    try (var fuente = new OsmInputFile(origen).get()) {
      fuente.forEachBlock(bloque -> {
        cola.add(hilos.submit(() -> {
          var l = new ArrayList<OsmElement>();
          bloque.decodeElements().forEach(l::add);
          return (List<OsmElement>) l;
        }));
        if (cola.size() > 8) uno.run();
      });
      while (!cola.isEmpty()) uno.run();
    } finally {
      hilos.shutdown();
    }
  }

  static void texto(StringBuilder b, String t) {
    t.codePoints().forEach(c -> {
      if (c <= 0x20 || c == ',' || c == '=' || c == '@' || c == '%' || (c >= 0x7f && c <= 0xa0))
        b.append('%').append(Integer.toHexString(c)).append('%');
      else b.appendCodePoint(c);
    });
  }

  static StringBuilder cabeza(char tipo, OsmElement el, Map<String, Object> etiquetas) {
    var b = new StringBuilder().append(tipo).append(el.id());
    if (el.info() != null && el.info().version() > 0) b.append(" v").append(el.info().version());
    if (!etiquetas.isEmpty()) {
      b.append(" T");
      boolean primera = true;
      for (var par : etiquetas.entrySet()) {
        if (!primera) b.append(',');
        primera = false;
        texto(b, par.getKey());
        b.append('=');
        texto(b, String.valueOf(par.getValue()));
      }
    }
    return b;
  }

  static void escribir(Zona z, StringBuilder b) {
    try {
      z.sal.append(b).append('\n');
    } catch (Exception ex) {
      throw new RuntimeException(ex);
    }
  }

  static String cadena(OsmElement el, String clave) {
    var v = el.tags().get(clave);
    return v == null ? "" : String.valueOf(v);
  }

  public static void main(String[] args) throws Exception {
    var origen = Path.of(args[0]);
    var zonas = new ArrayList<Zona>();
    for (int i = 1; i < args.length; i += 5) {
      var z = new Zona();
      z.sal = new BufferedWriter(new OutputStreamWriter(rapido(args[i]), StandardCharsets.UTF_8), 1 << 20);
      z.o = Double.parseDouble(args[i + 1]);
      z.s = Double.parseDouble(args[i + 2]);
      z.e = Double.parseDouble(args[i + 3]);
      z.n = Double.parseDouble(args[i + 4]);
      zonas.add(z);
    }
    var alguna = new Roaring64Bitmap();

    // 1.ª lectura: qué toca cada rectángulo.
    recorrer(origen, el -> {
      if (el instanceof OsmElement.Node p) {
        for (var z : zonas)
          if (p.lon() >= z.o && p.lon() <= z.e && p.lat() >= z.s && p.lat() <= z.n) z.dentro.addLong(p.id());
      } else if (el instanceof OsmElement.Way v) {
        for (var z : zonas)
          for (LongCursor r : v.nodes())
            if (z.dentro.contains(r.value)) {
              z.vias.addLong(v.id());
              alguna.addLong(v.id());
              break;
            }
      } else if (el instanceof OsmElement.Relation rel) {
        boolean toca = false;
        for (var m : rel.members())
          if (m.type() == OsmElement.Type.WAY && alguna.contains(m.ref())) toca = true;
        if (!toca) return;
        String tipo = cadena(rel, "type"), ruta = cadena(rel, "route"), ref = cadena(rel, "ref");
        for (var z : zonas) {
          var suyas = new ArrayList<Long>();
          for (var m : rel.members())
            if (m.type() == OsmElement.Type.WAY && z.vias.contains(m.ref())) suyas.add(m.ref());
          if (suyas.isEmpty()) continue;
          if (tipo.equals("boundary") && cadena(rel, "admin_level").equals("2")) {
            suyas.forEach(z.fronteras::addLong);
          } else if (tipo.equals("route") && (ruta.equals("hiking") || ruta.equals("foot")) && !ref.isEmpty()) {
            for (var v : suyas) z.rutas.computeIfAbsent(v, k -> new TreeSet<>()).add(ref);
          } else if (tipo.equals("multipolygon")) {
            z.relaciones.addLong(rel.id());
            for (var m : rel.members()) {
              if (m.type() == OsmElement.Type.WAY) z.extraVias.addLong(m.ref());
              else if (m.type() == OsmElement.Type.NODE) z.nodos.addLong(m.ref());
            }
          }
        }
      }
    });

    // 2.ª lectura: los puntos que piden las líneas que se van a escribir (las con etiquetas y las de las áreas).
    recorrer(origen, el -> {
      if (el instanceof OsmElement.Way v)
        for (var z : zonas)
          if (z.extraVias.contains(v.id()) || (!v.tags().isEmpty() && z.vias.contains(v.id())))
            for (LongCursor r : v.nodes()) z.nodos.addLong(r.value);
    });

    // 3.ª lectura: escribir.
    recorrer(origen, el -> {
      if (el instanceof OsmElement.Node p) {
        for (var z : zonas) {
          boolean suelto = !p.tags().isEmpty() && z.dentro.contains(p.id());
          if (!suelto && !z.nodos.contains(p.id())) continue;
          Map<String, Object> t = new LinkedHashMap<>(p.tags());
          var natural = cadena(p, "natural");
          if (suelto && (natural.equals("peak") || natural.equals("volcano"))) {
            long alt = 0;
            try {
              alt = (long) Math.rint(Double.parseDouble(cadena(p, "ele").replace(',', '.')));
            } catch (NumberFormatException ex) {
              alt = 0;
            }
            t.put("esq:rango", alt >= 3000 ? "1" : alt >= 2500 ? "2" : "3");
            if (alt != 0) t.put("esq:alt", Long.toString(alt));
          }
          escribir(z, cabeza('n', p, t).append(" x").append(p.lon()).append(" y").append(p.lat()));
        }
      } else if (el instanceof OsmElement.Way v) {
        for (var z : zonas) {
          boolean propia = !v.tags().isEmpty() && z.vias.contains(v.id());
          if (!propia && !z.extraVias.contains(v.id())) continue;
          Map<String, Object> t = new LinkedHashMap<>(v.tags());
          if (propia) {
            var rutas = z.rutas.get(v.id());
            if (rutas != null) t.put("esq:ruta", String.join(" ", rutas.stream().limit(3).toList()));
            if (z.fronteras.contains(v.id())) t.put("esq:frontera", "yes");
          }
          var b = cabeza('w', v, t).append(" N");
          boolean primero = true;
          for (LongCursor r : v.nodes()) {
            if (!primero) b.append(',');
            primero = false;
            b.append('n').append(r.value);
          }
          escribir(z, b);
        }
      } else if (el instanceof OsmElement.Relation rel) {
        for (var z : zonas) {
          if (!z.relaciones.contains(rel.id())) continue;
          var b = cabeza('r', rel, rel.tags()).append(" M");
          boolean primero = true;
          for (var m : rel.members()) {
            if (!primero) b.append(',');
            primero = false;
            b.append(m.type() == OsmElement.Type.NODE ? 'n' : m.type() == OsmElement.Type.WAY ? 'w' : 'r')
              .append(m.ref()).append('@');
            texto(b, m.role());
          }
          escribir(z, b);
        }
      }
    });
    for (var z : zonas) z.sal.close();
  }
}
