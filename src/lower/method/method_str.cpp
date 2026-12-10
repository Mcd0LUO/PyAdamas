// lower/method_str.cpp —— str / bytes 的方法调用降级
#include "lower/impl.h"
#include "common/pa_format.h"
#include <limits>
#include "typecheck/tc_query.h"

namespace pyadamas {

VReg Lowerer::lower_method_str(Attribute& at, Call& c, VReg recv) {
    // `str.format()` 走独立实现（必须在下面的关键字通用拒绝**之前**）。
    if (at.attr == "format") return lower_str_format(at, c);
    if (!c.keywords.empty()) {
        err(c.line, c.col,
            pa_format("str.{}() does not take keyword arguments", at.attr));
        return const_none();
    }
    auto need_str = [&](size_t i) -> VReg {
        VReg v = expr(*c.args[i]);
        TypePtr t = tc_.type_of(c.args[i].get());
        if (!t || (t->kind != TyKind::Str && t->kind != TyKind::Bytes))
            err(c.args[i]->line, c.args[i]->col,
                pa_format("str.{}() expects a string argument", at.attr));
        return v;
    };
    auto need_int = [&](size_t i, int64_t def) -> VReg {
        if (i >= c.args.size()) return const_int(def);
        VReg v = expr(*c.args[i]);
        return coerce(v, tc_.type_of(c.args[i].get()), t_int());
    };
    if (at.attr == "encode") {
        // str.encode()：真正的 str -> bytes 转换（ASCII 零复制，非 ASCII 拷字节）。
        // 编码名参数继续忽略（现状如此）。
        for (auto& a : c.args) expr(*a);
        VReg v = call_runtime(RtFn::StrEncode, t_bytes(), {recv});
        push_temp(v);
        return v;
    }
    if (at.attr == "decode") {
        // str.decode()：CPython 里 str 没有 decode；本实现放行它是为「把文本
        // 当字节承载」的兼容路径——subprocess.run(text=False) 的 stdout 在本实现
        // 里是 str（没有单独的 bytes 通道），按 CPython 写的工具代码会 .decode()。
        // 语义 = bytes.decode：全 ASCII 零复制，否则重算码点数；对真 str 幂等。
        // 编码名/errors 实参照旧只求值（运行期按 UTF-8 处理）。
        for (auto& a : c.args) expr(*a);
        VReg v = call_runtime(RtFn::BytesDecode, t_str(), {recv});
        push_temp(v);
        return v;
    }
    auto arg_count = [&](size_t lo, size_t hi) {
        if (c.args.size() >= lo && c.args.size() <= hi) return true;
        err(c.line, c.col,
            pa_format("str.{}() takes {} argument(s)", at.attr,
                        lo == hi ? std::to_string(lo)
                                 : pa_format("{}..{}", lo, hi)));
        return false;
    };
    auto emit_op = [&](StrOp op, TypePtr ret, VReg a0, VReg a1, VReg a2) -> VReg {
        Inst in;
        in.op = IrOp::CallRt;
        in.imm = static_cast<int64_t>(RtFn::StrMethod);
        in.args = {recv, const_int(static_cast<int64_t>(op)),
                   a0 == kNoReg ? const_int(0) : a0,
                   a1 == kNoReg ? const_int(0) : a1,
                   a2 == kNoReg ? const_int(0) : a2};
        in.ty = ret;
        VReg v = def(ret, std::move(in));
        if (ir_is_heap(ret)) push_temp(v);
        return v;
    };
    TypePtr rty = tc_.type_of(&c);
    // 0.952：partition / rpartition —— 返回 (before, sep, after) 三元组。
    if (at.attr == "partition" || at.attr == "rpartition") {
        if (!arg_count(1, 1)) return const_none();
        VReg sep = need_str(0);
        TypePtr tt = mk_tuple({t_str(), t_str(), t_str()});
        return call_runtime(RtFn::StrPartition, tt,
                            {recv, sep, const_int(at.attr == "rpartition" ? 1 : 0)});
    }
    // 0.952：swapcase —— 类型检查早就放行（call_method_table 里有），降级一直漏了。
    if (at.attr == "swapcase") {
        if (!arg_count(0, 0)) return const_none();
        return emit_op(StrOp::SwapCase, t_str(), kNoReg, kNoReg, kNoReg);
    }
    if (at.attr == "upper" || at.attr == "lower" || at.attr == "capitalize" ||
        at.attr == "title" || at.attr == "casefold") {
        if (!arg_count(0, 0)) return const_none();
        StrOp op = at.attr == "upper" ? StrOp::Upper
                   : at.attr == "lower" || at.attr == "casefold" ? StrOp::Lower
                   : at.attr == "capitalize" ? StrOp::Capitalize
                                               : StrOp::Title;
        return emit_op(op, t_str(), kNoReg, kNoReg, kNoReg);
    }
    if (at.attr == "strip" || at.attr == "lstrip" || at.attr == "rstrip") {
        if (!arg_count(0, 1)) return const_none();
        bool has_chars = c.args.size() == 1;
        StrOp op;
        if (at.attr == "strip") op = has_chars ? StrOp::StripChars : StrOp::Strip;
        else if (at.attr == "lstrip") op = has_chars ? StrOp::LStripChars : StrOp::LStrip;
        else op = has_chars ? StrOp::RStripChars : StrOp::RStrip;
        VReg chars = has_chars ? need_str(0) : kNoReg;
        return emit_op(op, t_str(), chars, kNoReg, kNoReg);
    }
    if (at.attr == "split") {
        if (!arg_count(0, 2)) return const_none();
        TypePtr lt = mk_list(t_str());
        if (c.args.empty())
            return emit_op(StrOp::SplitWs, lt, kNoReg, kNoReg, kNoReg);
        // 0.953：split(None, maxsplit) —— None 表示按空白分割（CPython 语义）。
        if (auto* ncon = dynamic_cast<Constant*>(c.args[0].get());
            ncon && ncon->ck == Constant::CK::None) {
            VReg maxsplit = need_int(1, -1);
            return emit_op(StrOp::SplitWsMax, lt, maxsplit, kNoReg, kNoReg);
        }
        VReg sep = need_str(0);
        VReg maxsplit = need_int(1, -1);
        return emit_op(StrOp::SplitSep, lt, sep, maxsplit, kNoReg);
    }
    if (at.attr == "rsplit") {
        // 0.953：rsplit() 无参时结果与 split() 相同（都按空白、maxsplit 无限）；
        // 带参时走 RSplit（从右往左至多 maxsplit 次分割）。
        if (!arg_count(0, 2)) return const_none();
        TypePtr lt = mk_list(t_str());
        if (c.args.empty())
            return emit_op(StrOp::SplitWs, lt, kNoReg, kNoReg, kNoReg);
        // 0.953：rsplit(None, maxsplit) —— None 表示按空白从右往左分割。
        if (auto* ncon = dynamic_cast<Constant*>(c.args[0].get());
            ncon && ncon->ck == Constant::CK::None) {
            VReg maxsplit = need_int(1, -1);
            return emit_op(StrOp::RSplitWsMax, lt, maxsplit, kNoReg, kNoReg);
        }
        VReg sep = need_str(0);
        VReg maxsplit = need_int(1, -1);
        return emit_op(StrOp::RSplit, lt, sep, maxsplit, kNoReg);
    }
    if (at.attr == "splitlines") {
        if (!arg_count(0, 0)) return const_none();
        return emit_op(StrOp::SplitLines, mk_list(t_str()), kNoReg, kNoReg, kNoReg);
    }
    if (at.attr == "join") {
        if (!arg_count(1, 1)) return const_none();
        TypePtr lt = tc_.type_of(c.args[0].get());
        VReg parts;
        if (lt && lt->kind == TyKind::Generator) {
            // 生成器没有下标：先物化成列表再拼。
            TypePtr se = t_unknown();
            parts = seq_as_list(c.args[0].get(), se);
        } else if (!lt || (lt->kind != TyKind::List && lt->kind != TyKind::Tuple)) {
            err(c.args[0]->line, c.args[0]->col,
                "str.join() expects a list of strings");
            return const_none();
        } else {
            parts = expr(*c.args[0]);
        }
        return emit_op(StrOp::Join, t_str(), parts, kNoReg, kNoReg);
    }
    if (at.attr == "replace") {
        if (!arg_count(2, 3)) return const_none();
        VReg old = need_str(0);
        VReg nw = need_str(1);
        VReg cnt = need_int(2, -1);
        return emit_op(StrOp::Replace, t_str(), old, nw, cnt);
    }
    if (at.attr == "find" || at.attr == "rfind" || at.attr == "index" ||
        at.attr == "rindex") {
        if (!arg_count(1, 3)) return const_none();
        VReg sub = need_str(0);
        VReg start = need_int(1, 0);
        VReg end = need_int(2, std::numeric_limits<int64_t>::max());
        StrOp op = at.attr == "find" ? StrOp::Find
                   : at.attr == "rfind" ? StrOp::RFind
                   : at.attr == "rindex" ? StrOp::RIndex : StrOp::Find;
        VReg pos = emit_op(op, t_int(), sub, start, end);
        if (at.attr == "index") {
            int ok_b = new_block("str.index.ok");
            int bad_b = new_block("str.index.bad");
            Inst c0;
            c0.op = IrOp::Cmp;
            c0.cop = CmpKind::Ge;
            c0.a = pos;
            c0.b = const_int(0);
            VReg ok = def(t_bool(), std::move(c0));
            Inst br;
            br.op = IrOp::Branch;
            br.a = ok;
            br.target = ok_b;
            br.target2 = bad_b;
            emit(std::move(br));
            switch_to(bad_b);
            call_void(raise_rt(RtFn::Raise),
                      {const_str("ValueError"), const_str("substring not found")});
            Inst j;
            j.op = IrOp::Jump;
            j.target = ok_b;
            emit(std::move(j));
            switch_to(ok_b);
        }
        return pos;
    }
    if (at.attr == "startswith" || at.attr == "endswith") {
        if (!arg_count(1, 1)) return const_none();
        // R19：CPython 允许前缀是元组：s.startswith(("http://", "https://"))。
        // 元组元素必须是字符串（unknown 元素在运行期按 PyAdamasStr* 解引用会
        // 崩，无法静态证明就显式拒绝）；空元组恒为 False（运行期）.
        TypePtr at0 = tc_.type_of(c.args[0].get());
        if (at0 && at0->kind == TyKind::Tuple) {
            bool ok = true;
            for (auto& e : at0->sub) {
                if (!e || e->kind == TyKind::Unknown) {
                    err(c.args[0]->line, c.args[0]->col,
                        pa_format("str.{}() tuple elements must be str (element type is "
                                    "'unknown'; annotate the tuple first)",
                                    at.attr));
                    ok = false;
                    break;
                }
                if (e->kind != TyKind::Str && e->kind != TyKind::Bytes) {
                    err(c.args[0]->line, c.args[0]->col,
                        pa_format("str.{}() tuple elements must be str, got '{}'",
                                    at.attr, type_name(e)));
                    ok = false;
                    break;
                }
            }
            if (!ok) return const_none();
            VReg tup = expr(*c.args[0]);
            return emit_op(at.attr == "startswith" ? StrOp::StartsWithTuple
                                                   : StrOp::EndsWithTuple,
                           t_bool(), tup, kNoReg, kNoReg);
        }
        VReg prefix = need_str(0);
        return emit_op(at.attr == "startswith" ? StrOp::StartsWith : StrOp::EndsWith,
                       t_bool(), prefix, kNoReg, kNoReg);
    }
    if (at.attr == "count") {
        // R23：CPython 的 str.count(sub[, start[, end]])，与 find 同一套
        // 码点下标夹取语义（运行期 case 16 复用 sm 的夹取）。
        if (!arg_count(1, 3)) return const_none();
        VReg sub = need_str(0);
        VReg start = need_int(1, 0);
        VReg end = need_int(2, std::numeric_limits<int64_t>::max());
        return emit_op(StrOp::Count, t_int(), sub, start, end);
    }
    if (at.attr == "expandtabs") {
        // 0.952：tabsize 默认 8；tabsize <= 0 时删除制表符（CPython 口径）。
        if (!arg_count(0, 1)) return const_none();
        VReg tabsz = need_int(0, 8);
        return emit_op(StrOp::ExpandTabs, t_str(), tabsz, kNoReg, kNoReg);
    }
    if (at.attr == "translate") {
        if (!arg_count(1, 1)) return const_none();
        TypePtr tt = tc_.type_of(c.args[0].get());
        if (tt && tt->kind != TyKind::Dict && tt->kind != TyKind::Unknown) {
            err(c.args[0]->line, c.args[0]->col,
                "str.translate() expects a dict table");
            return const_none();
        }
        VReg tbl = expr(*c.args[0]);
        return emit_op(StrOp::Translate, t_str(), tbl, kNoReg, kNoReg);
    }
    if (at.attr == "zfill") {
        if (!arg_count(1, 1)) return const_none();
        VReg width = need_int(0, 0);
        return emit_op(StrOp::ZFill, t_str(), width, kNoReg, kNoReg);
    }
    if (at.attr == "ljust" || at.attr == "rjust" || at.attr == "center") {
        if (!arg_count(1, 2)) return const_none();
        VReg width = need_int(0, 0);
        VReg fill = c.args.size() == 2 ? need_str(1) : kNoReg;
        StrOp op = at.attr == "ljust" ? StrOp::LJust
                   : at.attr == "rjust" ? StrOp::RJust : StrOp::Center;
        return emit_op(op, t_str(), width, fill, kNoReg);
    }
    if (at.attr == "removeprefix" || at.attr == "removesuffix") {
        if (!arg_count(1, 1)) return const_none();
        VReg affix = need_str(0);
        return emit_op(at.attr == "removeprefix" ? StrOp::RemovePrefix
                                                  : StrOp::RemoveSuffix,
                       t_str(), affix, kNoReg, kNoReg);
    }
    if (at.attr == "isascii") {
        if (!arg_count(0, 0)) return const_none();
        return emit_op(StrOp::IsAscii, t_bool(), kNoReg, kNoReg, kNoReg);
    }
    if (at.attr == "isdigit" || at.attr == "isalpha" || at.attr == "isspace" ||
        at.attr == "isupper" || at.attr == "islower" || at.attr == "isalnum") {
        if (!arg_count(0, 0)) return const_none();
        StrOp op = at.attr == "isdigit" ? StrOp::IsDigit
                   : at.attr == "isalpha" ? StrOp::IsAlpha
                   : at.attr == "isspace" ? StrOp::IsSpace
                   : at.attr == "isupper" ? StrOp::IsUpper
                   : at.attr == "islower" ? StrOp::IsLower : StrOp::IsAlphaNum;
        return emit_op(op, t_bool(), kNoReg, kNoReg, kNoReg);
    }
    err(c.line, c.col,
        pa_format("str method '{}' is not supported by the code generator yet", at.attr), "E3001");
    return const_none();
}

VReg Lowerer::lower_method_bytes(Attribute& at, Call& c, VReg recv) {
    // 0.952：bytes.hex() —— 类型检查早就放行，降级一直漏了。
    if (at.attr == "hex") {
        if (!c.args.empty())
            err(c.line, c.col, "bytes.hex() takes no arguments");
        VReg v = call_runtime(RtFn::BytesHex, t_str(), {recv});
        push_temp(v);
        return v;
    }
    if (at.attr == "decode") {
        // bytes.decode()：真正的 bytes -> str 转换（ASCII 零复制，非 ASCII 数码点）。
        for (auto& a : c.args) expr(*a);
        VReg v = call_runtime(RtFn::BytesDecode, t_str(), {recv});
        push_temp(v);
        return v;
    }
    // 其余方法在字节层面和 str 完全一致，借道 StrMethod；区别只在结果标成 bytes。
    // 注意：操作码要按方法名选，不能写死——写死成 0（= Upper）会让所有方法都变 upper。
    auto need_bytes = [&](size_t i) -> VReg {
        VReg v = expr(*c.args[i]);
        TypePtr t = tc_.type_of(c.args[i].get());
        if (!t || (t->kind != TyKind::Str && t->kind != TyKind::Bytes))
            err(c.args[i]->line, c.args[i]->col,
                pa_format("bytes.{}() expects a string argument", at.attr));
        return v;
    };
    auto need_int = [&](size_t i, int64_t dv) -> VReg {
        if (i >= c.args.size()) return const_int(dv);
        return coerce(expr(*c.args[i]), tc_.type_of(c.args[i].get()), t_int());
    };
    auto arg_count = [&](size_t lo, size_t hi) {
        if (c.args.size() >= lo && c.args.size() <= hi) return true;
        err(c.line, c.col,
            pa_format("bytes.{}() takes {} argument(s)", at.attr,
                        lo == hi ? std::to_string(lo)
                                 : pa_format("{}..{}", lo, hi)));
        return false;
    };
    auto emit = [&](StrOp op, TypePtr ret, VReg a0, VReg a1, VReg a2) -> VReg {
        Inst in;
        in.op = IrOp::CallRt;
        in.imm = static_cast<int64_t>(RtFn::BytesMethod);
        in.args = {recv, const_int(static_cast<int64_t>(op)),
                   a0 == kNoReg ? const_int(0) : a0,
                   a1 == kNoReg ? const_int(0) : a1,
                   a2 == kNoReg ? const_int(0) : a2};
        in.ty = ret;
        VReg v = def(ret, std::move(in));
        if (ir_is_heap(ret)) push_temp(v);
        return v;
    };
    if (at.attr == "upper" || at.attr == "lower" || at.attr == "capitalize" ||
        at.attr == "title" || at.attr == "swapcase") {
        if (!arg_count(0, 0)) return const_none();
        StrOp op = at.attr == "upper"      ? StrOp::Upper
                   : at.attr == "lower"    ? StrOp::Lower
                   : at.attr == "title"    ? StrOp::Title
                   : at.attr == "swapcase" ? StrOp::SwapCase
                                            : StrOp::Capitalize;
        return emit(op, t_bytes(), kNoReg, kNoReg, kNoReg);
    }
    if (at.attr == "strip" || at.attr == "lstrip" || at.attr == "rstrip") {
        if (!arg_count(0, 1)) return const_none();
        bool has_chars = c.args.size() == 1;
        StrOp op;
        if (at.attr == "strip") op = has_chars ? StrOp::StripChars : StrOp::Strip;
        else if (at.attr == "lstrip") op = has_chars ? StrOp::LStripChars : StrOp::LStrip;
        else op = has_chars ? StrOp::RStripChars : StrOp::RStrip;
        return emit(op, t_bytes(), has_chars ? need_bytes(0) : kNoReg, kNoReg, kNoReg);
    }
    if (at.attr == "replace") {
        if (!arg_count(2, 3)) return const_none();
        VReg old_s = need_bytes(0);
        VReg nw = need_bytes(1);
        VReg cnt = need_int(2, -1);
        return emit(StrOp::Replace, t_bytes(), old_s, nw, cnt);
    }
    if (at.attr == "split") {
        if (!arg_count(0, 2)) return const_none();
        TypePtr lt = mk_list(t_bytes());
        if (c.args.empty())
            return emit(StrOp::SplitWs, lt, kNoReg, kNoReg, kNoReg);
        VReg sep = need_bytes(0);
        VReg maxsplit = need_int(1, -1);
        return emit(StrOp::SplitSep, lt, sep, maxsplit, kNoReg);
    }
    if (at.attr == "find" || at.attr == "rfind" || at.attr == "rindex") {
        if (!arg_count(1, 3)) return const_none();
        VReg sub = need_bytes(0);
        VReg start = need_int(1, 0);
        VReg end = need_int(2, std::numeric_limits<int64_t>::max());
        StrOp op = at.attr == "find" ? StrOp::Find
                   : at.attr == "rfind" ? StrOp::RFind : StrOp::RIndex;
        return emit(op, t_int(), sub, start, end);
    }
    if (at.attr == "isascii") {
        if (!arg_count(0, 0)) return const_none();
        return emit(StrOp::IsAscii, t_bool(), kNoReg, kNoReg, kNoReg);
    }
    if (at.attr == "count") {
        if (!arg_count(1, 1)) return const_none();
        VReg sub = need_bytes(0);
        return emit(StrOp::Count, t_int(), sub, kNoReg, kNoReg);
    }
    if (at.attr == "startswith" || at.attr == "endswith") {
        if (!arg_count(1, 1)) return const_none();
        // R19：同 str 分支，bytes 也接受 bytes 元组。
        TypePtr at0 = tc_.type_of(c.args[0].get());
        if (at0 && at0->kind == TyKind::Tuple) {
            bool ok = true;
            for (auto& e : at0->sub) {
                if (!e || e->kind == TyKind::Unknown) {
                    err(c.args[0]->line, c.args[0]->col,
                        pa_format("bytes.{}() tuple elements must be bytes (element type is "
                                    "'unknown'; annotate the tuple first)",
                                    at.attr));
                    ok = false;
                    break;
                }
                if (e->kind != TyKind::Str && e->kind != TyKind::Bytes) {
                    err(c.args[0]->line, c.args[0]->col,
                        pa_format("bytes.{}() tuple elements must be bytes, got '{}'",
                                    at.attr, type_name(e)));
                    ok = false;
                    break;
                }
            }
            if (!ok) return const_none();
            VReg tup = expr(*c.args[0]);
            return emit(at.attr == "startswith" ? StrOp::StartsWithTuple
                                                : StrOp::EndsWithTuple,
                        t_bool(), tup, kNoReg, kNoReg);
        }
        VReg prefix = need_bytes(0);
        return emit(at.attr == "startswith" ? StrOp::StartsWith : StrOp::EndsWith,
                    t_bool(), prefix, kNoReg, kNoReg);
    }
    if (at.attr == "join") {
        if (!arg_count(1, 1)) return const_none();
        TypePtr lt = tc_.type_of(c.args[0].get());
        VReg parts;
        if (lt && lt->kind == TyKind::Generator) {
            // 生成器没有下标：先物化成列表再拼
            TypePtr se = t_unknown();
            parts = seq_as_list(c.args[0].get(), se);
        } else if (!lt || (lt->kind != TyKind::List && lt->kind != TyKind::Tuple)) {
            err(c.args[0]->line, c.args[0]->col,
                "bytes.join() expects a list of bytes");
            return const_none();
        } else {
            parts = expr(*c.args[0]);
        }
        return emit(StrOp::Join, t_bytes(), parts, kNoReg, kNoReg);
    }
    err(c.line, c.col, pa_format("bytes method '{}' is not supported", at.attr), "E3001");
    return const_none();
}

// 0.952：**str.format()** —— 编译期字面量格式串 + 位置字段。
//
// 现状曾是直接报 `str method 'format' is not supported by the code generator yet`，
// 而 `'{} {}'.format(a, b)` 是真实 Python 代码里最常见的写法之一。
//
// 做法：格式串必须是**编译期字面量**，在编译期拆成「字面量片段 + 位置字段」，
// 实参按源码顺序各求值一次，每个字段按静态类型转成 str（复用 f-string 的
// `convert_to(..., str)` 路径），最后用 `StrConcat` 拼起来。零运行期新代码。
//
// 本版支持：`{}` 自动编号、`{0}` 显式下标、`{{`/`}}` 转义。
// **不支持**（报清晰错误并引导用 f-string，后者的支持面实测与 CPython 逐字节一致）：
//   - 格式说明符 `{:>5}` / `{:.2f}`
//   - 转换 `{!r}` / `{!s}` / `{!a}`
//   - 关键字字段 `{name}`、属性/下标字段 `{0.x}` / `{0[0]}`
//   - 非字面量格式串
VReg Lowerer::lower_str_format(Attribute& at, Call& c) {
    auto* lit = dynamic_cast<Constant*>(at.value.get());
    if (!lit || lit->ck != Constant::CK::Str) {
        err(c.line, c.col,
            "str.format() requires a compile-time literal format string; "
            "use an f-string (f'...') instead");
        return const_none();
    }

    struct Piece {
        bool field = false;
        std::string text;
        int idx = -1;
        int kw = -1;     // 0.952: keyword field index into c.keywords (-1 = positional)
        char conv = 0;   // 0 / 's' / 'r'
        std::string spec;   // 冒号后的格式说明符（原样交给运行期的 fmt_parse）
    };
    std::vector<Piece> pieces;
    std::string buf;
    int auto_idx = 0;
    bool used_auto = false, used_manual = false;
    auto flush_lit = [&] {
        if (buf.empty()) return;
        Piece q;
        q.text = buf;
        pieces.push_back(std::move(q));
        buf.clear();
    };
    const std::string& p = lit->s;
    for (size_t i = 0; i < p.size(); ++i) {
        char ch = p[i];
        if (ch == '{') {
            if (i + 1 < p.size() && p[i + 1] == '{') {
                buf.push_back('{');
                ++i;
                continue;
            }
            flush_lit();
            size_t j = i + 1;
            std::string num;
            while (j < p.size() && p[j] >= '0' && p[j] <= '9') num.push_back(p[j++]);
            // 0.952: keyword field `{name}` (identifier starting with a letter/underscore).
            std::string ident;
            if (num.empty() && j < p.size() &&
                ((p[j] >= 'a' && p[j] <= 'z') || (p[j] >= 'A' && p[j] <= 'Z') ||
                 p[j] == '_')) {
                while (j < p.size() &&
                       ((p[j] >= 'a' && p[j] <= 'z') || (p[j] >= 'A' && p[j] <= 'Z') ||
                        (p[j] >= '0' && p[j] <= '9') || p[j] == '_'))
                    ident.push_back(p[j++]);
            }
            // 格式说明符：`{:` 之后到匹配的 `}` 之间的原文，交给运行期的
            // `fmt_parse`（与 f-string 完全同一条路径）。
            //
            // 暂不支持**嵌套**说明符（`{:{w}}`）和说明符里的 `{{`/`}}` —— 那需要
            // 二次求值，等有需求再说；遇到给清晰错误。
            // 转换（`{x!r}`）：CPython 的字段文法顺序是 `{name!conv:spec}`，
            // 所以**先**解析 `!`，再解析 `:`。
            char conv = 0;
            if (j < p.size() && p[j] == '!') {
                if (j + 1 >= p.size()) {
                    err(c.line, c.col, "end of format string after conversion flag");
                    return const_none();
                }
                char cf = p[j + 1];
                if (cf != 's' && cf != 'r' && cf != 'a') {
                    err(c.line, c.col,
                        pa_format("Unknown conversion specifier {}", cf));
                    return const_none();
                }
                if (cf == 'a') {
                    err(c.line, c.col,
                        "str.format() ascii conversion ('{!a}') is not supported yet; "
                        "use an f-string (f'{x!a}') instead", "E3001");
                    return const_none();
                }
                conv = cf;
                j += 2;
            }
            std::string spec;
            if (j < p.size() && p[j] == ':') {
                ++j;
                bool closed = false;
                while (j < p.size()) {
                    if (p[j] == '{') {
                        err(c.line, c.col,
                            "str.format() nested format specifiers (e.g. '{:{w}}') are not "
                            "supported yet; use an f-string instead", "E3001");
                        return const_none();
                    }
                    if (p[j] == '}') {
                        closed = true;
                        break;
                    }
                    spec.push_back(p[j]);
                    ++j;
                }
                if (!closed) {
                    err(c.line, c.col, "unmatched '{' in format string");
                    return const_none();
                }
            }
            if (j < p.size() && (p[j] == '.' || p[j] == '[')) {
                err(c.line, c.col,
                    "str.format() attribute/index fields are not supported yet; "
                    "use an f-string instead", "E3001");
                return const_none();
            }
            if (j >= p.size() || p[j] != '}') {
                err(c.line, c.col, "invalid field name in str.format() string");
                return const_none();
            }
            Piece q;
            q.field = true;
            q.spec = spec;
            q.conv = conv;
            if (!ident.empty()) {
                int ki = -1;
                for (size_t k = 0; k < c.keywords.size(); ++k)
                    if (c.keywords[k].arg == ident) { ki = static_cast<int>(k); break; }
                if (ki < 0) {
                    err(c.line, c.col,
                        pa_format("KeyError: '{}' not found in format arguments", ident));
                    return const_none();
                }
                q.kw = ki;
                pieces.push_back(std::move(q));
                i = j;
                continue;
            }
            if (num.empty()) {
                if (used_manual) {
                    err(c.line, c.col,
                        "cannot switch from manual field specification to automatic "
                        "field numbering");
                    return const_none();
                }
                used_auto = true;
                q.idx = auto_idx++;
            } else {
                if (used_auto) {
                    err(c.line, c.col,
                        "cannot switch from automatic field numbering to manual "
                        "field specification");
                    return const_none();
                }
                used_manual = true;
                q.idx = std::stoi(num);
            }
            pieces.push_back(std::move(q));
            i = j;
        } else if (ch == '}') {
            if (i + 1 < p.size() && p[i + 1] == '}') {
                buf.push_back('}');
                ++i;
                continue;
            }
            err(c.line, c.col, "single '}' encountered in format string");
            return const_none();
        } else {
            buf.push_back(ch);
        }
    }
    // 注意：`buf` 在收尾时非空是**正常**的（格式串以字面量结尾，如 'a{}b'）。
    // 未闭合的 '{' 在解析循环里已经直接报错了，这里只需把尾段冲出去。
    flush_lit();
    // 实参按**源码顺序**各求值一次（`'{0} {0}'.format(f())` 只调 f 一次）。
    std::vector<VReg> argv;
    std::vector<TypePtr> argt;
    argv.reserve(c.args.size());
    argt.reserve(c.args.size());
    for (auto& a : c.args) {
        argt.push_back(tc_.type_of(a.get()));
        argv.push_back(expr(*a));
    }
    // 0.952: keyword field values are evaluated once, in source order.
    std::vector<VReg> kwv;
    std::vector<TypePtr> kwt;
    kwv.reserve(c.keywords.size());
    kwt.reserve(c.keywords.size());
    for (auto& kw : c.keywords) {
        kwt.push_back(tc_.type_of(kw.value.get()));
        kwv.push_back(expr(*kw.value));
    }
    // **必须从空串开始、每段都走 StrConcat**：这样结果永远是**新分配**的堆
    // 字符串（方法返回值按「新引用」约定交给调用方）。第一版偷懒让单个字段直接
    // 当结果返回，于是 `'{}'.format('s')` 把**借用的**字符串字面量交出去，调用方
    // 释放它 → `refcount decrement on a freed object`。
    VReg acc = const_str("");
    for (auto& pc : pieces) {
        VReg s;
        bool own = false;
        if (!pc.field) {
            s = const_str(pc.text);
        } else {
            TypePtr t;
            VReg v;
            if (pc.kw >= 0) {
                t = kwt[static_cast<size_t>(pc.kw)];
                v = kwv[static_cast<size_t>(pc.kw)];
            } else {
                if (pc.idx < 0 || static_cast<size_t>(pc.idx) >= argv.size()) {
                    err(c.line, c.col,
                        pa_format("Replacement index {} out of range for positional args tuple",
                                  pc.idx));
                    return const_none();
                }
                t = argt[static_cast<size_t>(pc.idx)];
                v = argv[static_cast<size_t>(pc.idx)];
            }
            // 按静态类型走 f-string 同款的 `Fmt*`（空 spec）—— 它们**总是返回
            // 新分配的字符串**，所有权干净。第一版用 `convert_to(v, t, str)`，
            // 浮点那条路返回的不是新建堆引用，`push_temp` 后释放到野值上，实测
            // `'{}'.format(1.5)` 触发 `refcount decrement on a freed object`。
            auto fmt1 = [&](RtFn fn) {
                s = call_runtime(fn, t_str(), {v, const_str(pc.spec)});
                own = true;
            };
            // 数值类型的 `repr` 与 `str` 输出完全相同（`repr(42)` == "42"、
            // `repr(1.5)` == "1.5"、`repr(True)` == "True"），所以把 conv 清掉、
            // 落回常规 Fmt* 路径即可。
            bool numeric = t && (t->kind == TyKind::Int || t->kind == TyKind::I8 ||
                                 t->kind == TyKind::I16 || t->kind == TyKind::I32 ||
                                 t->kind == TyKind::U8 || t->kind == TyKind::U16 ||
                                 t->kind == TyKind::U32 || t->kind == TyKind::U64 ||
                                 t->kind == TyKind::Big || t->kind == TyKind::Float ||
                                 t->kind == TyKind::Bool || t->kind == TyKind::Complex);
            if (pc.conv && numeric) pc.conv = 0;
            if (pc.conv) {
                // `!s` / `!r`：先把值转成字符串，再按 spec 格式化**那个字符串**
                // （与 f-string 的 `{x!r:>8}` 同口径）。
                VReg rv;
                if (pc.conv == 'r') {
                    // **`!r` 只支持 str**：`pa_repr_any` 返回的是裸 `char*`
                    // （不是 PyAdamasStr*），当字符串用会打印指针地址 —— 这正是
                    // f-string 的 `{x!r}` 对 list/tuple 的既有缺陷（实测打印
                    // `101480071864672`）。宁可不支持也不静默错值。
                    if (t && t->kind == TyKind::Class) {
                        // 类实例：先试用户 `__repr__`，没有就用默认形态
                        // （枚举成员是 `<ClassName.member: value>`）。
                        rv = dunder_str(v, t, true);
                        if (rv == kNoReg) {
                            rv = class_default_repr(t, v);   // 内部已 push_temp
                        } else {
                            push_temp(rv);
                        }
                    } else if (!t || t->kind != TyKind::Str) {
                        err(c.line, c.col,
                            "str.format() repr conversion ('{!r}') is only supported for "
                            "str, numeric and class values yet; use an f-string for other types");
                        return const_none();
                    } else {
                        rv = call_runtime(RtFn::ReprStr, t_str(), {v});
                        push_temp(rv);
                    }
                } else {
                    rv = (t && t->kind == TyKind::Str) ? v : convert_to(v, t, t_str());
                    if (rv != v) push_temp(rv);
                }
                s = call_runtime(RtFn::FmtStr, t_str(), {rv, const_str(pc.spec)});
                own = true;
            } else if (!t || is_unknown(t)) {
                VReg cs = convert_to(v, t, t_str());
                push_temp(cs);
                s = call_runtime(RtFn::FmtStr, t_str(), {cs, const_str(pc.spec)});
                own = true;
            } else {
                switch (t->kind) {
                    case TyKind::Bool: fmt1(RtFn::FmtBool); break;
                    case TyKind::Int:
                    case TyKind::I8:
                    case TyKind::I16:
                    case TyKind::I32:
                    case TyKind::U8:
                    case TyKind::U16:
                    case TyKind::U32: fmt1(RtFn::FmtI64); break;
                    case TyKind::U64: fmt1(RtFn::FmtU64); break;
                    case TyKind::Big: fmt1(RtFn::BigFmt); break;
                    case TyKind::Float: fmt1(RtFn::FmtF64); break;
                    case TyKind::Str: fmt1(RtFn::FmtStr); break;
                    case TyKind::Complex: fmt1(RtFn::FmtComplex); break;
                    default: {
                        // None / 容器 / 类实例 等：走 `str()`（`pa_str_any` 对 0 给
                        // "None"，对 list/dict 给 repr）。
                        VReg cs = convert_to(v, t, t_str());
                        // **类实例的结果已经由 `class_default_str` 登记过临时栈**
                        // （枚举的 str 要运行期拼接），再 push 一次会双重释放 ——
                        // 实测 `'{}'.format(Color.RED)` 报
                        // `refcount decrement on a freed object`。
                        if (!t || t->kind != TyKind::Class) push_temp(cs);
                        s = call_runtime(RtFn::FmtStr, t_str(), {cs, const_str(pc.spec)});
                        own = true;
                        break;
                    }
                }
            }
        }
        if (own) push_temp(s);
        VReg n = call_runtime(RtFn::StrConcat, t_str(), {acc, s});
        push_temp(n);
        acc = n;
    }
    return acc;
}
}  // namespace pyadamas
