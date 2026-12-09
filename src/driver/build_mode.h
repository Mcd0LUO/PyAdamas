// driver/build_mode.h —— PYADAMAS_JOBS_EMIT 并行模式解析（P2-S2）
#pragma once

namespace pyadamas {

// PYADAMAS_JOBS_EMIT 的数值语义（0/未设 = 关，默认）：
//   1/2 → 现有并行路径（自包含模块整段并行；2 与 1 同义，P2-C S1 回退后保留）
//   3   → 两轮 front + 全局确定性 needs_dict 合并（P4-S2b，见 build_merge.h）：
//         第一轮 front+lower 探测并收集需求 → 一次全局合并 → 第二轮 front
//         （权威诊断/类型/接口）→ lower/codegen/as 按模块并行。
// 非数字/其它非零值按 1 处理（兼容旧实现「任何非 "0" 即开」）。
int emit_parallel_mode();

// 缓存指纹位：非 0 时进 toolchain_id（默认/未设时指纹逐字节不变）。
int emit_parallel_fingerprint();

}  // namespace pyadamas
