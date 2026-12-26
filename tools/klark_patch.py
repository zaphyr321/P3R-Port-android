#!/usr/bin/env python3
"""Parche minimo para la APK de prueba de klark231/p3r-recomp en chips sin PAC (Dimensity 7300).

Uso: klark_patch.py <arbol de p3r-recomp>. Mete el manejador de SIGILL de p3r_patch.py (RETAA -> RET, etc.) y deja el
pool de aplicacion en 4608 MB en vez de 9 GB (con 3285 MB el juego agoto el pool a los 194 s y con 4096 a los 618 s), y escribe los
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
sub("runtime/src/loader/run.cpp", "? size_t{9} << 30 :", "? size_t{4608} << 20 :")
# El detector de cuelgues de Unreal (FHeartBeatThread) mata el juego escribiendo en la direccion 3 si no se presenta
# un frame a tiempo (visto a los 127 s con los shaders compilando). Sus dos escrituras pasan a nop; se comprueba la
# instruccion original, asi que en otra version del juego no se toca nada.
sub("runtime/src/loader/run.cpp", "    if (!probe::install(g_main, err) || !tls::patch(g_main, err) ||\n",
    "    for (const size_t off : {size_t{0x18959a4}, size_t{0x18959b8}}) {\n"
    "        uint32_t* at = reinterpret_cast<uint32_t*>(g_main.base + off);\n"
    "        if (off + 4 <= g_main.size && *at == 0xb9000109u) {\n"
    "            *at = 0xd503201fu;\n"
    "            __builtin___clear_cache(reinterpret_cast<char*>(at), reinterpret_cast<char*>(at + 1));\n"
    "            printf(\"[p3r] detector de cuelgues de Unreal desactivado en main+0x%zx\\n\", off);\n"
    "        }\n"
    "    }\n"
    "    if (!probe::install(g_main, err) || !tls::patch(g_main, err) ||\n")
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
# Diagnostico con VROOOM (Vulkan por CPU): cada 60 frames presentados se guarda la imagen que pinto el juego en
# /storage/emulated/0/NieR-volcados (f<frame>_ventana.ppm), aunque no llegue a la pantalla. Maximo 40 por arranque.
win = "runtime/src/nnsdk/nvn/window.cpp"
sub(win, "#include <pthread.h>\n", "#include <pthread.h>\n#include <sys/stat.h>\n#include <cstdio>\n#include <cstdlib>\n")
sub(win, "        debug_dump_frame(t);\n", """        {
            static int saved = 0;
            const char* data = getenv("NIER_DATA");
            if (data && saved < 40 && w.presented % 60 == 30 && strstr(nvn::vk()->props.deviceName, "VROOOM")) {
                mkdir("/storage/emulated/0/NieR-volcados", 0777);
                if (FILE* f = fopen((std::string(data) + "/trazar").c_str(), "w")) {
                    fclose(f);
                    saved++;
                    NVN_LOG("vrooom: guardando la imagen %d de 40 en NieR-volcados\\n", saved);
                }
            }
        }
        debug_dump_frame(t);
""")
# VROOOM dentro de la APK: opcion fija en el menu de drivers. Se carga desde nativeLibraryDir con libadrenotools, sin
# zip, y no se descarta sola si tarda mas de la cuenta en dibujar el primer frame.
drv = "runtime/src/nnsdk/nvn/driver.cpp"
sub(drv, """    if (access((r + "/probando").c_str(), F_OK) == 0) {""",
    """    const bool builtin = folder == "vrooom_integrado";
    if (!builtin && access((r + "/probando").c_str(), F_OK) == 0) {""")
sub(drv, """    const std::string hooks = library_dir(), dir = r + "/" + folder + "/";
    if (FILE* t = fopen((r + "/probando").c_str(), "w")) fclose(t);""",
    """    const std::string hooks = library_dir(), dir = builtin ? hooks : r + "/" + folder + "/";
    if (!builtin)
        if (FILE* t = fopen((r + "/probando").c_str(), "w")) fclose(t);""")
sub(drv, """    const std::string part = "/drivers/" + g_folder + "/";""",
    """    const std::string part = g_folder == "vrooom_integrado" ? std::string("libvulkan_vrooom.so") : "/drivers/" + g_folder + "/";""")

drj = "android/java/io/github/klark231/p3rport/Drivers.java"
sub(drj, """    static File root(Context c) {""", """    static final String BUILTIN = "vrooom_integrado", BUILTIN_LIB = "libvulkan_vrooom.so";

    static boolean hasBuiltin(Context c) {
        return new File(c.getApplicationInfo().nativeLibraryDir, BUILTIN_LIB).isFile();
    }

    static void chooseBuiltin(Context c) throws IOException {
        root(c).mkdirs();
        new File(root(c), "probando").delete();
        try (FileWriter w = new FileWriter(new File(root(c), "elegido"))) {
            w.write(BUILTIN + "\\n" + BUILTIN_LIB + "\\n");
        }
    }

    static File root(Context c) {""")
sub(drj, """        if (lines.size() < 2 || !new File(new File(root(c), lines.get(0)), lines.get(1)).isFile()) return null;""",
    """        if (lines.size() >= 2 && BUILTIN.equals(lines.get(0))) return hasBuiltin(c) ? BUILTIN : null;
        if (lines.size() < 2 || !new File(new File(root(c), lines.get(0)), lines.get(1)).isFile()) return null;""")

dra = "android/java/io/github/klark231/p3rport/DriverActivity.java"
sub(dra, """        for (Drivers.Driver d : Drivers.list(this))""", """        if (Drivers.hasBuiltin(this))
            entry("VROOOM CPU (built-in)", "Draws with the CPU: very slow, only to compare pictures",
                    Drivers.BUILTIN.equals(chosen), () -> {
                        try {
                            Drivers.chooseBuiltin(this);
                        } catch (IOException e) {
                            say("Could not save it: " + e.getMessage(), true);
                            return;
                        }
                        build();
                    }, null);
        for (Drivers.Driver d : Drivers.list(this))""")

sub("tools/build_apk.sh", """cp $(find "$BUILD/adrenotools" -name 'lib*hook*.so') "$STAGE/lib/arm64-v8a/"\n""",
    """cp $(find "$BUILD/adrenotools" -name 'lib*hook*.so') "$STAGE/lib/arm64-v8a/"\ncp "$VROOOM_SO" "$STAGE/lib/arm64-v8a/libvulkan_vrooom.so"\n""")
# Permintaan pengguna: APK ini otomatis memakai VROOOM, apa pun pilihan di menu driver. Folder (atau berkas) bernama
# tanpa_vrooom di folder data game mengembalikan pilihan menu.
sub(drv, """    FILE* f = fopen((r + "/elegido").c_str(), "r");
    if (!f) return nullptr;
    const std::string folder = first_line(f), library = first_line(f);
    fclose(f);
""", """    std::string folder = "vrooom_integrado", library = "libvulkan_vrooom.so";
    const char* data = getenv("NIER_DATA");
    if (data && access((std::string(data) + "/tanpa_vrooom").c_str(), F_OK) == 0) {
        FILE* f = fopen((r + "/elegido").c_str(), "r");
        if (!f) return nullptr;
        folder = first_line(f), library = first_line(f);
        fclose(f);
    }
""")
print("klark_patch ok")
