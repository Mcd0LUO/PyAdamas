// lower/call.cpp —— 调用降级：参数绑定、内置/方法/asyncio
#include "lower/impl.h"

#include <limits>
#include "common/pa_format.h"
#include <optional>
#include <unordered_set>
#include "typecheck/typecheck.h"

namespace pyadamas {

// call_list_adapt.cpp —— 实参/返回值到 list 的适配与结构体内建构造（0.793 从 call.cpp 拆出）

VReg Lowerer::seq_as_list(Expr* e, TypePtr& elem_out) {
    VReg x = expr(*e);
    return value_as_list(x, tc_.type_of(e), elem_out);
}

VReg Lowerer::value_as_list(VReg x, TypePtr xt, TypePtr& elem_out) {
    elem_out = t_unknown();
    if (!xt) return x;
    switch (xt->kind) {
        case TyKind::Str: {
            elem_out = t_str();
            VReg l = call_runtime(RtFn::StrToList, mk_list(t_str()), {x});
            push_temp(l);
            return l;
        }
        case TyKind::Bytes: {
            elem_out = t_int();
            VReg l = call_runtime(RtFn::BytesToList, mk_list(t_int()), {x});
            push_temp(l);
            return l;
        }
        case TyKind::Dict:
        case TyKind::Set: {
            elem_out = xt->sub.empty() ? t_unknown() : xt->sub[0];
            VReg l = call_runtime(RtFn::DictKeys, mk_list(elem_out), {x});
            push_temp(l);
            return l;
        }
        case TyKind::Range: {
            // 需要真列表时（list(range(n)) / sorted(range(n))）才物化
            elem_out = xt->sub.empty() ? t_unknown() : xt->sub[0];
            VReg l = call_runtime(RtFn::RangeToList, mk_list(elem_out), {x});
            push_temp(l);
            return l;
        }
        case TyKind::List:
        case TyKind::Tuple:
            elem_out = xt->sub.empty() ? t_unknown() : xt->sub[0];
            return x;
        case TyKind::File: {
            elem_out = t_str();
            VReg l = call_runtime(RtFn::FileReadLines, mk_list(t_str()), {x, const_int(-1)});
            push_temp(l);
            return l;
        }
        case TyKind::Generator: {
            elem_out = xt->sub.empty() ? t_unknown() : xt->sub[0];
            return gen_to_list(x, xt);
        }
        case TyKind::Unknown: {
            // list(unknown) / sum(unknown) 等：运行期按种类物化。
            VReg l = call_runtime(RtFn::AnyIterList, mk_list(t_unknown()), {x});
            push_temp(l);
            return l;
        }
        default:
            return x;
    }
}

}  // namespace pyadamas
