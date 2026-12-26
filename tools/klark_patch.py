#!/usr/bin/env python3
"""Parche minimo para la APK de prueba de klark231/p3r-recomp en chips sin PAC (Dimensity 7300).

Uso: klark_patch.py <arbol de p3r-recomp>. Mete el manejador de SIGILL de p3r_patch.py (RETAA -> RET, etc.) y deja el
pool de aplicacion en 4096 MB en vez de 9 GB (con 3285 MB el juego agoto el pool a los 194 s), y escribe los
ajustes de partida que funcionan en ese telefono.
"""
import ast
import pathlib
import sys

root = pathlib.Path(sys.argv[1])
tree = ast.parse((pathlib.Path(__file__).with_name("p3r_patch.py")).read_text(encoding="utf-8"))
handler = next(n.value.value for n in tree.body
               if isinstance(n, ast.Assign) and getattr(n.targets[0], "id", "") == "HANDLER")


def sub(path, old, new):
    p = root / path
    s = p.read_text(encoding="utf-8")
    if s.count(old) != 1:
        sys.exit(f"FAIL {path}: {old!r} aparece {s.count(old)} veces")
    p.write_text(s.replace(old, new), encoding="utf-8")


crash = "runtime/src/loader/crash.cpp"
text = (root / crash).read_text(encoding="utf-8")
inc = '#include "loader/imports.h"\n'
for h in ('#include "loader/nso.h"\n', "#include <cmath>\n"):
    if h not in text:
        sub(crash, inc, inc + h)
sub(crash, "std::atomic<uint64_t> g_watch_page{0};", handler.strip("\n") + "\n\nstd::atomic<uint64_t> g_watch_page{0};")
uc = "    auto& mc = static_cast<ucontext_t*>(ctx)->uc_mcontext;\n"
sub(crash, uc, uc + "    if (sig == SIGILL && handle_sigill(mc)) return;\n")
sub("runtime/src/loader/run.cpp", "? size_t{9} << 30 :", "? size_t{4096} << 20 :")
# Ajustes de partida: los que funcionan en el telefono de prueba (su p3r.ini). Se escriben una sola vez (marca
# p3r_bawaan); solo las claves que faltan, asi que lo elegido en el menu no se toca.
DEFAULTS = r"""void write_default_settings() {
    const nnsdk::ini::Values have = nnsdk::ini::read();
    if (have.count("p3r_bawaan")) return;
    static const char* const kDefaults[][2] = {
        {"sombras_baja", "1"}, {"sin_sombras", "1"}, {"sin_sombras_dinamicas", "1"}, {"sin_af", "1"},
        {"low_memory", "1"}, {"ue_calidad", "3"}, {"ue_resolucion", "60"}, {"ue_salida", "67"},
        {"capture_button_on", "1"}, {"p3r_bawaan", "1"}};
    FILE* f = fopen(nnsdk::ini::path().c_str(), "a");
    if (!f) return;
    fputc('\n', f);
    for (const auto& kv : kDefaults)
        if (!have.count(kv[0])) fprintf(f, "%s = %s\n", kv[0], kv[1]);
    fclose(f);
}

"""
run = "runtime/src/loader/run.cpp"
sig = "size_t app_pool_size(uint64_t program_id) {\n"
sub(run, sig, DEFAULTS + sig + "    write_default_settings();\n")
# Memoria cada 5 s en el log (y volcado a disco, para que no se pierda si Android mata el proceso), y el motivo del
# ultimo cierre dentro del informe.
loop = "        usleep(100'000);\n        if (tenths % 10 == 0 && list_threads"
sub(run, loop, "        usleep(100'000);\n" + r"""        if (tenths % 50 == 0) {
            long resident = 0, available = 0;
            char row[128];
            if (FILE* f = fopen("/proc/self/status", "r")) {
                while (fgets(row, sizeof row, f))
                    if (sscanf(row, "VmRSS: %ld kB", &resident) == 1) break;
                fclose(f);
            }
            if (FILE* f = fopen("/proc/meminfo", "r")) {
                while (fgets(row, sizeof row, f))
                    if (sscanf(row, "MemAvailable: %ld kB", &available) == 1) break;
                fclose(f);
            }
            printf("[mem] %d s: resident %ld MB, available %ld MB\n", tenths / 10, resident / 1024, available / 1024);
            fflush(stdout);
        }
""" + "        if (tenths % 10 == 0 && list_threads")
sub("android/java/io/github/klark231/p3rport/BugReport.java", '"rutas.txt", "integer_textures.txt"',
    '"rutas.txt", "integer_textures.txt", "last_exit.txt"')
# En un segfault: las instrucciones alrededor de pc, lr y los primeros marcos, y la memoria a la que apuntan los
# registros, para desensamblarlo sin tener el juego.
bt = """        if (frame[0] <= fp) break;
        fp = frame[0];
    }
    fflush(out);
"""
sub(crash, bt, bt + r"""    if (!snapshot && sig != SIGUSR2) {
        uint64_t at[5] = {mc.pc, mc.regs[30], 0, 0, 0};
        uint64_t walk = mc.regs[29];
        for (int k = 2; k < 5 && walk && !(walk & 7) && readable(walk); k++) {
            auto* frame = reinterpret_cast<uint64_t*>(walk);
            at[k] = frame[1] & 0x0000007fffffffffull;
            if (frame[0] <= walk) break;
            walk = frame[0];
        }
        for (uint64_t a : at) {
            a &= 0x0000007fffffffffull;
            const uint64_t lo = (a - 0x200) & ~3ull;
            if (!a || !readable(lo) || !readable(a + 0x3c)) continue;
            fprintf(out, "CODE %s", describe_addr(a).c_str());
            for (uint64_t w = lo; w < a + 0x40; w += 4)
                fprintf(out, "%s%08x", (w - lo) % 64 ? " " : "\n  ", *reinterpret_cast<const uint32_t*>(w));
            fprintf(out, "\n");
        }
        for (int r = 0; r < 29; r++) {
            const uint64_t v = mc.regs[r] & ~7ull;
            if (v < 0x100000 || !readable(v) || !readable(v + 0x78)) continue;
            fprintf(out, "MEM x%d %llx:", r, static_cast<unsigned long long>(v));
            for (int w = 0; w < 16; w++)
                fprintf(out, " %016llx", static_cast<unsigned long long>(reinterpret_cast<const uint64_t*>(v)[w]));
            fprintf(out, "\n");
        }
        fflush(out);
    }
""")
# En el informe, las imagenes del frame capturado van antes que los shaders: si la subida del zip se corta, llegan
# igual el log y las imagenes, que es lo que dice donde esta el fallo.
br = "android/java/io/github/klark231/p3rport/BugReport.java"
text = (root / br).read_text(encoding="utf-8")
a = text.index("                // The Switch 2 shaders the game bound")
b = text.index("                File[] dumps = new File(DUMPS).listFiles();")
c = text.index("                result = String.format(")
(root / br).write_text(text[:a] + text[b:c] + text[a:b] + text[c:], encoding="utf-8")
print("klark_patch ok")
