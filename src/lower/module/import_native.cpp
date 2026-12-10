// lower/import_native.cpp —— 标准库原生调用：random/popen/itertools
#include "lower/impl.h"

#include "common/re_groups.h"
#include "common/pa_format.h"
#include <cstdio>
#include "typecheck/tc_query.h"

namespace pyadamas {

VReg Lowerer::lower_random_extra(const std::string& member, Call& c) {
    // choices 的 k 是关键字参数，其它几个不收关键字。
    if (!c.keywords.empty() && member != "choices") {
        err(c.line, c.col, pa_format("random.{}() does not take keyword arguments", member));
    }
    auto iarg = [&](size_t i) {
        return coerce(expr(*c.args[i]), tc_.type_of(c.args[i].get()), t_int());
    };
    auto farg = [&](size_t i) {
        return coerce(expr(*c.args[i]), tc_.type_of(c.args[i].get()), t_float());
    };
    if (member == "randrange") {
        if (c.args.size() < 1 || c.args.size() > 3) {
            err(c.line, c.col,
                pa_format("random.randrange() takes 1 to 3 arguments, got {}", c.args.size()));
            return const_none();
        }
        VReg a = const_int(0);
        VReg b = const_int(0);
        VReg step = const_int(1);
        if (c.args.size() == 1) {
            b = iarg(0);
        } else {
            a = iarg(0);
            b = iarg(1);
            if (c.args.size() == 3) step = iarg(2);
        }
        return call_runtime(RtFn::RandRange, t_int(), {const_int(0), a, b, step});
    }
    if (member == "getrandbits") {
        if (c.args.size() != 1) {
            err(c.line, c.col, "random.getrandbits() takes exactly one argument");
            return const_none();
        }
        VReg k = iarg(0);
        return call_runtime(RtFn::RandGetrandbits, t_int(), {const_int(0), k});
    }
    if (member == "gauss") {
        if (c.args.size() != 2) {
            err(c.line, c.col, "random.gauss() takes exactly two arguments");
            return const_none();
        }
        VReg mu = farg(0);
        VReg sigma = farg(1);
        return call_runtime(RtFn::RandGauss, t_float(), {const_int(0), mu, sigma});
    }
    if (member == "expovariate") {
        if (c.args.size() != 1) {
            err(c.line, c.col, "random.expovariate() takes exactly one argument");
            return const_none();
        }
        VReg lambd = farg(0);
        return call_runtime(RtFn::RandExpovariate, t_float(), {const_int(0), lambd});
    }
    if (member == "triangular") {
        if (c.args.size() < 2 || c.args.size() > 3) {
            err(c.line, c.col,
                pa_format("random.triangular() takes 2 or 3 arguments, got {}", c.args.size()));
            return const_none();
        }
        VReg lo = farg(0);
        VReg hi = farg(1);
        VReg mode;
        if (c.args.size() == 3) {
            mode = farg(2);
        } else {
            // 没给 mode 时取中点 (low + high) / 2
            Inst add;
            add.op = IrOp::Bin;
            add.bop = BinKind::Add;
            add.a = lo;
            add.b = hi;
            VReg sum = def(t_float(), std::move(add));
            Inst div;
            div.op = IrOp::Bin;
            div.bop = BinKind::Div;
            div.a = sum;
            div.b = const_float(2.0);
            mode = def(t_float(), std::move(div));
        }
        return call_runtime(RtFn::RandTriangular, t_float(), {const_int(0), lo, hi, mode});
    }
    if (member == "sample" || member == "choices") {
        // sample 用位置参数 (seq, k)；choices 跟 CPython 一样用 k= 关键字。
        size_t want = member == "sample" ? 2 : 1;
        if (c.args.size() != want) {
            err(c.line, c.col,
                pa_format("random.{}() takes {} positional argument{}, got {}", member, want,
                            want == 1 ? "" : "s", c.args.size()));
            return const_none();
        }
        VReg k;
        if (member == "sample") {
            k = iarg(1);
        } else if (!c.keywords.empty()) {
            if (c.keywords[0].arg != "k") {
                err(c.line, c.col, "random.choices() only takes the k= keyword");
                return const_none();
            }
            k = coerce(expr(*c.keywords[0].value),
                       tc_.type_of(c.keywords[0].value.get()), t_int());
        } else {
            k = const_int(1);
        }
        TypePtr st = tc_.type_of(c.args[0].get());
        TypePtr et = t_unknown();
        VReg seq;
        if (st && st->kind == TyKind::Str) {
            seq = call_runtime(RtFn::StrToList, mk_list(t_str()), {expr(*c.args[0])});
            push_temp(seq);
            et = t_str();
        } else {
            seq = expr(*c.args[0]);
            if (st && st->kind == TyKind::List) {
                if (!st->sub.empty()) et = st->sub[0];
            } else if (st && st->kind == TyKind::Tuple) {
                if (!st->sub.empty()) {
                    et = st->sub[0];
                    for (size_t i = 1; i < st->sub.size(); ++i) et = join(et, st->sub[i]);
                }
            }
        }
        TypePtr rt = tc_.type_of(&c);
        if (!rt || rt->kind != TyKind::List) rt = mk_list(et);
        VReg v = call_runtime(member == "sample" ? RtFn::RandSample : RtFn::RandChoices, rt,
                              {const_int(0), seq, k});
        push_temp(v);
        return v;
    }
    err(c.line, c.col, pa_format("random.{} is not supported", member), "E3001");
    return const_none();
}  // namespace pyadamas

/* stdin/stdout/stderr 的取值：None → 0（继承），PIPE/STDOUT/DEVNULL 是模块
   常量，已经降级成 -1/-2/-3 的整数常量，这里直接取整数值。 */
VReg Lowerer::stream_mode(Expr& e) {
    VReg v = expr(e);
    TypePtr t = tc_.type_of(&e);
    if (t && t->kind == TyKind::None) return const_int(0);
    return coerce(v, t, t_int());
}

VReg Lowerer::lower_popen(Call& c) {
    if (c.args.size() != 1) {
        err(c.line, c.col,
            pa_format("subprocess.Popen() takes exactly one positional argument, got {}",
                        c.args.size()));
        return const_none();
    }
    TypePtr at = tc_.type_of(c.args[0].get());
    VReg argv;
    if (at && at->kind == TyKind::Str) {
        // Popen("cmd", shell=True)：字符串当单条命令，包成单元素列表。
        VReg s = expr(*c.args[0]);
        argv = call_runtime(RtFn::StrWrapList, mk_list(t_str()), {s});
        push_temp(argv);
    } else {
        if (at && at->kind != TyKind::List && at->kind != TyKind::Unknown)
            err(c.args[0]->line, c.args[0]->col,
                pa_format("subprocess.Popen() expects a list of str or a str, got '{}'",
                            type_name(at)));
        argv = expr(*c.args[0]);
    }

    VReg shell = const_bool(false);
    VReg cwd = const_str("");
    VReg in_mode = const_int(0);
    VReg out_mode = const_int(0);
    VReg err_mode = const_int(0);
    for (auto& kw : c.keywords) {
        if (kw.arg == "shell") {
            shell = coerce(expr(*kw.value), tc_.type_of(kw.value.get()), t_bool());
        } else if (kw.arg == "cwd") {
            TypePtr vt = tc_.type_of(kw.value.get());
            VReg v = expr(*kw.value);
            cwd = (vt && vt->kind == TyKind::None) ? const_str("") : coerce(v, vt, t_str());
        } else if (kw.arg == "stdin") {
            in_mode = stream_mode(*kw.value);
        } else if (kw.arg == "stdout") {
            out_mode = stream_mode(*kw.value);
        } else if (kw.arg == "stderr") {
            err_mode = stream_mode(*kw.value);
        } else if (kw.arg == "text") {
            // PyAdamas 的 subprocess 始终返回文本：text 只做求值，不影响行为。
            expr(*kw.value);
        } else {
            err(kw.value->line, kw.value->col,
                pa_format("subprocess.Popen() got an unexpected keyword argument '{}'",
                            kw.arg));
        }
    }

    TypePtr rt = new_ty(TyKind::Popen);
    VReg v = call_runtime(RtFn::PopenNew, rt,
                          {argv, shell, cwd, in_mode, out_mode, err_mode});
    push_temp(v);
    return v;
}

/* subprocess.run(...)：参数全部手工装配（5 个运行期实参，flags/modes 打包）。
   - 第一个位置实参：str 包成单元素列表（shell=True 的常见形态），list/tuple
     /unknown 原样传（tuple 与 list 同布局）。CPython 的 subprocess.run(*popenargs)
     只把第 1 个位置实参当 argv，其余位置实参本实现仍要求用关键字传。
   - stdout=/stderr=/stdin= 收 None（继承）、PIPE(-1)/STDOUT(-2)/DEVNULL(-3)，
     以及 file 对象（取 fileno() 交给子进程 dup2）。CPython 里 CompletedProcess
     只在 PIPE 时有 stdout/stderr 文本；这里未捕获时运行期返回空串。 */
VReg Lowerer::lower_subprocess_run(Call& c) {
    if (c.args.empty()) {
        err(c.line, c.col, "subprocess.run() needs an argument list");
        return const_none();
    }
    TypePtr at = tc_.type_of(c.args[0].get());
    VReg argv;
    if (at && at->kind == TyKind::Str) {
        VReg s = expr(*c.args[0]);
        argv = call_runtime(RtFn::StrWrapList, mk_list(t_str()), {s});
        push_temp(argv);
    } else {
        if (at && at->kind != TyKind::List && at->kind != TyKind::Tuple &&
            at->kind != TyKind::Unknown)
            err(c.args[0]->line, c.args[0]->col,
                pa_format("subprocess.run() expects a str or a list of str, got '{}'",
                            type_name(at)));
        argv = expr(*c.args[0]);
    }

    VReg capture = const_bool(false);
    VReg text = const_bool(false);
    VReg timeout = const_float(-1.0);
    VReg check = const_bool(false);
    VReg shell = const_bool(false);
    VReg cwd = const_str("");
    VReg stdin_mode = const_int(0);
    VReg stdout_mode = const_int(0);
    VReg stderr_mode = const_int(0);
    /* stdin/stdout/stderr 的取值：None → 0（继承），PIPE/STDOUT/DEVNULL 是模块
       常量（-1/-2/-3，编译期整数常量直接取整数值），file 对象 → 运行期取 fileno。
       静态类型 unknown 时无法安全解码（可能是 file 指针也可能是整数），显式报错，
       不生成按 int 硬解的代码。 */
    auto subprocess_stream = [&](Expr& e) -> VReg {
        TypePtr t = tc_.type_of(&e);
        if (t && t->kind == TyKind::None) {
            expr(e);
            return const_int(0);
        }
        if (t && t->kind == TyKind::File) {
            VReg f = expr(e);
            return call_runtime(RtFn::FileFileno, t_int(), {f});
        }
        if (t && t->kind == TyKind::Unknown) {
            err(e.line, e.col,
                "subprocess.run() 的 stdin/stdout/stderr 需要是 None/PIPE/STDOUT/"
                "DEVNULL 或 file 对象；静态类型 unknown（先收窄/标注）");
            return const_int(0);
        }
        VReg v = expr(e);
        return coerce(v, t, t_int());
    };
    if (c.args.size() > 1)
        err(c.args[1]->line, c.args[1]->col,
            "subprocess.run() 的其余参数要用关键字传（capture_output= / stdout= 等）");
    for (auto& kw : c.keywords) {
        if (kw.arg == "capture_output") {
            capture = coerce(expr(*kw.value), tc_.type_of(kw.value.get()), t_bool());
        } else if (kw.arg == "text") {
            text = coerce(expr(*kw.value), tc_.type_of(kw.value.get()), t_bool());
        } else if (kw.arg == "timeout") {
            timeout = coerce(expr(*kw.value), tc_.type_of(kw.value.get()), t_float());
        } else if (kw.arg == "check") {
            check = coerce(expr(*kw.value), tc_.type_of(kw.value.get()), t_bool());
        } else if (kw.arg == "shell") {
            shell = coerce(expr(*kw.value), tc_.type_of(kw.value.get()), t_bool());
        } else if (kw.arg == "cwd") {
            TypePtr vt = tc_.type_of(kw.value.get());
            VReg v = expr(*kw.value);
            cwd = (vt && vt->kind == TyKind::None) ? const_str("") : coerce(v, vt, t_str());
        } else if (kw.arg == "stdin") {
            stdin_mode = subprocess_stream(*kw.value);
        } else if (kw.arg == "stdout") {
            stdout_mode = subprocess_stream(*kw.value);
        } else if (kw.arg == "stderr") {
            stderr_mode = subprocess_stream(*kw.value);
        } else {
            err(kw.value->line, kw.value->col,
                pa_format("subprocess.run() got an unexpected keyword argument '{}'",
                            kw.arg));
        }
    }

    /* 运行期实参压到 5 个（argv/flags/timeout/cwd/modes）：整数实参多于 6 个
       时 SysV 要落栈，而 RtFn 调用点的落栈路径没有生产用例；把 bool 打包成
       flags、三个流模式打包成 modes，两个目标 ABI 都只走寄存器。
       flags 位：0=capture_output 1=text 2=check 3=shell。 */
    auto to_int = [&](VReg v) { return coerce(v, t_bool(), t_int()); };
    auto bit_or = [&](VReg a, VReg b) -> VReg {
        Inst o;
        o.op = IrOp::Bin;
        o.bop = BinKind::BitOr;
        o.a = a;
        o.b = b;
        return def(t_int(), std::move(o));
    };
    auto shl = [&](VReg v, int64_t k) -> VReg {
        if (k == 0) return v;
        Inst s;
        s.op = IrOp::Bin;
        s.bop = BinKind::Shl;
        s.a = v;
        s.b = const_int(k);
        return def(t_int(), std::move(s));
    };
    VReg flags = to_int(capture);
    flags = bit_or(flags, shl(to_int(text), 1));
    flags = bit_or(flags, shl(to_int(check), 2));
    flags = bit_or(flags, shl(to_int(shell), 3));
    /* 每个模式字段必须先掩码到 21 位再左移：负值（-1..-3）的高位是 1，
       不掩码会把相邻字段污染成全 1。 */
    auto field = [&](VReg v, int64_t shift) -> VReg {
        Inst m;
        m.op = IrOp::Bin;
        m.bop = BinKind::BitAnd;
        m.a = v;
        m.b = const_int(0x1FFFFF);
        VReg masked = def(t_int(), std::move(m));
        return shl(masked, shift);
    };
    VReg modes = field(stdin_mode, 0);
    modes = bit_or(modes, field(stdout_mode, 21));
    modes = bit_or(modes, field(stderr_mode, 42));

    TypePtr rt = tc_.type_of(&c);
    if (!rt || rt->kind != TyKind::CompletedProcess) rt = t_completed();
    VReg v = call_runtime(RtFn::SubprocessRun, rt, {argv, flags, timeout, cwd, modes});
    push_temp(v);
    return v;
}


VReg Lowerer::call_native(const std::string& module, const std::string& member, Call& c,
                          const FuncInfoPtr& info) {
    if (module == "subprocess" && member == "Popen") return lower_popen(c);
    if (module == "subprocess" && member == "run" && !c.args.empty())
        return lower_subprocess_run(c);
    auto fn = native_fn(module, member);
    if (!fn) {
        err(c.line, c.col, pa_format("{}.{} is not a supported native function", module, member));
        return const_none();
    }
    // sys.exit(int | str)：CPython 的实参面是 int（退出码）或其它对象
    // （str(obj) 打到 stderr 后 exit(1)），省略等价于 exit(0)。运行期按
    // **静态类型**分派（pysig 的联合形参没有机器表示，不能交给 bind_args）。
    // 限制：没有 SystemExit 异常对象，try/except SystemExit 捕获不到。
    if (*fn == RtFn::SysExit) {
        if (!c.keywords.empty()) err(c.line, c.col, "sys.exit() takes no keyword arguments");
        else if (c.args.size() > 1)
            err(c.line, c.col,
                pa_format("sys.exit() takes at most 1 argument, got {}", c.args.size()));
        else if (c.args.empty()) {
            call_void(RtFn::SysExit, {const_int(0)});
        } else {
            Expr& a = *c.args[0];
            TypePtr t = tc_.type_of(&a);
            if (t && t->kind == TyKind::Str) {
                VReg s = coerce(expr(a), t, t_str());
                call_void(RtFn::SysExitStr, {s});
            } else if (t && t->kind == TyKind::None) {
                expr(a);  /* None 字面量无副作用，但仍按实参顺序求值 */
                call_void(RtFn::SysExit, {const_int(0)});
            } else {
                VReg v = expr(a);
                v = coerce(v, t, t_int());
                call_void(RtFn::SysExit, {v});
            }
        }
        return const_none();
    }
    // random 里带 rng 首参的几个函数：参数在 lower_random_extra 里手工装配。
    if (module == "random") {
        if (member == "randrange" || member == "getrandbits" || member == "gauss" ||
            member == "expovariate" || member == "triangular" || member == "sample" ||
            member == "choices") {
            return lower_random_extra(member, c);
        }
    }
    // time.strftime(fmt[, t])：t 可选（9 元组/9 元列表），参数在这里手工装配。
    if (module == "time" && member == "strftime") {
        if (c.args.empty() || c.args.size() > 2) {
            err(c.line, c.col,
                pa_format("time.strftime() takes 1 or 2 arguments, got {}", c.args.size()));
            return const_none();
        }
        VReg f = coerce(expr(*c.args[0]), tc_.type_of(c.args[0].get()), t_str());
        VReg tm = const_int(0);
        if (c.args.size() == 2) {
            TypePtr at = tc_.type_of(c.args[1].get());
            if (at && at->kind != TyKind::Tuple && at->kind != TyKind::List &&
                at->kind != TyKind::StructTime && at->kind != TyKind::Unknown) {
                err(c.line, c.col,
                    "time.strftime() second argument must be a struct_time tuple");
                return const_none();
            }
            tm = expr(*c.args[1]);
        }
        VReg s = call_runtime(RtFn::TimeStrftime, t_str(), {f, tm});
        push_temp(s);
        return s;
    }
    // os.makedirs(name, exist_ok=False)：exist_ok 可选，参数在这里手工装配。
    if (module == "os" && member == "makedirs") {
        if (c.args.empty() || c.args.size() > 2) {
            err(c.line, c.col,
                pa_format("os.makedirs() takes 1 or 2 arguments, got {}", c.args.size()));
            return const_none();
        }
        VReg p = expr(*c.args[0]);
        p = coerce(p, tc_.type_of(c.args[0].get()), t_str());
        VReg ok = const_bool(false);
        if (c.args.size() == 2)
            ok = coerce(expr(*c.args[1]), tc_.type_of(c.args[1].get()), t_bool());
        // stdlib2：exist_ok 关键字此前被静默丢弃（签名声明了但降级只装
        // 位置参），copytree(dirs_exist_ok=True) 因此恒报 FileExistsError。
        for (auto& kw : c.keywords)
            if (kw.arg == "exist_ok")
                ok = coerce(expr(*kw.value), tc_.type_of(kw.value.get()), t_bool());
        call_void(RtFn::OsMakedirs, {p, ok});
        return const_none();
    }
    // random.choice 返回序列元素类型，FuncInfo 的静态签名表达不了；
    // 结果类型以类型检查阶段记录在 Call 上的类型为准。
    if (module == "random" && member == "choice") {        if (c.args.size() != 1 || !c.keywords.empty()) {
            err(c.line, c.col, "random.choice() expects 1 positional argument");
            return const_none();
        }
        TypePtr st = tc_.type_of(c.args[0].get());
        VReg seq = expr(*c.args[0]);
        TypePtr elem = tc_.type_of(&c);
        if (st && st->kind == TyKind::Str) {
            seq = call_runtime(RtFn::StrToList, mk_list(t_str()), {seq});
            push_temp(seq);
            elem = t_str();
        }
        // 运行时返回借用元素；当元素是堆对象时补一个引用进临时栈。
        VReg v = call_runtime(*fn, elem ? elem : t_unknown(), {seq});
        if (ir_is_heap(elem)) {
            rc_inc(v);
            push_temp(v);
        }
        return v;
    }
    // re.findall 的返回类型随捕获组数变化：字面量模式且 >= 2 组时每个
    // 元素是 tuple[str, ...]（CPython 语义），走专用运行时入口；其余保持
    // 旧的 list[str] 口径（动态模式 / 单组 / 无组）。
    if (module == "re" && member == "findall" && !c.args.empty() &&
        re_literal_group_count(c.args[0].get()) >= 2) {
        std::vector<VReg> args = bind_args(c, info, nullptr);
        TypePtr rt = tc_.type_of(&c);
        if (!rt || rt->kind == TyKind::Unknown)
            rt = mk_list(mk_tuple(std::vector<TypePtr>{}));
        VReg v = call_runtime(RtFn::RegexFindAllGroupsStr, rt, std::move(args));
        if (ir_is_heap(rt)) push_temp(v);
        return v;
    }
    std::vector<VReg> args = bind_args(c, info, nullptr);
    if (module == "re" && (member == "search" || member == "match" || member == "fullmatch")) {
        int64_t mode = member == "search" ? 0 : member == "match" ? 1 : 2;
        args.push_back(const_int(mode));
        TypePtr rt = tc_.type_of(&c);
        if (!rt || rt->kind == TyKind::Unknown) rt = mk_optional(t_match());
        VReg v = call_runtime(RtFn::RegexSearchStr, rt, std::move(args));
        if (ir_is_heap(rt)) push_temp(v);
        return v;
    }
    if (*fn == RtFn::SysExit) {
        call_void(*fn, args);
        return const_none();
    }
    TypePtr rt = tc_.type_of(&c);
    if (!rt || rt->kind == TyKind::Unknown)
        rt = info && info->ret ? info->ret : t_float();
    VReg v = call_runtime(*fn, rt, std::move(args));
    if (ir_is_heap(rt)) push_temp(v);
    return v;
}


// ── 原生类构造器作值（R22 自举）────────────────────────────────────
//
// `from pathlib import Path` 之后，`Path` 出现在**值位置**（`type=Path`、
// `f = Path`）时，旧实现直接报「native function cannot be used as a value」。
// 原生类没有运行期类对象，这里按 (模块, 成员) 合成一个零捕获包装函数：
// 统一调用约定收到的 unknown 实参 → os.fspath 语义取路径串 → pa_path_new，
// 返回的 Path 指针按 unknown 交回调用点（FuncAddr 静态闭包，无需堆闭包）。
//
// 只登记 pathlib.Path：其它原生类的构造器形参编组各不相同（int/float/str…），
// 需要逐个给包装体的实参转换，等有真实用例再加。
VReg Lowerer::lower_pathlib(const NativeRef& ref, TypePtr ty) {
    if (ref.module != "pathlib" || ref.member != "Path") return kNoReg;
    const std::string label = "__pa_natval_pathlib_Path";
    int widx = -1;
    for (size_t i = 0; i < mod_.funcs.size(); ++i)
        if (mod_.funcs[i]->name == label) {
            widx = static_cast<int>(i);
            break;
        }
    if (widx < 0) {
        IRFunction* wf = mod_.add_func(label);
        widx = static_cast<int>(mod_.funcs.size()) - 1;
        wf->ret = t_unknown();
        push_frame(wf, nullptr);
        int entry = new_block("entry");
        switch_to(entry);
        st_->fn_mark = rc_mark_at(st_->fn_mark_block, st_->fn_mark_pos);
        int ps = wf->new_slot(t_unknown());
        wf->params.push_back(IRParam{"arg", t_unknown(), ps});
        inc_params();
        VReg a = load_slot(ps, t_unknown());
        // 入口按 os.fspath 口径收：str 原样 / Path 取内部串 / 其它 TypeError。
        VReg s = call_runtime(RtFn::AnyPathStr, t_str(), {a});
        TypePtr pty = new_ty(TyKind::Path);
        Inst in;
        in.op = IrOp::CallRt;
        in.imm = static_cast<int64_t>(RtFn::PathNew);
        in.args = {s};
        in.ty = pty;
        VReg p = def_heap(pty, std::move(in));
        // 包装函数的声明返回类型是 unknown（调用点不知道构造器的真实返回）；
        // 先把 Path 标成 unknown 再按 unknown 出口口径补引用。
        VReg r = retype(p, t_unknown());
        emit_return(r, t_unknown());
        pop_frame();
    }
    Inst fa;
    fa.op = IrOp::FuncAddr;
    fa.imm = widx;
    TypePtr vt = (ty && ty->kind == TyKind::Func) ? ty : t_unknown();
    return def(vt, std::move(fa));
}

}
