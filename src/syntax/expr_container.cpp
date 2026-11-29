// syntax/expr.cpp —— 表达式：优先级爬升、原子、推导式、f-string
#include "syntax/parser.h"
#include "common/pa_format.h"
#include <algorithm>
#include <ranges>

namespace pyadamas {

// expr_container.cpp —— 括号/列表推导/字典集合/comp-for/目标列表解析（0.812 从 expr.cpp 拆出）

ExprPtr Parser::parse_paren() {
        int ln = cur().line, cl = cur().col;
        advance();
        if (check(Tok::RPAREN)) {
            advance();
            return node_at<TupleExpr>(ln, cl);  // 空元组
        }

        // 生成器表达式
        if (looks_like_genexp()) {
            auto gen = node_at<GeneratorExp>(ln, cl);
            // async for / await 在生成器表达式里任何位置都合法（PEP 530）：
            // 生成器体是延迟求值的，不需要当前就在协程里。**必须**在解析
            // 元素表达式之前就置位——(await f(x) for x in xs) 的 await 在 elt 里。
            ++genexp_depth_;
            gen->elt = parse_namedexpr();
            while (check(Tok::KW_FOR) || check(Tok::KW_ASYNC))
                gen->generators.push_back(parse_comp_for());
            --genexp_depth_;
            expect(Tok::RPAREN, "')'");
            return gen;
        }

        auto first = parse_namedexpr();
        if (check(Tok::COMMA)) {
            auto t = node_at<TupleExpr>(ln, cl);
            t->elts.push_back(std::move(first));
            while (match(Tok::COMMA)) {
                if (check(Tok::RPAREN)) break;
                t->elts.push_back(parse_namedexpr());
            }
            expect(Tok::RPAREN, "')'");
            return t;
        }
        expect(Tok::RPAREN, "')'");
        return first;
    }

ExprPtr Parser::parse_list_or_comp() {
        int ln = cur().line, cl = cur().col;
        advance();
        if (check(Tok::RBRACKET)) {
            advance();
            return node_at<ListExpr>(ln, cl);
        }

        auto first = parse_namedexpr();
        if (check(Tok::KW_FOR) || (check(Tok::KW_ASYNC) && peek_tok().kind == Tok::KW_FOR)) {
            auto n = node_at<ListComp>(ln, cl);
            n->elt = std::move(first);
            while (check(Tok::KW_FOR) || check(Tok::KW_ASYNC)) n->generators.push_back(parse_comp_for());
            expect(Tok::RBRACKET, "']'");
            return n;
        }

        auto n = node_at<ListExpr>(ln, cl);
        n->elts.push_back(std::move(first));
        while (match(Tok::COMMA)) {
            if (check(Tok::RBRACKET)) break;
            n->elts.push_back(parse_namedexpr());
        }
        expect(Tok::RBRACKET, "']'");
        return n;
    }

ExprPtr Parser::parse_dict_or_set() {
        int ln = cur().line, cl = cur().col;
        advance();
        if (check(Tok::RBRACE)) {
            advance();
            return node_at<DictExpr>(ln, cl);
        }

        // **unpack 开头 → 一定是 dict
        if (check(Tok::DOUBLESTAR)) {
            auto n = node_at<DictExpr>(ln, cl);
            while (true) {
                if (check(Tok::DOUBLESTAR)) {
                    advance();
                    n->keys.push_back(nullptr);
                    n->values.push_back(parse_namedexpr());
                } else {
                    auto k = parse_namedexpr();
                    expect(Tok::COLON, "':' in dict literal");
                    n->keys.push_back(std::move(k));
                    n->values.push_back(parse_namedexpr());
                }
                if (!match(Tok::COMMA)) break;
                if (check(Tok::RBRACE)) break;
            }
            expect(Tok::RBRACE, "'}'");
            return n;
        }

        auto first = parse_namedexpr();

        if (check(Tok::COLON)) {
            advance();
            auto first_val = parse_namedexpr();
            if (check(Tok::KW_FOR) || check(Tok::KW_ASYNC)) {
                auto n = node_at<DictComp>(ln, cl);
                n->key = std::move(first);
                n->value = std::move(first_val);
                while (check(Tok::KW_FOR) || check(Tok::KW_ASYNC)) n->generators.push_back(parse_comp_for());
                expect(Tok::RBRACE, "'}'");
                return n;
            }
            auto n = node_at<DictExpr>(ln, cl);
            n->keys.push_back(std::move(first));
            n->values.push_back(std::move(first_val));
            while (match(Tok::COMMA)) {
                if (check(Tok::RBRACE)) break;
                if (check(Tok::DOUBLESTAR)) {
                    advance();
                    n->keys.push_back(nullptr);
                    n->values.push_back(parse_namedexpr());
                    continue;
                }
                n->keys.push_back(parse_namedexpr());
                expect(Tok::COLON, "':' in dict literal");
                n->values.push_back(parse_namedexpr());
            }
            expect(Tok::RBRACE, "'}'");
            return n;
        }

        if (check(Tok::KW_FOR) || check(Tok::KW_ASYNC)) {
            auto n = node_at<SetComp>(ln, cl);
            n->elt = std::move(first);
            while (check(Tok::KW_FOR) || check(Tok::KW_ASYNC)) n->generators.push_back(parse_comp_for());
            expect(Tok::RBRACE, "'}'");
            return n;
        }

        auto n = node_at<SetExpr>(ln, cl);
        n->elts.push_back(std::move(first));
        while (match(Tok::COMMA)) {
            if (check(Tok::RBRACE)) break;
            n->elts.push_back(parse_namedexpr());
        }
        expect(Tok::RBRACE, "'}'");
        return n;
    }

ExprPtr Parser::parse_comp_for() {
        int ln = cur().line, cl = cur().col;
        auto n = node_at<Comprehension>(ln, cl);
        if (check(Tok::KW_ASYNC)) {
            if (async_depth_ == 0 && genexp_depth_ == 0)
                throw err_at("asynchronous comprehension outside of an async function", ln, cl);
            advance();
            n->is_async = true;
        }
        expect(Tok::KW_FOR, "'for' in comprehension");
        n->target = parse_target_list();
        expect(Tok::KW_IN, "'in' in comprehension");
        n->iter = parse_or_no_conditional();
        while (check(Tok::KW_IF)) {
            advance();
            n->ifs.push_back(parse_or_no_conditional());
        }
        return n;
    }

ExprPtr Parser::parse_target_list() {
        int ln = cur().line, cl = cur().col;
        auto first = parse_target();
        if (!check(Tok::COMMA)) return first;
        auto t = node_at<TupleExpr>(ln, cl);
        t->elts.push_back(std::move(first));
        while (match(Tok::COMMA)) {
            if (check(Tok::KW_IN) || check(Tok::COLON) || check(Tok::RBRACKET) || check(Tok::RPAREN))
                break;
            t->elts.push_back(parse_target());
        }
        return t;
    }

}  // namespace pyadamas
