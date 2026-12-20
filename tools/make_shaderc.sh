#!/usr/bin/env bash
# Compila libshaderc_shared.so (arm64, android-30, STL estática) desde las fuentes de google/shaderc y la deja en <OUT>.
# Falla en blando: sin ella el juego sigue (la capa 2 del shader 3 en 1 queda desactivada).
set -u
OUT="${1:-extra_libs}"
mkdir -p "$OUT"
if ls "$OUT"/libshaderc_shared.so >/dev/null 2>&1; then echo "libshaderc_shared.so ya está (caché)"; exit 0; fi
NDK="${ANDROID_HOME:-/usr/local/lib/android/sdk}/ndk/28.2.13676358"
[ -d "$NDK" ] || { echo "aviso: no hay NDK 28.2"; exit 0; }
W="$(mktemp -d)"
cd "$W" || exit 0
git clone -q --depth 1 --branch v2024.4 https://github.com/google/shaderc.git || { echo "aviso: no se pudo clonar shaderc"; exit 0; }
rev() { python3 -c "import re,sys;print(re.search(r\"'$1': '([0-9a-f]+)'\",open('shaderc/DEPS').read()).group(1))"; }
fetch() {  # nombre url rev destino
  git clone -q "$2" "$4" && git -C "$4" checkout -q "$3" || { echo "aviso: falló $1"; return 1; }
}
fetch glslang https://github.com/KhronosGroup/glslang.git "$(rev glslang_revision)" shaderc/third_party/glslang &&
fetch spirv-tools https://github.com/KhronosGroup/SPIRV-Tools.git "$(rev spirv_tools_revision)" shaderc/third_party/spirv-tools &&
fetch spirv-headers https://github.com/KhronosGroup/SPIRV-Headers.git "$(rev spirv_headers_revision)" shaderc/third_party/spirv-headers || exit 0
mkdir -p shaderc/third_party/spirv-tools/external && ln -sfn "$PWD/shaderc/third_party/spirv-headers" shaderc/third_party/spirv-tools/external/spirv-headers
cmake -S shaderc -B b -G Ninja -DCMAKE_BUILD_TYPE=Release \
  -DCMAKE_TOOLCHAIN_FILE="$NDK/build/cmake/android.toolchain.cmake" -DANDROID_ABI=arm64-v8a -DANDROID_PLATFORM=android-30 -DANDROID_STL=c++_static \
  -DSHADERC_SKIP_TESTS=ON -DSHADERC_SKIP_EXAMPLES=ON -DSHADERC_SKIP_COPYRIGHT_CHECK=ON -DSHADERC_ENABLE_WERROR_COMPILE=OFF \
  -DSHADERC_SKIP_INSTALL=ON -DSPIRV_SKIP_TESTS=ON -DSPIRV_SKIP_EXECUTABLES=ON -DENABLE_GLSLANG_BINARIES=OFF -DENABLE_CTEST=OFF -DGLSLANG_ENABLE_INSTALL=OFF -DSKIP_GLSLANG_INSTALL=ON -DSPIRV_TOOLS_INSTALL_EMACS_MODE=OFF -DSKIP_SPIRV_TOOLS_INSTALL=ON \
  -DSHADERC_THIRD_PARTY_ROOT_DIR="$PWD/shaderc/third_party" > cmake.log 2>&1 || { tail -15 cmake.log; echo "aviso: cmake falló"; exit 0; }
cmake --build b --target shaderc_shared -j"$(nproc)" > build.log 2>&1 || { tail -25 build.log; echo "aviso: build de shaderc falló"; exit 0; }
SO=$(find b -name libshaderc_shared.so | head -1)
[ -n "$SO" ] || { echo "aviso: sin libshaderc_shared.so"; exit 0; }
"$NDK/toolchains/llvm/prebuilt/linux-x86_64/bin/llvm-strip" "$SO" 2>/dev/null
cp "$SO" "$OLDPWD/$OUT/" 2>/dev/null || cp "$SO" "$OUT/"
"$NDK/toolchains/llvm/prebuilt/linux-x86_64/bin/llvm-nm" -D --defined-only "$SO" | grep -c " shaderc_compile_into_spv" | sed 's/^/shaderc_compile_into_spv exportado: /'
"$NDK/toolchains/llvm/prebuilt/linux-x86_64/bin/llvm-readelf" -d "$SO" | grep NEEDED
ls -la "$SO"
exit 0
