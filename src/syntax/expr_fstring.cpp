// syntax/expr.cpp —— 表达式：优先级爬升、原子、推导式、f-string
#include "syntax/parser.h"
#include "common/pa_format.h"
#include <algorithm>
#include <ranges>

namespace pyadamas {

// expr_fstring.cpp —— f-string 解析（0.802 从 expr.cpp 拆出）

std::unique_ptr<JoinedStr> Parser::parse_fstring(const Token& tok) {
        auto out = std::make_unique<JoinedStr>();
        out->line = tok.line;
        out->col = tok.col;

        const std::string& s = tok.text;
        std::string lit;
        size_t i = 0;

        auto flush_lit = [&]() {
            if (!lit.empty()) {
                auto c = std::make_unique<Constant>();
                c->ck = Constant::CK::Str;
                c->s = std::move(lit);
                lit.clear();
                out->values.push_back(std::move(c));
            }
        };

        while (i < s.size()) {
            char c = s[i];
            if (c == '{' && i + 1 < s.size() && s[i + 1] == '{') {
                lit.push_back('{');
                i += 2;
                continue;
            }
            if (c == '}' && i + 1 < s.size() && s[i + 1] == '}') {
                lit.push_back('}');
                i += 2;
                continue;
            }
            if (c == '}') throw err_at("single '}' is not allowed in f-string", tok.line, tok.col);
            if (c != '{') {
                // 字面量部分的转义：raw f-string 原样保留，其余与普通字符串一致
                if (c == '\\' && !tok.raw) {
                    // f"\{x}" 里的反斜杠不是转义：花括号有语法含义，
                    // 原样留下再按表达式处理（与 CPython 一致）
                    if (i + 1 < s.size() && (s[i + 1] == '{' || s[i + 1] == '}')) {
                        lit.push_back(c);
                        ++i;
                    } else if (!decode_escape(s, i, lit)) {
                        throw err_at("invalid escape sequence in f-string", tok.line, tok.col);
                    }
                } else {
                    lit.push_back(c);
                    ++i;
                }
                continue;
            }

            // 表达式部分
            flush_lit();
            ++i;  // 跳过 '{'
            size_t expr_start = i;
            int depth = 0;
            char quote = 0;
            bool triple_q = false;   // 表达式里可以有三引号字符串（f"{'''x'''}"）
            size_t conv_pos = std::string::npos;
            size_t spec_pos = std::string::npos;

            while (i < s.size()) {
                char ch = s[i];
                if (quote) {
                    if (ch == '\\') { i = std::min(i + 2, s.size()); continue; }
                    if (ch == quote) {
                        if (triple_q && i + 2 < s.size() && s[i + 1] == quote && s[i + 2] == quote) {
                            quote = 0;
                            triple_q = false;
                            i += 3;
                            continue;
                        }
                        if (!triple_q) quote = 0;
                    }
                    ++i;
                    continue;
                }
                if (ch == '"' || ch == '\'') {
                    quote = ch;
                    triple_q = (i + 2 < s.size() && s[i + 1] == ch && s[i + 2] == ch);
                    i += triple_q ? 3 : 1;
                    continue;
                }
                // PEP 701：f-string 表达式里允许 # 注释（到行尾）。
                // 不跳过的话注释里出现的 } / : / 单引号会让扫描器提前截断。
                // 只有**表达式部分**的 # 才是注释：格式说明符里的 # 是
                // 合法标志位（f"{x:#_b}" 的二进制前缀），不能吃掉。
                if (ch == '#' && spec_pos == std::string::npos) {
                    while (i < s.size() && s[i] != '\n') ++i;
                    continue;
                }
                if (ch == '(' || ch == '[' || ch == '{') { ++depth; ++i; continue; }
                if (ch == ')' || ch == ']') { --depth; ++i; continue; }
                if (ch == '}') {
                    if (depth == 0) break;
                    --depth;
                    ++i;
                    continue;
                }
                // '!' 只有在格式说明符之前才是转换标志：
                // f'{3.14:!<10}' 里的 '!' 是填充字符
                if (depth == 0 && spec_pos == std::string::npos && ch == '!' &&
                    i + 1 < s.size() && s[i + 1] != '=') {
                    if (conv_pos == std::string::npos) conv_pos = i;
                }
                if (depth == 0 && ch == ':' && spec_pos == std::string::npos) spec_pos = i;
                ++i;
            }
            if (i >= s.size()) throw err_at("unterminated f-string expression", tok.line, tok.col);

            size_t expr_end = i;
            if (conv_pos != std::string::npos && conv_pos < expr_end) expr_end = std::min(expr_end, conv_pos);
            if (spec_pos != std::string::npos && spec_pos < expr_end) expr_end = std::min(expr_end, spec_pos);

            std::string raw = s.substr(expr_start, expr_end - expr_start);

            // 自文档化表达式 f"{expr=}"（3.8+）：结尾的 '=' 表示把源码本身打出来
            bool self_doc = false;
            {
                size_t e = raw.size();
                while (e > 0 && (raw[e - 1] == ' ' || raw[e - 1] == '\t')) --e;
                if (e > 0 && raw[e - 1] == '=') {
                    char prev = (e >= 2) ? raw[e - 2] : 0;
                    if (prev != '=' && prev != '!' && prev != '<' && prev != '>')
                        self_doc = true;
                }
            }

            std::string expr_src = self_doc ? raw.substr(0, raw.rfind('=')) : raw;
            if (expr_src.find_first_not_of(" \t\n") == std::string::npos)
                throw err_at("empty expression in f-string", tok.line, tok.col);
            // 去掉前导空白：否则子 lexer 会把它当成一级缩进，产出 INDENT
            if (size_t lead = expr_src.find_first_not_of(" \t\n"); lead != std::string::npos)
                expr_src.erase(0, lead);

            // 自文档化：先把 "expr=" 这段源码原文当字面量输出
            if (self_doc) {
                auto lit_part = std::make_unique<Constant>();
                lit_part->ck = Constant::CK::Str;
                lit_part->s = raw;
                lit_part->line = tok.line;
                lit_part->col = tok.col;
                out->values.push_back(std::move(lit_part));
            }

            auto fv = std::make_unique<FormattedValue>();
            fv->line = tok.line;
            fv->col = tok.col;
            fv->expr_src = expr_src;  // t-string 的 Interpolation.expression
            // 0.639：只有**没有格式说明符**时才默认 !r。f"{x=:.1f}" 必须对原始值
            // 应用 :.1f；先转 repr 会变成「对字符串套数值格式」（实测
            // ValueError: Invalid format specifier for str）。
            if (self_doc && spec_pos == std::string::npos) fv->conversion = 'r';

            // 解析内嵌表达式：重新走一遍 lex + parse。
            // 外面套一层括号：三引号 f-string 的表达式可以跨行
            // （f"""{3 +
            // 4}"""），括号内的换行会被隐式续行吃掉；顺便也让 `a, b`
            // 这种元组表达式原样成立。
            std::vector<Token> inner;
            std::string wrapped = "(" + expr_src + ")";  // Lexer 持有 view，必须活到 run() 之后
            try {
                Lexer sub(wrapped);
                inner = sub.run();
            } catch (const LexError& e) {
                throw err_at(pa_format("in f-string: {}", e.what()), tok.line, tok.col);
            }
            Parser sub(std::move(inner));
            // 子解析器必须继承外层上下文：f-string 里的 {await x} 仍然
            // 在 async def 里，{yield} 仍然在函数里。否则 filemanager.py
            // 那种多行 f-string 里的 await 会被判成「不在 async 函数中」。
            sub.async_depth_ = async_depth_;
            sub.func_depth_ = func_depth_;
            try {
                fv->value = sub.parse_fstring_expr();
                mentions_big_ |= sub.mentions_big();
            } catch (const ParseError& e) {
                // 子解析器的行列是相对 f-string 内部源码的，直接冒泡会显示成
                // 1:1。位置只能给到 f-string 起点，至少行号是对的。
                throw err_at(pa_format("in f-string expression: {}", e.what()), tok.line, tok.col);
            }

            // 转换标志
            if (conv_pos != std::string::npos && conv_pos < i) {
                size_t p = conv_pos + 1;
                if (p < s.size()) {
                    char cv = s[p];
                    if (cv == 's') fv->conversion = 's';
                    else if (cv == 'r') fv->conversion = 'r';
                    else if (cv == 'a') fv->conversion = 'a';
                    else throw err_at("invalid conversion in f-string", tok.line, tok.col);
                    ++p;
                }
                if (spec_pos != std::string::npos && spec_pos > conv_pos) p = spec_pos;
                if (p < i && s[p] != ':' && s[p] != '}')
                    throw err_at("unexpected characters after f-string conversion", tok.line, tok.col);
            }

            // 格式说明符：当作嵌套的 f-string 处理（Python 语义）
            if (spec_pos != std::string::npos && spec_pos < i) {
                std::string spec_src = s.substr(spec_pos + 1, i - spec_pos - 1);
                Token spec_tok;
                spec_tok.kind = Tok::FSTRING;
                spec_tok.text = spec_src;
                spec_tok.raw = tok.raw;
                spec_tok.line = tok.line;
                spec_tok.col = tok.col;
                auto spec = parse_fstring(spec_tok);
                if (!spec->values.empty()) fv->format_spec = std::move(spec);
            }

            out->values.push_back(std::move(fv));
            ++i;  // 跳过 '}'
        }
        flush_lit();
        return out;
    }

ExprPtr Parser::parse_fstring_expr() {
        skip_newlines();
        // 替换字段里可以是元组：f"{x,}" 合法（Python 的 star_expressions）。
        // 以前按 namedexpr 解析，逗号留在原地就报 trailing tokens。
        auto e = parse_expr_list();
        skip_newlines();
        if (!check(Tok::END)) throw err("unexpected trailing tokens in f-string expression");
        return e;
    }

}  // namespace pyadamas
