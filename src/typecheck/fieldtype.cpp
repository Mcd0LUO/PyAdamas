// typecheck/fieldtype.cpp —— R31：隐式字段单态定型（PYADAMAS_FIELD_TY，默认开）
//
// 问题：`self.left = left` 这类没写标注的实例字段，第一轮检查时形参类型还是
// unknown（单态回填要等调用点），add_implicit_field 的 join 规则一旦见到
// unknown 就永远停在 unknown。字段类型 unknown 会让 attr 读、RC、函数 GC 帧
// 记录全部走动态/保守路径：binary_trees 的 __init__ 因此每轮都建保守 GC 帧
// + rc_dec_unknown（callgrind Ir 4.85M → 4.19M，−13.7%）。
//
// 判据（**全部满足才定型，任一不确定就保持 unknown**）：
//  1. 声明类：本模块定义（有 ClassDef）、complete、非 open、无基类/额外基类/
//     layout base、非 dataclass/enum/异常类、needs_dict=false、无类装饰器、
//     无 __setattr__/__delattr__、**没有子类**（子类方法里的 self.x 写会让
//     证据不全）；
//  2. 字段是本类声明的隐式字段（显式标注/继承来的字段一律不动）；
//  3. 所有写点都是「声明类自己的方法里写 self.x = v」；外部 obj.x = v、
//     子类写继承字段、动态 setattr 一律记 bad（放弃该字段定型）；
//  4. 每个写点的值类型**已知且非 None**（unknown 的值可能是堆指针也可能是整数，
//     None 只说明「还没赋值」）；
//  5. 所有写点值类型**完全相同**（type_eq，不做 join/拓宽）；
//  6. 本轮字段的最终类型与证据完全一致（防止写点之间的 join 拓宽后仍被定型）；
//  7. 类型可以跨轮重映射（只允许标量/容器/local class；含导入类/struct/函数
//     签名的 hint 丢弃——跨轮 ClassInfo 指针无法安全迁移）。
//
// 迭代：hints 跨轮携带，每轮在类体检查前预建带类型的隐式字段（先读后写的方法
// 也看得到类型）；每轮结束重新汇总证据并与上一轮 hints 比较，不同就再跑一轮
//（ClassInfo 按 AST ClassDef 指针重映射）。8 轮不收敛 → 丢弃全部 hints 回到
// unknown（fail-closed，绝不带着半收敛的字段类型降级）。
#include "typecheck/typecheck.h"

#include <algorithm>
#include <cstdlib>
#include <cstdio>
#include <string>
#include <unordered_map>
#include <vector>

namespace pyadamas {

bool field_ty_enabled() {
    // 默认开；PYADAMAS_FIELD_TY=0 关（产物逐字节回退到改动前）。
    // 只读一次：同一进程内 getenv 结果不变。
    static const bool on = [] {
        const char* v = std::getenv("PYADAMAS_FIELD_TY");
        return !(v && v[0] == '0' && v[1] == '\0');
    }();
    return on;
}

namespace {

bool field_dbg() {
    static const bool on = std::getenv("PYADAMAS_FIELD_TY_DEBUG") != nullptr;
    return on;
}

// 声明该字段的类：本类 → 基类链 → layout_base 前缀（与 ClassInfo::field 同序）。
ClassInfo* field_declaring_class(ClassInfo* cls, const std::string& name) {
    for (ClassInfo* p = cls; p; p = p->base)
        for (auto& f : p->fields)
            if (f.name == name) return p;
    for (ClassInfo* p = cls; p; p = p->base) {
        ClassInfo* lb = p->layout_base;
        if (!lb || lb == p->base) continue;
        for (auto& f : lb->fields)
            if (f.name == name) return lb;
    }
    return nullptr;
}

// hint 允许的叶子类型：机器字里没有需要跨轮迁移的指针身份。
bool hint_leaf_supported(const TypePtr& t) {
    switch (t->kind) {
        case TyKind::None:
        case TyKind::Bool:
        case TyKind::Int:
        case TyKind::I8:
        case TyKind::I16:
        case TyKind::I32:
        case TyKind::U8:
        case TyKind::U16:
        case TyKind::U32:
        case TyKind::U64:
        case TyKind::Float:
        case TyKind::Complex:
        case TyKind::Str:
        case TyKind::Bytes:
        case TyKind::Big: return true;
        default: return false;
    }
}

// hint 允许的容器外壳（元素递归检查）。
bool hint_container_kind(TyKind k) {
    switch (k) {
        case TyKind::List:
        case TyKind::Set:
        case TyKind::Dict:
        case TyKind::Tuple:
        case TyKind::Optional:
        case TyKind::Deque:
        case TyKind::Range:
        case TyKind::Buffer: return true;
        default: return false;
    }
}

// 能否作为 hint 跨轮携带：标量 / 容器(local class 元素) / local class 实例 /
// 类对象(local class)。导入类、struct、函数签名等一律不允许（fail-closed）。
bool hint_type_supported(const TypePtr& t, int depth) {
    if (!t || depth > 8) return false;
    if (hint_leaf_supported(t)) return true;
    if (t->kind == TyKind::Class) return t->cls && t->cls->def != nullptr;
    if (t->kind == TyKind::ClassObj) {
        if (t->sub.empty() || !t->sub[0] || t->sub[0]->kind != TyKind::Class) return false;
        return t->sub[0]->cls && t->sub[0]->cls->def != nullptr;
    }
    if (!hint_container_kind(t->kind)) return false;
    for (auto& s : t->sub)
        if (!hint_type_supported(s, depth + 1)) return false;
    return !t->sub.empty() || t->kind == TyKind::Tuple;
}

}  // namespace

void TypeChecker::record_field_write(ClassInfo* recv, const std::string& name,
                                     const Expr* site, TypePtr vt, bool internal_self) {
    if (!field_ty_enabled() || !recv || !site) return;
    ClassInfo* owner = field_declaring_class(recv, name);
    if (!owner || !owner->def) return;
    // 只统计隐式字段；显式标注的字段类型是契约，不参与定型。
    const FieldInfo* field = nullptr;
    for (auto& f : owner->fields)
        if (f.name == name) field = &f;
    if (!field || !field->implicit) return;
    // 只有「声明类自己的方法里写 self.x」是可信证据；其余写点（外部 obj.x、
    // 子类写继承字段）说明写集可能不全，整条字段放弃定型。
    const bool trusted = internal_self && owner == cur_class_;
    FieldSiteEvidence& ev = field_evidence_[owner->def][name][site];
    if (!trusted || !vt || is_unknown(vt) || vt->kind == TyKind::None) {
        if (field_dbg())
            std::fprintf(stderr, "[fieldty]   bad site %s.%s trusted=%d ty=%s\n",
                         owner->name.c_str(), name.c_str(), trusted ? 1 : 0,
                         vt ? type_name(vt).c_str() : "(null)");
        ev.bad = true;
        ev.ty.reset();
        return;
    }
    ev.bad = false;
    ev.ty = std::move(vt);
    if (field_dbg())
        std::fprintf(stderr, "[fieldty]   site %s.%s = %s\n", owner->name.c_str(),
                     name.c_str(), type_name(ev.ty).c_str());
}

bool TypeChecker::field_infer_class_ok(const ClassInfo* cls) const {
    auto no = [&](const char* why) {
        if (field_dbg())
            std::fprintf(stderr, "[fieldty] class %s: bail (%s)\n",
                         cls ? cls->name.c_str() : "?", why);
        return false;
    };
    if (!cls || !cls->def || cls->imported()) return no("not local def");
    if (!cls->complete) return no("incomplete");
    if (!cls->def->decorators.empty()) return no("class decorator");
    if (cls->open) return no("open");
    if (cls->needs_dict) return no("needs_dict");
    if (cls->is_dataclass) return no("dataclass");
    if (cls->is_enum) return no("enum");
    if (cls->is_exception_class) return no("exception class");
    // 只收「无基类、无额外基类、无 layout base」的扁平类：继承会引入子类写
    // 继承字段、基类方法写子类字段等看不见的写点。
    if (cls->base || !cls->extra_bases.empty() || cls->layout_base) return no("inherits");
    // 动态属性协议：__setattr__/__delattr__ 会绕过静态字段写路径。
    if (cls->method("__setattr__") || cls->method("__delattr__")) return no("setattr");
    // 有子类：子类方法里的 self.<继承字段> 写不纳入证据（保守）。
    for (auto& other : all_classes_) {
        if (!other || other.get() == cls) continue;
        if (other->is_subclass_of(cls)) return no("has subclass");
        if (std::ranges::find(other->mro, cls) != other->mro.end()) return no("has subclass(mro)");
    }
    return true;
}

ClassInfo* TypeChecker::class_for_def(const ClassDef* def) const {
    auto it = class_by_def_.find(def);
    return it == class_by_def_.end() ? nullptr : it->second;
}

TypePtr TypeChecker::remap_hint_type(const TypePtr& t, int depth) const {
    if (!t || depth > 8) return nullptr;
    if (hint_leaf_supported(t)) return t;
    switch (t->kind) {
        case TyKind::Class: {
            auto it = t->cls ? hint_old_defs_.find(t->cls) : hint_old_defs_.end();
            if (it == hint_old_defs_.end() || !it->second) return nullptr;
            ClassInfo* cur = class_for_def(it->second);
            return cur ? mk_class(cur) : nullptr;
        }
        case TyKind::ClassObj: {
            if (t->sub.empty() || !t->sub[0]) return nullptr;
            TypePtr inner = remap_hint_type(t->sub[0], depth + 1);
            if (!inner || inner->kind != TyKind::Class) return nullptr;
            return mk_class_obj(inner);
        }
        default: break;
    }
    if (!hint_container_kind(t->kind)) return nullptr;
    auto out = std::make_shared<Type>(*t);
    out->sub.clear();
    for (auto& s : t->sub) {
        TypePtr r = remap_hint_type(s, depth + 1);
        if (!r) return nullptr;
        out->sub.push_back(std::move(r));
    }
    return out;
}

void TypeChecker::apply_field_hints(ClassInfo& cls) {
    if (!field_ty_enabled() || field_hint_disabled_ || !cls.def) return;
    auto it = field_hints_.find(cls.def);
    if (field_dbg())
        std::fprintf(stderr, "[fieldty] apply class %s hints=%zu found=%d olddefs=%zu\n",
                     cls.name.c_str(), field_hints_.size(), it != field_hints_.end() ? 1 : 0,
                     hint_old_defs_.size());
    if (it == field_hints_.end()) return;
    // 名字排序：字段顺序决定对象布局，必须跨轮/跨构建确定（unordered_map
    // 迭代顺序不稳定）。
    std::vector<std::string> names;
    names.reserve(it->second.size());
    for (auto& [n, ty] : it->second) {
        (void)ty;
        names.push_back(n);
    }
    std::sort(names.begin(), names.end());
    for (auto& n : names) {
        if (cls.field_index(n) >= 0) continue;      // 显式字段/继承字段优先
        if (cls.method(n)) continue;                // 同名方法：不能是字段
        if (cls.property(n)) continue;              // @property 名字
        TypePtr ty = remap_hint_type(it->second.at(n), 0);
        if (field_dbg())
            std::fprintf(stderr, "[fieldty]   precreate %s.%s -> %s\n", cls.name.c_str(),
                         n.c_str(), ty ? type_name(ty).c_str() : "(remap failed)");
        if (!ty || is_unknown(ty)) continue;
        FieldInfo fi;
        fi.name = n;
        fi.implicit = true;
        fi.hinted = true;
        fi.ty = std::move(ty);
        cls.fields.push_back(std::move(fi));
    }
}

bool TypeChecker::collect_field_hints() {
    if (!field_ty_enabled()) return false;
    if (field_hint_disabled_) return false;
    if (field_hint_rounds_ >= 8) {
        // 迭代上限：fail-closed。丢弃全部 hints，再跑一轮回到全 unknown 的行为。
        field_hint_disabled_ = true;
        bool had = !field_hints_.empty();
        field_hints_.clear();
        hint_old_defs_.clear();
        return had;
    }
    ++field_hint_rounds_;

    if (field_dbg())
        std::fprintf(stderr, "[fieldty] round %d: evidence classes=%zu hints=%zu\n",
                     field_hint_rounds_, field_evidence_.size(), field_hints_.size());

    // 1) 把上一轮 hints 重映射进本代（hint_old_defs_ 是上一代 ClassInfo → ClassDef）。
    //    重映射后的类型与「本轮实际可用」一致，后面直接和候选比较；下一轮携带
    //    的也是本代指针，旧代 ClassInfo 只需要活到本轮结束。
    decltype(field_hints_) applied;
    bool remap_lost = false;
    for (auto& [def, by_name] : field_hints_) {
        ClassInfo* cls = class_for_def(def);
        if (!cls) {
            remap_lost = true;
            continue;
        }
        for (auto& [name, ty] : by_name) {
            TypePtr r = remap_hint_type(ty, 0);
            if (!r || is_unknown(r)) {
                remap_lost = true;
                continue;
            }
            applied[def][name] = std::move(r);
        }
    }

    // 2) 由写点证据汇总候选。宽限轮：有 bad 写点也先给一次 hint —— 典型
    //    `self.n = self.n + 1` 第一轮读自己字段是 unknown，证据要等 hint 生效
    //    后才可信。同一字段第二次仍带 bad → 永久放弃（见 retried）。
    decltype(field_hints_) next;
    bool grace = false;
    for (auto& [def, by_name] : field_evidence_) {
        ClassInfo* cls = class_for_def(def);
        if (!cls || !field_infer_class_ok(cls)) continue;
        for (auto& [name, sites] : by_name) {
            const FieldInfo* field = nullptr;
            for (auto& f : cls->fields)
                if (f.name == name) field = &f;
            if (!field || !field->implicit) continue;
            TypePtr uniq;
            bool bad = false;
            bool conflict = false;
            for (auto& [site, ev] : sites) {
                (void)site;
                if (ev.bad || !ev.ty) {
                    bad = true;
                    continue;
                }
                if (!uniq)
                    uniq = ev.ty;
                else if (!type_eq(uniq, ev.ty)) {
                    conflict = true;
                    break;
                }
            }
            if (conflict || !uniq || !hint_type_supported(uniq, 0)) {
                if (field_dbg())
                    std::fprintf(stderr, "[fieldty]   skip %s.%s conflict=%d ty=%s\n",
                                 cls->name.c_str(), name.c_str(), conflict ? 1 : 0,
                                 uniq ? type_name(uniq).c_str() : "(null)");
                continue;
            }
            auto& retried = field_hint_retried_[def][name];
            if (bad && retried) {
                if (field_dbg())
                    std::fprintf(stderr, "[fieldty]   reject %s.%s (bad persists)\n",
                                 cls->name.c_str(), name.c_str());
                continue;
            }
            // 本轮字段若已是具体类型，必须与证据一致（写点之间的 join 可能把
            // hint 拓宽；不一致说明有余下的不确定因素，放弃定型）。字段仍是
            // unknown 是正常情况：第一轮还没有 hint，或本轮 hint 没消费到
            //（预建失败），候选就靠证据本身。
            if (field->ty && !is_unknown(field->ty) && !type_eq(field->ty, uniq)) continue;
            if (field_dbg())
                std::fprintf(stderr, "[fieldty]   candidate %s.%s = %s (bad=%d field ty %s)\n",
                             cls->name.c_str(), name.c_str(), type_name(uniq).c_str(),
                             bad ? 1 : 0, type_name(field->ty).c_str());
            if (bad) {
                retried = true;
                grace = true;
            }
            next[def][name] = std::move(uniq);
        }
    }

    // 3) 与「本轮实际可用的 hints」比较（两边都是本代类型，Class 指针同代可比）。
    bool changed = remap_lost;
    if (!changed) {
        if (next.size() != applied.size()) {
            changed = true;
        } else {
            for (auto& [def, by_name] : next) {
                auto it = applied.find(def);
                if (it == applied.end() || it->second.size() != by_name.size()) {
                    changed = true;
                    break;
                }
                for (auto& [name, ty] : by_name) {
                    auto jt = it->second.find(name);
                    if (jt == it->second.end() || !type_eq(ty, jt->second)) {
                        changed = true;
                        break;
                    }
                }
                if (changed) break;
            }
        }
    }
    if (!changed && !grace) {
        // 收敛：把 hints 刷新成本代（下一轮若还有 replay 可直接用）。
        field_hints_ = std::move(applied);
        hint_old_defs_.clear();
        for (auto& c : all_classes_)
            if (c && c->def) hint_old_defs_.emplace(c.get(), c->def);
        for (auto& [n, c] : classes_) {
            (void)n;
            if (c && c->def) hint_old_defs_.emplace(c.get(), c->def);
        }
        return false;
    }
    // changed=false 但 grace=true：类型没变，只需把 hints 刷新成本代（applied），
    // 下一轮带着本代指针继续验证 bad 写点。
    field_hints_ = changed ? std::move(next) : std::move(applied);
    hint_old_defs_.clear();
    for (auto& c : all_classes_)
        if (c && c->def) hint_old_defs_.emplace(c.get(), c->def);
    for (auto& [n, c] : classes_) {
        (void)n;
        if (c && c->def) hint_old_defs_.emplace(c.get(), c->def);
    }
    return true;
}

}  // namespace pyadamas
