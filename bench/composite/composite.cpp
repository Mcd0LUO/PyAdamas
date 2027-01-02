#include <algorithm>
#include <array>
#include <cstdint>
#include <cstdio>
#include <string>
#include <vector>

static uint32_t numeric_kernel(long long n, uint32_t acc) {
    uint32_t h = acc;
    uint64_t x = 1234567ULL;
    double f = 0.0;
    for (long long i = 0; i < n; i++) {
        x = (x * 1103515245ULL + 12345ULL) & 0x7fffffffULL;
        unsigned m = (unsigned)(x & 3ULL);
        if (m == 0) {
            h ^= (uint32_t)(x >> 2);
        } else if (m == 1) {
            h += (uint32_t)x;
        } else {
            h = h * 3u + (uint32_t)(x & 65535ULL);
        }
        f = f + 1.0 / (double)((i & 1023) + 1);
    }
    return h ^ (uint32_t)(uint64_t)(f * 1000.0);
}

static uint32_t sort_kernel(int rounds, uint32_t acc) {
    uint32_t h = acc;
    for (int seed = 0; seed < rounds; seed++) {
        std::vector<std::array<long long, 3>> rows;
        rows.reserve(500);
        long long x = seed;
        for (int i = 0; i < 500; i++) {
            x = (x * 1103515245LL + 12345LL) % 2147483648LL;
            long long a = x % 1000;
            x = (x * 1103515245LL + 12345LL) % 2147483648LL;
            long long b = x % 1000;
            rows.push_back({a, b, a + b});
        }
        std::sort(rows.begin(), rows.end());
        for (int i = 0; i < 500; i++) {
            h = (uint32_t)((uint64_t)h * 31u + (uint64_t)rows[i][0] * 1000003u +
                           (uint64_t)rows[i][1] * 1009u + (uint64_t)rows[i][2]);
        }
    }
    return h;
}

static uint32_t string_kernel(int rounds, uint32_t acc) {
    uint32_t h = acc;
    long long total_len = 0;
    for (int seed = 0; seed < rounds; seed++) {
        long long x = seed;
        std::vector<std::string> parts;
        parts.reserve(60);
        for (int i = 0; i < 60; i++) {
            x = (x * 1103515245LL + 12345LL) % 2147483648LL;
            parts.push_back(std::to_string(x % 10));
        }
        std::string line;
        for (const std::string& part : parts) line += part;
        std::vector<std::string> transformed_parts;
        transformed_parts.reserve(line.size());
        for (char ch : line) {
            transformed_parts.push_back(ch == '0' ? "_" : std::string(1, ch));
        }
        std::string transformed;
        for (const std::string& part : transformed_parts) transformed += part;
        total_len += (long long)transformed.size();
        for (unsigned char ch : transformed) h = (h ^ (uint32_t)ch) * 16777619u;
        h = (h ^ 10u) * 16777619u;
    }
    return h ^ (uint32_t)total_len;
}

int main() {
    uint32_t h = numeric_kernel(2000000, 2166136261u);
    h = sort_kernel(1200, h);
    h = string_kernel(60000, h);
    std::printf("%u\n", h);
    return 0;
}
