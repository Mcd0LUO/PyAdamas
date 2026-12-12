// lower/import_stdlib.cpp —— operator 与 collections 的降级
#include "lower/impl.h"
#include "common/pa_format.h"
#include <cstdint>
#include <unordered_map>
#include "typecheck/tc_query.h"

namespace pyadamas {

// import_stdlib_coll.cpp —— collections 内建降级（0.822 从 import_stdlib.cpp 拆出）

VReg Lowerer::lower_collections(const std::string& member, Call& c) {
    // deque 收 maxlen= 关键字，其它几个不收。
    if (!c.keywords.empty() && member != "deque") {
        err(c.line, c.col,
            pa_format("collections.{}() does not take keyword arguments", member));
    }
    if (member == "defaultdict") {
        if (c.args.size() > 2) {
            err(c.line, c.col,
                pa_format("collections.defaultdict() expects at most 2 arguments, got {}",
                            c.args.size()));
            return const_none();
        }
        int64_t factory = 0;
        if (!c.args.empty()) {
            auto* n = dynamic_cast<Name*>(c.args[0].get());
            auto* none = dynamic_cast<Constant*>(c.args[0].get());
            if (n && is_builtin(n->id)) {
                if (n->id == "int") factory = 1;
                else if (n->id == "float") factory = 2;
                else if (n->id == "bool") factory = 3;
                else if (n->id == "str") factory = 4;
                else if (n->id == "list") factory = 5;
                else if (n->id == "dict") factory = 6;
                else if (n->id == "set") factory = 7;
                else if (n->id == "tuple") factory = 8;
                else {
                    expr(*c.args[0]);
                    err(c.args[0]->line, c.args[0]->col,
                        pa_format("collections.defaultdict() factory '{}' is not supported",
                                    n->id), "E3001");
                }
            } else if (none && none->ck == Constant::CK::None) {
                expr(*c.args[0]);
            } else {
                expr(*c.args[0]);
                err(c.args[0]->line, c.args[0]->col,
                    "collections.defaultdict() currently supports built-in factories only");
            }
        }
        TypePtr rt = tc_.type_of(&c);
        if (!rt || rt->kind != TyKind::Dict) rt = mk_dict(t_unknown(), t_unknown());
        DictExpr empty;
        empty.line = c.line;
        empty.col = c.col;
        VReg dict = lower_dict(empty, rt);
        if (factory) call_void(RtFn::DictSetDefaultFactory, {dict, const_int(factory)});
        if (c.args.size() == 2) {
            VReg init = expr(*c.args[1]);
            call_void(RtFn::DictUpdate, {dict, init});
        }
        return dict;
    }
    if (member == "Counter") {
        if (c.args.size() != 1) {
            err(c.line, c.col,
                pa_format("collections.Counter() expects 1 argument, got {}",
                            c.args.size()));
            return const_none();
        }
        TypePtr at = tc_.type_of(c.args[0].get());
        TypePtr et = (at && at->kind == TyKind::List && !at->sub.empty()) ? at->sub[0]
                                                                          : t_unknown();
        VReg items = expr(*c.args[0]);
        // 0.952：`Counter('abc')` —— str 按字符计数（CPython 口径）。
        // 运行期只吃 list，所以这里先把 str 转成字符 list。
        if (at && at->kind == TyKind::Str) {
            items = call_runtime(RtFn::StrToList, mk_list(t_str()), {items});
            push_temp(items);
            et = t_str();
        }
        TypePtr rt = tc_.type_of(&c);
        VReg v = call_runtime(RtFn::CollCounter, rt,
                              {items, const_int(hash_key_kind(et)), const_int(own_kind(et))});
        push_temp(v);
        return v;
    }
    if (member == "OrderedDict") {
        // 0.952：OrderedDict(iterable) 复用 dict(x) 的既有构造路径
        // （dict 拷贝 / 二元组可迭代），没有第二套实现。
        if (c.args.size() > 1) {
            err(c.line, c.col,
                pa_format("collections.OrderedDict() expects at most 1 argument, got {}",
                            c.args.size()));
            return const_none();
        }
        if (!c.args.empty()) return lower_builtin_call("dict", c);
        // pyadamas 的 dict 本来就按插入序保存，空 OrderedDict 直接当空 dict 用。
        DictExpr empty;
        empty.line = c.line;
        empty.col = c.col;
        return lower_dict(empty, mk_dict(t_str(), t_unknown()));
    }
    if (member == "deque") {
        TypePtr rt = tc_.type_of(&c);
        if (!rt || rt->kind != TyKind::Deque) rt = new_ty(TyKind::Deque);
        /* 省略 maxlen 时传内部哨兵 INT64_MIN（无界，见 runtime/rt_deque.c 的
           PYADAMAS_DQ_UNLIMITED）。不能再用 0 表示缺省：显式 maxlen=0 是零容量，
           必须与省略区分；显式负数仍由运行期抛 ValueError。 */
        VReg maxlen = const_int(INT64_MIN);
        for (auto& kw : c.keywords) {
            if (kw.arg == "maxlen") {
                maxlen = coerce(expr(*kw.value), tc_.type_of(kw.value.get()), t_int());
            } else {
                err(kw.value->line, kw.value->col,
                    pa_format("collections.deque() got an unexpected keyword argument '{}'",
                                kw.arg));
            }
        }
        if (c.args.size() > 2) {
            err(c.line, c.col,
                "collections.deque() takes at most 2 positional arguments");
            return const_none();
        }
        if (c.args.size() == 2) {
            maxlen = coerce(expr(*c.args[1]), tc_.type_of(c.args[1].get()), t_int());
        }
        if (!c.args.empty()) {
            TypePtr at = tc_.type_of(c.args[0].get());
            VReg items;
            if (at && at->kind == TyKind::Str) {
                items = call_runtime(RtFn::StrToList, mk_list(t_str()), {expr(*c.args[0])});
                push_temp(items);
            } else {
                items = expr(*c.args[0]);
            }
            VReg v = call_runtime(RtFn::DequeFromList, rt, {items, maxlen});
            push_temp(v);
            return v;
        }
        VReg v = call_runtime(RtFn::DequeNew, rt, {maxlen});
        push_temp(v);
        return v;
    }
    err(c.line, c.col, pa_format("collections.{} is not supported", member), "E3001");
    return const_none();
}

}  // namespace pyadamas
