// typecheck/dict_audit.h —— ClassInfo::needs_dict 写/读审计（P2-2 S0，默认关）
//
// 背景：docs/arch/16-parallel-design.md §3 的简化路径要求「lower 阶段对
// needs_dict 的写点 ⊆ front 阶段已置位的重复」。本头提供一次性诊断日志：
//
//   PYADAMAS_AUDIT_DICT_WRITES=1      → 写 stderr
//   PYADAMAS_AUDIT_DICT_WRITES=<路径> → 追加写该文件（跨进程 append，套件用）
//   未设置 / =0                       → 完全关闭。g_enabled 是进程启动时求值的
//                                       inline bool；调用点只付一次分支，零产物、
//                                       零语义影响，且不参与缓存键（诊断类）。
//
// 每行一个事件（TAB 分隔 13 列，格式 v1）：
//   DICTAUDIT v1 pid seq phase act val unit origin cls imported ptr site
//   * phase    front（typecheck）| lower（lower/emit）
//   * act      write | read
//   * val      write：写之前的旧值；read：读到的值（0/1）
//   * unit     当前编译单元源路径（driver 的 u.path）
//   * origin   类定义模块（本地类为空串）；cls 为类名
//   * imported 该次事件拿到的 ClassInfo 是否是导入的 flat 记录（origin 非空）
//   * ptr      ClassInfo*（同一进程内唯一；分析脚本按 (pid,ptr) 分组）
//   * site     稳定站点标签（如 lower:reflect:hasattr-missing）
//
// 消费方：tools/audit_dict_writes.py（解析日志、报告「lower 写且 front 未置位」）。
#pragma once

#include <atomic>
#include <cstdio>
#include <cstdlib>
#include <string>
#include <unistd.h>

#include "typecheck/types.h"

namespace pyadamas {
namespace dict_audit {

struct Sink {
    std::FILE* out;
    long long pid;
};

// 进程级开关：静态初始化时求值一次（等价于 static bool），默认关时零日志。
inline const bool g_enabled = [] {
    const char* v = std::getenv("PYADAMAS_AUDIT_DICT_WRITES");
    return v != nullptr && !(v[0] == '0' && v[1] == '\0');
}();

// 进程内全局序号：分析时用它恢复事件顺序（并行构建时 fprintf 顺序可能交错）。
inline std::atomic<unsigned long long> g_seq{0};

inline Sink& sink() {
    static Sink s = [] {
        Sink t{stderr, static_cast<long long>(::getpid())};
        const char* v = std::getenv("PYADAMAS_AUDIT_DICT_WRITES");
        // "1"（或空串）→ stderr；其它非空值当文件路径（追加，套件跨进程累积）。
        if (v != nullptr && v[0] != '\0' && !(v[0] == '1' && v[1] == '\0')) {
            if (std::FILE* f = std::fopen(v, "a")) t.out = f;
        }
        return t;
    }();
    return s;
}

inline void log_line(const char* phase, const ClassInfo* c, const std::string& unit,
                     const char* act, int val, const char* site) {
    Sink& s = sink();
    const unsigned long long seq = g_seq.fetch_add(1, std::memory_order_relaxed);
    std::fprintf(s.out,
                 "DICTAUDIT\tv1\t%lld\t%llu\t%s\t%s\t%d\t%s\t%s\t%s\t%d\t%p\t%s\n",
                 s.pid, seq, phase, act, val, unit.c_str(),
                 c->origin_module.c_str(), c->name.c_str(),
                 c->imported() ? 1 : 0, static_cast<const void*>(c), site);
    std::fflush(s.out);
}

// 写点：在赋值 **之前** 调用，val 记的是写之前的旧值。
inline void write(const char* phase, const std::string& unit, const ClassInfo* c,
                  const char* site) {
    if (!g_enabled) return;
    log_line(phase, c, unit, "write", c->needs_dict ? 1 : 0, site);
}

// 读点：val 记读到时的值。
inline void read(const char* phase, const std::string& unit, const ClassInfo* c,
                 const char* site) {
    if (!g_enabled) return;
    log_line(phase, c, unit, "read", c->needs_dict ? 1 : 0, site);
}

}  // namespace dict_audit
}  // namespace pyadamas
