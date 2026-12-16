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
// P3R: instrucción ilegal dentro de un módulo del juego (main/sdk/subsdk). MRS: se emula (Rt=0). PAC: RETA*->RET,
// BRA*->BR, BLRA*->BLR. Otra: se reescribe a NOP y se sigue. udf (opcode 0x0000xxxx) es un trap deliberado del juego: no se salta (crash normal).
std::atomic<int> g_sigill_total{0};
bool handle_sigill(mcontext_t& mc) {
    const uintptr_t pc = mc.pc;
    const Module* mod = nullptr;
    for (const Module* m : registered_modules())
        if (m && m->contains(pc)) { mod = m; break; }
    if (!mod || (pc & 3)) return false;
    const uint32_t op = *reinterpret_cast<const uint32_t*>(pc);
    static uintptr_t last_pc = 0;
    static int same_pc = 0;
    same_pc = (pc == last_pc) ? same_pc + 1 : 0;
    last_pc = pc;
    const int n = g_sigill_total.fetch_add(1);
    if (n < 200)
        fprintf(stdout, "[sigill] #%d %s+%#llx opcode %08x\n", n, mod->name.c_str(),
                static_cast<unsigned long long>(pc - mod->addr(0)), op);
    if ((op >> 16) == 0 || n >= 100000 || same_pc > 2) return false;  // udf, demasiados, o se repite tras el parche
    if ((op & 0xFFF00000u) == 0xD5300000u) {  // MRS Xt, sysreg
        const unsigned rt = op & 31;
        if (rt != 31) mc.regs[rt] = 0;
        mc.pc = pc + 4;
        return true;
    }
    // Pointer authentication (ARMv8.3) sin soporte en este CPU: los hints (PACIASP, BTI...) ya son NOP, pero las
    // variantes que no son hint dan SIGILL. Sin firmar los punteros, la versión sin autenticar es equivalente.
    uint32_t repl = 0xd503201f;  // NOP (PAC*/AUT*/XPAC*: el puntero no está firmado, Xd queda igual)
    const uint32_t rn = (op >> 5) & 31;
    if (op == 0xd65f0bffu || op == 0xd65f0fffu) repl = 0xd65f03c0u;  // RETAA/RETAB -> RET
    else if ((op & 0xfffffc1fu) == 0xd61f081fu || (op & 0xfffffc1fu) == 0xd61f0c1fu || (op & 0xfffff800u) == 0xd71f0800u)
        repl = 0xd61f0000u | (rn << 5);  // BRAAZ/BRABZ/BRAA/BRAB -> BR Rn
    else if ((op & 0xfffffc1fu) == 0xd63f081fu || (op & 0xfffffc1fu) == 0xd63f0c1fu || (op & 0xfffff800u) == 0xd73f0800u)
        repl = 0xd63f0000u | (rn << 5);  // BLRAAZ/BLRABZ/BLRAA/BLRAB -> BLR Rn
    void* page = reinterpret_cast<void*>(pc & ~uintptr_t{0xFFF});
    if (mprotect(page, 4096, PROT_READ | PROT_WRITE | PROT_EXEC) != 0) return false;
    *reinterpret_cast<uint32_t*>(pc) = repl;
    __builtin___clear_cache(reinterpret_cast<char*>(pc), reinterpret_cast<char*>(pc + 4));
    mprotect(page, 4096, PROT_READ | PROT_EXEC);
    return true;  // se reanuda en el mismo pc, ya NOP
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

if fail:
    print("\n".join("FAIL " + f for f in fail)); sys.exit(1)
