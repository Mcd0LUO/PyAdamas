// syntax/expr.cpp —— 表达式：优先级爬升、原子、推导式、f-string
#include "syntax/parser.h"
#include "common/pa_format.h"
#include <algorithm>
#include <ranges>

namespace pyadamas {

ExprPtr Parser::parse_expr_list() {
        int ln = cur().line, cl = cur().col;
        auto first = parse_namedexpr();
        if (!check(Tok::COMMA)) return first;

        auto t = node_at<TupleExpr>(ln, cl);
        t->elts.push_back(std::move(first));
        while (match(Tok::COMMA)) {
            if (at_expr_list_end()) break;
            t->elts.push_back(parse_namedexpr());
        }
        return t;
    }

ExprPtr Parser::parse_namedexpr() {
        DepthGuard guard(*this, expr_depth_, kMaxExprDepth, "expression nested too deeply");
        // 海象运算符：(n := f()) —— 优先级最低，右结合
        if (check(Tok::NAME) && peek_tok().kind == Tok::COLONEQUAL) {
            int ln = cur().line, cl = cur().col;
            auto n = node_at<NamedExpr>(ln, cl);
            n->target = std::make_unique<Name>(advance().text);
            advance();  // :=
            n->value = parse_namedexpr();
            return n;
        }
        return parse_lambda_or_ifexp();
    }

ExprPtr Parser::parse_ifexp() {
        auto body = parse_or();
        if (check(Tok::KW_IF)) {
            int ln = cur().line, cl = cur().col;
            advance();
            auto n = node_at<IfExp>(ln, cl);
            n->body = std::move(body);
            n->test = parse_or();
            expect(Tok::KW_ELSE, "'else' in conditional expression");
            n->orelse = parse_ifexp();
            return n;
        }
        return body;
    }

ExprPtr Parser::parse_or() {
        auto first = parse_and();
        if (!check(Tok::KW_OR)) return first;
        int ln = cur().line, cl = cur().col;
        auto n = node_at<BoolOp>(ln, cl);
        n->op = Tok::KW_OR;
        n->values.push_back(std::move(first));
        while (match(Tok::KW_OR)) n->values.push_back(parse_and());
        return n;
    }

ExprPtr Parser::parse_and() {
        auto first = parse_not();
        if (!check(Tok::KW_AND)) return first;
        int ln = cur().line, cl = cur().col;
        auto n = node_at<BoolOp>(ln, cl);
        n->op = Tok::KW_AND;
        n->values.push_back(std::move(first));
        while (match(Tok::KW_AND)) n->values.push_back(parse_not());
        return n;
    }

ExprPtr Parser::parse_not() {
        DepthGuard guard(*this, not_depth_, kMaxUnaryDepth, "expression nested too deeply");
        if (check(Tok::KW_NOT)) {
            int ln = cur().line, cl = cur().col;
            advance();
            return make_unary(Tok::KW_NOT, parse_not(), ln, cl);
        }
        return parse_comparison();
    }

ExprPtr Parser::parse_comparison() {
        auto left = parse_bitor();
        std::vector<CmpOp> ops;
        std::vector<ExprPtr> comps;

        for (;;) {
            CmpOp op;
            if (check(Tok::LESS)) { advance(); op = CmpOp::Lt; }
            else if (check(Tok::LESSEQUAL)) { advance(); op = CmpOp::Le; }
            else if (check(Tok::GREATER)) { advance(); op = CmpOp::Gt; }
            else if (check(Tok::GREATEREQUAL)) { advance(); op = CmpOp::Ge; }
            else if (check(Tok::EQUALEQUAL)) { advance(); op = CmpOp::Eq; }
            else if (check(Tok::NOTEQUAL)) { advance(); op = CmpOp::Ne; }
            else if (check(Tok::KW_IN)) { advance(); op = CmpOp::In; }
            else if (check(Tok::KW_NOT) && peek_tok().kind == Tok::KW_IN) {
                advance(); advance();
                op = CmpOp::NotIn;
            } else if (check(Tok::KW_IS)) {
                advance();
                if (check(Tok::KW_NOT)) { advance(); op = CmpOp::IsNot; }
                else op = CmpOp::Is;
            } else {
                break;
            }
            ops.push_back(op);
            comps.push_back(parse_bitor());
        }

        if (ops.empty()) return left;
        int ln = left->line, cl = left->col;
        auto n = node_at<Compare>(ln, cl);
        n->left = std::move(left);
        n->ops = std::move(ops);
        n->comparators = std::move(comps);
        return n;
    }

ExprPtr Parser::parse_bitor() {
        auto lhs = parse_bitxor();
        int chain = 1;
        while (check(Tok::VBAR)) {
            int ln = cur().line, cl = cur().col;
            Tok op = advance().kind;
            note_chain(++chain, ln, cl);
            lhs = make_binop(op, std::move(lhs), parse_bitxor(), ln, cl);
        }
        return lhs;
    }

ExprPtr Parser::parse_bitxor() {
        auto lhs = parse_bitand();
        int chain = 1;
        while (check(Tok::CIRCUMFLEX)) {
            int ln = cur().line, cl = cur().col;
            Tok op = advance().kind;
            note_chain(++chain, ln, cl);
            lhs = make_binop(op, std::move(lhs), parse_bitand(), ln, cl);
        }
        return lhs;
    }

ExprPtr Parser::parse_bitand() {
        auto lhs = parse_shift();
        int chain = 1;
        while (check(Tok::AMPER)) {
            int ln = cur().line, cl = cur().col;
            Tok op = advance().kind;
            note_chain(++chain, ln, cl);
            lhs = make_binop(op, std::move(lhs), parse_shift(), ln, cl);
        }
        return lhs;
    }

ExprPtr Parser::parse_shift() {
        auto lhs = parse_arith();
        int chain = 1;
        while (check_any({Tok::LSHIFT, Tok::RSHIFT})) {
            int ln = cur().line, cl = cur().col;
            Tok op = advance().kind;
            note_chain(++chain, ln, cl);
            lhs = make_binop(op, std::move(lhs), parse_arith(), ln, cl);
        }
        return lhs;
    }

ExprPtr Parser::parse_arith() {
        auto lhs = parse_term();
        int chain = 1;
        while (check_any({Tok::PLUS, Tok::MINUS})) {
            int ln = cur().line, cl = cur().col;
            Tok op = advance().kind;
            note_chain(++chain, ln, cl);
            lhs = make_binop(op, std::move(lhs), parse_term(), ln, cl);
        }
        return lhs;
    }

ExprPtr Parser::parse_term() {
        auto lhs = parse_factor();
        int chain = 1;
        while (check_any({Tok::STAR, Tok::SLASH, Tok::DOUBLESLASH, Tok::PERCENT, Tok::AT})) {
            int ln = cur().line, cl = cur().col;
            Tok op = advance().kind;
            note_chain(++chain, ln, cl);
            lhs = make_binop(op, std::move(lhs), parse_factor(), ln, cl);
        }
        return lhs;
    }

ExprPtr Parser::parse_factor() {
        DepthGuard guard(*this, unary_depth_, kMaxUnaryDepth, "expression nested too deeply");
        if (check_any({Tok::PLUS, Tok::MINUS, Tok::TILDE})) {
            int ln = cur().line, cl = cur().col;
            Tok op = advance().kind;
            return make_unary(op, parse_factor(), ln, cl);
        }
        return parse_power();
    }

ExprPtr Parser::parse_power() {
        auto base = parse_await();
        if (check(Tok::DOUBLESTAR)) {
            int ln = cur().line, cl = cur().col;
            advance();
            return make_binop(Tok::DOUBLESTAR, std::move(base), parse_factor(), ln, cl);
        }
        return base;
    }

ExprPtr Parser::parse_await() {
        if (check(Tok::KW_AWAIT)) {
            int ln = cur().line, cl = cur().col;
            // 生成器表达式是延迟求值的，await 写在里面任何地方都合法
            if (async_depth_ == 0 && genexp_depth_ == 0)
                throw err_at("'await' outside async function", ln, cl);
            advance();
            auto n = node_at<Await>(ln, cl);
            n->value = parse_primary();
            return n;
        }
        return parse_primary();
    }

ExprPtr Parser::parse_primary() {
        auto e = parse_atom();
        // 后缀链（Call/Subscript/Attribute）同样是**迭代**构造的：
        // `x = f()()()...` / `x = a[0][0]...` / `x = a.b.c...` 每轮把 e 包一层，
        // 树深 = 链长。desugar 按左脊递归，实测 15000 层直接 SIGSEGV。
        int chain = 1;
        for (;;) {
            note_chain(++chain, cur().line, cur().col);
            if (check(Tok::LPAREN)) {
                int ln = cur().line, cl = cur().col;
                advance();
                auto n = node_at<Call>(ln, cl);
                if (auto* name = dynamic_cast<Name*>(e.get()); name && name->id == "cast_big")
                    mentions_big_ = true;
                n->func = std::move(e);
                if (!check(Tok::RPAREN)) {
                    // 单个生成器表达式参数：f(x for x in y)
                    if (looks_like_genexp()) {
                        auto gen = std::make_unique<GeneratorExp>();
                        gen->line = cur().line;
                        gen->col = cur().col;
                        // 与括号形式同口径：单实参调用里也要置位，否则
                        // f(x async for x in y) / f(await x for x in y) 会被
                        // 误判成「在同步函数里用异步」而拒绝（0.639）。
                        ++genexp_depth_;
                        gen->elt = parse_namedexpr();
                        while (check(Tok::KW_FOR) || check(Tok::KW_ASYNC))
                            gen->generators.push_back(parse_comp_for());
                        --genexp_depth_;
                        n->args.push_back(std::move(gen));
                    } else {
                        while (true) {
                            if (check(Tok::STAR)) {
                                int sl = cur().line, sc = cur().col;
                                advance();
                                auto st = node_at<Starred>(sl, sc);
                                st->value = parse_namedexpr();
                                n->args.push_back(std::move(st));
                            } else if (check(Tok::DOUBLESTAR)) {
                                advance();
                                Keyword kw;
                                kw.value = parse_namedexpr();
                                n->keywords.push_back(std::move(kw));
                            } else if (check(Tok::NAME) && peek_tok().kind == Tok::EQUAL) {
                                Keyword kw;
                                kw.arg = advance().text;
                                advance();
                                kw.value = parse_namedexpr();
                                n->keywords.push_back(std::move(kw));
                            } else {
                                n->args.push_back(parse_namedexpr());
                            }
                            if (!match(Tok::COMMA)) break;
                            if (check(Tok::RPAREN)) break;
                        }
                    }
                }
                expect(Tok::RPAREN, "')'");
                e = maybe_func_arrow(std::move(n));
            } else if (check(Tok::LBRACKET)) {
                int ln = cur().line, cl = cur().col;
                advance();
                auto n = node_at<Subscript>(ln, cl);
                n->value = std::move(e);
                n->slice = parse_subscript_slice();
                expect(Tok::RBRACKET, "']'");
                e = std::move(n);
            } else if (check(Tok::DOT)) {
                int ln = cur().line, cl = cur().col;
                advance();
                auto n = node_at<Attribute>(ln, cl);
                n->value = std::move(e);
                n->attr = expect(Tok::NAME, "attribute name after '.'").text;
                e = std::move(n);
            } else {
                break;
            }
        }
        return e;
    }

ExprPtr Parser::parse_subscript_slice() {
        ExprPtr first;
        if (!check(Tok::COLON)) first = parse_namedexpr();

        if (check(Tok::COLON)) {
            int ln = cur().line, cl = cur().col;
            advance();
            auto s = node_at<SliceExpr>(ln, cl);
            s->lower = std::move(first);
            if (!check_any({Tok::RBRACKET, Tok::COLON, Tok::COMMA})) s->upper = parse_namedexpr();
            if (match(Tok::COLON)) {
                if (!check_any({Tok::RBRACKET, Tok::COMMA})) s->step = parse_namedexpr();
            }
            first = std::move(s);
        }

        if (!check(Tok::COMMA)) return first;

        // x[1:2, 3] → tuple of slices
        int ln = first->line, cl = first->col;
        auto t = node_at<TupleExpr>(ln, cl);
        t->elts.push_back(std::move(first));
        while (match(Tok::COMMA)) {
            if (check(Tok::RBRACKET)) break;
            ExprPtr item;
            if (!check(Tok::COLON)) item = parse_namedexpr();
            if (check(Tok::COLON)) {
                int sl = cur().line, sc = cur().col;
                advance();
                auto s = node_at<SliceExpr>(sl, sc);
                s->lower = std::move(item);
                if (!check_any({Tok::RBRACKET, Tok::COLON, Tok::COMMA})) s->upper = parse_namedexpr();
                if (match(Tok::COLON)) {
                    if (!check_any({Tok::RBRACKET, Tok::COMMA})) s->step = parse_namedexpr();
                }
                item = std::move(s);
            }
            t->elts.push_back(std::move(item));
        }
        return t;
    }

bool Parser::looks_like_match_stmt() const {
        // 从 'match' 之后开始，找顶层的冒号；冒号后必须是换行 + 缩进 + case。
        // 这样 match.foo: int = 1 这类标注赋值不会被误判成 match 语句。
        int depth = 0;
        for (size_t i = pos_ + 1; i < toks_.size(); ++i) {
            Tok k = toks_[i].kind;
            if (k == Tok::LPAREN || k == Tok::LBRACKET || k == Tok::LBRACE) {
                ++depth;
            } else if (k == Tok::RPAREN || k == Tok::RBRACKET || k == Tok::RBRACE) {
                if (depth == 0) return false;
                --depth;
            } else if (k == Tok::NEWLINE || k == Tok::END || k == Tok::SEMICOLON) {
                return false;  // 本行结束前没见到冒号
            } else if (k == Tok::COLON && depth == 0) {
                size_t j = i + 1;
                if (j >= toks_.size() || toks_[j].kind != Tok::NEWLINE) return false;
                ++j;
                if (j >= toks_.size() || toks_[j].kind != Tok::INDENT) return false;
                ++j;
                return j < toks_.size() && toks_[j].kind == Tok::NAME &&
                       toks_[j].text == "case";
            }
        }
        return false;
    }

bool Parser::looks_like_genexp() const {
        // 粗略前瞻：在下一个 RPAREN 之前出现顶层 for
        int depth = 0;
        for (size_t i = pos_; i < toks_.size(); ++i) {
            Tok k = toks_[i].kind;
            if (k == Tok::LPAREN || k == Tok::LBRACKET || k == Tok::LBRACE) ++depth;
            else if (k == Tok::RPAREN || k == Tok::RBRACKET || k == Tok::RBRACE) {
                if (depth == 0) return false;
                --depth;
            } else if (k == Tok::KW_FOR && depth == 0) {
                return true;
            } else if (k == Tok::END) {
                return false;
            }
        }
        return false;
    }

}  // namespace pyadamas
