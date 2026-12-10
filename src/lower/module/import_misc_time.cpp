// lower/import_misc.cpp —— functools/datetime/pathlib/json 的降级
#include "lower/impl.h"
#include "common/pa_format.h"
#include <climits>
#include "typecheck/tc_query.h"

namespace pyadamas {

// import_misc_time.cpp —— datetime/pathlib/json 内建模块降级（0.804 从 import_misc.cpp 拆出）

VReg Lowerer::lower_datetime(const std::string& member, Call& c) {
    // timedelta 收同名关键字参数，其它构造函数不收。
    if (!c.keywords.empty() && member != "timedelta") {
        err(c.line, c.col, pa_format("datetime.{}() does not take keyword arguments", member));
    }
    if (member == "timedelta") {
        TypePtr tdty = tc_.type_of(&c);
        if (!tdty || tdty->kind != TyKind::TimeDelta) tdty = new_ty(TyKind::TimeDelta);
        static const char* kParams[7] = {"days",         "seconds", "microseconds",
                                         "milliseconds", "minutes", "hours",
                                         "weeks"};
        VReg vals[7];
        bool set[7] = {false, false, false, false, false, false, false};
        for (int i = 0; i < 7; ++i) vals[i] = const_int(0);
        if (c.args.size() > 7) {
            err(c.line, c.col,
                pa_format("datetime.timedelta() takes at most 7 arguments, got {}",
                            c.args.size()));
        }
        for (size_t i = 0; i < c.args.size() && i < 7; ++i) {
            vals[i] = coerce(expr(*c.args[i]), tc_.type_of(c.args[i].get()), t_int());
            set[i] = true;
        }
        for (auto& kw : c.keywords) {
            int idx = -1;
            for (int i = 0; i < 7; ++i)
                if (kw.arg == kParams[i]) idx = i;
            if (idx < 0) {
                err(kw.value->line, kw.value->col,
                    pa_format("datetime.timedelta() got an unexpected keyword argument '{}'",
                                kw.arg));
                expr(*kw.value);
                continue;
            }
            if (set[idx]) {
                err(kw.value->line, kw.value->col,
                    pa_format("datetime.timedelta() got multiple values for argument '{}'",
                                kw.arg));
                expr(*kw.value);
                continue;
            }
            vals[idx] = coerce(expr(*kw.value), tc_.type_of(kw.value.get()), t_int());
            set[idx] = true;
        }
        // 单位换算放进整数运算，运行时只接收 days / seconds / microseconds。
        auto mul_add = [&](VReg a, int64_t k, VReg b) {
            Inst m;
            m.op = IrOp::Bin;
            m.bop = BinKind::Mul;
            m.a = a;
            m.b = const_int(k);
            VReg mv = def(t_int(), std::move(m));
            Inst ad;
            ad.op = IrOp::Bin;
            ad.bop = BinKind::Add;
            ad.a = mv;
            ad.b = b;
            return def(t_int(), std::move(ad));
        };
        VReg days = mul_add(vals[6], 7, vals[0]);                 // weeks * 7 + days
        VReg micros = mul_add(vals[3], 1000, vals[2]);            // millis * 1000 + micros
        VReg secs = mul_add(vals[5], 3600, mul_add(vals[4], 60, vals[1]));
        VReg v = call_runtime(RtFn::TimeDeltaNew, tdty, {days, secs, micros});
        push_temp(v);
        return v;
    }
    TypePtr rt = tc_.type_of(&c);
    if (!rt || rt->kind != TyKind::DateTime) rt = new_ty(TyKind::DateTime);
    if (member == "now" || member == "today") {
        if (!c.args.empty())
            err(c.line, c.col, pa_format("datetime.{}() takes no arguments", member));
        VReg v = call_runtime(RtFn::DateTimeNow, rt, {const_int(member == "today" ? 1 : 0)});
        push_temp(v);
        return v;
    }
    // 实参按从左到右求值（C++ 不保证花括号里的求值顺序，必须分开写）。
    auto iarg = [&](size_t i) {
        return coerce(expr(*c.args[i]), tc_.type_of(c.args[i].get()), t_int());
    };
    if (member == "date") {
        if (c.args.size() != 3) {
            err(c.line, c.col, "datetime.date() takes 3 arguments (year, month, day)");
            return const_none();
        }
        VReg y = iarg(0);
        VReg mo = iarg(1);
        VReg d = iarg(2);
        VReg v = call_runtime(RtFn::DateNew, rt, {y, mo, d});
        push_temp(v);
        return v;
    }
    if (member == "datetime") {
        if (c.args.size() != 3 && c.args.size() != 6) {
            err(c.line, c.col, "datetime.datetime() takes 3 or 6 arguments");
            return const_none();
        }
        VReg y = iarg(0);
        VReg mo = iarg(1);
        VReg d = iarg(2);
        VReg h = const_int(0);
        VReg mi = const_int(0);
        VReg s = const_int(0);
        if (c.args.size() == 6) {
            h = iarg(3);
            mi = iarg(4);
            s = iarg(5);
        }
        VReg v = call_runtime(RtFn::DateTimeNew, rt, {y, mo, d, h, mi, s});
        push_temp(v);
        return v;
    }
    err(c.line, c.col, pa_format("datetime.{} is not supported", member), "E3001");
    return const_none();
}

VReg Lowerer::lower_pathlib(const std::string& member, Call& c) {
    if (member == "Path") {
        if (!c.keywords.empty()) {
            err(c.line, c.col, "pathlib.Path() does not take keyword arguments");
        }
        if (c.args.size() != 1) {
            err(c.line, c.col, "pathlib.Path() takes exactly one argument");
            return const_none();
        }
        TypePtr rt = tc_.type_of(&c);
        if (!rt || rt->kind != TyKind::Path) rt = new_ty(TyKind::Path);
        VReg s = expr(*c.args[0]);
        s = coerce(s, tc_.type_of(c.args[0].get()), t_str());
        VReg v = call_runtime(RtFn::PathNew, rt, {s});
        push_temp(v);
        return v;
    }
    err(c.line, c.col, pa_format("pathlib.{} is not supported", member), "E3001");
    return const_none();
}

VReg Lowerer::lower_json(const std::string& member, Call& c) {
    // dumps 收 indent= / sort_keys= / ensure_ascii= / separators= / allow_nan=，
    // 其它几个不收关键字。
    if (!c.keywords.empty() && member != "dumps" && member != "dump") {
        err(c.line, c.col, pa_format("json.{}() does not take keyword arguments", member));
    }
    if (member == "dumps") {
        if (c.args.size() != 1) {
            err(c.line, c.col,
                pa_format("json.dumps() expects 1 positional argument, got {}", c.args.size()));
            return const_none();
        }
        // indent 用 INT64_MIN 哨兵表示 None（紧凑）；0/负数是「换行不缩进」，
        // 与 CPython 一致。flags 打包：bit0 sort_keys / bit1 ensure_ascii /
        // bit2 allow_nan（默认 0b110）。seps 传 tuple[str,str] 指针或 0。
        VReg indent = const_int(INT64_MIN);
        VReg sort_keys = const_int(0);
        VReg ensure_ascii = const_int(1);
        VReg allow_nan = const_int(1);
        VReg seps = const_int(0);
        for (auto& kw : c.keywords) {
            if (kw.arg == "indent") {
                TypePtr kt = tc_.type_of(kw.value.get());
                if (kt && kt->kind == TyKind::None) {
                    indent = const_int(INT64_MIN);
                } else {
                    indent = coerce(expr(*kw.value), kt, t_int());
                }
            } else if (kw.arg == "sort_keys") {
                sort_keys = coerce(expr(*kw.value), tc_.type_of(kw.value.get()), t_bool());
            } else if (kw.arg == "ensure_ascii") {
                ensure_ascii = coerce(expr(*kw.value), tc_.type_of(kw.value.get()), t_bool());
            } else if (kw.arg == "allow_nan") {
                allow_nan = coerce(expr(*kw.value), tc_.type_of(kw.value.get()), t_bool());
            } else if (kw.arg == "separators") {
                TypePtr st = tc_.type_of(kw.value.get());
                if (!st || st->kind != TyKind::Tuple || st->variadic ||
                    st->sub.size() != 2 || !st->sub[0] ||
                    st->sub[0]->kind != TyKind::Str || !st->sub[1] ||
                    st->sub[1]->kind != TyKind::Str) {
                    err(kw.value->line, kw.value->col,
                        "json.dumps() separators must be a tuple[str, str]");
                }
                seps = expr(*kw.value);
            } else {
                err(kw.value->line, kw.value->col,
                    pa_format("json.dumps() got an unexpected keyword argument '{}'", kw.arg));
            }
        }
        auto bin = [&](BinKind k, VReg a, VReg b) {
            Inst in;
            in.op = IrOp::Bin;
            in.bop = k;
            in.a = a;
            in.b = b;
            return def(t_int(), std::move(in));
        };
        VReg flags = bin(BinKind::BitOr, sort_keys,
                         bin(BinKind::Shl, ensure_ascii, const_int(1)));
        flags = bin(BinKind::BitOr, flags, bin(BinKind::Shl, allow_nan, const_int(2)));
        TypePtr vt = tc_.type_of(c.args[0].get());
        /* 0.954：异构/未知容器（{"a": 1, "b": "x"}）静态描述符构造不出来，
           走运行期动态序列化（jb_any_value，按实际种类递归）。 */
        if (!json_descible(vt)) {
            VReg dv = expr(*c.args[0]);
            /* R20：动态路径同样吃 ensure_ascii（flags 由上面的关键字算好）。 */
            VReg ds = call_runtime(RtFn::JsonDumpsAnyF, t_str(), {dv, indent, flags});
            push_temp(ds);
            return ds;
        }
        std::string desc;
        if (!json_desc(vt, desc, c.args[0]->line, c.args[0]->col)) return const_none();
        if (vt && vt->kind == TyKind::None) return const_str("null");
        VReg v = expr(*c.args[0]);
        VReg s = call_runtime(RtFn::JsonDumps, t_str(),
                              {v, const_str(desc), indent, flags, seps});
        push_temp(s);
        return s;
    }
    if (member == "dump") {
        if (c.args.size() != 2) {
            err(c.line, c.col,
                pa_format("json.dump() expects 2 positional arguments, got {}", c.args.size()));
            return const_none();
        }
        VReg indent = const_int(INT64_MIN);
        // 默认 flags：ensure_ascii(bit1) | allow_nan(bit2)。
        // 只有写了 ensure_ascii= 才分配它的临时槽：没写时下面的 flags 保持
        // 常量 6，产物与改动前逐字节相同（不白占一个 IR 值）。
        VReg ensure_ascii = kNoReg;
        bool has_ensure_ascii = false;
        for (auto& kw : c.keywords) {
            if (kw.arg == "indent") {
                TypePtr kt = tc_.type_of(kw.value.get());
                if (kt && kt->kind == TyKind::None) {
                    indent = const_int(INT64_MIN);
                } else {
                    indent = coerce(expr(*kw.value), kt, t_int());
                }
            } else if (kw.arg == "ensure_ascii") {
                has_ensure_ascii = true;
                ensure_ascii =
                    coerce(expr(*kw.value), tc_.type_of(kw.value.get()), t_bool());
            } else {
                err(kw.value->line, kw.value->col,
                    pa_format("json.dump() got an unexpected keyword argument '{}'", kw.arg));
            }
        }
        // 没写 ensure_ascii= 时保持常量 6（与改动前逐字节相同的产物）；
        // 写了才生成运行时打包：flags = allow_nan(bit2)=1 | ensure_ascii << 1
        VReg flags = const_int(6);
        if (has_ensure_ascii) {
            auto bin = [&](BinKind k, VReg a, VReg b) {
                Inst in;
                in.op = IrOp::Bin;
                in.bop = k;
                in.a = a;
                in.b = b;
                return def(t_int(), std::move(in));
            };
            flags = bin(BinKind::BitOr, const_int(4),
                        bin(BinKind::Shl, ensure_ascii, const_int(1)));
        }
        TypePtr vt = tc_.type_of(c.args[0].get());
        /* R20：动态值（unknown/异构容器）没有静态描述符，走运行期动态序列化。 */
        if (!json_descible(vt)) {
            VReg v = expr(*c.args[0]);
            VReg fp = expr(*c.args[1]);
            call_void(RtFn::JsonDumpAny, {v, fp, indent, flags});
            return const_none();
        }
        std::string desc;
        if (!json_desc(vt, desc, c.args[0]->line, c.args[0]->col)) return const_none();
        VReg v = expr(*c.args[0]);
        VReg fp = expr(*c.args[1]);
        call_void(RtFn::JsonDump, {v, const_str(desc), fp, indent, flags});
        return const_none();
    }
    if (member == "load") {
        if (c.args.size() != 1) {
            err(c.line, c.col,
                pa_format("json.load() expects 1 positional argument, got {}", c.args.size()));
            return const_none();
        }
        // 返回 unknown：CPython 的 load 返回类型本来就是动态的（没有 sample 参数）。
        VReg fp = expr(*c.args[0]);
        return call_runtime(RtFn::JsonLoad, t_unknown(), {fp});
    }
    if (member == "loads") {
        // 0.952：`json.loads(text)` 单参 = 动态 JSON（与 json.parse 同一条路径，
        // 返回 unknown）。CPython 的 loads 本来就没有 sample 参数；原来的两参
        // 形态是 PyAdamas 用「样例值」换静态类型的扩展，保留不变。
        if (c.args.size() == 1) {
            VReg text0 = expr(*c.args[0]);
            text0 = coerce(text0, tc_.type_of(c.args[0].get()), t_str());
            VReg v0 = call_runtime(RtFn::JsonParse, t_unknown(), {text0});
            push_temp_unknown(v0);
            return v0;
        }
        if (c.args.size() != 2) {
            err(c.line, c.col,
                pa_format("json.loads() expects 1 or 2 arguments (text[, sample]), got {}",
                            c.args.size()));
            return const_none();
        }
        // 样例值只提供类型，运行时不求值（类型检查阶段已经检查过）。
        TypePtr sample = tc_.type_of(c.args[1].get());
        std::string desc;
        if (!json_desc(sample, desc, c.args[1]->line, c.args[1]->col, /*for_loads=*/true))
            return const_none();
        VReg text = expr(*c.args[0]);
        VReg v = call_runtime(RtFn::JsonLoads, sample, {text, const_str(desc)});
        if (ir_is_heap(sample)) push_temp(v);
        return v;
    }

    // ── 动态 JSON（0.447）────────────────────────────────────────
    // json.parse(text)：解析器按文本自身构造值，静态类型统一 unknown。
    if (member == "parse") {
        if (c.args.size() != 1) {
            err(c.line, c.col,
                pa_format("json.parse() expects 1 argument, got {}", c.args.size()));
            return const_none();
        }
        VReg text = expr(*c.args[0]);
        text = coerce(text, tc_.type_of(c.args[0].get()), t_str());
        VReg v = call_runtime(RtFn::JsonParse, t_unknown(), {text});
        push_temp_unknown(v);
        return v;
    }
    // json.stringify(v)：静态描述符里 unknown 记为 'u'，运行期按值判型
    // （null/bool 盒、CPYFLOAT 盒、str/list/dict 都能精确还原）。
    if (member == "stringify") {
        if (c.args.size() != 1) {
            err(c.line, c.col,
                pa_format("json.stringify() expects 1 argument, got {}",
                            c.args.size()));
            return const_none();
        }
        TypePtr vt = tc_.type_of(c.args[0].get());
        std::string desc;
        json_desc_dyn(vt, desc, c.args[0]->line, c.args[0]->col);
        VReg v = expr(*c.args[0]);
        // indent=INT64_MIN（紧凑：", " / ": "）、flags=0b110（ensure_ascii +
        // allow_nan）、seps=NULL —— 与 json.dumps 的默认口径一致。
        VReg s = call_runtime(RtFn::JsonDumps, t_str(),
                              {v, const_str(desc), const_int(INT64_MIN),
                               const_int(0b110), const_int(0)});
        push_temp(s);
        return s;
    }
    // 访问辅助：全部走 RtFn::JsonOp 一个入口，op 编码与 runtime/rt_json.c
    // 的 JSONOP_* 逐项对齐（新增 helper 时两边一起改）。
    {
        struct JsonOpInfo {
            const char* name;
            int64_t op;
            size_t nargs;
        };
        static const JsonOpInfo kJsonOps[] = {
            {"get", 1, 2},       {"get_or", 2, 3},  {"has", 3, 2},
            {"len", 4, 1},       {"keys", 5, 1},    {"type", 6, 1},
            {"is_null", 7, 1},   {"as_str", 8, 1},  {"as_int", 9, 1},
            {"as_float", 10, 1}, {"as_bool", 11, 1}, {"null", 12, 0},
            {"bool", 13, 1},     {"as_dict", 14, 1}, {"as_list", 15, 1},
            {"path", 16, 2},
        };
        for (const auto& info : kJsonOps) {
            std::string name = info.name;
            if (member != name) continue;
            if (c.args.size() != info.nargs) {
                err(c.line, c.col,
                    pa_format("json.{}() expects {} argument{}, got {}", name,
                                info.nargs, info.nargs == 1 ? "" : "s",
                                c.args.size()));
                return const_none();
            }
            std::vector<VReg> vals;
            vals.reserve(3);
            for (auto& arg : c.args) vals.push_back(expr(*arg));
            if (name == "bool")
                vals[0] = coerce(vals[0], tc_.type_of(c.args[0].get()), t_bool());
            while (vals.size() < 3) vals.push_back(const_int(0));
            TypePtr rt = t_unknown();
            if (name == "has" || name == "is_null" || name == "as_bool")
                rt = t_bool();
            else if (name == "len" || name == "as_int")
                rt = t_int();
            else if (name == "type" || name == "as_str")
                rt = t_str();
            else if (name == "as_float")
                rt = t_float();
            else if (name == "keys")
                rt = mk_list(t_str());
            else if (name == "as_dict")
                rt = mk_dict(t_str(), t_unknown());
            else if (name == "as_list")
                rt = mk_list(t_unknown());
            VReg r = call_runtime(RtFn::JsonOp, rt,
                                  {const_int(info.op), vals[0], vals[1], vals[2]});
            if (rt->kind == TyKind::Unknown) push_temp_unknown(r);
            else if (ir_is_heap(rt)) push_temp(r);
            return r;
        }
    }
    err(c.line, c.col, pa_format("json.{} is not supported", member), "E3001");
    return const_none();
}

}  // namespace pyadamas
