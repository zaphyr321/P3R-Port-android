#!/usr/bin/env python3
"""Patch resonance-recomp (FFRS) so it accepts Persona 3 Reload. Usage: p3r_patch.py <project-root>
Idempotent; exits non-zero if an anchor is missing (CI must not silently skip)."""
import re, sys, pathlib

ROOT = pathlib.Path(sys.argv[1])
TID = "040091c0232ee000"
NAME = "Persona 3 Reload"
PKG_OLD, PKG_NEW = "io.github.iamwilmar.resonanceport", "io.github.zaphyr321.p3rport"
LIMBO_MB, MIRROR_MB = 192, 256   # was 256 / 384; keeps RSS under lowmemorykiller on 8 GB (~6 GB free)
fail = []

def edit(rel, fn, label):
    p = ROOT / rel
    s = p.read_text(encoding="utf-8")
    n = fn(s)
    if n is None: fail.append(f"{label}: anchor not found in {rel}"); return
    if n != s: p.write_text(n, encoding="utf-8")
    print(f"ok  {label}")

def sub1(pat, rep, flags=0, done=None):
    def f(s):
        if done and re.search(done, s, flags): return s
        n, c = re.subn(pat, rep, s, count=1, flags=flags)
        return n if c else None
    return f

J = "android/java/io/github/iamwilmar/resonanceport/"
# 1) identity (Game.java)
edit(J+"Game.java", sub1(r'APP_ID\s*=\s*0x[0-9A-Fa-f]+L', f'APP_ID = 0x{TID}L'), "Game.APP_ID")
edit(J+"Game.java", sub1(r'NAME\s*=\s*"[^"]*"', f'NAME = "{NAME}"'), "Game.NAME")
edit(J+"Game.java", sub1(r'(static final String VERSION_FILE\s*=\s*)[^;]+;', r'\1null;'), "Game.VERSION_FILE=null")
edit(J+"Game.java", sub1(r'STRICT_VERSION\s*=\s*\w+', 'STRICT_VERSION = false'), "Game.STRICT_VERSION")
edit(J+"Game.java", sub1(r'(KNOWN_BUILDS\s*=\s*)\{.*?\};', r'\1{};', re.S), "Game.KNOWN_BUILDS")
edit(J+"Game.java", sub1(r'(static final String ROMFS_MARKER\s*=\s*)"[^"]*"', r'\1"UE4CommandLine.txt"'), "Game.ROMFS_MARKER")
# 2) title-id regex: accept 01xxxxxxxxxxxxxx and 04xxxxxxxxxxxxxx
edit(J+"DumpScanner.java", sub1(r'\(01\[0-9a-f\]\{14\}\)', '(0[14][0-9a-f]{14})', done=r'0\[14\]\[0-9a-f\]'), "TITLE_ID regex")
# 3) generic UE RomFS detection: marker file OR <Project>/Content/Paks
def romfs(s):
    if "isUeRomfs(" in s: return s
    a = "if (has(dir, set, Game.ROMFS_MARKER)) {"
    if a not in s: return None
    s = s.replace(a, "if (has(dir, set, Game.ROMFS_MARKER) || isUeRomfs(dir, set)) {", 1)
    helper = ('    private static boolean isUeRomfs(File dir, Set<String> names) {\n'
              '        for (String n : names) if (new File(dir, n + "/Content/Paks").isDirectory()) return true;\n'
              '        return false;\n    }\n\n')
    m = "    // tid: el id de título"
    return s.replace(m, helper + m, 1) if m in s else None
edit(J+"DumpScanner.java", romfs, "UE RomFS detection")
# 4) native program id (save data)
edit("runtime/src/nnsdk/fs.cpp", sub1(r'kProgramId\s*=\s*0x[0-9A-Fa-f]+;', f'kProgramId = 0x{TID};'), "fs.cpp kProgramId")
# 5) RAM budgets
edit("runtime/src/nnsdk/nvn/texture.cpp", sub1(r'(kLimboBudget\s*=\s*uint64_t\{)\d+(\}\s*<<\s*20)', rf'\g<1>{LIMBO_MB}\2'), "kLimboBudget")
edit("runtime/src/nnsdk/nvn/executor.cpp", sub1(r'(kMirrorBudget\s*=\s*)\d+(ull\s*<<\s*20)', rf'\g<1>{MIRROR_MB}\2'), "kMirrorBudget")
# 6) manifest: label, package, activity names, largeHeap
def manifest(s):
    if PKG_NEW in s: return s
    s = s.replace(f'package="{PKG_OLD}"', f'package="{PKG_NEW}"')
    s = s.replace('android:name=".SetupActivity"', f'android:name="{PKG_OLD}.SetupActivity"')
    s, c = re.subn(r'android:label="[^"]*"', f'android:label="{NAME}"', s, count=1)
    if not c or PKG_NEW not in s: return None
    return s.replace('<application', '<application\n        android:largeHeap="true"', 1)
edit("android/AndroidManifest.xml", manifest, "manifest")
for sh in ("tools/apk.sh", "tools/datos.sh"):
    edit(sh, lambda s: s.replace(PKG_OLD, PKG_NEW) if PKG_OLD in s or PKG_NEW in s else None, sh)
edit("tools/build_apk.sh", lambda s: s.replace("resonanceport.apk", "p3rport.apk") if "resonanceport.apk" in s or "p3rport.apk" in s else None, "apk name")

# 7) SIGILL handler: log opcode, MRS -> emulate (Rt=0), anything else (except udf) -> patch to NOP and resume
HANDLER = r"""
// P3R: instrucción ilegal dentro de un módulo del juego (main/sdk/subsdk). Se traduce (RETAA/B->RET, BRA*->BR, BLRA*->BLR,
// PAC/AUT/XPAC/BTI/SB->NOP), MRS se emula (Rt=0) y FRINT32/64 escalar se emula. udf (opcode 0x0000xxxx) es un trap
// deliberado: no se salta. Varios hilos pueden caer en la misma instrucción a la vez: todo parche va bajo un mutex y una
// tabla de direcciones ya parcheadas; un hilo que llega tarde solo reintenta (nunca vuelve a escribir sobre un RET ya puesto).
struct SigillSlot {
    uintptr_t pc;
    uint32_t hits;
};
constexpr size_t kSigillSlots = size_t{1} << 20, kSigillMax = 700000;  // main es de 151 MB: pasó de 49152 sitios
SigillSlot g_sigill_slots[kSigillSlots];
size_t g_sigill_used = 0;
pthread_mutex_t g_sigill_mutex = PTHREAD_MUTEX_INITIALIZER;
std::atomic<int> g_sigill_total{0}, g_sigill_unknown_logged{0}, g_sigill_frint_logged{0};

struct FpsimdCtx {  // = fpsimd_context de asm/sigcontext.h
    uint32_t magic, size, fpsr, fpcr;
    __uint128_t vregs[32];
};

FpsimdCtx* find_fpsimd(mcontext_t& mc) {
    uint8_t* p = reinterpret_cast<uint8_t*>(mc.__reserved);
    for (size_t off = 0; off + 8 <= sizeof mc.__reserved;) {
        uint32_t magic, size;
        memcpy(&magic, p + off, 4);
        memcpy(&size, p + off + 4, 4);
        if (magic == 0x46508001u) return reinterpret_cast<FpsimdCtx*>(p + off);
        if (magic == 0 || size < 8) break;
        off += size;
    }
    return nullptr;
}

// FRINT32Z/32X/64Z/64X escalar (ARMv8.5), single y double: redondea a un entero que quepa en 32/64 bits (fuera de rango o NaN: -2^N).
bool emulate_frint(uint32_t op, mcontext_t& mc) {
    const unsigned ftype = (op >> 22) & 3, rd = op & 31, rn = (op >> 5) & 31;
    const bool is64 = (op >> 16) & 1, to_nearest = (op >> 15) & 1;
    if (ftype > 1) return false;
    FpsimdCtx* f = find_fpsimd(mc);
    if (!f) return false;
    double v;
    if (ftype == 0) {
        float x;
        memcpy(&x, &f->vregs[rn], 4);
        v = x;
    } else {
        memcpy(&v, &f->vregs[rn], 8);
    }
    const double lim = is64 ? 9223372036854775808.0 : 2147483648.0;
    double r = to_nearest ? std::nearbyint(v) : std::trunc(v);
    if (!(r >= -lim && r < lim)) r = -lim;
    f->vregs[rd] = 0;
    if (ftype == 0) {
        const float x = static_cast<float>(r);
        memcpy(&f->vregs[rd], &x, 4);
    } else {
        memcpy(&f->vregs[rd], &r, 8);
    }
    return true;
}

// Traducción de una instrucción de ARMv8.3-A+ que el CPU no tiene. nullptr: no la conozco (se reemplaza por NOP, con aviso).
const char* classify_sigill(uint32_t op, uint32_t& repl) {
    const uint32_t rn = (op >> 5) & 31;
    repl = 0xd503201f;  // NOP: los punteros no están firmados, así que firmar/autenticar/quitar firma no cambia Xd
    if (op == 0xd65f0bffu || op == 0xd65f0fffu) { repl = 0xd65f03c0u; return "RETAA/RETAB"; }
    if ((op & 0xfffffc1fu) == 0xd61f081fu || (op & 0xfffffc1fu) == 0xd61f0c1fu) { repl = 0xd61f0000u | (rn << 5); return "BRAAZ/BRABZ"; }
    if ((op & 0xfffff800u) == 0xd71f0800u) { repl = 0xd61f0000u | (rn << 5); return "BRAA/BRAB"; }
    if ((op & 0xfffffc1fu) == 0xd63f081fu || (op & 0xfffffc1fu) == 0xd63f0c1fu) { repl = 0xd63f0000u | (rn << 5); return "BLRAAZ/BLRABZ"; }
    if ((op & 0xfffff800u) == 0xd73f0800u) { repl = 0xd63f0000u | (rn << 5); return "BLRAA/BLRAB"; }
    if ((op & 0xffffc000u) == 0xdac10000u) return "PAC/AUT registro";
    if ((op & 0xfffffbe0u) == 0xdac143e0u) return "XPACI/XPACD";
    if ((op & 0xfffff01fu) == 0xd503201fu && ((op >> 8) & 0xf) >= 1 && ((op >> 8) & 0xf) <= 3) return "hint PAC";
    if ((op & 0xffffff3fu) == 0xd503241fu) return "BTI";
    if (op == 0xd50330ffu) return "SB";
    return nullptr;
}

bool handle_sigill(mcontext_t& mc) {
    const uintptr_t pc = mc.pc;
    const Module* mod = nullptr;
    for (const Module* m : registered_modules())
        if (m && m->contains(pc)) { mod = m; break; }
    if (!mod || (pc & 3)) return false;
    const uint32_t op0 = *reinterpret_cast<const volatile uint32_t*>(pc);
    if ((op0 >> 16) == 0) return false;  // udf: el crash normal imprime pc, lr y tid
    const int n = g_sigill_total.fetch_add(1);
    const unsigned long long off = pc - mod->addr(0);
    if ((op0 & 0xFFF00000u) == 0xD5300000u) {  // MRS Xt, sysreg
        const unsigned rt = op0 & 31;
        if (rt != 31) mc.regs[rt] = 0;
        mc.pc = pc + 4;
        if (n < 200) fprintf(stdout, "[sigill] #%d %s+%#llx MRS %08x (emulado, Rt=0)\n", n, mod->name.c_str(), off, op0);
        return true;
    }
    if ((op0 & 0xff3e7c00u) == 0x1e284000u) {  // FRINT32Z/32X/64Z/64X escalar
        if (!emulate_frint(op0, mc)) return false;
        mc.pc = pc + 4;
        if (g_sigill_frint_logged.fetch_add(1) < 50)
            fprintf(stdout, "[sigill] %s+%#llx FRINT32/64 %08x (emulado)\n", mod->name.c_str(), off, op0);
        return true;
    }
    pthread_mutex_lock(&g_sigill_mutex);
    size_t i = (pc >> 2) * 0x9E3779B1u & (kSigillSlots - 1);
    while (g_sigill_slots[i].pc && g_sigill_slots[i].pc != pc) i = (i + 1) & (kSigillSlots - 1);
    if (g_sigill_slots[i].pc == pc) {  // otro hilo ya la parcheó: solo se reintenta (sin escribir otra vez)
        const bool retry = ++g_sigill_slots[i].hits <= 64;
        pthread_mutex_unlock(&g_sigill_mutex);
        __builtin___clear_cache(reinterpret_cast<char*>(pc), reinterpret_cast<char*>(pc + 4));
        return retry;
    }
    if (g_sigill_used >= kSigillMax) { pthread_mutex_unlock(&g_sigill_mutex); return false; }
    const uint32_t op = *reinterpret_cast<const volatile uint32_t*>(pc);  // otra vez, ya con el mutex
    uint32_t repl;
    const char* kind = classify_sigill(op, repl);
    void* page = reinterpret_cast<void*>(pc & ~uintptr_t{0xFFF});
    if (mprotect(page, 4096, PROT_READ | PROT_WRITE | PROT_EXEC) != 0) { pthread_mutex_unlock(&g_sigill_mutex); return false; }
    *reinterpret_cast<uint32_t*>(pc) = repl;
    __builtin___clear_cache(reinterpret_cast<char*>(pc), reinterpret_cast<char*>(pc + 4));
    mprotect(page, 4096, PROT_READ | PROT_EXEC);
    g_sigill_slots[i] = {pc, 0};
    const size_t used = ++g_sigill_used;
    pthread_mutex_unlock(&g_sigill_mutex);
    if (!kind) {
        if (g_sigill_unknown_logged.fetch_add(1) < 500)
            fprintf(stdout, "[sigill] DESCONOCIDA %s+%#llx opcode %08x -> NOP (puede ser incorrecto)\n", mod->name.c_str(), off, op);
    } else if (n < 200) {
        fprintf(stdout, "[sigill] #%d %s+%#llx %s %08x -> %08x\n", n, mod->name.c_str(), off, kind, op, repl);
    }
    if (used % 4096 == 0) fprintf(stdout, "[sigill] %zu instrucciones parcheadas\n", used);
    return true;  // se reanuda en el mismo pc, ya parcheado
}

"""
def crash(s):
    if "handle_sigill" in s: return s
    a = "std::atomic<uint64_t> g_watch_page{0};"
    b = "    auto& mc = static_cast<ucontext_t*>(ctx)->uc_mcontext;\n"
    i = '#include "loader/imports.h"\n'
    if a not in s or b not in s or i not in s: return None
    s = s.replace(i, i + '#include "loader/nso.h"\n', 1)
    s = s.replace(a, HANDLER.strip("\n") + "\n\n" + a, 1)
    if "#include <cmath>" not in s: s = s.replace("#include <cstring>\n", "#include <cmath>\n#include <cstring>\n", 1)
    return s.replace(b, b + "    if (sig == SIGILL && handle_sigill(mc)) return;\n", 1)
edit("runtime/src/loader/crash.cpp", crash, "SIGILL handler")

# 8) Diagnostics for jumps to bad addresses: stack scan on instruction-fetch faults; log unimplemented NVN procs
STACKSCAN = r"""    if (sig == SIGSEGV && reinterpret_cast<uint64_t>(info->si_addr) == mc.pc) {  // salto a una dirección inválida
        fprintf(out, "SALTO A DIRECCIÓN INVÁLIDA %#llx (x30 %#llx). Pila desde sp (* = dentro de un módulo del juego):\n",
                static_cast<unsigned long long>(mc.pc), static_cast<unsigned long long>(mc.regs[30]));
        if (readable(mc.sp) && readable(mc.sp + 8 * 63)) {
            const auto* w = reinterpret_cast<const uint64_t*>(mc.sp);
            int shown = 0;
            for (int i = 0; i < 64; i++) {
                bool in_mod = false;
                for (const Module* m : registered_modules()) if (m && m->contains(w[i])) in_mod = true;
                fprintf(out, "  sp[%2d] %016llx%s%s\n", i, static_cast<unsigned long long>(w[i]), in_mod ? " * " : "",
                        in_mod ? describe_addr(w[i]).c_str() : "");
                if (in_mod && shown < 12 && readable(w[i] - 16)) {  // la llamada que dejó esa dirección de retorno (BLR/BL) va justo antes
                    const auto* c = reinterpret_cast<const uint32_t*>(w[i] - 16);
                    fprintf(out, "      código antes: %08x %08x %08x %08x\n", c[0], c[1], c[2], c[3]);
                    shown++;
                }
            }
        }
        for (const Module* m : registered_modules()) {  // ventana fija pedida: main+0x1f9fb90..0x1f9fba4
            if (!m || m->name != "main" || !m->contains(m->addr(0x1f9fba8)) || !readable(m->addr(0x1f9fb90))) continue;
            const auto* c = reinterpret_cast<const uint32_t*>(m->addr(0x1f9fb90));
            fprintf(out, "código main+0x1f9fb90: %08x %08x %08x %08x %08x %08x\n", c[0], c[1], c[2], c[3], c[4], c[5]);
        }
    }
"""
def crash2(s):
    if "SALTO A DIRECCIÓN INVÁLIDA" in s: return s
    a = '    fprintf(out, "Backtrace (cadena de x29):\\n");\n'
    i = '#include "loader/imports.h"\n'
    if a not in s or i not in s: return None
    if '#include "loader/nso.h"' not in s: s = s.replace(i, i + '#include "loader/nso.h"\n', 1)
    return s.replace(a, STACKSCAN + a, 1)
edit("runtime/src/loader/crash.cpp", crash2, "stack scan on bad jump")
def procs(s):
    if "proc NVN sin implementar" in s: return s
    a = "    void* fn = it != implemented().end() ? it->second : nnsdk::host().make_stub(name, stub_result(name));\\n"
    a = a.replace("\\n", "\n")
    if a not in s: return None
    b = ("    if (it == implemented().end()) NVN_LOG(\"proc NVN sin implementar (stub): %s\\n\", name);\n" + a)
    return s.replace(a, b, 1)
edit("runtime/src/nnsdk/nvn/procs.cpp", procs, "log unimplemented NVN procs")

# 9) NVNprogramBuilder (NVN2): forwards to the existing nvnProgramInitialize / nvnProgramSetShaders
BUILDER = r"""
namespace {
// NVNprogramBuilder es opaco; se guarda solo esto (40 bytes: cabe en cualquier tamaño razonable del builder).
// Los shaders se guardan por puntero (el juego los mantiene hasta InitializeFromBuilder).
struct ProgramBuilder {
    void* device;
    const ShaderData* shaders;
    int count;
    int sample_shading;
    const void* const* linkage;
    int linkage_count;
};
static_assert(sizeof(ProgramBuilder) <= 48);
}  // namespace

extern "C" {
void nvnProgramBuilderSetDefaults(ProgramBuilder* b) { memset(b, 0, sizeof *b); }
void nvnProgramBuilderSetDevice(ProgramBuilder* b, void* device) { b->device = device; }
void* nvnProgramBuilderGetDevice(const ProgramBuilder* b) { return b->device; }
void nvnProgramBuilderSetSampleShading(ProgramBuilder* b, int mode) { b->sample_shading = mode; }
int nvnProgramBuilderGetSampleShading(const ProgramBuilder* b) { return b->sample_shading; }
void nvnProgramBuilderSetShaders(ProgramBuilder* b, int count, const ShaderData* stages) {
    static std::atomic<int> logged{0};
    if (nvn::first_times(logged, 4)) NVN_LOG("nvnProgramBuilderSetShaders: %d etapas en %p\n", count, static_cast<const void*>(stages));
    b->shaders = stages;
    b->count = count;
}
const ShaderData* nvnProgramBuilderGetShaders(const ProgramBuilder* b) { return b->shaders; }
int nvnProgramBuilderGetShaderCount(const ProgramBuilder* b) { return b->count; }
void nvnProgramBuilderSetSubroutineLinkage(ProgramBuilder* b, int count, const void* const* maps) {
    b->linkage = maps;
    b->linkage_count = count;
}
const void* const* nvnProgramBuilderGetSubroutineLinkage(const ProgramBuilder* b) { return b->linkage; }
int nvnProgramBuilderGetSubroutineLinkageCount(const ProgramBuilder* b) { return b->linkage_count; }
nvn::Boolean nvnProgramInitializeFromBuilder(void* program, const ProgramBuilder* b) {
    static std::atomic<int> logged{0};
    if (nvn::first_times(logged, 4)) NVN_LOG("nvnProgramInitializeFromBuilder: programa %p, %d etapas\n", program, b ? b->count : -1);
    if (!b) return 0;
    nvnProgramInitialize(program, b->device);
    if (b->sample_shading) nvnProgramSetSampleShading(program, b->sample_shading);
    if (b->count > 0 && b->shaders && !nvnProgramSetShaders(program, b->count, b->shaders)) return 0;
    if (b->linkage_count > 0) nvnProgramSetSubroutineLinkage(program, b->linkage_count, b->linkage);
    return 1;
}
}  // extern "C"

NVN_PROC(nvnProgramBuilderSetDefaults);
NVN_PROC(nvnProgramBuilderSetDevice);
NVN_PROC(nvnProgramBuilderGetDevice);
NVN_PROC(nvnProgramBuilderSetSampleShading);
NVN_PROC(nvnProgramBuilderGetSampleShading);
NVN_PROC(nvnProgramBuilderSetShaders);
NVN_PROC(nvnProgramBuilderGetShaders);
NVN_PROC(nvnProgramBuilderGetShaderCount);
NVN_PROC(nvnProgramBuilderSetSubroutineLinkage);
NVN_PROC(nvnProgramBuilderGetSubroutineLinkage);
NVN_PROC(nvnProgramBuilderGetSubroutineLinkageCount);
NVN_PROC(nvnProgramInitializeFromBuilder);
"""
def builder(s):
    if "nvnProgramBuilderSetShaders" in s: return s
    a = "NVN_PROC(nvnProgramSetSampleShading);\n"
    return s.replace(a, a + BUILDER, 1) if a in s else None
edit("runtime/src/nnsdk/nvn/program.cpp", builder, "NVNprogramBuilder family")

# 10) More evidence at a bad jump: stale frame below sp, code of the BL targets found in the stack, fixed window main+0x1f81da0
DUMPHELP = r"""void dump_words(FILE* out, const char* label, uintptr_t addr, size_t words) {
    fprintf(out, "DUMP %s %#llx:\n", label, static_cast<unsigned long long>(addr));
    for (size_t i = 0; i < words; i += 8) {
        if (!readable(addr + i * 4) || !readable(addr + i * 4 + 31)) { fprintf(out, "  <no legible>\n"); break; }
        const auto* c = reinterpret_cast<const uint32_t*>(addr + i * 4);
        fprintf(out, "  +%04zx:", i * 4);
        for (size_t k = 0; k < 8 && i + k < words; k++) fprintf(out, " %08x", c[k]);
        fprintf(out, "\n");
    }
}

"""
DUMPUSE = r"""    if (sig == SIGSEGV && reinterpret_cast<uint64_t>(info->si_addr) == mc.pc && readable(mc.sp - 8 * 48) && readable(mc.sp + 8 * 63)) {
        const auto* b = reinterpret_cast<const uint64_t*>(mc.sp - 8 * 48);  // el marco del que acaba de volver: los datos siguen ahí
        fprintf(out, "Memoria bajo sp (indices negativos):\n");
        for (int i = 0; i < 48; i++) {
            bool in_mod = false;
            for (const Module* m : registered_modules()) if (m && m->contains(b[i])) in_mod = true;
            fprintf(out, "  sp[%3d] %016llx%s%s\n", i - 48, static_cast<unsigned long long>(b[i]), in_mod ? " * " : "",
                    in_mod ? describe_addr(b[i]).c_str() : "");
        }
        const auto* w = reinterpret_cast<const uint64_t*>(mc.sp);
        int dumped = 0;
        for (int i = 0; i < 64 && dumped < 6; i++) {  // destino de cada BL que dejó una dirección de retorno en la pila
            bool in_mod = false;
            for (const Module* m : registered_modules()) if (m && m->contains(w[i])) in_mod = true;
            if (!in_mod || !readable(w[i] - 4)) continue;
            const uint32_t op = *reinterpret_cast<const uint32_t*>(w[i] - 4);
            if ((op >> 26) != 0x25) continue;
            const int64_t imm = static_cast<int32_t>(op << 6) >> 6;
            const uintptr_t target = w[i] - 4 + static_cast<uintptr_t>(imm * 4);
            char label[64];
            snprintf(label, sizeof label, "destino BL de sp[%d]", i);
            dump_words(out, label, target, 64);
            dumped++;
        }
        for (const Module* m : registered_modules())
            if (m && m->name == "main" && m->contains(m->addr(0x1f81da0 + 0x400)))
                dump_words(out, "main+0x1f81da0", m->addr(0x1f81da0), 256);
    }
"""
def dumps(s):
    if "dump_words(" in s: return s
    a = "std::atomic<uint64_t> g_watch_page{0};"
    b = '    fprintf(out, "Backtrace (cadena de x29):\\n");\n'
    if a not in s or b not in s: return None
    s = s.replace(a, DUMPHELP + a, 1)
    return s.replace(b, DUMPUSE + b, 1)
edit("runtime/src/loader/crash.cpp", dumps, "stale-frame and BL-target dumps")

# 11) Evidence + guarded recovery for the RHIThread task loop (main+0x1f81da0): its vtable[0] callee returns with a
# corrupted frame record {x29=0, x30=0x7900000000}. Dump the current task and resume after the blr (main+0x1f81e34).
RECOVER = r"""std::atomic<int> g_recover_count{0};
bool try_recover_bad_jump(mcontext_t& mc, siginfo_t* info) {
    {   // objeto/vtable nulo en el bucle de tareas del RHIThread (main+0x1f81e2c..e34: ldr x8,[vtable]; ldr x8,[x8]; blr x8)
        const uint64_t fa = reinterpret_cast<uint64_t>(info->si_addr);
        for (const Module* m : registered_modules()) {
            if (!m || m->name != "main" || !m->contains(m->addr(0x84a7c88))) continue;
            const uintptr_t blr = m->addr(0x1f81e34);
            if (*reinterpret_cast<const uint32_t*>(blr) != 0xd63f0100u) break;
            const bool in_call = mc.pc >= blr - 8 && mc.pc <= blr && fa < 0x10000;  // lectura del vtable/función con objeto nulo
            const bool null_fn = mc.pc == 0 && fa == 0 && mc.regs[30] == blr + 4;      // blr a puntero nulo
            if (!in_call && !null_fn) break;
            if (!readable(mc.sp + 0x38) || !m->contains(*reinterpret_cast<const uint64_t*>(mc.sp + 0x38))) break;
            static std::atomic<int> nulls{0};
            const int n = nulls.fetch_add(1);
            if (n >= 5000) break;
            if (n < 3 || n % 500 == 0) fprintf(stdout, "[recuperar] llamada virtual nula en RHIThread #%d (pc=%#llx addr=%#llx): se omite\n", n,
                                               static_cast<unsigned long long>(mc.pc), static_cast<unsigned long long>(fa));
            mc.regs[29] = mc.sp + 0x30;
            mc.regs[30] = blr + 4;
            mc.pc = blr + 4;
            return true;
        }
    }
    if (reinterpret_cast<uint64_t>(info->si_addr) != mc.pc || (mc.pc & 0xffffffffull) != 0 || mc.regs[30] != mc.pc) return false;
    for (const Module* m : registered_modules()) {
        if (!m || m->name != "main" || !m->contains(m->addr(0x84a7c88))) continue;
        const uintptr_t blr = m->addr(0x1f81e34);
        if (*reinterpret_cast<const uint32_t*>(blr) != 0xd63f0100u) return false;  // no es el main conocido
        if (!readable(mc.sp + 0x38) || !m->contains(*reinterpret_cast<const uint64_t*>(mc.sp + 0x38))) return false;  // sp no es el marco de A
        const int n = g_recover_count.fetch_add(1);
        if (n >= 2000) return false;
        if (n < 3) {
            const uint64_t cur = *reinterpret_cast<const uint64_t*>(m->addr(0x84a7c80));  // tarea en curso (guardada por A)
            fprintf(stdout, "[recuperar] #%d salto a %#llx: tarea en curso %#llx\n", n, static_cast<unsigned long long>(mc.pc),
                    static_cast<unsigned long long>(cur));
            for (const uint64_t off : {0x862e400ull, 0x862e408ull, 0x862ecb8ull}) {  // GOT usada por main+0x4033214
                const uint64_t v = *reinterpret_cast<const uint64_t*>(m->addr(off));
                Dl_info di{};
                const char* nm = (v && dladdr(reinterpret_cast<void*>(v), &di) && di.dli_sname) ? di.dli_sname : "?";
                fprintf(stdout, "  GOT main+%#llx = %#llx %s dladdr=%s\n", static_cast<unsigned long long>(off),
                        static_cast<unsigned long long>(v), describe_addr(v).c_str(), nm);
            }
            if (cur && readable(cur) && readable(cur + 63)) {
                const auto* o = reinterpret_cast<const uint64_t*>(cur);
                fprintf(stdout, "  tarea: %016llx %016llx %016llx %016llx %016llx %016llx %016llx %016llx\n",
                        (unsigned long long)o[0], (unsigned long long)o[1], (unsigned long long)o[2], (unsigned long long)o[3],
                        (unsigned long long)o[4], (unsigned long long)o[5], (unsigned long long)o[6], (unsigned long long)o[7]);
                if (readable(o[0]) && readable(o[0] + 63)) {
                    const auto* v = reinterpret_cast<const uint64_t*>(o[0]);
                    fprintf(stdout, "  vtable %#llx: %016llx %016llx %016llx %016llx\n", (unsigned long long)o[0],
                            (unsigned long long)v[0], (unsigned long long)v[1], (unsigned long long)v[2], (unsigned long long)v[3]);
                    fprintf(stdout, "  vtable[0] = %s\n", describe_addr(v[0]).c_str());
                    dump_words(stdout, "vtable[0] (callee que devolvió mal)", v[0], 96);
                }
            }
            fflush(stdout);
        } else if (n % 100 == 0) {
            fprintf(stdout, "[recuperar] #%d\n", n);
        }
        mc.regs[29] = mc.sp + 0x30;  // el fp de A
        mc.regs[30] = blr + 4;
        mc.pc = blr + 4;  // sigue después del blr: A hace mov x0,x22 y pasa a la tarea siguiente
        return true;
    }
    return false;
}

"""
def recover(s):
    if "try_recover_bad_jump" in s: return s
    if "#include <dlfcn.h>" not in s: s = s.replace("#include <cmath>\n", "#include <cmath>\n#include <dlfcn.h>\n", 1) if "#include <cmath>" in s else s.replace("#include <cstring>\n", "#include <cstring>\n#include <dlfcn.h>\n", 1)
    a = "std::atomic<uint64_t> g_watch_page{0};"
    b = "    if (sig == SIGILL && handle_sigill(mc)) return;\n"
    if a not in s or b not in s or "void dump_words(" not in s: return None
    s = s.replace(a, RECOVER + a, 1)
    return s.replace(b, b + "    if (sig == SIGSEGV && try_recover_bad_jump(mc, info)) return;\n", 1)
edit("runtime/src/loader/crash.cpp", recover, "task-loop recovery + task dump")

# 12) Name the symbols behind the GOT slots used by the function at main+0x4033214 (a 16-byte stack object is built by an
# import that seems to write 28 bytes: it zeroes the saved x29 and the low half of x30 just above it)
def gotlog(s):
    if "[got] main+" in s: return s
    a = "        auto* where = reinterpret_cast<uint64_t*>(mod.base + r.offset);\n"
    if a not in s: return None
    b = ('        if (mod.name == "main" && (r.offset == 0x862e400 || r.offset == 0x862e408 || r.offset == 0x862ecb8))\n'
         '            fprintf(stdout, "[got] main+%#llx = %s (%s)\\n", static_cast<unsigned long long>(r.offset), mod.symbols[sym].name.c_str(),\n'
         '                    mod.symbols[sym].defined() ? "del propio juego" : "import");\n')
    s = s.replace(a, a + b, 1)
    if "#include <cstdio>" not in s: s = s.replace("#include <cstring>\n", "#include <cstdio>\n#include <cstring>\n", 1)
    return s
edit("runtime/src/loader/nso.cpp", gotlog, "GOT symbol log")

# 13) NVNtextureView is only <=16 bytes in NVN2 (the game keeps it in a 16-byte stack slot next to its saved x29/x30);
# nvnTextureViewSetDefaults wrote our 28-byte TextureViewDesc and zeroed the saved frame record. Shrink it to 15 bytes.
def view_struct(s):
    if "int8_t base_level, levels;" in s: return s
    old = re.search(r"struct TextureViewDesc \{.*?\};\nstatic_assert\(sizeof\(TextureViewDesc\) <= 40\);", s, re.S)
    if not old: return None
    new = ("struct TextureViewDesc {\n"
           "    // NVN2: el struct del juego mide como mucho 16 bytes (en NVN de Switch 1 eran 40).\n"
           "    uint8_t flags;\n"
           "    uint8_t depth_stencil_mode;\n"
           "    int8_t base_level, levels;\n"
           "    int16_t base_layer, layers;\n"
           "    uint16_t format;\n"
           "    uint8_t target;\n"
           "    uint8_t swizzle[4];\n"
           "};\n"
           "static_assert(sizeof(TextureViewDesc) <= 16);")
    return s[:old.start()] + new + s[old.end():]
edit("runtime/src/nnsdk/nvn/objects.h", view_struct, "TextureViewDesc <= 16 bytes")
def view_setters(s):
    if "std::clamp(count, -128, 127)" in s: return s
    a = "    v->base_level = base, v->levels = count;\n"
    b = "    v->base_layer = base, v->layers = count;\n"
    if a not in s or b not in s: return None
    s = s.replace(a, "    v->base_level = static_cast<int8_t>(std::clamp(base, -128, 127)), v->levels = static_cast<int8_t>(std::clamp(count, -128, 127));\n", 1)
    return s.replace(b, "    v->base_layer = static_cast<int16_t>(std::clamp(base, -32768, 32767)), v->layers = static_cast<int16_t>(std::clamp(count, -32768, 32767));\n", 1)
edit("runtime/src/nnsdk/nvn/texture.cpp", view_setters, "TextureView setters clamp")

def view_minmax(s):
    a = "static_cast<uint32_t>(std::max(v.base_layer, 0))"
    if a not in s: return s if "std::max<int>(v.base_layer, 0)" in s else None
    return s.replace(a, "static_cast<uint32_t>(std::max<int>(v.base_layer, 0))", 1)
edit("runtime/src/nnsdk/nvn/executor.cpp", view_minmax, "std::max with int16 base_layer")

# 14) libm: floor/truncf/fmaxf... were not in the host symbol table, so they became stubs returning 0 (UE calls them constantly)
def libm(s):
    if "S(truncf)" in s: return s
    a = "    S(sinh), S(sinhf), S(sqrt), S(sqrtf), S(tan), S(tanf), S(tanh), S(tanhf),\n"
    if a not in s: return None
    names = ("floor ceil trunc truncf round roundf fmax fmaxf fmin fminf fabs copysign copysignf rint rintf nearbyint lround "
             "lroundf llround llroundf lrint lrintf llrint llrintf fdim fdimf remainder remainderf fma fmaf expm1 expm1f log1p "
             "log1pf ilogb scalbnf scalbln scalblnf logbf tgamma tgammaf lgamma lgammaf").split()
    return s.replace(a, a + "    " + ", ".join(f"S({n})" for n in names) + ",\n", 1)
edit("runtime/src/loader/host_symbols.c", libm, "libm host symbols")

# 15) Shaders are rejected ("no es código NVN": first word != 0x12345678). Log their first bytes to identify the NVN2 format.
SHDUMP = r"""        if (n < 6) {
            for (int which = 0; which < 2; which++) {
                const uint8_t* bytes = reinterpret_cast<const uint8_t*>(which ? reinterpret_cast<uint64_t>(out.control) : out.code);
                if (!bytes) continue;
                char hex[3 * 160 + 1];
                size_t len = 0;
                for (int i = 0; i < 160; i++) len += snprintf(hex + len, sizeof hex - len, "%02x ", bytes[i]);
                NVN_LOG("  shader %d %s (%p): %s\n", n, which ? "control" : "codigo", static_cast<const void*>(bytes), hex);
            }
        }
"""
def shdump(s):
    if "codigo\" " in s and "shader %d %s (%p)" in s: return s
    a = '        NVN_LOG("shader %d no se pudo traducir: %s\\n", n, out.shader.error.c_str());\n'
    if a not in s: return None
    return s.replace(a, a + SHDUMP, 1)
edit("runtime/src/nnsdk/nvn/program.cpp", shdump, "shader header hexdump")

# 17) One diagnostic build for the NVN2 shader format: dump up to 400 rejected shaders (code+control) and log, for EVERY
# rejection, the control fields that locate the code end (ctrl+0x700..0x710) and an FNV hash of the first 4 KB of code.
SHDUMP2 = r"""        {
            const uint8_t* cc = reinterpret_cast<const uint8_t*>(out.code);
            const uint8_t* ct = reinterpret_cast<const uint8_t*>(out.control);
            uint64_t hh = 0xcbf29ce484222325ULL;
            uint32_t w[4] = {0, 0, 0, 0};
            if (cc) for (int i = 0; i < 4096; i++) hh = (hh ^ cc[i]) * 0x100000001b3ULL;
            if (ct) memcpy(w, ct + 0x700, 16);
            const char* dd = getenv("NIER_DATA");
            NVN_LOG("  fallo %d: code=%p ctrl=%p hash4k=%016llx c700=%08x %08x %08x %08x dir=%s/shaders\n", n, static_cast<const void*>(cc),
                    static_cast<const void*>(ct), static_cast<unsigned long long>(hh), w[0], w[1], w[2], w[3], dd ? dd : "/sdcard/NieR");
        }
"""
def shdump2(s):
    if "hash4k=" in s: return s
    a = '        if (n < 32) {\n            dump_code(out.code, "fallo"'
    if a not in s: return None
    s = s.replace(a, SHDUMP2 + a.replace("n < 32", "n < 400"), 1)
    return s
edit("runtime/src/nnsdk/nvn/program.cpp", shdump2, "shader fail dump x400 + ctrl fields")

# 18) Diagnostic: raw ShaderData array at nvnProgramSetShaders (NVN2 may lay it out differently / put the code offset in the
# control section). Logs 48 bytes per stage + the memory pool that contains `code`, and dumps 4 KB of code AT THAT MOMENT.
SETDIAG = r"""    {
        static std::atomic<int> diag_calls{0};
        const int dc = diag_calls++;
        if (dc < 40) {
            const uint8_t* raw = reinterpret_cast<const uint8_t*>(stages);
            for (int k = 0; k < count && k < 6; k++) {
                char hex[3 * 48 + 1];
                size_t len = 0;
                for (int i = 0; i < 48; i++) len += snprintf(hex + len, sizeof hex - len, "%02x ", raw[k * 16 + i]);
                const uint64_t addr = stages[k].code;
                const void* base = nullptr;
                size_t psize = 0;
                nvn::g_memory_pools.find_if([&](const void*, const nvn::MemoryPool& mp) {
                    auto st = reinterpret_cast<uint64_t>(mp.storage);
                    if (addr < st || addr >= st + mp.size) return false;
                    base = mp.storage;
                    psize = mp.size;
                    return true;
                });
                NVN_LOG("  setshaders #%d count=%d etapa %d: code=0x%llx control=%p pool=%p+0x%llx (tam 0x%zx) raw16x3: %s\n", dc, count, k,
                        static_cast<unsigned long long>(addr), stages[k].control, base,
                        static_cast<unsigned long long>(base ? addr - reinterpret_cast<uint64_t>(base) : 0), psize, hex);
                char nm[48];
                snprintf(nm, sizeof nm, "set%d_%d", dc, k);
                dump_code(addr, nm);
                if (stages[k].control) dump_code(reinterpret_cast<uint64_t>(stages[k].control), std::string(nm) + "_ctrl");
            }
        }
    }
"""
def setdiag(s):
    if "setshaders #%d" in s: return s
    a = "    nvn::Program* p = g_programs.get(program);\n    if (!p) return 0;\n    for (nvn::ProgramStage& s : p->stages) {"
    if a not in s: return None
    head = "    nvn::Program* p = g_programs.get(program);\n    if (!p) return 0;\n"
    return s.replace(a, head + SETDIAG + "    for (nvn::ProgramStage& s : p->stages) {", 1)
edit("runtime/src/nnsdk/nvn/program.cpp", setdiag, "SetShaders raw diag")

# 19) NVN2 copies the shader code inside nvnProgramSetShaders: the game reuses ONE staging address for every program (all 46
# rejected shaders had code=pool+0x19b00). Snapshot the code there; its size is control+0x40 (code incl. NOP padding). Also dump
# every distinct snapshot (code + 0x830 bytes of control) to <datos>/shaders/sh_<hash>.* for the offline SM86 translator.
SNAP = r"""        {
            uint64_t snap = stages[k].code;
            uint32_t csz = 0;
            if (stages[k].control) memcpy(&csz, static_cast<const uint8_t*>(stages[k].control) + 0x40, 4);
            if (csz >= 16 && csz <= (4u << 20) && snap) {
                auto* buf = new uint8_t[csz];
                if (safe_copy(buf, reinterpret_cast<const void*>(snap), csz) == csz) {
                    p->stages[k].code_size = csz;
                    snap = reinterpret_cast<uint64_t>(buf);
                    uint64_t hh = 0xcbf29ce484222325ULL;
                    for (uint32_t i = 0; i < csz; i++) hh = (hh ^ buf[i]) * 0x100000001b3ULL;
                    static std::mutex dm;
                    static std::unordered_set<uint64_t> seen;
                    static int dumped = 0;
                    std::lock_guard<std::mutex> lk(dm);
                    if (seen.insert(hh).second && dumped < 8000) {
                        dumped++;
                        const char* dd = getenv("NIER_DATA");
                        std::string dir = std::string(dd ? dd : "/sdcard/NieR") + "/shaders";
                        mkdir(dir.c_str(), 0775);
                        char nm[64];
                        snprintf(nm, sizeof nm, "/sh_%016llx", static_cast<unsigned long long>(hh));
                        if (FILE* f = fopen((dir + nm + ".code").c_str(), "wb")) { fwrite(buf, 1, csz, f); fclose(f); }
                        std::vector<uint8_t> cb(0x830);
                        size_t got = stages[k].control ? safe_copy(cb.data(), stages[k].control, cb.size()) : 0;
                        if (FILE* f = fopen((dir + nm + ".ctrl").c_str(), "wb")) { fwrite(cb.data(), 1, got, f); fclose(f); }
                        if (dumped <= 3 || dumped % 100 == 0) NVN_LOG("shader volcado #%d sh_%016llx (%u bytes) en %s\n", dumped, static_cast<unsigned long long>(hh), csz, dir.c_str());
                    }
                }
            }
            p->stages[k].code = snap;
        }
"""
def snapedit(s):
    if "shader volcado #" in s: return s
    a = "        p->stages[k].code = stages[k].code;\n"
    if a not in s: return None
    return s.replace(a, SNAP, 1)
edit("runtime/src/nnsdk/nvn/program.cpp", snapedit, "SetShaders code snapshot + dump")

# 20) P3R: SPIR-V de sm86 (paquete zip) + sets bindless 2/3. Ficheros nuevos desde runtime_patch/, y enganches en
# CMake, nvn_shader.h, vk.cpp, program.cpp (translate_stage) y executor.cpp (layout y enlace de sets).
RP = pathlib.Path(__file__).resolve().parent.parent / "runtime_patch"
for fn in ("spv_pack.h", "spv_pack.cpp", "nvn2_bindless.h", "nvn2_bindless.cpp"):
    dst = ROOT / "runtime/src/nnsdk/nvn" / fn
    dst.write_text((RP / fn).read_text(encoding="utf-8"), encoding="utf-8")
    print(f"ok  copy {fn}")
edit("runtime/CMakeLists.txt", lambda s: s if "nvn2_bindless.cpp" in s else (s.replace("  src/nnsdk/nvn/spirv_cache.cpp\n", "  src/nnsdk/nvn/spirv_cache.cpp\n  src/nnsdk/nvn/spv_pack.cpp\n  src/nnsdk/nvn/nvn2_bindless.cpp\n", 1) if "  src/nnsdk/nvn/spirv_cache.cpp\n" in s else None), "CMake: spv_pack + nvn2_bindless")
edit("runtime/recompiler/nvn_shader.h", lambda s: s if "nvn2_support_ubo" in s else (s.replace("bool has_bindless_set = false;", "bool nvn2 = false, nvn2_bindless = false, nvn2_support_ubo = false;  // P3R: SPIR-V de sm86\n    bool has_bindless_set = false;", 1) if "bool has_bindless_set = false;" in s else None), "Translated.nvn2")

def vk_feat(s):
    if "nvn2::g_features" in s: return s
    a = "            indexing.shaderSampledImageArrayNonUniformIndexing = VK_TRUE;\n"
    if a not in s: return None
    b = a + """            if (indexing_query.runtimeDescriptorArray && indexing_query.descriptorBindingPartiallyBound &&
                indexing_query.descriptorBindingSampledImageUpdateAfterBind && indexing_query.descriptorBindingStorageImageUpdateAfterBind &&
                indexing_query.shaderStorageImageArrayNonUniformIndexing) {  // bindless de P3R (sets 2 y 3)
                indexing.runtimeDescriptorArray = VK_TRUE;
                indexing.descriptorBindingPartiallyBound = VK_TRUE;
                indexing.descriptorBindingSampledImageUpdateAfterBind = VK_TRUE;
                indexing.descriptorBindingStorageImageUpdateAfterBind = VK_TRUE;
                indexing.shaderStorageImageArrayNonUniformIndexing = VK_TRUE;
                indexing.descriptorBindingUpdateUnusedWhilePending = indexing_query.descriptorBindingUpdateUnusedWhilePending;
                nvn::nvn2::g_features = true;
            }
            NVN_LOG("nvn2: bindless de P3R %s\\n", nvn::nvn2::g_features ? "sí" : "no");
            nvn::spvpack::init();  // lee los zips ya al crear el dispositivo (deja constancia en el log)
"""
    s = s.replace(a, b, 1)
    if "nvn2_bindless.h" not in s:
        s = s.replace('#include "nnsdk/nvn/vk.h"', '#include "nnsdk/nvn/vk.h"\n#include "nnsdk/nvn/nvn2_bindless.h"\n#include "nnsdk/nvn/spv_pack.h"', 1)
    return s
edit("runtime/src/nnsdk/nvn/vk.cpp", vk_feat, "vk.cpp: features bindless P3R")

HOOK = r"""    {   // P3R (NVN2): el código no es de Maxwell; si el paquete SPIR-V de sm86 lo trae, se usa
        uint32_t m0 = 0;
        memcpy(&m0, reinterpret_cast<const void*>(out.code), 4);
        if (m0 != nvnshader::kNvnCodeMagic && m0 != nvnshader::kNvnComputeCodeMagic && out.code_size && !NVN_FLAG("sin_spirv_p3r")) {
            const uint64_t h = nvn::spvpack::hash_code(reinterpret_cast<const void*>(out.code), out.code_size);
            std::string err;
            if (nvn::spvpack::fill(h, out.shader, &err)) {
                out.print = h;
                {
                    std::lock_guard lock(g_prints_mutex);
                    g_prints.insert(h);
                }
                VkShaderModuleCreateInfo pinfo{VK_STRUCTURE_TYPE_SHADER_MODULE_CREATE_INFO};
                pinfo.codeSize = out.shader.spirv.size() * sizeof(uint32_t);
                pinfo.pCode = out.shader.spirv.data();
                if (VkResult r = vkCreateShaderModule(nvn::vk()->device, &pinfo, nullptr, &out.module); r != VK_SUCCESS) {
                    NVN_LOG("shader P3R %016llx: vkCreateShaderModule: %s\n", static_cast<unsigned long long>(h), nvn::vk_result_name(r));
                    return false;
                }
                out.spirv_id = nvn::spirv_identity(out.shader);
                static std::atomic<int> p3r_ok{0};
                const int k = ++p3r_ok;
                if (k <= 6 || k % 200 == 0)
                    NVN_LOG("shader P3R %016llx (%s): SPIR-V del paquete (%zu palabras, %zu recursos) [%d]\n", static_cast<unsigned long long>(h),
                            nvnshader::stage_name(out.shader.stage), out.shader.spirv.size(), out.shader.resources.size(), k);
                return true;
            }
            static std::atomic<int> p3r_miss{0};
            if (++p3r_miss <= 24)
                NVN_LOG("shader P3R %016llx (%zu bytes): %s\n", static_cast<unsigned long long>(h), out.code_size, err.c_str());
            if (NVN_FLAG("con_passthrough") && out.control) {  // capa 3 (opt-in: control+0x714 no identifica bien la etapa en NVN2): SPIR-V mínimo para que la pipeline exista
                uint32_t sw = 0;
                memcpy(&sw, static_cast<const uint8_t*>(out.control) + 0x714, 4);
                if (nvn::spvpack::fill_passthrough(h, static_cast<int>(sw), out.shader, &err)) {
                    out.print = h;
                    {
                        std::lock_guard lock(g_prints_mutex);
                        g_prints.insert(h);
                    }
                    VkShaderModuleCreateInfo pinfo{VK_STRUCTURE_TYPE_SHADER_MODULE_CREATE_INFO};
                    pinfo.codeSize = out.shader.spirv.size() * sizeof(uint32_t);
                    pinfo.pCode = out.shader.spirv.data();
                    if (vkCreateShaderModule(nvn::vk()->device, &pinfo, nullptr, &out.module) == VK_SUCCESS) {
                        out.spirv_id = nvn::spirv_identity(out.shader);
                        static std::atomic<int> pass_n{0};
                        if (++pass_n <= 8) NVN_LOG("shader P3R %016llx: passthrough (etapa %u)\n", static_cast<unsigned long long>(h), sw);
                        return true;
                    }
                } else {
                    static std::atomic<int> pass_miss{0};
                    if (++pass_miss <= 4) NVN_LOG("shader P3R %016llx: sin passthrough (%s, etapa %u)\n", static_cast<unsigned long long>(h), err.c_str(), sw);
                }
            }
        }
    }
"""
def hook(s):
    if "SPIR-V del paquete" in s: return s
    a = "    auto start = std::chrono::steady_clock::now();\n    nvnshader::Options options;\n"
    if a not in s: return None
    s = s.replace(a, "    auto start = std::chrono::steady_clock::now();\n" + HOOK + "    nvnshader::Options options;\n", 1)
    return s.replace('#include "nnsdk/nvn/flags.h"', '#include "nnsdk/nvn/flags.h"\n#include "nnsdk/nvn/spv_pack.h"', 1)
edit("runtime/src/nnsdk/nvn/program.cpp", hook, "program.cpp: hook SPIR-V P3R")

def ex_layout(s):
    if "l.nvn2 = true" in s: return s
    a1 = "    bool dynamic = false;\n    uint64_t memo_epoch = 0;"
    a2 = """    l.bindless = bindless_layout_locked(shaders);
    const VkDescriptorSetLayout sets[2] = {l.set, l.bindless};
    VkPipelineLayoutCreateInfo pi{VK_STRUCTURE_TYPE_PIPELINE_LAYOUT_CREATE_INFO};
    pi.setLayoutCount = l.bindless ? 2 : 1;
    pi.pSetLayouts = sets;"""
    a3 = "    if (prof_timing_) fine_.set_bind_ns += ns_since(bind_t0);\n"
    a4 = "    if (bindless) vkCmdBindDescriptorSets(cmd_, VK_PIPELINE_BIND_POINT_COMPUTE, l.pipeline, nvnshader::kBindlessSet, 1, &bindless, 0, nullptr);\n"
    if not (a1 in s and a2 in s and s.count(a3) == 1 and s.count(a4) == 2): return None
    s = s.replace(a1, "    bool dynamic = false;\n    bool nvn2 = false;  // P3R: sets 2 y 3 (nvn2_bindless)\n    uint64_t memo_epoch = 0;", 1)
    s = s.replace(a2, """    l.bindless = bindless_layout_locked(shaders);
    VkDescriptorSetLayout sets[4] = {l.set, l.bindless, VK_NULL_HANDLE, VK_NULL_HANDLE};
    uint32_t set_count = l.bindless ? 2 : 1;
    bool any_nvn2 = false;
    for (int s = 0; s < kStages; s++)
        if (shaders[s] && shaders[s]->nvn2) any_nvn2 = true;
    if (any_nvn2 && nvn::nvn2::ensure_init()) {
        if (!sets[1]) sets[1] = nvn::nvn2::empty_layout();
        sets[2] = nvn::nvn2::layout2();
        sets[3] = nvn::nvn2::layout3();
        set_count = 4;
        l.nvn2 = true;
    }
    VkPipelineLayoutCreateInfo pi{VK_STRUCTURE_TYPE_PIPELINE_LAYOUT_CREATE_INFO};
    pi.setLayoutCount = set_count;
    pi.pSetLayouts = sets;""", 1)
    s = s.replace(a3, "    if (l.nvn2) nvn::nvn2::bind(cmd_, VK_PIPELINE_BIND_POINT_GRAPHICS, l.pipeline);\n" + a3, 1)
    s = s.replace(a4, a4 + "    if (l.nvn2) nvn::nvn2::bind(cmd_, VK_PIPELINE_BIND_POINT_COMPUTE, l.pipeline);\n")
    return s.replace('#include "nnsdk/nvn/flags.h"', '#include "nnsdk/nvn/flags.h"\n#include "nnsdk/nvn/nvn2_bindless.h"', 1)
edit("runtime/src/nnsdk/nvn/executor.cpp", ex_layout, "executor.cpp: sets 2/3 en layout y enlace")

# 16) FHeartBeatThread (UE's hang watchdog) segfaults at 0x3 after ~33 s because the game thread is not progressing: park that
# thread instead of dying (and dump the code around pc once, to see what it dereferences).
PARK = r"""[[noreturn]] void park_forever() {
    for (;;) pause();
}
std::atomic<int> g_park_logged{0};
bool park_if_heartbeat(mcontext_t& mc) {
    char name[32] = "?";
    pthread_getname_np(pthread_self(), name, sizeof name);
    if (strncmp(name, "FHeartBeat", 10) != 0) return false;
    if (g_park_logged.fetch_add(1) == 0) {
        fprintf(stdout, "[hilo] '%s' tuvo un SIGSEGV en %s; se aparca (es el vigilante de bloqueos de Unreal)\n", name,
                describe_addr(mc.pc).c_str());
        dump_words(stdout, "codigo alrededor de pc (pc-0x40)", (mc.pc & ~uintptr_t{3}) - 0x40, 32);
        fprintf(stdout, "  x0..x9: %llx %llx %llx %llx %llx %llx %llx %llx %llx %llx\n", (unsigned long long)mc.regs[0],
                (unsigned long long)mc.regs[1], (unsigned long long)mc.regs[2], (unsigned long long)mc.regs[3],
                (unsigned long long)mc.regs[4], (unsigned long long)mc.regs[5], (unsigned long long)mc.regs[6],
                (unsigned long long)mc.regs[7], (unsigned long long)mc.regs[8], (unsigned long long)mc.regs[9]);
        fflush(stdout);
    }
    mc.pc = reinterpret_cast<uint64_t>(&park_forever);
    mc.regs[30] = 0;
    return true;
}

"""
def park(s):
    if "park_if_heartbeat" in s: return s
    a = "std::atomic<uint64_t> g_watch_page{0};"
    b = "    if (sig == SIGSEGV && try_recover_bad_jump(mc, info)) return;\n"
    if a not in s or b not in s or "void dump_words(" not in s: return None
    if "#include <unistd.h>" not in s: s = s.replace("#include <cstring>\n", "#include <cstring>\n#include <unistd.h>\n", 1)
    s = s.replace(a, PARK + a, 1)
    return s.replace(b, b + "    if (sig == SIGSEGV && park_if_heartbeat(mc)) return;\n", 1)
edit("runtime/src/loader/crash.cpp", park, "park FHeartBeatThread")

# 21) P3R: rellenar el set 2 (texturas/samplers bindless de NVN2) antes de cada draw/dispatch. Los shaders de sm86 leen
# handles (id | sampler << 20) de los uniform buffers del juego (p. ej. banco c16 = UBO 13) y los usan de índice.
NVN2_SYNC_DECL = "    void nvn2_sync(const ProgramStage* const* stages);  // P3R: set 2 desde los handles de los UBO\n"
NVN2_SYNC_DEF = r"""
// P3R (NVN2): los shaders traducidos por sm86 indexan BLT*[id & 0xFFFFF] y BLS[id >> 20] con handles que leen de los
// uniform buffers del juego. Se recorren los UBO que el shader declara (primeros 8 KB) y cada palabra que parezca un
// handle de una textura registrada se escribe en el set 2 (solo si cambió). Un falso positivo solo cuesta un descriptor.
void Executor::nvn2_sync(const ProgramStage* const* stages) {
    static const bool off = NVN_FLAG("sin_nvn2_sync");
    bool any = false;
    for (int s = 0; s < kStages; s++) any |= stages[s] && stages[s]->shader.nvn2;
    if (!any || off || !nvn::nvn2::g_features || !nvn::nvn2::ensure_init() || !st_.texture_pool) return;
    // Objetos del juego vivos: el pool guarda punteros crudos y el juego puede recrear (nvnXInitialize) un objeto en la misma
    // dirección, lo que libera el anterior (Objects::create). Aquí se miran todas las palabras de los UBO y todo el pool,
    // no solo lo que usa el draw, así que no se toca nada que no siga vivo.
    static std::unordered_set<const void*> live_t, live_s;
    static uint64_t gen_t = ~0ull, gen_s = ~0ull;
    if (g_textures.generation() != gen_t) {
        gen_t = g_textures.generation();
        live_t.clear();
        g_textures.find_if([&](const void*, Texture& x) { live_t.insert(&x); return false; });
    }
    if (nvn::sampler_generation() != gen_s) {
        gen_s = nvn::sampler_generation();
        nvn::collect_live_samplers(live_s);
    }
    static std::vector<std::array<VkImageView, 7>> tcache;
    static std::vector<VkSampler> scache;
    const uint32_t max_t = nvn::nvn2::max_textures(), max_s = nvn::nvn2::max_samplers();
    if (tcache.empty()) tcache.assign(max_t, {}), scache.assign(max_s, VK_NULL_HANDLE);
    static uint64_t total_tex = 0, total_smp = 0, calls = 0, misses = 0;
    calls++;
    static int traced = 0;  // DIAGNÓSTICO: detalle completo de los 8 primeros draws NVN2, solo las escrituras hasta el 40
    const bool full = traced < 8, brief = traced < 40;
    const bool det = P3R_TRACE_FRAME(frame_);  // el resumen de esos dos frames: cada textura con su contenido
    if (brief) traced++;
    // target -> (binding del set 2, Shader::TextureType para sampled_view); -1: sin descriptor (multimuestra, búfer)
    auto kind_of = [](int target, int* tt) {
        switch (target) {
            case kTarget1D: *tt = 0; return 0;
            case kTarget2D: case kTargetRectangle: *tt = 2; return 1;
            case kTarget3D: *tt = 4; return 2;
            case kTargetCube: *tt = 5; return 3;
            case kTarget1DArray: *tt = 1; return 4;
            case kTarget2DArray: *tt = 3; return 5;
            case kTargetCubeArray: *tt = 6; return 6;
            default: return -1;
        }
    };
    uint32_t seen_banks = 0;
    for (int s = 0; s < kStages; s++) {
        if (!stages[s] || !stages[s]->shader.nvn2) continue;
        for (const Resource& r : stages[s]->shader.resources) {
            if (r.kind != Resource::UniformBuffer) continue;
            const int index = static_cast<int>(r.cbuf_index) - static_cast<int>(kUniformBankBase);
            if (index < 0 || index >= kMaxUniforms) continue;
            const BufferRange u = st_.bindings[s].uniforms[index];
            if (!u.address || !u.size) continue;
            uint32_t words[2048];
            const size_t n = std::min<uint64_t>(u.size, sizeof words) / 4;
            if (!n || !safe_read(words, reinterpret_cast<const void*>(u.address), n * 4)) continue;
            seen_banks |= 1u << index;
            if (brief || det)
                NVN_LOG("nvn2 draw %llu: %s shader %016llx lee c%u (ubo%d, %llu bytes enlazados, %zu palabras vistas)\n",
                        static_cast<unsigned long long>(calls), nvnshader::stage_name(static_cast<Stage>(s)),
                        static_cast<unsigned long long>(stages[s]->print), r.cbuf_index, index,
                        static_cast<unsigned long long>(u.size), n);
            int shown = 0;
            for (size_t k = 0; k < n; k++) {
                const uint32_t w = words[k];
                if (!w || w == 0xFFFFFFFFu) continue;
                const uint32_t id = w & 0xFFFFF, sid = w >> 20;
                const bool say = full && shown < 40;
                auto why = [&](const char* msg) {
                    if (say) {
                        shown++;
                        NVN_LOG("  c%u+0x%zx handle %08x -> tex %u / samp %u: %s\n", r.cbuf_index, k * 4, w, id, sid, msg);
                    }
                };
                if (id >= max_t || id >= st_.texture_pool->textures.size()) { why("tex fuera del pool"); continue; }
                const TexturePoolEntry& e = st_.texture_pool->textures[id];
                Texture* t = e.texture;
                if (t && !live_t.count(t)) { why("textura del pool ya destruida (el juego recreó el objeto)"); continue; }
                if (!t) { why("entrada del pool de texturas vacía"); continue; }
                TextureViewDesc v = e.view;
                alias_to_target(t, v);
                int tt = 0;
                const int kind = t ? kind_of(t->desc.target, &tt) : -1;
                if (kind < 0) { why("target sin descriptor en el set 2"); continue; }
                prepare_sampled(*t);
                VkImageView iv = sampled_view(t, v, static_cast<uint32_t>(tt));
                const bool is_dummy = !t->image || iv == dummy_view(static_cast<uint32_t>(tt));
                const bool wrote = iv && tcache[id][kind] != iv;
                if (wrote) {
                    nvn::nvn2::update_texture(id, kind, iv);
                    tcache[id][kind] = iv;
                    total_tex++;
                }
                VkSampler sm = VK_NULL_HANDLE;
                bool smp_default = true, smp_wrote = false;
                if (sid < max_s && st_.sampler_pool && sid < st_.sampler_pool->samplers.size()) {
                    Sampler* so = st_.sampler_pool->samplers[sid];
                    if (so && !live_s.count(so)) so = nullptr;  // destruido por el juego: sampler por defecto
                    smp_default = !so;
                    sm = sampler(so);
                    if (sm && scache[sid] != sm) {
                        nvn::nvn2::update_sampler(sid, sm);
                        scache[sid] = sm;
                        total_smp++;
                        smp_wrote = true;
                    }
                }
                uint32_t nz = 0;  // bytes distintos de cero en los primeros 256 de su memoria (subida desde el juego)
                if (det && t->storage) {
                    uint8_t b[256];
                    if (safe_read(b, t->storage, sizeof b))
                        for (uint8_t x : b) nz += x != 0;
                    const uint64_t mpx = static_cast<uint64_t>(t->desc.width) * static_cast<uint64_t>(t->desc.height);
                    if (mpx >= 262144) {  // muestra de 256 bytes a mitad de la memoria (un plano de vídeo empieza por el relleno)
                        uint8_t m[256];
                        if (safe_read(m, reinterpret_cast<const uint8_t*>(t->storage) + mpx / 2, sizeof m)) {
                            uint32_t mz = 0, ms = 0;
                            for (uint8_t x : m) { mz += x != 0; ms += x; }
                            NVN_LOG("  tex %u (%ux%u fmt 0x%x): a mitad (+%llu) %u/256 no nulos, media %u\n", id, t->desc.width, t->desc.height,
                                    t->desc.format, static_cast<unsigned long long>(mpx / 2), mz, ms / 256);
                        }
                    }
                }
                if (say || (brief && (wrote || smp_wrote)) || det)
                    NVN_LOG("  c%u+0x%zx handle %08x -> tex %u (%dx%d fmt 0x%x target %d, binding %d, gpu_written %d, bytes no nulos %u/256) vista %p%s%s | samp %u %p%s%s\n",
                            r.cbuf_index, k * 4, w, id, t->desc.width, t->desc.height, t->desc.format, t->desc.target, kind,
                            static_cast<int>(t->gpu_written), nz, reinterpret_cast<void*>(iv), is_dummy ? " DUMMY" : "", wrote ? " (escrita)" : " (ya estaba)", sid,
                            reinterpret_cast<void*>(sm), smp_default ? " (sin entrada: sampler por defecto)" : "",
                            smp_wrote ? " (escrito)" : " (ya estaba)");
                if (say) shown++;
            }
        }
    }
    if (!seen_banks) misses++;
    static int logged = 0;
    if (nvn::first_times(logged, 12) || calls % 2000 == 0)
        NVN_LOG("nvn2: set 2: %llu descriptores de textura y %llu de sampler escritos en %llu draws (%llu sin UBO)\n",
                static_cast<unsigned long long>(total_tex), static_cast<unsigned long long>(total_smp),
                static_cast<unsigned long long>(calls), static_cast<unsigned long long>(misses));
}

"""
def ex_sync(s):
    if "Executor::nvn2_sync" in s: return s
    a1 = "    VkDescriptorSet bindless_set(const ProgramStage* const* stages, VkDescriptorSetLayout known = VK_NULL_HANDLE);\n"
    a2 = "void Executor::drop_bindless(uint64_t address, uint64_t size) {\n"
    a3 = "    if (wants_bindless && !bindless) {\n        skipped_draws_++;\n        return;\n    }\n    prof_split(1, prof_s);\n"
    a4 = '    if (cs->shader.has_bindless_set && !bindless) return skipped("sin set bindless");\n'
    for a in (a1, a2, a3, a4):
        if s.count(a) != 1: return None
    s = s.replace(a1, a1 + NVN2_SYNC_DECL, 1)
    s = s.replace(a2, NVN2_SYNC_DEF + a2, 1)
    s = s.replace(a3, a3.replace("    prof_split(1, prof_s);\n", "    nvn2_sync(st_.stages);\n    prof_split(1, prof_s);\n"), 1)
    s = s.replace(a4, a4 + "    nvn2_sync(stages);\n", 1)
    if "#include <array>" not in s: s = s.replace("#include <algorithm>\n", "#include <algorithm>\n#include <array>\n", 1)
    return s
edit("runtime/src/nnsdk/nvn/executor.cpp", ex_sync, "executor.cpp: nvn2_sync (set 2 desde handles de UBO)")

# 22) DIAGNÓSTICO: registro de texturas y samplers (id, objeto, tamaño). La vista de Vulkan no se crea aquí (se hace al usar).
def tex_reg_log(s):
    if "registro P3R textura" in s: return s
    a = "    p->textures[id] = {registered, view ? *view : TextureViewDesc{}};\n"
    if a not in s: return None
    b = a + """    {
        static int n = 0, logged = 0;
        n++;
        if (nvn::first_times(logged, 60) || n % 2000 == 0)
            NVN_LOG("registro P3R textura #%d: id %d -> %p %s (vista de Vulkan: diferida, se crea al usar)\\n", n, id,
                    static_cast<void*>(registered),
                    registered ? (registered->desc.target == nvn::kTargetBuffer ? "buffer" : "textura") : "SIN OBJETO");
    }
"""
    s = s.replace(a, b, 1)
    a2 = "    p->samplers[id] = g_samplers.get(sampler);\n"
    if a2 not in s: return None
    b2 = a2 + """    {
        static int n = 0, logged = 0;
        n++;
        if (nvn::first_times(logged, 40) || n % 2000 == 0)
            NVN_LOG("registro P3R sampler #%d: id %d -> %p%s\\n", n, id, static_cast<void*>(p->samplers[id]),
                    p->samplers[id] ? "" : " (SIN OBJETO: sampler por defecto)");
    }
"""
    return s.replace(a2, b2, 1)
edit("runtime/src/nnsdk/nvn/texture.cpp", tex_reg_log, "texture.cpp: log de registro de texturas y samplers")

# 23) P3R (NVN2): los shaders hacen OR de la palabra de textura con la de sampler y parten el resultado (id & 0xFFFFF,
# id >> 20). El handle de sampler separado tiene que ser id << 20 (y el combinado, textura | sampler << 20): el log mostró
# palabras de sampler como 0x102 (id 258 sin desplazar), que corrompían el id de textura y dejaban BLS[0] siempre.
def handles_nvn2(s):
    if "nvn2::g_features ? uint64_t" in s: return s
    a = "uint64_t nvnDeviceGetSeparateSamplerHandle(const void*, int sampler_id) { return static_cast<uint32_t>(sampler_id); }\n"
    b = """uint64_t nvnDeviceGetTextureHandle(const void*, int texture_id, int sampler_id) {
    return uint64_t{static_cast<uint32_t>(sampler_id)} << 32 | static_cast<uint32_t>(texture_id);
}
"""
    if a not in s or b not in s: return None
    a2 = "uint64_t nvnDeviceGetSeparateSamplerHandle(const void*, int sampler_id) {\n    return nvn::nvn2::g_features ? uint64_t{static_cast<uint32_t>(sampler_id)} << 20 : static_cast<uint32_t>(sampler_id);\n}\n"
    b2 = """uint64_t nvnDeviceGetTextureHandle(const void*, int texture_id, int sampler_id) {
    if (nvn::nvn2::g_features)  // NVN2: formato de hardware, textura | sampler << 20
        return static_cast<uint32_t>(texture_id) | uint64_t{static_cast<uint32_t>(sampler_id)} << 20;
    return uint64_t{static_cast<uint32_t>(sampler_id)} << 32 | static_cast<uint32_t>(texture_id);
}
"""
    s = s.replace(a, a2, 1).replace(b, b2, 1)
    # "nvn2::g_features ? uint64_t" marca de idempotencia
    return s.replace('#include "nnsdk/nvn/nvn.h"\n', '#include "nnsdk/nvn/nvn.h"\n#include "nnsdk/nvn/nvn2_bindless.h"\n', 1)
edit("runtime/src/nnsdk/nvn/texture.cpp", handles_nvn2, "texture.cpp: handles de sampler NVN2 (<< 20)")

# y el set 2 recibe TODOS los samplers registrados (el id del sampler llega por otra palabra del handle)
def all_samplers(s):
    if "todos los samplers del pool" in s: return s
    a = "    if (!seen_banks) misses++;\n"
    if s.count(a) != 1: return None
    b = """    {  // todos los samplers del pool (el id puede llegar OR-eado desde otra palabra, no siempre se ve en un UBO)
        const auto& sp = st_.sampler_pool;
        if (sp) {
            const size_t lim = std::min<size_t>(sp->samplers.size(), max_s);
            for (size_t sid = 0; sid < lim; sid++) {
                if (!sp->samplers[sid] || !live_s.count(sp->samplers[sid])) continue;
                VkSampler sm = sampler(sp->samplers[sid]);
                if (sm && scache[sid] != sm) {
                    nvn::nvn2::update_sampler(static_cast<uint32_t>(sid), sm);
                    scache[sid] = sm;
                    total_smp++;
                    if (brief) NVN_LOG("  sampler %zu del pool -> %p (escrito)\\\\n", sid, reinterpret_cast<void*>(sm));
                }
            }
        }
    }
"""
    return s.replace(a, b + a, 1)
edit("runtime/src/nnsdk/nvn/executor.cpp", all_samplers, "executor.cpp: todos los samplers del pool en el set 2")

# 24) DIAGNÓSTICO P3R: la sonda de 16x9 texels de la textura presentada (la del detector de destellos) queda activa con
# NVN2 y registra el brillo medio/máximo cada 120 presents: dice si la pantalla es negra de verdad o hay imagen.
def probe_stats(s):
    if "sonda P3R" in s: return s
    a1 = "    int yellow = 0;\n    for (int k = 0; k < kProbeW * kProbeH; k++) {\n"
    a2 = "        yellow += r >= t.r && g >= t.g && b <= t.b && r - b >= t.rb;\n    }\n"
    a3 = '    if (t && NVN_FLAG("captura_destello")) record_probe(probe, slot.cmd, *t, w.crop);'
    if s.count(a1) != 1 or s.count(a2) != 1 or s.count(a3) != 1: return None
    s = s.replace(a1, "    int yellow = 0, lit = 0, lx0 = 1 << 30, lx1 = -1, ly0 = 1 << 30, ly1 = -1;\n    float sum_r = 0, sum_g = 0, sum_b = 0, peak = 0;\n    for (int k = 0; k < kProbeW * kProbeH; k++) {\n", 1)
    s = s.replace(a2, """        yellow += r >= t.r && g >= t.g && b <= t.b && r - b >= t.rb;
        sum_r += r, sum_g += g, sum_b += b;
        peak = std::max(peak, std::max(r, std::max(g, b)));
        if ((r + g + b) > 6.0f) { lit++; lx0 = std::min(lx0, k % kProbeW); lx1 = std::max(lx1, k % kProbeW); ly0 = std::min(ly0, k / kProbeW); ly1 = std::max(ly1, k / kProbeW); }
    }
    {  // sonda P3R
        static int calls = 0;
        if (calls++ % 12 == 0)
            NVN_LOG("sonda P3R (present ~%d, rejilla %dx%d): medio R%.1f G%.1f B%.1f, máximo %.0f, %d de %d muestras con luz, luz en x %d..%d y %d..%d (formato %d)\\n", calls * 10,
                    kProbeW, kProbeH, sum_r / (kProbeW * kProbeH), sum_g / (kProbeW * kProbeH), sum_b / (kProbeW * kProbeH), peak, lit,
                    kProbeW * kProbeH, lx0, lx1, ly0, ly1, static_cast<int>(p.format));
        if (calls % 12 == 1) fflush(stdout);
    }
""", 1)
    s = s.replace(a3, '    if (t && (NVN_FLAG("captura_destello") || nvn::nvn2::g_features) && (++p3r_probe_n % 10 == 1)) record_probe(probe, slot.cmd, *t, w.crop);', 1)
    k = "constexpr int kProbeW = 16, kProbeH = 9;"
    if s.count(k) != 1: return None
    s = s.replace(k, "constexpr int kProbeW = 64, kProbeH = 36;\nstatic int p3r_probe_n = 0;", 1)
    r = "    VkBufferImageCopy regions[kProbeW * kProbeH] = {};"
    if s.count(r) != 1: return None
    s = s.replace(r, "    static VkBufferImageCopy regions[kProbeW * kProbeH];\n    memset(regions, 0, sizeof regions);", 1)
    if '#include "nnsdk/nvn/nvn2_bindless.h"' not in s:
        s = s.replace('#include "nnsdk/nvn/nvn.h"\n', '#include "nnsdk/nvn/nvn.h"\n#include "nnsdk/nvn/nvn2_bindless.h"\n', 1)
    return s
edit("runtime/src/nnsdk/nvn/window.cpp", probe_stats, "window.cpp: sonda de brillo de la pantalla (P3R)")

# 25) DIAGNÓSTICO P3R: resumen de dos frames (300 y 301): cada draw con su vertex/pixel shader, el render target y si se
# dibujó o se saltó, y cada dispatch con su compute. Dice qué pasa con el pase que debería escribir la pantalla.
def draw_trace(s):
    if "traza P3R" in s: return s
    a1 = "void Executor::draw(const cmd::Draw& in) {\n"
    a2 = "void Executor::dispatch(const cmd::Dispatch& v) {\n"
    if s.count(a1) != 1 or s.count(a2) != 1: return None
    g1 = r"""void Executor::draw(const cmd::Draw& in) {
    static int p3r_n = 0;
    const bool p3r_on = nvn::nvn2::g_features && P3R_TRACE_FRAME(frame_) && p3r_n < 2500;
    const uint64_t p3r_sk0 = skipped_draws_;
    struct P3rGuard {
        std::function<void()> f;
        bool on;
        ~P3rGuard() { if (on) f(); }
    } p3r_guard{[&] {
        p3r_n++;
        std::string shown;
        for (int s = 0; s < kStages; s++) {
            if (!st_.stages[s]) continue;
            char b[64];
            snprintf(b, sizeof b, " %s=%016llx", nvnshader::stage_name(static_cast<Stage>(s)),
                     static_cast<unsigned long long>(st_.stages[s]->print));
            shown += b;
        }
        const Texture* c0 = st_.rt.count > 0 ? st_.rt.colors[0] : nullptr;
        NVN_LOG("traza P3R frame %llu draw %d:%s | %d colores %ux%u fmt 0x%x rt %p | %s\n", static_cast<unsigned long long>(frame_), p3r_n,
                shown.c_str(), static_cast<int>(st_.rt.count), c0 ? c0->desc.width : 0, c0 ? c0->desc.height : 0,
                c0 ? c0->desc.format : 0, static_cast<const void*>(c0), skipped_draws_ != p3r_sk0 ? "SALTADO" : "dibujado");
        // Los primeros 3 draws de cada pixel shader: parámetros, estado y datos de entrada (qué hace que salga negro).
        static std::map<uint64_t, int> seen;
        const ProgramStage* fps = st_.stages[static_cast<int>(Stage::Fragment)];
        const ProgramStage* vps = st_.stages[static_cast<int>(Stage::Vertex)];
        if (fps && vps && seen[fps->print]++ < 3) {
            NVN_LOG("datos P3R draw %d: count %d first %d inst %d idx %d base_v %d | viewport %.0f,%.0f %.0fx%.0f scissor %d,%d %ux%u (fijado %d) | blend_en 0x%x rt0 src %u/%u dst %u/%u eq %u/%u | mascara 0x%x\n",
                    p3r_n, in.count, in.first, in.instances, in.index_type, in.base_vertex, st_.viewport.x, st_.viewport.y,
                    st_.viewport.width, st_.viewport.height, st_.scissor.offset.x, st_.scissor.offset.y, st_.scissor.extent.width,
                    st_.scissor.extent.height, st_.scissor_set ? 1 : 0, st_.color.blend_enable, st_.blend[0].src_rgb, st_.blend[0].src_alpha,
                    st_.blend[0].dst_rgb, st_.blend[0].dst_alpha, st_.blend[0].eq_rgb, st_.blend[0].eq_alpha, st_.masks.masks);
            const BufferRange u3 = st_.bindings[static_cast<int>(Stage::Vertex)].uniforms[0];
            float uf[20] = {};
            if (u3.address && safe_read(uf, reinterpret_cast<const void*>(u3.address), std::min<uint64_t>(u3.size, sizeof uf))) {
                std::string t;
                for (int k = 0; k < 20; k++) { char b[24]; snprintf(b, sizeof b, " %g", uf[k]); t += b; }
                NVN_LOG("datos P3R   c3 del vertex (%llu bytes):%s\n", static_cast<unsigned long long>(u3.size), t.c_str());
            } else NVN_LOG("datos P3R   c3 del vertex: sin datos legibles (dir %llx, %llu bytes)\n", static_cast<unsigned long long>(u3.address), static_cast<unsigned long long>(u3.size));
            for (int ub = 0; ub < 2; ub++) {  // uniformes del pixel shader: c3 (0) y c16 (slot 13)
                const BufferRange pu = st_.bindings[static_cast<int>(Stage::Fragment)].uniforms[ub == 0 ? 0 : 13];
                float pf[12] = {};
                if (pu.address && safe_read(pf, reinterpret_cast<const void*>(pu.address), std::min<uint64_t>(pu.size, sizeof pf))) {
                    std::string t;
                    for (int k = 0; k < 12; k++) { char b[24]; snprintf(b, sizeof b, " %g", pf[k]); t += b; }
                    NVN_LOG("datos P3R   %s del pixel (%llu bytes):%s\n", ub == 0 ? "c3" : "c16", static_cast<unsigned long long>(pu.size), t.c_str());
                }
            }
            for (uint32_t k = 0; k < 16 && k < st_.attribs.size(); k++) {
                if (!(vps->shader.input_generics & (1ull << k))) continue;
                const VertexAttribState at = st_.attribs[k];
                const uint32_t stride = at.stream < st_.streams.size() ? st_.streams[at.stream].stride : 0;
                const BufferRange vb = at.stream < kMaxVertexBuffers ? st_.vertex_buffers[at.stream] : BufferRange{};
                float vf[12] = {};
                bool ok = vb.address && safe_read(vf, reinterpret_cast<const void*>(vb.address + at.offset + uint64_t{stride} * std::max(in.first, 0)), sizeof vf);
                std::string t;
                for (int j = 0; j < 12; j++) { char b[24]; snprintf(b, sizeof b, " %g", vf[j]); t += b; }
                NVN_LOG("datos P3R   atributo %u: formato 0x%x stream %u desp %u stride %u buffer %llx (%llu bytes) %s:%s\n", k, at.format, at.stream, at.offset,
                        stride, static_cast<unsigned long long>(vb.address), static_cast<unsigned long long>(vb.size), ok ? "vertices (float x12)" : "ilegible", ok ? t.c_str() : "");
            }
            fflush(stdout);
        }
    }, p3r_on};
"""
    g2 = r"""void Executor::dispatch(const cmd::Dispatch& v) {
    if (nvn::nvn2::g_features && P3R_TRACE_FRAME(frame_)) {
        static int n = 0;
        const ProgramStage* cs0 = st_.stages[static_cast<int>(Stage::Compute)];
        if (n++ < 900) NVN_LOG("traza P3R frame %llu dispatch %d: compute %016llx\n", static_cast<unsigned long long>(frame_), n,
                               static_cast<unsigned long long>(cs0 ? cs0->print : 0));
    }
"""
    s = s.replace(a1, g1, 1).replace(a2, g2, 1)
    if "#include <functional>" not in s: s = s.replace("#include <algorithm>\n", "#include <algorithm>\n#include <functional>\n", 1)
    return s
edit("runtime/src/nnsdk/nvn/executor.cpp", draw_trace, "executor.cpp: traza de dos frames (P3R)")

# 26) DIAGNÓSTICO P3R: progreso del juego en el tiempo. Cada 120 frames resume el frame anterior (draws, pixel shaders distintos,
# draws a la pantalla, mayor render target) y avisa cuando aparece el primer frame con muchos draws (la escena 3D / el menú).
def progress_log(s):
    if "progreso P3R" in s: return s
    a = "    static int p3r_n = 0;\n"
    if s.count(a) != 1: return None
    g = a + r"""    if (nvn::nvn2::g_features) {
        static uint64_t pg_frame = 0; static int pg_draws = 0, pg_scr = 0; static unsigned pg_maxw = 0, pg_maxh = 0;
        static std::set<uint64_t> pg_px; static bool pg_big = false;
        if (frame_ != pg_frame) {
            if (pg_frame % 120 == 0 && pg_frame > 0)
                NVN_LOG("progreso P3R frame %llu: %d draws, %zu pixel shaders distintos, %d draws a 0x25, mayor RT %ux%u\n",
                        static_cast<unsigned long long>(pg_frame), pg_draws, pg_px.size(), pg_scr, pg_maxw, pg_maxh);
            if (pg_frame % 120 == 0 && pg_frame > 0) fflush(stdout);  // stdout va por bloques de 64 KB: sin esto el log se queda en el búfer
            { static int pg_last = -1, pg_trig = 0;
              if (pg_frame >= 100 && pg_last >= 0 && (pg_draws * 2 >= pg_last * 3 || pg_draws * 3 <= pg_last * 2) && pg_trig < 3 && frame_ >= nvn::nvn2::g_trace_from + 2) {
                  pg_trig++; nvn::nvn2::g_trace_from = frame_;
                  if (pg_trig == 1) nvn::request_trace(true);  // vuelca los render targets del frame siguiente a NieR-volcados (ppm)
                  NVN_LOG("progreso P3R: cambia el nº de draws (%d -> %d) en el frame %llu; traza completa de ese frame y el siguiente\n", pg_last, pg_draws, static_cast<unsigned long long>(frame_));
                  fflush(stdout);
              }
              pg_last = pg_draws; }
            pg_frame = frame_; pg_draws = 0; pg_scr = 0; pg_maxw = pg_maxh = 0; pg_px.clear();
        }
        pg_draws++;
        {  // película: primer draw a un RT de 1920x1088 -> traza completa y volcado de RTs 15 frames después, y otra 300 más tarde
            static uint64_t movie_trig = 0; static int mv_state = 0;
            const Texture* mc = st_.rt.count > 0 ? st_.rt.colors[0] : nullptr;
            if (!mv_state && mc && mc->desc.width == 1920 && mc->desc.height == 1088) {
                mv_state = 1; movie_trig = frame_;
                NVN_LOG("película P3R: primer draw a un RT de 1920x1088 en el frame %llu (traza completa en el %llu y el %llu)\n",
                        static_cast<unsigned long long>(frame_), static_cast<unsigned long long>(frame_ + 16), static_cast<unsigned long long>(frame_ + 301));
                fflush(stdout);
            }
            if (mv_state == 1 && frame_ >= movie_trig + 15) { mv_state = 2; nvn::nvn2::g_trace_from = frame_ + 1; nvn::request_trace(true); }
            if (mv_state == 2 && frame_ >= movie_trig + 300) { mv_state = 3; nvn::nvn2::g_trace_from = frame_ + 1; nvn::request_trace(true); }
        }
        const ProgramStage* ps = st_.stages[static_cast<int>(Stage::Fragment)];
        if (ps) pg_px.insert(ps->print);
        const Texture* pc = st_.rt.count > 0 ? st_.rt.colors[0] : nullptr;
        if (pc) {
            if (pc->desc.format == 0x25) pg_scr++;
            if (pc->desc.width * pc->desc.height > pg_maxw * pg_maxh) { pg_maxw = pc->desc.width; pg_maxh = pc->desc.height; }
        }
        if (pg_draws > 120 && !pg_big) { pg_big = true; NVN_LOG("progreso P3R: primer frame con más de 120 draws = %llu\n", static_cast<unsigned long long>(frame_)); fflush(stdout); }
    }
"""
    s = s.replace(a, g, 1)
    if "#include <set>" not in s: s = s.replace("#include <algorithm>\n", "#include <algorithm>\n#include <map>\n#include <set>\n", 1)
    return s
edit("runtime/src/nnsdk/nvn/executor.cpp", progress_log, "executor.cpp: progreso del juego (P3R)")

def present_ptr(s):
    if "ptr %p" in s: return s
    a = 'if (presents++ % 300 == 0)\n'
    b = '"present %d: textura %d %s %ux%u formato %#x imagen %s, %s\\n", presents, index, t ? "sí" : "no",'
    c = 'blitted ? "copiada" : "borrado con su color");'
    if s.count(a) != 1 or s.count(c) != 1: return None
    s = s.replace(a, 'if (presents++ % 300 == 0 || (nvn::nvn2::g_trace_from && presents >= nvn::nvn2::g_trace_from && presents <= nvn::nvn2::g_trace_from + 3))\n', 1)
    s = s.replace('imagen %s, %s\\n"', 'imagen %s, %s, ptr %p\\n"', 1)
    s = s.replace(c, 'blitted ? "copiada" : "borrado con su color", static_cast<const void*>(t));', 1)
    return s
edit("runtime/src/nnsdk/nvn/window.cpp", present_ptr, "window.cpp: puntero de la textura presentada (P3R)")

# 27) Objetos vivos para la sincronización del set 2 (ver nvn2_sync).
def live_decl(s):
    if "uint64_t sampler_generation();" in s: return s
    a = "\nnamespace nvn {\n"
    k = s.find("namespace nvn {")
    if k < 0: return None
    s = s[:k] + "namespace nvn {\nuint64_t sampler_generation();\nvoid collect_live_samplers(std::unordered_set<const void*>& out);\n}  // namespace nvn\n" + s[k:]
    if "#include <unordered_set>" not in s: s = s.replace("#include <algorithm>\n", "#include <algorithm>\n#include <unordered_set>\n", 1)
    return s
edit("runtime/src/nnsdk/nvn/executor.cpp", live_decl, "executor.cpp: declaración de los samplers vivos (P3R)")
def live_def(s):
    if "collect_live_samplers" in s: return s
    if "#include <unordered_set>" not in s: s = s.replace("#include <algorithm>\n", "#include <algorithm>\n#include <unordered_set>\n", 1)
    return s + """
namespace nvn {
uint64_t sampler_generation() { return g_samplers.generation(); }
void collect_live_samplers(std::unordered_set<const void*>& out) {
    out.clear();
    g_samplers.find_if([&](const void*, Sampler& x) { out.insert(&x); return false; });
}
}  // namespace nvn
"""
edit("runtime/src/nnsdk/nvn/texture.cpp", live_def, "texture.cpp: samplers vivos (P3R)")

# 28) DIAGNÓSTICO P3R: los volcados van a <datos>/volcados (junto a los shaders, donde el juego ya escribe) y no a una ruta fija;
# con el frame de la UI se vuelca también el atlas de letras (R8 >= 1024) que leen sus draws.
def dump_dirs(s):
    if "nvn_dump_dir" in s: return s
    n = s.count('std::string dir = "/storage/emulated/0/NieR-volcados";')
    if n < 1: return None
    s = s.replace('std::string dir = "/storage/emulated/0/NieR-volcados";', 'std::string dir = nvn_dump_dir();')
    a = "using nvnshader::Stage;\n"
    if s.count(a) != 1: return None
    s = s.replace(a, a + """
// DEPURACIÓN P3R: carpeta de los volcados (<datos>/volcados) y atlas de letras vistos por los draws de la traza.
std::string nvn_dump_dir() {
    const char* data = getenv("NIER_DATA");
    std::string d = std::string(data && *data ? data : "/storage/emulated/0") + "/volcados";
    mkdir(d.c_str(), 0775);
    return d;
}
std::vector<Texture*> g_p3r_atlas;
""", 1)
    return s
edit("runtime/src/nnsdk/nvn/executor.cpp", dump_dirs, "executor.cpp: carpeta de volcados en <datos>/volcados (P3R)")
def atlas_collect(s):
    if "g_p3r_atlas.push_back" in s: return s
    a = "\n                prepare_sampled(*t);\n"
    if s.count(a) != 1: return None
    s = s.replace(a, "\n                if (det && t->desc.format == 0x1 && t->desc.width >= 1024 && g_p3r_atlas.size() < 4 &&\n                    std::find(g_p3r_atlas.begin(), g_p3r_atlas.end(), t) == g_p3r_atlas.end()) g_p3r_atlas.push_back(t);\n" + a, 1)
    b = '        for (size_t k = 0; k < frame_targets_.size() && k < 32 && (full_trace_ || !(light && *light)); k++)\n            dump(*frame_targets_[k], "f" + f + "_rt" + std::to_string(k));\n'
    if s.count(b) != 1: return None
    s = s.replace(b, b + """        for (size_t k = 0; k < g_p3r_atlas.size(); k++) {  // atlas de letras de la UI (P3R): si el volcado es negro, el alpha sale 0
            Texture* at = g_p3r_atlas[k];
            if (!g_textures.find_if([&](const void*, Texture& x) { return &x == at; })) continue;
            dump(*at, "p3r_atlas" + std::to_string(k) + "_" + std::to_string(at->desc.width) + "x" + std::to_string(at->desc.height));
        }
        g_p3r_atlas.clear();
        NVN_LOG("volcado P3R: render targets y atlas del frame %llu en %s\\n", static_cast<unsigned long long>(frame_), nvn_dump_dir().c_str());
""", 1)
    return s
edit("runtime/src/nnsdk/nvn/executor.cpp", atlas_collect, "executor.cpp: volcado del atlas de letras (P3R)")


if fail:
    print("\n".join("FAIL " + f for f in fail)); sys.exit(1)

# 29) Prueba de pintura: <datos>/pintar_ventana pinta de magenta la imagen del swapchain tras el blit (separa presentación de dibujo).
def paint_test(s):
    if "pintar_ventana" in s: return s
    a = "    if (t && (NVN_FLAG(\"captura_destello\") || nvn::nvn2::g_features)"
    if s.count(a) != 1: return None
    b = ('    if (NVN_FLAG("pintar_ventana")) {\n'
         '        VkClearColorValue pc{}; pc.float32[0] = 1.f; pc.float32[2] = 1.f; pc.float32[3] = 1.f;\n'
         '        VkImageSubresourceRange pr{VK_IMAGE_ASPECT_COLOR_BIT, 0, 1, 0, 1};\n'
         '        vkCmdClearColorImage(slot.cmd, w.images[image], VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL, &pc, 1, &pr);\n'
         '    }\n')
    return s.replace(a, b + a, 1)
edit("runtime/src/nnsdk/nvn/window.cpp", paint_test, "window.cpp: prueba pintar_ventana (P3R)")

# 30) vkshim: libnnsdk.so enlaza con libvkshim.so (en vez de libvulkan.so); el shim carga el PanVK del usuario (<datos>/gpu_driver).
(ROOT / "runtime/src/vkshim.c").write_text((RP / "vkshim.c").read_text(encoding="utf-8"), encoding="utf-8")
print("ok  copy vkshim.c")
def shim_cmake(s):
    if "add_library(vkshim" in s: return s
    a = "target_link_libraries(nnsdk PRIVATE vulkan android mediandk aaudio z)"
    if a not in s: return None
    return s.replace(a, "add_library(vkshim SHARED src/vkshim.c)\ntarget_link_libraries(vkshim PRIVATE log dl)\n"
                        "target_link_libraries(nnsdk PRIVATE vkshim android mediandk aaudio z)", 1)
edit("runtime/CMakeLists.txt", shim_cmake, "CMake: vkshim")
edit("tools/build_apk.sh", lambda s: s if "libvkshim.so" in s else (s.replace('"$BUILD/libnnsdk.so" "$STAGE', '"$BUILD/libnnsdk.so" "$BUILD/libvkshim.so" "$STAGE', 1) if '"$BUILD/libnnsdk.so" "$STAGE' in s else None), "build_apk: libvkshim.so")
def shim_log(s):
    if "vkshim_status" in s: return s
    a = '    uint32_t ext_count = 0;\n'
    if s.count(a) < 1: return None
    b = ('    if (auto st = reinterpret_cast<const char* (*)()>(dlsym(RTLD_DEFAULT, "vkshim_status"))) NVN_LOG("%s\\n", st());\n\n')
    return s.replace(a, b + a, 1)
edit("runtime/src/nnsdk/nvn/vk.cpp", shim_log, "vk.cpp: log del shim")
edit("runtime/src/nnsdk/nvn/vk.cpp", lambda s: s if "<dlfcn.h>" in s else s.replace("#include ", "#include <dlfcn.h>\n#include ", 1), "vk.cpp: dlfcn.h")

# 31) vk_result_name: DEVICE_LOST y demás con su número (el PanVK del usuario pierde el dispositivo en el primer submit pesado)
def vk_names(s):
    if "VK_ERROR_DEVICE_LOST" in s: return s
    a = '        default: return "VkResult desconocido";'
    if a not in s: return None
    b = ('        case VK_ERROR_DEVICE_LOST: return "VK_ERROR_DEVICE_LOST (-4)";\n'
         '        case VK_ERROR_MEMORY_MAP_FAILED: return "VK_ERROR_MEMORY_MAP_FAILED (-5)";\n'
         '        case VK_ERROR_TOO_MANY_OBJECTS: return "VK_ERROR_TOO_MANY_OBJECTS (-10)";\n'
         '        case VK_ERROR_FORMAT_NOT_SUPPORTED: return "VK_ERROR_FORMAT_NOT_SUPPORTED (-11)";\n'
         '        case VK_ERROR_FRAGMENTED_POOL: return "VK_ERROR_FRAGMENTED_POOL (-12)";\n'
         '        case VK_TIMEOUT: return "VK_TIMEOUT (2)";\n'
         '        case VK_NOT_READY: return "VK_NOT_READY (1)";\n')
    return s.replace(a, b + '        default: { static thread_local char buf[40]; snprintf(buf, sizeof buf, "VkResult %d", static_cast<int>(r)); return buf; }', 1)
edit("runtime/src/nnsdk/nvn/vk.cpp", vk_names, "vk.cpp: nombres de VkResult")

# 32) pintar_clear: <datos>/pintar_clear borra de rojo el adjunto de color 0 al abrir cada pase (¿el target llega a la pantalla?)
def paint_clear(s):
    if "pintar_clear" in s: return s
    a = "    prof_render_passes_++;\n    in_render_pass_ = true;\n    rp_ = rp;\n"
    if s.count(a) != 1: return None
    b = ('    {\n'
         '        static int pc_on = -1;\n'
         '        if (pc_on < 0) {\n'
         '            const char* pd = getenv("NIER_DATA");\n'
         '            std::string pp = std::string(pd ? pd : "") + "/pintar_clear";\n'
         '            FILE* pf = pd ? fopen(pp.c_str(), "rb") : nullptr;\n'
         '            pc_on = pf ? 1 : 0;\n'
         '            if (pf) fclose(pf);\n'
         '        }\n'
         '        if (pc_on == 1 && rt.count > 0) {\n'
         '            VkClearAttachment pa{VK_IMAGE_ASPECT_COLOR_BIT, 0, {}};\n'
         '            pa.clearValue.color.float32[0] = 1.f; pa.clearValue.color.float32[1] = 0.f; pa.clearValue.color.float32[2] = 0.f; pa.clearValue.color.float32[3] = 1.f;\n'
         '            VkClearRect pr{full, 0, fb_layers_};\n'
         '            vkCmdClearAttachments(cmd_, 1, &pa, 1, &pr);\n'
         '        }\n'
         '    }\n')
    return s.replace(a, b + a, 1)
edit("runtime/src/nnsdk/nvn/executor.cpp", paint_clear, "executor.cpp: prueba pintar_clear")


# 33) Shader 3 en 1: libshaderc_shared.so (y libc++_shared.so) preparadas por el workflow en <proyecto>/extra_libs se meten en el APK.
edit("tools/build_apk.sh", lambda s: s if "extra_libs" in s else (s.replace('(cd "$STAGE" && zip -q -r base.apk lib classes.dex)', 'if ls "$ROOT/extra_libs/"*.so >/dev/null 2>&1; then cp "$ROOT/extra_libs/"*.so "$STAGE/lib/arm64-v8a/"; fi\n(cd "$STAGE" && zip -q -r base.apk lib classes.dex)', 1) if '(cd "$STAGE" && zip -q -r base.apk lib classes.dex)' in s else None), "build_apk: extra_libs (shaderc)")

# 34) Evidencia: ¿el juego importa/usa glslc (compilador GLSL en línea)? Se registra cada import cuyo nombre contenga "glslc".
def glslc_log(s):
    if "[glslc] import" in s: return s
    a = "        auto* where = reinterpret_cast<uint64_t*>(mod.base + r.offset);\n"
    if a not in s: return None
    b = ('        if (mod.symbols[sym].name.find("glslc") != std::string::npos || mod.symbols[sym].name.find("Glslc") != std::string::npos)\n'
         '            fprintf(stdout, "[glslc] import %s (%s)\\n", mod.symbols[sym].name.c_str(), mod.symbols[sym].defined() ? "del propio juego" : "import");\n')
    return s.replace(a, a + b, 1)
edit("runtime/src/loader/nso.cpp", glslc_log, "nso.cpp: log de imports glslc")

# 35) Diagnóstico de los UBO de los draws gráficos de P3R: qué se enlaza (rango, offset, ceros añadidos, primeros valores) y los límites
# del dispositivo. Solo los primeros draws con vertex shader de la UI (5eab6d9f996ffb26) y los 12 primeros UBO de otros.
def ubo_diag(s):
    if "[ubo-diag]" in s: return s
    a = "                push_buffer(a.buffer, a.offset, size + zero_pad);\n            }\n            VkWriteDescriptorSet w{VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET};\n"
    if a not in s: return None
    b = ("                push_buffer(a.buffer, a.offset, size + zero_pad);\n"
         "                if (r.kind == Resource::UniformBuffer) {\n"
         "                    static int ubo_diag_n = 0, ubo_diag_ui = 0;\n"
         "                    const ProgramStage* vsd = st_.stages[static_cast<int>(Stage::Vertex)];\n"
         "                    const bool ui = vsd && vsd->print == 0x5eab6d9f996ffb26ull;\n"
         "                    if (ui ? ubo_diag_ui < 40 : ubo_diag_n < 12) {\n"
         "                        (ui ? ubo_diag_ui : ubo_diag_n)++;\n"
         "                        const float* f = reinterpret_cast<const float*>(a.data);\n"
         "                        NVN_LOG(\"[ubo-diag] etapa %d binding %u c%u: game %#llx+%llu size %llu pad %llu | buffer %p off %llu rango %llu dyn %d | alinea %llu maxUBO %u | f0..: %g %g %g %g | %g %g %g %g | %g %g %g %g\\n\",\n"
         "                                s, r.binding, r.cbuf_index, static_cast<unsigned long long>(range.address), static_cast<unsigned long long>(range.size),\n"
         "                                static_cast<unsigned long long>(size), static_cast<unsigned long long>(zero_pad), reinterpret_cast<void*>(a.buffer),\n"
         "                                static_cast<unsigned long long>(a.offset), static_cast<unsigned long long>(size + zero_pad), dynamic ? 1 : 0,\n"
         "                                static_cast<unsigned long long>(ubo_align), vk()->props.limits.maxUniformBufferRange,\n"
         "                                f[0], f[1], f[2], f[3], f[4], f[5], f[6], f[7], f[8], f[9], f[10], f[11]);\n"
         "                    }\n"
         "                }\n"
         "            }\n"
         "            VkWriteDescriptorSet w{VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET};\n")
    return s.replace(a, b, 1)
edit("runtime/src/nnsdk/nvn/executor.cpp", ubo_diag, "executor.cpp: diagnóstico UBO")

# 36) perfil_gpu: el archivo se consumía en el frame 4 (antes de que haya UI). Ahora se espera al frame 240 (con la UI ya dibujada).
def prof_late(s):
    if "perfil_gpu: esperar" in s: return s
    a = ('        checked = frame_;\n        const char* data = getenv("NIER_DATA");\n'
         '        const std::string file = std::string(data ? data : ".") + "/perfil_gpu";\n')
    if a not in s: return None
    return s.replace(a, '        checked = frame_;\n        if (frame_ < 240) return;  // perfil_gpu: esperar a la UI (el archivo queda hasta entonces)\n'
                     '        const char* data = getenv("NIER_DATA");\n        const std::string file = std::string(data ? data : ".") + "/perfil_gpu";\n', 1)
edit("runtime/src/nnsdk/nvn/executor.cpp", prof_late, "executor.cpp: perfil_gpu desde el frame 240")

# 37) Controles táctiles en pantalla: tabla compartida (controles.h), dibujo en el HUD y lectura de los dedos en el loader.
def ctl_header(root):
    import shutil, os
    dst = os.path.join(root, "runtime/src/controles.h")
    shutil.copy(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "runtime_patch", "controles.h"), dst)
    print("ok  controles.h")
ctl_header(sys.argv[1] if len(sys.argv) > 1 else ".")

def ctl_hud(s):
    if "record_controls" in s: return s
    a = '#include "nnsdk/host.h"\n'
    b = '        record_notice(cmd, image, extent, bgra, now);\n        record_panel(cmd, image, extent, bgra, now);\n'
    c = "    // El panel: cuánto asoma (0 a 1) en este instante"
    if a not in s or b not in s or c not in s: return None
    s = s.replace(a, a + '#include "controles.h"\n', 1)
    s = s.replace(b, '        record_controls(cmd, image, extent, bgra);\n' + b, 1)
    method = r'''    // Controles táctiles: botones redondos opacos (copias de un atlas en memoria), el fondo del círculo es el del recuadro.
    void record_controls(VkCommandBuffer cmd, VkImage image, VkExtent2D extent, bool bgra) {
        using namespace ctl;
        constexpr uint32_t T = 160, n = kCount;  // lado máximo de una pieza; piezas: n en reposo, n pulsadas y el pomo
        if (NVN_FLAG("sin_controles") || extent.height < 360 || ctl_failed_) return;
        if (ctl_h_ != extent.height) {
            if (ctl_buffers_.empty() && !create(ctl_buffers_, T, T * (2 * n + 1), 1)) return ctl_failed_ = true, void();
            ctl_h_ = extent.height;
            Rgba* px = reinterpret_cast<Rgba*>(ctl_buffers_[0].data);
            for (uint32_t k = 0; k <= 2 * n; k++) {
                const bool knob = k == 2 * n, pressed = k >= n && !knob;
                const Btn& bt = kButtons[knob ? 0 : k % n];
                const bool stick = bt.shape == kStickL || bt.shape == kStickR;
                int rad = std::min(static_cast<int>(bt.r * extent.height + 0.5f), stick ? 78 : 62);
                if (knob) rad = 30;
                if (k < n) ctl_rad_[k] = rad;
                const int d = 2 * rad + 2;
                Rgba* t = px + size_t{k} * T * T;
                const Rgba fill = knob ? Rgba{200, 200, 215, 255} : pressed ? Rgba{215, 215, 230, 255} : Rgba{44, 44, 56, 255};
                const Rgba ink = pressed ? Rgba{20, 20, 26, 255} : Rgba{225, 225, 235, 255};
                const Rgba edge{120, 120, 140, 255}, outside{10, 10, 12, 255};
                const auto put = [&](int x, int y, Rgba c) {
                    if (x < 0 || y < 0 || x >= d || y >= d) return;
                    t[y * T + x] = bgra ? Rgba{c.b, c.g, c.r, c.a} : c;
                };
                for (int y = 0; y < d; y++)
                    for (int x = 0; x < d; x++) {
                        const float dx = x - rad - 0.5f, dy = y - rad - 0.5f, dist = std::sqrt(dx * dx + dy * dy);
                        put(x, y, dist > rad ? outside : dist > rad - 3 ? edge : (stick && !knob && dist < rad * 0.9f) ? Rgba{28, 28, 36, 255} : fill);
                    }
                if (knob || stick) continue;
                const int c = rad, u = std::max(3, rad / 4);  // centro y unidad del dibujo
                const auto rect = [&](int x0, int y0, int w, int h) {
                    for (int y = y0; y < y0 + h; y++)
                        for (int x = x0; x < x0 + w; x++) put(x, y, ink);
                };
                const auto tri = [&](int dirx, int diry) {  // triángulo apuntando a (dirx, diry)
                    for (int i = -u * 2; i <= u * 2; i++)
                        for (int j = -u * 2; j <= u * 2; j++) {
                            const int along = i * dirx + j * diry, across = std::abs(i * diry + j * dirx);
                            if (along >= -u && along <= u * 2 && across * 3 <= (u * 2 - along) * 2) put(c + i, c + j, ink);
                        }
                };
                switch (bt.shape) {
                    case kUp: tri(0, -1); break;
                    case kDown: tri(0, 1); break;
                    case kLeft: tri(-1, 0); break;
                    case kRight: tri(1, 0); break;
                    case kPlus: rect(c - u * 2, c - 2, u * 4, 4), rect(c - 2, c - u * 2, 4, u * 4); break;
                    default: {
                        const int len = static_cast<int>(strlen(bt.label)), scale = len > 1 ? 3 : (rad >= 40 ? 5 : 4);
                        int x = c - (len * 6 * scale - scale) / 2;
                        const int y = c - 7 * scale / 2;
                        for (const char* ch = bt.label; *ch; ch++, x += 6 * scale) {
                            if (*ch == '-') {
                                rect(x, c - scale / 2, 5 * scale, scale);
                                continue;
                            }
                            for (const Glyph& g : kFont)
                                if (g.c == *ch)
                                    for (int r = 0; r < 7; r++)
                                        for (int b = 0; b < 5; b++)
                                            if (g.rows[r] & (0x10 >> b)) rect(x + b * scale, y + r * scale, scale, scale);
                        }
                    }
                }
            }
        }
        NnsdkInput* in = nnsdk::host().input;
        const uint64_t down = in ? in->buttons.load() : 0;
        VkBufferImageCopy regions[2 * kCount];
        uint32_t count = 0;
        const auto add = [&](uint32_t tile, int rad, float cx, float cy) {
            const int d = 2 * rad + 2;
            const int x = static_cast<int>(cx) - d / 2, y = static_cast<int>(cy) - d / 2;
            if (x < 0 || y < 0 || x + d > static_cast<int>(extent.width) || y + d > static_cast<int>(extent.height)) return;
            VkBufferImageCopy& r = regions[count++];
            r = {};
            r.bufferOffset = VkDeviceSize{tile} * T * T * 4;
            r.bufferRowLength = T;
            r.imageSubresource = {VK_IMAGE_ASPECT_COLOR_BIT, 0, 0, 1};
            r.imageOffset = {x, y, 0};
            r.imageExtent = {static_cast<uint32_t>(d), static_cast<uint32_t>(d), 1};
        };
        for (uint32_t i = 0; i < n; i++) {
            const Btn& bt = kButtons[i];
            const bool stick = bt.shape == kStickL || bt.shape == kStickR;
            const int s = bt.shape == kStickR ? 1 : 0;
            const float cx = bt.cx * extent.width, cy = bt.cy * extent.height;
            const bool on = stick ? in && (std::abs(in->sticks[2 * s].load()) > 2000 || std::abs(in->sticks[2 * s + 1].load()) > 2000)
                                  : (down & bt.bit) != 0;
            add(on && !stick ? n + i : i, ctl_rad_[i], cx, cy);
            if (stick && in) {
                const float k = ctl_rad_[i] * 0.55f / 32767.0f;
                add(2 * n, 30, cx + in->sticks[2 * s].load() * k, cy - in->sticks[2 * s + 1].load() * k);
            }
        }
        if (count) vkCmdCopyBufferToImage(cmd, ctl_buffers_[0].buffer, image, VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL, count, regions);
    }
    std::vector<Buffer> ctl_buffers_;
    uint32_t ctl_h_ = 0;
    int ctl_rad_[ctl::kCount + 1] = {};
    bool ctl_failed_ = false;
'''
    s = s.replace(c, method + c, 1)
    return s
edit("runtime/src/nnsdk/nvn/hud.cpp", ctl_hud, "hud.cpp: controles táctiles")

def ctl_loader(s):
    if "update_virtual_touch" in s: return s
    inc = [l for l in s.split("\n") if l.startswith('#include "')]
    a = "void publish() {\n    g_input.buttons = g_key_buttons | g_axis_buttons | g_auto_buttons;\n"
    b = "        const int32_t action = AMotionEvent_getAction(event) & AMOTION_EVENT_ACTION_MASK;\n"
    if not inc or a not in s or b not in s: return None
    s = s.replace(inc[0], inc[0] + '\n#include "controles.h"', 1)
    func = r'''uint64_t g_touch_buttons = 0;
bool g_vstick[2] = {false, false};

// Controles táctiles: todos los dedos a la vez, sin estado (se recalcula con cada evento). Un dedo sobre un botón lo pulsa; sobre un
// stick (hasta 1,6 veces su radio) lo mueve. <datos>/sin_controles los apaga.
void update_virtual_touch(AInputEvent* event, int32_t action, int width, int height);
'''
    s = s.replace("void publish() {", func + "void publish() {", 1)
    s = s.replace(a, "void publish() {\n    g_input.buttons = g_key_buttons | g_axis_buttons | g_auto_buttons | g_touch_buttons;\n", 1)
    impl = r'''void update_virtual_touch(AInputEvent* event, int32_t action, int width, int height) {
    if (width <= 0 || height <= 0) return;
    if (access((g_data + "/sin_controles").c_str(), F_OK) == 0) {
        if (g_touch_buttons) g_touch_buttons = 0, publish();
        return;
    }
    uint64_t mask = 0;
    bool active[2] = {false, false};
    float vx[2] = {0, 0}, vy[2] = {0, 0};
    const bool end = action == AMOTION_EVENT_ACTION_UP || action == AMOTION_EVENT_ACTION_CANCEL;
    const size_t count = AMotionEvent_getPointerCount(event);
    const size_t lifted = action == AMOTION_EVENT_ACTION_POINTER_UP
                              ? (static_cast<uint32_t>(AMotionEvent_getAction(event)) & AMOTION_EVENT_ACTION_POINTER_INDEX_MASK) >>
                                    AMOTION_EVENT_ACTION_POINTER_INDEX_SHIFT
                              : static_cast<size_t>(-1);
    for (size_t i = 0; i < count && !end; i++) {
        if (i == lifted) continue;
        const float x = AMotionEvent_getX(event, i), y = AMotionEvent_getY(event, i);
        for (const ctl::Btn& b : ctl::kButtons) {
            const float cx = b.cx * static_cast<float>(width), cy = b.cy * static_cast<float>(height);
            const float rr = std::max(b.r * static_cast<float>(height), 48.0f);
            const float dist = std::hypot(x - cx, y - cy);
            if (b.shape == ctl::kStickL || b.shape == ctl::kStickR) {
                const int s = b.shape == ctl::kStickR ? 1 : 0;
                if (dist <= rr * 1.6f && !active[s]) {
                    active[s] = true;
                    vx[s] = std::clamp((x - cx) / (rr * 0.8f), -1.0f, 1.0f);
                    vy[s] = std::clamp((y - cy) / (rr * 0.8f), -1.0f, 1.0f);
                }
            } else if (dist <= rr) {
                mask |= b.bit;
            }
        }
    }
    const uint64_t fresh = mask & ~g_touch_buttons;
    g_touch_buttons = mask;
    if (fresh) {
        timespec ts;
        clock_gettime(CLOCK_MONOTONIC, &ts);
        g_input.latched |= fresh;
        g_input.latched_until_ns = int64_t{ts.tv_sec} * 1'000'000'000 + ts.tv_nsec + 60'000'000;  // un toque corto no se pierde
    }
    for (int s = 0; s < 2; s++) {
        if (active[s]) {
            g_input.sticks[2 * s] = static_cast<int32_t>(vx[s] * 32767.0f);
            g_input.sticks[2 * s + 1] = static_cast<int32_t>(-vy[s] * 32767.0f);  // y positivo arriba
            g_vstick[s] = true;
        } else if (g_vstick[s]) {
            g_input.sticks[2 * s] = 0;
            g_input.sticks[2 * s + 1] = 0;
            g_vstick[s] = false;
        }
    }
    publish();
}

'''
    s = s.replace("void* recorder(void*) {", impl + "void* recorder(void*) {", 1)
    s = s.replace(b, b + "        if (app->window) update_virtual_touch(event, action, ANativeWindow_getWidth(app->window), ANativeWindow_getHeight(app->window));\n", 1)
    return s
edit("runtime/src/loader/android_main.cpp", ctl_loader, "android_main.cpp: controles táctiles")


# 38) DIAGNÓSTICO P3R: ¿el vídeo decodificado es negro? Cada 40 frames entregados al juego se promedia una rejilla de 32x18
# del plano Y y del UV (NV12): si Y ronda 16 y UV 128 el vídeo es negro y el problema está en la fuente, no en el dibujo.
def movie_luma(s):
    if "luma P3R" in s: return s
    a = "    size_t n = std::min(out->Capacity(), static_cast<size_t>(info.size));\n    memcpy(out->Base(), data + info.offset, n);\n"
    if s.count(a) != 1: return None
    g = a + r"""    {
        static int luma_n = 0;
        if (luma_n++ % 40 == 0 && impl_->video && layout.width > 0 && layout.stride > 0) {
            const uint8_t* y = data + info.offset;
            const int st = layout.stride, sl = layout.slice > 0 ? layout.slice : layout.height;
            const size_t uv0 = static_cast<size_t>(st) * sl;
            uint64_t ys = 0, us = 0, vs = 0; int cnt = 0; int ymin = 255, ymax = 0;
            for (int gy = 0; gy < 18; gy++)
                for (int gx = 0; gx < 32; gx++) {
                    const int px = gx * layout.width / 32, py = gy * layout.height / 18;
                    const size_t io = static_cast<size_t>(py) * st + px, uo = uv0 + static_cast<size_t>(py / 2) * st + (px & ~1);
                    if (uo + 1 >= static_cast<size_t>(info.size) || io >= static_cast<size_t>(info.size)) continue;
                    ys += y[io]; us += y[uo]; vs += y[uo + 1]; cnt++;
                    ymin = std::min<int>(ymin, y[io]); ymax = std::max<int>(ymax, y[io]);
                }
            printf("[movie] luma P3R frame %d (t=%lld us, %d bytes, color %d): Y medio %llu (mín %d, máx %d), U %llu, V %llu\n", luma_n - 1,
                   static_cast<long long>(info.presentationTimeUs), info.size, layout.color, cnt ? static_cast<unsigned long long>(ys / cnt) : 0ull,
                   ymin, ymax, cnt ? static_cast<unsigned long long>(us / cnt) : 0ull, cnt ? static_cast<unsigned long long>(vs / cnt) : 0ull);
            fflush(stdout);
        }
    }
"""
    return s.replace(a, g, 1)
edit("runtime/src/nnsdk/movie.cpp", movie_luma, "movie.cpp: luma del vídeo (P3R)")

# 39) DIAGNÓSTICO P3R: GPU colgada. wait_slot esperaba UINT64_MAX y crumb_report solo salía con DEVICE_LOST; si un shader no acaba
# nunca, el juego aborta por su cuenta 120 s después sin una línea en el log. Ahora se espera de 5 s en 5 s y a los 10 s se vuelca
# el informe de migas (flag `migas`): última miga empezada/acabada, shaders de la culpable y su código (migas_<hash>).
def wait_hang(s):
    if "GPU colgada" in s: return s
    a = "    if (vkWaitForFences(vk()->device, 1, &f.fence, VK_TRUE, UINT64_MAX) == VK_ERROR_DEVICE_LOST) crumb_report();\n"
    if s.count(a) != 1: return None
    b = """    {
        VkResult wr;
        int waits = 0;
        while ((wr = vkWaitForFences(vk()->device, 1, &f.fence, VK_TRUE, 5000000000ull)) == VK_TIMEOUT) {
            waits++;
            NVN_LOG("GPU colgada: %d s esperando el envío %llu (%s)\\n", waits * 5, static_cast<unsigned long long>(f.submit),
                    crumbs_on_ ? "migas activas" : "sin migas: crea el fichero `migas` en la carpeta de datos");
            if (waits >= 2) crumb_report();
            fflush(stdout);
        }
        if (wr == VK_ERROR_DEVICE_LOST) crumb_report();
    }
"""
    return s.replace(a, b, 1)
edit("runtime/src/nnsdk/nvn/executor.cpp", wait_hang, "executor.cpp: aviso de GPU colgada (migas a los 10 s)")

# 40) DIAGNÓSTICO P3R: el juego se cuelga (en la CPU, sin esperar a la GPU: no sale «GPU colgada») ~120 s y el vigilante de
# Unreal (FHeartBeat) revienta con SIGSEGV en main+0x18959a4. En ese momento se manda SIGUSR2 a todos los demás hilos: cada uno
# vuelca su pc y su cadena de x29 (INSTANTÁNEA), así se ve en qué espera cada hilo. Sin la lista de las 64 últimas llamadas.
def hang_threads(s):
    if "volcado de hilos P3R" in s: return s
    a = "        fflush(stdout);\n    }\n    mc.pc = reinterpret_cast<uint64_t>(&park_forever);\n"
    if s.count(a) != 1: return None
    b = """        fflush(stdout);
        fprintf(stdout, "[hilo] volcado de hilos P3R (instantánea de cada hilo)\\n");
        fflush(stdout);
        if (DIR* d = opendir("/proc/self/task")) {
            const int me = gettid();
            while (dirent* e = readdir(d)) {
                const int tid = atoi(e->d_name);
                if (tid <= 0 || tid == me) continue;
                syscall(SYS_tgkill, getpid(), tid, SIGUSR2);
                usleep(120000);
            }
            closedir(d);
        }
        fprintf(stdout, "[hilo] fin del volcado de hilos P3R\\n");
        fflush(stdout);
    }
    mc.pc = reinterpret_cast<uint64_t>(&park_forever);
"""
    s = s.replace(a, b, 1)
    if "#include <cstdlib>" not in s: s = s.replace("#include <cstdio>", "#include <cstdio>\n#include <cstdlib>", 1)
    if "#include <dirent.h>" not in s:
        s = s.replace("#include <signal.h>", "#include <signal.h>\n#include <dirent.h>\n#include <sys/syscall.h>", 1) if "#include <signal.h>" in s else "#include <dirent.h>\n#include <sys/syscall.h>\n" + s
    # las instantáneas no repiten la lista de stubs
    c = "    dump_recent_stubs(out);\n"
    if s.count(c) == 1: s = s.replace(c, "    if (sig != SIGUSR2) dump_recent_stubs(out);\n", 1)
    return s
edit("runtime/src/loader/crash.cpp", hang_threads, "crash.cpp: volcado de todos los hilos al colgarse (P3R)")

# 41) DIAGNÓSTICO P3R: el juego se para en el frame ~5-10 (RHIThread sondea la CPU, sin nada pendiente en la cola). Se anota
# (a) cada combinación vertex/geometry/pixel y cada compute la PRIMERA vez que se usa, con el frame y el nº de draw, y
# (b) cada entrega de una lectura de la GPU (CopyTextureToBuffer): destino, bytes y los primeros 16 como hex y como floats.
# El último «primer uso» antes del silencio es el sospechoso; los valores entregados dicen si el juego recibe basura/NaN/ceros.
def first_use(s):
    if "primer uso P3R" in s: return s
    a = "        pg_draws++;\n        {  // película:"
    if s.count(a) != 1: return None
    b = """        pg_draws++;
        {  // primer uso de cada combinación de shaders (log)
            static std::set<std::tuple<uint64_t, uint64_t, uint64_t>> fu_seen;
            auto sp = [&](Stage k) -> uint64_t { const ProgramStage* q = st_.stages[static_cast<int>(k)]; return q ? q->print : 0; };
            const auto key = std::make_tuple(sp(Stage::Vertex), sp(Stage::Geometry), sp(Stage::Fragment));
            if (fu_seen.insert(key).second) {
                const Texture* c0 = st_.rt.count > 0 ? st_.rt.colors[0] : nullptr;
                NVN_LOG("primer uso P3R: f%llu draw %d vs %016llx gs %016llx ps %016llx -> RT %ux%u fmt 0x%x (%u colores)\\n",
                        static_cast<unsigned long long>(frame_), pg_draws, static_cast<unsigned long long>(std::get<0>(key)),
                        static_cast<unsigned long long>(std::get<1>(key)), static_cast<unsigned long long>(std::get<2>(key)),
                        c0 ? c0->desc.width : 0u, c0 ? c0->desc.height : 0u, c0 ? c0->desc.format : 0u, unsigned(st_.rt.count));
                fflush(stdout);
            }
        }
        {  // película:"""
    s = s.replace(a, b, 1)
    c = "    note_gpu_work();\n    if (gpu_groups)\n        vkCmdDispatchIndirect"
    if s.count(c) != 1: return None
    d = """    { static std::set<uint64_t> fu_cs;
      if (fu_cs.insert(cs->print).second) {
          NVN_LOG("primer uso P3R: f%llu compute %016llx grupos %ux%ux%u%s\\n", static_cast<unsigned long long>(frame_),
                  static_cast<unsigned long long>(cs->print), x, y, z, gpu_groups ? " (indirecto)" : "");
          fflush(stdout);
      } }
    note_gpu_work();
    if (gpu_groups)
        vkCmdDispatchIndirect"""
    s = s.replace(c, d, 1)
    e = "        if (r.rows <= 1 && r.slices <= 1) {\n            memcpy(r.dst, r.src, r.bytes);\n            continue;\n"
    if s.count(e) != 1: return None
    f = """        if (r.rows <= 1 && r.slices <= 1) {
            memcpy(r.dst, r.src, r.bytes);
            { static int rb_n = 0;
              if (rb_n < 40) {
                  rb_n++;
                  uint32_t w[4] = {0, 0, 0, 0}; memcpy(w, r.src, std::min<size_t>(r.bytes, sizeof w));
                  float fl[4]; memcpy(fl, w, sizeof fl);
                  NVN_LOG("lectura GPU entregada P3R: f%llu envío %llu a %p, %u bytes: %08x %08x %08x %08x = %g %g %g %g\\n",
                          static_cast<unsigned long long>(frame_), static_cast<unsigned long long>(f.submit), static_cast<void*>(r.dst),
                          unsigned(r.bytes), w[0], w[1], w[2], w[3], fl[0], fl[1], fl[2], fl[3]);
                  fflush(stdout);
              } }
            continue;
"""
    s = s.replace(e, f, 1)
    if "#include <tuple>" not in s: s = s.replace("#include <set>", "#include <set>\n#include <tuple>", 1) if "#include <set>" in s else "#include <tuple>\n#include <set>\n" + s
    return s
edit("runtime/src/nnsdk/nvn/executor.cpp", first_use, "executor.cpp: primer uso de shaders y entrega de lecturas (P3R)")

# 42) DIAGNÓSTICO P3R: en la ejecución buena (e73a2d60) los draws con el vertex 5a90261b / geometry bb3506f8 (pases en capas:
# 64x64 de 16 capas y el LUT 32x32) estaban SALTADOS (JSON sin stage/refl); en todas las que se paran, se ejecutan. Flag
# `saltar_capas` en la carpeta de datos: los salta a propósito, para separar esa causa de las demás con un solo cambio.
def skip_layers(s):
    if "saltar_capas" in s: return s
    a = "        {  // película: primer draw a un RT de 1920x1088"
    if s.count(a) != 1: return None
    b = """        {  // saltar_capas: el pase en capas (VS 5a90261b + GS bb3506f8) no se dibuja
            static const bool skip_layers_on = NVN_FLAG("saltar_capas");
            if (skip_layers_on) {
                const ProgramStage* v0 = st_.stages[static_cast<int>(Stage::Vertex)];
                if (v0 && v0->print == 0x5a90261bcbc39154ull) {
                    static int sl_n = 0;
                    if (nvn::first_times(sl_n, 3)) NVN_LOG("saltar_capas: draws del pase en capas saltados a propósito (f%llu)\\n", static_cast<unsigned long long>(frame_));
                    skipped_draws_++;
                    return;
                }
            }
        }
        {  // película: primer draw a un RT de 1920x1088"""
    return s.replace(a, b, 1)
edit("runtime/src/nnsdk/nvn/executor.cpp", skip_layers, "executor.cpp: flag saltar_capas (P3R)")

# 43) LIMPIEZA P3R: los diagnósticos pesados pasan a ser opcionales (se activan creando un fichero vacío en <datos>):
#   traza_p3r      -> traza completa + volcado de RTs (.ppm) cuando cambia el nº de draws y alrededor de la película
#   diag_primer_uso-> log «primer uso P3R» de cada combinación de shaders y valores de las lecturas de la GPU
#   diag_ubo       -> log [ubo-diag] de los uniform buffers
# Sin los ficheros no se escribe nada de esto (ni se toca la GPU para ello).
def gate_diag(s):
    if "diag_primer_uso" in s: return s
    reps = [
      ("              if (pg_frame >= 100 && pg_last >= 0 && (pg_draws * 2",
       "              static const bool traza_on = NVN_FLAG(\"traza_p3r\");\n              if (traza_on && pg_frame >= 100 && pg_last >= 0 && (pg_draws * 2"),
      ("            if (!mv_state && mc && mc->desc.width == 1920",
       "            static const bool traza_mv = NVN_FLAG(\"traza_p3r\");\n            if (traza_mv && !mv_state && mc && mc->desc.width == 1920"),
      ("            if (fu_seen.insert(key).second) {",
       "            static const bool fu_on = NVN_FLAG(\"diag_primer_uso\");\n            if (fu_on && fu_seen.insert(key).second) {"),
      ("      if (fu_cs.insert(cs->print).second) {",
       "      static const bool fu_cs_on = NVN_FLAG(\"diag_primer_uso\");\n      if (fu_cs_on && fu_cs.insert(cs->print).second) {"),
      ("              if (rb_n < 40) {",
       "              static const bool rb_on = NVN_FLAG(\"diag_primer_uso\");\n              if (rb_on && rb_n < 40) {"),
      ("                    if (ui ? ubo_diag_ui < 40 : ubo_diag_n < 12) {",
       "                    static const bool ubo_diag_on = NVN_FLAG(\"diag_ubo\");\n                    if (ubo_diag_on && (ui ? ubo_diag_ui < 40 : ubo_diag_n < 12)) {"),
    ]
    for a, b in reps:
        if s.count(a) != 1: return None
        s = s.replace(a, b, 1)
    return s
edit("runtime/src/nnsdk/nvn/executor.cpp", gate_diag, "executor.cpp: diagnósticos pesados solo con flag (P3R)")

# 44) P3R: la c1 de los shaders de NVN2 (Switch 2). set_stage_constants solo conocía el layout de NVN1 (control[0x700]..[0x704]);
# en P3R esos campos tienen otra cosa (p. ej. 0x21910a80 y 0x66 en e5b3c5e4), así que `constants` quedaba a 0 y el shader
# leía una c1 vacía: tablas de salto BRX a 0 (pc = r0 = 0 -> el switch(pc) da vueltas hasta LOOP_CAP), coeficientes del LUT a 0...
# En el control de NVN2, control[0x700] es un puntero de 64 bits a la c1 (p. ej. 0x6622910a80 en e5b3c5e4) y su tamaño está en
# control[0x3c] (0x118 = 70 palabras: coeficientes y tablas BRX). La versión anterior leía code+[0x40] y salía todo a cero. Se vuelca además sh_<huella>.c1 la
# primera vez que un shader la usa en un draw (con el juego ya con la memoria escrita) y se registra en el log. Interruptor
# sin_c1_nvn2 para volver al comportamiento anterior.
def nvn2_c1(s):
    if "sin_c1_nvn2" in s: return s
    a = """    if (end > begin && end - begin <= 0x10000) {
        stage.constants = stage.code + begin;
        stage.constants_size = end - begin;
    }
}
"""
    if s.count(a) != 1: return None
    b = """    if (end > begin && end - begin <= 0x10000) {
        stage.constants = stage.code + begin;
        stage.constants_size = end - begin;
    } else {
        static const bool off = NVN_FLAG("sin_c1_nvn2");
        uint64_t cptr = 0;
        uint32_t csize = 0;
        memcpy(&cptr, control + 0x700, 8);
        memcpy(&csize, control + 0x3c, 4);
        if (!off && csize >= 4 && csize <= 0x10000 && (cptr >> 32) >= 0x10 && (cptr >> 32) <= 0xff && (cptr & 3) == 0) {
            stage.constants = cptr;
            stage.constants_size = (csize + 3) & ~3u;
            static int c1n = 0;
            if (nvn::first_times(c1n, 6))
                NVN_LOG("c1 P3R (NVN2): puntero %#llx, %u bytes (control[0x700] u64, tamano en control[0x3c])\\n",
                        static_cast<unsigned long long>(cptr), csize);
        }
    }
}
"""
    return s.replace(a, b, 1)
edit("runtime/src/nnsdk/nvn/program.cpp", nvn2_c1, "program.cpp: c1 de NVN2: puntero en control[0x700] y tamano en [0x3c] (P3R)")

def dump_c1_exec(s):
    if "c1_seen" in s: return s
    a = """                if (r.cbuf_index == kShaderConstantsBank)
                    range = {st_.stages[s]->constants, st_.stages[s]->constants_size};
"""
    if s.count(a) != 1: return None
    b = a + """                if (r.cbuf_index == kShaderConstantsBank && range.address && range.size && st_.stages[s]->print) {
                    static std::set<uint64_t> c1_seen;
                    if (c1_seen.insert(st_.stages[s]->print).second) {  // volcado de la c1 de cada shader, ya con la memoria escrita
                        std::vector<uint8_t> c1b(range.size);
                        bool okc = safe_read(c1b.data(), reinterpret_cast<const void*>(range.address), c1b.size());
                        if (okc) {
                            const char* dd = getenv("NIER_DATA");
                            const std::string dir = std::string(dd ? dd : "/sdcard/NieR") + "/shaders";
                            mkdir(dir.c_str(), 0775);
                            char nm[64];
                            snprintf(nm, sizeof nm, "/sh_%016llx.c1", static_cast<unsigned long long>(st_.stages[s]->print));
                            if (FILE* f1 = fopen((dir + nm).c_str(), "wb")) { fwrite(c1b.data(), 1, c1b.size(), f1); fclose(f1); }
                        }
                        static int c1l = 0;
                        if (nvn::first_times(c1l, 12) || !okc)
                            NVN_LOG("c1 P3R: shader %016llx etapa %d, %llu bytes %s\\n", static_cast<unsigned long long>(st_.stages[s]->print), s,
                                    static_cast<unsigned long long>(range.size), okc ? "volcados a sh_<huella>.c1" : "ILEGIBLES");
                    }
                }
"""
    s = s.replace(a, b, 1)
    for inc in ("#include <set>", "#include <vector>", "#include <sys/stat.h>"):
        if inc not in s: s = inc + "\n" + s
    return s
edit("runtime/src/nnsdk/nvn/executor.cpp", dump_c1_exec, "executor.cpp: volcar sh_<huella>.c1 al primer uso (P3R)")

def dump_c1_ext(s):
    if "c1_ext_seen" in s: return s
    a = """                        static int c1l = 0;
                        if (nvn::first_times(c1l, 12) || !okc)"""
    if s.count(a) != 1: return None
    b = """                        {
                            static std::set<uint64_t> c1_ext_seen;
                            static int c1x = 0;
                            if (c1_ext_seen.insert(st_.stages[s]->print).second && c1x < 40) {
                                c1x++;
                                const char* dd2 = getenv("NIER_DATA");
                                const std::string dir2 = std::string(dd2 ? dd2 : "/sdcard/NieR") + "/shaders";
                                const uint64_t cb = st_.stages[s]->code, ce = cb + st_.stages[s]->code_size;
                                struct Win { const char* ext; uint64_t from; size_t len; } wins[] = {
                                    {".tail", ce > 0x100 ? ce - 0x100 : ce, 0x4000},
                                    {".near", range.address > 0x1000 ? range.address - 0x1000 : range.address, 0x3000},
                                };
                                for (const auto& w : wins) {
                                    std::vector<uint8_t> wb(w.len, 0);
                                    size_t okb = 0;  // por paginas de 256 bytes: lo ilegible queda en cero
                                    for (size_t po = 0; po < wb.size(); po += 256)
                                        if (safe_read(wb.data() + po, reinterpret_cast<const void*>(w.from + po), 256)) okb += 256;
                                    NVN_LOG("c1 P3R: ventana %s desde %#llx: %llu de %llu bytes legibles\\n", w.ext, static_cast<unsigned long long>(w.from),
                                            static_cast<unsigned long long>(okb), static_cast<unsigned long long>(wb.size()));
                                    char nm2[64];
                                    snprintf(nm2, sizeof nm2, "/sh_%016llx%s", static_cast<unsigned long long>(st_.stages[s]->print), w.ext);
                                    if (FILE* f2 = fopen((dir2 + nm2).c_str(), "wb")) { fwrite(wb.data(), 1, wb.size(), f2); fclose(f2); }
                                }
                                NVN_LOG("c1 P3R: shader %016llx code %#llx tam %llu c1 %#llx; volcado .tail/.near\\n", static_cast<unsigned long long>(st_.stages[s]->print),
                                        static_cast<unsigned long long>(cb), static_cast<unsigned long long>(st_.stages[s]->code_size), static_cast<unsigned long long>(range.address));
                            }
                        }
""" + a
    return s.replace(a, b, 1)
edit("runtime/src/nnsdk/nvn/executor.cpp", dump_c1_ext, "executor.cpp: volcar .tail/.near alrededor de c1 (diagnostico)")

def dump_tail_orig(s):
    if "tailorig" in s: return s
    a = """                        if (FILE* f = fopen((dir + nm + ".ctrl").c_str(), "wb")) { fwrite(cb.data(), 1, got, f); fclose(f); }
"""
    if s.count(a) != 1: return None
    b = a + """                        {   // lo que el juego tiene justo despues del codigo (direccion original, no la copia): donde puede estar c1
                            std::vector<uint8_t> tb(0x1000, 0);
                            size_t okt = 0;
                            for (size_t po = 0; po < tb.size(); po += 256)
                                if (safe_copy(tb.data() + po, reinterpret_cast<const void*>(stages[k].code + csz + po), 256) == 256) okt += 256;
                            if (okt) if (FILE* f = fopen((dir + nm + ".tailorig").c_str(), "wb")) { fwrite(tb.data(), 1, tb.size(), f); fclose(f); }
                            if (dumped <= 3) NVN_LOG("tailorig sh_%016llx: %llu de 4096 bytes legibles tras el codigo original %#llx\\n", static_cast<unsigned long long>(hh), static_cast<unsigned long long>(okt), static_cast<unsigned long long>(stages[k].code));
                        }
"""
    return s.replace(a, b, 1)
edit("runtime/src/nnsdk/nvn/program.cpp", dump_tail_orig, "program.cpp: volcar .tailorig (memoria original tras el codigo)")

def nvn2_c1_orig_h(s):
    if "orig_code" in s: return s
    a = "    size_t code_size = 0;\n"
    if s.count(a) != 1: return None
    return s.replace(a, a + "    uint64_t orig_code = 0;  // P3R: direccion del codigo en la memoria del juego (code es una copia de code_size bytes)\n", 1)
edit("runtime/src/nnsdk/nvn/objects.h", nvn2_c1_orig_h, "objects.h: ProgramStage::orig_code (P3R)")

def nvn2_c1_orig_cpp(s):
    if "stage.orig_code" in s: return s
    a = """        if (!off && csize >= 4 && csize <= 0x10000 && (cptr >> 32) >= 0x10 && (cptr >> 32) <= 0xff && (cptr & 3) == 0) {
            stage.constants = cptr;
            stage.constants_size = (csize + 3) & ~3u;"""
    if s.count(a) != 1: return None
    b = """        uint32_t cend = 0;
        memcpy(&cend, control + 0x40, 4);  // NVN2: c1 va justo tras el codigo (code + control[0x40]), tamano en control[0x3c]
        (void)cptr;
        if (!off && stage.orig_code && csize >= 4 && csize <= 0x10000 && cend >= 16 && cend <= (4u << 20)) {
            cptr = stage.orig_code + cend;
            stage.constants = cptr;
            stage.constants_size = (csize + 3) & ~3u;"""
    s = s.replace(a, b, 1)
    a2 = "            p->stages[k].code = snap;\n"
    if s.count(a2) != 1: return None
    s = s.replace(a2, "            p->stages[k].orig_code = stages[k].code;\n" + a2, 1)
    s = s.replace('puntero %#llx, %u bytes (control[0x700] u64, tamano en control[0x3c])', 'direccion %#llx = codigo original + control[0x40], %u bytes (control[0x3c])')
    return s
edit("runtime/src/nnsdk/nvn/program.cpp", nvn2_c1_orig_cpp, "program.cpp: c1 NVN2 = codigo original + control[0x40] (P3R)")

def nvn2_cb_pointer(s):
    if "p3r_ptr_range" in s: return s
    fn = """            auto p3r_ptr_range = [&](int st, const Resource& rr) -> BufferRange {
                // P3R: SSBO cuya direccion esta en un uniform buffer del juego (cb_slot = banco, p.ej. c16+0x40)
                BufferRange out{};
                const int ui = static_cast<int>(rr.cbuf_index) - static_cast<int>(kUniformBankBase);
                if (ui < 0 || ui >= kMaxUniforms) return out;
                const BufferRange& u = st_.bindings[st].uniforms[ui];
                uint64_t ptr = 0, start = 0, psize = 0;
                const bool ok = u.address && (!u.size || u.size >= rr.cbuf_offset + 8) &&
                                safe_read(&ptr, reinterpret_cast<const void*>(u.address + rr.cbuf_offset), 8) && ptr &&
                                pool_range(ptr, &start, &psize);
                if (ok) {
                    out.address = ptr;
                    out.size = std::min<uint64_t>(start + psize - ptr, 1u << 20) & ~uint64_t{3};
                }
                static int logged = 0;
                if (nvn::first_times(logged, 16))
                    NVN_LOG("puntero P3R c%u+0x%x = %#llx -> %s (%llu bytes)\\n", rr.cbuf_index, rr.cbuf_offset,
                            static_cast<unsigned long long>(ptr), ok ? "enlazado" : "SIN POOL",
                            static_cast<unsigned long long>(out.size));
                return out;
            };
"""
    # 1) antes del pase: espejo de estos buffers, como los SSBO de c0
    a = """            if (r.kind != Resource::StorageBuffer || r.is_written || r.cbuf_index != 0 || r.cbuf_offset < base ||
                r.cbuf_offset >= base + 16 * kMaxStorage)
                continue;
            const BufferRange& range = st_.bindings[s].storage[(r.cbuf_offset - base) / 16];
            VkDeviceSize off = 0;"""
    b = fn + """            const bool p3r = st_.stages[s]->shader.nvn2 && r.kind == Resource::StorageBuffer && r.cbuf_index != 0 &&
                             r.cbuf_index != nvnshader::kXfbBank;
            if (!p3r && (r.kind != Resource::StorageBuffer || r.is_written || r.cbuf_index != 0 || r.cbuf_offset < base ||
                         r.cbuf_offset >= base + 16 * kMaxStorage))
                continue;
            const BufferRange range = p3r ? p3r_ptr_range(s, r) : st_.bindings[s].storage[(r.cbuf_offset - base) / 16];
            VkDeviceSize off = 0;"""
    if s.count(a) != 1: return None
    s = s.replace(a, b, 1)
    # 2) al escribir los descriptores
    a2 = """                if (r.cbuf_index == nvnshader::kXfbBank) range = xfb_range_;  // transform feedback emulado (setup_xfb)
                if (r.is_written && range.address) {"""
    b2 = """                if (r.cbuf_index == nvnshader::kXfbBank) range = xfb_range_;  // transform feedback emulado (setup_xfb)
""" + fn.replace("\n            ", "\n                ") + """                if (st_.stages[s]->shader.nvn2 && r.cbuf_index != 0 && r.cbuf_index != nvnshader::kXfbBank)
                    range = p3r_ptr_range(s, r);
                if (r.is_written && range.address) {"""
    if s.count(a2) != 1: return None
    return s.replace(a2, b2, 1)
edit("runtime/src/nnsdk/nvn/executor.cpp", nvn2_cb_pointer, "executor.cpp: SSBO con la direccion en un uniform buffer (c16+0x40, P3R)")

def crash_diag_pipeline(s):
    if "crea pipeline P3R" in s: return s
    a = """    VkResult created;
    {
        LoadTimer timer(*this, kLdPipeline);
        std::shared_lock cache_lock(pipeline_cache_lock_);
        created = make_graphics_pipeline(key, modules, inputs, l.pipeline, rp, pipeline_cache_, p);
    }
"""
    if s.count(a) != 1: return None
    b = """    // Crash en el compilador de Mali: la ultima linea "crea" sin su "creada" dice que shaders fueron
    static int p3r_np = 0;
    const int p3r_n = ++p3r_np;
    auto p3r_print = [&](Stage st) {
        const ProgramStage* ps = st_.stages[static_cast<int>(st)];
        return static_cast<unsigned long long>(ps ? ps->print : 0);
    };
    if (p3r_n <= 3000)
        NVN_LOG("crea pipeline P3R #%d vs %016llx gs %016llx ps %016llx, %u colores%s\\n", p3r_n, p3r_print(Stage::Vertex),
                p3r_print(Stage::Geometry), p3r_print(Stage::Fragment), rp_color_count_, rp_depth_ != VK_FORMAT_UNDEFINED ? " +z" : "");
""" + a + """    if (p3r_n <= 3000) NVN_LOG("creada pipeline P3R #%d (%d)\\n", p3r_n, static_cast<int>(created));
"""
    s = s.replace(a, b, 1)
    a2 = """            std::shared_lock cache_lock(pipeline_cache_lock_);
            r = make_graphics_pipeline(job.rec.key, modules, job.inputs, job.layout, job.rp, pipeline_cache_, p);
"""
    if s.count(a2) != 1: return None
    b2 = """            std::shared_lock cache_lock(pipeline_cache_lock_);
            static std::atomic<int> p3r_bg{0};
            const int p3r_b = ++p3r_bg;
            if (p3r_b <= 1000) NVN_LOG("crea pipeline P3R en 2o plano #%d\\n", p3r_b);
            r = make_graphics_pipeline(job.rec.key, modules, job.inputs, job.layout, job.rp, pipeline_cache_, p);
            if (p3r_b <= 1000) NVN_LOG("creada pipeline P3R en 2o plano #%d (%d)\\n", p3r_b, static_cast<int>(r));
"""
    return s.replace(a2, b2, 1)
edit("runtime/src/nnsdk/nvn/executor.cpp", crash_diag_pipeline, "executor.cpp: log antes y despues de crear cada pipeline (crash Mali, P3R)")

def crash_diag_draw(s):
    if "draw G P3R" in s: return s
    a = "    VkPipeline p = pipeline(d, rp_, l, rp_color_count_, rp_samples_);\n"
    if s.count(a) != 1: return None
    b = a + """    if (rp_color_count_ >= 6) {  // primeros draws de la escena 3D (G-buffer), donde cae el driver
        static int p3r_g = 0;
        if (++p3r_g <= 300) {
            const ProgramStage* pv = st_.stages[static_cast<int>(Stage::Vertex)];
            const ProgramStage* pf = st_.stages[static_cast<int>(Stage::Fragment)];
            NVN_LOG("draw G P3R #%d vs %016llx ps %016llx count %d instancias %d indices %d indirecto %d pipeline %s\\n", p3r_g,
                    static_cast<unsigned long long>(pv ? pv->print : 0), static_cast<unsigned long long>(pf ? pf->print : 0),
                    static_cast<int>(d.count), static_cast<int>(d.instances), static_cast<int>(d.index_type),
                    static_cast<int>(d.indirect != 0), p ? "si" : "no");
        }
    }
"""
    return s.replace(a, b, 1)
edit("runtime/src/nnsdk/nvn/executor.cpp", crash_diag_draw, "executor.cpp: log de los draws del G-buffer (crash Mali, P3R)")

# Mali cae (SIGSEGV en el driver) al crear la primera pipeline solo de profundidad (vertex sin fragment): se le da un
# fragment vacío. Y si aun así una pipeline tira el driver, la siguiente ejecución la salta (p3r_pipeline_lewati.txt).
def depth_only_fs(s):
    if "p3r_empty_fs" in s: return s
    head = "VkResult make_graphics_pipeline(const PipelineKey& key, const VkShaderModule* modules, uint64_t vs_inputs,"
    a = "    pi.stageCount = static_cast<uint32_t>(stages.size());\n    pi.pStages = stages.data();\n    pi.pVertexInputState = &vi;\n"
    if s.count(head) < 1 or s.count(a) != 1: return None
    fn = """VkShaderModule p3r_empty_fs() {  // void main(){}
    static const VkShaderModule m = [] {
        static const uint32_t code[] = {0x7230203,0x10000,0x8000b,0x6,0x0,0x20011,0x1,0x6000b,0x1,0x4c534c47,0x6474732e,
            0x3035342e,0x0,0x3000e,0x0,0x1,0x5000f,0x4,0x4,0x6e69616d,0x0,0x30010,0x4,0x7,0x30003,0x2,0x1c2,0x40005,0x4,
            0x6e69616d,0x0,0x20013,0x2,0x30021,0x3,0x2,0x50036,0x2,0x4,0x0,0x3,0x200f8,0x5,0x100fd,0x10038};
        VkShaderModuleCreateInfo ci{VK_STRUCTURE_TYPE_SHADER_MODULE_CREATE_INFO};
        ci.codeSize = sizeof code;
        ci.pCode = code;
        VkShaderModule out = VK_NULL_HANDLE;
        if (vkCreateShaderModule(vk()->device, &ci, nullptr, &out) != VK_SUCCESS) out = VK_NULL_HANDLE;
        return out;
    }();
    return m;
}

"""
    s = s.replace(head, fn + head, 1)
    b = """    bool p3r_vertex = false, p3r_fragment = false;
    for (const auto& si : stages) {
        p3r_vertex |= si.stage == VK_SHADER_STAGE_VERTEX_BIT;
        p3r_fragment |= si.stage == VK_SHADER_STAGE_FRAGMENT_BIT;
    }
    if (p3r_vertex && !p3r_fragment && p3r_empty_fs()) {
        VkPipelineShaderStageCreateInfo si{VK_STRUCTURE_TYPE_PIPELINE_SHADER_STAGE_CREATE_INFO};
        si.stage = VK_SHADER_STAGE_FRAGMENT_BIT;
        si.module = p3r_empty_fs();
        si.pName = "main";
        stages.push_back(si);
    }
"""
    return s.replace(a, b + a, 1)
edit("runtime/src/nnsdk/nvn/executor.cpp", depth_only_fs, "executor.cpp: fragment vacio en las pipelines solo de profundidad (crash Mali, P3R)")

def skip_crashing_pipeline(s):
    if "p3r_pipeline_lewati" in s: return s
    a = "        created = make_graphics_pipeline(key, modules, inputs, l.pipeline, rp, pipeline_cache_, p);\n"
    if s.count(a) != 1: return None
    b = """        static const std::string p3r_dir = [] {
            const char* d = getenv("NIER_DATA");
            return std::string(d && *d ? d : "/storage/emulated/0/P3R_Extracted") + "/";
        }();
        static std::set<std::string> p3r_skip = [] {
            std::set<std::string> out;
            char line[128];
            const std::string list = p3r_dir + "p3r_pipeline_lewati2.txt", pending = p3r_dir + "p3r_pipeline_pending2.txt";
            if (FILE* f = fopen(pending.c_str(), "r")) {  // la ejecución anterior murió creando esta
                if (fgets(line, sizeof line, f))
                    if (FILE* o = fopen(list.c_str(), "a")) { fputs(line, o); fclose(o); }
                fclose(f);
                unlink(pending.c_str());
            }
            if (FILE* f = fopen(list.c_str(), "r")) {
                while (fgets(line, sizeof line, f)) out.insert(line);
                fclose(f);
            }
            return out;
        }();
        char p3r_id[128];
        snprintf(p3r_id, sizeof p3r_id, "%016llx %016llx %016llx %u\\n", p3r_print(Stage::Vertex), p3r_print(Stage::Geometry),
                 p3r_print(Stage::Fragment), static_cast<unsigned>(rp_color_count_));
        if (p3r_skip.count(p3r_id)) {
            NVN_LOG("pipeline P3R #%d DILEWATI (dulu membuat driver crash): %s", p3r_n, p3r_id);
            created = VK_ERROR_UNKNOWN;
        } else {
            const std::string pending = p3r_dir + "p3r_pipeline_pending2.txt";
            if (FILE* f = fopen(pending.c_str(), "w")) { fputs(p3r_id, f); fclose(f); }
            created = make_graphics_pipeline(key, modules, inputs, l.pipeline, rp, pipeline_cache_, p);
            unlink(pending.c_str());
        }
"""
    return s.replace(a, b, 1)
edit("runtime/src/nnsdk/nvn/executor.cpp", skip_crashing_pipeline, "executor.cpp: saltar la pipeline que tiro el driver la vez anterior (P3R)")
if fail:
    print("\n".join("FAIL " + f for f in fail)); sys.exit(1)

# Diagnostico: que draws se saltan (una vez por combinacion de shaders) y cuanta memoria usa el proceso.
def log_skipped_draws(s):
    if "draw dilewati" in s: return s
    a = "    const uint64_t p3r_sk0 = skipped_draws_;\n"
    if s.count(a) != 1: return None
    b = a + """    struct P3rSkipLog {
        std::function<void()> f;
        ~P3rSkipLog() { f(); }
    } p3r_skip_log{[&] {
        if (skipped_draws_ == p3r_sk0) return;
        static std::set<std::string> seen;
        if (seen.size() >= 300) return;
        std::string id;
        const Stage kinds[] = {Stage::Vertex, Stage::Geometry, Stage::Fragment};
        const char* names[] = {"vs", "gs", "ps"};
        for (int k = 0; k < 3; k++) {
            const ProgramStage* p = st_.stages[static_cast<int>(kinds[k])];
            char t[48];
            snprintf(t, sizeof t, " %s=%016llx%s", names[k], p ? static_cast<unsigned long long>(p->print) : 0ull,
                     p && !p->module ? "(tanpa modul)" : "");
            id += t;
        }
        if (seen.insert(id).second)
            NVN_LOG("draw dilewati (frame %llu, %d warna):%s\\n", static_cast<unsigned long long>(frame_),
                    static_cast<int>(st_.rt.count), id.c_str());
    }};
"""
    return s.replace(a, b, 1)
edit("runtime/src/nnsdk/nvn/executor.cpp", log_skipped_draws, "executor.cpp: apuntar que draws se saltan (P3R)")

def log_process_memory(s):
    if "memori proses" in s: return s
    a = '        if (slowest_ns) NVN_LOG("ritmo: el env'
    i = s.find(a)
    if i < 0 or s.count(a) != 1: return None
    b = """        {
            long rss = 0, swap = 0, avail = 0;
            char line[128];
            if (FILE* f = fopen("/proc/self/status", "r")) {
                while (fgets(line, sizeof line, f)) {
                    sscanf(line, "VmRSS: %ld", &rss);
                    sscanf(line, "VmSwap: %ld", &swap);
                }
                fclose(f);
            }
            if (FILE* f = fopen("/proc/meminfo", "r")) {
                while (fgets(line, sizeof line, f)) sscanf(line, "MemAvailable: %ld", &avail);
                fclose(f);
            }
            NVN_LOG("memori proses: RAM %ld MB, swap %ld MB, sisa di HP %ld MB\\n", rss / 1024, swap / 1024, avail / 1024);
        }
"""
    return s[:i] + b + s[i:]
edit("runtime/src/nnsdk/nvn/window.cpp", log_process_memory, "window.cpp: memoria del proceso junto al ritmo (P3R)")
if fail:
    print("\n".join("FAIL " + f for f in fail)); sys.exit(1)

# Ahorro de RAM: en GPU sin BC (Mali) las BC se descomprimen a RGBA (4-8x). Las grandes se crean sin su mip mayor
# (1/4 de la memoria). <datos>/tekstur_penuh: resolucion completa.
def rep(s, a, b, n=1):
    return s.replace(a, b) if s.count(a) == n else None

def texture_skip_field(s):
    if "uint8_t skip = 0;" in s: return s
    a = "    uint8_t scale = 1;\n"
    return rep(s, a, a + "    uint8_t skip = 0;  // mips mayores que la imagen de Vulkan no tiene (ahorro de RAM, P3R)\n")
edit("runtime/src/nnsdk/nvn/objects.h", texture_skip_field, "objects.h: Texture::skip")

def texture_skip(s):
    if "t.skip" in s: return s
    def step(a, b, n=1):
        nonlocal s
        r = rep(s, a, b, n) if s is not None else None
        if r is None: print("texture_skip: no encaja:", a.strip()[:80])
        s = r
    # crear la imagen
    a = "    ii.mipLevels = std::max(t.desc.levels, 1);\n"
    step(a, a + """    t.skip = 0;
    if (f->bc && (target == kTarget2D || target == kTarget2DArray || cube) && t.desc.levels > 1 && t.desc.samples <= 1 &&
        std::max(t.desc.width, t.desc.height) >= 1024 && !NVN_FLAG("tekstur_penuh")) {
        t.skip = 1;
        ii.extent.width = std::max(ii.extent.width >> 1, 1u);
        ii.extent.height = std::max(ii.extent.height >> 1, 1u);
        ii.mipLevels -= 1;
        static int skipped = 0;
        if (++skipped == 1 || skipped % 100 == 0) NVN_LOG("hemat RAM: %d tekstur BC dibuat tanpa mip terbesar\\n", skipped);
    }
""")
    # subida completa
    a = "            const LevelLayout& lv = L.levels[level];\n            const size_t linear_size"
    step(a, "            if (level < t.skip) continue;\n" + a)
    step("r.imageSubresource = {t.aspect & ~VK_IMAGE_ASPECT_STENCIL_BIT, level, layer, 1};",
         "r.imageSubresource = {t.aspect & ~VK_IMAGE_ASPECT_STENCIL_BIT, level - t.skip, layer, 1};")
    # escrituras sueltas (WriteTexels)
    step("        if (w.level >= L.levels.size() || w.level >= static_cast<uint32_t>(std::max(t.desc.levels, 1))) continue;\n",
         "        if (w.level < t.skip || w.level >= L.levels.size() || w.level >= static_cast<uint32_t>(std::max(t.desc.levels, 1))) continue;\n")
    step("r.imageSubresource = {aspect, w.level, w.layer + k, 1};", "r.imageSubresource = {aspect, w.level - t.skip, w.layer + k, 1};")
    # vistas
    a = "    uint32_t base_layer = (v.flags & kViewLayers) ? v.base_layer : 0;\n    uint32_t layers = (v.flags & kViewLayers)"
    step(a, """    if (t.skip) {
        const uint32_t end = base_level + levels;
        base_level = base_level > t.skip ? base_level - t.skip : 0;
        levels = end > t.skip + base_level ? end - t.skip - base_level : 1;
    }
""" + a)
    # copias entre texturas (streaming de mips)
    step("Box out{{t.aspect, level(v), layer(v), 1},", "Box out{{t.aspect, level(v) >= t.skip ? level(v) - t.skip : 0, layer(v), 1},")
    a = "    const Box sb = box(*c.src, c.src_view, c.src_region), db = box(*c.dst, c.dst_view, c.dst_region);\n"
    step(a, "    if (level(c.src_view) < c.src->skip || level(c.dst_view) < c.dst->skip) return;  // mip que no existe\n" + a)
    # lectura a buffer
    a = "rc.imageSubresource = {VK_IMAGE_ASPECT_COLOR_BIT, r.level, r.layer,"
    i = s.find("    VkBufferImageCopy rc{};\n") if s is not None else -1
    if i < 0: return None
    s = s[:i] + "    if (r.level < t.skip) return false;\n" + s[i:]
    step(a, "rc.imageSubresource = {VK_IMAGE_ASPECT_COLOR_BIT, r.level - t.skip, r.layer,")
    return s
edit("runtime/src/nnsdk/nvn/executor.cpp", texture_skip, "executor.cpp: texturas BC grandes sin el mip mayor (P3R)")
if fail:
    print("\n".join("FAIL " + f for f in fail)); sys.exit(1)

# Diagnostico de RAM: que texturas ocupan la memoria (creadas, por formato y tamano), junto a "imagenes creadas".
def log_texture_breakdown(s):
    if "rincian tekstur" in s: return s
    a = "    if (++allocations_ % 500 == 0)\n"
    if s.count(a) != 1: return None
    b = """    {
        static std::map<std::string, std::pair<int, uint64_t>> made;
        char key[96];
        snprintf(key, sizeof key, "fmt 0x%x %dx%d lapis %u mip %u%s", t.desc.format, t.desc.width, t.desc.height, t.layers,
                 ii.mipLevels, f->bc ? " BC" : "");
        auto& e = made[key];
        e.first++;
        e.second += req.size;
        if ((allocations_ + 1) % 250 == 0) {
            std::vector<std::pair<uint64_t, std::string>> top;
            uint64_t bc = 0, total = 0;
            for (const auto& [k, v] : made) {
                top.emplace_back(v.second, k + " x" + std::to_string(v.first));
                total += v.second;
                if (k.find(" BC") != std::string::npos) bc += v.second;
            }
            std::sort(top.rbegin(), top.rend());
            NVN_LOG("rincian tekstur (dibuat): total %llu MB, dari BC %llu MB\\n", static_cast<unsigned long long>(total >> 20),
                    static_cast<unsigned long long>(bc >> 20));
            for (size_t k = 0; k < top.size() && k < 12; k++)
                NVN_LOG("rincian tekstur: %llu MB %s\\n", static_cast<unsigned long long>(top[k].first >> 20), top[k].second.c_str());
        }
    }
"""
    return s.replace(a, b + a, 1)
edit("runtime/src/nnsdk/nvn/executor.cpp", log_texture_breakdown, "executor.cpp: rincian memoria de texturas (P3R)")
if fail:
    print("\n".join("FAIL " + f for f in fail)); sys.exit(1)

# Las BC grandes de UN solo nivel (la mayoria de la memoria: 55 de 2048x2048 = 900 MB) se crean a la mitad y se reducen
# al subirlas. <datos>/tekstur_penuh lo desactiva.
def texture_half_field(s):
    if "uint8_t shrink = 0;" in s: return s
    a = "    uint8_t scale = 1;\n"
    return rep(s, a, a + "    uint8_t shrink = 0;  // imagen a 1/2^shrink del tamano del juego (BC de un nivel, P3R)\n")
edit("runtime/src/nnsdk/nvn/objects.h", texture_half_field, "objects.h: Texture::shrink")

def texture_half(s):
    if "t.shrink" in s: return s
    def step(a, b):
        nonlocal s
        r = rep(s, a, b) if s is not None else None
        if r is None: print("texture_half: no encaja:", a.strip()[:80])
        s = r
    a = "    ii.mipLevels = std::max(t.desc.levels, 1);\n"
    step(a, a + """    t.shrink = 0;
    if (f->bc && (target == kTarget2D || target == kTarget2DArray) && t.desc.levels <= 1 && t.desc.samples <= 1 &&
        std::max(t.desc.width, t.desc.height) >= 1024 && !NVN_FLAG("tekstur_penuh")) {
        t.shrink = 1;
        ii.extent.width = std::max(ii.extent.width >> 1, 1u);
        ii.extent.height = std::max(ii.extent.height >> 1, 1u);
        static int halved = 0;
        if (++halved == 1 || halved % 50 == 0) NVN_LOG("hemat RAM: %d tekstur BC satu mip diperkecil setengah\\n", halved);
    }
""")
    # reduccion 2x (media en RGBA8, muestreo del texel superior izquierdo en el resto)
    a = "void Executor::upload(Texture& t) {\n"
    i = s.find("// Sube los texels que el juego dejó") if s is not None else -1
    if i < 0: i = s.find(a) if s is not None else -1
    if i < 0: return None
    s = s[:i] + """static void p3r_half(const uint8_t* src, size_t w, size_t h, size_t bpp, bool average, uint8_t* dst) {
    const size_t dw = std::max<size_t>(w / 2, 1), dh = std::max<size_t>(h / 2, 1);
    for (size_t y = 0; y < dh; y++) {
        const uint8_t* r0 = src + y * 2 * w * bpp;
        const uint8_t* r1 = r0 + (h > 1 ? w * bpp : 0);
        uint8_t* out = dst + y * dw * bpp;
        for (size_t x = 0; x < dw; x++) {
            const size_t p = x * 2 * bpp, q = p + (w > 1 ? bpp : 0);
            if (average)
                for (size_t k = 0; k < bpp; k++) out[x * bpp + k] = static_cast<uint8_t>((r0[p + k] + r0[q + k] + r1[p + k] + r1[q + k] + 2) / 4);
            else
                memcpy(out + x * bpp, r0 + p, bpp);
        }
    }
}

""" + s[i:]
    # subida completa
    a = """                if (decoded_size > kStagingChunk) {
                    NVN_LOG("nivel BC de %zu bytes decodificado: no cabe en el staging\\n", decoded_size);
                    continue;
                }
                copy_from = staging_->alloc(decoded_size, 16);
                if (!copy_from.data) return;
                bc_decode_blocks(bc, a.data, lv.width_blocks, lv.height_blocks, std::max(lv.depth, 1u), copy_from.data);
            }
"""
    step(a, """                const size_t out_size = t.shrink ? decoded_size / 4 : decoded_size;
                if (out_size > kStagingChunk) {
                    NVN_LOG("nivel BC de %zu bytes decodificado: no cabe en el staging\\n", out_size);
                    continue;
                }
                copy_from = staging_->alloc(out_size, 16);
                if (!copy_from.data) return;
                if (t.shrink) {
                    std::vector<uint8_t> full(decoded_size);
                    bc_decode_blocks(bc, a.data, lv.width_blocks, lv.height_blocks, std::max(lv.depth, 1u), full.data());
                    p3r_half(full.data(), size_t{lv.width_blocks} * L.block_w, size_t{lv.height_blocks} * L.block_h,
                             bc_texel_bytes(bc), bc_texel_bytes(bc) == 4, copy_from.data);
                } else {
                    bc_decode_blocks(bc, a.data, lv.width_blocks, lv.height_blocks, std::max(lv.depth, 1u), copy_from.data);
                }
            }
""")
    step("""            r.bufferRowLength = lv.width_blocks * L.block_w;
            r.bufferImageHeight = lv.height_blocks * L.block_h;
""", """            r.bufferRowLength = (lv.width_blocks * L.block_w) >> t.shrink;
            r.bufferImageHeight = (lv.height_blocks * L.block_h) >> t.shrink;
""")
    step("""            r.imageExtent = {lv.width, lv.height, std::max(lv.depth, 1u)};
            regions.emplace_back""", """            r.imageExtent = {std::max(lv.width >> t.shrink, 1u), std::max(lv.height >> t.shrink, 1u), std::max(lv.depth, 1u)};
            regions.emplace_back""")
    # escrituras sueltas (WriteTexels)
    a = """                if (decoded_size > kStagingChunk) continue;
                copy_from = staging_->alloc(decoded_size, 16);
                if (!copy_from.data) return true;
                bc_decode_blocks(bc, a.data, w.box.width, w.box.height, w.box.depth, copy_from.data);
            }
"""
    step(a, """                const size_t out_size = t.shrink ? decoded_size / 4 : decoded_size;
                if (out_size > kStagingChunk) continue;
                copy_from = staging_->alloc(out_size, 16);
                if (!copy_from.data) return true;
                if (t.shrink) {
                    std::vector<uint8_t> full(decoded_size);
                    bc_decode_blocks(bc, a.data, w.box.width, w.box.height, w.box.depth, full.data());
                    p3r_half(full.data(), size_t{w.box.width} * L.block_w, size_t{w.box.height} * L.block_h * w.box.depth,
                             bc_texel_bytes(bc), bc_texel_bytes(bc) == 4, copy_from.data);
                } else {
                    bc_decode_blocks(bc, a.data, w.box.width, w.box.height, w.box.depth, copy_from.data);
                }
            }
""")
    step("""            r.bufferRowLength = w.box.width * L.block_w;
            r.bufferImageHeight = w.box.height * L.block_h;
""", """            r.bufferRowLength = (w.box.width * L.block_w) >> t.shrink;
            r.bufferImageHeight = (w.box.height * L.block_h) >> t.shrink;
""")
    a = "            note_gpu_work();\n            if (r.imageExtent.width && r.imageExtent.height)\n"
    step(a, """            if (t.shrink) {
                r.imageOffset.x >>= t.shrink;
                r.imageOffset.y >>= t.shrink;
                r.imageExtent.width >>= t.shrink;
                r.imageExtent.height >>= t.shrink;
            }
""" + a)
    # copias entre texturas y lectura
    a = "        return out;\n    };\n    if (level(c.src_view) < c.src->skip"
    step(a, """        out.o0.x >>= t.shrink, out.o1.x >>= t.shrink;
        out.o0.y >>= t.shrink, out.o1.y >>= t.shrink;
""" + a)
    step("bool same_size = c.src_region.width == c.dst_region.width && c.src_region.height == c.dst_region.height;",
         "bool same_size = c.src_region.width == c.dst_region.width && c.src_region.height == c.dst_region.height &&\n"
         "                     c.src->shrink == c.dst->shrink;")
    step("    if (r.level < t.skip) return false;\n", "    if (r.level < t.skip || t.shrink) return false;\n")
    return s
edit("runtime/src/nnsdk/nvn/executor.cpp", texture_half, "executor.cpp: BC grandes de un nivel a la mitad (P3R)")
if fail:
    print("\n".join("FAIL " + f for f in fail)); sys.exit(1)


# Diagnostico: rangkuman setiap 60 frame - draw/dispatch yang dilewati (baris alasan di executor.cpp) dan draw yang
# jalan padahal salah satu shader programnya hilang.
def skip_report(s):
    if "rangkuman lewati" in s: return s
    a = "    uint64_t draws_ = 0, skipped_draws_ = 0, dispatches_ = 0, gpu_dispatches_ = 0;\n"
    s = rep(s, a, a + """    int p3r_why_ = 0;                       // P3R: baris tempat draw ini dilewati
    std::string p3r_missing_;               // P3R: shader grafis tanpa modul di program yang terikat
    uint64_t p3r_missing_cs_ = 0;           // P3R: sama, untuk compute
    std::map<std::string, uint32_t> p3r_tally_;
    uint64_t p3r_tally_frame_ = 0;
""")
    if s is None: return None
    # setiap tempat yang melewati draw mencatat barisnya
    s = re.sub(r"(?m)^([ \t]*)skipped_draws_\+\+;", r"\1p3r_why_ = __LINE__, skipped_draws_++;", s)
    s = rep(s, "        g_drop_stats.draws_skipped.fetch_add(1, std::memory_order_relaxed);\n        return;\n    }\n    if (!vs) {",
            "        g_drop_stats.draws_skipped.fetch_add(1, std::memory_order_relaxed);\n        p3r_why_ = __LINE__;\n        return;\n    }\n    if (!vs) {")
    if s is None: return None
    a = "                if (pending) st_.pending_bits |= static_cast<uint8_t>(v.stages & 0x3f);\n"
    s = rep(s, a, a + """                if (v.stages & 0x1f) p3r_missing_.clear();
                if (v.stages & 32) p3r_missing_cs_ = 0;
                if (v.program)
                    for (ProgramStage& ps : v.program->stages) {
                        if (ps.module != VK_NULL_HANDLE) continue;
                        char t[24];
                        snprintf(t, sizeof t, " %016llx", static_cast<unsigned long long>(ps.print));
                        if (v.stages & 0x1f) p3r_missing_ += t;
                        if (v.stages & 32) p3r_missing_cs_ = ps.print ? ps.print : 1;
                    }
""")
    if s is None: return None
    i = s.find("    } p3r_skip_log{[&] {\n")
    j = s.find("    }};\n", i)
    if i < 0 or j < 0: return None
    body = """    } p3r_skip_log{[&] {
        if ((p3r_why_ || !p3r_missing_.empty()) && p3r_tally_.size() < 600) {
            std::string id = p3r_why_ ? "dilewati L" + std::to_string(p3r_why_) : std::string("jalan tanpa shader");
            const Stage kinds[] = {Stage::Vertex, Stage::Geometry, Stage::Fragment};
            const char* names[] = {"vs", "gs", "ps"};
            for (int k = 0; k < 3; k++) {
                const ProgramStage* p = st_.stages[static_cast<int>(kinds[k])];
                char t[32];
                snprintf(t, sizeof t, " %s=%016llx", names[k], p ? static_cast<unsigned long long>(p->print) : 0ull);
                id += t;
            }
            if (!p3r_missing_.empty()) id += " hilang:" + p3r_missing_;
            const Texture* c0 = st_.rt.count > 0 ? st_.rt.colors[0] : nullptr;
            char r[64];
            snprintf(r, sizeof r, " rt=%ux%u warna=%d", c0 ? c0->desc.width : 0, c0 ? c0->desc.height : 0,
                     static_cast<int>(st_.rt.count));
            p3r_tally_[id + r]++;
        }
        if (frame_ < p3r_tally_frame_ + 60) return;
        std::vector<std::pair<uint32_t, std::string>> top;
        for (const auto& e : p3r_tally_) top.emplace_back(e.second, e.first);
        std::sort(top.rbegin(), top.rend());
        NVN_LOG("rangkuman lewati: frame %llu-%llu, %zu jenis\\n", static_cast<unsigned long long>(p3r_tally_frame_),
                static_cast<unsigned long long>(frame_), top.size());
        for (size_t k = 0; k < top.size() && k < 60; k++)
            NVN_LOG("rangkuman lewati:   %u x %s\\n", top[k].first, top[k].second.c_str());
        p3r_tally_.clear();
        p3r_tally_frame_ = frame_;
"""
    s = s[:i] + body + s[j:]
    s = rep(s, "    const uint64_t p3r_sk0 = skipped_draws_;\n", "    const uint64_t p3r_sk0 = skipped_draws_;\n    p3r_why_ = 0;\n")
    if s is None: return None
    return rep(s, "    ProgramStage* cs = st_.compute;\n    uint32_t x = v.x, y = v.y, z = v.z;\n",
               """    ProgramStage* cs = st_.compute;
    if (!cs && p3r_tally_.size() < 600) {
        char t[64];
        snprintf(t, sizeof t, "dispatch tanpa compute cs=%016llx", static_cast<unsigned long long>(p3r_missing_cs_));
        p3r_tally_[t]++;
    }
    uint32_t x = v.x, y = v.y, z = v.z;
""")
edit("runtime/src/nnsdk/nvn/executor.cpp", skip_report, "executor.cpp: rangkuman draw yang dilewati (P3R)")
if fail:
    print("\n".join("FAIL " + f for f in fail)); sys.exit(1)
