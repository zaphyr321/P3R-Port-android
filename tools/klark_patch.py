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
# VROOOM tidak bisa menampilkan swapchain di HP ini (layar hitam, padahal gambar yang dirender benar). Dengan VROOOM,
# tidak dibuat swapchain: gambar game disalin ke memori CPU lalu ditulis ke ANativeWindow dengan lock/unlockAndPost.
sub(win, "#include <pthread.h>\n", "#include <pthread.h>\n#include <dlfcn.h>\n")
sub(win, "bool create_swapchain(nvn::Window& w) {\n    nvn::VkContext* c = nvn::vk();\n    if (!c) return false;\n",
    """bool cpu_window() {
    nvn::VkContext* c = nvn::vk();
    return c && strstr(c->props.deviceName, "VROOOM");
}

bool create_swapchain(nvn::Window& w) {
    nvn::VkContext* c = nvn::vk();
    if (!c) return false;
    if (cpu_window()) {
        NVN_LOG("vrooom: tanpa swapchain, gambar dikirim ke layar lewat CPU\\n");
        return true;
    }
""")
sub(win, "// The picture on screen: frame generation's picture", """// Gambar game -> image 1280x720 -> buffer CPU -> ANativeWindow.
void cpu_show(nvn::Window& w, nvn::Texture* t) {
    using namespace nvn;
    constexpr uint32_t W = 1280, H = 720;
    VkContext* c = vk();
    if (!w.native_window || !t) return;
    static VkImage image;
    static VkBuffer buffer;
    static VkCommandPool pool;
    static VkCommandBuffer cmd;
    static VkFence fence;
    static const uint8_t* pixels;
    static int state = 0;  // 0: belum, 1: siap, -1: gagal
    using SetGeometry = int32_t (*)(ANativeWindow*, int32_t, int32_t, int32_t);
    using Lock = int32_t (*)(ANativeWindow*, ANativeWindow_Buffer*, ARect*);
    using Post = int32_t (*)(ANativeWindow*);
    static SetGeometry set_geometry;
    static Lock lock_window;
    static Post post;
    auto alloc = [&](const VkMemoryRequirements& req, VkMemoryPropertyFlags want) -> VkDeviceMemory {
        for (uint32_t k = 0; k < c->memory.memoryTypeCount; k++)
            if ((req.memoryTypeBits >> k & 1) && (c->memory.memoryTypes[k].propertyFlags & want) == want) {
                VkMemoryAllocateInfo ai{VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO};
                ai.allocationSize = req.size;
                ai.memoryTypeIndex = k;
                VkDeviceMemory m = VK_NULL_HANDLE;
                return vkAllocateMemory(c->device, &ai, nullptr, &m) == VK_SUCCESS ? m : VK_NULL_HANDLE;
            }
        return VK_NULL_HANDLE;
    };
    if (state == 0) {
        state = -1;
        void* lib = dlopen("libandroid.so", RTLD_NOW);
        if (lib) {
            set_geometry = reinterpret_cast<SetGeometry>(dlsym(lib, "ANativeWindow_setBuffersGeometry"));
            lock_window = reinterpret_cast<Lock>(dlsym(lib, "ANativeWindow_lock"));
            post = reinterpret_cast<Post>(dlsym(lib, "ANativeWindow_unlockAndPost"));
        }
        VkImageCreateInfo ii{VK_STRUCTURE_TYPE_IMAGE_CREATE_INFO};
        ii.imageType = VK_IMAGE_TYPE_2D;
        ii.format = VK_FORMAT_R8G8B8A8_UNORM;
        ii.extent = {W, H, 1};
        ii.mipLevels = ii.arrayLayers = 1;
        ii.samples = VK_SAMPLE_COUNT_1_BIT;
        ii.usage = VK_IMAGE_USAGE_TRANSFER_SRC_BIT | VK_IMAGE_USAGE_TRANSFER_DST_BIT | VK_IMAGE_USAGE_COLOR_ATTACHMENT_BIT;
        VkBufferCreateInfo bi{VK_STRUCTURE_TYPE_BUFFER_CREATE_INFO};
        bi.size = W * H * 4;
        bi.usage = VK_BUFFER_USAGE_TRANSFER_DST_BIT;
        if (!post || !set_geometry || !lock_window || vkCreateImage(c->device, &ii, nullptr, &image) != VK_SUCCESS ||
            vkCreateBuffer(c->device, &bi, nullptr, &buffer) != VK_SUCCESS)
            return;
        VkMemoryRequirements ir, br;
        vkGetImageMemoryRequirements(c->device, image, &ir);
        vkGetBufferMemoryRequirements(c->device, buffer, &br);
        VkDeviceMemory im = alloc(ir, 0);
        VkDeviceMemory bm = alloc(br, VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT | VK_MEMORY_PROPERTY_HOST_COHERENT_BIT);
        void* mapped = nullptr;
        if (!im || !bm || vkBindImageMemory(c->device, image, im, 0) != VK_SUCCESS ||
            vkBindBufferMemory(c->device, buffer, bm, 0) != VK_SUCCESS ||
            vkMapMemory(c->device, bm, 0, VK_WHOLE_SIZE, 0, &mapped) != VK_SUCCESS)
            return;
        pixels = static_cast<const uint8_t*>(mapped);
        VkCommandPoolCreateInfo pci{VK_STRUCTURE_TYPE_COMMAND_POOL_CREATE_INFO};
        pci.flags = VK_COMMAND_POOL_CREATE_RESET_COMMAND_BUFFER_BIT;
        pci.queueFamilyIndex = c->queue_family;
        vkCreateCommandPool(c->device, &pci, nullptr, &pool);
        VkCommandBufferAllocateInfo ai{VK_STRUCTURE_TYPE_COMMAND_BUFFER_ALLOCATE_INFO};
        ai.commandPool = pool;
        ai.level = VK_COMMAND_BUFFER_LEVEL_PRIMARY;
        ai.commandBufferCount = 1;
        vkAllocateCommandBuffers(c->device, &ai, &cmd);
        VkFenceCreateInfo fi{VK_STRUCTURE_TYPE_FENCE_CREATE_INFO};
        vkCreateFence(c->device, &fi, nullptr, &fence);
        state = 1;
        NVN_LOG("vrooom: jalur layar CPU siap\\n");
    }
    if (state != 1) return;
    {
        std::unique_lock executor_lock(executor_mutex());
        VkCommandBufferBeginInfo bi{VK_STRUCTURE_TYPE_COMMAND_BUFFER_BEGIN_INFO};
        bi.flags = VK_COMMAND_BUFFER_USAGE_ONE_TIME_SUBMIT_BIT;
        vkResetCommandBuffer(cmd, 0);
        vkBeginCommandBuffer(cmd, &bi);
        VkMemoryBarrier mb{VK_STRUCTURE_TYPE_MEMORY_BARRIER};
        mb.srcAccessMask = VK_ACCESS_MEMORY_WRITE_BIT;
        mb.dstAccessMask = VK_ACCESS_TRANSFER_READ_BIT;
        vkCmdPipelineBarrier(cmd, VK_PIPELINE_STAGE_ALL_COMMANDS_BIT, VK_PIPELINE_STAGE_TRANSFER_BIT, 0, 1, &mb, 0,
                             nullptr, 0, nullptr);
        barrier(cmd, image, VK_IMAGE_LAYOUT_UNDEFINED, VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL);
        if (!blit_to_swapchain(*t, w.crop, image, VK_FORMAT_R8G8B8A8_UNORM, VkExtent2D{W, H}, cmd)) {
            VkClearColorValue black{};
            VkImageSubresourceRange range{VK_IMAGE_ASPECT_COLOR_BIT, 0, 1, 0, 1};
            vkCmdClearColorImage(cmd, image, VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL, &black, 1, &range);
        }
        barrier(cmd, image, VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL, VK_IMAGE_LAYOUT_TRANSFER_SRC_OPTIMAL);
        VkBufferImageCopy region{};
        region.imageSubresource = {VK_IMAGE_ASPECT_COLOR_BIT, 0, 0, 1};
        region.imageExtent = {W, H, 1};
        vkCmdCopyImageToBuffer(cmd, image, VK_IMAGE_LAYOUT_TRANSFER_SRC_OPTIMAL, buffer, 1, &region);
        vkEndCommandBuffer(cmd);
        VkSubmitInfo si{VK_STRUCTURE_TYPE_SUBMIT_INFO};
        si.commandBufferCount = 1;
        si.pCommandBuffers = &cmd;
        std::lock_guard queue_lock(vk_queue_mutex());
        vkResetFences(c->device, 1, &fence);
        vkQueueSubmit(c->queue, 1, &si, fence);
    }
    vkWaitForFences(c->device, 1, &fence, VK_TRUE, UINT64_MAX);
    ANativeWindow* window = static_cast<ANativeWindow*>(w.native_window);
    set_geometry(window, W, H, 1 /* WINDOW_FORMAT_RGBA_8888 */);
    ANativeWindow_Buffer out{};
    if (const int32_t r = lock_window(window, &out, nullptr); r != 0) {
        static int logged = 0;
        if (logged++ < 3) NVN_LOG("vrooom: ANativeWindow_lock gagal (%d)\\n", r);
        return;
    }
    const uint32_t rows = std::min<uint32_t>(H, out.height), cols = std::min<uint32_t>(W, out.width);
    for (uint32_t y = 0; y < rows; y++) {
        auto* dst = static_cast<uint32_t*>(out.bits) + size_t{y} * out.stride;
        const auto* src = reinterpret_cast<const uint32_t*>(pixels) + size_t{y} * W;
        for (uint32_t x = 0; x < cols; x++) dst[x] = src[x] | 0xff000000u;  // alpha game diabaikan
    }
    post(window);
    nnsdk::frame_presented();
}

// The picture on screen: frame generation's picture""")
sub(win, "    std::lock_guard present_lock(g_present_mutex);\n    if (!w.swapchain) return;\n",
    "    std::lock_guard present_lock(g_present_mutex);\n    if (cpu_window()) {\n        cpu_show(w, t);\n        return;\n    }\n    if (!w.swapchain) return;\n")
sub(win, "    if (!w.swapchain) {  // sin ventana (en segundo plano)",
    "    if (!w.swapchain && !(cpu_window() && w.native_window)) {  // sin ventana (en segundo plano)")
# Deteksi kedipan warna (Lounge, PanVK): rata-rata warna gambar game tiap frame; kalau melonjak bolak-balik, dicatat
# di log dan frame-nya direkam otomatis (maks. 1 kejadian x 2 frame). Matikan: <data>/tanpa_deteksi_kedip.
sub(win, "    if (NVN_FLAG(\"captura_barras\")) {\n        int rows[2]", """    {
        float mean[3] = {};
        for (int k = 0; k < kProbeW * kProbeH; k++) {
            const uint8_t* q = p.mapped + k * bytes;
            if (p.format == VK_FORMAT_A2B10G10R10_UNORM_PACK32) {
                uint32_t v;
                memcpy(&v, q, 4);
                for (int c = 0; c < 3; c++) mean[c] += (v >> (10 * c) & 0x3ff) / 4.0f;
            } else if (p.format == VK_FORMAT_R16G16B16A16_SFLOAT) {
                uint16_t h[3];
                memcpy(h, q, 6);
                for (int c = 0; c < 3; c++) mean[c] += std::min(std::max(half_to_float(h[c]), 0.0f), 1.0f) * 255;
            } else {
                const bool bgr = p.format == VK_FORMAT_B8G8R8A8_UNORM || p.format == VK_FORMAT_B8G8R8A8_SRGB;
                for (int c = 0; c < 3; c++) mean[c] += q[bgr ? 2 - c : c];
            }
        }
        constexpr int kHistory = 30;
        static float history[kHistory][3];
        static int jumps[kHistory];  // +1 melonjak terang, -1 melonjak gelap
        static int seen = 0, taken_at = 0;
        float* now_mean = history[seen % kHistory];
        for (int c = 0; c < 3; c++) now_mean[c] = mean[c] / (kProbeW * kProbeH);
        jumps[seen % kHistory] = 0;
        if (seen > 0) {
            const float* before = history[(seen - 1) % kHistory];
            float biggest = 0, sum = 0;
            for (int c = 0; c < 3; c++) {
                biggest = std::max(biggest, std::fabs(now_mean[c] - before[c]));
                sum += now_mean[c] - before[c];
            }
            if (biggest > 14) jumps[seen % kHistory] = sum > 0 ? 1 : -1;
        }
        seen++;
        // Gambar rusak seperti derau (Dorm Entrance): selisih sampel bersebelahan sangat besar di 8 frame beruntun.
        float rough = 0;
        for (int y = 0; y < kProbeH; y++)
            for (int x = 1; x < kProbeW; x++) rough += std::fabs(lum[y * kProbeW + x] - lum[y * kProbeW + x - 1]);
        rough /= kProbeH * (kProbeW - 1) * 3;
        static int noisy = 0, noise_taken = 0;
        noisy = rough > 70 ? noisy + 1 : 0;
        if (noisy == 8 && noise_taken < 1) {
            noise_taken++;
            NVN_LOG("derau: gambar penuh derau (selisih rata-rata %.0f): frame direkam\\n", rough);
            nvn::request_trace(true);
        }
        // Adegan hampir seluruhnya hitam (dialog Mitsuru di Lounge): direkam otomatis, maks. 2.
        {
            int dark = 0;
            float total = 0;
            for (int k = 0; k < kProbeW * kProbeH; k++) dark += lum[k] < 90, total += lum[k];
            static int dark_run = 0, dark_taken = 0;
            static auto dark_last = std::chrono::steady_clock::now() - std::chrono::seconds(120);
            const bool mostly_dark = dark * 5 >= kProbeW * kProbeH * 3 && total / (kProbeW * kProbeH * 3) > 8;
            dark_run = mostly_dark ? dark_run + 1 : 0;
            if (dark_run == 40 && dark_taken < 2 && std::chrono::steady_clock::now() - dark_last > std::chrono::seconds(60)) {
                dark_taken++;
                dark_last = std::chrono::steady_clock::now();
                NVN_LOG("gelap: %d%% layar hitam: frame direkam\\n", dark * 100 / (kProbeW * kProbeH));
                nvn::request_trace(true);
            }
        }
        // Layar memutih (Dorm Entrance): rekam satu frame saat putih, lalu satu lagi saat sudah normal.
        const float brightness = (now_mean[0] + now_mean[1] + now_mean[2]) / 3;
        static int normal_age = 1000, pair = 0;
        const bool washed = std::min({now_mean[0], now_mean[1], now_mean[2]}) > 220, normal = brightness > 30 && brightness < 160;
        // Harus putih 5 frame beruntun: rekaman baru jalan 1-2 frame kemudian, kedipan 1 frame sudah hilang saat direkam.
        static int washed_run = 0;
        washed_run = washed ? washed_run + 1 : 0;
        if (pair == 0 && seen > 1500 && washed_run == 5 && normal_age <= 10 && !NVN_FLAG("tanpa_deteksi_kedip")) {
            pair = 1;
            NVN_LOG("kedip: layar memutih (RGB %.0f %.0f %.0f): frame direkam\\n", now_mean[0], now_mean[1], now_mean[2]);
            nvn::request_trace(true);
        } else if (pair == 1 && normal && seen > taken_at + 6) {
            pair = 2;
            NVN_LOG("kedip: layar normal lagi (RGB %.0f %.0f %.0f): frame pembanding direkam\\n", now_mean[0], now_mean[1],
                    now_mean[2]);
            nvn::request_trace(true);
        }
        if (pair == 1 && washed && !taken_at) taken_at = seen;
        normal_age = normal ? 0 : normal_age + 1;
        static int reported = 0;
        if (washed && reported < 40) {
            reported++;
            NVN_LOG("kedip: frame %d putih (RGB %.0f %.0f %.0f)\\n", seen, now_mean[0], now_mean[1], now_mean[2]);
        }
    }
    if (NVN_FLAG("captura_barras")) {
        int rows[2]""")
# Sampel diambil setiap frame, dan diperiksa urut dari yang paling lama.
sub(win, "    if (t && (NVN_FLAG(\"captura_destello\") || NVN_FLAG(\"captura_barras\"))) record_probe(probe, slot.cmd, *t, w.crop);\n",
    "    if (t) record_probe(probe, slot.cmd, *t, w.crop);\n")
sub(win, """    for (int k = 0; k < kPresentSlots; k++)
        if (&g_probes[k] == &probe || vkGetFenceStatus(c->device, g_presenter.slots[k].done) == VK_SUCCESS)
            check_probe(g_probes[k]);
""", """    for (int n = 0, first = static_cast<int>(&slot - g_presenter.slots); n < kPresentSlots; n++) {
        const int k = (first + n) % kPresentSlots;
        if (&g_probes[k] != &probe && vkGetFenceStatus(c->device, g_presenter.slots[k].done) != VK_SUCCESS) break;
        check_probe(g_probes[k]);
    }
""")
# Sekalian vertex & lainnya: di
# adegan 3D (> 400 draw) satu frame direkam lengkap tiap 30 detik, maks. 2.
exe = "runtime/src/nnsdk/nvn/executor.cpp"
sub(exe, "    if (const int asked = g_trace_request.exchange(0, std::memory_order_relaxed)) {", """    {
        static uint64_t draws_before = 0;
        static int periodic = 0;
        static auto last_periodic = std::chrono::steady_clock::now();
        static int heavy = 0;  // frame 3D beruntun (layar judul cuma sekitar 400 draw)
        const uint64_t in_frame = draws_ - draws_before;
        draws_before = draws_;
        const auto now_periodic = std::chrono::steady_clock::now();
        if ((heavy = in_frame > 500 ? heavy + 1 : 0) > 200 && periodic < 2 && now_periodic - last_periodic >= std::chrono::seconds(30)) {
            last_periodic = now_periodic;
            periodic++;
            full_trace_ = true;  // semua render target: cari pass pertama yang gambarnya rusak
            trace_frame_ = frame_ + 1;
            traced_draws_ = 0;
            memset(trace_counts_, 0, sizeof trace_counts_);
            NVN_LOG("traza del frame %llu (berkala, %llu draw)\\n", static_cast<unsigned long long>(trace_frame_),
                    static_cast<unsigned long long>(in_frame));
        }
    }
    if (const int asked = g_trace_request.exchange(0, std::memory_order_relaxed)) {""")
# Kode shader Switch 2 yang belum ada di memori saat nvnProgramSetShaders (draw-nya tidak pernah digambar):
# (1) cek lagi di awal panggilan berikutnya, sebelum staging-nya ditimpa; (2) jangan menyerah setelah 600 kali pakai
# (menerjemahkan data acak pasti gagal permanen): cari di sekitarnya, lalu terus cek sesekali.
prog = "runtime/src/nnsdk/nvn/program.cpp"
sub(prog, "    p->stages.clear();\n    p->stages.resize(count);\n",
    "    {\n"
    "        std::lock_guard lock(g_nvn2_pending_mutex);\n"
    "        if (!g_nvn2_pending.empty()) retry_pending_nvn2_code(0, 0, \"di awal nvnProgramSetShaders berikutnya\");\n"
    "    }\n"
    "    p->stages.clear();\n    p->stages.resize(count);\n")
sub(prog, "        nvnshader::is_nvn2_control(stage.control) && stage.nvn2_code_waits < kNvn2CodeUses &&\n",
    "        nvnshader::is_nvn2_control(stage.control) &&\n")
sub(prog, "        std::lock_guard lock(g_nvn2_pending_mutex);\n        if (!stage.code_size) {\n            const uint32_t length = nvn2_code_length(stage);\n",
    "        std::lock_guard lock(g_nvn2_pending_mutex);\n        if (!stage.code_size) {\n"
    "            if (stage.nvn2_code_waits >= kNvn2CodeUses) {  // sudah lama: cek 1 dari 64 pemakaian\n"
    "                if (++stage.nvn2_code_waits == 0) stage.nvn2_code_waits = kNvn2CodeUses;\n"
    "                if (stage.nvn2_code_waits & 63) return false;\n"
    "            }\n"
    "            const uint32_t length = nvn2_code_length(stage);\n")
sub(prog, """                if (++stage.nvn2_code_waits == kNvn2CodeUses)
                    NVN_LOG("NVN2: el código de una etapa no apareció en %d usos: se traduce lo que hay\\n", kNvn2CodeUses);
                return false;
            }
            const std::vector<uint8_t>* copy = keep_nvn2_bytes(std::move(code));  // there now: ours from here on
""", """                if (stage.nvn2_code_waits >= kNvn2CodeUses || ++stage.nvn2_code_waits < kNvn2CodeUses) return false;
                int64_t found_at = 0;
                const std::vector<uint8_t>* near = length ? find_nvn2_code_nearby(stage.code, length, stage.control, &found_at) : nullptr;
                NVN_LOG("NVN2: kode stage (%u byte) belum ada di %#llx setelah %d pemakaian; di sekitarnya: %s (%+lld)\\\\n",
                        length, static_cast<unsigned long long>(stage.code), kNvn2CodeUses, near ? "ketemu" : "tidak ada",
                        static_cast<long long>(found_at));
                if (!near) return false;
                code.assign(near->begin(), near->end());
            }
            const std::vector<uint8_t>* copy = keep_nvn2_bytes(std::move(code));  // there now: ours from here on
""")
# Shader pack: kode yang tidak cocok dengan control section-nya (alamat berisi data lain) jangan direkam, dan yang
# sudah terlanjur ada di p3r_shaders.pack dilewati saat warm-up.
sub(prog, "    const auto* control = static_cast<const uint8_t*>(stage.control);\n    uint32_t begin = 0, end = 0;\n    memcpy(&begin, control + 0x700, 4);\n",
    "    const auto* control = static_cast<const uint8_t*>(stage.control);\n"
    "    if (nvnshader::is_nvn2_control(control)) {\n"
    "        uint32_t length = 0;\n"
    "        memcpy(&length, control + 0x38, 4);\n"
    "        if (length > 0x110000 || length > bound) return;\n"
    "        std::vector<uint8_t> check(length);\n"
    "        if (safe_copy(check.data(), reinterpret_cast<const void*>(stage.code), length) != length ||\n"
    "            !nvnshader::nvn2_code_matches(check.data(), check.size(), control))\n"
    "            return;\n"
    "    }\n"
    "    uint32_t begin = 0, end = 0;\n    memcpy(&begin, control + 0x700, 4);\n")
sub(prog, "            nvn::ProgramStage stage;\n            stage.code = reinterpret_cast<uint64_t>(code.data());\n",
    "            if (nvnshader::is_nvn2_control(control.data()) &&\n"
    "                !nvnshader::nvn2_code_matches(code.data(), s.size, control.data())) {  // entri rusak dari versi lama\n"
    "                nvn::hud::warmup_progress(static_cast<int>(finished.fetch_add(1) + 1), static_cast<int>(todo.size()));\n"
    "                continue;\n"
    "            }\n"
    "            nvn::ProgramStage stage;\n            stage.code = reinterpret_cast<uint64_t>(code.data());\n")
# Kedip putih: simpan tabel warna (LUT 32x32x32) 32 frame terakhir; saat layar memutih, tulis ke <data>/kedip_lut.
exe = "runtime/src/nnsdk/nvn/executor.cpp"
sub(exe, "void Executor::copy_layers(Texture& array, Texture& volume, bool to_volume, uint32_t first, uint32_t count) {\n",
    "constexpr uint32_t kLutBytes = 32 * 32 * 32 * 4, kLutSlots = 32;\n"
    "static std::vector<uint8_t> g_lut_ring(kLutBytes * kLutSlots);\n"
    "static uint64_t g_lut_frame[kLutSlots];\n"
    "\n"
    "void Executor::copy_layers(Texture& array, Texture& volume, bool to_volume, uint32_t first, uint32_t count) {\n")
sub(exe, "    b.srcAccessMask = VK_ACCESS_TRANSFER_WRITE_BIT;\n    b.dstAccessMask = VK_ACCESS_MEMORY_READ_BIT | VK_ACCESS_MEMORY_WRITE_BIT;\n    note_gpu_work();\n    vkCmdPipelineBarrier(cmd_, VK_PIPELINE_STAGE_TRANSFER_BIT, VK_PIPELINE_STAGE_ALL_COMMANDS_BIT, 0, 1, &b, 0, nullptr, 0, nullptr);\n}\n\nExecutor::AttachmentShadow*",
    "    b.srcAccessMask = VK_ACCESS_TRANSFER_WRITE_BIT;\n    b.dstAccessMask = VK_ACCESS_MEMORY_READ_BIT | VK_ACCESS_MEMORY_WRITE_BIT;\n    note_gpu_work();\n    vkCmdPipelineBarrier(cmd_, VK_PIPELINE_STAGE_TRANSFER_BIT, VK_PIPELINE_STAGE_ALL_COMMANDS_BIT, 0, 1, &b, 0, nullptr, 0, nullptr);\n"
    "    if (to_volume && volume.vk_format == VK_FORMAT_A2B10G10R10_UNORM_PACK32 && extent.width == 32 && extent.height == 32 &&\n"
    "        total == 32) {\n"
    "        Staging::Alloc a = staging_->alloc(kLutBytes + 8, 16);\n"
    "        if (a.data) {\n"
    "            VkBufferImageCopy r{};\n"
    "            r.bufferOffset = a.offset;\n"
    "            r.imageSubresource = {VK_IMAGE_ASPECT_COLOR_BIT, 0, 0, 1};\n"
    "            r.imageExtent = {32, 32, 32};\n"
    "            note_gpu_work();\n"
    "            vkCmdCopyImageToBuffer(cmd_, volume.image, VK_IMAGE_LAYOUT_GENERAL, a.buffer, 1, &r);\n"
    "            const uint64_t stamp = frame_;\n"
    "            memcpy(a.data + kLutBytes, &stamp, 8);\n"
    "            const uint32_t slot = stamp % kLutSlots;\n"
    "            inflight_[cur_].texel_readbacks.push_back({g_lut_ring.data() + slot * kLutBytes, a.data, kLutBytes});\n"
    "            inflight_[cur_].texel_readbacks.push_back({reinterpret_cast<uint8_t*>(&g_lut_frame[slot]), a.data + kLutBytes, 8});\n"
    "        }\n"
    "    }\n"
    "}\n\nExecutor::AttachmentShadow*")
sub(exe, "void request_trace(bool full) {",
    "void dump_lut_ring(int event) {\n"
    "    const char* data = getenv(\"NIER_DATA\");\n"
    "    const std::string dir = std::string(data ? data : \".\") + \"/kedip_lut\";\n"
    "    mkdir(dir.c_str(), 0777);\n"
    "    int written = 0;\n"
    "    for (uint32_t i = 0; i < kLutSlots; i++) {\n"
    "        if (!g_lut_frame[i]) continue;\n"
    "        char name[64];\n"
    "        snprintf(name, sizeof name, \"/k%d_f%llu.lut\", event, static_cast<unsigned long long>(g_lut_frame[i]));\n"
    "        if (FILE* f = fopen((dir + name).c_str(), \"wb\")) {\n"
    "            written += fwrite(g_lut_ring.data() + i * kLutBytes, kLutBytes, 1, f) == 1;\n"
    "            fclose(f);\n"
    "        }\n"
    "    }\n"
    "    NVN_LOG(\"kedip: kejadian %d, %d tabel warna disimpan di kedip_lut\\n\", event, written);\n"
    "}\n"
    "\n"
    "void request_trace(bool full) {")
sub("runtime/src/nnsdk/nvn/commands.h", "void request_trace(bool full);", "void request_trace(bool full);\nvoid dump_lut_ring(int event);")
win = "runtime/src/nnsdk/nvn/window.cpp"
sub(win, "        static int washed_run = 0;\n",
    "        static int lut_wait = 0, lut_events = 0, lut_last = 0;\n"
    "        if (lut_wait && !--lut_wait) nvn::dump_lut_ring(++lut_events);\n"
    "        if (washed && !lut_wait && lut_events < 4 && seen > 900 && normal_age <= 3 && seen - lut_last > 100)\n"
    "            lut_wait = 4, lut_last = seen;\n"
    "        static int washed_run = 0;\n")
# Diagnosa salah ambil shader: cek nvn2_code_matches cuma melihat jenis stage + posisi akhir, jadi shader lain yang
# sama panjang bisa lolos. Kode yang sama di bawah control yang beda (word 0x10 dan 0x28) dicatat; perilaku tidak diubah.
sub(prog, "// Pending stages whose memory may hold their code now: copied if it fits. With the mutex held.\n",
    "static void cek_pasangan_kode(const nvn::ProgramStage& stage, const void* program, size_t k, const char* via) {\n"
    "    if (!stage.code_size || !stage.control || !nvnshader::is_nvn2_control(stage.control)) return;\n"
    "    const uint8_t* c = static_cast<const uint8_t*>(stage.control);\n"
    "    std::array<uint64_t, 2> kunci{};\n"
    "    memcpy(&kunci[0], c + 0x10, 8);\n"
    "    memcpy(&kunci[1], c + 0x28, 8);\n"
    "    static std::mutex m;\n"
    "    static std::unordered_map<uint64_t, std::array<uint64_t, 2>> pemilik;  // salinan kode -> control pertamanya\n"
    "    static int cocok = 0, salah = 0;\n"
    "    std::lock_guard lock(m);\n"
    "    const auto [it, baru] = pemilik.emplace(stage.code, kunci);\n"
    "    if (baru) {\n"
    "        if (++cocok % 200 == 0) NVN_LOG(\"NVN2 pasangan: %d kode unik, %d kali salah pasangan\\n\", cocok, salah);\n"
    "    } else if (it->second != kunci && ++salah <= 60) {\n"
    "        NVN_LOG(\"NVN2 SALAH PASANGAN (%s): program %p stage %zu jenis %u, %zu byte: kode milik control %016llx/%016llx \"\n"
    "                \"dipakai control %016llx/%016llx\\n\", via, program, k, c[0x56], static_cast<size_t>(stage.code_size),\n"
    "                static_cast<unsigned long long>(it->second[0]), static_cast<unsigned long long>(it->second[1]),\n"
    "                static_cast<unsigned long long>(kunci[0]), static_cast<unsigned long long>(kunci[1]));\n"
    "    }\n"
    "}\n\n"
    "// Pending stages whose memory may hold their code now: copied if it fits. With the mutex held.\n")
sub(prog, "        stage.code_size = copy->size();\n        static std::atomic<int> logged{0};\n",
    "        stage.code_size = copy->size();\n"
    "        cek_pasangan_kode(stage, it->program, it->index, when);\n"
    "        static std::atomic<int> logged{0};\n")
sub(prog, "        if (!keep_nvn2_code(p->stages[k], count, stages, k, caller)) pending.push_back(k);  // NVN2: the code is only there now\n",
    "        if (!keep_nvn2_code(p->stages[k], count, stages, k, caller)) pending.push_back(k);  // NVN2: the code is only there now\n"
    "        else cek_pasangan_kode(p->stages[k], program, k, \"langsung\");\n")
# Verifikasi pasti: kode hanya diterima kalau (control, kode) memang ada di file game (tools/p3r_verifikasi.h). Cek
# bentuk bawaan meloloskan 322 dari 1151 shader yang salah di HP ini.
hdr = "runtime/recompiler/nvn_shader.h"
for nama in ("p3r_verifikasi.h", "p3r_kunci_shader.h"):
    (root / "runtime/recompiler" / nama).write_text(pathlib.Path(__file__).with_name(nama).read_text(encoding="utf-8"),
                                                    encoding="utf-8")
sub(hdr, "inline bool nvn2_code_matches(const uint8_t* code, size_t size, const uint8_t* control) {",
    "inline bool nvn2_code_shape(const uint8_t* code, size_t size, const uint8_t* control) {")
sub(hdr, "// NVN2 compute: address and size of uniform buffer i",
    "inline bool nvn2_code_matches(const uint8_t* code, size_t size, const uint8_t* control) {\n"
    "    return nvn2_code_shape(code, size, control) && p3rv::asli(code, size, control);\n"
    "}\n"
    "// NVN2 compute: address and size of uniform buffer i")
s_hdr = (root / hdr).read_text(encoding="utf-8")
(root / hdr).write_text(s_hdr.replace("namespace nvnshader", '#include "p3r_verifikasi.h"\n\nnamespace nvnshader', 1),
                        encoding="utf-8")
# Kode yang sudah terbukti asli boleh dipakai program lain juga: jangan ditolak cuma karena sudah pernah disimpan.
sub(prog, " ||\n            nvn2_kept_bytes(std::vector<uint8_t>(code), false)) {  // fits, but another stage's (or not there yet)\n",
    ") {\n")
sub(prog, " &&\n                    !nvn2_kept_bytes(std::vector<uint8_t>(code), false)) {\n", ") {\n")
sub(prog, "        if (nvn2_kept_bytes(std::vector<uint8_t>(code), false)) continue;  // another stage's\n", "")
sub(prog, "    p->generation = ++serial;\n",
    "    p->generation = ++serial;\n"
    "    if (p->generation % 500 == 0)\n"
    "        NVN_LOG(\"verifikasi shader: %u cek cocok, %u cek ditolak\\n\", p3rv::cocok.load(), p3rv::ditolak.load());\n")
print("klark_patch ok")
