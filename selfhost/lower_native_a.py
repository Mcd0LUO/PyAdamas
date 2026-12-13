# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：lower_native_a.py —— R74 从 lower_native.py 尾段切出（原行 1191-1204：
# deque/range 长度与 rng-首参成员余项；纯文本切片，<=1200 行硬限）。
# 顺序契约：lower_native.py → lower_native_a.py → lower_native2.py（各 harness 用显式文件列表按序 cat，禁止 glob 排序）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由 stage0 编译（见 selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──
        if len(args) != 0:
            unsup("deque.copy 实参数")
        recv8: int = gen_expr(m, f, env, fn0.kids[0])
        v8: int = e_call_rt(m, f, "pa_deque_copy", "collections.deque", [recv8])
        rc_temp_push_borrowed(m, f, v8)
        return v8
    unsup("原生模块类 collections.deque 没有方法 " + attr)
    return -1
def seq_len_gen(m: IrMod, f: IrFn, env: Env, an: Node, ty: str) -> int:
    # len(range)/len(deque) 的 rt 直调（stage0 builtin_seq）。
    v: int = gen_expr(m, f, env, an)
    if ty == "collections.deque":
        return e_call_rt(m, f, "pa_deque_len", IR_INT, [v])
    return e_call_rt(m, f, "pa_range_len", IR_INT, [v])


def mod_scan_extra(st: Node, i: int, mod: str, name: str) -> int:
    if mod != "sys" and mod != "json":
        return 0
    bind: str = name
    if i < len(st.imp_names):
        bind = st.imp_names[i]
    if mod == "sys" and name == "argv":
        mod_glob_add(bind, "list[str]")
        return 1
    if mod != "json" or (name != "parse" and name != "stringify"):
        return 0
    mod_glob_add(bind, "func(str) -> unknown" if name == "parse" else "func(unknown) -> str")
    MOD_IMP_FN_N.append(bind)
    MOD_IMP_FN_M.append(mod)
    MOD_IMP_FN_F.append(name)
    return 1

# ── R80：re.findall 的捕获组口径（stage0 common/re_groups.h + import_native.cpp）──
# stage0 对**字面量模式**数捕获组：>=2 组时类型是 list[tuple[str, ...]]（CPython
# 语义），运行期入口改发 pa_re_findall_groups_str；0/1 组保持 list[str] /
# pa_re_findall_str。不是字面量（变量/f-string，group_count<0）保持旧口径。
def re_pattern_groups(s: str) -> int:
    # re_groups.h re_pattern_groups 的逐字复刻：转义、字符类、非捕获/断言/命名组。
    groups: int = 0
    i: int = 0
    n: int = len(s)
    while i < n:
        c: str = s[i]
        if c == chr(92):
            i += 2
            continue
        if c == "[":
            i += 1
            if i < n and s[i] == "^":
                i += 1
            if i < n and s[i] == "]":
                i += 1
            while i < n and s[i] != "]":
                if s[i] == chr(92):
                    i += 1
                i += 1
            i += 1
            continue
        if c == "(":
            if i + 1 < n and s[i + 1] == "?":
                # (?P<name>...) 是捕获组；(?P=name) 反向引用不是。
                if i + 3 < n and s[i + 2] == "P" and s[i + 3] == "<":
                    groups += 1
            else:
                groups += 1
        i += 1
    return groups

def re_lit_group_count(n: Node) -> int:
    # 只有字符串字面量能静态数组（stage0 re_literal_group_count）。
    if n.kind != "LEAF" or n.head[0:9] != "Constant(":
        return -1
    inner: str = const_inner(n.head)
    if len(inner) < 2:
        return -1
    q: str = inner[0]
    if q != chr(34) and q != chr(39):
        return -1
    body: str = inner[1:len(inner) - 1]
    return re_pattern_groups(decode_str_inner(body))

def re_findall_ret_ty(m: IrMod, env: Env, n: Node) -> str:
    # 与 stage0 typecheck/call_forms.cpp 同口径的返回类型文本。
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) == 0:
        return "list[str]"
    ng: int = re_lit_group_count(args[0])
    if ng < 2:
        return "list[str]"
    rt: str = "list[tuple["
    k: int = 0
    while k < ng:
        if k > 0:
            rt += ", "
        rt += "str"
        k += 1
    return rt + "]]"
