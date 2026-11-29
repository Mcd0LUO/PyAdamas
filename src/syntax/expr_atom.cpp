// syntax/expr.cpp —— 表达式：优先级爬升、原子、推导式、f-string
#include "syntax/parser.h"
#include "common/pa_format.h"
#include <algorithm>
#include <ranges>

namespace pyadamas {

// expr_atom.cpp —— 原子表达式解析（0.827 从 expr.cpp 拆出）

ExprPtr Parser::parse_atom() {
        int ln = cur().line, cl = cur().col;

        switch (cur().kind) {
            case Tok::INT: {
                auto t = advance();
                auto n = node_at<Constant>(ln, cl);
                if (t.is_big) {
                    mentions_big_ = true;
                    n->ck = Constant::CK::Big;
                    n->s = t.text;   // 去下划线的十进制串
                } else {
                    n->ck = Constant::CK::Int;
                    n->i = t.ival;
                    n->u64_lit = t.u64_lit;
                }
                return n;
            }
            case Tok::BYTES: {
                // 相邻 bytes 字面量隐式拼接（CPython 语义）：b"a" b"b" -> b"ab"。
                // 词法层已经把前缀和转义处理掉了，token.text 就是字节内容，
                // 所以拼接就是拼内容。bytes 与 str 不能混拼。
                auto t = advance();
                std::string merged = t.text;
                while (check(Tok::BYTES)) merged += advance().text;
                if (check(Tok::STRING) || check(Tok::FSTRING))
                    throw err("cannot mix bytes and nonbytes literals");
                auto n = node_at<Constant>(ln, cl);
                n->ck = Constant::CK::Bytes;
                n->s = std::move(merged);
                return n;
            }
            case Tok::FLOAT: {
                auto t = advance();
                auto n = node_at<Constant>(ln, cl);
                n->ck = Constant::CK::Float;
                n->f = t.fval;
                return n;
            }
            case Tok::COMPLEX: {
                auto t = advance();
                auto n = node_at<Constant>(ln, cl);
                n->ck = Constant::CK::Complex;
                n->im = t.fval;
                return n;
            }
            case Tok::STRING:
            case Tok::TSTRING:
            case Tok::FSTRING: {
                // Python 允许相邻字面量拼接，且 string 与 f-string 可混用：
                //   ('a' f'{x}' 'b')  →  JoinedStr
                std::vector<Token> parts;
                while (check(Tok::STRING) || check(Tok::FSTRING) || check(Tok::TSTRING))
                    parts.push_back(advance());
                // str / f-string 与 bytes 不能混拼（CPython 同款报错）。
                if (check(Tok::BYTES))
                    throw err("cannot mix bytes and nonbytes literals");

                bool has_f = std::ranges::any_of(parts, [](const Token& p) {
                    return p.kind == Tok::FSTRING || p.kind == Tok::TSTRING;
                });
                // 0.567：t-string 与 f-string 不能混拼（CPython 同款报错）。
                bool has_t = std::ranges::any_of(parts, [](const Token& p) {
                    return p.kind == Tok::TSTRING;
                });
                if (has_t && std::ranges::any_of(parts, [](const Token& p) {
                        return p.kind == Tok::FSTRING;
                    }))
                    throw err("cannot mix t-string and f-string literals");

                if (!has_f) {
                    std::string merged;
                    for (auto& p : parts) merged += p.text;
                    auto n = node_at<Constant>(ln, cl);
                    n->ck = Constant::CK::Str;
                    n->s = std::move(merged);
                    return n;
                }

                auto j = node_at<JoinedStr>(ln, cl);
                j->is_template = has_t;
                for (auto& p : parts) {
                    if (p.kind == Tok::STRING) {
                        if (p.text.empty()) continue;
                        auto c = std::make_unique<Constant>();
                        c->ck = Constant::CK::Str;
                        c->s = p.text;
                        c->line = p.line;
                        c->col = p.col;
                        j->values.push_back(std::move(c));
                    } else {
                        auto sub = parse_fstring(p);
                        for (auto& v : sub->values) j->values.push_back(std::move(v));
                    }
                }
                return j;
            }
            // 这几个字面量走的是静态工厂，工厂不带位置信息，得在这里补上，
            // 否则 `x: int = True` 这类类型错误会指到 1:1。
            case Tok::KW_TRUE: {
                auto c = Constant::boolean(true);
                c->line = ln;
                c->col = cl;
                advance();
                return c;
            }
            case Tok::KW_FALSE: {
                auto c = Constant::boolean(false);
                c->line = ln;
                c->col = cl;
                advance();
                return c;
            }
            case Tok::KW_NONE: {
                auto c = Constant::none();
                c->line = ln;
                c->col = cl;
                advance();
                return c;
            }
            case Tok::ELLIPSIS: {
                auto c = Constant::ellipsis();
                c->line = ln;
                c->col = cl;
                advance();
                return c;
            }
            case Tok::NAME: {
                auto t = advance();
                // go 是软关键字：只有「go NAME…」才按 spawn 表达式解析，
                // go = 1 / go() / go[0] 里的 go 仍是普通名字。
                if (t.text == "go" && check(Tok::NAME)) {
                    auto g = node_at<GoExpr>(ln, cl);
                    g->call = parse_primary();
                    return g;
                }
                auto n = std::make_unique<Name>(t.text);
                n->line = t.line;
                n->col = t.col;
                return n;
            }
            case Tok::LPAREN: return parse_paren();
            case Tok::LBRACKET: return parse_list_or_comp();
            case Tok::LBRACE: return parse_dict_or_set();
            case Tok::KW_LAMBDA: return parse_lambda();
            case Tok::KW_YIELD: {
                advance();
                if (func_depth_ == 0) throw err_at("'yield' outside function", ln, cl);
                if (check(Tok::KW_FROM)) {
                    advance();
                    auto n = node_at<YieldFrom>(ln, cl);
                    n->value = parse_namedexpr();
                    return n;
                }
                auto n = node_at<Yield>(ln, cl);
                if (!at_yield_end()) n->value = parse_expr_list();
                return n;
            }
            case Tok::STAR: {
                // 只在特定上下文合法，这里允许并让后续检查处理
                advance();
                auto n = node_at<Starred>(ln, cl);
                n->value = parse_namedexpr();
                return n;
            }
            case Tok::KW_NOT:
                return parse_not();
            default:
                throw err(pa_format("unexpected token '{}'", describe(cur())));
        }
    }

}  // namespace pyadamas
