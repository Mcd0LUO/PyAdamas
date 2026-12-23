#include <cstdint>
#include <iomanip>
#include <iostream>
#include <string>
#include <vector>

namespace {
constexpr int N = 104000;
constexpr int STEPS = 200;
constexpr uint32_t FNV_OFFSET = 2166136261U;
constexpr uint32_t FNV_PRIME = 16777619U;

struct Item {
    long long arrival;
    long long delay;
};

struct Result {
    long long done;
    uint32_t dequeuedHash;
    int finalCount;
    uint32_t finalHash;
};

uint32_t fnvInt(uint32_t h, long long value) {
    const std::string text = std::to_string(value) + "\n";
    for (char ch : text) {
        h ^= static_cast<uint32_t>(static_cast<unsigned char>(ch));
        h *= FNV_PRIME;
    }
    return h;
}

Result simulate() {
    std::vector<Item> pending;
    pending.reserve(64);
    long long done = 0;
    uint32_t dequeuedHash = FNV_OFFSET;

    for (long long t = 0; t < STEPS; ++t) {
        if (t % 3 == 0) {
            pending.push_back({t, 3 + t % 4});
        }

        std::size_t head = 0;
        while (head < pending.size()) {
            const Item item = pending[head];
            if (item.arrival + item.delay <= t) {
                ++done;
                dequeuedHash = fnvInt(dequeuedHash, item.arrival);
                ++head;
            } else {
                break;
            }
        }

        if (head > 0) {
            std::vector<Item> tail(pending.begin() + head, pending.end());
            pending.swap(tail);
        }
    }

    uint32_t finalHash = FNV_OFFSET;
    for (const Item& item : pending) {
        finalHash = fnvInt(finalHash, item.arrival);
    }
    return {done, dequeuedHash, static_cast<int>(pending.size()), finalHash};
}
}

int main() {
    long long doneTotal = 0;
    int finalCountTotal = 0;
    uint32_t dequeuedHash = FNV_OFFSET;
    uint32_t finalHash = FNV_OFFSET;

    for (int r = 0; r < N; ++r) {
        const Result result = simulate();
        doneTotal += result.done;
        finalCountTotal += result.finalCount;
        dequeuedHash = result.dequeuedHash;
        finalHash = result.finalHash;
    }

    std::cout << "P36_QUEUE\nN=" << N << "\ndone=" << doneTotal
              << "\ndequeued_hash=" << std::hex << std::setw(8)
              << std::setfill('0') << dequeuedHash
              << std::dec << "\nfinal_count=" << finalCountTotal
              << "\nfinal_hash=" << std::hex << std::setw(8)
              << std::setfill('0') << finalHash << "\n\n";
}
