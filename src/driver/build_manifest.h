#pragma once
// driver/build_manifest.h —— 增量缓存清单（struct Manifest + 读写）
//
// 0.753：从 build.cpp 拆出；清单字段含 ABI/target/模块版本等原因
// 「读不懂就判失效」，保持保守重编语义不变。
#include <cstdint>
#include <map>
#include <optional>
#include <string>

namespace pyadamas {

struct ModuleUnit;
struct Program;

struct Manifest {
    uint64_t source_hash = 0;
    int opt = -1;
    int fast_math = -1;
    // 零开销异常开关。-1 = 旧清单没有这一行（缓存必然失效一次）。
    int zero_cost_exc = -1;
    // 旧清单没有这一行：保守按「需要索引」处理。
    bool unknown_index = true;
    // callee-saved 提升增强开关。-1 = 旧清单没有这一行（缓存必然失效一次）。
    int ra_opt = -1;
    // 通用循环向量化开关。-1 = 旧清单没有这一行（缓存必然失效一次）。
    int vect = -1;
    // 浮点归约 packed 累加开关。-1 = 旧清单没有这一行（缓存必然失效一次）。
    int vect_fastfloat = -1;
    // AVX2 4-lane 开关（PYADAMAS_AVX2）。-1 = 旧清单没有这一行：缓存必然
    // 失效一次（否则切换开关会命中另一条路径的 mod.s）。
    int avx2 = -1;
    // 整数循环优化位掩码。-1 = 旧清单没有这一行（缓存必然失效一次）。
    int loop_opt = -1;
    // 内联/devirt 深化开关。-1 = 旧清单没有这一行（缓存必然失效一次）。
    int inline_opt = -1;
    // 只读借用槽细化开关。-1 = 旧清单没有这一行（缓存必然失效一次）。
    int borrow_opt = -1;
    // str 累积原地追加开关。-1 = 旧清单没有这一行（缓存必然失效一次）。
    int str_iadd = -1;
    int list_suffix = -1;
    int str_join_own = -1;
    int str_builder = -1;
    // 运行期类型标签开关（PYADAMAS_TYPE_TAGS）。-1 = 旧清单没有这一行：
    // 缓存必然失效一次（tag 编号/判定不同，混用会读错类型）。
    int type_tags = -1;
    int dynamic_big = -1;  // 旧清单不能提供动态 big 安全语义
    // P4 语言缺口开关（PYADAMAS_LANG_GAPS）。-1 = 旧清单没有这一行：
    // 缓存必然失效一次（异常类当值等改变 IR，混用会静默丢语义）。
    int lang_gaps = -1;
    // 模块是否用到 from c import（dlsym RTLD_DEFAULT）。旧清单没有这一行：
    // 保守按「用到」处理（链接期关 --gc-sections，绝不冒误剥风险）。
    bool c_sym_default = true;
    std::string toolchain;
    // 模块版本坐标（编码后）。版本进 mangling，缓存/清单必须跟着校验：
    // 同源码换版本 → 符号不同，旧产物不能复用。
    std::string module_version;
    // 目标 ABI（target_abi().name）。它决定调用约定/影子空间，直接改代码
    // 生成结果，必须进清单：否则「同一模块先按 SysV 编、再 --target=win64 编」
    // 会命中前者的 mod.o，链接出一个 ABI 错误的二进制（静默错代码）。
    std::string target;
    std::map<std::string, std::string> deps;
};

std::optional<Manifest> read_manifest(const ModuleUnit& u);
void write_manifest(const Program& p, const ModuleUnit& u);

}  // namespace pyadamas
