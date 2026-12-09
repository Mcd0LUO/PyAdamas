// driver/build_parallel.h —— 并行构建调度 + 单模块构建三段（P4 从 build.cpp 拆出）
#pragma once

#include <mutex>
#include <string>

#include "driver/build.h"
#include "driver/build_units.h"

namespace pyadamas {

// manifest 淘汰记账的进程级锁（定义在 build_parallel.cpp；build_unit_finish 与并行
// 调度共用）。
extern std::mutex g_manifest_mutex;

bool parse_unit(ModuleUnit& u);
bool assemble_object(const ModuleUnit& u, std::string& err);
bool try_cache(Program& p, ModuleUnit& u);

bool build_unit_lower(Program& p, ModuleUnit& u, bool entry_ir, UnitTiming& tm);
bool build_unit_codegen(const Program& p, ModuleUnit& u, UnitTiming& tm);
bool build_unit_emit(Program& p, ModuleUnit& u, bool emit_object, bool entry_ir, UnitTiming& tm);
bool build_unit_finish(Program& p, ModuleUnit& u, bool early_iface,
                       const std::string* early_iface_bytes, const UnitTiming& tm,
                       bool parallel);
bool build_unit(Program& p, ModuleUnit& u, bool emit_object, bool entry_ir);

int env_parallel_jobs();
int env_emit_mode();
bool env_codegen_parallel();

bool build_parallel(Program& p, int jobs, bool emit_parallel);
bool build_parallel_merge(Program& p);
bool build_parallel_codegen(Program& p, int jobs);
bool build_parallel_emit2(Program& p, int jobs);

}  // namespace pyadamas
