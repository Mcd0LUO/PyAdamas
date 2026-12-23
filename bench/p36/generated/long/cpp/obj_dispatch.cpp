#include <cstdint>
#include <iomanip>
#include <iostream>
#include <memory>
#include <string>
#include <vector>

namespace {
constexpr int N = 2560000;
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

class Shape {
public:
    virtual ~Shape() = default;
    virtual long long area() const = 0;
};

class Empty final : public Shape {
public:
    long long area() const override { return 0; }
};

class Rect : public Shape {
public:
    Rect(long long w, long long h) : w_(w), h_(h) {}
    long long area() const override { return w_ * h_; }
private:
    long long w_, h_;
};

class Square final : public Rect {
public:
    explicit Square(long long side) : Rect(side, side) {}
};
}

int main() {
    std::vector<std::unique_ptr<Shape>> shapes;
    shapes.reserve(100);
    for (long long i = 0; i < 100; ++i) {
        if (i % 3 == 0) shapes.push_back(std::make_unique<Empty>());
        else if (i % 3 == 1) shapes.push_back(std::make_unique<Rect>(i, i + 1));
        else shapes.push_back(std::make_unique<Square>(i));
    }

    long long total = 0;
    uint32_t digest = FNV_OFFSET;
    for (int r = 0; r < N; ++r) {
        for (const auto& shape : shapes) {
            const long long value = shape->area();
            total += value;
            digest = fnvInt(digest, value);
        }
    }

    std::cout << "P36_OBJ\nN=" << N << "\ntotal=" << total
              << "\narea_hash=" << std::hex << std::setw(8)
              << std::setfill('0') << digest << "\n\n";
}
