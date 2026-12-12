#include "driver/build.h"
#include "driver/build_cache.h"
#include "driver/build_mode.h"
#include "driver/progcache.h"
#include "driver/util.h"
#include "common/target_abi.h"
#include "common/build_config.h"  // R38b：构建期路径（生成 TU 单点定义）
#include <algorithm>
#include <atomic>
#include <fcntl.h>
#include <sys/file.h>
#include <unistd.h>
#include <chrono>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#if defined(__linux__)
#include <elf.h>
#endif
#include <string_view>
#include <filesystem>
#include <fstream>
#include <map>
#include <memory>
#include <optional>
#include <set>
#include <string>
#include <string_view>
#include <sys/stat.h>
#include <vector>
#include "common/ast.h"
#include "backend/codegen.h"
#include "syntax/desugar.h"
#include "driver/link.h"
#include "driver/modules.h"
#include "ir/ir.h"
#include "syntax/lexer.h"
#include "lower/lower.h"
#include "ir/module.h"
#include "syntax/parser.h"
#include "typecheck/typecheck.h"
#include "common/pa_format.h"
#include <climits>

namespace pyadamas {

// 声明在 GC 辅助块之后定义（set_cache_paths 更早使用）。
void cache_hold_module_lock(const std::string& root);

bool debug_alloc_runtime_enabled() {
    static const bool on = [] {
        const char* c = std::getenv("PYADAMAS_CANARY");
        if (c && c[0] != '\0' && std::string_view(c) != "0") return true;
        const char* g = std::getenv("PYADAMAS_GUARD");
        if (g && g[0] != '\0' && std::string_view(g) != "0") return true;
        return false;
    }();
    return on;
}
std::string cc_extra_flags() {
    const char* f = std::getenv("PYADAMAS_CC_FLAGS");
    if (!f || !*f) return std::string();
    return std::string(" ") + f;
}
std::string cache_temp_path(const std::string& path, const char* ext) {
    static std::atomic<uint64_t> seq{0};
    return pa_format("{}.tmp.{}.{}{}", path, static_cast<long long>(::getpid()),
                       seq.fetch_add(1, std::memory_order_relaxed), ext);
}
bool write_atomic(const std::string& path, const std::string& data) {
    std::string tmp = cache_temp_path(path);
    {
        std::ofstream out(tmp, std::ios::binary);
        if (!out) return false;
        out.write(data.data(), static_cast<std::streamsize>(data.size()));
        if (!out) {
            out.close();
            std::error_code ec;
            std::filesystem::remove(tmp, ec);
            return false;
        }
    }
    std::error_code ec;
    std::filesystem::rename(tmp, path, ec);
    if (ec) {
        std::filesystem::remove(tmp, ec);
        return false;
    }
    return true;
}
int avx2_emit_tag() {
    const char* v = std::getenv("PYADAMAS_AVX2");
    return (v != nullptr && v[0] == '0' && v[1] == '\0') ? 0 : 1;
}
uint64_t file_digest(const char* path) {
    unsigned long long h = 0;
    if (!pyadamas::hash_file(path, h)) return 0;
    return h;
}

namespace {

#if defined(__linux__)
uint32_t note_u32le(const unsigned char* p) {
    return static_cast<uint32_t>(p[0]) | (static_cast<uint32_t>(p[1]) << 8) |
           (static_cast<uint32_t>(p[2]) << 16) | (static_cast<uint32_t>(p[3]) << 24);
}

// 读 ELF 可执行文件的 GNU build-id（小写 hex，不带分隔符）；失败返回空串。
//
// 只读 ELF header + program headers + 命中 PT_NOTE 的那一小段（本机是 36
// 字节），成本 O(1)，与二进制大小无关。build-id 由链接器在最终链接时写进
// `.note.gnu.build-id`（GNU ld 默认 --build-id=sha1）；等价性论证见
// toolchain_id() 里的注释。任何一步不对（非 ELF64 / 无 PT_NOTE / 无该 note /
// 越界 / 坏 note 链）都返回空串，由调用方回退到整文件内容摘要。
std::string elf_build_id_hex(const char* path) {
    const int fd = ::open(path, O_RDONLY | O_CLOEXEC);
    if (fd < 0) return {};
    struct FdCloser {
        int fd_;
        ~FdCloser() { ::close(fd_); }
    } closer{fd};
    Elf64_Ehdr eh{};
    if (::pread(fd, &eh, sizeof eh, 0) != static_cast<ssize_t>(sizeof eh)) return {};
    if (std::memcmp(eh.e_ident, ELFMAG, SELFMAG) != 0) return {};
    if (eh.e_ident[EI_CLASS] != ELFCLASS64 || eh.e_ident[EI_DATA] != ELFDATA2LSB) return {};
    if (eh.e_phentsize != sizeof(Elf64_Phdr) || eh.e_phnum == 0 || eh.e_phnum > 512) return {};
    std::vector<Elf64_Phdr> phdrs(eh.e_phnum);
    const size_t ph_bytes = phdrs.size() * sizeof(Elf64_Phdr);
    if (::pread(fd, phdrs.data(), ph_bytes, static_cast<off_t>(eh.e_phoff)) !=
        static_cast<ssize_t>(ph_bytes))
        return {};
    for (const Elf64_Phdr& seg : phdrs) {
        // build-id 在某个 PT_NOTE 段里（通常与 .note.gnu.property / ABI-tag
        // 分段）；逐段扫，找不到再试下一个。
        if (seg.p_type != PT_NOTE || seg.p_filesz < 12 || seg.p_filesz > (1u << 20)) continue;
        std::vector<unsigned char> notes(static_cast<size_t>(seg.p_filesz));
        if (::pread(fd, notes.data(), notes.size(), static_cast<off_t>(seg.p_offset)) !=
            static_cast<ssize_t>(notes.size()))
            continue;
        size_t off = 0;
        while (off + 12 <= notes.size()) {
            // note 布局：namesz(u32) descsz(u32) type(u32) name[] (4 对齐) desc[]
            const uint64_t namesz = note_u32le(&notes[off]);
            const uint64_t descsz = note_u32le(&notes[off + 4]);
            const uint32_t type = note_u32le(&notes[off + 8]);
            const size_t name_off = off + 12;
            const uint64_t name_end =
                name_off + ((namesz + 3) & ~static_cast<uint64_t>(3));
            const uint64_t desc_end = name_end + ((descsz + 3) & ~static_cast<uint64_t>(3));
            if (desc_end > notes.size() || desc_end <= off) break;  // 坏 note：放弃该段
            if (type == NT_GNU_BUILD_ID && namesz == 4 && descsz >= 1 && descsz <= 64 &&
                std::memcmp(&notes[name_off], "GNU", 4) == 0) {
                static constexpr char k_hex[] = "0123456789abcdef";
                std::string hex;
                hex.reserve(static_cast<size_t>(descsz) * 2);
                for (size_t i = 0; i < descsz; ++i) {
                    const unsigned char b = notes[name_end + i];  // desc 在 name 之后（4 对齐）
                    hex.push_back(k_hex[b >> 4]);
                    hex.push_back(k_hex[b & 0x0f]);
                }
                return hex;
            }
            off = static_cast<size_t>(desc_end);
        }
    }
    return {};
}
#endif  // __linux__

}  // namespace

std::string toolchain_id() {
    if (const char* over = std::getenv("PYADAMAS_TOOLCHAIN_ID"); over && over[0] != '\0')
        return pa_format("env:{}", over);
    static const std::string id = [] {
        // 0.917/0.931：NaN-boxing 模式/int-tag 表示改变 unknown ABI，旧模块对象不能复用。
        const int nb = std::getenv("PYADAMAS_NANBOX") != nullptr ? 1 : 0;
        const int nbi = std::getenv("PYADAMAS_NANBOX_INT_TAG") != nullptr ? 1 : 0;
        // 0.951（架构审计 P0）：**所有影响生成代码的环境变量都必须进缓存键**。
        // 原来只有 nb/nbi 两个，于是 `PYADAMAS_NO_BOUNDS=1 build` 写进共享 modcache 的
        // 无边界检查产物，会被随后的**普通 build 直接命中** —— 默认构建静默拿到
        // 不安全/错误的目标代码。实测：先 NO_BOUNDS=1 编 `a[5]`，再普通 build（报
        // `cached module`），跑出来打印垃圾值而不是抛 IndexError。
        //
        // 这里把「会改变 codegen 结果」的开关统一折进指纹。诊断类开关（*_DBG、
        // STATS、TIMING 等只影响 stderr 输出）不列入 —— 它们不改变产物。
        std::string cg;
        // R28（增量构建）：cc 的额外编译/汇编 flags（PYADAMAS_CC_FLAGS，--asan
        // 内部也用它）会进入 assemble_object 的命令行 —— -g/-Wa,* 等会让同一个
        // 模块产出不同的 mod.o。原来它只出现在**链接** progcache 键里，模块缓存
        // 键完全没覆盖：实测 `PYADAMAS_CC_FLAGS=-g build` 命中普通 build 写下的
        // mod.o（"cached module"，.o 里没有 -g 信息），是「缓存键不覆盖全部产物
        // 输入」的真实缺口。折进工具链指纹后，同一份源码在不同 cc flags 下各有
        // 一份产物，互不误命中。
        //
        // PYADAMAS_CROSS_CC：Win64 目标的交叉汇编器路径，换工具链可以改变
        // mod.o 字节，同样折进指纹（默认未设 -> 指纹逐字节不变）。
        for (const char* k : {"PYADAMAS_VECT", "PYADAMAS_VECT_FASTFLOAT",
                              "PYADAMAS_CC_FLAGS", "PYADAMAS_CROSS_CC",
                              "PYADAMAS_VECT_FLOAT_LIST",
                              "PYADAMAS_VECT_TEMP_DEAD",
                              "PYADAMAS_VECT_HOIST",
                              "PYADAMAS_VECT_GUARD_OPT",
                              "PYADAMAS_VECT_GUARD_PROV",
                              "PYADAMAS_VECT_TAIL_FAST",
                              "PYADAMAS_VECT_TAIL_SCALAR",
                              "PYADAMAS_VECT_SLP",
                              "PYADAMAS_VECT_SQRTPD",
                              "PYADAMAS_VECT_SQRTNONNEG",
                              "PYADAMAS_VECT_BODY_CLEAN",
                              "PYADAMAS_VECT_PRO_CLEAN",
                              "PYADAMAS_AVX2", "PYADAMAS_AVX2_CMP", "PYADAMAS_AVX2_SCATTER",
                              "PYADAMAS_AVX2F",
                              "PYADAMAS_AVX2_CMPFUSE", "PYADAMAS_AVX2_RED_UNROLL",
                              "PYADAMAS_AVX2_SCATTER_UNROLL", "PYADAMAS_AVX512",
                              "PYADAMAS_NO_BOUNDS", "PYADAMAS_EXC_DIRECT",
                              "PYADAMAS_DEVIRT_VCALL",
                              "PYADAMAS_DEVIRT_GUARD",
                              "PYADAMAS_GC_BARRIER", "PYADAMAS_NANBOX_IMM",
                              "PYADAMAS_NANBOX_TAGS", "PYADAMAS_NO_RA",
                              "PYADAMAS_NO_FPLIVE", "PYADAMAS_RA_POOLCAP",
                             "PYADAMAS_RA_OPT", "PYADAMAS_RA_COLDW",
                             "PYADAMAS_RA_SLOTALIAS",
                              "PYADAMAS_RA_CALLER",
                              "PYADAMAS_RA_BT_LOADSLOT",
                              "PYADAMAS_FIELD_LOAD_DIRECT",
                              "PYADAMAS_LEN_DIRECT",
                              "PYADAMAS_BORROW_OPT",
                              "PYADAMAS_MIR", "PYADAMAS_MIR_AGGRESSIVE",
                             "PYADAMAS_LOOP_OPT", "PYADAMAS_BCE", "PYADAMAS_LOOP_ROTATE",
                             "PYADAMAS_WHILE_BCE", "PYADAMAS_DUAL_IV_BCE",
                             "PYADAMAS_SHIFT_BCE",
                             "PYADAMAS_PARITY_FUSE",
                             "PYADAMAS_DIVMULHI",
                              "PYADAMAS_DIVMEM",
                              "PYADAMAS_ITUPLE",
                              "PYADAMAS_UNROLL_CONST",
                              "PYADAMAS_INLINE_OPT",
                              "PYADAMAS_SELF_UNROLL_LAYERS",
                              "PYADAMAS_TAILR1",
                              "PYADAMAS_NO_INLINE",
                              "PYADAMAS_INLINE_STRDICT",
                              "PYADAMAS_INLINE_LIST",
                              "PYADAMAS_STR_IADD", "PYADAMAS_SIMD",
                              "PYADAMAS_APPEND_GUARD",
                              "PYADAMAS_APPEND_IMM",
                              "PYADAMAS_APPEND_FILL",
                              "PYADAMAS_APPEND_FILL_HEAP",
                              "PYADAMAS_FWD_TEMP", "PYADAMAS_FWD_GLOBAL",
                              "PYADAMAS_LEN_CMP",
                              "PYADAMAS_STG_FWD",
                              "PYADAMAS_SLOT_FWD",
                              "PYADAMAS_STR_IDX_ASCII",
                              "PYADAMAS_I2S_RANGE",
                              "PYADAMAS_APPEND_KIND",
                              "PYADAMAS_VCALL_ADD_INPLACE",
                              "PYADAMAS_FN_ALIGN", "PYADAMAS_VECT_IMMSTORE",
                              "PYADAMAS_INT_TESTFUSE",
                              "PYADAMAS_IDX_FAST",
                              "PYADAMAS_IDX_MEMCMP",
                              "PYADAMAS_IDX_BIN_MEM",
                              "PYADAMAS_CALL_LEA",
                              "PYADAMAS_IDX_STR_MIN",
                              "PYADAMAS_ORD_INDEX",
                              "PYADAMAS_RC_MARK_ELIDE",
                              "PYADAMAS_CMP_STRCONST",
                              "PYADAMAS_COPY_RANGE_WHILE",
                              "PYADAMAS_FRESH_SLICE",
                              "PYADAMAS_STR_INT_INLINE",
                              "PYADAMAS_INLINE_NONNEG",
                              "PYADAMAS_ILV_GUARD_SLIM",
                              "PYADAMAS_ILV_GUARD_V2",
                              "PYADAMAS_BT_P0A",
                              "PYADAMAS_GUARD_CHAIN",
                              "PYADAMAS_GUARD_SPEC",
                              "PYADAMAS_GUARD_SPEC_ENTRY",
                              "PYADAMAS_GUARD_COLD",
                              "PYADAMAS_SLOT_COPY",
                              "PYADAMAS_SLOT_FWD_WIDE",
                              "PYADAMAS_SLOT_XBLOCK",
                              "PYADAMAS_ALIGN_COND",
                              "PYADAMAS_AND_FUSE", "PYADAMAS_AFFINE_PTR",
                              "PYADAMAS_ARG_HOIST",
                              "PYADAMAS_LOAD_BIN_MEM",
                              "PYADAMAS_ALIGN_HOTLOOP",
                              "PYADAMAS_ALIGN_LOOPBODY",
                              "PYADAMAS_INNERLOOP_PAD",
                              "PYADAMAS_BLOCK_LAYOUT",
                              "PYADAMAS_LAYOUT_IRPREF",
                              "PYADAMAS_NARROW_FLOW",
                              "PYADAMAS_NARROW_FALSY",
                             "PYADAMAS_ELIF_NARROW",
                             "PYADAMAS_ENTRY_PEEL",
                              "PYADAMAS_FN_SIG_ALIAS",
                              "PYADAMAS_RC_IMMORTAL",
                              "PYADAMAS_EXIT_DEC_ELIDE",
                              "PYADAMAS_FIELD_TY",
                              "PYADAMAS_UNKNOWN_DIV",
                              "PYADAMAS_INT_INPLACE_DIV",
                              "PYADAMAS_ALIGN_CHECK", "PYADAMAS_FORCE_UNKNOWN_INDEX",
                              "PYADAMAS_LIST_PTR",
                              "PYADAMAS_LIST_PTR_DIRECT",
                              "PYADAMAS_ITUP_LOAD",
                              "PYADAMAS_ALIGN_TAIL",
                              "PYADAMAS_CDECL_CPP",
                              "PYADAMAS_LANG_GAPS", "PYADAMAS_TYPE_TAGS",
                              "PYADAMAS_EXPORT_INFER",
                              "PYADAMAS_STRICT_CONTRACT", "PYADAMAS_LIST_SUFFIX",
                              "PYADAMAS_STR_JOIN_OWN",
                              "PYADAMAS_STR_BUILDER",
                              "PYADAMAS_SB_FAST",
                              "PYADAMAS_SB_PUBDELTA",
                              "PYADAMAS_DIVPOW2WIDE",
                              "PYADAMAS_ZERO_COST_EXC"}) {
            const char* v = std::getenv(k);
            if (v && v[0] != '\0') { cg += k; cg += '='; cg += v; cg += ';'; }
        }
        // P2-C1（S1）：PYADAMAS_JOBS_EMIT=2 是「front 串行 + lower/codegen 并行」
        // 的两阶段模式：它冻结 needs_dict 布局。接受路径与串行逐字节相同，但
        // S0 前提被打破时模式 2 会回退串行、不写出两阶段产物；为避免两阶段
        // 产物与默认/模式 1 的缓存条目互相误命中，只把 =2 折进指纹。=0/1
        // （含未设）的缓存身份与改动前完全一致。
        if (const char* emit_mode = std::getenv("PYADAMAS_JOBS_EMIT");
            emit_mode != nullptr && emit_mode[0] == '2' && emit_mode[1] == '\0') {
            cg += "PYADAMAS_JOBS_EMIT=2;";
        }
        // 运行时换了分配器调试版（PYADAMAS_CANARY/GUARD）时，同一份源码
        // 会链接出不同行为的目标程序；模块对象本身与运行时变体无关，但
        // 把调试版摘要也并进工具链指纹更保守（换回默认时命中缓存也安全）。
        unsigned long long dbg = 0;
        if (debug_alloc_runtime_enabled())
            dbg = static_cast<unsigned long long>(
                file_digest(build_config::rt_debug_obj_path().c_str()));
        // ── exe 身份：优先读 ELF build-id（P0-1）────────────────────────
        // 旧实现每次都把 /proc/self/exe 整个文件做内容摘要：开发构建带 -g
        // 时本机实测 313 MB，一次 build 固定烧 ~150 ms（docs/arch/13-complexity.md
        // C1：占全缓存命中路径 161 ms 的 90%+、queue_sim build 227 ms 的 73%）。
        //
        // 为什么 build-id 与整文件内容摘要在「缓存身份」上等价（不削弱
        // 「二进制内容变 → 缓存失效」）：build-id 是链接器在**最终链接**时
        // 对链接镜像算的密码学摘要（本机 gcc 默认 --build-id=sha1），写进
        // .note.gnu.build-id；而编译器行为只可能随「链接进镜像的代码/数据」
        // 变化，这些字节全部参与该摘要 —— 链接内容变 → id 变；同一构建 →
        // id 同（可复现链接）。唯一不等价的情形是「链接后原地改写二进制」
        // （strip/objcopy）：它们不改行为，id 不变恰是想要的；我们的构建
        // 系统也不做这种改写。
        //
        // 格式从 `exe:<16hex>` 变成 `bid:<hex>`：旧 manifest 的 toolchain
        // 字段一次性全部不匹配 → 旧条目就地重编重写（modcache 目录键本就不
        // 含 toolchain_id，不是正确性洞；progcache 按 key 全量失效一次）。
        // 这是换编译器本来就会发生的「一次性全 miss」，不会残留脏命中。
        std::string exe_id;
#if defined(__linux__)
        {
            std::string bid = elf_build_id_hex("/proc/self/exe");
            if (!bid.empty()) exe_id = pa_format("bid:{}", bid);
        }
#endif
        if (exe_id.empty())  // 拿不到 build-id：回退旧行为，正确性优先
            exe_id = pa_format("exe:{:016x}",
                               static_cast<unsigned long long>(file_digest("/proc/self/exe")));
        // 注意：runtime/ 里读的运行时开关（PYADAMAS_GC_DISABLE、PYADAMAS_STR_INT_CACHE、
        // PYADAMAS_STR_HASH_FUSE、PYADAMAS_NET_FASTIO、PYADAMAS_VT_SPIN 之类）**不需要**单独进缓存键 —— rt.o 的摘要（下面的
        // rt: 字段）已经把运行时内容的身份带进来了，运行时行为变化必然改变 exe_id。
        std::string tid =
            pa_format("{}|rt:{:016x}|dbg:{:016x}|fmt:{}|abi:{}|nb:{}|nbi:{}|cg:{}",
                      exe_id,
                      static_cast<unsigned long long>(file_digest(build_config::rt_obj_path().c_str())),
                      dbg, pyadamas::kModuleFormatVersion, pyadamas::kModuleAbiVersion, nb,
                      nbi, cg);
        // P2-S2：PYADAMAS_JOBS_EMIT 的模式位进缓存身份。默认模式（0/未设）不
        // 追加，既有 toolchain_id 逐字节不变；mode 3 会改变顺序敏感程序的
        // 产物（全局 needs_dict 合并），必须与串行缓存隔离。语义见程序级开关
        // 解析（driver/program_opts.cpp）与 driver/build_merge.h。
        if (emit_parallel_fingerprint() != 0)
            tid += pa_format("|emit:{}", emit_parallel_fingerprint());
        return tid;
    }();
    return id;
}
std::string cache_root() {
    if (const char* d = std::getenv("PYADAMAS_CACHE_DIR"); d && d[0] != '\0')
        return d;
    return build_config::modcache_dir();
}
// R28（自举增量构建）：模块缓存**目录键**是否带工具链指纹。默认开，=0 回退
// 旧键（旧键 = 模块名 + 模块版本 + 源码内容哈希，见 set_cache_paths）。
//
// 动机（实测）：缓存目录键不含编译器身份时，切换编译器（stage0 <-> stage1、
// 重编一次 C++ 编译器、或者 A/B 不同 codegen 开关）会让**整棵 modcache** 的
// 清单全部失效：每个模块都要重编，而且旧编译器的产物会被就地覆盖；切回来
// 还要再全量重编一次。自举 fixed-point 验证就是「stage0->stage1->stage2」反复
// 换编译器的场景，这笔全量重编（N 模块）占了开发循环的大头。
//
// 把 toolchain_id()（exe build-id + rt.o 摘要 + 全部 codegen env 开关 +
// 模块格式/ABI 版本）折进目录键后，不同编译器/开关的产物**共存**：切回去
// 直接命中，语义等价于 ccache 按编译器版本分桶。manifest 里的 toolchain
// 校验继续保留（双保险：目录命中后仍逐字段校验）。
//
// 代价：缓存条目按「编译器身份」分桶，旧桶等 GC 回收（有界淘汰按 mtime）。
// 回退：PYADAMAS_INC_TOOLCHAIN=0（回到旧键形状，产物字节完全不变）。
bool toolchain_scoped_module_cache() {
    static const bool on = [] {
        const char* v = std::getenv("PYADAMAS_INC_TOOLCHAIN");
        if (v != nullptr && v[0] == '0' && v[1] == '\0') return false;
        return true;
    }();
    return on;
}

// R32（正确性 P0 修复）：模块缓存目录键是否带**源文件路径**。默认开，=0 回退
// 旧键（旧键 = 模块名 + 模块版本 + 源码内容哈希 [+ 工具链]）。
//
// 动机（实测静默错值）：mod.o 里内嵌源文件绝对路径 ——
//   * `__file__` 全局：lower/lower.cpp:482 把 mod.source_path（= u.path）存成
//     它的值；
//   * 调试信息：backend/codegen.cpp:581/604 发 `.Ldbfile: .asciz "<path>"` 与
//     `.file 1 "<path>"`，ops.cpp 再发 `.loc`。
// 也就是说**路径是产物的真实输入**：同内容、不同路径会编出不同的 mod.o。
// 旧键只有「名字 + 版本 + 源码内容哈希」，于是同内容不同路径共用一份缓存：
// 先 build a/p.py 再 build b/p.py，后者直接命中前者产物（"cached module
// __entry__"），运行打印 a/p.py。PYADAMAS_NO_PROGCACHE=1 仍复现 ⇒ 缺口在
// **模块缓存**这一层；progcache 的键由真实链接输入（每个 .o 内容摘要）推导，
// 路径一进 mod.o 它就自动区分，不需要单独加路径。
// 修法：把 canonical u.path 的哈希拼进目录键 —— 同一路径重复构建照常命中，
// 不同路径各有一份产物。manifest 的 source_hash/deps 校验保持不动。
// 回退：PYADAMAS_INC_PATH=0（键形状回到旧版，会带回上面这个 bug；仅用于
// A/B 与「旧缓存仍可复用」的过渡）。
bool path_scoped_module_cache() {
    static const bool on = [] {
        const char* v = std::getenv("PYADAMAS_INC_PATH");
        if (v != nullptr && v[0] == '0' && v[1] == '\0') return false;
        return true;
    }();
    return on;
}

// R67（T5 flake 根因修复）：模块缓存目录键是否带**目标 ABI**。默认开，=0 回退旧键。
//
// 动机（R66 完整 T5 实跑唯一失败项，已稳定复现）：win64 交叉构建与宿主构建
// 共享同一个模块缓存目录 —— 旧键只含「模块名 + 版本 + 源码哈希 + 工具链 +
// 源路径」，不含 target。两个 ABI 的 mod.o 字节根本不同：
//   * 宿主（x86_64-sysv）：ELF，`temp_stack` 等运行时全局按 %fs TLS 访问；
//   * win64：COFF，运行时全局按普通全局 `(%rip)` 非 TLS 访问（见
//     backend/call_rc.cpp::tls_sym）。
// manifest 里虽有 target 字段，但它是**事后**校验：读者 try_cache 时清单还是
// 宿主的（校验通过），随后另一 target 的写者把 mod.o 覆盖成另一 ABI 的对象，
// 读者到链接期才读到它 -> `ld: temp_stack: TLS definition in rt.o ...
// mismatches non-TLS reference in .../mod.o`（R66 完整 T5 实跑即此报错）。
// 修法：target 折进目录键，两个 ABI 的产物**共存**、互不覆盖（语义同工具链
// 分桶）。manifest 的 target 校验保留作双保险（旧键/回退路径仍正确判失效）。
// 回退：PYADAMAS_INC_TARGET=0（键形状回到旧版，会带回上面这个跨 ABI 覆盖）。
bool target_scoped_module_cache() {
    static const bool on = [] {
        const char* v = std::getenv("PYADAMAS_INC_TARGET");
        if (v != nullptr && v[0] == '0' && v[1] == '\0') return false;
        return true;
    }();
    return on;
}

void set_cache_paths(ModuleUnit& u) {
    // 键 = 逻辑名 + 模块版本 + **源码内容**哈希 [+ 工具链][+ 源路径]。
    //
    // 用内容哈希而不是直接拼路径：内容一变键就变，旧目录留给后续 GC/手动清理
    // （正确性由 manifest 的 source_hash/deps 校验兜底）。
    //
    // **路径也是输入**（R32 修）：产物里的 `__file__` 与调试信息抄了源文件
    // 绝对路径，所以同内容不同路径必须各有一份产物 —— 路径段由
    // path_scoped_module_cache 追加在键尾。原子写 + manifest 逐字段校验继续
    // 保证并发下不会读到别人的产物。
    // 键里带版本段：版本进 mangling，同源码不同版本编出的符号不同，
    // 不能共用产物（P0 版本恒为 "0"，但键的形状现在定死）。
    std::string key = sanitize_symbol(u.name) + "-v" +
                      sanitize_symbol(pyadamas::module_version()) + "-" +
                      pyadamas::hex64(pyadamas::fnv1a64(u.source));
    // R28：工具链分桶（默认开，=0 回退旧键）。哈希 toolchain_id() 而不是直接
    // 拼原串：id 里有 exe build-id/全部开关，长度不定且随机器变化；目录名只留
    // 16 hex。toolchain_id() 是进程内 static，只算一次。
    if (toolchain_scoped_module_cache())
        key += "-t" + pyadamas::hex64(pyadamas::fnv1a64(toolchain_id()));
    // R32：源路径进键（默认开，=0 回退旧键）。u.path 在 load_program 里已是
    // canonical_path 结果，与产物里内嵌的路径逐字节一致；因此同一文件经不同
    // 相对路径/软链访问时仍命中同一份（路径已规范化），不同文件则分开。
    if (path_scoped_module_cache())
        key += "-p" + pyadamas::hex64(pyadamas::fnv1a64(u.path));
    // R67：目标 ABI 进键（默认开，=0 回退旧键）。同一份源码在 host/win64 下
    // 各有自己的产物目录，避免并发时另一 ABI 的 mod.o 覆盖本 ABI 的条目
    // （见 target_scoped_module_cache 的注释）。
    if (target_scoped_module_cache())
        key += "-T" + pyadamas::hex64(pyadamas::fnv1a64(target_abi().name));
    u.cache_dir = cache_root() + "/" + key;
    u.asm_path = u.cache_dir + "/mod.s";
    u.obj_path = u.cache_dir + "/mod.o";
    u.iface_path = u.cache_dir + "/mod.pya";
    u.manifest_path = u.cache_dir + "/manifest";
    // 取缓存根共享锁：本进程存续期间，别的进程的淘汰不会删我们正在用的条目。
    cache_hold_module_lock(cache_root());
}
// ── 有界缓存淘汰（0.684）────────────────────────────────────────────────
// modcache / progcache 此前只有「加」没有「减」：源码哈希一变键就变，旧条目
// 永远留着（build/dev/modcache 实测 28 MB / 223 条且只增不减）。这里做
// best-effort 上界回收：写入条目后更新记账文件；超出条目数/总字节上限就
// 扫描一遍，按 mtime 从旧到新删到重新进入上限。删除失败（权限/竞态）静默
// 忽略 —— 缓存是纯优化，任何 IO 问题都不能影响编译。
void gc_at_exit_impl();  // atexit 的 GC 入口（定义在本文件后部）
namespace {
namespace fs = std::filesystem;
constexpr uint64_t k_default_max_entries = 512;
constexpr uint64_t k_default_max_mb = 512;
const char k_gc_state_name[] = ".cache_gc";
struct GcLimits {
    uint64_t max_entries = k_default_max_entries;
    uint64_t max_bytes = k_default_max_mb << 20;
    bool enabled() const { return max_entries != 0 || max_bytes != 0; }
};
uint64_t env_limit(const char* name, uint64_t fallback) {
    const char* v = std::getenv(name);
    if (!v || !*v) return fallback;
    auto o = parse_u64(v);
    return o ? *o : fallback;
}
const GcLimits& gc_limits() {
    // 进程内读一次 env；0 = 该项不限（两项都 0 则完全不记账、零开销）。
    static const GcLimits l = [] {
        GcLimits g;
        g.max_entries = env_limit("PYADAMAS_CACHE_MAX_ENTRIES", k_default_max_entries);
        const uint64_t mb = env_limit("PYADAMAS_CACHE_MAX_MB", k_default_max_mb);
        g.max_bytes = mb > (UINT64_MAX >> 20) ? UINT64_MAX : mb << 20;
        return g;
    }();
    return l;
}
std::string gc_state_path(const std::string& root) { return root + "/" + k_gc_state_name; }
bool read_gc_state(const std::string& root, uint64_t& entries, uint64_t& bytes) {
    std::ifstream in(gc_state_path(root), std::ios::binary);
    if (!in) return false;
    uint64_t e = 0, b = 0;
    if (!(in >> e >> b)) return false;
    entries = e;
    bytes = b;
    return true;
}
bool write_gc_state(const std::string& root, uint64_t entries, uint64_t bytes) {
    std::error_code ec;
    fs::create_directories(root, ec);
    return write_atomic(gc_state_path(root), pa_format("{} {}\n", entries, bytes));
}
// 单个条目的字节数：文件=size；目录=递归求和（容忍扫描期间的变化）。
uint64_t path_bytes(const fs::path& p) {
    std::error_code ec;
    if (fs::is_regular_file(p, ec)) {
        const auto sz = fs::file_size(p, ec);
        return ec ? 0 : static_cast<uint64_t>(sz);
    }
    if (!fs::is_directory(p, ec)) return 0;
    uint64_t total = 0;
    auto end = fs::recursive_directory_iterator();
    for (auto it = fs::recursive_directory_iterator(
             p, fs::directory_options::skip_permission_denied, ec);
         !ec && it != end; it.increment(ec)) {
        std::error_code e2;
        if (!it->is_regular_file(e2)) continue;
        const auto sz = it->file_size(e2);
        if (!e2) total += static_cast<uint64_t>(sz);
    }
    return total;
}
struct GcEntry {
    fs::path path;
    fs::file_time_type mtime;
    uint64_t bytes = 0;
};
// ── 跨进程并发安全（0.684 修）──────────────────────────────────
// 淘汰（扫描+删除）与「编译进程使用条目」必须互斥：多进程套件里，进程 B
// 的 GC 可能删掉进程 A 正在读/准备链接的 mod.o，导致 A 的编译失败。
// 只按 mtime 加宽限期不够：**缓存命中**的条目可能很旧却正被 A 使用，宽限期
// 保护不了。做法是 flock：
//   * 每个编译进程在 set_cache_paths（第一次解析条目路径）时对
//     <root>/.cache_lock 取共享锁 LOCK_SH，直到进程退出；
//   * 淘汰推迟到进程退出（atexit）：先放共享锁，再非阻塞独占锁
//     LOCK_EX|LOCK_NB；拿不到（还有编译在跑）就跳过，下次再收；
//   * 独占锁在手时扫描+删除，删除前再 stat 一次确认 mtime 没变。
// 因此任何时刻都不会删别的进程正在用的条目。最坏情况：长期持续有编译在跑
// 时暂时不淘汰（缓存可短暂超过上限），静默期后的下一次退出会收回到低水位。
struct LockState {
    int module_fd = -1;
    std::set<std::string> pending_roots;
    bool atexit_registered = false;
};
LockState& lock_state() {
    static LockState s;
    return s;
}
void register_atexit() {
    LockState& s = lock_state();
    if (s.atexit_registered) return;
    s.atexit_registered = true;
    std::atexit(gc_at_exit_impl);
}
int open_lock_file(const std::string& root) {
    std::error_code ec;
    fs::create_directories(root, ec);
    return ::open((root + "/.cache_lock").c_str(), O_RDWR | O_CREAT | O_CLOEXEC, 0644);
}
// 扫描 root 下的缓存条目：跳过点文件（含记账文件）、progcache 子树和临时文件。
void scan_entries(const std::string& root, std::vector<GcEntry>& out, uint64_t& total_bytes) {
    out.clear();
    total_bytes = 0;
    std::error_code ec;
    auto end = fs::directory_iterator();
    for (auto it = fs::directory_iterator(root, fs::directory_options::skip_permission_denied, ec);
         !ec && it != end; it.increment(ec)) {
        const std::string name = it->path().filename().string();
        if (name.empty() || name[0] == '.') continue;           // 记账文件/锁文件
        if (name == "progcache") continue;                       // 根目录下的程序缓存子树
        if (name.find(".tmp.") != std::string::npos) continue;  // 半成品
        std::error_code e2;
        const auto mt = fs::last_write_time(it->path(), e2);
        if (e2) continue;
        // 安全：并发编译可能正在写同一条目。条目以 manifest 最后落盘为
        // 「写完」标志 —— 没有 manifest 的目录不删（只有很老的半成品才
        // 当作失效条目回收，避免崩溃留下的目录永久占位）。
        std::error_code me;
        if (fs::is_directory(it->path(), me) &&
            !fs::exists(it->path() / "manifest", me)) {
            const auto age = fs::file_time_type::clock::now() - mt;
            if (age < std::chrono::hours(1)) continue;
        }
        const uint64_t bytes = path_bytes(it->path());
        out.push_back({it->path(), mt, bytes});
        total_bytes += bytes;
    }
}
// 独占锁下的真实扫描+淘汰（低水位 = 上限的 7/8，摊销下一次扫描）。
// 只按 mtime 从旧到新删；删除前再 stat 一次确认 mtime 没变（防御性）。
void gc_root_now(const std::string& root, const GcLimits& l) {
    const uint64_t low_entries =
        l.max_entries == 0 ? UINT64_MAX : l.max_entries - l.max_entries / 8;
    const uint64_t low_bytes =
        l.max_bytes == 0 ? UINT64_MAX : l.max_bytes - l.max_bytes / 8;
    std::vector<GcEntry> list;
    uint64_t bytes = 0;
    scan_entries(root, list, bytes);
    uint64_t entries = list.size();
    if ((l.max_entries == 0 || entries <= l.max_entries) &&
        (l.max_bytes == 0 || bytes <= l.max_bytes)) {
        // 记账可能被并发进程写偏大：顺手校正，避免以后每次退出都白扫一遍。
        write_gc_state(root, entries, bytes);
        return;
    }
    std::sort(list.begin(), list.end(),
              [](const GcEntry& a, const GcEntry& b) { return a.mtime < b.mtime; });
    for (const GcEntry& e : list) {
        if (entries <= low_entries && bytes <= low_bytes) break;
        std::error_code ec2;
        const auto mt2 = fs::last_write_time(e.path, ec2);
        if (ec2 || mt2 != e.mtime) continue;  // 扫描后被动过：这轮不删
        std::error_code ec;
        fs::remove_all(e.path, ec);
        if (ec) continue;  // 删除失败：静默忽略，下次再试
        entries -= 1;
        bytes -= std::min(bytes, e.bytes);
    }
    write_gc_state(root, entries, bytes);
}
}  // namespace

void cache_hold_module_lock(const std::string& root) {
    LockState& s = lock_state();
    if (s.module_fd >= 0) return;
    const int fd = open_lock_file(root);
    if (fd < 0) return;  // 打不开锁文件：退化为无锁（仍 best-effort）
    if (::flock(fd, LOCK_SH) != 0) {
        ::close(fd);
        return;
    }
    s.module_fd = fd;
}

void gc_at_exit_impl() {
    LockState& s = lock_state();
    // 本进程不再使用条目：先放共享锁，再尝试非阻塞独占锁（有编译在跑就跳过）。
    if (s.module_fd >= 0) ::flock(s.module_fd, LOCK_UN);
    for (const std::string& root : s.pending_roots) {
        const int fd = open_lock_file(root);
        if (fd < 0) continue;
        if (::flock(fd, LOCK_EX | LOCK_NB) != 0) {  // 还有进程持共享锁
            ::close(fd);
            continue;
        }
        gc_root_now(root, gc_limits());
        ::flock(fd, LOCK_UN);
        ::close(fd);
    }
    if (s.module_fd >= 0) {
        ::close(s.module_fd);
        s.module_fd = -1;
    }
}

void cache_evict_after_store(const std::string& root, const std::string& entry, bool existed) {
    const GcLimits& l = gc_limits();
    if (!l.enabled()) return;
    uint64_t entries = 0;
    uint64_t bytes = 0;
    if (!read_gc_state(root, entries, bytes)) {
        // 首次写入/记账文件损坏：扫一遍拿真实基线（只初始化，不删）。
        std::vector<GcEntry> list;
        scan_entries(root, list, bytes);
        entries = list.size();
    }
    if (!existed) {
        entries += 1;
        bytes += path_bytes(entry);
    }
    write_gc_state(root, entries, bytes);
    if ((l.max_entries != 0 && entries > l.max_entries) ||
        (l.max_bytes != 0 && bytes > l.max_bytes)) {
        // 真正淘汰推迟到进程退出（atexit），独占锁下做：并发编译期间绝不删
        // 别人正在用的条目。
        lock_state().pending_roots.insert(root);
        register_atexit();
    }
}

std::optional<uint64_t> parse_u64(const std::string& s) {
    try {
        size_t pos = 0;
        uint64_t v = std::stoull(s, &pos, 10);
        if (pos != s.size()) return std::nullopt;
        return v;
    } catch (...) {
        return std::nullopt;
    }
}
}  // namespace pyadamas
