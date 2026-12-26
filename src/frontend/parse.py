# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：parser_parse.py —— Parser 类（方法包装到顶层函数）。
# 顺序契约：parser.py → parser_parse.py → parser_atom.py → parser_methods2.py → parser_main.py
# ── R43-SPLIT-HEADER 结束 ──
class Parser:
    toks: list[Tok]
    pos: int
    pending_annots: list[Node]
    pending_kinds: list[str]
    err_line: int
    def __init__(self, toks: list[Tok]) -> None:
        _Parser___init__(self, toks)

    def cur(self) -> Tok:
        return _Parser_cur(self)

    def pk(self, n: int) -> Tok:
        return _Parser_pk(self, n)

    def at(self, kind: str) -> bool:
        return _Parser_at(self, kind)

    def at_any(self, a: str, b: str) -> bool:
        return _Parser_at_any(self, a, b)

    def adv(self) -> Tok:
        return _Parser_adv(self)

    def eat(self, kind: str) -> bool:
        return _Parser_eat(self, kind)

    def expect(self, kind: str) -> Tok:
        return _Parser_expect(self, kind)

    def skip_newlines(self) -> None:
        _Parser_skip_newlines(self)

    def at_stmt_end(self) -> bool:
        return _Parser_at_stmt_end(self)

    def at_expr_end(self) -> bool:
        return _Parser_at_expr_end(self)

    def parse(self) -> Node:
        return _Parser_parse(self)

    def parse_statement(self) -> Node:
        return _Parser_parse_statement(self)

    def parse_statement_body(self) -> Node:
        return _Parser_parse_statement_body(self)

    def parse_decorated(self) -> Node:
        return _Parser_parse_decorated(self)

    def parse_suite(self) -> list[Node]:
        return _Parser_parse_suite(self)

    def parse_if(self) -> Node:
        return _Parser_parse_if(self)

    def parse_while(self) -> Node:
        return _Parser_parse_while(self)

    def parse_for(self, is_async: bool) -> Node:
        return _Parser_parse_for(self, is_async)

    def parse_try(self) -> Node:
        return _Parser_parse_try(self)

    def parse_with(self, is_async: bool) -> Node:
        return _Parser_parse_with(self, is_async)

    def collect_target_heads(self, n: Node, out: list[str]) -> None:
        _Parser_collect_target_heads(self, n, out)

    def paren_with_items(self) -> bool:
        return _Parser_paren_with_items(self)

    def skip_type_params(self) -> None:
        _Parser_skip_type_params(self)

    def parse_funcdef(self, decorators: list[Node], is_async: bool) -> Node:
        return _Parser_parse_funcdef(self, decorators, is_async)

    def parse_arguments(self) -> tuple[list[ArgRec], list[Node], list[Node]]:
        # 与版本参数串逐字节一致的参数结构；额外保留完整结构（脱糖要用：
        # lambda 合成函数需要 posonly/vararg/kwonly，注解用于 lambda 形参推断）。
        return _Parser_parse_arguments(self)

    def parse_classdef(self, decorators: list[Node]) -> Node:
        return _Parser_parse_classdef(self, decorators)

    def parse_structdef(self) -> Node:
        return _Parser_parse_structdef(self)

    def looks_like_match_stmt(self) -> bool:
        return _Parser_looks_like_match_stmt(self)

    def parse_match(self) -> Node:
        return _Parser_parse_match(self)

    def looks_like_struct_def(self) -> bool:
        return _Parser_looks_like_struct_def(self)

    def parse_simple_statement(self) -> Node:
        return _Parser_parse_simple_statement(self)

    def aug_kind(self, k: str) -> str:
        return _Parser_aug_kind(self, k)

    def parse_import(self) -> Node:
        return _Parser_parse_import(self)

    def parse_cimport(self) -> Node:
        return _Parser_parse_cimport(self)

    def parse_dotted_name(self) -> str:
        return _Parser_parse_dotted_name(self)

    def parse_import_from(self) -> Node:
        return _Parser_parse_import_from(self)

    def parse_expr_list(self) -> Node:
        return _Parser_parse_expr_list(self)

    def parse_namedexpr(self) -> Node:
        return _Parser_parse_namedexpr(self)

    def parse_lambda_or_ifexp(self) -> Node:
        return _Parser_parse_lambda_or_ifexp(self)

    def parse_ifexp(self) -> Node:
        return _Parser_parse_ifexp(self)

    def parse_lambda(self) -> Node:
        return _Parser_parse_lambda(self)

    def parse_lambda_params(self) -> tuple[list[ArgRec], list[Node], list[Node]]:
        return _Parser_parse_lambda_params(self)

    def parse_or(self) -> Node:
        return _Parser_parse_or(self)

    def parse_and(self) -> Node:
        return _Parser_parse_and(self)

    def parse_not(self) -> Node:
        return _Parser_parse_not(self)

    def parse_comparison(self) -> Node:
        return _Parser_parse_comparison(self)

    def parse_bitor(self) -> Node:
        return _Parser_parse_bitor(self)

    def parse_bitxor(self) -> Node:
        return _Parser_parse_bitxor(self)

    def parse_bitand(self) -> Node:
        return _Parser_parse_bitand(self)

    def parse_shift(self) -> Node:
        return _Parser_parse_shift(self)

    def parse_arith(self) -> Node:
        return _Parser_parse_arith(self)

    def parse_term(self) -> Node:
        return _Parser_parse_term(self)

    def mk_binop(self, op: str, l: Node, r: Node, ln: int) -> Node:
        return _Parser_mk_binop(self, op, l, r, ln)

    def chain_guard(self, cnt: int) -> None:
        # stage0 typecheck 对左深链（1+1+...）有 800 层上限（见 cpp-final:src/typecheck/expr.cpp）；
        # 自举 parser 在左结合链构造时按同一上限报同一句诊断，避免递归下降 typecheck
        # 在超深链上爆栈后只剩 traceback（对拍口径：首个 error 行号必须可对齐）。
        _Parser_chain_guard(self, cnt)

    def mk_unary(self, op: str, operand: Node, ln: int) -> Node:
        return _Parser_mk_unary(self, op, operand, ln)

    def parse_factor(self) -> Node:
        return _Parser_parse_factor(self)

    def parse_power(self) -> Node:
        return _Parser_parse_power(self)

    def parse_await(self) -> Node:
        return _Parser_parse_await(self)

    def parse_primary(self) -> Node:
        return _Parser_parse_primary(self)

    def parse_atom(self) -> Node:
        # P0：表达式行号元数据。stage0 的 Expr 节点带 token 行号（syntax/
        # expr_atom.cpp：int ln = cur().line 后建节点），lower 的 expr(e) 用它
        # 改写 cur_line。原子节点的行号 = 该原子首个 token 的行（多行 list/多行
        # 括号表达式里元素各按自己所在行标注）。子节点已有行号时不覆盖（括号
        # 表达式保留内部节点的行）。
        return _Parser_parse_atom(self)

    def parse_atom_impl(self) -> Node:
        return _Parser_parse_atom_impl(self)

    def at_yield_end(self) -> bool:
        return _Parser_at_yield_end(self)

    def parse_paren(self) -> Node:
        return _Parser_parse_paren(self)

    def parse_list_or_comp(self) -> Node:
        return _Parser_parse_list_or_comp(self)

    def parse_dict_or_set(self) -> Node:
        return _Parser_parse_dict_or_set(self)

    def parse_comp_for(self) -> Node:
        return _Parser_parse_comp_for(self)

    def parse_target(self) -> Node:
        return _Parser_parse_target(self)

    def parse_target_list(self) -> Node:
        return _Parser_parse_target_list(self)

    def parse_annotation_expr(self) -> Node:
        return _Parser_parse_annotation_expr(self)

    def maybe_func_arrow(self, e: Node) -> Node:
        return _Parser_maybe_func_arrow(self, e)

    def parse_fstring_values(self, tok: Tok) -> list[Node]:
        return _Parser_parse_fstring_values(self, tok)

    def parse_fstring_expr(self) -> Node:
        return _Parser_parse_fstring_expr(self)

    def parse_subscript_slice(self) -> Node:
        return _Parser_parse_subscript_slice(self)

    def looks_like_genexp(self) -> bool:
        return _Parser_looks_like_genexp(self)

