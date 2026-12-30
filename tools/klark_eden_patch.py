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
# TLD.MS (0xb66, bit 78): fetch dari tekstur multisample di jalur "lower" (yang dipakai runtime). Selalu lewat TLD.B
# Maxwell (bit 50 = multisample): koordinat di 248.., handle di 252, sample di 253. Register Ampere: x,y di Ra dan Ra+1,
# sample di Rb; array: index, x di Ra, Ra+1 lalu y, sample di Rb, Rb+1.
low = "third_party/eden/src/shader_recompiler/frontend/ampere/lower_to_maxwell.h"
sub(low, "                swizzle == ~0U || insn.Bits(76, 5) ||\n                insn.Bits(81, 3) != 7 || insn.Bits(87, 3) != 1 ||\n",
    "                swizzle == ~0U || (insn.Bits(76, 5) & ~4U) ||\n"
    "                (insn.Bits(78, 1) && dimension != 1 && !array) ||\n"
    "                insn.Bits(81, 3) != 7 || insn.Bits(87, 3) != 1 ||\n")
sub(low, "                return fail(index, \"native texel fetch mode or descriptor binding\");\n            }\n            const u32 binding = insn.Bits(54, 5);\n            if (result.required_texture_buffer != ~0U && result.required_texture_buffer != binding) {\n",
    """                return fail(index, "native texel fetch mode or descriptor binding");
            }
            const u32 binding = insn.Bits(54, 5);
            if (insn.Bits(78, 1)) {
                const auto copy = [&](u32 target, u32 source) {
                    emit(0x5c98000000000000ULL | predicate | target | (u64{15} << 39) | (u64{source} << 20));
                };
                if (source_a >= 249 || source_b >= (array ? 254U : 255U))
                    return fail(index, "native multisample texel fetch registers");
                u32 next = 248;
                copy(next++, source_a);
                copy(next++, source_a + 1);
                if (array) copy(next++, source_b);
                copy(253, array ? source_b + 1 : source_b);
                emit(0x4c98000000000000ULL | predicate | 252 | (u64{15} << 39) |
                     (u64{insn.Bits(40, 14)} << 20) | (u64{binding} << 34));
                emit(0xdd00000000000000ULL | predicate | 248 | (u64{248} << 8) | (u64{252} << 20) |
                     (u64{array ? 3U : 2U} << 28) | (u64{mask} << 31) | (u64{1} << 50) | (u64{7} << 51) |
                     (u64{insn.Bits(90, 1)} << 49));
                const u32 count = std::popcount(mask);
                for (u32 component = 0; component < count; ++component)
                    copy(component < 2 ? static_cast<u32>(dest) + component : second_dest + component - 2,
                         248 + component);
                break;
            }
            if (result.required_texture_buffer != ~0U && result.required_texture_buffer != binding) {
""")
# SPIR-V 1.3: variabel Workgroup tidak boleh ada di daftar interface OpEntryPoint (baru boleh sejak 1.4). Tanpa ini 10
# dari 829 shader asli (compute) gagal spirv-val.
ctxf = "third_party/eden/src/shader_recompiler/backend/spirv/spirv_emit_context.cpp"
sub(ctxf, "        interfaces.push_back(variable);\n\n        return std::make_tuple(variable, element_pointer, pointer);\n",
    "        if (profile.supported_spirv >= 0x00010400) {\n            interfaces.push_back(variable);\n        }\n\n"
    "        return std::make_tuple(variable, element_pointer, pointer);\n")
sub(ctxf, "    interfaces.push_back(shared_memory_u32);\n",
    "    if (profile.supported_spirv >= 0x00010400) {\n        interfaces.push_back(shared_memory_u32);\n    }\n")
# Instruksi yang ada di shader asli tapi ditolak (ditemukan dengan menjalankan 1.666 shader asli).
low = "third_party/eden/src/shader_recompiler/frontend/ampere/lower_to_maxwell.h"
# DEPBAR: cuma menunggu operasi async; di terjemahan semuanya sinkron, jadi semua bentuknya boleh.
sub(low, '(scoreboard != 0xd000 && insn.words[1] != 0x800e && !(uses_async_copy && scoreboard == 0x8000)) || insn.words[2]) {',
    '(scoreboard != 0xd000 && scoreboard != 0x900c && insn.words[1] != 0x800e && insn.words[1] != 0x8006 &&\n'
    '                 !(uses_async_copy && scoreboard == 0x8000)) || insn.words[2]) {')
# IMAD.MOV.U32 Rd, RZ, RZ, -c[]: dest = 0 - cbuf.
sub(low, "            if (insn.Bits(24, 8) != 255 || insn.Bits(64, 8) != 255 || insn.words[2] != 0x078e00ff) {\n",
    "            if (opcode == 0x624 && insn.Bits(24, 8) == 255 && insn.Bits(64, 8) == 255 && insn.Bits(62, 2) == 2 &&\n"
    "                (insn.words[2] & ~0x200U) == 0x078e00ff) {\n"
    "                const u32 source = operand(2, false);\n"
    "                emit(base(0x5c10000000000000ULL) | (u64{255} << 8) | (u64{source} << 20) | (u64{1} << 48));\n"
    "                break;\n"
    "            }\n"
    "            if (insn.Bits(24, 8) != 255 || insn.Bits(64, 8) != 255 || insn.words[2] != 0x078e00ff) {\n")
# IMAD Rd, Ra, imm, -Rc (bit 75 = negasi Rc).
sub(low, "            if (insn.words[1] != 48 || insn.words[2] != 0x078e02ff) {\n",
    "            if ((insn.words[2] & ~0x2ffU) == 0x078e0800) {\n"
    "                emit(0x5c10000000000000ULL | predicate | 253 | (u64{255} << 8) |\n"
    "                     (u64{insn.Bits(64, 8)} << 20) | (u64{1} << 48));\n"
    "                multiply_low(insn.Bits(24, 8), insn.words[1], 253, true);\n"
    "                break;\n"
    "            }\n"
    "            if (insn.words[1] != 48 || insn.words[2] != 0x078e02ff) {\n")
# STL.64 (spill dua register sekaligus).
sub(low, "                (insn.words[2] != 0x00100800U && (store || insn.words[2] != 0x00300800U)))\n",
    "                (insn.words[2] != 0x00100800U && !(store && insn.words[2] == 0x00100a00U && !(data & 1)) &&\n"
    "                 (store || insn.words[2] != 0x00300800U)))\n")
sub(low, "                 data | (u64{insn.Bits(24, 8)} << 8) | (u64{insn.Bits(40, 24)} << 20) | (u64{4} << 48));\n",
    "                 data | (u64{insn.Bits(24, 8)} << 8) | (u64{insn.Bits(40, 24)} << 20) |\n"
    "                 (u64{store && insn.words[2] == 0x00100a00U ? 5U : 4U} << 48));\n")
print("klark_eden_patch ok")
