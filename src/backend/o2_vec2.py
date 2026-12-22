# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：asm_o2_vec2.py —— M4 新增段：-O2 向量化模板 E（asm_o2_vec.py 的续段）。
# 模板 E：原地 map + 循环不变量下标广播（augassign_subscript_nested 的内层 j 循环形态）：
# 体块恰 17 条（load.slot R/j / bin.add(j,C) / index.get R[j+C] / load.slot AL /
# index.get AL[D] / load.slot BL / load.slot j / index.get BL[j] / bin.mul /
# bin.add / load.slot R / index.set R[j+C] / load.slot j / bin.add(j,1) /
# store.slot j / jump），cond 块 3 条。SSE2 2-lane only（coef==0 访问 → 无 AVX2，
# 无归约 → 无水平求和，只消耗 tail/vec 两个标签）。
# 顺序契约：asm_o2_append.py → asm_o2_vec.py → asm_o2_vec2.py → asm_emit_alu.py。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由仓库种子/上一代编译器编译（见 git show selfhost-r89:selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──



# ── 模板 E（M4）：原地 map + 循环不变量下标广播 ──
# stage0 形态（augassign_subscript_nested 内层 j 循环；外层 i 被常量展开成
# 常量后折进仿射 off）：while 形状体块恰 17 条
#   load.slot R / load.slot j / bin.add(j,const C) / index.get R[j+C] /
#   load.slot AL / index.get AL[const D] / load.slot BL / load.slot j /
#   index.get BL[j] / bin.mul(AL_v,BL_v) / bin.add(R_v,mul) /
#   load.slot R / index.set R[j+C] = add / load.slot j / bin.add(j,1) /
#   store.slot j / jump(cond)。
# cond 块恰 3 条 load.slot(j) / cmp.lt(j,n) / branch(body,end)。
# R 同键原地读写（同 coef/off、读在写前 → 逐 lane 自更新）；AL 是 coef==0
# 的不变量下标（广播装载）。AVX2/AVX-512 段整段零字节（coef==0 访问 →
# avx_int=false；尾快路径因 map 写缺 SCATMP 关闭），只发 SSE2 2-lane。
# 发射逐字节复刻 stage0：kind 守卫（3 list，std::map 键 "s<槽>" 字节序，
# VGuardProv 缓存 %r10/%r11 cap=2）、仿射守卫（R/BL 上界：n 立即数就折成
# cmpq $imm,len；AL 是 coef==0 一次性区间守卫）、基址 data 常驻
# %rdi/%rdx/%rcx（bases 顺序 = 访问序 R/AL/BL）、别名判等守卫（lists 序）、
# 体（movupd 装载 / movsd+movlhps 广播 / movupd / int 乘重建 / paddq /
# movupd 写回）。寄存器按规划器确定性推出：SEQ1=xmm0 / SEQ2=xmm1 /
# Load dst 依序 xmm2/xmm3/xmm4；无归约/无 JVEC/无 GSCR。

def vec_str2_less(a: str, b: str) -> bool:
    # std::map<std::string> 的字节序比较（模板 E 的 list 键 "s<槽号>"）。
    n: int = len(a)
    if len(b) < n:
        n = len(b)
    i: int = 0
    while i < n:
        ca: int = ord(a[i])
        cb: int = ord(b[i])
        if ca < cb:
            return True
        if cb < ca:
            return False
        i += 1
    return len(a) < len(b)


def vec_prov_load2(st: EmitState, src: str, keys: list[str]) -> str:
    # stage0 VGuardProv.prov_load：内存操作数最多缓存 2 个（%r10/%r11，按装载
    # 序 find），寄存器操作数与第 3 个起的内存操作数都走 %rax 直装。
    if not src:
        return "%rax"
    if src[0] == "%":
        emit2(st, "movq", src, "%rax")
        return "%rax"
    if keys[0] == src:
        return "%r10"
    if keys[1] == src:
        return "%r11"
    if len(keys[0]) == 0:
        emit2(st, "movq", src, "%r10")
        keys[0] = src
        return "%r10"
    if len(keys[1]) == 0:
        emit2(st, "movq", src, "%r11")
        keys[1] = src
        return "%r11"
    emit2(st, "movq", src, "%rax")
    return "%rax"


def vec_e_nfold(n_op: str, coef: int, off: int) -> list[int]:
    # stage0 vect_guard_n_const 的窄口径：返回 [kind, value]；kind 0=不折、
    # 1=折成常量、2=编译期必溢出（无条件跳标量尾）。
    out: list[int] = [0, 0]
    if len(n_op) == 0 or n_op[0] != "$":
        return out
    n: int = int(n_op[1:])
    if n < -2147483648 or n > 2147483647:
        return out
    # 本模板的调用面固定 coef==1、n 是 int32 立即数、off<=2^24 → 中间值必在
    # int64 内，无需 128 位溢出判（pa 子集也没有）；只按 stage0 口径要求结果
    # 仍能用 movq 立即数编码。
    v: int = n + off - coef
    if v < -2147483648 or v > 2147483647:
        return out
    out[0] = 1
    out[1] = v
    return out


def vec_e_affine_guard(st: EmitState, list_mop: str, coef: int, off: int,
                       n_op: str, tail: str, keys: list[str]) -> None:
    # stage0 vect_affine_guard 的子集：inv==kNoReg、coef∈{0,1}、off>=0。
    if coef == 0:
        # vect_affine_guard_c0（opt 路径）：off < len。
        orr: str = vec_prov_load2(st, list_mop, keys)
        emit2(st, "cmpq", "$" + str(off), "0(" + orr + ")")
        emit1(st, "jle", tail)
        return
    nf: list[int] = vec_e_nfold(n_op, coef, off)
    if nf[0] == 2:
        emit1(st, "jmp", tail)
        return
    if nf[0] == 1:
        orr = vec_prov_load2(st, list_mop, keys)
        emit2(st, "cmpq", "$" + str(nf[1]), "0(" + orr + ")")
        emit1(st, "jle", tail)
        return
    emit2(st, "movq", n_op, "%rcx")
    if coef != 1:
        emit2(st, "imulq", "$" + str(coef), "%rcx")
        emit(st, "jo " + tail)
    if off != coef:
        emit2(st, "addq", "$" + str(off - coef), "%rcx")
        emit(st, "jo " + tail)
    orr = vec_prov_load2(st, list_mop, keys)
    emit2(st, "movq", "0(" + orr + ")", "%rdx")
    emit2(st, "cmpq", "%rcx", "%rdx")
    emit1(st, "jle", tail)


def vec_e_emit(st: EmitState, f: Func, cond_bi: int, jm: str, n_op: str,
               r_off: int, al_off: int, bl_off: int,
               bm: list[str], km: list[str], am: list[str]) -> None:
    # 标签：tail/vec 之外还要消耗 1 个 vect4f（stage0 try_loop 在 avx_int==false
    # 的 else 分支里无条件先分配 f4_entry，avx512f/avx2f 对 int 循环零字节拒绝
    # → 该标签只占编号不发射）。tf 关闭，无其它标签。
    tail: str = fresh_label(st, "vecttail")
    vec: str = fresh_label(st, "vectvec")
    a4f: str = fresh_label(st, "vect4f")
    keys: list[str] = ["", ""]
    emit(st, "\t# VECT generic loop (PYADAMAS_VECT): SSE2 2-lane map/reduction")
    emit2(st, "leaq", "1(" + jm + ")", "%rax")
    emit2(st, "cmpq", n_op, "%rax")
    emit1(st, "jge", tail)
    emit2(st, "testq", jm, jm)
    emit1(st, "js", tail)
    # 每 list：kind==0（lists 序 = std::map 键字节序）。
    i: int = 0
    while i < 3:
        orr: str = vec_prov_load2(st, km[i], keys)
        emit2(st, "cmpq", "$0", "24(" + orr + ")")
        emit1(st, "jne", tail)
        i += 1
    # 仿射守卫：bases 序 = 访问序 R / AL / BL。
    vec_e_affine_guard(st, bm[0], 1, r_off, n_op, tail, keys)
    vec_e_affine_guard(st, bm[1], 0, al_off, n_op, tail, keys)
    vec_e_affine_guard(st, bm[2], 1, bl_off, n_op, tail, keys)
    # 基址常驻：gpr_pool[0..2] = %rdi/%rdx/%rcx（bases 序）。
    orr = vec_prov_load2(st, bm[0], keys)
    emit2(st, "movq", "16(" + orr + ")", "%rdi")
    orr = vec_prov_load2(st, bm[1], keys)
    emit2(st, "movq", "16(" + orr + ")", "%rdx")
    orr = vec_prov_load2(st, bm[2], keys)
    emit2(st, "movq", "16(" + orr + ")", "%rcx")
    # 别名守卫：lists 序两两判等（相等 → 标量）。
    i = 0
    while i < 3:
        a: str = vec_prov_load2(st, am[i * 2], keys)
        emit2(st, "cmpq", am[i * 2 + 1], a)
        emit1(st, "je", tail)
        i += 1
    # ── SSE2 2-lane 循环体 ──
    emit(st, vec + ":")
    emit2(st, "movupd", str(r_off * 8) + "(%rdi," + jm + ",8)", "%xmm2")
    emit2(st, "movsd", str(al_off * 8) + "(%rdx)", "%xmm3")
    emit2(st, "movlhps", "%xmm3", "%xmm3")
    emit2(st, "movupd", str(bl_off * 8) + "(%rcx," + jm + ",8)", "%xmm4")
    emit2(st, "movapd", "%xmm4", "%xmm0")
    emit2(st, "psrlq", "$32", "%xmm0")
    emit2(st, "pmuludq", "%xmm3", "%xmm0")
    emit2(st, "movapd", "%xmm3", "%xmm1")
    emit2(st, "psrlq", "$32", "%xmm1")
    emit2(st, "pmuludq", "%xmm4", "%xmm1")
    emit2(st, "paddq", "%xmm1", "%xmm0")
    emit2(st, "psllq", "$32", "%xmm0")
    emit2(st, "pmuludq", "%xmm4", "%xmm3")
    emit2(st, "paddq", "%xmm0", "%xmm3")
    emit2(st, "paddq", "%xmm3", "%xmm2")
    emit2(st, "movupd", "%xmm2", str(r_off * 8) + "(%rdi," + jm + ",8)")
    emit2(st, "addq", "$2", jm)
    emit2(st, "leaq", "1(" + jm + ")", "%rax")
    emit2(st, "cmpq", n_op, "%rax")
    emit1(st, "jl", vec)
    emit1(st, "jmp", block_label(f.idx, cond_bi))
    emit(st, tail + ":")


# ── 模板 F（M4）：双 list 点积归约（SSE2 2-lane + AVX2 4-lane unroll4 +
# AVX-512 8-lane 三段）──
# stage0 形态（for_zip 的 dot/enumerate 内联形）：while 形状体块恰 15 条
#   load.slot j / index.get A[j] / index.get B[j] / store.slot t1 / store.slot t2 /
#   load.slot acc / load.slot t1 / load.slot t2 / bin.mul(t1,t2) /
#   bin.add(acc,mul) / store.slot acc / load.slot j / bin.add(j,1) /
#   store.slot j / jump(cond)；
# cond 块恰 3 条 load.slot(j) / cmp.lt(j,n) / branch(body,end)。
# 两个 list 键都来自跨块值/循环外 list.new（coef=1/off=0）；t1/t2 是体局部
# 临时槽（单写、读在写后、循环外无读）；acc 是 int 归约槽。AVX2 段因归纳变量
# 不参与算术（need_j=false）而启用 4 组多累加器展开（额外 ymm5/ymm6/ymm8）。
# 发射逐字节复刻 stage0：kind 守卫 ×2、仿射守卫 ×2、基址 data 常驻
# %rdi/%rdx、别名判等守卫、acc 前值装载 %xmm7；9 个 fresh label 按 stage0 分配
# 序 tail/vec/4e/8/exit512/exit/4/4u/fold。寄存器按规划器确定性推出：
#   SEQ1=xmm0 / SEQ2=xmm1（has_int_mul）、IACC=xmm7、HSCR=xmm2、
#   Load dst=xmm3/xmm4、Mul dst=xmm3；AVX2 展开额外累加器 xmm5/xmm6/xmm8。

def vec_f_emit(st: EmitState, f: Func, cond_bi: int, jm: str, n_op: str, am: str,
               bm: list[str], km: list[str], prov: list[str]) -> None:
    tail: str = fresh_label(st, "vecttail")
    vec: str = fresh_label(st, "vectvec")
    a4e: str = fresh_label(st, "vect4e")
    l8: str = fresh_label(st, "vect8")
    exit512: str = fresh_label(st, "vectexit512")
    vexit: str = fresh_label(st, "vectexit")
    l4: str = fresh_label(st, "vect4")
    l4u: str = fresh_label(st, "vect4u")
    lfold: str = fresh_label(st, "vectfold")
    emit(st, "\t# VECT generic loop (PYADAMAS_VECT): SSE2 2-lane map/reduction")
    emit2(st, "leaq", "1(" + jm + ")", "%rax")
    emit2(st, "cmpq", n_op, "%rax")
    emit1(st, "jge", tail)
    emit2(st, "testq", jm, jm)
    emit1(st, "js", tail)
    i: int = 0
    while i < 2:
        orr: str = vec_prov_load2(st, km[i], prov)
        emit2(st, "cmpq", "$0", "24(" + orr + ")")
        emit1(st, "jne", tail)
        i += 1
    vec_e_affine_guard(st, bm[0], 1, 0, n_op, tail, prov)
    vec_e_affine_guard(st, bm[1], 1, 0, n_op, tail, prov)
    orr = vec_prov_load2(st, bm[0], prov)
    emit2(st, "movq", "16(" + orr + ")", "%rdi")
    orr = vec_prov_load2(st, bm[1], prov)
    emit2(st, "movq", "16(" + orr + ")", "%rdx")
    orr = vec_prov_load2(st, km[0], prov)
    emit2(st, "cmpq", km[1], orr)
    emit1(st, "je", tail)
    emit2(st, "movq", am, "%xmm7")
    # ── AVX-512 8-lane（运行时派发；失败/无 AVX512 → 4e 入口）──
    emit(st, "\t# VECT AVX512 8-lane: int map/reduction, 运行时派发 pa_cpu_avx512")
    emit2(st, "cmpl", "$0", "pa_cpu_avx512(%rip)")
    emit1(st, "je", a4e)
    emit2(st, "leaq", "7(" + jm + ")", "%rax")
    emit2(st, "cmpq", n_op, "%rax")
    emit1(st, "jge", a4e)
    emit(st, "\tvpxorq %ymm2, %ymm2, %ymm2")
    emit(st, "\tvinserti128 $1, %xmm2, %ymm7, %ymm7")
    emit(st, "\tvinserti64x4 $1, %ymm2, %zmm7, %zmm7")
    emit(st, l8 + ":")
    emit2(st, "vmovupd", "0(%rdi," + jm + ",8)", "%zmm3")
    emit2(st, "vmovupd", "0(%rdx," + jm + ",8)", "%zmm4")
    emit(st, "\tvmovdqa64 %zmm4, %zmm0")
    emit(st, "\tvpsrlq $32, %zmm0, %zmm0")
    emit(st, "\tvpmuludq %zmm3, %zmm0, %zmm0")
    emit(st, "\tvmovdqa64 %zmm3, %zmm1")
    emit(st, "\tvpsrlq $32, %zmm1, %zmm1")
    emit(st, "\tvpmuludq %zmm4, %zmm1, %zmm1")
    emit(st, "\tvpaddq %zmm1, %zmm0, %zmm0")
    emit(st, "\tvpsllq $32, %zmm0, %zmm0")
    emit(st, "\tvpmuludq %zmm4, %zmm3, %zmm3")
    emit(st, "\tvpaddq %zmm0, %zmm3, %zmm3")
    emit(st, "\tvpaddq %zmm3, %zmm7, %zmm7")
    emit2(st, "addq", "$8", jm)
    emit2(st, "leaq", "7(" + jm + ")", "%rax")
    emit2(st, "cmpq", n_op, "%rax")
    emit1(st, "jl", l8)
    emit(st, "\tvextracti64x4 $1, %zmm7, %ymm2")
    emit(st, "\tvpaddq %ymm2, %ymm7, %ymm7")
    emit(st, "\tvextracti128 $1, %ymm7, %xmm2")
    emit(st, "\tvpaddq %xmm2, %xmm7, %xmm7")
    emit(st, "\tvzeroupper")
    emit1(st, "jmp", exit512)
    # ── AVX2 4-lane（4 组多累加器展开 + 收尾单组；无 AVX2 → SSE2 入口）──
    emit(st, a4e + ":")
    emit(st, "\t# VECT AVX2 4-lane: int map/reduction, 运行时派发 pa_cpu_avx2")
    emit2(st, "cmpl", "$0", "pa_cpu_avx2(%rip)")
    emit1(st, "je", vec)
    emit2(st, "leaq", "3(" + jm + ")", "%rax")
    emit2(st, "cmpq", n_op, "%rax")
    emit1(st, "jge", vec)
    emit(st, "\tvpxor %xmm2, %xmm2, %xmm2")
    emit(st, "\tvinserti128 $1, %xmm2, %ymm7, %ymm7")
    emit2(st, "leaq", "15(" + jm + ")", "%rax")
    emit2(st, "cmpq", n_op, "%rax")
    emit1(st, "jge", l4)
    emit(st, "\tvpxor %xmm5, %xmm5, %xmm5")
    emit(st, "\tvpxor %xmm6, %xmm6, %xmm6")
    emit(st, "\tvpxor %xmm8, %xmm8, %xmm8")
    emit(st, l4u + ":")
    vec_f_avx2_grp(st, jm, 0, "%ymm7")
    vec_f_avx2_grp(st, jm, 32, "%ymm5")
    vec_f_avx2_grp(st, jm, 64, "%ymm6")
    vec_f_avx2_grp(st, jm, 96, "%ymm8")
    emit2(st, "addq", "$16", jm)
    emit2(st, "leaq", "15(" + jm + ")", "%rax")
    emit2(st, "cmpq", n_op, "%rax")
    emit1(st, "jl", l4u)
    emit(st, "\tvpaddq %ymm5, %ymm7, %ymm7")
    emit(st, "\tvpaddq %ymm6, %ymm7, %ymm7")
    emit(st, "\tvpaddq %ymm8, %ymm7, %ymm7")
    emit2(st, "leaq", "3(" + jm + ")", "%rax")
    emit2(st, "cmpq", n_op, "%rax")
    emit1(st, "jge", lfold)
    emit(st, l4 + ":")
    vec_f_avx2_grp(st, jm, 0, "%ymm7")
    emit2(st, "addq", "$4", jm)
    emit2(st, "leaq", "3(" + jm + ")", "%rax")
    emit2(st, "cmpq", n_op, "%rax")
    emit1(st, "jl", l4)
    emit(st, lfold + ":")
    emit(st, "\tvextracti128 $1, %ymm7, %xmm2")
    emit(st, "\tvpaddq %xmm2, %xmm7, %xmm7")
    emit(st, "\tvzeroupper")
    emit1(st, "jmp", vexit)
    # ── SSE2 2-lane 循环 + 公共出口 ──
    emit(st, vec + ":")
    emit2(st, "movupd", "0(%rdi," + jm + ",8)", "%xmm3")
    emit2(st, "movupd", "0(%rdx," + jm + ",8)", "%xmm4")
    emit2(st, "movapd", "%xmm4", "%xmm0")
    emit2(st, "psrlq", "$32", "%xmm0")
    emit2(st, "pmuludq", "%xmm3", "%xmm0")
    emit2(st, "movapd", "%xmm3", "%xmm1")
    emit2(st, "psrlq", "$32", "%xmm1")
    emit2(st, "pmuludq", "%xmm4", "%xmm1")
    emit2(st, "paddq", "%xmm1", "%xmm0")
    emit2(st, "psllq", "$32", "%xmm0")
    emit2(st, "pmuludq", "%xmm4", "%xmm3")
    emit2(st, "paddq", "%xmm0", "%xmm3")
    emit2(st, "paddq", "%xmm3", "%xmm7")
    emit2(st, "addq", "$2", jm)
    emit2(st, "leaq", "1(" + jm + ")", "%rax")
    emit2(st, "cmpq", n_op, "%rax")
    emit1(st, "jl", vec)
    emit(st, vexit + ":")
    emit(st, exit512 + ":")
    emit2(st, "movhlps", "%xmm7", "%xmm2")
    emit2(st, "paddq", "%xmm2", "%xmm7")
    emit2(st, "movq", "%xmm7", "%rax")
    emit2(st, "movq", "%rax", am)
    emit1(st, "jmp", block_label(f.idx, cond_bi))
    emit(st, tail + ":")


def vec_f_avx2_grp(st: EmitState, jm: str, disp: int, acc: str) -> None:
    # AVX2 4-lane 组体（一组 = 4 个元素的双 list 乘 + 归约到该组累加器）。
    d: str = str(disp)
    emit2(st, "vmovupd", d + "(%rdi," + jm + ",8)", "%ymm3")
    emit2(st, "vmovupd", d + "(%rdx," + jm + ",8)", "%ymm4")
    emit(st, "\tvmovdqa %ymm4, %ymm0")
    emit(st, "\tvpsrlq $32, %ymm0, %ymm0")
    emit(st, "\tvpmuludq %ymm3, %ymm0, %ymm0")
    emit(st, "\tvmovdqa %ymm3, %ymm1")
    emit(st, "\tvpsrlq $32, %ymm1, %ymm1")
    emit(st, "\tvpmuludq %ymm4, %ymm1, %ymm1")
    emit(st, "\tvpaddq %ymm1, %ymm0, %ymm0")
    emit(st, "\tvpsllq $32, %ymm0, %ymm0")
    emit(st, "\tvpmuludq %ymm4, %ymm3, %ymm3")
    emit(st, "\tvpaddq %ymm0, %ymm3, %ymm3")
    emit(st, "\tvpaddq %ymm3, " + acc + ", " + acc)


def o2_vec_try_f(st: EmitState, m: Module, f: Func, b: Block, bi: int) -> bool:
    # 返回 1 = 已发射向量前奏 + tail 标签；0 = 零字节。
    if not vec_c_func_gate_ok(m, f):
        return False
    ins: list[Inst] = b.insts
    if len(ins) != 15:
        return False
    if ins[0].op != "load.slot" or ins[1].op != "index.get" or ins[2].op != "index.get":
        return False
    if ins[3].op != "store.slot" or ins[4].op != "store.slot":
        return False
    if ins[5].op != "load.slot" or ins[6].op != "load.slot" or ins[7].op != "load.slot":
        return False
    if ins[8].op != "bin.mul" or ins[9].op != "bin.add":
        return False
    if ins[10].op != "store.slot" or ins[11].op != "load.slot":
        return False
    if ins[12].op != "bin.add" or ins[13].op != "store.slot" or ins[14].op != "jump":
        return False
    if len(ins[1].uses) != 2 or len(ins[2].uses) != 2:
        return False
    if len(ins[8].uses) != 2 or len(ins[9].uses) != 2 or len(ins[12].uses) != 2:
        return False
    if len(ins[3].uses) != 1 or len(ins[4].uses) != 1 or len(ins[10].uses) != 1:
        return False
    if len(ins[13].uses) != 1:
        return False
    j_slot: int = ins[0].sidx
    t1: int = ins[3].sidx
    t2: int = ins[4].sidx
    acc_slot: int = ins[5].sidx
    if j_slot < 0 or t1 < 0 or t2 < 0 or acc_slot < 0:
        return False
    if j_slot >= f.n_named or t1 >= f.n_named or t2 >= f.n_named or acc_slot >= f.n_named:
        return False
    if j_slot == t1 or j_slot == t2 or t1 == t2:
        return False
    if acc_slot == j_slot or acc_slot == t1 or acc_slot == t2:
        return False
    if ins[1].uses[1] != ins[0].dst or ins[2].uses[1] != ins[0].dst:
        return False
    if ins[3].uses[0] != ins[1].dst or ins[4].uses[0] != ins[2].dst:
        return False
    if ins[6].sidx != t1 or ins[7].sidx != t2:
        return False
    if ins[10].sidx != acc_slot or ins[11].sidx != j_slot or ins[13].sidx != j_slot:
        return False
    if ins[8].uses[0] != ins[6].dst or ins[8].uses[1] != ins[7].dst:
        return False
    if ins[9].uses[0] != ins[5].dst or ins[9].uses[1] != ins[8].dst:
        return False
    if ins[10].uses[0] != ins[9].dst:
        return False
    if ins[12].uses[0] != ins[11].dst:
        return False
    sp: list[int] = vec_find_def(f, ins[12].uses[1])
    if not sp:
        return False
    if f.blocks[sp[0]].insts[sp[1]].op != "const.int":
        return False
    if f.blocks[sp[0]].insts[sp[1]].ival != 1:
        return False
    if ins[13].uses[0] != ins[12].dst:
        return False
    if f.slot_ty[j_slot] != "int" or f.slot_ty[acc_slot] != "int":
        return False
    if f.slot_ty[t1] != "int" or f.slot_ty[t2] != "int":
        return False
    cond_bi: int = ins[14].tgt
    if cond_bi < 0 or cond_bi >= len(f.blocks) or cond_bi == bi:
        return False
    cins: list[Inst] = f.blocks[cond_bi].insts
    if len(cins) != 3:
        return False
    if cins[0].op != "load.slot" or cins[0].sidx != j_slot:
        return False
    if cins[1].op != "cmp.lt" or len(cins[1].uses) != 2:
        return False
    if cins[1].uses[0] != cins[0].dst:
        return False
    if cins[2].op != "branch" or len(cins[2].uses) != 1:
        return False
    if cins[2].uses[0] != cins[1].dst or cins[2].tgt != bi:
        return False
    jm: str = slot_mop(f, j_slot)
    if len(jm) == 0 or jm[0] != "%" or jm == "%rax":
        return False
    am: str = slot_mop(f, acc_slot)
    if len(am) == 0 or am[0] != "%":
        return False
    if vec_func_slot_addressed(f, j_slot):
        return False
    if vec_func_slot_addressed(f, acc_slot):
        return False
    if vec_func_slot_addressed(f, t1) or vec_func_slot_addressed(f, t2):
        return False
    sc: list[int] = vec_d_slot_scan(f, j_slot, bi, cond_bi)
    if sc[0] != 1 or sc[3] != 13:
        return False
    sc = vec_d_slot_scan(f, t1, bi, cond_bi)
    if sc[0] != 1 or sc[3] != 3 or sc[1] != 1 or sc[4] != 6 or sc[2] != 0:
        return False
    sc = vec_d_slot_scan(f, t2, bi, cond_bi)
    if sc[0] != 1 or sc[3] != 4 or sc[1] != 1 or sc[4] != 7 or sc[2] != 0:
        return False
    sc = vec_d_slot_scan(f, acc_slot, bi, cond_bi)
    if sc[0] != 1 or sc[3] != 10 or sc[1] != 1 or sc[4] != 5:
        return False
    # 两个 list：类型 list[int]、唯一确定义在循环外、键 "v<vreg>" 字节序排序。
    la: int = ins[1].uses[0]
    lb: int = ins[2].uses[0]
    if la < 0 or la >= len(f.vtypes) or lb < 0 or lb >= len(f.vtypes):
        return False
    if la == lb:
        return False
    if f.vtypes[la] != "list[int]" or f.vtypes[lb] != "list[int]":
        return False
    lpa: list[int] = vec_find_def(f, la)
    if len(lpa) == 0 or lpa[0] == bi or lpa[0] == cond_bi:
        return False
    lpb: list[int] = vec_find_def(f, lb)
    if len(lpb) == 0 or lpb[0] == bi or lpb[0] == cond_bi:
        return False
    a_mop: str = src_mop(f, st, la)
    b_mop: str = src_mop(f, st, lb)
    if len(a_mop) == 0 or len(b_mop) == 0:
        return False
    if vec_scratch_unsafe(a_mop) != 0 or vec_scratch_unsafe(b_mop) != 0:
        return False
    # n：唯一定义且在循环外；load.slot 来源在循环内不写。
    n_v: int = cins[1].uses[1]
    np2: list[int] = vec_find_def(f, n_v)
    if not np2:
        return False
    if np2[0] == bi or np2[0] == cond_bi:
        return False
    nd: Inst = f.blocks[np2[0]].insts[np2[1]]
    if nd.op == "load.slot":
        if vec_block_stores_slot(f, bi, nd.sidx):
            return False
        if vec_block_stores_slot(f, cond_bi, nd.sidx):
            return False
    n_op: str = src_mop(f, st, n_v)
    if vec_scratch_unsafe(n_op) != 0:
        return False
    # lists 序 = std::map 键 "v<vreg>" 字节序；bases 序 = 访问序 A/B。
    ks: list[str] = ["v" + str(la), "v" + str(lb)]
    ms: list[str] = [a_mop, b_mop]
    if vec_str2_less(ks[1], ks[0]):
        ks[0] = "v" + str(lb)
        ks[1] = "v" + str(la)
        ms[0] = b_mop
        ms[1] = a_mop
    bm: list[str] = [a_mop, b_mop]
    prov: list[str] = ["", ""]
    vec_f_emit(st, f, cond_bi, jm, n_op, am, bm, ms, prov)
    return True


def o2_vec_try_e(st: EmitState, m: Module, f: Func, b: Block, bi: int) -> bool:
    # 返回 1 = 已发射向量前奏 + tail 标签；0 = 零字节。
    if not vec_c_func_gate_ok(m, f):
        return False
    ins: list[Inst] = b.insts
    if len(ins) != 17:
        return False
    if ins[0].op != "load.slot" or ins[1].op != "load.slot":
        return False
    if ins[2].op != "bin.add" or ins[3].op != "index.get":
        return False
    if ins[4].op != "load.slot" or ins[5].op != "index.get":
        return False
    if ins[6].op != "load.slot" or ins[7].op != "load.slot":
        return False
    if ins[8].op != "index.get" or ins[9].op != "bin.mul":
        return False
    if ins[10].op != "bin.add" or ins[11].op != "load.slot":
        return False
    if ins[12].op != "index.set" or ins[13].op != "load.slot":
        return False
    if ins[14].op != "bin.add" or ins[15].op != "store.slot" or ins[16].op != "jump":
        return False
    if len(ins[2].uses) != 2 or len(ins[9].uses) != 2 or len(ins[10].uses) != 2:
        return False
    if len(ins[14].uses) != 2 or len(ins[15].uses) != 1:
        return False
    if len(ins[3].uses) != 2 or len(ins[5].uses) != 2 or len(ins[8].uses) != 2:
        return False
    if len(ins[12].uses) != 3:
        return False
    r_slot: int = ins[0].sidx
    j_slot: int = ins[1].sidx
    if ins[7].sidx != j_slot or ins[13].sidx != j_slot or ins[15].sidx != j_slot:
        return False
    if ins[11].sidx != r_slot:
        return False
    if ins[4].sidx < 0 or ins[6].sidx < 0:
        return False
    if j_slot < 0 or j_slot >= f.n_named:
        return False
    if r_slot < 0 or r_slot >= f.n_named:
        return False
    al_slot: int = ins[4].sidx
    bl_slot: int = ins[6].sidx
    if al_slot >= f.n_named or bl_slot >= f.n_named:
        return False
    if r_slot == al_slot or r_slot == bl_slot or al_slot == bl_slot:
        return False
    if al_slot == j_slot or bl_slot == j_slot:
        return False
    if f.slot_ty[j_slot] != "int":
        return False
    # 索引式：j + const C（C>=0）与 AL 的 const D（D>=0），increment const 1。
    c_v: int = -1
    if ins[2].uses[1] == ins[1].dst:
        c_v = ins[2].uses[0]
    elif ins[2].uses[0] == ins[1].dst:
        c_v = ins[2].uses[1]
    else:
        return False
    cp: list[int] = vec_find_def(f, c_v)
    if not cp:
        return False
    cd: Inst = f.blocks[cp[0]].insts[cp[1]]
    if cd.op != "const.int" or cd.ival < 0:
        return False
    if cd.ival > 16777216:
        return False
    r_off: int = cd.ival
    if ins[3].uses[1] != ins[2].dst or ins[12].uses[1] != ins[2].dst:
        return False
    if ins[3].uses[0] != ins[0].dst or ins[12].uses[0] != ins[11].dst:
        return False
    dp: list[int] = vec_find_def(f, ins[5].uses[1])
    if not dp:
        return False
    dd: Inst = f.blocks[dp[0]].insts[dp[1]]
    if dd.op != "const.int" or dd.ival < 0:
        return False
    if dd.ival > 16777216:
        return False
    al_off: int = dd.ival
    if ins[7].dst != ins[8].uses[1]:
        return False
    if ins[9].uses[0] != ins[5].dst or ins[9].uses[1] != ins[8].dst:
        return False
    if ins[10].uses[0] != ins[3].dst or ins[10].uses[1] != ins[9].dst:
        return False
    if ins[12].uses[2] != ins[10].dst:
        return False
    if ins[14].uses[0] != ins[13].dst:
        return False
    sp: list[int] = vec_find_def(f, ins[14].uses[1])
    if not sp:
        return False
    if f.blocks[sp[0]].insts[sp[1]].op != "const.int":
        return False
    if f.blocks[sp[0]].insts[sp[1]].ival != 1:
        return False
    if ins[15].uses[0] != ins[14].dst:
        return False
    # 三个 list 的 vreg 类型必须 list[int]。
    if ins[3].uses[0] < 0 or ins[3].uses[0] >= len(f.vtypes):
        return False
    if ins[5].uses[0] < 0 or ins[5].uses[0] >= len(f.vtypes):
        return False
    if ins[8].uses[0] < 0 or ins[8].uses[0] >= len(f.vtypes):
        return False
    if f.vtypes[ins[3].uses[0]] != "list[int]":
        return False
    if f.vtypes[ins[5].uses[0]] != "list[int]":
        return False
    if f.vtypes[ins[8].uses[0]] != "list[int]":
        return False
    # 每个 list 键都必须来自本体内 load.slot（键 "s<槽>"；stage0 list_key）。
    if ins[3].uses[0] < 0 or ins[11].dst < 0:
        return False
    ldp: list[int] = vec_find_def(f, ins[3].uses[0])
    if len(ldp) == 0:
        return False
    if ldp[0] != bi or f.blocks[ldp[0]].insts[ldp[1]].op != "load.slot":
        return False
    if f.blocks[ldp[0]].insts[ldp[1]].sidx != r_slot:
        return False
    ldp = vec_find_def(f, ins[11].dst)
    if len(ldp) == 0:
        return False
    if ldp[0] != bi or f.blocks[ldp[0]].insts[ldp[1]].op != "load.slot":
        return False
    if f.blocks[ldp[0]].insts[ldp[1]].sidx != r_slot:
        return False
    ldp = vec_find_def(f, ins[5].uses[0])
    if len(ldp) == 0:
        return False
    if ldp[0] != bi or f.blocks[ldp[0]].insts[ldp[1]].op != "load.slot":
        return False
    if f.blocks[ldp[0]].insts[ldp[1]].sidx != al_slot:
        return False
    ldp = vec_find_def(f, ins[8].uses[0])
    if len(ldp) == 0:
        return False
    if ldp[0] != bi or f.blocks[ldp[0]].insts[ldp[1]].op != "load.slot":
        return False
    if f.blocks[ldp[0]].insts[ldp[1]].sidx != bl_slot:
        return False
    # 循环内 list 槽无写、不取地址（list_base_ok：writers==0 + unaddressed）。
    if vec_d_slot_scan(f, r_slot, bi, -1)[0] != 0:
        return False
    if vec_d_slot_scan(f, al_slot, bi, -1)[0] != 0:
        return False
    if vec_d_slot_scan(f, bl_slot, bi, -1)[0] != 0:
        return False
    if vec_func_slot_addressed(f, r_slot):
        return False
    if vec_func_slot_addressed(f, al_slot):
        return False
    if vec_func_slot_addressed(f, bl_slot):
        return False
    jm: str = slot_mop(f, j_slot)
    if len(jm) == 0 or jm[0] != "%" or jm == "%rax":
        return False
    if vec_func_slot_addressed(f, j_slot):
        return False
    cond_bi: int = ins[16].tgt
    if cond_bi < 0 or cond_bi >= len(f.blocks) or cond_bi == bi:
        return False
    cins: list[Inst] = f.blocks[cond_bi].insts
    if len(cins) != 3:
        return False
    if cins[0].op != "load.slot" or cins[0].sidx != j_slot:
        return False
    if cins[1].op != "cmp.lt" or len(cins[1].uses) != 2:
        return False
    if cins[1].uses[0] != cins[0].dst:
        return False
    if cins[2].op != "branch" or len(cins[2].uses) != 1:
        return False
    if cins[2].uses[0] != cins[1].dst or cins[2].tgt != bi:
        return False
    # while 形状：体块内 j 单写（第 15 条）。
    sc: list[int] = vec_d_slot_scan(f, j_slot, bi, cond_bi)
    if sc[0] != 1 or sc[3] != 15:
        return False
    # n：唯一定义且在循环外；load.slot 来源在循环内不写。
    n_v: int = cins[1].uses[1]
    np2: list[int] = vec_find_def(f, n_v)
    if not np2:
        return False
    if np2[0] == bi or np2[0] == cond_bi:
        return False
    nd: Inst = f.blocks[np2[0]].insts[np2[1]]
    if nd.op == "load.slot":
        if vec_block_stores_slot(f, bi, nd.sidx):
            return False
        if vec_block_stores_slot(f, cond_bi, nd.sidx):
            return False
    n_op: str = src_mop(f, st, n_v)
    if vec_scratch_unsafe(n_op) != 0:
        return False
    # 基址/守卫/别名用的槽 home 操作数（in-body load.slot → slot_mop）。
    r_mop: str = slot_mop(f, r_slot)
    al_mop: str = slot_mop(f, al_slot)
    bl_mop: str = slot_mop(f, bl_slot)
    if vec_scratch_unsafe(r_mop) != 0:
        return False
    if vec_scratch_unsafe(al_mop) != 0:
        return False
    if vec_scratch_unsafe(bl_mop) != 0:
        return False
    # lists 序 = std::map 键字节序（键 "s<槽>"）。
    ks: list[str] = ["s" + str(r_slot), "s" + str(al_slot), "s" + str(bl_slot)]
    ms: list[str] = [r_mop, al_mop, bl_mop]
    i: int = 0
    while i < 2:
        q: int = i + 1
        while q < 3:
            if vec_str2_less(ks[q], ks[i]):
                tk: str = ks[i]
                ks[i] = ks[q]
                ks[q] = tk
                tm: str = ms[i]
                ms[i] = ms[q]
                ms[q] = tm
            q += 1
        i += 1
    bm: list[str] = [r_mop, al_mop, bl_mop]
    am: list[str] = [ms[0], ms[1], ms[0], ms[2], ms[1], ms[2]]
    vec_e_emit(st, f, cond_bi, jm, n_op, r_off, al_off, 0, bm, ms, am)
    return True


# Contiguous scaled updates: dst[d+j] += scale * src[s+j]. Guard the whole
# range, then preserve forward dependences even for overlapping slices.
def stream_address(st: EmitState, obj: str, off: str, cursor: str, reg: str, slow: str) -> None:
    emit2(st, "movq", obj, reg)
    emit2(st, "testq", reg, reg)
    emit1(st, "jz", slow)
    # Kind zero is unboxed word storage. Never bypass a tag/RC update.
    emit2(st, "cmpq", "$0", "24(" + reg + ")")
    emit1(st, "jne", slow)
    emit2(st, "movq", off, "%rax")
    emit2(st, "addq", cursor, "%rax")
    emit1(st, "jo", slow)
    emit1(st, "js", slow)
    emit2(st, "movq", "(" + reg + ")", "%rdx")
    emit2(st, "subq", "%rax", "%rdx")
    emit2(st, "cmpq", "%rcx", "%rdx")
    emit1(st, "jl", slow)
    emit2(st, "movq", "16(" + reg + ")", reg)
    emit2(st, "leaq", "(" + reg + ",%rax,8)", reg)


# Match values, not syntax. Callers must establish commutativity; this
# helper never changes evaluation order or moves a producer.
def other_operand(ins: Inst, known: int) -> int:
    if known >= 0 and len(ins.uses) == 2:
        if ins.uses[0] == known:
            return ins.uses[1]
        if ins.uses[1] == known:
            return ins.uses[0]
    return -1


# Consume exactly one list access. Result = [access position, list slot,
# offset SSA value]; -1 denotes the proven zero offset of a bare cursor.
def stream_access(f: Func, ins: list[Inst], start: int, j: int, write: int) -> list[int]:
    if start + 2 >= len(ins):
        return []
    obj: Inst = ins[start]
    cursor: Inst = ins[start+1]
    if obj.op != "load.slot" or obj.typ != "list[int]" or obj.sidx < 0 or obj.sidx >= f.n_named:
        return []
    if f.slot_ty[obj.sidx] != obj.typ or obj.dst < 0:
        return []
    if cursor.op != "load.slot" or cursor.sidx != j or cursor.typ != "int" or cursor.dst < 0:
        return []
    at: int = start + 2
    index: int = cursor.dst
    offset: int = -1
    if ins[at].op == "bin.add":
        offset = other_operand(ins[at], index)
        index = ins[at].dst
        if offset < 0 or index < 0 or ins[at].typ != "int" or at + 1 >= len(ins):
            return []
        at += 1
    access: Inst = ins[at]
    if write == 1:
        if access.op != "index.set" or len(access.uses) != 3:
            return []
    elif access.op != "index.get" or access.typ != "int" or len(access.uses) != 2 or access.dst < 0:
        return []
    if access.uses[0] != obj.dst or access.uses[1] != index:
        return []
    return [at, obj.sidx, offset]


# Low 64 bits of each product: high-high vanishes, the two cross terms
# contribute only their low halves. No dependency on AVX512DQ.
def stream_group(st: EmitState, loop: str, width: int) -> None:
    prefix: str = "%zmm" if width == 8 else "%ymm"
    load: str = "vmovdqu64" if width == 8 else "vmovdqu"
    factor: str = prefix + "0"
    high: str = prefix + "1"
    value: str = prefix + "2"
    cross: str = prefix + "3"
    tmp: str = prefix + "4"
    if width == 8:
        emit2(st, "vpbroadcastq", "%rdx", factor)
    else:
        emit2(st, "vmovq", "%rdx", "%xmm0")
        emit2(st, "vpbroadcastq", "%xmm0", factor)
    emit(st, "\tvpsrlq $32, " + factor + ", " + high)
    emit(st, loop + ":")
    emit2(st, load, "(%rsi)", value)
    emit(st, "\tvpsrlq $32, " + value + ", " + cross)
    emit(st, "\tvpmuludq " + high + ", " + value + ", " + tmp)
    emit(st, "\tvpmuludq " + factor + ", " + cross + ", " + cross)
    emit(st, "\tvpmuludq " + factor + ", " + value + ", " + value)
    emit(st, "\tvpaddq " + cross + ", " + tmp + ", " + tmp)
    emit(st, "\tvpsllq $32, " + tmp + ", " + tmp)
    emit(st, "\tvpaddq (%rdi), " + value + ", " + value)
    emit(st, "\tvpaddq " + tmp + ", " + value + ", " + value)
    emit2(st, load, value, "(%rdi)")
    emit2(st, "addq", "$" + str(8*width), "%rsi")
    emit2(st, "addq", "$" + str(8*width), "%rdi")
    emit2(st, "subq", "$" + str(width), "%rcx")
    emit2(st, "cmpq", "$" + str(width), "%rcx")
    emit1(st, "jae", loop)


def stream_pack(st: EmitState, scalar: str, exit_label: str) -> None:
    vec: str = fresh_label(st, "stream_pack")
    emit2(st, "cmpq", "$16", "%rcx")
    emit1(st, "jb", scalar)
    emit2(st, "cmpl", "$0", "pa_cpu_avx2(%rip)")
    emit1(st, "je", scalar)
    # A destination just ahead of source can feed a later lane. A full
    # vector distance or a destination behind source is safe in forward order.
    emit2(st, "movq", "%rdi", "%rax")
    emit2(st, "subq", "%rsi", "%rax")
    emit2(st, "cmpq", "$32", "%rax")
    emit1(st, "jb", scalar)
    narrow: str = fresh_label(st, "stream_four")
    tail: str = fresh_label(st, "stream_tail")
    wide: str = fresh_label(st, "stream_eight")
    emit2(st, "cmpq", "$64", "%rax")
    emit1(st, "jb", narrow)
    emit2(st, "cmpq", "$64", "%rcx")
    emit1(st, "jb", narrow)
    emit2(st, "cmpl", "$0", "pa_cpu_avx512(%rip)")
    emit1(st, "je", narrow)
    stream_group(st, wide, 8)
    emit1(st, "jmp", tail)
    emit(st, narrow + ":")
    stream_group(st, vec, 4)
    emit(st, tail + ":")
    emit(st, "\tvzeroupper")
    emit2(st, "testq", "%rcx", "%rcx")
    emit1(st, "jz", exit_label)


def try_scaled_stream(st: EmitState, m: Module, f: Func, b: Block, bi: int) -> bool:
    ins: list[Inst] = b.insts
    n: int = len(ins)
    if n < 13 or ins[n-5].op != "index.set" or not vec_c_func_gate_ok(m, f):
        return False
    cond: int = ins[n-1].tgt
    if ins[n-1].op != "jump" or cond < 0 or cond == bi or cond >= len(f.blocks):
        return False
    test: list[Inst] = f.blocks[cond].insts
    if len(test) != 3 or test[0].op != "load.slot" or test[1].op != "cmp.lt" or test[2].op != "branch":
        return False
    j: int = test[0].sidx
    if j < 0 or j >= f.n_named or f.slot_ty[j] != "int" or vec_func_slot_addressed(f, j):
        return False
    if len(test[1].uses) != 2 or test[1].uses[0] != test[0].dst or len(test[2].uses) != 1:
        return False
    if test[2].uses[0] != test[1].dst or test[2].tgt != bi:
        return False
    # Each address is a list slot and an invariant word offset plus j.
    if test[2].tgt2 == bi or test[0].typ != "int":
        return False
    left: list[int] = stream_access(f, ins, 0, j, 0)
    if not left:
        return False
    right: list[int] = stream_access(f, ins, left[0]+1, j, 0)
    if not right:
        return False
    # Augmented assignment now reuses the evaluated address. Accept only
    # an exact base/index pair from the left read, with no intervening op.
    shared: bool = False
    out: list[int] = []
    read: Inst = ins[left[0]]
    store: Inst = ins[n-5]
    if right[0]+3 == n-5 and len(store.uses) == 3:
        if store.uses[0] != read.uses[0] or store.uses[1] != read.uses[1]:
            return False
        shared = True
        out = [n-5, left[1], left[2]]
    else:
        out = stream_access(f, ins, right[0]+3, j, 1)
    if len(out) == 0 or out[0] != n-5 or out[1] != left[1]:
        return False
    mul: Inst = ins[right[0]+1]
    add: Inst = ins[right[0]+2]
    if mul.op != "bin.mul" or add.op != "bin.add" or mul.typ != "int" or add.typ != "int":
        return False
    scale: int = other_operand(mul, ins[right[0]].dst)
    if scale < 0 or mul.dst < 0 or other_operand(add, ins[left[0]].dst) != mul.dst:
        return False
    if add.dst < 0 or ins[out[0]].uses[2] != add.dst:
        return False
    if ins[n-4].op != "load.slot" or ins[n-4].sidx != j or ins[n-3].op != "bin.add" or ins[n-3].typ != "int":
        return False
    step: int = other_operand(ins[n-3], ins[n-4].dst)
    if step < 0 or ins[n-2].op != "store.slot" or ins[n-2].sidx != j:
        return False
    if len(ins[n-2].uses) != 1 or ins[n-2].uses[0] != ins[n-3].dst:
        return False
    # The fast loop exits via the original comparison (so its live-outs are
    # regenerated). None of the body temporaries may escape this block.
    for tmp in ins:
        if shared and (tmp.dst == read.uses[0] or tmp.dst == read.uses[1]):
            if tmp.dst < 0 or tmp.dst >= f.nv or f.cross_block[tmp.dst] != 0 or f.use_count[tmp.dst] != 2:
                return False
            continue
        if tmp.dst >= 0 and not single_use_in_block(f, tmp.dst):
            return False
    vals: list[int] = [test[1].uses[1], left[2], right[2], out[2], scale, step]
    args: list[str] = []
    for v in vals:
        if v == -1 and 1 <= len(args) and len(args) <= 3:
            args.append("$0")
            continue
        if v < 0 or v >= f.nv or f.vtypes[v] != "int":
            return False
        pos: list[int] = vec_find_def(f, v)
        if len(pos) != 2 or pos[0] == bi or pos[0] == cond:
            return False
        definition: Inst = f.blocks[pos[0]].insts[pos[1]]
        if definition.op == "load.slot" and definition.sidx == j:
            return False
        if len(args) == 5 and (definition.op != "const.int" or definition.ival != 1):
            return False
        args.append(src_mop(f, st, v))
    cursor: str = slot_mop(f, j)
    args.append(slot_mop(f, left[1]))
    args.append(slot_mop(f, right[1]))
    if vec_scratch_unsafe(cursor) != 0:
        return False
    for operand in args:
        if operand == "" or operand == cursor or vec_scratch_unsafe(operand) != 0:
            return False
    slow: str = fresh_label(st, "stream_slow")
    loop: str = fresh_label(st, "stream_word")
    # Compare the independent read/write offsets at runtime. The original
    # lowering need not CSE them. Do not commit any writes before all guards.
    if args[1] != args[3]:
        emit2(st, "movq", args[1], "%rax")
        emit2(st, "movq", args[3], "%rdx")
        emit2(st, "cmpq", "%rax", "%rdx")
        emit1(st, "jne", slow)
    emit2(st, "movq", args[0], "%rcx")
    emit2(st, "subq", cursor, "%rcx")
    emit1(st, "jo", slow)
    emit1(st, "jle", slow)
    stream_address(st, args[6], args[1], cursor, "%rdi", slow)
    stream_address(st, args[7], args[2], cursor, "%rsi", slow)
    emit2(st, "movq", args[4], "%rdx")
    emit2(st, "addq", "%rcx", cursor)
    if f.fp_reserved == 0:
        stream_pack(st, loop, block_label(f.idx, cond))
    emit(st, loop + ":")
    emit2(st, "movq", "(%rsi)", "%rax")
    emit2(st, "imulq", "%rdx", "%rax")
    emit2(st, "addq", "%rax", "(%rdi)")
    emit2(st, "addq", "$8", "%rsi")
    emit2(st, "addq", "$8", "%rdi")
    emit1(st, "decq", "%rcx")
    emit1(st, "jne", loop)
    emit1(st, "jmp", block_label(f.idx, cond))
    emit(st, slow + ":")
    return True


def o2_vec_try(st: EmitState, m: Module, f: Func, b: Block, bi: int) -> int:
    # -O2 向量化最小子集判据（stage0 cpp-final:src/backend/vect.cpp vect_func_ok + try_loop 的窄子集）。
    # 命中 → 在块首发向量前奏 + 尾部标签（其后照常发标量体），返回 1；否则零字节、返回 0。
    if m.plan.opt2 != 1 or st.abi.win64 == 1:
        return 0
    if word_reverse(st, m, f, b, bi):
        return 1
    if word_loop(st, m, f, b, bi):
        return 1
    if count_batches(st, m, f, b, bi) == 1:
        return 1
    if try_digit_period(st, m, f, b, bi):
        return 1
    if try_ascii_append(st, m, f, b):
        return 1
    if fold_try(st, m, f, b, bi) == 1:
        return 1
    if try_scaled_stream(st, m, f, b, bi):
        return 1
    if o2_vec_try_c(st, m, f, b, bi):  # M4：模板 C（jvec + 2^m 除法归约）
        return 1
    if o2_vec_try_b(st, m, f, b, bi):  # M4：模板 B（list 原地 map）
        return 1
    if o2_vec_try_d(st, m, f, b, bi):  # M4：模板 D（enumerate 序列归约）
        return 1
    if o2_vec_try_e(st, m, f, b, bi):  # M4：模板 E（原地 map + 不变量下标广播）
        return 1
    if o2_vec_try_f(st, m, f, b, bi):  # M4：模板 F（双 list 点积归约；RA 另族）
        return 1
    if o2_vec_try_g(st, m, f, b, bi):  # P30：连续 list[int] 求和/异或归约
        return 1
    if f.is_gen != 0 or f.is_gen_wrapper != 0:
        return 0
    if m.tags_on == 1 or m.types.tagged == 1:
        return 0
    hf: int = 0
    if f.idx >= 0 and f.idx < len(m.handler_flags):
        hf = m.handler_flags[f.idx]
    if hf != 0:
        return 0
    ins: list[Inst] = b.insts
    # 体块形状：恰 7 条（stage0 模板 A 的归约体 + while 增量三条 + jump）。
    if len(ins) != 7:
        return 0
    if ins[0].op != "load.slot" or ins[1].op != "bin.add" or ins[2].op != "store.slot":
        return 0
    if ins[3].op != "load.slot" or ins[4].op != "bin.add" or ins[5].op != "store.slot":
        return 0
    if ins[6].op != "jump" or len(ins[1].uses) != 2 or len(ins[4].uses) != 2:
        return 0
    if len(ins[2].uses) != 1 or len(ins[5].uses) != 1:
        return 0
    acc_slot: int = ins[0].sidx
    j_slot: int = ins[3].sidx
    if acc_slot == j_slot:
        return 0
    if acc_slot < 0 or acc_slot >= f.n_named or j_slot < 0 or j_slot >= f.n_named:
        return 0
    if f.slot_ty[acc_slot] != "int" or f.slot_ty[j_slot] != "int":
        return 0
    if ins[1].uses[0] != ins[0].dst or ins[2].uses[0] != ins[1].dst:
        return 0
    if ins[2].sidx != acc_slot:
        return 0
    if ins[4].uses[0] != ins[3].dst or ins[5].uses[0] != ins[4].dst:
        return 0
    if ins[5].sidx != j_slot:
        return 0
    expr_v: int = ins[1].uses[1]
    step_v: int = ins[4].uses[1]
    cond_bi: int = ins[6].tgt
    if cond_bi < 0 or cond_bi >= len(f.blocks) or cond_bi == bi:
        return 0
    cins: list[Inst] = f.blocks[cond_bi].insts
    if len(cins) != 3:
        return 0
    if cins[0].op != "load.slot" or cins[0].sidx != j_slot:
        return 0
    if cins[1].op != "cmp.lt" or len(cins[1].uses) != 2:
        return 0
    if cins[1].uses[0] != cins[0].dst:
        return 0
    if cins[2].op != "branch" or len(cins[2].uses) != 1:
        return 0
    if cins[2].uses[0] != cins[1].dst or cins[2].tgt != bi:
        return 0
    n_v: int = cins[1].uses[1]
    # 不变量 j 增量：唯一 const.int 1 定义。
    sp: list[int] = vec_find_def(f, step_v)
    if not sp:
        return 0
    sd: Inst = f.blocks[sp[0]].insts[sp[1]]
    if sd.op != "const.int" or sd.ival != 1:
        return 0
    # 归约表达式：唯一 const.int（imm32 内）或唯一 load.slot（循环内不写的稳定槽）。
    ep: list[int] = vec_find_def(f, expr_v)
    if not ep:
        return 0
    ed: Inst = f.blocks[ep[0]].insts[ep[1]]
    inv_kind: int = -1
    inv_val: int = 0
    inv_mop: str = ""
    if ed.op == "const.int":
        if ed.ival < -2147483648 or ed.ival > 2147483647:
            return 0
        inv_kind = 0
        inv_val = ed.ival
    elif ed.op == "load.slot":
        inv_slot: int = ed.sidx
        if inv_slot < 0 or inv_slot >= f.n_named:
            return 0
        if f.slot_ty[inv_slot] != "int":
            return 0
        if vec_block_stores_slot(f, bi, inv_slot):
            return 0
        if vec_block_stores_slot(f, cond_bi, inv_slot):
            return 0
        if vec_func_slot_addressed(f, inv_slot):
            return 0
        inv_kind = 1
        inv_mop = vreg_mop(f, expr_v)
        if len(inv_mop) == 0:
            return 0
    else:
        return 0
    # j 必须是寄存器 home（stage0 j_stack=false 分支；否则发射形态不同，保守跳过）。
    jm: str = slot_mop(f, j_slot)
    if len(jm) == 0 or jm[0] != "%":
        return 0
    am: str = slot_mop(f, acc_slot)
    if not am:
        return 0
    if vec_func_slot_addressed(f, j_slot) or vec_func_slot_addressed(f, acc_slot):
        return 0
    # n：唯一定义、在循环外、load.slot 来源在循环内不写（stage0 simd_outside/slot_stable）。
    np2: list[int] = vec_find_def(f, n_v)
    if not np2:
        return 0
    if np2[0] == bi or np2[0] == cond_bi:
        return 0
    nd: Inst = f.blocks[np2[0]].insts[np2[1]]
    if nd.op == "load.slot":
        if vec_block_stores_slot(f, bi, nd.sidx):
            return 0
        if vec_block_stores_slot(f, cond_bi, nd.sidx):
            return 0
    n_op: str = src_mop(f, st, n_v)
    if vec_scratch_unsafe(n_op) != 0:
        return 0
    if vec_func_has_eh(f) != 0:
        return 0
    vec_emit_a(st, f, cond_bi, jm, am, n_op, inv_kind, inv_val, inv_mop)
    return 1
