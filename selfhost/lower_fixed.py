# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：lower_fixed.py —— R63 B02：定宽整数（i8/i16/i32/u8/u16/u32/u64）的类型
# 提升/宽度助手（stage0 common/type.h int_promote 与 is_int_kind 的逐条移植）。
# 顺序契约：lower_io.py → lower_fixed.py（各 harness 用显式文件列表按序 cat，禁止 glob 排序）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由 stage0 编译（见 selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──
def is_fixed_wide_ty(t: str) -> int:
    # 定宽整数类型文本（i64 的 stage0 类型名是 int，故不在表内）。
    if t == "i8" or t == "i16" or t == "i32" or t == "u8":
        return 1
    if t == "u16" or t == "u32" or t == "u64":
        return 1
    return 0

def fixed_width_of(t: str) -> int:
    # stage0 int_info_of 的宽度；int/bool 视为 64 位机器字，非整数域返回 0。
    if t == "i8" or t == "u8":
        return 8
    if t == "i16" or t == "u16":
        return 16
    if t == "i32" or t == "u32":
        return 32
    if t == IR_INT or t == "i64" or t == "u64":
        return 64
    return 0

def fixed_signed_of(t: str) -> int:
    if t == "u8" or t == "u16" or t == "u32" or t == "u64":
        return 0
    return 1

def int_promote_ty(lt: str, rt: str) -> str:
    # stage0 common/type.h int_promote 的整数域移植（§1.2 提升规则）：
    #   1) 取较宽宽度；2) 同宽 signed+unsigned → unsigned（C 口径）；
    #   3) bool 参与 → 对方整数类型（bool+bool → int）。
    if lt == IR_BOOL and rt == IR_BOOL:
        return IR_INT
    if lt == IR_BOOL:
        if fixed_width_of(rt) > 0:
            return rt
        return IR_INT
    if rt == IR_BOOL:
        if fixed_width_of(lt) > 0:
            return lt
        return IR_INT
    wl: int = fixed_width_of(lt)
    wr: int = fixed_width_of(rt)
    if wl == 0 or wr == 0:
        return IR_INT
    if wl > wr:
        return lt
    if wr > wl:
        return rt
    if fixed_signed_of(lt) == 0 or fixed_signed_of(rt) == 0:
        if fixed_signed_of(lt) == 0:
            return lt
        return rt
    return lt

def cast_ir_ty(cnm: str) -> str:
    # stage0 内建 cast_* 的目标类型（type_name 口径：cast_i64 → int）。
    if cnm == "cast_int" or cnm == "cast_i64":
        return IR_INT
    if cnm == "cast_i8" or cnm == "cast_i16" or cnm == "cast_i32":
        return cnm[5:len(cnm)]
    if cnm == "cast_u8" or cnm == "cast_u16" or cnm == "cast_u32" or cnm == "cast_u64":
        return cnm[5:len(cnm)]
    if cnm == "cast_big":
        return "big"
    if cnm == "cast_f64":
        return IR_FLOAT
    return ""

def gen_cast_call(m: IrMod, f: IrFn, env: Env, n: Node, cnm: str) -> int:
    # 显式转换 = 目标类型上的 convert（stage0 lower/call.cpp 的 cast_* 分支）。
    to: str = cast_ir_ty(cnm)
    if to == "":
        unsup("cast function " + cnm)
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) != 1:
        unsup("cast argument count")
    ft: str = expr_type(m, env, args[0])
    v: int = gen_expr(m, f, env, args[0])
    # R80：unknown / 显式联合源 → 定宽整数目标不是机器字直通。stage0
    # convert_to 对 Unknown→定宽 走到末尾的通用 Convert（按目标宽度截断 +
    # 零/符号扩展），对 Unknown→int 走 AnyToI64。coerce 的 unknown 分支先返回
    # 原值（它是为 int/bool 的无指令直通写的），这里按 stage0 口径补齐。
    fu: str = ft
    if ty_union_domain(fu) == 1:
        fu = "unknown"
    if fu == "unknown":
        if is_fixed_wide_ty(to) == 1:
            return fn_def(m, f, to, "convert " + vs(v))
        if to == IR_INT:
            return e_call_rt(m, f, "pa_any_to_i64", IR_INT, [v])
    return coerce(m, f, v, ft, to)
