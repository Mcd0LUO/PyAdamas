#include <cstdint>
#include <iomanip>
#include <iostream>
#include <string>

namespace {
constexpr int N = 780000;
constexpr uint32_t FNV_OFFSET = 2166136261U;
constexpr uint32_t FNV_PRIME = 16777619U;

uint32_t fnvInt(uint32_t h, long long value) {
    const std::string text = std::to_string(value) + "\n";
    for (char ch : text) {
        h ^= static_cast<uint32_t>(static_cast<unsigned char>(ch));
        h *= FNV_PRIME;
    }
    return h;
}

long long fibMemo(int n, long long* memo) {
    if (n < 2) return n;
    if (memo[n] >= 0) return memo[n];
    memo[n] = fibMemo(n - 1, memo) + fibMemo(n - 2, memo);
    return memo[n];
}
}

int main() {
    long long total = 0;
    long long last[26];

    for (int r = 0; r < N; ++r) {
        long long memo[26];
        std::fill(memo, memo + 26, -1LL);
        total += fibMemo(25, memo);
        std::copy(memo, memo + 26, last);
    }

    uint32_t digest = FNV_OFFSET;
    for (int key = 0; key <= 25; ++key) {
        const long long value = (key < 2) ? key : last[key];
        digest = fnvInt(digest, value);
    }

    std::cout << "P36_MEMO\nN=" << N << "\ntotal=" << total
              << "\nmemo_hash=" << std::hex << std::setw(8)
              << std::setfill('0') << digest << "\n\n";
}
