// typecheck/typecheck.cpp —— 类型检查驱动：作用域、声明收集、函数签名、注解解析
#include "driver/build.h"
#include "typecheck/typecheck.h"
#include <cstdio>

#include <deque>

#include "ir/module.h"
#include "common/pa_format.h"
#include <optional>
#include <unordered_set>
#include <ranges>
#include <set>
#include <cstdlib>

namespace pyadamas {

std::optional<LiteralValue> literal_of_expr(const Expr* e) {
    if (!e) return std::nullopt;
    // 负数字面量默认值（def f(size=-1)）：一元负/正包数字常量也是字面量。
    if (e->kind == ExprKind::UnaryOp) {
        const auto& u = static_cast<const UnaryOp&>(*e);
        if (u.op != Tok::MINUS && u.op != Tok::PLUS) return std::nullopt;
        auto inner = literal_of_expr(u.operand.get());
        if (!inner) return std::nullopt;
        if (u.op == Tok::PLUS) return inner;
        if (inner->kind == LiteralValue::Kind::Int) {
            // -u64大字面量 不是可表示的默认值（负数装不进 u64）；
            // 报错由 u64 字面量收尾检查负责（操作数已被 expr() 登记）。
            if (inner->u64) return std::nullopt;
            inner->i = -inner->i;
            return inner;
        }
        if (inner->kind == LiteralValue::Kind::Float) {
            inner->f = -inner->f;
            return inner;
        }
        if (inner->kind == LiteralValue::Kind::Big) {
            if (!inner->s.empty() && inner->s[0] == '-') inner->s.erase(0, 1);
            else inner->s.insert(inner->s.begin(), '-');
            return inner;
        }
        return std::nullopt;
    }
    // 0.547：常量折叠。默认参数只收可序列化的字面量，但 `def f(x: int = 2 ** 10)` 这种写法
    // 在 CPython 里完全正常，被拒是纯粹的实现限制。这里对两侧都是字面量的二元运算做折叠，
    // 只保留确定不溢出、不依赖运行期的组合（整数 + - * % // << >> & | ^ 与受限的 **，
    // 浮点 + - * /，字符串/字节串的 +）。不确定的一律返回 nullopt，调用方照旧报错。
    if (e->kind == ExprKind::BinOp) {
        const auto& b = static_cast<const BinOp&>(*e);
        auto l = literal_of_expr(b.left.get());
        auto r = literal_of_expr(b.right.get());
        if (!l || !r) return std::nullopt;
        const bool li = l->kind == LiteralValue::Kind::Int && !l->u64;
        const bool ri = r->kind == LiteralValue::Kind::Int && !r->u64;
        const bool lf = l->kind == LiteralValue::Kind::Float;
        const bool rf = r->kind == LiteralValue::Kind::Float;
        LiteralValue out;
        if (li && ri) {
            int64_t a = l->i;
            int64_t c = r->i;
            int64_t v = 0;
            bool ok = true;
            switch (b.op) {
                case Tok::PLUS: ok = !__builtin_add_overflow(a, c, &v); break;
                case Tok::MINUS: ok = !__builtin_sub_overflow(a, c, &v); break;
                case Tok::STAR: ok = !__builtin_mul_overflow(a, c, &v); break;
                case Tok::PERCENT:
                    if (c == 0) return std::nullopt;
                    v = a % c;
                    break;
                case Tok::DOUBLESLASH:
                    if (c == 0) return std::nullopt;
                    v = a / c;
                    break;
                case Tok::LSHIFT:
                    if (c < 0 || c > 62) return std::nullopt;
                    v = static_cast<int64_t>(static_cast<uint64_t>(a) << c);
                    break;
                case Tok::RSHIFT:
                    if (c < 0 || c > 63) return std::nullopt;
                    v = a >> c;
                    break;
                case Tok::AMPER: v = a & c; break;
                case Tok::VBAR: v = a | c; break;
                case Tok::CIRCUMFLEX: v = a ^ c; break;
                case Tok::DOUBLESTAR: {
                    if (c < 0 || c > 62) return std::nullopt;
                    v = 1;
                    for (int64_t k = 0; k < c; ++k)
                        if (__builtin_mul_overflow(v, a, &v)) { ok = false; break; }
                    break;
                }
                default: return std::nullopt;
            }
            if (!ok) return std::nullopt;
            out.kind = LiteralValue::Kind::Int;
            out.i = v;
            return out;
        }
        if ((li || lf) && (ri || rf)) {
            double a = li ? static_cast<double>(l->i) : l->f;
            double c = ri ? static_cast<double>(r->i) : r->f;
            double v = 0;
            switch (b.op) {
                case Tok::PLUS: v = a + c; break;
                case Tok::MINUS: v = a - c; break;
                case Tok::STAR: v = a * c; break;
                case Tok::SLASH:
                    if (c == 0) return std::nullopt;
                    v = a / c;
                    break;
                default: return std::nullopt;
            }
            out.kind = LiteralValue::Kind::Float;
            out.f = v;
            return out;
        }
        if (l->kind == LiteralValue::Kind::Str && r->kind == LiteralValue::Kind::Str &&
            b.op == Tok::PLUS) {
            out.kind = LiteralValue::Kind::Str;
            out.s = l->s + r->s;
            return out;
        }
        if (l->kind == LiteralValue::Kind::Bytes && r->kind == LiteralValue::Kind::Bytes &&
            b.op == Tok::PLUS) {
            out.kind = LiteralValue::Kind::Bytes;
            out.s = l->s + r->s;
            return out;
        }
        return std::nullopt;
    }
    if (e->kind != ExprKind::Constant) return std::nullopt;
    auto& c = static_cast<const Constant&>(*e);
    LiteralValue v;
    switch (c.ck) {
        case Constant::CK::None: v.kind = LiteralValue::Kind::None; break;
        case Constant::CK::Bool:
            v.kind = LiteralValue::Kind::Bool;
            v.b = c.b;
            break;
        case Constant::CK::Int:
            v.kind = LiteralValue::Kind::Int;
            v.i = c.i;
            v.u64 = c.u64_lit;
            break;
        case Constant::CK::Float:
            v.kind = LiteralValue::Kind::Float;
            v.f = c.f;
            break;
        case Constant::CK::Str:
            v.kind = LiteralValue::Kind::Str;
            v.s = c.s;
            break;
        case Constant::CK::Bytes:
            v.kind = LiteralValue::Kind::Bytes;
            v.s = c.s;
            break;
        case Constant::CK::Big:
            v.kind = LiteralValue::Kind::Big;
            v.s = c.s;
            break;
        default: return std::nullopt;
    }
    return v;
}


}  // namespace pyadamas
