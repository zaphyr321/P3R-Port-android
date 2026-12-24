// SPDX-License-Identifier: GPL-3.0-or-later
#include "nnsdk/nvn/spv_pack.h"

#include <dirent.h>
#include <dlfcn.h>
#include <sys/stat.h>
#include <zlib.h>
#include <algorithm>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <map>
#include <mutex>
#include <string>
#include <unistd.h>
#include <unordered_map>
#include <vector>

#include "nnsdk/nvn/nvn.h"
#include "nnsdk/nvn/nvn2_bindless.h"
#include "nvn_shader.h"

namespace nvn::spvpack {
namespace {

struct Entry {
    int zip = -1;  // -1: fichero suelto en dir
    uint32_t method = 0, csize = 0, usize = 0, offset = 0;  // offset: cabecera local
    std::string path;                                       // ficheros sueltos
};
struct Zip {
    FILE* f = nullptr;
    std::string name;
};

std::mutex g_mutex;
std::vector<Zip> g_zips;
std::unordered_map<uint64_t, Entry> g_spv, g_json;
bool g_inited = false;
size_t g_count = 0;

uint32_t rd32(const uint8_t* p) { return p[0] | p[1] << 8 | p[2] << 16 | static_cast<uint32_t>(p[3]) << 24; }
uint32_t rd16(const uint8_t* p) { return p[0] | p[1] << 8; }

bool parse_name(const std::string& n, uint64_t* hash, bool* is_spv) {
    // sh_<16 hex>.spv|.json (con o sin sh_, con o sin carpeta)
    size_t slash = n.find_last_of('/');
    std::string b = slash == std::string::npos ? n : n.substr(slash + 1);
    if (b.rfind("sh_", 0) == 0) b = b.substr(3);
    size_t dot = b.find('.');
    if (dot != 16) return false;
    const std::string ext = b.substr(dot);
    if (ext != ".spv" && ext != ".json") return false;
    char* end = nullptr;
    *hash = strtoull(b.substr(0, 16).c_str(), &end, 16);
    if (!end || *end) return false;
    *is_spv = ext == ".spv";
    return true;
}

void add_zip(const std::string& path) {
    FILE* f = fopen(path.c_str(), "rb");
    if (!f) return;
    fseek(f, 0, SEEK_END);
    const long size = ftell(f);
    if (size < 22) { fclose(f); return; }
    const long tail = std::min<long>(size, 65557);
    std::vector<uint8_t> buf(static_cast<size_t>(tail));
    fseek(f, size - tail, SEEK_SET);
    if (fread(buf.data(), 1, buf.size(), f) != buf.size()) { fclose(f); return; }
    long eocd = -1;
    for (long k = tail - 22; k >= 0; k--)
        if (rd32(&buf[k]) == 0x06054b50u) { eocd = k; break; }
    if (eocd < 0) { fclose(f); NVN_LOG("spv: %s no es un zip\n", path.c_str()); return; }
    const uint32_t entries = rd16(&buf[eocd + 10]), cd_size = rd32(&buf[eocd + 12]), cd_off = rd32(&buf[eocd + 16]);
    std::vector<uint8_t> cd(cd_size);
    fseek(f, cd_off, SEEK_SET);
    if (fread(cd.data(), 1, cd.size(), f) != cd.size()) { fclose(f); return; }
    const int zi = static_cast<int>(g_zips.size());
    g_zips.push_back({f, path});
    size_t p = 0, n = 0;
    for (uint32_t k = 0; k < entries && p + 46 <= cd.size(); k++) {
        if (rd32(&cd[p]) != 0x02014b50u) break;
        Entry e;
        e.zip = zi;
        e.method = rd16(&cd[p + 10]);
        e.csize = rd32(&cd[p + 20]);
        e.usize = rd32(&cd[p + 24]);
        const uint32_t nlen = rd16(&cd[p + 28]), xlen = rd16(&cd[p + 30]), clen = rd16(&cd[p + 32]);
        e.offset = rd32(&cd[p + 42]);
        if (p + 46 + nlen > cd.size()) break;
        const std::string name(reinterpret_cast<const char*>(&cd[p + 46]), nlen);
        uint64_t h;
        bool spv;
        if (parse_name(name, &h, &spv)) {
            (spv ? g_spv : g_json)[h] = e;
            n++;
        }
        p += 46 + nlen + xlen + clen;
    }
    NVN_LOG("spv: %s: %zu ficheros\n", path.c_str(), n);
}

bool read_entry(const Entry& e, std::vector<uint8_t>& out) {
    if (e.zip < 0) {
        FILE* f = fopen(e.path.c_str(), "rb");
        if (!f) return false;
        fseek(f, 0, SEEK_END);
        out.resize(static_cast<size_t>(ftell(f)));
        fseek(f, 0, SEEK_SET);
        const bool ok = fread(out.data(), 1, out.size(), f) == out.size();
        fclose(f);
        return ok;
    }
    std::vector<uint8_t> comp(e.csize);
    {
        std::lock_guard lock(g_mutex);
        FILE* f = g_zips[e.zip].f;
        uint8_t lh[30];
        if (fseek(f, e.offset, SEEK_SET) || fread(lh, 1, 30, f) != 30 || rd32(lh) != 0x04034b50u) return false;
        if (fseek(f, e.offset + 30 + rd16(lh + 26) + rd16(lh + 28), SEEK_SET)) return false;
        if (fread(comp.data(), 1, comp.size(), f) != comp.size()) return false;
    }
    out.resize(e.usize);
    if (e.method == 0) {
        if (e.csize != e.usize) return false;
        out = std::move(comp);
        return true;
    }
    if (e.method != 8) return false;
    z_stream zs{};
    if (inflateInit2(&zs, -15) != Z_OK) return false;
    zs.next_in = comp.data();
    zs.avail_in = static_cast<uInt>(comp.size());
    zs.next_out = out.data();
    zs.avail_out = static_cast<uInt>(out.size());
    const int r = inflate(&zs, Z_FINISH);
    inflateEnd(&zs);
    return r == Z_STREAM_END && zs.total_out == out.size();
}

// --- JSON mínimo (lo que escribe p3r_batch.py: objetos, listas, números, cadenas, true/false/null)
struct Val {
    enum T { Null, Bool, Num, Str, Arr, Obj } t = Null;
    double n = 0;
    std::string s;
    std::vector<Val> a;
    std::vector<std::pair<std::string, Val>> o;
    const Val* get(const char* k) const {
        for (const auto& kv : o)
            if (kv.first == k) return &kv.second;
        return nullptr;
    }
    double num(const char* k, double d = 0) const {
        const Val* v = get(k);
        return v && (v->t == Num || v->t == Bool) ? v->n : d;
    }
};

struct Parser {
    const char* p;
    const char* e;
    void ws() { while (p < e && (*p == ' ' || *p == '\n' || *p == '\r' || *p == '\t')) p++; }
    bool str(std::string& out) {
        if (p >= e || *p != '"') return false;
        p++;
        while (p < e && *p != '"') {
            if (*p == '\\' && p + 1 < e) p++;
            out.push_back(*p++);
        }
        if (p >= e) return false;
        p++;
        return true;
    }
    bool val(Val& v, int depth = 0) {
        if (depth > 32) return false;
        ws();
        if (p >= e) return false;
        if (*p == '{') {
            v.t = Val::Obj;
            p++;
            ws();
            if (p < e && *p == '}') { p++; return true; }
            for (;;) {
                ws();
                std::string k;
                if (!str(k)) return false;
                ws();
                if (p >= e || *p++ != ':') return false;
                v.o.emplace_back(k, Val{});
                if (!val(v.o.back().second, depth + 1)) return false;
                ws();
                if (p < e && *p == ',') { p++; continue; }
                if (p < e && *p == '}') { p++; return true; }
                return false;
            }
        }
        if (*p == '[') {
            v.t = Val::Arr;
            p++;
            ws();
            if (p < e && *p == ']') { p++; return true; }
            for (;;) {
                v.a.emplace_back();
                if (!val(v.a.back(), depth + 1)) return false;
                ws();
                if (p < e && *p == ',') { p++; continue; }
                if (p < e && *p == ']') { p++; return true; }
                return false;
            }
        }
        if (*p == '"') { v.t = Val::Str; return str(v.s); }
        if (!strncmp(p, "true", 4)) { v.t = Val::Bool; v.n = 1; p += 4; return true; }
        if (!strncmp(p, "false", 5)) { v.t = Val::Bool; v.n = 0; p += 5; return true; }
        if (!strncmp(p, "null", 4)) { p += 4; return true; }
        char* end = nullptr;
        v.n = strtod(p, &end);
        if (end == p) return false;
        v.t = Val::Num;
        p = end;
        return true;
    }
};

}  // namespace

uint64_t hash_code(const void* code, size_t size) {
    const auto* p = static_cast<const uint8_t*>(code);
    uint64_t h = 0xcbf29ce484222325ULL;
    for (size_t k = 0; k < size; k++) h = (h ^ p[k]) * 0x100000001b3ULL;
    return h;
}

size_t init() {
    std::lock_guard lock(g_mutex);
    if (g_inited) return g_count;
    g_inited = true;
    const char* data = getenv("NIER_DATA");
    if (!data) return 0;
    std::vector<std::string> zips;
    if (DIR* d = opendir(data)) {
        while (dirent* de = readdir(d)) {
            const std::string n = de->d_name;
            if (n.size() > 4 && n.compare(n.size() - 4, 4, ".zip") == 0 && (n.rfind("p3r_spirv", 0) == 0 || n.rfind("p3r_spv", 0) == 0))
                zips.push_back(std::string(data) + "/" + n);
        }
        closedir(d);
    }
    std::sort(zips.begin(), zips.end());  // orden estable: p3r_spirv_z... pisa a los anteriores
    for (const std::string& z : zips) {
        // add_zip no toma el mutex
        add_zip(z);
    }
    const std::string dir = std::string(data) + "/spirv";
    if (DIR* d = opendir(dir.c_str())) {
        while (dirent* de = readdir(d)) {
            uint64_t h;
            bool spv;
            if (!parse_name(de->d_name, &h, &spv)) continue;
            Entry e;
            e.path = dir + "/" + de->d_name;
            (spv ? g_spv : g_json)[h] = e;
        }
        closedir(d);
    }
    g_count = g_spv.size();
    NVN_LOG("spv: %zu shaders SPIR-V de P3R (%zu zips, <datos>/spirv)\n", g_count, g_zips.size());
    return g_count;
}


// Prueba de pintura (<datos>/pintar_dibujos): los pixel shaders de P3R escriben blanco opaco en la salida 0.
// Si con esto la pantalla sigue en negro, el fallo está en la rasterización/estado y no en el contenido de los shaders.
static bool paint_enabled() {
    static int on = -1;
    if (on < 0) {
        const char* d = getenv("NIER_DATA");
        std::string p = std::string(d ? d : "") + "/pintar_dibujos";
        on = (d && access(p.c_str(), F_OK) == 0) ? 1 : 0;
    }
    return on == 1;
}

static void paint_ps(std::vector<uint32_t>& w, uint64_t hash) {
    if (w.size() < 6) return;
    uint32_t v_out = 0, v_ptr = 0, first_fn = 0;
    std::vector<uint32_t> loc0;
    std::unordered_map<uint32_t, uint32_t> ptr_pointee, vec_comp, vec_n;
    for (size_t i = 5; i < w.size();) {
        uint32_t op = w[i] & 0xFFFF, len = w[i] >> 16;
        if (!len || i + len > w.size()) return;
        if (op == 71 && len >= 4 && w[i + 2] == 30 && w[i + 3] == 0) loc0.push_back(w[i + 1]);
        if (op == 32 && len >= 4 && w[i + 2] == 3) ptr_pointee[w[i + 1]] = w[i + 3];
        if (op == 23 && len >= 4) { vec_comp[w[i + 1]] = w[i + 2]; vec_n[w[i + 1]] = w[i + 3]; }
        if (op == 59 && len >= 4 && w[i + 3] == 3)
            for (uint32_t id : loc0) if (id == w[i + 2] && !v_out) { v_out = w[i + 2]; v_ptr = w[i + 1]; }
        if (op == 54 && !first_fn) { first_fn = static_cast<uint32_t>(i); break; }
        i += len;
    }
    if (!v_out || !first_fn || !ptr_pointee.count(v_ptr)) return;
    const uint32_t t4 = ptr_pointee[v_ptr];
    if (!vec_n.count(t4) || vec_n[t4] != 4) return;
    const uint32_t tf = vec_comp[t4], c1 = w[3], c0 = w[3] + 1, cc = w[3] + 2;
    float one = 1.f;
    uint32_t onew;
    memcpy(&onew, &one, 4);
    const uint32_t ins[] = {(4u << 16) | 43u, tf, c1, onew, (4u << 16) | 43u, tf, c0, 0u,
                            (7u << 16) | 44u, t4, cc, c1, c0, c1, c1};
    w.insert(w.begin() + first_fn, std::begin(ins), std::end(ins));
    w[3] += 3;
    int n = 0;
    std::vector<uint32_t> chains;
    for (size_t i = first_fn + 15; i < w.size();) {
        uint32_t op = w[i] & 0xFFFF, len = w[i] >> 16;
        if (!len) break;
        if (op == 65 && len >= 5 && w[i + 3] == v_out) chains.push_back(w[i + 2]);
        if (op == 62 && len >= 3) {
            if (w[i + 1] == v_out) { w[i + 2] = cc; n++; }
            else for (uint32_t c : chains) if (c == w[i + 1]) { w[i + 2] = c1; n++; break; }  // escritura por componente: 1.0
        }
        i += len;
    }
    fprintf(stdout, "[nvn] pintar_dibujos: pixel shader %016llx -> blanco (%d escrituras)\n", (unsigned long long)hash, n);
    fflush(stdout);
}

// Los bindings del traductor (Support 0, cb 1..) son por etapa; el ejecutor junta todas las etapas en UN set 0, así que VS y PS
// chocaban (mismo binding en un VkDescriptorSetLayout: UB). Se desplazan por etapa (16 por índice de etapa) en el SPIR-V
// (OpDecorate Binding de las variables del set 0) y en los recursos; los offsets dinámicos salen en orden de binding.
static void bump_set0_bindings(std::vector<uint32_t>& w, uint32_t add) {
    if (!add || w.size() < 6) return;
    std::unordered_map<uint32_t, uint32_t> set_of;
    for (size_t i = 5; i < w.size();) {
        const uint32_t op = w[i] & 0xFFFF, len = w[i] >> 16;
        if (!len || i + len > w.size()) return;
        if (op == 71 && len >= 4 && w[i + 2] == 34) set_of[w[i + 1]] = w[i + 3];  // DescriptorSet
        i += len;
    }
    for (size_t i = 5; i < w.size();) {
        const uint32_t op = w[i] & 0xFFFF, len = w[i] >> 16;
        if (!len || i + len > w.size()) return;
        if (op == 71 && len >= 4 && w[i + 2] == 33) {  // Binding
            auto it = set_of.find(w[i + 1]);
            if (it != set_of.end() && it->second == 0) w[i + 3] += add;
        }
        i += len;
    }
}

// El compilador de Mali (driver del sistema) cae con SIGSEGV en los vertex shaders que escriben gl_ClipDistance (los de la
// escena 3D y los de profundidad). Se quitan esas escrituras y la capacidad: queda como los demás shaders.
static bool strip_clip_distance(std::vector<uint32_t>& w) {
    std::unordered_map<uint32_t, uint32_t> member, constant;  // tipo de bloque -> miembro ClipDistance; id -> valor
    std::unordered_map<uint32_t, uint32_t> pointee, var_type;
    for (size_t i = 5; i < w.size();) {
        const uint32_t op = w[i] & 0xFFFF, len = w[i] >> 16;
        if (!len || i + len > w.size()) return false;
        if (op == 72 && len >= 5 && w[i + 3] == 11 && w[i + 4] == 3) member[w[i + 1]] = w[i + 2];  // BuiltIn ClipDistance
        if (op == 43 && len >= 4) constant[w[i + 2]] = w[i + 3];
        if (op == 32 && len >= 4) pointee[w[i + 1]] = w[i + 3];  // OpTypePointer
        if (op == 59 && len >= 4) var_type[w[i + 2]] = w[i + 1];  // OpVariable
        i += len;
    }
    if (member.empty()) return false;
    std::unordered_map<uint32_t, bool> chains;
    std::vector<uint32_t> out(w.begin(), w.begin() + 5);
    bool stored = false;
    for (size_t i = 5; i < w.size();) {
        const uint32_t op = w[i] & 0xFFFF, len = w[i] >> 16;
        bool drop = false;
        if ((op == 65 || op == 66) && len >= 5) {  // OpAccessChain
            auto v = var_type.find(w[i + 3]);
            if (v != var_type.end()) {
                auto m = member.find(pointee[v->second]);
                auto c = constant.find(w[i + 4]);
                if (m != member.end() && c != constant.end() && c->second == m->second) drop = chains[w[i + 2]] = true;
            }
        }
        if (op == 62 && len >= 3 && chains.count(w[i + 1])) drop = stored = true;  // OpStore
        if (!drop) out.insert(out.end(), w.begin() + i, w.begin() + i + len);
        i += len;
    }
    if (!stored) return false;
    for (size_t i = 5; i < out.size();) {
        const uint32_t op = out[i] & 0xFFFF, len = out[i] >> 16;
        if (op != 17) break;
        if (out[i + 1] == 32) out.erase(out.begin() + i, out.begin() + i + len);  // OpCapability ClipDistance
        else i += len;
    }
    w.swap(out);
    return true;
}

static bool fill_core(uint64_t hash, const std::vector<uint8_t>& spv, const std::vector<uint8_t>& js, nvnshader::Translated& t, std::string* error) {
    Val root;
    Parser ps{reinterpret_cast<const char*>(js.data()), reinterpret_cast<const char*>(js.data()) + js.size()};
    if (!ps.val(root) || root.t != Val::Obj) {
        if (error) *error = "JSON de reflexión mal formado";
        return false;
    }
    const Val* st = root.get("stage");
    const Val* refl = root.get("refl");
    if (!st || !refl) {
        if (error) *error = "JSON sin stage/refl";
        return false;
    }
    using nvnshader::Resource;
    t = nvnshader::Translated{};
    t.stage = st->s == "vs" ? nvnshader::Stage::Vertex : st->s == "gs" ? nvnshader::Stage::Geometry : st->s == "ps" ? nvnshader::Stage::Fragment : nvnshader::Stage::Compute;
    t.spirv.resize(spv.size() / 4);
    memcpy(t.spirv.data(), spv.data(), spv.size());
    if (t.stage == nvnshader::Stage::Fragment && paint_enabled()) paint_ps(t.spirv, hash);
    if (!nvn::nvn2::g_bda) {  // OpCapability PhysicalStorageBufferAddresses (5347) sin la función activa: rechazar
        for (size_t w = 5; w + 1 < t.spirv.size();) {
            uint32_t op = t.spirv[w] & 0xFFFF, len = t.spirv[w] >> 16;
            if (len == 0) break;
            if (op == 17 && t.spirv[w + 1] == 5347) { if (error) *error = "requiere bufferDeviceAddress"; return false; }
            if (op != 17 && op != 10 && op != 11) break;  // las capacidades van primero
            w += len;
        }
    }
    if (t.stage == nvnshader::Stage::Vertex && strip_clip_distance(t.spirv)) {
        static int quitados = 0;
        if (quitados++ < 20) NVN_LOG("spv: %016llx sin gl_ClipDistance (crash Mali)\n", static_cast<unsigned long long>(hash));
    }
    t.nvn2 = true;
    t.nvn2_bindless = refl->num("nvn2_bindless") != 0;
    if (const Val* cb = refl->get("cbufs"))
        for (const Val& c : cb->a) {
            Resource r{};
            r.kind = Resource::UniformBuffer;
            r.binding = static_cast<uint32_t>(c.num("binding"));
            r.cbuf_index = static_cast<uint32_t>(c.num("slot"));
            t.resources.push_back(r);
            if (r.cbuf_index < 18) {
                t.constant_buffer_mask |= 1u << r.cbuf_index;
                t.constant_buffer_used[r.cbuf_index] = 0x10000;  // uvec4 d[4096]
            }
        }
    if (const Val* sb = refl->get("sbufs"))
        for (const Val& c : sb->a) {
            Resource r{};
            r.kind = Resource::StorageBuffer;
            r.binding = static_cast<uint32_t>(c.num("binding"));
            r.cbuf_index = static_cast<uint32_t>(c.num("cb_slot"));
            r.cbuf_offset = static_cast<uint32_t>(c.num("cb_offset")) * 4;
            r.is_written = (static_cast<uint32_t>(c.num("flags")) & 1) != 0;
            t.resources.push_back(r);
        }
    // Texturas e imagenes enlazadas (handle en un uniform buffer del juego): sin recurso no habia descriptor.
    // "type" es el SamplerType del traductor: 1 1D, 3 2D, 4 3D, 5 cubo, 6 buffer | 0x100 array, 0x200 MS, 0x400 sombra.
    // Los dos shaders de exposicion se quedan como antes (sin recursos enlazados): con ellos el juego se quedaba parado.
    // Archivo "tanpa_tekstur" en la carpeta de datos = desactivar todo esto sin recompilar.
    static const bool sin_enlazadas = [] {
        const char* d = getenv("NIER_DATA");
        const std::string f = std::string(d && *d ? d : "/storage/emulated/0/P3R_Extracted") + "/tanpa_tekstur";
        const bool off = access(f.c_str(), F_OK) == 0;
        NVN_LOG("spv: tekstur terikat %s\n", off ? "MATI (tanpa_tekstur)" : "AKTIF (kecuali 2 shader exposure)");
        return off;
    }();
    const bool exposicion = hash == 0x111ecc79fb5f2642ull || hash == 0x45ebc44bd877c33cull;
    for (const char* list : {"textures", "images"})
        if (const Val* tl = sin_enlazadas || exposicion ? nullptr : refl->get(list))
            for (const Val& c : tl->a) {
                const bool image = list[0] == 'i';
                const uint32_t type = static_cast<uint32_t>(c.num("type")), base = type & 0xFF, arr = (type >> 8) & 1;
                Resource r{};
                r.kind = base == 6 ? (image ? Resource::ImageBuffer : Resource::TextureBuffer)
                                   : (image ? Resource::Image : Resource::Texture);
                r.binding = static_cast<uint32_t>(c.num("binding"));
                r.cbuf_index = static_cast<uint32_t>(c.num("cbuf_slot"));
                r.cbuf_offset = static_cast<uint32_t>(c.num("handle")) * 4;
                r.texture_type = base == 3 ? 2 + arr : base == 4 ? 4 : base == 5 ? 5 + arr : arr;
                r.is_depth = (type & 0x400) != 0;
                r.is_integer = image && static_cast<uint32_t>(c.num("flags")) == 0 && c.get("format") && c.get("format")->s == "R32Uint";
                r.is_written = image;
                t.resources.push_back(r);
            }
    if (const Val* io0 = root.get("io"); io0 && io0->num("support") != 0) {  // UBO "Support" del traductor (binding 0 del set 0)
        Resource r{};
        r.kind = Resource::UniformBuffer;
        r.binding = 0;
        r.cbuf_index = 17;  // sin banco de juego (los uniform buffers van de c3 a c16): se queda en el de reserva
        t.resources.push_back(r);
    }
    // Interfaz entre etapas (p3r_batch.py): locaciones de entrada/salida y bindings fijos del traductor.
    const Val* io = root.get("io");
    if (io) {
        auto mask = [](const Val* v) {
            uint64_t m = 0;
            if (v)
                for (const Val& x : v->a)
                    if (x.t == Val::Num && x.n >= 0 && x.n < 64) m |= 1ull << static_cast<int>(x.n);
            return m;
        };
        t.input_generics = mask(io->get("in"));
        t.output_generics = mask(io->get("out"));
        t.color_outputs = static_cast<uint32_t>(mask(io->get("color")));
        t.nvn2_support_ubo = io->num("support") != 0;
    }
    {   // El JSON puede no cuadrar con el SPIR-V (zips editados a mano): un atributo o binding que el shader usa y el
        // pipeline no declara tira el driver Mali. Las entradas del vertex se toman del SPIR-V y se avisa de la diferencia.
        const std::vector<uint32_t>& w = t.spirv;
        std::unordered_map<uint32_t, uint32_t> loc, bind, set, storage;
        for (size_t i = 5; i < w.size();) {
            const uint32_t op = w[i] & 0xFFFF, len = w[i] >> 16;
            if (!len || i + len > w.size()) break;
            if (op == 71 && len >= 4) {  // OpDecorate
                if (w[i + 2] == 30) loc[w[i + 1]] = w[i + 3];
                if (w[i + 2] == 33) bind[w[i + 1]] = w[i + 3];
                if (w[i + 2] == 34) set[w[i + 1]] = w[i + 3];
            }
            if (op == 59 && len >= 4) storage[w[i + 2]] = w[i + 3];  // OpVariable
            i += len;
        }
        static int avisos = 0;
        if (t.stage == nvnshader::Stage::Vertex) {
            uint64_t m = 0;
            for (const auto& [id, l] : loc)
                if (l < 64 && storage.count(id) && storage[id] == 1) m |= 1ull << l;  // Input
            if ((m | t.input_generics) != t.input_generics && avisos++ < 60)
                NVN_LOG("spv: %016llx JSON io.in 0x%llx pero el SPIR-V usa 0x%llx; se usan las del SPIR-V\n",
                        static_cast<unsigned long long>(hash), static_cast<unsigned long long>(t.input_generics),
                        static_cast<unsigned long long>(m));
            t.input_generics |= m;
        }
        if (!root.get("io")) {  // JSON sin "io" (traducciones antiguas): máscaras y UBO Support salen del SPIR-V
            uint64_t out = 0;
            for (const auto& [id, l] : loc)
                if (l < 64 && storage.count(id) && storage[id] == 3) out |= 1ull << l;  // Output
            if (t.stage == nvnshader::Stage::Fragment) t.color_outputs = static_cast<uint32_t>(out);
            else t.output_generics = out;
            for (const auto& [id, n] : bind)
                if (n == 0 && set.count(id) && set[id] == 0 && storage.count(id) && storage[id] == 2) {  // Uniform
                    Resource r{};
                    r.kind = Resource::UniformBuffer;
                    r.binding = 0;
                    r.cbuf_index = 17;
                    t.resources.push_back(r);
                    t.nvn2_support_ubo = true;
                    break;
                }
        }
        for (const auto& [id, n] : bind) {
            if (!set.count(id) || set[id] != 0) continue;
            bool found = false;
            for (const Resource& r : t.resources) found = found || (r.set == 0 && r.binding == n);
            if (!found && avisos++ < 60)
                NVN_LOG("spv: %016llx usa el binding %u (set 0) que su JSON no declara\n", static_cast<unsigned long long>(hash), n);
        }
    }
    {   // bindings únicos entre etapas (ver bump_set0_bindings)
        uint32_t idx = 0;
        switch (t.stage) {
            case nvnshader::Stage::Vertex: idx = 0; break;
            case nvnshader::Stage::TessControl: idx = 1; break;
            case nvnshader::Stage::TessEval: idx = 2; break;
            case nvnshader::Stage::Geometry: idx = 3; break;
            case nvnshader::Stage::Fragment: idx = 4; break;
            default: idx = 0; break;  // compute: solo, sin desplazar
        }
        if (idx) {
            bool ok = true;
            for (const Resource& r : t.resources) ok = ok && r.set == 0 && r.binding < 16;
            if (!ok) NVN_LOG("spv: shader %016llx: binding >= 16, puede chocar con otra etapa\n", static_cast<unsigned long long>(hash));
            bump_set0_bindings(t.spirv, idx * 16);
            for (Resource& r : t.resources)
                if (r.set == 0) r.binding += idx * 16;
        }
        std::stable_sort(t.resources.begin(), t.resources.end(), [](const Resource& a, const Resource& b) { return a.binding < b.binding; });
    }
    return true;
}

// ---------------------------------------------------------------------------------------------------------------------
// Shader 3 en 1 (en el dispositivo):
//   1) caché  <datos>/spirv.bin  (registros P3RB: hash, SPIR-V, JSON de reflexión)
//   2) compilar GLSL con shaderc (dlopen "libshaderc_shared.so") desde <datos>/glsl/sh_<huella>.{vert,frag,geom,comp}
//      (+ .json opcional); el resultado se añade a spirv.bin
//   3) passthrough mínimo (VS: posición fija; FS: vacío) para que la pipeline exista y el juego siga
// El código SASS de P3R no es GLSL: la capa 2 solo se activa si hay GLSL ya traducido (p3r_batch.py --glsl-only o a mano).
namespace {
struct BinRec { uint64_t off; uint32_t spv, js; };
std::unordered_map<uint64_t, BinRec> g_bin;
bool g_bin_loaded = false;
const char kBinMagic[4] = {'P', '3', 'R', 'B'};

std::string data_dir() {
    const char* d = getenv("NIER_DATA");
    return d && *d ? d : "/storage/emulated/0/P3R_Extracted";
}
std::string bin_path() { return data_dir() + "/spirv.bin"; }

void bin_load_locked() {
    if (g_bin_loaded) return;
    g_bin_loaded = true;
    FILE* f = fopen(bin_path().c_str(), "rb");
    if (!f) return;
    for (;;) {
        uint8_t h[20];
        const long pos = ftell(f);
        if (fread(h, 1, 20, f) != 20 || memcmp(h, kBinMagic, 4) != 0) break;
        uint64_t hash = 0;
        memcpy(&hash, h + 4, 8);
        uint32_t a = rd32(h + 12), b = rd32(h + 16);
        if (a > (64u << 20) || b > (1u << 20) || fseek(f, static_cast<long>(a) + static_cast<long>(b), SEEK_CUR) != 0) break;
        g_bin[hash] = BinRec{static_cast<uint64_t>(pos) + 20, a, b};
    }
    fclose(f);
    NVN_LOG("spv: spirv.bin: %zu shaders en caché\n", g_bin.size());
}

bool bin_get(uint64_t hash, std::vector<uint8_t>& spv, std::vector<uint8_t>& js) {
    BinRec r{};
    {
        std::lock_guard lock(g_mutex);
        bin_load_locked();
        auto it = g_bin.find(hash);
        if (it == g_bin.end()) return false;
        r = it->second;
    }
    FILE* f = fopen(bin_path().c_str(), "rb");
    if (!f) return false;
    spv.resize(r.spv);
    js.resize(r.js);
    const bool ok = fseek(f, static_cast<long>(r.off), SEEK_SET) == 0 && fread(spv.data(), 1, r.spv, f) == r.spv && fread(js.data(), 1, r.js, f) == r.js;
    fclose(f);
    return ok;
}

void bin_append(uint64_t hash, const void* spv, uint32_t spv_n, const std::string& js) {
    std::lock_guard lock(g_mutex);
    bin_load_locked();
    if (g_bin.count(hash)) return;
    FILE* f = fopen(bin_path().c_str(), "ab");
    if (!f) {
        NVN_LOG("spv: no se pudo abrir %s para añadir\n", bin_path().c_str());
        return;
    }
    fseek(f, 0, SEEK_END);
    const long pos = ftell(f);
    uint8_t h[20];
    memcpy(h, kBinMagic, 4);
    memcpy(h + 4, &hash, 8);
    const uint32_t jn = static_cast<uint32_t>(js.size());
    memcpy(h + 12, &spv_n, 4);
    memcpy(h + 16, &jn, 4);
    const bool ok = fwrite(h, 1, 20, f) == 20 && fwrite(spv, 1, spv_n, f) == spv_n && fwrite(js.data(), 1, jn, f) == jn;
    fclose(f);
    if (ok) g_bin[hash] = BinRec{static_cast<uint64_t>(pos) + 20, spv_n, jn};
}

// API C de shaderc (shaderc/shaderc.h)
struct Shaderc {
    void* lib = nullptr;
    void* (*compiler_init)() = nullptr;
    void* (*opts_init)() = nullptr;
    void (*opts_target_env)(void*, int, uint32_t) = nullptr;
    void* (*compile)(void*, const char*, size_t, int, const char*, const char*, const void*) = nullptr;
    int (*status)(const void*) = nullptr;
    size_t (*length)(const void*) = nullptr;
    const char* (*bytes)(const void*) = nullptr;
    const char* (*errmsg)(const void*) = nullptr;
    void (*release)(void*) = nullptr;
    void* compiler = nullptr;
    void* opts = nullptr;
};
Shaderc& shaderc() {
    static Shaderc sc;
    static bool tried = false;
    if (tried) return sc;
    tried = true;
    sc.lib = dlopen("libshaderc_shared.so", RTLD_NOW | RTLD_LOCAL);
    if (!sc.lib) {
        NVN_LOG("spv: libshaderc_shared.so no disponible (%s): sin compilación en el dispositivo\n", dlerror());
        return sc;
    }
#define SC(f, n) *reinterpret_cast<void**>(&sc.f) = dlsym(sc.lib, n)
    SC(compiler_init, "shaderc_compiler_initialize");
    SC(opts_init, "shaderc_compile_options_initialize");
    SC(opts_target_env, "shaderc_compile_options_set_target_env");
    SC(compile, "shaderc_compile_into_spv");
    SC(status, "shaderc_result_get_compilation_status");
    SC(length, "shaderc_result_get_length");
    SC(bytes, "shaderc_result_get_bytes");
    SC(errmsg, "shaderc_result_get_error_message");
    SC(release, "shaderc_result_release");
#undef SC
    if (!sc.compiler_init || !sc.opts_init || !sc.opts_target_env || !sc.compile || !sc.status || !sc.length || !sc.bytes || !sc.errmsg || !sc.release) {
        NVN_LOG("spv: libshaderc_shared.so sin la API C esperada\n");
        sc.lib = nullptr;
        return sc;
    }
    sc.compiler = sc.compiler_init();
    sc.opts = sc.opts_init();
    sc.opts_target_env(sc.opts, 0 /*vulkan*/, (1u << 22) | (2u << 12) /*1.2*/);
    NVN_LOG("spv: shaderc cargado (compilación GLSL en el dispositivo)\n");
    return sc;
}

bool read_file(const std::string& path, std::vector<uint8_t>& out) {
    FILE* f = fopen(path.c_str(), "rb");
    if (!f) return false;
    uint8_t buf[8192];
    size_t n;
    out.clear();
    while ((n = fread(buf, 1, sizeof buf, f)) > 0) out.insert(out.end(), buf, buf + n);
    fclose(f);
    return true;
}

// Capa 2. true si compiló (y lo guardó en spirv.bin).
bool compile_sidecar(uint64_t hash, std::vector<uint8_t>& spv, std::vector<uint8_t>& js, std::string* error) {
    struct K { const char* ext; int kind; const char* stage; };
    static const K kinds[] = {{"vert", 0, "vs"}, {"frag", 1, "ps"}, {"comp", 2, "cs"}, {"geom", 3, "gs"}};
    char hx[17];
    snprintf(hx, sizeof hx, "%016llx", static_cast<unsigned long long>(hash));
    for (const K& k : kinds) {
        const std::string base = data_dir() + "/glsl/sh_" + hx;
        std::vector<uint8_t> src;
        if (!read_file(base + "." + k.ext, src)) continue;
        Shaderc& sc = shaderc();
        if (!sc.lib) {
            if (error) *error = "hay GLSL pero falta libshaderc_shared.so";
            return false;
        }
        const std::string name = std::string("sh_") + hx + "." + k.ext;
        void* res = sc.compile(sc.compiler, reinterpret_cast<const char*>(src.data()), src.size(), k.kind, name.c_str(), "main", sc.opts);
        if (!res) {
            if (error) *error = "shaderc devolvió null";
            return false;
        }
        if (sc.status(res) != 0 || sc.length(res) < 24 || sc.length(res) % 4) {
            NVN_LOG("spv: GLSL %s no compila: %s\n", name.c_str(), sc.errmsg(res));
            if (error) *error = "el GLSL no compila";
            sc.release(res);
            return false;
        }
        spv.assign(reinterpret_cast<const uint8_t*>(sc.bytes(res)), reinterpret_cast<const uint8_t*>(sc.bytes(res)) + sc.length(res));
        sc.release(res);
        if (!read_file(base + ".json", js) || js.empty()) {  // sin reflexión: solo la etapa (sin recursos)
            const std::string j = std::string("{\"stage\":\"") + k.stage + "\",\"refl\":{},\"io\":{}}";
            js.assign(j.begin(), j.end());
        }
        bin_append(hash, spv.data(), static_cast<uint32_t>(spv.size()), std::string(js.begin(), js.end()));
        NVN_LOG("spv: %s compilado en el dispositivo (%zu bytes) y guardado en spirv.bin\n", name.c_str(), spv.size());
        return true;
    }
    return false;
}

const uint32_t kPassVs[] = {0x07230203,0x00010500,0x0008000b,0x00000015,0x00000000,0x00020011,0x00000001,0x0006000b,0x00000001,0x4c534c47,0x6474732e,0x3035342e,0x00000000,0x0003000e,0x00000000,0x00000001,0x0006000f,0x00000000,0x00000004,0x6e69616d,0x00000000,0x0000000d,0x00030003,0x00000002,0x000001c2,0x00040005,0x00000004,0x6e69616d,0x00000000,0x00060005,0x0000000b,0x505f6c67,0x65567265,0x78657472,0x00000000,0x00060006,0x0000000b,0x00000000,0x505f6c67,0x7469736f,0x006e6f69,0x00070006,0x0000000b,0x00000001,0x505f6c67,0x746e696f,0x657a6953,0x00000000,0x00070006,0x0000000b,0x00000002,0x435f6c67,0x4470696c,0x61747369,0x0065636e,0x00070006,0x0000000b,0x00000003,0x435f6c67,0x446c6c75,0x61747369,0x0065636e,0x00030005,0x0000000d,0x00000000,0x00030047,0x0000000b,0x00000002,0x00050048,0x0000000b,0x00000000,0x0000000b,0x00000000,0x00050048,0x0000000b,0x00000001,0x0000000b,0x00000001,0x00050048,0x0000000b,0x00000002,0x0000000b,0x00000003,0x00050048,0x0000000b,0x00000003,0x0000000b,0x00000004,0x00020013,0x00000002,0x00030021,0x00000003,0x00000002,0x00030016,0x00000006,0x00000020,0x00040017,0x00000007,0x00000006,0x00000004,0x00040015,0x00000008,0x00000020,0x00000000,0x0004002b,0x00000008,0x00000009,0x00000001,0x0004001c,0x0000000a,0x00000006,0x00000009,0x0006001e,0x0000000b,0x00000007,0x00000006,0x0000000a,0x0000000a,0x00040020,0x0000000c,0x00000003,0x0000000b,0x0004003b,0x0000000c,0x0000000d,0x00000003,0x00040015,0x0000000e,0x00000020,0x00000001,0x0004002b,0x0000000e,0x0000000f,0x00000000,0x0004002b,0x00000006,0x00000010,0x00000000,0x0004002b,0x00000006,0x00000011,0x3f800000,0x0007002c,0x00000007,0x00000012,0x00000010,0x00000010,0x00000010,0x00000011,0x00040020,0x00000013,0x00000003,0x00000007,0x00050036,0x00000002,0x00000004,0x00000000,0x00000003,0x000200f8,0x00000005,0x00050041,0x00000013,0x00000014,0x0000000d,0x0000000f,0x0003003e,0x00000014,0x00000012,0x000100fd,0x00010038};
const uint32_t kPassFs[] = {0x07230203,0x00010500,0x0008000b,0x00000006,0x00000000,0x00020011,0x00000001,0x0006000b,0x00000001,0x4c534c47,0x6474732e,0x3035342e,0x00000000,0x0003000e,0x00000000,0x00000001,0x0005000f,0x00000004,0x00000004,0x6e69616d,0x00000000,0x00030010,0x00000004,0x00000007,0x00030003,0x00000002,0x000001c2,0x00040005,0x00000004,0x6e69616d,0x00000000,0x00020013,0x00000002,0x00030021,0x00000003,0x00000002,0x00050036,0x00000002,0x00000004,0x00000000,0x00000003,0x000200f8,0x00000005,0x000100fd,0x00010038};
}  // namespace

bool fill(uint64_t hash, nvnshader::Translated& t, std::string* error) {
    init();
    if (hash == 0x5eab6d9f996ffb26ull) {  // prueba del VS de la UI: con <datos>/prueba_vs_a se usa la variante A (huella+1 en el paquete)
        static const bool a = access((data_dir() + "/prueba_vs_a").c_str(), F_OK) == 0;
        static const bool c = access((data_dir() + "/prueba_vs_c").c_str(), F_OK) == 0;  // variante C: estado de cb3 -> sitio en pantalla
        if (a) hash += 1;
        else if (c) hash += 2;
    }
    std::vector<uint8_t> spv, js;
    Entry es, ej;
    bool in_pack = false;
    {
        std::lock_guard lock(g_mutex);
        auto a = g_spv.find(hash), b = g_json.find(hash);
        if (a != g_spv.end() && b != g_json.end()) {
            es = a->second;
            ej = b->second;
            in_pack = true;
        }
    }
    if (in_pack) {
        if (!read_entry(es, spv) || !read_entry(ej, js) || spv.size() < 24 || spv.size() % 4) {
            if (error) *error = "no se pudo leer el SPIR-V o su JSON";
            return false;
        }
        return fill_core(hash, spv, js, t, error);
    }
    if (bin_get(hash, spv, js)) {  // capa 1
        if (spv.size() >= 24 && spv.size() % 4 == 0 && fill_core(hash, spv, js, t, error)) return true;
        return false;
    }
    if (compile_sidecar(hash, spv, js, error)) return fill_core(hash, spv, js, t, error);  // capa 2
    if (error && error->empty()) *error = "no está en el paquete SPIR-V, ni en spirv.bin, ni hay GLSL";
    return false;
}

// Capa 3. stage_code: la palabra de control+0x714 (0 VS, 4 FS en Maxwell; no verificado en NVN2). Solo VS/FS.
bool fill_passthrough(uint64_t hash, int stage_code, nvnshader::Translated& t, std::string* error) {
    const bool vs = stage_code == 0, fs = stage_code == 4;
    if (!vs && !fs) {
        if (error) *error = "etapa desconocida para el passthrough";
        return false;
    }
    std::vector<uint8_t> spv, js;
    const uint32_t* w = vs ? kPassVs : kPassFs;
    const size_t n = vs ? sizeof kPassVs : sizeof kPassFs;
    spv.assign(reinterpret_cast<const uint8_t*>(w), reinterpret_cast<const uint8_t*>(w) + n);
    const std::string j = std::string("{\"stage\":\"") + (vs ? "vs" : "ps") + "\",\"refl\":{},\"io\":{}}";
    js.assign(j.begin(), j.end());
    return fill_core(hash, spv, js, t, error);
}

}  // namespace nvn::spvpack
