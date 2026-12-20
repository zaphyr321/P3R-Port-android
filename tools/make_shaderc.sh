#!/usr/bin/env bash
# Prepara libshaderc_shared.so (+ libc++_shared.so) del NDK en <proyecto>/extra_libs para el APK. Falla en blando:
# sin ella el juego sigue (la capa 2 del shader 3 en 1 queda desactivada).
set -u
OUT="${1:-extra_libs}"
# el workflow instala el NDK 28.2; ANDROID_NDK_HOME puede apuntar a otro (27.x) sin shaderc
NDK="${ANDROID_HOME:-/usr/local/lib/android/sdk}/ndk/28.2.13676358"
[ -d "$NDK" ] || NDK="${ANDROID_NDK_HOME:-}"
D="$NDK/sources/third_party/shaderc/libs/c++_shared/arm64-v8a"
mkdir -p "$OUT"
echo "NDK: $NDK"; ls "$D" 2>&1 | head
if [ ! -d "$D" ]; then
  echo "buscando shaderc en los NDK instalados:"
  find "${ANDROID_HOME:-/usr/local/lib/android/sdk}/ndk" -iname 'libshaderc*' 2>/dev/null | head
  F=$(find "${ANDROID_HOME:-/usr/local/lib/android/sdk}/ndk/28.2.13676358" -name 'libshaderc.a' -path '*arm64-v8a*' 2>/dev/null | head -1)
  [ -n "$F" ] && D=$(dirname "$F")
fi
if [ -f "$D/libshaderc_shared.so" ]; then
  cp "$D/libshaderc_shared.so" "$OUT/"
elif [ -f "$D/libshaderc.a" ]; then
  CXX="$NDK/toolchains/llvm/prebuilt/linux-x86_64/bin/aarch64-linux-android30-clang++"
  "$CXX" -shared -o "$OUT/libshaderc_shared.so" -Wl,--whole-archive "$D/libshaderc.a" -Wl,--no-whole-archive \
    -Wl,--export-dynamic-symbol='shaderc_*' -static-libstdc++ -llog 2>&1 | tail -5 || true
else
  echo "aviso: el NDK no trae shaderc"; exit 0
fi
if [ -f "$OUT/libshaderc_shared.so" ]; then
  "$NDK/toolchains/llvm/prebuilt/linux-x86_64/bin/llvm-nm" -D --defined-only "$OUT/libshaderc_shared.so" | grep -c " shaderc_compile_into_spv" \
    | sed 's/^/shaderc_compile_into_spv exportado: /'
  ls -la "$OUT"
else
  echo "aviso: no se pudo preparar libshaderc_shared.so"
fi
exit 0
