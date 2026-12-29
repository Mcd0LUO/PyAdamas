/* SHA-256 digest and hex wrappers closing runtime/rt_hash.c (2/2 exports). */
#include "rt_internal.h"
#include <stdint.h>
#include <string.h>

extern int64_t kernel_rt_sha256_block(uint32_t* hw, const uint32_t* k, const uint8_t* block);
extern int64_t kernel_rt_sha256_hex(const uint8_t* dig, int64_t n, uint8_t* out, int64_t cap);

#define MARK(fn) extern __typeof__(fn) pilot_##fn __attribute__((alias(#fn)))

static const uint32_t pilot_sha256_k[64] = {
    0x428a2f98u, 0x71374491u, 0xb5c0fbcfu, 0xe9b5dba5u, 0x3956c25bu,
    0x59f111f1u, 0x923f82a4u, 0xab1c5ed5u, 0xd807aa98u, 0x12835b01u,
    0x243185beu, 0x550c7dc3u, 0x72be5d74u, 0x80deb1feu, 0x9bdc06a7u,
    0xc19bf174u, 0xe49b69c1u, 0xefbe4786u, 0x0fc19dc6u, 0x240ca1ccu,
    0x2de92c6fu, 0x4a7484aau, 0x5cb0a9dcu, 0x76f988dau, 0x983e5152u,
    0xa831c66du, 0xb00327c8u, 0xbf597fc7u, 0xc6e00bf3u, 0xd5a79147u,
    0x06ca6351u, 0x14292967u, 0x27b70a85u, 0x2e1b2138u, 0x4d2c6dfcu,
    0x53380d13u, 0x650a7354u, 0x766a0abbu, 0x81c2c92eu, 0x92722c85u,
    0xa2bfe8a1u, 0xa81a664bu, 0xc24b8b70u, 0xc76c51a3u, 0xd192e819u,
    0xd6990624u, 0xf40e3585u, 0x106aa070u, 0x19a4c116u, 0x1e376c08u,
    0x2748774cu, 0x34b0bcb5u, 0x391c0cb3u, 0x4ed8aa4au, 0x5b9cca4fu,
    0x682e6ff3u, 0x748f82eeu, 0x78a5636fu, 0x84c87814u, 0x8cc70208u,
    0x90befffau, 0xa4506cebu, 0xbef9a3f7u, 0xc67178f2u,
};

PyAdamasStr* pa_sha256_digest(PyAdamasStr* data) {
    uint32_t hw[72];
    hw[0] = 0x6a09e667u; hw[1] = 0xbb67ae85u; hw[2] = 0x3c6ef372u; hw[3] = 0xa54ff53au;
    hw[4] = 0x510e527fu; hw[5] = 0x9b05688cu; hw[6] = 0x1f83d9abu; hw[7] = 0x5be0cd19u;
    const uint8_t* p = (const uint8_t*)(data && data->data ? data->data : "");
    int64_t n = data ? data->len : 0;
    uint64_t total_bits = (uint64_t)n * 8;
    int64_t off = 0;
    while (n - off >= 64) {
        (void)kernel_rt_sha256_block(hw, pilot_sha256_k, p + off);
        off += 64;
    }
    uint8_t tail[128];
    int64_t rem = n - off;
    if (rem > 0) memcpy(tail, p + off, (size_t)rem);
    tail[rem] = 0x80;
    int64_t pad = (rem + 1 + 8 <= 64) ? 64 : 128;
    memset(tail + rem + 1, 0, (size_t)(pad - rem - 1));
    for (int i = 0; i < 8; ++i)
        tail[pad - 1 - i] = (uint8_t)(total_bits >> (8 * i));
    (void)kernel_rt_sha256_block(hw, pilot_sha256_k, tail);
    if (pad == 128) (void)kernel_rt_sha256_block(hw, pilot_sha256_k, tail + 64);

    PyAdamasStr* out = str_alloc_raw(32);
    char* d = (char*)out->data;
    for (int i = 0; i < 8; ++i) {
        d[i * 4] = (char)(hw[i] >> 24);
        d[i * 4 + 1] = (char)(hw[i] >> 16);
        d[i * 4 + 2] = (char)(hw[i] >> 8);
        d[i * 4 + 3] = (char)hw[i];
    }
    return str_seal_n(out, 32);
}
MARK(pa_sha256_digest);

PyAdamasStr* pa_sha256_hex(PyAdamasStr* data) {
    PyAdamasStr* dig = pa_sha256_digest(data);
    pa_gc_pin(dig);
    PyAdamasStr* out = str_alloc_raw(64);
    (void)kernel_rt_sha256_hex((const uint8_t*)dig->data, 32, (uint8_t*)out->data, 64);
    str_seal_n(out, 64);
    pa_gc_unpin(dig);
    pa_rc_dec(dig);
    return out;
}
MARK(pa_sha256_hex);
