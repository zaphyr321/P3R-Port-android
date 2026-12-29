// Cek pasti: apakah (control, kode) adalah shader yang memang ada di file game.
// File <data>/sin_verifikasi_shader mematikannya.
#pragma once
#include <algorithm>
#include <atomic>
#include <cstddef>
#include <cstdint>
#include <cstdlib>
#include <cstring>
#include <iterator>
#include <string>
#include <unistd.h>

#include "p3r_kunci_shader.h"

namespace p3rv {
inline std::atomic<uint32_t> cocok{0}, ditolak{0};

struct Sha {
    uint32_t h[8] = {0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a, 0x510e527f, 0x9b05688c, 0x1f83d9ab, 0x5be0cd19};
    void blok(const uint8_t* p) {
        static constexpr uint32_t k[64] = {
            0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4, 0xab1c5ed5,
            0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3, 0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174,
            0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da,
            0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147, 0x06ca6351, 0x14292967,
            0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13, 0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85,
            0xa2bfe8a1, 0xa81a664b, 0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070,
            0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3,
            0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208, 0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2};
        const auto ror = [](uint32_t x, int n) { return (x >> n) | (x << (32 - n)); };
        uint32_t w[64], v[8];
        for (int i = 0; i < 16; i++)
            w[i] = uint32_t(p[4 * i]) << 24 | uint32_t(p[4 * i + 1]) << 16 | uint32_t(p[4 * i + 2]) << 8 | p[4 * i + 3];
        for (int i = 16; i < 64; i++)
            w[i] = w[i - 16] + w[i - 7] + (ror(w[i - 15], 7) ^ ror(w[i - 15], 18) ^ (w[i - 15] >> 3)) +
                   (ror(w[i - 2], 17) ^ ror(w[i - 2], 19) ^ (w[i - 2] >> 10));
        std::memcpy(v, h, sizeof v);
        for (int i = 0; i < 64; i++) {
            const uint32_t t1 = v[7] + (ror(v[4], 6) ^ ror(v[4], 11) ^ ror(v[4], 25)) +
                                ((v[4] & v[5]) ^ (~v[4] & v[6])) + k[i] + w[i];
            const uint32_t t2 = (ror(v[0], 2) ^ ror(v[0], 13) ^ ror(v[0], 22)) +
                                ((v[0] & v[1]) ^ (v[0] & v[2]) ^ (v[1] & v[2]));
            std::memmove(v + 1, v, 7 * sizeof(uint32_t));
            v[4] += t1;
            v[0] = t1 + t2;
        }
        for (int i = 0; i < 8; i++) h[i] += v[i];
    }
};

inline uint64_t kunci(const uint8_t* code, size_t n, const uint8_t* control) {
    uint8_t buf[64];
    std::memcpy(buf, control, 64);
    std::memset(buf + 0x30, 0, 4);
    Sha s;
    s.blok(buf);
    size_t isi = 8;  // sisa control 0x40..0x48
    std::memcpy(buf, control + 0x40, 8);
    for (size_t at = 0; at < n;) {
        const size_t m = std::min(n - at, sizeof buf - isi);
        std::memcpy(buf + isi, code + at, m);
        isi += m;
        at += m;
        if (isi == sizeof buf) {
            s.blok(buf);
            isi = 0;
        }
    }
    const uint64_t bit = (0x48 + uint64_t(n)) * 8;
    buf[isi++] = 0x80;
    if (isi > 56) {
        std::memset(buf + isi, 0, sizeof buf - isi);
        s.blok(buf);
        isi = 0;
    }
    std::memset(buf + isi, 0, 56 - isi);
    for (int i = 0; i < 8; i++) buf[56 + i] = uint8_t(bit >> (56 - 8 * i));
    s.blok(buf);
    return uint64_t(s.h[0]) << 32 | s.h[1];
}

inline bool asli(const uint8_t* code, size_t size, const uint8_t* control) {
    static const bool mati = [] {
        const char* data = std::getenv("NIER_DATA");
        return data && access((std::string(data) + "/sin_verifikasi_shader").c_str(), F_OK) == 0;
    }();
    uint32_t magic = 0, n = 0;
    std::memcpy(&magic, control, 4);
    std::memcpy(&n, control + 0x44, 4);
    if (mati || magic != 0x98761234u) return true;
    if (!n || n > size) return false;
    const bool ada = std::binary_search(std::begin(kKunci), std::end(kKunci), kunci(code, n, control));
    (ada ? cocok : ditolak).fetch_add(1, std::memory_order_relaxed);
    return ada;
}
}  // namespace p3rv
