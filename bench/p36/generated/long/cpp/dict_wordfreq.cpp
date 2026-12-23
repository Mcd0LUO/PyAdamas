#include <algorithm>
#include <cstdint>
#include <iomanip>
#include <iostream>
#include <string>
#include <unordered_map>
#include <vector>

namespace {
constexpr int N = 48000;
constexpr int WORDS_PER_ITER = 400;
constexpr int64_t MOD = 1LL << 31;
constexpr uint32_t FNV_OFFSET = 2166136261U;
constexpr uint32_t FNV_PRIME = 16777619U;

const std::vector<std::string> WORDS = {
    "alpha", "beta", "gamma", "delta", "epsilon", "zeta", "eta", "theta",
    "iota", "kappa", "lambda", "mu", "nu", "xi", "omicron", "pi"
};

struct Row {
    long long negativeCount;
    std::string word;
    long long count;
};

uint32_t fnvText(uint32_t h, const std::string& text) {
    for (char ch : text) {
        h ^= static_cast<uint32_t>(static_cast<unsigned char>(ch));
        h *= FNV_PRIME;
    }
    return h;
}
}

int main() {
    long long totalWords = 0;
    uint32_t entryHash = FNV_OFFSET;
    uint32_t top3Hash = FNV_OFFSET;
    std::vector<Row> last;

    for (long long seed = 0; seed < N; ++seed) {
        std::unordered_map<std::string, long long> counts;
        long long x = seed;
        for (int i = 0; i < WORDS_PER_ITER; ++i) {
            x = (x * 1103515245LL + 12345LL) % MOD;
            ++counts[WORDS[x % WORDS.size()]];
        }
        totalWords += WORDS_PER_ITER;

        std::vector<Row> rows;
        rows.reserve(counts.size());
        for (const auto& [word, count] : counts) {
            rows.push_back({-count, word, count});
        }
        std::sort(rows.begin(), rows.end(), [](const Row& a, const Row& b) {
            if (a.negativeCount != b.negativeCount)
                return a.negativeCount < b.negativeCount;
            return a.word < b.word;
        });
        last = rows;

        for (const Row& row : rows) {
            entryHash = fnvText(entryHash,
                row.word + "," + std::to_string(row.count) + "\n");
        }
        for (int i = 0; i < 3; ++i) {
            top3Hash = fnvText(top3Hash, rows[i].word + "\n");
        }
    }

    std::cout << "P36_WORDFREQ\nN=" << N << "\nwords=" << totalWords
              << "\nentry_hash=" << std::hex << std::setw(8)
              << std::setfill('0') << entryHash
              << "\ntop3_hash=" << std::setw(8) << top3Hash
              << std::dec << "\nlast_count=" << last.size() << "\n";
    for (const Row& row : last) {
        std::cout << row.word << ',' << row.count << '\n';
    }
    std::cout << '\n';
}
