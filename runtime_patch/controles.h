// Controles táctiles en pantalla (overlay): la misma tabla la usa el HUD para dibujarlos (nnsdk/nvn/hud.cpp) y el loader para
// leer los dedos (loader/android_main.cpp). Posiciones como fracción del ancho/alto de la pantalla; r, fracción del alto.
// Se apaga con el fichero <datos>/sin_controles.
#pragma once
#include <cstdint>

namespace ctl {
enum Shape : uint8_t { kLabel, kUp, kDown, kLeft, kRight, kPlus, kStickL, kStickR };
struct Btn {
    const char* label;  // texto (solo letras del HUD) para kLabel
    Shape shape;
    float cx, cy, r;
    uint64_t bit;  // bits de nn::hid::NpadButton; 0 en los sticks
};
constexpr Btn kButtons[] = {
    {"L", kLabel, 0.07f, 0.08f, 0.045f, 1u << 6},   {"ZL", kLabel, 0.07f, 0.20f, 0.045f, 1u << 8},
    {"R", kLabel, 0.93f, 0.08f, 0.045f, 1u << 7},   {"ZR", kLabel, 0.93f, 0.20f, 0.045f, 1u << 9},
    {"-", kLabel, 0.43f, 0.07f, 0.035f, 1u << 11},  {"", kPlus, 0.57f, 0.07f, 0.035f, 1u << 10},
    {"", kUp, 0.15f, 0.36f, 0.045f, 1u << 13},      {"", kDown, 0.15f, 0.56f, 0.045f, 1u << 15},
    {"", kLeft, 0.09f, 0.46f, 0.045f, 1u << 12},    {"", kRight, 0.21f, 0.46f, 0.045f, 1u << 14},
    {"A", kLabel, 0.94f, 0.58f, 0.055f, 1u << 0},   {"B", kLabel, 0.87f, 0.73f, 0.055f, 1u << 1},
    {"X", kLabel, 0.87f, 0.43f, 0.055f, 1u << 2},   {"Y", kLabel, 0.80f, 0.58f, 0.055f, 1u << 3},
    {"", kStickL, 0.14f, 0.83f, 0.10f, 0},          {"", kStickR, 0.66f, 0.83f, 0.10f, 0},
};
constexpr unsigned kCount = sizeof kButtons / sizeof kButtons[0];
}  // namespace ctl
