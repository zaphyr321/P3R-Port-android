#!/usr/bin/env python3
"""Parche minimo para la APK de prueba de klark231/p3r-recomp en chips sin PAC (Dimensity 7300).

Uso: klark_patch.py <arbol de p3r-recomp>. Mete el manejador de SIGILL de p3r_patch.py (RETAA -> RET, etc.) y deja el
pool de aplicacion como en nuestro port (3285 MB, probado en un telefono de 8 GB) en vez de 9 GB.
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
sub("runtime/src/loader/run.cpp", "? size_t{9} << 30 :", "? size_t{0xCD500000} :")
print("klark_patch ok")
