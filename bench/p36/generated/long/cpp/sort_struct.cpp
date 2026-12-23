#include <algorithm>
#include <cstdint>
#include <iomanip>
#include <iostream>
#include <string>
#include <vector>

namespace {
constexpr int N = 15600;
constexpr int COUNT = 500;
constexpr int64_t MOD = 1LL << 31;
constexpr uint32_t FNV_OFFSET = 2166136261U;
constexpr uint32_t FNV_PRIME = 16777619U;

struct Record {
    long long a, b, c;
};

uint32_t fnvText(uint32_t h, const std::string& text) {
    for (char ch : text) {
        h ^= static_cast<uint32_t>(static_cast<unsigned char>(ch));
        h *= FNV_PRIME;
    }
    return h;
}

std::vector<Record> makeRecords(long long seed) {
    std::vector<Record> records;
    records.reserve(COUNT);
    long long x = seed;
    for (int i = 0; i < COUNT; ++i) {
        x = (x * 1103515245LL + 12345LL) % MOD;
        const long long a = x % 1000;
        x = (x * 1103515245LL + 12345LL) % MOD;
        const long long b = x % 1000;
        records.push_back({a, b, a + b});
    }
    return records;
}
}

int main() {
    long long total = 0;
    uint32_t digest = FNV_OFFSET;
    std::vector<Record> last;

    for (long long seed = 0; seed < N; ++seed) {
        std::vector<Record> records = makeRecords(seed);
        std::sort(records.begin(), records.end(), [](const Record& x,
                                                    const Record& y) {
            if (x.a != y.a) return x.a < y.a;
            if (x.b != y.b) return x.b < y.b;
            return x.c < y.c;
        });
        last = records;

        for (const Record& r : records) {
            total += r.c;
            digest = fnvText(digest,
                std::to_string(r.a) + "," + std::to_string(r.b) + "," +
                std::to_string(r.c) + "\n");
        }
    }

    std::cout << "P36_SORT\nN=" << N << "\nsum=" << total
              << "\nrecord_hash=" << std::hex << std::setw(8)
              << std::setfill('0') << digest
              << std::dec << "\nlast_count=" << last.size() << "\n";
    for (const Record& r : last) {
        std::cout << r.a << ',' << r.b << ',' << r.c << '\n';
    }
    std::cout << '\n';
}
