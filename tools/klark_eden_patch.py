#!/usr/bin/env python3
"""Anade al traductor de klark231/p3r-recomp dos instrucciones SM86 que P3R usa y le faltan.

Uso (despues de tools/setup.sh): klark_eden_patch.py <arbol de p3r-recomp>
- SULD.P bindless (0x998): carga formateada de imagen con el handle en un registro.
- SURED bindless (0x3a0): reduccion atomica sobre imagen sin valor devuelto; sale como SUATOM de Maxwell con destino RZ.
- Lecturas de imagen sin formato: el recompilador las dejaba en cero (Profile sin support_typeless_image_loads);
  ahora leen de verdad si la GPU tiene shaderStorageImageReadWithoutFormat.
Campos segun las tablas SM86 (dim 61..63, mascara 72..75, tamano 73..75, operacion 87..89, handle 64..71).
"""
import pathlib
import sys

p = pathlib.Path(sys.argv[1]) / "third_party/eden/src/shader_recompiler/frontend/ampere/lower_to_maxwell.h"
s = p.read_text(encoding="utf-8")
anchor = "        case 0x99c: {"
if s.count(anchor) != 1:
    sys.exit("FAIL lower_to_maxwell.h: no se encontro el caso 0x99c")
CASES = r"""        case 0x998: { // SULD.P with the image handle in Rc: Maxwell's SULD.P with a bindless register.
            const u32 coordinate = insn.Bits(24, 8), handle = insn.Bits(64, 8);
            const u32 dimension = insn.Bits(61, 3), mask = insn.Bits(72, 4);
            if ((insn.words[2] & ~0xfffU) != 0x001e0000 || !mask || dimension > 5 || insn.Bits(59, 2) || dest == 255 ||
                dest + std::popcount(mask) > reserved_register || coordinate + 3 > reserved_register ||
                handle >= reserved_register)
                return fail(index, "native bindless formatted surface load mode");
            emit(0xeb00000000000000ULL | predicate | dest | (u64{coordinate} << 8) | (u64{mask} << 20) |
                 (u64{dimension} << 33) | (u64{handle} << 39));
            break;
        }
        case 0x3a0: { // SURED with the image handle in Rc: Maxwell's SUATOM.D whose result goes to RZ.
            const u32 coordinate = insn.Bits(24, 8), operand = insn.Bits(32, 8), handle = insn.Bits(64, 8);
            const u32 dimension = insn.Bits(61, 3), size = insn.Bits(73, 3), operation = insn.Bits(87, 3);
            if (dimension > 5 || size > 1 || insn.Bits(59, 2) || coordinate + 3 > reserved_register ||
                operand >= reserved_register || handle >= reserved_register)
                return fail(index, "native bindless surface reduction mode");
            emit(0xea00000000000000ULL | predicate | 255 | (u64{coordinate} << 8) | (u64{operand} << 20) |
                 (u64{operation} << 29) | (u64{dimension} << 33) | (u64{handle} << 39) | (u64{size} << 51) |
                 (u64{1} << 54));
            break;
        }
"""
p.write_text(s.replace(anchor, CASES + anchor), encoding="utf-8")


def sub(path, old, new):
    f = pathlib.Path(sys.argv[1]) / path
    text = f.read_text(encoding="utf-8")
    if text.count(old) != 1:
        sys.exit(f"FAIL {path}: {old!r} aparece {text.count(old)} veces")
    f.write_text(text.replace(old, new), encoding="utf-8")


sub("runtime/recompiler/nvn_shader.h", "namespace nvnshader {\n\nenum class Stage",
    "namespace nvnshader {\n\n// La pone vk.cpp al crear el dispositivo.\ninline bool g_typeless_loads = true;\n\nenum class Stage")
sub("runtime/recompiler/nvn_shader.cpp", "        profile.unified_descriptor_binding = true;\n",
    "        profile.unified_descriptor_binding = true;\n        profile.support_typeless_image_loads = g_typeless_loads;\n")
vk = "runtime/src/nnsdk/nvn/vk.cpp"
sub(vk, '#include "nnsdk/ini.h"\n', '#include "nvn_shader.h"\n#include "nnsdk/ini.h"\n')
sub(vk, "    features.robustBufferAccess = VK_FALSE;\n",
    "    features.robustBufferAccess = VK_FALSE;\n"
    "    nvnshader::g_typeless_loads = features.shaderStorageImageReadWithoutFormat == VK_TRUE;\n"
    "    NVN_LOG(\"shaderStorageImageReadWithoutFormat: %d\\n\", nvnshader::g_typeless_loads ? 1 : 0);\n")
print("klark_eden_patch ok")
