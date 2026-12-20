// SPDX-License-Identifier: GPL-3.0-or-later
// P3R (NVN2): SPIR-V ya traducido fuera (tools/sm86/p3r_batch.py) en zips <datos>/p3r_spirv*.zip o en <datos>/spirv/.
// Cada shader son dos ficheros: sh_<huella>.spv y sh_<huella>.json (stage + reflexión del traductor sm86). La huella es el
// FNV-1a de 64 bits de los bytes del código (los mismos que vuelca nvnProgramSetShaders a <datos>/shaders/sh_<huella>.code).
#pragma once
#include <cstddef>
#include <cstdint>
#include <string>

namespace nvnshader {
struct Translated;
}

namespace nvn::spvpack {

uint64_t hash_code(const void* code, size_t size);

// Abre los zips y el directorio una vez (idempotente). Devuelve cuántos shaders hay.
size_t init();

// Rellena t (spirv, etapa, recursos, máscaras) con el shader de esa huella. false si no está o no se pudo leer
// (error: el motivo). Seguro entre hilos.
bool fill(uint64_t hash, nvnshader::Translated& t, std::string* error);

// Capa 3: SPIR-V mínimo (VS: posición fija; FS: vacío) si el shader no se pudo resolver. stage_code: palabra de control+0x714.
bool fill_passthrough(uint64_t hash, int stage_code, nvnshader::Translated& t, std::string* error);

}  // namespace nvn::spvpack
