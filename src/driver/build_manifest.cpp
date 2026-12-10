// driver/build_manifest.cpp —— 增量缓存清单读写（0.753 从 build.cpp 拆出）
#include "driver/build_manifest.h"

#include "driver/build.h"
#include "driver/build_cache.h"
#include "driver/progcache.h"
#include "driver/util.h"
#include "driver/modules.h"

#include <cstdio>
#include <filesystem>
#include <fstream>
#include <sstream>

#include "common/target_abi.h"
#include "driver/link.h"

namespace pyadamas {

std::optional<Manifest> read_manifest(const ModuleUnit& u) {
    std::ifstream in(u.manifest_path, std::ios::binary);
    if (!in) return std::nullopt;
    std::string line;
    // 2：加入 target（目标 ABI）字段；3：加入 modulever（模块版本坐标）。
    // 旧版清单一律判失效（字段缺失 → 保守重编，绝不误命中）。
    if (!std::getline(in, line) || line != "pyadamasmanifest 3") return std::nullopt;
    Manifest m;
    bool abi_ok = false;
    while (std::getline(in, line)) {
        std::istringstream ss(line);
        std::string tag;
        ss >> tag;
        if (tag == "abi") {
            std::string v;
            ss >> v;
            abi_ok = v == std::to_string(pyadamas::kModuleAbiVersion);
        } else if (tag == "source") {
            std::string v;
            ss >> v;
            auto h = parse_u64(v);
            if (!h) return std::nullopt;
            m.source_hash = *h;
        } else if (tag == "opt") {
            std::string v;
            ss >> v;
            auto o = parse_u64(v);
            if (!o) return std::nullopt;
            m.opt = static_cast<int>(*o);
        } else if (tag == "fastmath") {
            std::string v;
            ss >> v;
            auto o = parse_u64(v);
            if (!o) return std::nullopt;
            m.fast_math = static_cast<int>(*o);
        } else if (tag == "zerocostexc") {
            std::string v;
            ss >> v;
            auto o = parse_u64(v);
            if (!o) return std::nullopt;
            m.zero_cost_exc = static_cast<int>(*o);
        } else if (tag == "unknownindex") {
            std::string v;
            ss >> v;
            auto o = parse_u64(v);
            if (!o) return std::nullopt;
            m.unknown_index = *o != 0;
        } else if (tag == "raopt") {
            std::string v;
            ss >> v;
            auto o = parse_u64(v);
            if (!o) return std::nullopt;
            m.ra_opt = static_cast<int>(*o);
        } else if (tag == "vect") {
            std::string v;
            ss >> v;
            auto o = parse_u64(v);
            if (!o) return std::nullopt;
            m.vect = static_cast<int>(*o);
        } else if (tag == "vectff") {
            std::string v;
            ss >> v;
            auto o = parse_u64(v);
            if (!o) return std::nullopt;
            m.vect_fastfloat = static_cast<int>(*o);
        } else if (tag == "avx2") {
            std::string v;
            ss >> v;
            auto o = parse_u64(v);
            if (!o) return std::nullopt;
            m.avx2 = static_cast<int>(*o);
        } else if (tag == "loopopt") {
            std::string v;
            ss >> v;
            auto o = parse_u64(v);
            if (!o) return std::nullopt;
            m.loop_opt = static_cast<int>(*o);
        } else if (tag == "inlineopt") {
            std::string v;
            ss >> v;
            auto o = parse_u64(v);
            if (!o) return std::nullopt;
            m.inline_opt = static_cast<int>(*o);
        } else if (tag == "borrowopt") {
            std::string v;
            ss >> v;
            auto o = parse_u64(v);
            if (!o) return std::nullopt;
            m.borrow_opt = static_cast<int>(*o);
        } else if (tag == "listsuffix") {
            std::string v;
            ss >> v;
            auto o = parse_u64(v);
            if (!o) return std::nullopt;
            m.list_suffix = static_cast<int>(*o);
        } else if (tag == "striadd") {
            std::string v;
            ss >> v;
            auto o = parse_u64(v);
            if (!o) return std::nullopt;
            m.str_iadd = static_cast<int>(*o);
        } else if (tag == "strjoinown") {
            std::string v;
            ss >> v;
            auto o = parse_u64(v);
            if (!o) return std::nullopt;
            m.str_join_own = static_cast<int>(*o);
        } else if (tag == "strbuilder") {
            std::string v;
            ss >> v;
            auto o = parse_u64(v);
            if (!o) return std::nullopt;
            m.str_builder = static_cast<int>(*o);
        } else if (tag == "typetags") {
            std::string v;
            ss >> v;
            auto o = parse_u64(v);
            if (!o) return std::nullopt;
            m.type_tags = static_cast<int>(*o);
        } else if (tag == "dynamicbig") {
            std::string v;
            ss >> v;
            if (v != "0" && v != "1") return std::nullopt;
            m.dynamic_big = v == "1";
        } else if (tag == "langgaps") {
            std::string v;
            ss >> v;
            auto o = parse_u64(v);
            if (!o) return std::nullopt;
            m.lang_gaps = static_cast<int>(*o);
        } else if (tag == "csymdefault") {
            std::string v;
            ss >> v;
            auto o = parse_u64(v);
            if (!o) return std::nullopt;
            m.c_sym_default = *o != 0;
        } else if (tag == "modulever") {
            ss >> m.module_version;
        } else if (tag == "target") {
            ss >> m.target;
        } else if (tag == "toolchain") {
            ss >> m.toolchain;
        } else if (tag == "dep") {
            std::string name, hash;
            ss >> name >> hash;
            if (name.empty() || hash.empty()) return std::nullopt;
            m.deps[name] = hash;
        }
    }
    if (!abi_ok) return std::nullopt;
    // 缺 target/modulever 的清单（旧格式/写了一半）保守判失效：宁可重编，
    // 不可误命中。
    if (m.target.empty() || m.module_version.empty()) return std::nullopt;
    return m;
}

void write_manifest(const Program& p, const ModuleUnit& u) {
    std::error_code ec;
    const bool entry_existed = std::filesystem::exists(u.manifest_path);
    std::filesystem::create_directories(u.cache_dir, ec);
    std::ostringstream out;
    out << "pyadamasmanifest 3\n";
    out << "abi " << pyadamas::kModuleAbiVersion << "\n";
    out << "source " << pyadamas::fnv1a64(u.source) << "\n";
    out << "opt " << p.opt << "\n";
    out << "fastmath " << (p.fast_math ? 1 : 0) << "\n";
    out << "zerocostexc " << (p.zero_cost_exc ? 1 : 0) << "\n";
    out << "unknownindex " << (u.needs_unknown_index ? 1 : 0) << "\n";
    out << "raopt " << (p.ra_opt ? 1 : 0) << "\n";
    out << "vect " << (p.vect ? 1 : 0) << "\n";
    out << "vectff " << (p.vect_fastfloat ? 1 : 0) << "\n";
    out << "avx2 " << avx2_emit_tag() << "\n";
    out << "loopopt " << p.loop_opt << "\n";
    out << "inlineopt " << (p.inline_opt ? 1 : 0) << "\n";
    out << "borrowopt " << (p.borrow_opt ? 1 : 0) << "\n";
    out << "striadd " << (p.str_iadd ? 1 : 0) << "\n";
    out << "listsuffix " << (p.list_suffix ? 1 : 0) << "\n";
    out << "strjoinown " << (p.str_join_own ? 1 : 0) << "\n";
    out << "strbuilder " << (p.str_builder ? 1 : 0) << "\n";
    out << "typetags " << (p.type_tags ? 1 : 0) << "\n";
    out << "dynamicbig " << (p.needs_dynamic_big ? 1 : 0) << "\n";
    out << "langgaps " << (p.lang_gaps ? 1 : 0) << "\n";
    out << "csymdefault " << (u.uses_c_sym_default ? 1 : 0) << "\n";
    out << "target " << target_abi().name << "\n";
    out << "modulever " << sanitize_symbol(pyadamas::module_version()) << "\n";
    out << "toolchain " << toolchain_id() << "\n";
    for (auto& d : u.deps) {
        auto it = p.units.find(d);
        std::string hash = (it != p.units.end() && it->second->info)
                               ? it->second->info->interface_hash
                               : "";
        out << "dep " << d << " " << hash << "\n";
    }
    // 有界淘汰（0.684）：条目落盘后记账；超限时按 mtime 从旧到新回收。
    // best-effort：任何失败静默，不影响本次编译结果。
    if (write_atomic(u.manifest_path, out.str()))
        cache_evict_after_store(cache_root(), u.cache_dir, entry_existed);
}

}  // namespace pyadamas
