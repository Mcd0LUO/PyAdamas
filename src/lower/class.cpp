// lower/class.cpp —— 类属性、类定义与构造包装
#include "lower/impl.h"
#include <algorithm>
#include <cstdio>

#include "opt/opt.h"
#include "common/pa_format.h"
#include <unordered_map>
#include <map>

namespace pyadamas {

int Lowerer::class_attr_global(const ClassInfo* owner, const std::string& name, TypePtr ty) {
    auto& m = class_attr_globals_[owner];
    auto it = m.find(name);
    if (it != m.end()) {
        // 先用到后定义（方法体里读类属性）：把后来才知道的类型补上
        int gi = it->second;
        if (ty && mod_.globals[static_cast<size_t>(gi)].ty &&
            mod_.globals[static_cast<size_t>(gi)].ty->kind == TyKind::Unknown)
            mod_.globals[static_cast<size_t>(gi)].ty = ty;
        return gi;
    }
    std::string sym = pa_format("__pa_cattr_{}_{}", owner->name, name);
    int gi = global_idx_as(sym, ty);
    m.emplace(name, gi);
    return gi;
}

// A8-3：类属性「声明者那份」的存储槽。导入类的类属性真实存储在**定义模块**
// 的隐藏全局里，接口带了解析好的符号名：声明成外部全局直接引用。以前这里
// 无条件按本模块分配，于是导入方读到自己模块的空槽（0 / 空串）。
int Lowerer::class_attr_decl_slot(const ClassAttrInfo* ca) {
    if (!ca->external_symbol.empty())
        return extern_global(ca->external_symbol,
                             pa_format("{}.{}", ca->owner ? ca->owner->name : "?",
                                         ca->name),
                             ca->ty);
    return class_attr_global(ca->owner, ca->name, ca->ty);
}

// 类属性的存储位置。
//   声明者：自己就是唯一那份，没有标志位。
//   赋过值的子类：有自己的槽 + 「已拥有」标志；标志为 0 时读父类那份。
//   其余子类：直接读声明者那份（Python 的类属性继承就是这个语义）。
Lowerer::ClassAttrStorage Lowerer::class_attr_storage(const ClassInfo* recv,
                                                      const ClassAttrInfo* ca) {
    ClassAttrStorage st;
    if (!recv || recv == ca->owner) {
        st.slot = class_attr_decl_slot(ca);
        return st;
    }
    if (recv->cowed_attrs.count(ca->name)) {
        st.slot = class_attr_global(recv, ca->name, ca->ty);
        std::string sym = pa_format("__pa_cattr_own_{}_{}", recv->name, ca->name);
        st.flag = global_idx_as(sym, t_int());
        st.parent = class_attr_decl_slot(ca);
        return st;
    }
    // 沿 base 链向上找第一个 COW 祖先（0.622）：B.x = 2 之后，C.x / a.x（a: A = C()）
    // 都必须看到 2。原来直接回退到 ca->owner，跳过了中间基类的 COW 副本。
    for (const ClassInfo* m = recv->base; m; m = m->base) {
        if (m == ca->owner) break;
        if (m->cowed_attrs.count(ca->name)) return class_attr_storage(m, ca);
    }
    return class_attr_storage(ca->owner, ca);
}

int Lowerer::class_attr_slot(const ClassInfo* recv, const ClassAttrInfo* ca) {
    return class_attr_storage(recv, ca).slot;
}

// 读类属性：有标志位的类要先看「自己那份」是否已经存在。
VReg Lowerer::class_attr_load(const ClassInfo* recv, const ClassAttrInfo* ca) {
    ClassAttrStorage st = class_attr_storage(recv, ca);
    if (st.flag < 0) return load_global(st.slot, ca->ty);

    int tmp = new_borrow_slot(ca->ty);
    int own = new_block("cattr.own");
    int parent = new_block("cattr.parent");
    int end = new_block("cattr.end");

    VReg f = load_global(st.flag, t_int());
    Inst br;
    br.op = IrOp::Branch;
    br.a = f;
    br.target = own;
    br.target2 = parent;
    emit(std::move(br));

    switch_to(own);
    store_borrow_slot(tmp, load_global(st.slot, ca->ty));
    Inst j1;
    j1.op = IrOp::Jump;
    j1.target = end;
    emit(std::move(j1));

    switch_to(parent);
    store_borrow_slot(tmp, load_global(st.parent, ca->ty));
    Inst j2;
    j2.op = IrOp::Jump;
    j2.target = end;
    emit(std::move(j2));

    switch_to(end);
    return load_slot(tmp, ca->ty);
}

// 写类属性：通过子类第一次写时置位标志，从此读的就是本类这一份。
void Lowerer::class_attr_store(const ClassInfo* recv, const ClassAttrInfo* ca, VReg v,
                               TypePtr vty) {
    ClassAttrStorage st = class_attr_storage(recv, ca);
    v = coerce(v, vty, ca->ty);
    store_global(st.slot, v);
    if (st.flag >= 0) store_global(st.flag, const_int(1));
}

// 实例读类属性：静态类型可能只是基类，值却是子类，所以要按运行期类号
// 派发。没有任何子类覆盖这个属性时退化成一次直接读，不产生额外开销。
VReg Lowerer::class_attr_load_dyn(VReg obj, const ClassInfo* stat, const ClassAttrInfo* ca) {
    std::vector<std::pair<const ClassInfo*, const ClassAttrInfo*>> overrides;
    for (auto& [name, ptr] : classes_) {
        const ClassInfo* k = ptr.get();
        if (!k || k == stat) continue;
        bool derived = false;
        for (const ClassInfo* m : k->mro)
            if (m == stat) { derived = true; break; }
        if (!derived) continue;
        const ClassAttrInfo* kca = k->class_attr(ca->name);
        if (!kca) continue;
        // 所有派生类都进链（0.622）：k 自己没覆盖时，class_attr_storage(k, ca)
        // 会沿 base 链找到最近的 COW 祖先（B.x = 2 之后 C 也要看到 2）。
        // 原来这里跳过「自己没覆盖」的类，运行期命中的是 C 时就会退回 A 的旧值。
        overrides.push_back({k, kca});
    }
    // classes_ 是 unordered_map：不排序的话，类属性动态派发的 if-链顺序随哈希桶变化，
    // 生成的代码会因此漂移（difftest 曾在跨 TU 时抓到过同类问题）。
    std::sort(overrides.begin(), overrides.end(),
              [](const auto& a, const auto& b) { return a.first->name < b.first->name; });
    if (overrides.empty()) return class_attr_load(stat, ca);

    int tmp = new_borrow_slot(ca->ty);
    int end = new_block("cattr.dyn.end");
    VReg cid = call_runtime(RtFn::ObjClassId, t_int(), {obj});
    for (auto& [k, kca] : overrides) {
        auto idit = class_ids_.find(k);
        if (idit == class_ids_.end()) continue;
        int hit = new_block("cattr.dyn.hit");
        int next = new_block("cattr.dyn.next");

        Inst cmp;
        cmp.op = IrOp::Cmp;
        cmp.cop = CmpKind::Eq;
        cmp.a = cid;
        cmp.b = const_int(idit->second);
        VReg eq = def(t_bool(), std::move(cmp));

        Inst br;
        br.op = IrOp::Branch;
        br.a = eq;
        br.target = hit;
        br.target2 = next;
        emit(std::move(br));

        switch_to(hit);
        store_borrow_slot(tmp, class_attr_load(k, kca));
        Inst j;
        j.op = IrOp::Jump;
        j.target = end;
        emit(std::move(j));

        switch_to(next);
    }
    // 所有子类都没命中：用静态类型那一份
    store_borrow_slot(tmp, class_attr_load(stat, ca));
    Inst jd;
    jd.op = IrOp::Jump;
    jd.target = end;
    emit(std::move(jd));

    switch_to(end);
    return load_slot(tmp, ca->ty);
}

// `C.x` / `cls.x`：接收者是类本身。类名不是可求值的值，属性访问必须
// 在降级阶段就分流，不能先 expr(接收者)。
bool Lowerer::is_class_receiver(const Attribute& a) {
    auto* n = dynamic_cast<Name*>(a.value.get());
    if (!n) return false;
    if (!st_->class_self_name.empty() && n->id == st_->class_self_name) return true;
    if (is_bound_here(n->id)) return false;
    return classes_.count(n->id) > 0;
}

// 类接收者对应的类。@classmethod 的 cls 要用本帧静态绑定的那个类，
// 不能信类型检查记下的「声明它的类」——子类特化副本里那已经过时了。
const ClassInfo* Lowerer::class_receiver_cls(const Attribute& a, TypePtr ot) {
    if (auto* n = dynamic_cast<Name*>(a.value.get())) {
        if (!st_->class_self_name.empty() && n->id == st_->class_self_name)
            return st_->class_self_ty;
        if (!is_bound_here(n->id)) {
            auto it = classes_.find(n->id);
            if (it != classes_.end() && it->second) return it->second.get();
        }
    }
    return (ot && ot->kind == TyKind::Class) ? ot->cls : nullptr;
}

void Lowerer::lower_classdef(ClassDef& c) {
    auto it = classes_.find(c.name);
    if (it == classes_.end()) return;
    const ClassInfoPtr& ci = it->second;
    auto cid_it = class_ids_.find(ci.get());
    if (cid_it == class_ids_.end()) {
        unsupported(c, "'class' inside a function");
        return;
    }
    int cid = cid_it->second;
    if (ci->is_exception_class) {
        // 注册父子关系供 except 按类型匹配。富异常（有字段/方法）另外走
        // 下面的普通类布局建 vtable/字段；pass-only 保持扁平。
        if (!c.decorators.empty()) {
            err(c.line, c.col, "class decorators on exception classes are not supported yet");
            return;
        }
        call_void(RtFn::ExcRegister, {const_str(ci->name), const_str(ci->exc_parent)});
        // P4（lang_gaps）：pass-only 异常类当值用时（suppress(MyErr) 等）
        // 仍需运行期类对象单例——继续走下面的类对象创建（无方法/字段，
        // vtable 计划为空）。门控关或没当值用时保持旧的早退，一字不变。
        if (!ci->is_rich_exception && !(opts_.lang_gaps && ci->value_used)) return;
        // 富异常：继续建 vtable 实例布局。
    }
    // 类体语句在下面按执行语义降级；类命名空间未建模，赋值走模块全局。

    // 按 (name, kind) 汇总 MRO 上所有槽：不同模块可能给同名方法分了不同
    // 槽，一个实现要写进该 key 的全部槽；不同 key 抢同一个槽才是冲突。
    struct SlotPlan {
        std::vector<int> slots;
        bool own = false;
        bool has_winner = false;
        int fidx = -1;
        std::string ext;
    };
    std::map<std::string, SlotPlan> plans;
    std::map<int, std::string> slot_owner;
    auto& cv = mod_.classes[cid].vtable;
    auto& cext = mod_.classes[cid].vtable_ext;
    auto add_slot = [&](SlotPlan& p, int slot, const std::string& key) {
        if (slot < 0 || slot >= static_cast<int>(cv.size())) return;
        auto oit = slot_owner.find(slot);
        if (oit != slot_owner.end() && oit->second != key) {
            err(c.line, c.col,
                pa_format("method slot {} is used by both '{}' and '{}'", slot, oit->second,
                            key));
            return;
        }
        slot_owner[slot] = key;
        if (std::find(p.slots.begin(), p.slots.end(), slot) == p.slots.end())
            p.slots.push_back(slot);
    };
    for (size_t mi = 1; mi < ci->mro.size(); ++mi) {
        const ClassInfo* k = ci->mro[mi];
        if (!k) continue;
        auto kit = class_ids_.find(k);
        for (const MethodInfo& km : k->methods) {
            if (km.slot < 0) continue;
            std::string key = method_slot_key(km.name, km.kind);
            SlotPlan& p = plans[key];
            add_slot(p, km.slot, key);
            for (int a : km.aliases) add_slot(p, a, key);
            if (p.has_winner) continue;
            if (kit != class_ids_.end()) {
                const auto& kv = mod_.classes[kit->second].vtable;
                const auto& ke = mod_.classes[kit->second].vtable_ext;
                if (km.slot < static_cast<int>(kv.size()) && kv[km.slot] >= 0) {
                    p.fidx = kv[km.slot];
                    p.has_winner = true;
                } else if (km.slot < static_cast<int>(ke.size()) && !ke[km.slot].empty()) {
                    p.ext = ke[km.slot];
                    p.has_winner = true;
                }
            } else if (k->imported()) {
                p.ext = module_class_method_symbol(k->origin_module, k->external_name(),
                                                   km.slot);
                p.has_winner = true;
            }
        }
    }
    // 本类声明的方法：同一 key 的全部槽稍后都写自己的实现。
    for (auto& m : ci->methods) {
        if (m.slot < 0 || m.decorated) continue;
        std::string key = method_slot_key(m.name, m.kind);
        SlotPlan& p = plans[key];
        add_slot(p, m.slot, key);
        for (int a : m.aliases) add_slot(p, a, key);
        p.own = true;
    }
    // 先填继承来的 winner。
    for (auto& [key, p] : plans) {
        if (p.own || !p.has_winner) continue;
        for (int slot : p.slots) {
            if (p.fidx >= 0) {
                cv[slot] = p.fidx;
                if (slot < static_cast<int>(cext.size())) cext[slot].clear();
            } else if (!p.ext.empty()) {
                cext[slot] = p.ext;
            }
        }
    }

    // 自定义装饰器方法：方法体照常编译，但 vtable 槽不填；类创建时把
    // 装饰器链的结果写进类属性，调用点走类属性的间接调用。
    std::unordered_map<std::string, int> decorated_methods;
    std::map<std::string, int> own_fidx;
    for (auto& m : ci->methods) {
        if (!m.def) continue;
        if (!m.decorated && !m.def->decorators.empty() && m.kind == MethodKind::Normal) {
            err(m.def->line, m.def->col,
                "only @staticmethod / @property method decorators are supported");
            continue;
        }
        std::string label = pa_format("{}_{}_{}", c.name, m.name, mod_.funcs.size());
        int fidx = compile_function_body(*m.def, m.sig, label, ci.get());
        if (m.decorated) {
            decorated_methods[m.name] = fidx;
        } else if (m.slot >= 0 &&
                   m.slot < static_cast<int>(mod_.classes[cid].vtable.size())) {
            mod_.classes[cid].vtable[static_cast<size_t>(m.slot)] = fidx;
            if (m.slot < static_cast<int>(mod_.classes[cid].vtable_ext.size()))
                mod_.classes[cid].vtable_ext[static_cast<size_t>(m.slot)].clear();
            own_fidx[method_slot_key(m.name, m.kind)] = fidx;
        }
    }

    // 继承来的 @classmethod 按本类再编一份：cls 静态绑定到本类，所以
    // Sub.make() 构造的是 Sub 而不是 Base。不这么做的话，所有子类
    // 共用基类那份实现，工厂方法就永远返回基类实例。
    for (const ClassInfo* k : ci->mro) {
        if (k == ci.get()) continue;
        for (const MethodInfo& km : k->methods) {
            if (km.kind != MethodKind::ClassMethod || !km.def || km.slot < 0) continue;
            // 被更靠前的类（含本类自己）覆盖了，不重复编
            if (ci->method(km.name) != &km) continue;
            if (km.slot >= static_cast<int>(mod_.classes[cid].vtable.size())) continue;
            std::string label = pa_format("{}_{}_{}", c.name, km.name, mod_.funcs.size());
            int fidx = compile_function_body(*km.def, km.sig, label, ci.get());
            mod_.classes[cid].vtable[static_cast<size_t>(km.slot)] = fidx;
            if (km.slot < static_cast<int>(mod_.classes[cid].vtable_ext.size()))
                mod_.classes[cid].vtable_ext[static_cast<size_t>(km.slot)].clear();
            std::string key = method_slot_key(km.name, km.kind);
            SlotPlan& p = plans[key];
            add_slot(p, km.slot, key);
            p.own = true;
            own_fidx[key] = fidx;
        }
    }
    // 本类实现写到该 key 的全部别名槽，并刷新 own_slots（super 依赖它）。
    for (auto& [key, p] : plans) {
        if (!p.own) continue;
        auto fit = own_fidx.find(key);
        if (fit == own_fidx.end()) continue;
        for (int slot : p.slots) {
            cv[slot] = fit->second;
            if (slot < static_cast<int>(cext.size())) cext[slot].clear();
        }
    }
    {
        auto& os = mod_.classes[cid].own_slots;
        os.clear();
        for (auto& [key, p] : plans) {
            if (!p.own || !own_fidx.count(key)) continue;
            for (int slot : p.slots) os.push_back(slot);
        }
    }

    // unknown 域 dunder 分派需要「实例 → vtable → 槽表」：把 MRO 上 __eq__/
    // __lt__/__hash__ 的槽号记进 IRClass，codegen 汇成常量表再挂到元数据第 7 字。
    // 槽来自导入基类时 vtable 里是外部符号地址，同样可用；纯本地继承已被上面的
    // plans 填进 cv，所以这里只判「槽有实现」。
    {
        auto& vt = mod_.classes[cid].vtable;
        auto& ve = mod_.classes[cid].vtable_ext;
        auto slot_of = [&](const char* name) -> int {
            const MethodInfo* m = ci->method(name);
            if (!m) return -1;
            int s = m->slot;
            bool has = s >= 0 && s < static_cast<int>(vt.size()) && vt[s] >= 0;
            if (!has && s >= 0 && s < static_cast<int>(ve.size()) && !ve[s].empty()) has = true;
            return has ? s : -1;
        };
        mod_.classes[cid].eq_slot = slot_of("__eq__");
        mod_.classes[cid].lt_slot = slot_of("__lt__");
        mod_.classes[cid].hash_slot = slot_of("__hash__");
        mod_.classes[cid].del_slot = slot_of("__del__");
        // BUG-3：unknown 域的 print/repr 要在运行期调用户实现的
        // __str__/__repr__。只登记「零参普通方法 + 返回 str」的（与
        // dunder_str → dunder_call(want_ret=str) 同一口径）：别的签名
        // 按 str 指针解释返回值会读错。
        auto slot_of_text = [&](const char* name) -> int {
            const MethodInfo* m = ci->method(name);
            if (!m || m->kind != MethodKind::Normal || m->decorated) return -1;
            if (!m->call_sig || m->call_sig->varargs || m->call_sig->kwargs) return -1;
            if (!m->call_sig->pos.empty() || !m->call_sig->kwonly.empty()) return -1;
            TypePtr rt = m->call_sig->ret;
            if (!rt || rt->kind != TyKind::Str) return -1;
            int s = m->slot;
            bool has = s >= 0 && s < static_cast<int>(vt.size()) && vt[s] >= 0;
            if (!has && s >= 0 && s < static_cast<int>(ve.size()) && !ve[s].empty()) has = true;
            return has ? s : -1;
        };
        mod_.classes[cid].str_slot = slot_of_text("__str__");
        mod_.classes[cid].repr_slot = slot_of_text("__repr__");
    }

    // P4（lang_gaps）：把本类声明的普通方法按「限定名.方法名→槽」登记进
    // 运行期动态分派表（rt_lang.c）。closing 的 .close() / file 协议泛化
    // 靠它在 unknown 实例上按 MRO 找实现。门控关时一条都不发射。
    if (opts_.lang_gaps) {
        std::string qual = mod_.runtime_name + "." + c.name;
        for (auto& m : ci->methods) {
            // 普通方法 + 属性 getter（closed 等零参读面经 file 分派用）；
            // setter/deleter 需要带参动态调用，不在本轮。
            bool reg = m.kind == MethodKind::Normal || m.kind == MethodKind::PropertyGetter;
            if (!reg || m.decorated || m.slot < 0 || !m.def) continue;
            call_void(RtFn::MethodRegister,
                      {const_str(qual), const_str(m.name), const_int(m.slot)});
        }
    }

    bool need_class_obj = ci->value_used || !c.decorators.empty();
    // classmethod/staticmethod 调用可能要把类对象当接收者传；即使本类
    // 没有覆盖，也从 MRO 里继承到了这些方法。
    if (!need_class_obj) {
        for (const ClassInfo* k : ci->mro) {
            if (!k) continue;
            for (const MethodInfo& m : k->methods)
                if (m.kind == MethodKind::ClassMethod || m.kind == MethodKind::Static) {
                    need_class_obj = true;
                    break;
                }
            if (need_class_obj) break;
        }
    }
    // 多继承 adjustor thunk（0.509）：vtable 的继承槽已填好，把「带字段的非 layout
    // 基类」的方法槽换成 thunk（self 先挪到该基类的字段块）。护栏与守卫都不动。
    install_mi_thunks(ci, cid);
    // 0.579：ctor 在类体之前编译，先把「有类体求值的字段」登记好，
    // 让字段默认值直接读那份值，而不是在构造时重算表达式。
    for (auto& bs : c.body) {
        if (bs->kind != StmtKind::AnnAssign) continue;
        auto& ba = static_cast<AnnAssign&>(*bs);
        if (!ba.value || ba.target->kind != ExprKind::Name) continue;
        auto& bn = static_cast<Name&>(*ba.target);
        if (ci->class_attr(bn.id)) continue;
        std::string gname = "__pyadamas$cbv$" + ci->name + "$" + bn.id;
        // 关键（0.621）：必须**现在**就按字段类型建全局。ctor 包装体在类体之前
        // 编译，会先 global_idx(gname) 按默认 Unknown 建出来；类体随后往同一个
        // 全局写 Float，而读侧仍按 Unknown（通用寄存器）装载 → double 的位模式
        // 被当整数（实测 rate: float = base + 0.1 打出 4.59e+18）。
        TypePtr gty = t_unknown();
        for (auto& fld : ci->fields)
            if (fld.name == bn.id && fld.ty) gty = fld.ty;
        (void)global_idx_as(gname, gty);
        st_->class_body_globals.insert(gname);
    }
    if ((!opts_.module_symbol.empty() && !opts_.is_entry) || need_class_obj)
        compile_ctor_wrapper(c, ci, cid);

    // 类体里的非声明语句：在类定义点执行。普通赋值是类属性，写进隐藏
    // 全局（方法体里读到的也是这一份）；其余语句仍然按模块全局处理。
    st_->class_body_vals.emplace_back();  // 0.578：类体一层
    st_->class_body_attrs.clear();
    for (auto& s : c.body) {
        // 方法别名（`__str__ = short`）：类型检查阶段已经建成「共享实现的
        // 两个方法槽」，这里不能再按普通赋值执行（右边的方法不是一等值）。
        if (ci->alias_assign_stmts.count(s.get())) continue;
        if (s->kind == StmtKind::FunctionDef) {
            auto& f = static_cast<FunctionDef&>(*s);
            auto dit = decorated_methods.find(f.name);
            if (dit == decorated_methods.end()) continue;
            // 自定义装饰器方法：生成函数值（含闭包捕获），按从下到上的
            // 顺序应用装饰器，结果写进类属性槽；调用点通过类属性间接调用。
            const MethodInfo* m = ci->own_method(f.name);
            const ClassAttrInfo* ca = ci->class_attr(f.name);
            if (!m || !ca) continue;
            TypePtr fty = new_ty(TyKind::Func);
            fty->fn = m->sig;
            auto cmit = closure_meta_.find(&f);
            const ClosureMeta* meta = cmit == closure_meta_.end() ? nullptr : &cmit->second;
            VReg cur;
            if (!meta || meta->env.empty()) {
                Inst fa;
                fa.op = IrOp::FuncAddr;
                fa.imm = dit->second;
                cur = def(fty, std::move(fa));
            } else {
                Inst fc;
                fc.op = IrOp::FuncCode;
                fc.imm = dit->second;
                VReg code = def(t_int(), std::move(fc));
                cur = call_runtime(RtFn::ClosureNew, fty,
                                   {code, const_int(static_cast<int64_t>(meta->env.size()))});
                push_temp(cur);
                for (size_t i = 0; i < meta->env.size(); ++i) {
                    VReg cell = cell_for_capture(meta->env[i].name);
                    if (cell == kNoReg) {
                        err(f.line, f.col,
                            pa_format("closure capture of '{}' is not available here",
                                        meta->env[i].name));
                        continue;
                    }
                    rc_inc(cell);
                    field_store(cur, 16 + 8 * static_cast<int>(i), cell);
                }
            }
            TypePtr cur_ty = fty;
            std::string hidden = "__pyadamas$deco$" + f.name;
            bind_name_value(hidden, cur, cur_ty);
            for (auto dit2 = f.decorators.rbegin(); dit2 != f.decorators.rend(); ++dit2) {
                if (is_wraps_decorator(dit2->get())) continue;
                Expr* de = dit2->get();
                int line = de->line;
                int col = de->col;
                VReg callee = expr(*de);
                TypePtr dt = tc_.type_of(de);
                FuncInfoPtr dinfo = (dt && dt->kind == TyKind::Func) ? dt->fn : nullptr;
                if (!dinfo) {
                    err(line, col, "decorator must be a function value with a known signature");
                    continue;
                }
                Call dc;
                dc.line = line;
                dc.col = col;
                auto arg = std::make_unique<Name>(hidden);
                arg->line = line;
                arg->col = col;
                dc.args.push_back(std::move(arg));
                std::vector<VReg> dargs = bind_args(dc, dinfo, nullptr);
                TypePtr rty = dinfo->ret ? dinfo->ret : t_unknown();
                Inst in;
                in.op = IrOp::Call;
                in.a = callee;
                in.args = std::move(dargs);
                cur = def_heap(rty, std::move(in));
                cur_ty = rty;
                bind_name_value(hidden, cur, cur_ty);
            }
            class_attr_store(ci.get(), ca, cur, cur_ty);
            continue;
        }
        if (s->kind == StmtKind::AnnAssign) {
            auto& a = static_cast<AnnAssign&>(*s);
            if (a.value && a.target->kind == ExprKind::Name) {
                auto& nm = static_cast<Name&>(*a.target);
                VReg v = expr(*a.value);
                TypePtr vt = tc_.type_of(a.value.get());
                if (!st_->class_body_vals.empty()) st_->class_body_vals.back()[nm.id] = v;
                if (const ClassAttrInfo* ca = ci->class_attr(nm.id);
                    ca && ca->owner == ci.get())
                    class_attr_store(ci.get(), ca, v, vt);
                else {
                    // 字段（带标注）：把类体求值结果存进隐藏全局，ctor 直接读它，
                    // 不再重算表达式（否则 y: int = x + 1 会在构造时以 x=0 重算）。
                    std::string gname = "__pyadamas$cbv$" + ci->name + "$" + nm.id;
                    int gi = global_idx_as(gname, vt ? vt : t_unknown());
                    TypePtr gty = mod_.globals[static_cast<size_t>(gi)].ty;
                    store_global(gi, coerce(v, vt, gty));
                    st_->class_body_attrs[nm.id] = gi;
                    st_->class_body_globals.insert(gname);
                }
            }
            continue;
        }
        if (s->kind == StmtKind::Pass) continue;
        if (s->kind == StmtKind::Expr) {
            auto& e = static_cast<ExprStmt&>(*s);
            if (e.value->kind == ExprKind::Constant &&
                static_cast<Constant&>(*e.value).ck == Constant::CK::Str)
                continue;
        }
        if (s->kind == StmtKind::Assign) {
            auto& as = static_cast<Assign&>(*s);
            if (as.targets.size() == 1 && as.targets[0]->kind == ExprKind::Name) {
                auto& nm = static_cast<Name&>(*as.targets[0]);
                const ClassAttrInfo* ca = ci->class_attr(nm.id);
                if (ca && ca->owner == ci.get()) {
                    if (ci->is_enum) {
                        // 枚举成员 = 实例对象（value/name 两个字段槽），类创建时构造。
                        const EnumMember* em = nullptr;
                        for (auto& m : ci->enum_members)
                            if (m.name == nm.id) em = &m;
                        if (em) {
                            Inst on;
                            on.op = IrOp::ObjNew;
                            on.imm = cid;
                            VReg mobj = def_heap(mk_class(ci.get()), std::move(on));
                            const FieldInfo* vfl = ci->field("value");
                            const FieldInfo* nfl = ci->field("name");
                            if (vfl && nfl) {
                                VReg v = const_literal(em->val);
                                v = coerce(v, vreg_ty(v), vfl->ty);
                                store_field(vfl->ty, mobj,
                                            static_cast<int>(8 * (1 + ci->field_index("value"))),
                                            v);
                                VReg n = const_str(em->name);
                                store_field(nfl->ty, mobj,
                                            static_cast<int>(8 * (1 + ci->field_index("name"))),
                                            n);
                            }
                            class_attr_store(ci.get(), ca, mobj, mk_class(ci.get()));
                            continue;
                        }
                    }
                    VReg v = expr(*as.value);
                    TypePtr vt = tc_.type_of(as.value.get());
                    st_->class_body_attrs[nm.id] = class_attr_slot(ci.get(), ca);
                    if (!st_->class_body_vals.empty())
                        st_->class_body_vals.back()[nm.id] = v;
                    class_attr_store(ci.get(), ca, v, vt);
                    continue;
                }
            }
        }
        stmt(*s);
    }
    st_->class_body_attrs.clear();
    if (!st_->class_body_vals.empty()) st_->class_body_vals.pop_back();

    if (need_class_obj) {
        TypePtr cls_ty = mk_class(ci.get());
        TypePtr obj_ty = mk_class_obj(cls_ty);
        int ngi = global_idx("__pyadamas$new$" + ci->name);
        VReg ctor = load_global(ngi, mod_.globals[static_cast<size_t>(ngi)].ty);
        Inst ca;
        ca.op = IrOp::ClassAddr;
        ca.imm = cid;
        VReg vtable = def(t_int(), std::move(ca));
        VReg obj = call_runtime(RtFn::ClassNew, obj_ty,
                                {const_int(cid), ctor, vtable,
                                 const_str(mod_.runtime_name + "." + ci->name)});
        push_temp(obj);
        // P4 块4（lang_gaps）：@dataclass 已在编译期展开（合成方法进类体），
        // 运行期装饰器调用跳过——裸 @dataclass 名字没有运行期绑定，求值会
        // 落到空全局；导入形则是恒等装饰器，调不调语义相同。门控关逐字旧样。
        if (!c.decorators.empty() && !(opts_.lang_gaps && ci->is_dataclass)) {
            std::string hidden = "__pyadamas$classdeco$" + ci->name;
            bind_name_value(hidden, obj, obj_ty);
            for (auto dit = c.decorators.rbegin(); dit != c.decorators.rend(); ++dit) {
                VReg callee = expr(**dit);
                TypePtr dt = tc_.type_of(dit->get());
                FuncInfoPtr dinfo = (dt && dt->kind == TyKind::Func) ? dt->fn : nullptr;
                Inst in;
                in.op = IrOp::Call;
                in.a = callee;
                if (dinfo) {
                    Call dc;
                    dc.line = (*dit)->line;
                    dc.col = (*dit)->col;
                    auto arg = std::make_unique<Name>(hidden);
                    arg->line = dc.line;
                    arg->col = dc.col;
                    dc.args.push_back(std::move(arg));
                    in.args = bind_args(dc, dinfo, nullptr);
                } else {
                    in.args.push_back(obj);
                }
                TypePtr rty = dinfo && dinfo->ret ? dinfo->ret : t_unknown();
                if (rty && rty->kind != TyKind::ClassObj && rty->kind != TyKind::Unknown) {
                    err((*dit)->line, (*dit)->col, "class decorator must return a class");
                    continue;
                }
                obj = def_heap(rty, std::move(in));
                bind_name_value(hidden, obj, rty);
            }
        }
        int gi = global_idx_as("__pyadamas$class$" + ci->name, obj_ty);
        store_global(gi, obj);
    }
}


// enum 类对象的成员表（`list(Color)` / `for c in Color`）：类创建时每个成员
// 对象已作为类属性存在，这里物化成 list。
VReg Lowerer::enum_member_list(const ClassInfo* cls) {
    TypePtr elem_ty = mk_class(const_cast<ClassInfo*>(cls));
    TypePtr lt = mk_list(elem_ty);
    VReg l = call_runtime(RtFn::ListNew, lt,
                          {const_int(static_cast<int64_t>(cls->enum_members.size())),
                           const_int(list_kind_filled(lt))});
    push_temp(l);
    for (auto& em : cls->enum_members) {
        const ClassAttrInfo* ca = cls->class_attr(em.name);
        if (!ca) continue;
        VReg mobj = class_attr_load(cls, ca);
        retain_elem(mobj, 1);
        call_void(RtFn::ListAppend, {l, mobj, const_int(1)});
    }
    return l;
}
int Lowerer::compile_ctor_wrapper(ClassDef& clsdef, const ClassInfoPtr& ci, int cid) {
    (void)clsdef;
    const MethodInfo* init = ci->method("__init__");
    FuncInfoPtr sig;
    if (init && init->call_sig) sig = init->call_sig;
    auto ctor = std::make_shared<FuncInfo>();
    ctor->name = "__new_" + ci->name;
    if (sig) {
        ctor->pos = sig->pos;
        ctor->n_posonly = sig->n_posonly;
        ctor->kwonly = sig->kwonly;
        ctor->varargs = sig->varargs;
        ctor->vararg_name = sig->vararg_name;
        ctor->vararg_ty = sig->vararg_ty;
        ctor->kwargs = sig->kwargs;
        ctor->kwarg_name = sig->kwarg_name;
        ctor->kwarg_ty = sig->kwarg_ty;
    }
    TypePtr cls_ty = mk_class(ci.get());
    TypePtr fty = new_ty(TyKind::Func);
    fty->fn = ctor;

    std::string label = pa_format("__pa_new_{}_{}", ci->name, mod_.funcs.size());
    IRFunction* wf = mod_.add_func(label);
    int widx = static_cast<int>(mod_.funcs.size()) - 1;
    wf->ret = cls_ty;
    push_frame(wf, nullptr);
    int entry = new_block("entry");
    switch_to(entry);
    st_->fn_mark = rc_mark_at(st_->fn_mark_block, st_->fn_mark_pos);

    std::vector<int> arg_slots;
    auto add_param = [&](const Param& p) {
        TypePtr T = p.ty ? p.ty : t_unknown();
        int s = wf->new_slot(T);
        wf->params.push_back(IRParam{p.name, T, s});
        st_->slots[p.name] = s;
        arg_slots.push_back(s);
    };
    if (sig) {
        for (auto& p : sig->pos) add_param(p);
        for (auto& p : sig->kwonly) add_param(p);
        // *args/**kwargs 在 ABI 上是额外的 list/dict 形参，导入方
        // bind_args 已经把它们物化好，包装层只负责原样转发。
        if (sig->varargs) {
            Param p;
            p.name = sig->vararg_name.empty() ? "__args" : sig->vararg_name;
            p.ty = mk_list(sig->vararg_ty ? sig->vararg_ty : t_unknown());
            add_param(p);
        }
        if (sig->kwargs) {
            Param p;
            p.name = sig->kwarg_name.empty() ? "__kwargs" : sig->kwarg_name;
            p.ty = mk_dict(t_str(), sig->kwarg_ty ? sig->kwarg_ty : t_unknown());
            add_param(p);
        }
    }
    inc_params();

    Inst on;
    on.op = IrOp::ObjNew;
    on.imm = cid;
    VReg obj = def_heap(cls_ty, std::move(on));

    std::vector<const ClassInfo*> chain;
    for (auto* p = ci.get(); p; p = p->base) chain.push_back(p);
    for (auto it = chain.rbegin(); it != chain.rend(); ++it) {
        for (auto& f : (*it)->fields) {
            if (!f.has_default) continue;
            VReg v;
            if (f.default_lit)
                v = const_literal(*f.default_lit);
            else if (f.default_expr) {
                // 全局名要用**声明这个字段的基类**（(*it)）而不是派生类：
                // 基类在类体求值时写的是 __pyadamas$cbv$<Base>$<field>。
                std::string gname = "__pyadamas$cbv$" + (*it)->name + "$" + f.name;
                if (st_->class_body_globals.count(gname)) {
                    int gi = global_idx(gname);
                    v = load_global(gi, mod_.globals[static_cast<size_t>(gi)].ty);
                } else {
                    v = expr(*f.default_expr);
                }
            }
            else {
                err(clsdef.line, clsdef.col,
                    pa_format("non-literal default of imported field '{}' is not supported yet",
                                f.name));
                continue;
            }
            v = coerce(v, vreg_ty(v), f.ty);
            int off = static_cast<int>(8 * (1 + ci->field_index(f.name)));
            store_field(f.ty, obj, off, v);
        }
    }

    if (sig && init->slot >= 0) {
        std::vector<VReg> args;
        for (int s : arg_slots) args.push_back(load_slot(s, wf->slot_ty[s]));
        TypePtr rt = sig->ret ? sig->ret : t_none();
        if (init->decorated) {
            // 装饰后的 __init__ 存在类属性里：走与普通构造一致的分派。
            VReg r = dunder_call(obj, cls_ty, "__init__", std::move(args), rt);
            if (r == kNoReg) {
                // 构造包装函数没有源码位置，错误挂到类定义处。
                err(clsdef.line, clsdef.col,
                    pa_format("decorated __init__ of '{}' has an incompatible signature",
                                ci->name));
            }
        } else {
            Inst vc;
            vc.op = IrOp::VCall;
            vc.a = obj;
            vc.imm = init->slot;
            vc.args = std::move(args);
            VReg r = def_heap(rt, std::move(vc));
            (void)r;
        }
    }
    emit_return(obj, cls_ty);
    finalize_param_borrows();
    finalize_borrow_slots();
    if (st_->rc_pushes == 0)
        erase_mark(st_->fn_mark_block, st_->fn_mark_pos, st_->fn_mark);
    pop_frame();

    // 模块顶层绑定隐藏全局：导入方按 ctor_symbol 加载闭包。
    IRGlobal g;
    g.name = "__pyadamas$new$" + ci->name;
    g.symbol = module_class_new_symbol(opts_.module_symbol, ci->name);
    g.ty = fty;
    int gi = static_cast<int>(mod_.globals.size());
    mod_.globals.push_back(std::move(g));
    global_ids_["__pyadamas$new$" + ci->name] = gi;
    Inst fa;
    fa.op = IrOp::FuncAddr;
    fa.imm = widx;
    VReg fv = def(fty, std::move(fa));
    store_global(gi, fv);
    return widx;
}


}  // namespace pyadamas
