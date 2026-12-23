#include <cstdint>
#include <iomanip>
#include <iostream>
#include <string>
#include <vector>

namespace {
constexpr int N = 264000;
constexpr int LENGTH = 60;
constexpr int64_t MOD = 1LL << 31;
constexpr uint32_t FNV_OFFSET = 2166136261U;
constexpr uint32_t FNV_PRIME = 16777619U;

uint32_t fnvText(uint32_t h, const std::string& text) {
    for (char ch : text) {
        h ^= static_cast<uint32_t>(static_cast<unsigned char>(ch));
        h *= FNV_PRIME;
    }
    return h;
}
}

int main() {
    long long totalLength = 0;
    uint32_t contentHash = FNV_OFFSET;
    std::string lastLine;

    for (long long seed = 0; seed < N; ++seed) {
        long long x = seed;
        std::vector<std::string> parts;
        parts.reserve(LENGTH);
        for (int i = 0; i < LENGTH; ++i) {
            x = (x * 1103515245LL + 12345LL) % MOD;
            parts.push_back(std::to_string(x % 10));
        }

        std::string line;
        for (const std::string& part : parts) line += part;

        std::vector<std::string> transformedParts;
        transformedParts.reserve(line.size());
        for (char ch : line) {
            transformedParts.push_back(ch == '0' ? "_" : std::string(1, ch));
        }
        std::string transformed;
        for (const std::string& part : transformedParts) transformed += part;

        totalLength += static_cast<long long>(transformed.size());
        contentHash = fnvText(contentHash, transformed + "\n");
        lastLine = transformed;
    }

    std::cout << "P36_STRING\nN=" << N << "\ntotal_len=" << totalLength
              << "\ncontent_hash=" << std::hex << std::setw(8)
              << std::setfill('0') << contentHash
              << std::dec << "\nlast_len=" << lastLine.size()
              << "\nlast_line=" << lastLine << "\n\n";
}
