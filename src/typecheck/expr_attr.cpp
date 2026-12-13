// typecheck/expr_attr.cpp —— 属性表达式的类型检查（从 typecheck/expr.cpp 拆出）
//
// 文件规模硬限制 1200 行：P4 语言缺口给 typecheck/expr.cpp 加了异常类当值
// 的类型分支后超限，把最大的 Attribute case 按职责拆到这里。逻辑逐字搬移，
// 不改语义（门控关时 asm 逐字节不变的闸门要求）。
#include "typecheck/dict_audit.h"
#include "typecheck/typecheck.h"

#include "model/module_info.h"
#include "common/pa_format.h"
#include <cstdio>

namespace pyadamas {

namespace {

// 带洞类型（裸 `list`/`dict`/... 注解，洞是 **可变占位**）的隔离副本。
//
// 字段/类属性的 Type 是类布局元数据；`self.f` / `obj.f` 读出来直接返回
// 同一个 TypePtr 时，下游推断的 fill_holes_recursive/fill_hole 会**原地**
// 改写洞对象（`*hole = *with`），等于让一次与类无关的调用点回填改写字段
// 类型。实测 tools/audit_dict_writes.py：`Report.events: list` 的洞被
// `_count_by([e for e in rep.events ...], ...)` 那次调用点回填成
// tuple[ObjState, unknown]，随后 dataclass 合成的 __init__ 里
// `self.events = events` 报 field 'events' has type
// 'list[tuple[ObjState, unknown]]'，并按该类型连锁误报 12 条
// `'tuple[ObjState, unknown]' object has no attribute 'is_write'`。
// 带洞时返回结构副本（洞也复制），字段元数据不再被推断改写；无洞时仍共享。
TypePtr clone_holey(const TypePtr& t, int depth = 0) {
    if (!t || depth > 8) return t;
    if (t->kind == TyKind::Unknown) {
        if (t.get() == t_unknown().get()) return t;
        return std::make_shared<Type>(*t);
    }
    if (!ty_contains_hole(t, 0)) return t;
    auto copy = std::make_shared<Type>(*t);
    for (auto& sub : copy->sub) sub = clone_holey(sub, depth + 1);
    return copy;
}

}  // namespace

TypePtr TypeChecker::expr_attribute(Attribute& a) {
    if (auto* vn = dynamic_cast<Name*>(a.value.get())) {
        if (const CImportDecl* cd = cmodule(vn->id)) {
            for (auto& c : cd->consts)
                if (c.name == a.attr) return ckind_type(c.kind);
            for (auto& v : cd->vars) {
                if (v.py_name != a.attr) continue;
                if (v.kind == CKind::Ptr && !v.struct_name.empty()) {
                    if (StructInfo* st = struct_info(v.struct_name))
                        return mk_optional(mk_struct_ptr(st));
                }
                // 0.563：ptr[T] 的变量要带上元素宽度（celem），否则 `p[i]` 没有下标语义。
                // 与降低阶段的 cvar_type 同口径（原来只有那边设了 celem）。
                TypePtr t = ckind_type(v.kind);
                if (v.kind == CKind::Ptr && v.elem != CKind::None && t) {
                    TypePtr nt = v.addr_of ? t_int() : std::make_shared<Type>(*t);
                    nt->celem = v.elem;
                    return nt;
                }
                return t;
            }
            // 0.561：.cpya 里声明的 struct/union —— `sizeof(c.div_t)` 和
            // `p: c.pair` 都需要它能当类型值取到。
            for (auto& cs : cd->structs) {
                if (cs.name != a.attr) continue;
                if (StructInfo* st = struct_info(cs.name)) return mk_struct(st);
                break;
            }
            for (auto& x : cd->externs) {
                if (x.py_name != a.attr) continue;
                auto it = extern_fns_.find(&x);
                if (it == extern_fns_.end()) break;
                auto ft = new_ty(TyKind::Func);
                ft->fn = it->second;
                return ft;
            }
            err(a.line, a.col,
                pa_format("cimport '{}' has no member '{}'", vn->id, a.attr));
            return t_unknown();
        }
    }
    if (auto* vn = dynamic_cast<Name*>(a.value.get())) {
        if (auto mod = lookup_module_alias(vn->id)) {
            // CPython 桥代理：先验阶段只支持调用（call_forms 里
            // 放行成 unknown）。裸属性读（math.pi / sys.version）
            // 需要 getattr 帧，明确拒绝，见设计文档后续工作。
            if (mod->cpy_proxy) {
                err(a.line, a.col,
                    pa_format("CPython module proxy '{}' supports calls only "
                                "in the prototype (attribute reads are future work)",
                                vn->id));
                return t_unknown();
            }
            if (auto ci = mod->classes.find(a.attr); ci != mod->classes.end())
                return mk_class_obj(mk_class(ci->second.cls.get()));
            auto it = mod->globals.find(a.attr);
            if (it == mod->globals.end()) {
                // R16：原生模块签名表未覆盖的成员在 check 模式按 unknown 放行
                // （前端宽、后端严；build 仍是严格诊断）。
                if (mod->builtin && lenient_native()) return t_unknown();
                err_member(vn->id, a.attr, a.line, a.col);
                return t_unknown();
            }
            return it->second;
        }
    }
    // str.capitalize / int.bit_length 这类「类型上的未绑定方法」
    if (auto* vn = dynamic_cast<Name*>(a.value.get()); vn && is_type_name(vn->id))
        return t_unknown();
    auto ot = expr(*a.value);

    // 属性收窄（0.498）：`if self.x is not None:` 之后 `self.x` 直接用窄化后的类型。
    if (auto* bn = dynamic_cast<Name*>(a.value.get())) {
        auto it = attr_refine_.find(bn->id + "." + a.attr);
        if (it != attr_refine_.end()) return it->second;
    }
    if (is_unknown(ot)) return t_unknown();
    // C3（0.534）：complex 的访问器。`conjugate` 是方法引用，类型按
    // BoundMethod(Complex, "conjugate") 记，调用点在 call_forms 里解析。
    if (ot && ot->kind == TyKind::Complex) {
        if (a.attr == "real" || a.attr == "imag") return t_float();
        if (a.attr == "conjugate") {
            auto bt = new_ty(TyKind::BoundMethod);
            bt->sub.push_back(ot);
            bt->name = "conjugate";
            return bt;
        }
    }
    if (ot->kind == TyKind::Optional) {
        // 0.498：窄化之后走到这里说明没判空 —— 报错给出可操作提示，
        // 然后仍按内层类型继续检查（避免一条语句刷两条错）。
        // C 结构体/联合指针的可空性（cimport 返回 T | None）不是 Python None
        // 语义：运行期是裸指针，判空写法在 C 代码里很少见。这里只解包不报错，
        // 否则 tests/run/104_cstruct / 215_c_float32 / 527_union_array 会被误杀。
        const TyKind ik0 = ot->sub.empty() ? TyKind::Unknown : ot->sub[0]->kind;
        if (ik0 != TyKind::Struct && ik0 != TyKind::StructPtr)
            maybe_none(a.value.get(), ot, a.line, a.col);
        // 收窄做不到逐条路径成立，但内层是类/结构体指针时字段
        // 类型是确定的；运行时有空指针检查兜底。
        if (ot->sub.empty()) return t_unknown();
        TyKind ik = ot->sub[0]->kind;
        if (ik != TyKind::Class && ik != TyKind::Struct && ik != TyKind::StructPtr)
            return t_unknown();
        ot = ot->sub[0];
    }
    // 记下「这是类对象」这个事实（0.647）：下面是 `mod.C.x` 的接收者判定，
    // is_class_receiver 只认裸 Name，跨模块的 `a2.C` 是 Attribute，会被当成
    // 实例属性去查字段——字段在接口里有，于是按实例偏移在类对象上读槽，
    // 静默给出 -1 / 空串（审计 A8-1）。
    bool from_class_obj = false;
    if (ot->kind == TyKind::ClassObj) {
        if (a.attr == "__name__") return t_str();
        if (!ot->sub.empty()) {
            ot = ot->sub[0];
            from_class_obj = true;
        }
    }
    if (ot->kind == TyKind::Struct || ot->kind == TyKind::StructPtr) {
        const StructInfo* s = ot->st;
        if (!s) return t_unknown();
        if (const auto* f = s->field(a.attr)) {
            // .cpya 定长数组字段：属性读取得的是「元素地址视图」，不是元素值。
            if (f->is_array()) return c_array_view_type(*f);
            // 按值嵌套的 struct/union 字段：C 侧是内联布局，但 PyAdamas 侧
            // 一律按地址访问（返回字段地址，交给 StructPtr 路径读写字段）。
            if (f->ty && f->ty->kind == TyKind::Struct && f->ty->st)
                return mk_optional(mk_struct_ptr(f->ty->st));
            return f->ty;
        }
        err(a.line, a.col,
            pa_format("struct '{}' has no field '{}'", s->name, a.attr));
        return t_unknown();
    }
    if (ot->kind == TyKind::Exception) {
        /* e.args 是变长元组（长度运行期才知道）；定长 tuple[str] 会让
           打印层按单元素补尾逗号，把多参异常印成 ('a',)。 */
        if (a.attr == "args") return mk_tuple_rest(t_str());
        if (a.attr == "__cause__")
            return mk_optional(mk_exception("Exception"));
        // 内置异常的其它属性（OSError.errno、UnicodeError.code……）
        // 静态看不见，check 保守放过，build 再决定。
        unsupported.push_back("attribute on a builtin exception");
        return t_unknown();
    }
    if (ot->kind == TyKind::TypeObj || ot->kind == TyKind::ClassObj) {
        // type 对象的元数据属性：__name__/__qualname__/__doc__/
        // __module__ 是 str，__mro__/__bases__ 是元组，其余保守放行。
        if (a.attr == "__name__" || a.attr == "__qualname__" ||
            a.attr == "__doc__" || a.attr == "__module__" ||
            a.attr == "__dict__")
            return t_str();
        if (a.attr == "__mro__" || a.attr == "__bases__" ||
            a.attr == "__getstate__" || a.attr == "__length_hint__")
            return t_unknown();
        // 未知的 type 属性（像 _fields_ 这类动态的）保守放行。
        unsupported.push_back("attribute on a type object");
        return t_unknown();
    }
    // 0.567：PEP 750 的 Template / Interpolation（同一 kind，按属性名区分）。
    if (ot->kind == TyKind::Template) {
        if (a.attr == "strings") return mk_list(t_str());
        if (a.attr == "interpolations") return mk_list(t_template());
        if (a.attr == "values") return mk_list(t_unknown());
        if (a.attr == "value") return t_unknown();
        if (a.attr == "expression" || a.attr == "conversion" || a.attr == "format_spec")
            return t_str();
        err(a.line, a.col,
            pa_format("'Template' object has no attribute '{}'", a.attr), "E2001");
        return t_unknown();
    }
    if (ot->kind == TyKind::File) {
        if (a.attr == "closed") return t_bool();
        if (a.attr == "name" || a.attr == "mode" || a.attr == "encoding" ||
            a.attr == "errors")
            return t_str();
        // 方法名当值取用（file.write 不调用直接传）是文件
        // 缓存句柄的常见写法；返回 unknown 保守放行。
        if (a.attr == "write" || a.attr == "read" || a.attr == "readline" ||
            a.attr == "readlines" || a.attr == "readinto" || a.attr == "close" ||
            a.attr == "flush" || a.attr == "seek" || a.attr == "tell" ||
            a.attr == "truncate" || a.attr == "writelines" || a.attr == "fileno" ||
            a.attr == "isatty")
            return t_unknown();
        err(a.line, a.col,
            pa_format("'file' object has no attribute '{}'", a.attr), "E2001");
        return t_unknown();
    }
    if (ot->kind == TyKind::DateTime) {
        if (a.attr == "year" || a.attr == "month" || a.attr == "day" ||
            a.attr == "hour" || a.attr == "minute" || a.attr == "second")
            return t_int();
        err(a.line, a.col,
            pa_format("'datetime' object has no attribute '{}'", a.attr), "E2001");
        return t_unknown();
    }
    if (ot->kind == TyKind::Range) {
        if (a.attr == "start" || a.attr == "stop" || a.attr == "step") return t_int();
        err(a.line, a.col, pa_format("'range' object has no attribute '{}'", a.attr), "E2001");
        return t_unknown();
    }
    if (ot->kind == TyKind::TimeDelta) {
        if (a.attr == "days" || a.attr == "seconds" ||
            a.attr == "microseconds")
            return t_int();
        err(a.line, a.col,
            pa_format("'timedelta' object has no attribute '{}'", a.attr), "E2001");
        return t_unknown();
    }
    if (ot->kind == TyKind::Path) {
        if (a.attr == "name" || a.attr == "stem" || a.attr == "suffix")
            return t_str();
        if (a.attr == "parent") return new_ty(TyKind::Path);
        if (a.attr == "parts") return mk_tuple_rest(t_str());  // 0.956：CPython 返回 tuple
        err(a.line, a.col,
            pa_format("'pathlib.Path' object has no attribute '{}'", a.attr), "E2001");
        return t_unknown();
    }
    if (ot->kind == TyKind::Deque) {
        if (a.attr == "maxlen") return t_int();
        err(a.line, a.col,
            pa_format("'collections.deque' object has no attribute '{}'",
                        a.attr), "E2001");
        return t_unknown();
    }
    if (ot->kind == TyKind::CompletedProcess) {
        if (a.attr == "returncode") return t_int();
        if (a.attr == "stdout" || a.attr == "stderr") return t_str();
        err(a.line, a.col,
            pa_format("'CompletedProcess' object has no attribute '{}'", a.attr), "E2001");
        return t_unknown();
    }
    if (ot->kind == TyKind::FloatInfo) {
        // sys.float_info：float 与 int 混合（与 CPython 的属性表一致）。
        if (a.attr == "epsilon" || a.attr == "max" || a.attr == "min") return t_float();
        static const char* kFloatInfoInts[] = {"dig",     "mant_dig",   "max_exp", "max_10_exp",
                                              "min_exp", "min_10_exp", "radix",   "rounds"};
        for (const char* f : kFloatInfoInts)
            if (a.attr == f) return t_int();
        err(a.line, a.col,
            pa_format("'sys.float_info' object has no attribute '{}'", a.attr), "E2001");
        return t_unknown();
    }
    if (ot->kind == TyKind::SysFlags) {
        static const char* kFlagFields[] = {"debug",           "inspect",         "interactive",
                                           "optimize",        "dont_write_bytecode",
                                           "no_user_site",   "no_site",         "ignore_environment",
                                           "verbose",        "bytes_warning",   "quiet",
                                           "hash_randomization", "isolated",    "dev_mode",
                                           "utf8_mode"};
        for (const char* f : kFlagFields)
            if (a.attr == f) return t_int();
        err(a.line, a.col,
            pa_format("'sys.flags' object has no attribute '{}'", a.attr), "E2001");
        return t_unknown();
    }
    if (ot->kind == TyKind::UnameInfo) {
        // os.uname()：5 个字符串属性。
        static const char* kUnameFields[] = {"sysname", "nodename", "release", "version",
                                            "machine"};
        for (const char* f : kUnameFields)
            if (a.attr == f) return t_str();
        err(a.line, a.col,
            pa_format("'posix.uname_result' object has no attribute '{}'", a.attr), "E2001");
        return t_unknown();
    }
    if (ot->kind == TyKind::StructTime) {
        // time.struct_time：9 个整数属性（顺序 = tm_year..tm_isdst）。
        static const char* kTmFields[] = {"tm_year", "tm_mon",  "tm_mday", "tm_hour",
                                         "tm_min",  "tm_sec",  "tm_wday", "tm_yday",
                                         "tm_isdst"};
        for (const char* f : kTmFields)
            if (a.attr == f) return t_int();
        err(a.line, a.col,
            pa_format("'time.struct_time' object has no attribute '{}'", a.attr), "E2001");
        return t_unknown();
    }
    if (ot->kind == TyKind::StatResult) {
        // os.stat_result：10 个整数属性（CPython 的 tuple 顺序）。
        static const char* kStatFields[] = {"st_mode",  "st_ino",  "st_dev",   "st_nlink",
                                            "st_uid",   "st_gid",  "st_size",  "st_atime",
                                            "st_mtime", "st_ctime"};
        for (const char* f : kStatFields)
            if (a.attr == f) return t_int();
        err(a.line, a.col,
            pa_format("'os.stat_result' object has no attribute '{}'", a.attr), "E2001");
        return t_unknown();
    }
    if (ot->kind == TyKind::Popen) {
        if (a.attr == "pid" || a.attr == "returncode") return t_int();
        if (a.attr == "stdout" || a.attr == "stderr" || a.attr == "stdin")
            return t_file();
        err(a.line, a.col,
            pa_format("'Popen' object has no attribute '{}'", a.attr), "E2001");
        return t_unknown();
    }
    if (ot->kind == TyKind::Regex) {
        if (a.attr == "groups" || a.attr == "flags") return t_int();
        if (a.attr == "pattern") return t_str();
        err(a.line, a.col,
            pa_format("re.Pattern has no attribute '{}'", a.attr), "E2001");
        return t_unknown();
    }
    if (ot->kind == TyKind::Match) {
        if (a.attr == "lastindex") return t_int();
        if (a.attr == "lastgroup") return t_str();
        err(a.line, a.col, pa_format("re.Match has no attribute '{}'", a.attr), "E2001");
        return t_unknown();
    }
    // P4（lang_gaps）：异常类值的 __name__（运行期类对象单例）。
    if (lang_gaps_ && ot && ot->kind == TyKind::Class && ot->cls &&
        ot->cls->is_exception_class && a.attr == "__name__")
        return t_str();
    // 双下划线属性属于运行时的协议实现，静态上没有方法表
    if (a.attr.size() > 4 && a.attr.starts_with("__") && a.attr.ends_with("__"))
        return t_unknown();
    // Python 里函数是普通对象，可以挂任意属性（functools.wraps 就这么做）
    if (ot->kind == TyKind::Func) return t_unknown();
    if (ot->kind == TyKind::Class) {
        if (!ot->cls) return t_unknown();
        // 骨架：类体还没检查到（类定义在引用点之后），成员表是空的。
        // 正在检查本类方法时不算骨架——那时字段和方法都已登记完。
        if (!ot->cls->complete && ot->cls != cur_class_) return t_unknown();
        // P4（dynattr）：__getattribute__ 覆盖所有实例属性读（CPython 语义），
        // 静态命中的字段/方法/property/类属性也不例外。类接收者（C.x / cls.x /
        // mod.C.x）读的是类对象/元类属性，不走实例协议，所以排除。返回类型：
        // 拿得到签名就按签名；拿不到（跨模块继承的实现）保守给 unknown，但
        // float 返回要走 float 域（降级层按同样口径 VCall）。
        if (!from_class_obj && !is_class_receiver(a) &&
            ot->cls->getattribute_slot >= 0) {
            // self.<字段> 仍要记进 3.9 的多继承布局护栏：__getattribute__ 只是
            // 改变了读的派发目标，不改变「方法体碰过本类字段」这个事实。
            if (ot->cls->field(a.attr)) mark_self_field(a);
            if (const MethodInfo* ga = dynattr_dunder(ot->cls, "__getattribute__")) {
                if (ga->call_sig && ga->call_sig->ret) return ga->call_sig->ret;
            }
            return ot->cls->getattribute_ret_float ? t_float() : t_unknown();
        }
        if (const PropertyInfo* p = ot->cls->property(a.attr)) {
            if (!p->owner || p->getter < 0 ||
                p->getter >= static_cast<int>(p->owner->methods.size()))
                return t_unknown();
            const MethodInfo& gm = p->owner->methods[p->getter];
            return gm.call_sig && gm.call_sig->ret ? gm.call_sig->ret
                                                   : t_unknown();
        }
        if (is_class_receiver(a) || from_class_obj) {
            // 类接收者：`C.x` / `cls.x` / `mod.C.x` 只可能是类属性或方法，
            // 实例字段在类上不存在（同名时也不能被它挡住）。
            if (const ClassAttrInfo* ca = ot->cls->class_attr(a.attr)) return ca->ty;
            if (const MethodInfo* m = ot->cls->method(a.attr)) {
                // A8-5：在**类对象**上取实例方法的值（C.get / C2.get / mod.K.get）
                // 一律用同一条诊断。以前本地要到降级层才报这句，而导入类因为接口
                // 只带 call_sig（不含 self），会一直走到调用点才报
                // 「function '<imported>' takes 0 positional arguments but 1 were given」
                // —— 同一件事三种文案。静态/类方法不受影响（它们本来就能当值取）。
                if (m->kind == MethodKind::Normal && !m->decorated)
                    err(a.line, a.col,
                        pa_format("'{}.{}' is an instance method; take the value on an "
                                    "instance",
                                    ot->cls->name, a.attr));
                return mk_method_value(*m, true);
            }
            if (ot->cls->is_open()) return t_unknown();
            err(a.line, a.col,
                pa_format("class '{}' has no attribute '{}'", ot->cls->name,
                            a.attr),
                "E2001");
            return t_unknown();
        }
        if (auto* f = ot->cls->field(a.attr)) {
            mark_self_field(a);  // 3.9：读 self.<字段> 记在方法所属类上
            // 带洞字段的读隔离（R15）。字段 Type 是类布局元数据，而
            // fill_hole 是 *hole = *with 原地改写；读出来共享同一 TypePtr 时，
            // 一次无关调用点就能把字段的洞改写掉（实测 tools/audit_dict_writes.py
            // 的 Report.events: list 被回填成 list[tuple[ObjState, unknown]]）。
            //
            // R16 修正：隔离粒度必须是「定义类的检查期结束之后」，而不是所有
            // 读。类体还在检查时字段类型仍在推断中，同一类里**后检查的方法**
            // 对字段容器的细化（self.f.append(v) 的 merge_elem / self.f[i]=v）
            // 正是通过共享别名回落到**先检查方法**已记录的类型上的：
            // stdlib/weakref.py 的 WeakSet._purge 在 add 之前定义，for r in
            // self._refs 的元素类型靠后面 add 里的 append(ref(...)) 填上；
            // 全量克隆会让 r 停在带洞 unknown，r() 退化成泛化间接调用
            // （call *(%r11)，把实例头当闭包入口）→ 运行期跳非可执行地址。
            // 因此：定义类自身检查期间共享（推断仍可收敛），之后冻结。
            const bool defining_class = cur_class_ != nullptr && ot->cls == cur_class_;
            return export_infer_enabled() && !defining_class ? clone_holey(f->ty) : f->ty;
        }
        // 装饰方法在类属性里也有包装函数，必须先按方法查，
        // 否则会把含 self 的包装签名当成方法值的类型。
        if (const MethodInfo* m = ot->cls->method(a.attr))
            return mk_method_value(*m, false);
        if (const ClassAttrInfo* ca = ot->cls->class_attr(a.attr)) return ca->ty;
        // `self.x` 找不到：可能是 mixin 组合出来的成员，也可能
        // 是类体里赋的类属性——两种都不是错误，静态上认输。
        if (is_self_attr(a)) return t_unknown();
        // 有外部基类时成员表本来就不全，查不到不等于不存在
        if (ot->cls->is_open()) return t_unknown();
        // 0.664：类定义了 __getattr__ / __getattribute__ → 任意属性名都可能有值。
        // CPython 的代理类大量用这个（`xmlrpc.client.ServerProxy.currentTime`、
        // `pyexpat._ClosedParser.ErrorColumnNumber`），静态表里当然没有，
        // 但报错就是误报。
        // P4（dynattr）：签名合法的 __getattr__ 按声明返回类型给值（降级层真的
        // 会按槽调用它）；跨模块继承拿不到 MethodInfo 时按接口里的槽 + float
        // 位保守给 unknown/float；签名不合法时保持旧行为（unknown）。
        if (const MethodInfo* gm = dynattr_dunder(ot->cls, "__getattr__")) {
            if (gm->call_sig && gm->call_sig->ret) return gm->call_sig->ret;
            return t_unknown();
        }
        if (ot->cls->getattr_slot >= 0)
            return ot->cls->getattr_ret_float ? t_float() : t_unknown();
        if (ot->cls->method("__getattr__") || ot->cls->method("__getattribute__"))
            return t_unknown();
        // 类已因 setattr/hasattr/getattr 或非字面量名字开启了动态属性：
        // 读取落到运行期 dict。注意不能因为一次普通读取就 self-mark，
        // 否则拼错的字段名会被当成动态属性静默放过。
        dict_audit::read("front", file(), ot->cls, "tc:expr-attr:needs-dict-gate");
        if (ot->cls->needs_dict) return t_unknown();
        err(a.line, a.col,
            pa_format("'{}' object has no attribute '{}'", ot->cls->name, a.attr), "E2001");
        return t_unknown();
    }
    // 属性（不是方法）不能当可调用对象用：int.bit_length 是方法，
    // int.numerator 是属性，`n.numerator` 取到的是数值本身
    if (is_property_name(a.attr) && has_method(ot, a.attr)) return t_unknown();
    if (has_method(ot, a.attr)) return mk_bound(ot, a.attr);
    if (ot->kind == TyKind::None) {
        // None 接收者的属性多是 flow-narrowing 丢失；conservative。
        return t_unknown();
    }
    err(a.line, a.col,
        pa_format("'{}' object has no attribute '{}'", type_name(ot), a.attr), "E2001");
    return t_unknown();
}

}  // namespace pyadamas
