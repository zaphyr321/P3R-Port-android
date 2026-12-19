// SPDX-License-Identifier: GPL-3.0-or-later
#include "nnsdk/nvn/spv_pack.h"

#include <dirent.h>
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

bool fill(uint64_t hash, nvnshader::Translated& t, std::string* error) {
    init();
    Entry es, ej;
    {
        std::lock_guard lock(g_mutex);
        auto a = g_spv.find(hash), b = g_json.find(hash);
        if (a == g_spv.end() || b == g_json.end()) {
            if (error) *error = "no está en el paquete SPIR-V de P3R";
            return false;
        }
        es = a->second;
        ej = b->second;
    }
    std::vector<uint8_t> spv, js;
    if (!read_entry(es, spv) || !read_entry(ej, js) || spv.size() < 24 || spv.size() % 4) {
        if (error) *error = "no se pudo leer el SPIR-V o su JSON";
        return false;
    }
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
    return true;
}

}  // namespace nvn::spvpack
