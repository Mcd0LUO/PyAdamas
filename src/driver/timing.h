// driver/timing.h —— 构建阶段计时（PYADAMAS_TIMING）的轻量时间戳
//
// 为什么不用 <chrono>：R52 实测 libstdc++ 15 的 <chrono> 会带进 <format>/<sstream>
// 整条模板链（隔离单编一个只 include <chrono> 的 TU 要 1.40 s），而
// driver/build_units.h 只需要存 4 个阶段时间点。这里改用 clock_gettime 的
// int64 纳秒时间戳：单头只引入 <cstdint>/<ctime>，计时口径不变
// （Linux 上 libstdc++ 的 steady_clock 就是 CLOCK_MONOTONIC，数值同源）。
#pragma once

#include <cstdint>
#include <ctime>

namespace pyadamas {

// 单调时钟纳秒时间戳（CLOCK_MONOTONIC）。
using UnitTimeNs = std::int64_t;

inline UnitTimeNs unit_now_ns() {
    timespec ts{};
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return static_cast<UnitTimeNs>(ts.tv_sec) * 1000000000LL +
           static_cast<UnitTimeNs>(ts.tv_nsec);
}

// [a, b] 的毫秒差（诊断输出用；与旧 std::chrono 版本的数值口径一致）。
inline double unit_ns_to_ms(UnitTimeNs a, UnitTimeNs b) {
    return static_cast<double>(b - a) / 1e6;
}

}  // namespace pyadamas
