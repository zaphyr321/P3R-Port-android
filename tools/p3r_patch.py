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

if fail:
    print("\n".join("FAIL " + f for f in fail)); sys.exit(1)
