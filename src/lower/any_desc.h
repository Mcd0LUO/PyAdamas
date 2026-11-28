#pragma once
// 动态算术/比较的实参静态域描述符（与 runtime/rt_any.c 的 any_decode_typed 对应）。
// 0.734：expr_ops.cpp 拆 compare_ops.cpp 时提成共享小头（expr_ops 的 lower_binop/lower_unary 也在用）。
#include <cstdint>

#include "ir/types.h"

namespace pyadamas {

// 动态算术/比较的实参静态域描述符（与 rt_any.c 的 any_decode_typed 对应）。

// 静态域已知的实参让运行时跳过堆探针；float 以位模式放进整型实参寄存器

// （movq xmm->gpr），不改变任何代码生成形态。

static int64_t any_desc(const TypePtr& t) {

    if (!t || t->kind == TyKind::Unknown) return 'x';

    switch (t->kind) {

        case TyKind::Float: return 'f';

        case TyKind::Str: return 's';

        case TyKind::Big: return 'b';

        case TyKind::Int:

        case TyKind::Bool:

        case TyKind::None: return 'i';

        default: return ir_is_heap(t) ? 'o' : 'i';

    }

}


}  // namespace pyadamas
