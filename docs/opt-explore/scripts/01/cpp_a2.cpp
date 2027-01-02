#include <cstdio>
#include <cmath>
#include <chrono>
int main(int argc, char** argv) {
    int n = argc > 1 ? atoi(argv[1]) : 40000000;
    double s = 0.0;
    auto t0 = std::chrono::steady_clock::now();
    for (int i = 1; i <= n; ++i) {
        double d = (double)i;
        s += std::sqrt(d) / (d + 0.5);
    }
    auto t1 = std::chrono::steady_clock::now();
    long long ns = std::chrono::duration_cast<std::chrono::nanoseconds>(t1 - t0).count();
    std::printf("CPP %lld %lld\n", (long long)(s*1000.0), ns);
    return 0;
}
