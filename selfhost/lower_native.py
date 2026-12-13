# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：lower_native.py —— R45 新增段（无语料基线整文件；native 模块成员表 + 网关降级）。
# 顺序契约：lower_base.py → lower_ir.py → lower_import.py → lower_native.py（各 harness 用显式文件列表按序 cat，禁止 glob 排序）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由 stage0 编译（见 selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──
    h: int = 1469598103934665603
    i: int = 0
    while i < len(data):
        h = u_mul64(h ^ data[i], 1099511628211)
        i += 1
    return cast_i64(cast_u64(h))
# ── R45 网关：native 模块成员表（B03 from-import + B04 import 模块）──────────
# 背景：canonical lower 此前只认 sys/time 的少量 native 成员，`import <module>` /
# `from <module> import ...` 一律 fail-closed（R44 语料缺口 B04 179 / B03 41）。
# 本段把 stage0 的『声明式 native 签名』（stdlib/sigs/*.pysig）里标量可降级的
# 成员搬成运行期数据表，并按 stage0 -O0 的 IR 形态降级：
#   * `import <native>`：无 IR（仅名字声明；语句级 mark vreg 空洞由 gen_stmt 统一）；
#     模块别名（`import os.path as op`）登记为编译期别名；
#   * `from <native> import fn`：模块级全局声明（func 类型，默认参数带 `=?`），
#     调用点发射 `call.rt pa_<mod>_<fn>(...)`（from 名不初始化，stage0 同口径）；
#   * `from <native> import const`：全局声明 + import 语句处 const 初始化；
#   * `<mod>.<const>`：常量折叠（const.int/float/str/bool/none）；
#   * `<mod>.<fn>(...)`：实参按签名 coerce（int→float 发 convert）、缺省实参补
#     字面量、堆返回进临时栈（pa_rc_temp；写槽时 retain，与 stage0 一致）。
# 表由 stdlib/sigs/*.pysig 机械生成（只收 float/int/bool/str/bytes/None 标量面）；
# 特殊降级成员（sys.exit、os.makedirs、re.search/findall、random.randrange 等）
# 不进表，仍走原专用路径或 fail-closed —— 见 MOD_SPECIAL 与 gen_call 的既有分支。
#
# 口径要点（stage0 实测）：
#   * import 原生模块 = 0 条 IR 指令；语句级 mark vreg 空洞由 gen_stmt 统一分配；
#   * from-import 名**总是**占模块级全局槽（hoist_globals 同口径），函数名不初始化；
#   * 全局类型文本：`func(float, float=?) -> float`（有默认值形参标 `=?`）。
#
# 覆盖的 native 模块 = stage0 builtin_module（IN import 无 import.module IR 的那些）。
MOD_NATIVE: list[str] = [
    "asyncio", "c", "collections", "datetime", "dylib", "json", "math",
    "net", "operator", "os", "os.path", "pathlib", "random", "re",
    "subprocess", "sys", "time",
]

# stage0 里由 C++ 手工装配或 lower 专路径覆盖的成员：解析时回落到原有分支
#（sys.exit 的 int|str 分派、sys.argv/标准流、time.strftime 的 9 元组等）。
MOD_SPECIAL: list[str] = [
    "sys.exit", "sys.exc_info", "sys.argv", "sys.executable",
    "sys.float_info", "sys.flags", "sys.version_info", "sys.prefix",
    "sys.exec_prefix", "sys.path", "sys.stdin", "sys.stdout", "sys.stderr",
]

# ── 表（stdlib/sigs/*.pysig 机械生成；行格式见各函数注释）──────────────
# MOD_CONSTS 行：mod|member|类型|编码值；编码值 c[0]：i=int(十进制)、f=float
#（float() 可解析）、b=bool(0/1)、s=str；类型 None 时编码值为空。
# MOD_FUNCS 行：mod|member|运行期符号|形参类型(逗号分隔)|返回类型|默认值(逗号分隔)
# 默认值编码同上（空 = 该形参无默认值）。
MOD_CONSTS: list[str] = [
    "math|pi|float|f3.141592653589793",
    "math|e|float|f2.718281828459045",
    "math|tau|float|f6.283185307179586",
    # R47 B04：inf/nan（float("inf")/float("nan") 编码可被 float() 解析；
    # IR 文本 "inf"/"nan"，asm 位模式在 asm_analysis.f64_bits 特判）。
    "math|inf|float|finf",
    "math|nan|float|fnan",
    "os|F_OK|int|i0",
    "os|X_OK|int|i1",
    "os|W_OK|int|i2",
    "os|R_OK|int|i4",
    "os|sep|str|s/",
    "os|linesep|str|s\n",
    "os|name|str|sposix",
    "os|curdir|str|s.",
    "os|pardir|str|s..",
    "os|altsep|None|",
    "os|pathsep|str|s:",
    "os|extsep|str|s.",
    "os|devnull|str|s/dev/null",
    "os|O_RDONLY|int|i0",
    "os|O_WRONLY|int|i1",
    "os|O_RDWR|int|i2",
    "os|O_CREAT|int|i64",
    "os|O_EXCL|int|i128",
    "os|O_TRUNC|int|i512",
    "os|O_APPEND|int|i1024",
    "os|O_NONBLOCK|int|i2048",
    "time|CLOCK_REALTIME|int|i0",
    "time|CLOCK_MONOTONIC|int|i1",
    "time|CLOCK_PROCESS_CPUTIME_ID|int|i2",
    "sys|maxsize|int|i9223372036854775807",
    "sys|platform|str|slinux",
    "sys|api_version|int|i1013",
    "sys|dont_write_bytecode|bool|b0",
    "sys|version|str|s3.14.4 (pyadamas)",
    "sys|byteorder|str|slittle",
    "sys|maxunicode|int|i1114111",
    "sys|hexversion|int|i51250416",
    "re|A|int|i256",
    "re|ASCII|int|i256",
    "re|U|int|i32",
    "re|UNICODE|int|i32",
    "re|NOFLAG|int|i0",
    # R57 T-COV B04：re 标志位（CPython 3.14 数值；builtin_sigs.cpp 的 re 常量）。
    "re|I|int|i2",
    "re|IGNORECASE|int|i2",
    "re|M|int|i8",
    "re|MULTILINE|int|i8",
    "re|S|int|i16",
    "re|DOTALL|int|i16",
    "re|X|int|i64",
    "re|VERBOSE|int|i64",
]

MOD_FUNCS: list[str] = [
    "math|sqrt|pa_math_sqrt|float|float|",
    "math|fabs|pa_math_fabs|float|float|",
    "math|sin|pa_math_sin|float|float|",
    "math|cos|pa_math_cos|float|float|",
    "math|tan|pa_math_tan|float|float|",
    "math|log|pa_math_log_base|float,float|float|,f0.0",
    "math|log2|pa_math_log2|float|float|",
    "math|log10|pa_math_log10|float|float|",
    "math|exp|pa_math_exp|float|float|",
    "math|degrees|pa_math_degrees|float|float|",
    "math|radians|pa_math_radians|float|float|",
    "math|acos|pa_math_acos|float|float|",
    "math|asin|pa_math_asin|float|float|",
    "math|atan|pa_math_atan|float|float|",
    "math|acosh|pa_math_acosh|float|float|",
    "math|asinh|pa_math_asinh|float|float|",
    "math|atanh|pa_math_atanh|float|float|",
    "math|cbrt|pa_math_cbrt|float|float|",
    "math|cosh|pa_math_cosh|float|float|",
    "math|sinh|pa_math_sinh|float|float|",
    "math|tanh|pa_math_tanh|float|float|",
    "math|exp2|pa_math_exp2|float|float|",
    "math|expm1|pa_math_expm1|float|float|",
    "math|log1p|pa_math_log1p|float|float|",
    "math|erf|pa_math_erf|float|float|",
    "math|erfc|pa_math_erfc|float|float|",
    "math|gamma|pa_math_gamma|float|float|",
    "math|lgamma|pa_math_lgamma|float|float|",
    "math|ulp|pa_math_ulp|float|float|",
    "math|floor|pa_math_floor|float|int|",
    "math|ceil|pa_math_ceil|float|int|",
    "math|trunc|pa_math_trunc|float|int|",
    "math|isnan|pa_math_isnan|float|bool|",
    "math|isinf|pa_math_isinf|float|bool|",
    "math|isfinite|pa_math_isfinite|float|bool|",
    "math|pow|pa_math_pow|float,float|float|,",
    "math|fmod|pa_math_fmod|float,float|float|,",
    "math|atan2|pa_math_atan2|float,float|float|,",
    "math|hypot|pa_math_hypot|float,float|float|,",
    "math|copysign|pa_math_copysign|float,float|float|,",
    "math|nextafter|pa_math_nextafter|float,float|float|,",
    "math|remainder|pa_math_remainder|float,float|float|,",
    "math|factorial|pa_math_factorial|int|int|",
    "math|isqrt|pa_math_isqrt|int|int|",
    "math|gcd|pa_math_gcd|int,int|int|,",
    "math|lcm|pa_math_lcm|int,int|int|,",
    "math|comb|pa_math_comb|int,int|int|,",
    "math|perm|pa_math_perm|int,int|int|,",
    "math|ldexp|pa_math_ldexp|float,int|float|,",
    "math|fma|pa_math_fma|float,float,float|float|,,",
    "math|isclose|pa_math_isclose|float,float,float,float|bool|,,f1e-09,f0.0",
    # R47 B04：数学容器函数 / 元组返回（stage0 -O0 均为普通 rt 调用；
    # list[float]/list[int] 实参按机器字进 %rdi，tuple 返回在 %rax）。
    "math|fsum|pa_math_fsum|list[float]|float|",
    "math|prod|pa_math_prod|list[int]|int|",
    "math|dist|pa_math_dist|list[float],list[float]|float|,",
    "math|sumprod|pa_math_sumprod|list[int],list[int]|int|,",
    "math|frexp|pa_math_frexp|float|tuple[float, int]|",
    "math|modf|pa_math_modf|float|tuple[float, float]|",
    "os|getcwd|pa_os_getcwd||str|",
    "os|cpu_count|pa_os_cpu_count||int|",
    "os|getpid|pa_os_getpid||int|",
    "os|getuid|pa_os_getuid||int|",
    "os|geteuid|pa_os_geteuid||int|",
    "os|getppid|pa_os_getppid||int|",
    "os|mkdir|pa_os_mkdir|str|None|",
    "os|rmdir|pa_os_rmdir|str|None|",
    "os|remove|pa_os_remove|str|None|",
    "os|unlink|pa_os_remove|str|None|",
    "os|chdir|pa_os_chdir|str|None|",
    "os|rename|pa_os_rename|str,str|None|,",
    "os|chmod|pa_os_chmod|str,int|None|,",
    "os|access|pa_os_access|str,int|bool|,",
    "os|system|pa_os_system|str|int|",
    "os|close|pa_os_close|int|None|",
    "os|open|pa_os_open|str,int,int|int|,,i511",
    "os|read|pa_os_read|int,int|bytes|,",
    "os|write|pa_os_write|int,bytes|int|,",
    "os|lseek|pa_os_lseek|int,int,int|int|,,",
    "os|dup|pa_os_dup|int|int|",
    # R61 T-COV B04：os 成员表余项（标量表外成员：容器/union/file 返回 + 专路径）。
    # 类型 token：optstr = "str | None"（os.getenv 的 Optional[str]）；file = IR file 类型。
    "os|listdir|pa_os_listdir|str|list[str]|",
    "os|walk|pa_os_walk|str|list[tuple[str, list[str], list[str]]]|",
    "os|fdopen|pa_os_fdopen|int,str|file|,sr",
    "os|getenv|pa_os_getenv|str,optstr|optstr|,n",
    "os|makedirs|pa_os_makedirs|str,bool|None|,b0",
    "os|urandom|pa_os_urandom|int|bytes|",
    # R47 B04：os.uname()（属性走 pa_os_uname_field(which)，见 uname_field_idx）。
    "os|uname|pa_os_uname||posix.uname_result|",
    "os|strerror|pa_os_strerror|int|str|",
    "os|replace|pa_os_rename|str,str|None|,",
    "os.path|exists|pa_os_path_exists|str|bool|",
    "os.path|isdir|pa_os_path_isdir|str|bool|",
    "os.path|isfile|pa_os_path_isfile|str|bool|",
    "os.path|islink|pa_os_path_islink|str|bool|",
    "os.path|basename|pa_os_path_basename|str|str|",
    "os.path|dirname|pa_os_path_dirname|str|str|",
    "os.path|normpath|pa_os_path_normpath|str|str|",
    "os.path|abspath|pa_os_path_abspath|str|str|",
    "os.path|relpath|pa_os_path_relpath|str,str|str|,s.",
    "os.path|expanduser|pa_os_path_expanduser|str|str|",
    "os.path|realpath|pa_os_path_realpath|str|str|",
    "os.path|samefile|pa_os_path_samefile|str,str|bool|,",
    "os.path|getsize|pa_os_path_getsize|str|int|",
    "os.path|getmtime|pa_os_path_getmtime|str|float|",
    # R47 B04：元组返回的路径函数（heap tuple 返回，调用点进临时栈，
    # 解包走既有 tuple 下标路径 index.get）。
    "os.path|split|pa_os_path_split|str|tuple[str, str]|",
    "os.path|splitext|pa_os_path_splitext|str|tuple[str, str]|",
    "time|time|pa_time_time||float|",
    "time|monotonic|pa_time_monotonic||float|",
    "time|perf_counter|pa_time_perf_counter||float|",
    "time|sleep|pa_time_sleep|float|None|",
    "time|time_ns|pa_time_time_ns||int|",
    "time|monotonic_ns|pa_time_monotonic_ns||int|",
    "time|perf_counter_ns|pa_time_perf_counter_ns||int|",
    "time|process_time|pa_time_process_time||float|",
    "sys|intern|pa_sys_intern|str|str|",
    "sys|getrecursionlimit|pa_sys_getrecursionlimit||int|",
    "sys|setrecursionlimit|pa_sys_setrecursionlimit|int|int|",
    "random|random|pa_random_gnext||float|",
    "random|randint|pa_random_grandint|int,int|int|,",
    "random|uniform|pa_random_guniform|float,float|float|,",
    "random|seed|pa_random_gseed|int|None|i-9223372036854775808",
    "random|normalvariate|pa_random_gnormalvariate|float,float|float|f0.0,f1.0",
    "random|gammavariate|pa_random_ggammavariate|float,float|float|,",
    "random|betavariate|pa_random_gbetavariate|float,float|float|,",
    "random|lognormvariate|pa_random_glognormvariate|float,float|float|,",
    "random|paretovariate|pa_random_gparetovariate|float|float|",
    "random|weibullvariate|pa_random_gweibullvariate|float,float|float|,",
    "random|randbytes|pa_random_randbytes|int|bytes|",
    "net|socket|pa_net_socket||int|",
    "net|socket_dgram|pa_net_socket_dgram||int|",
    "net|sendto|pa_net_sendto|int,bytes,str,int|int|,,,",
    "net|resolve|pa_net_resolve|str|str|",
    "net|gethostname|pa_net_gethostname||str|",
    "net|getpeername_host|pa_net_getpeername_host|int|str|",
    "net|getsockname_host|pa_net_getsockname_host|int|str|",
    "net|setsockopt_int|pa_net_setsockopt_int|int,int,int,int|None|,,,",
    "net|getsockopt_int|pa_net_getsockopt_int|int,int,int|int|,,",
    "net|bind|pa_net_bind|int,str,int|None|,,",
    "net|listen|pa_net_listen|int,int|None|,i128",
    "net|accept|pa_net_accept|int|int|",
    "net|connect|pa_net_connect|int,str,int|None|,,",
    "net|send|pa_net_send|int,bytes|int|,",
    "net|send_all|pa_net_send_all|int,bytes|int|,",
    "net|recv|pa_net_recv|int,int|bytes|,",
    "net|close|pa_net_close|int|None|",
    "net|shutdown|pa_net_shutdown|int,int|None|,",
    "net|set_nonblocking|pa_net_set_nonblocking|int,bool|None|,",
    "net|getsockname_port|pa_net_getsockname_port|int|int|",
    "net|wait_readable|pa_net_wait_readable|int,int|bool|,i-1",
    "net|wait_writable|pa_net_wait_writable|int,int|bool|,i-1",
    # R47 B04：元组返回的套接字函数。
    "net|socketpair|pa_net_socketpair||tuple[int, int]|",
    "net|recvfrom|pa_net_recvfrom|int,int|tuple[bytes, str, int]|,",
]

# 解析结果暂存（列表形式避免 tuple；与 CLASSES 等全局表同风格）。
MOD_RES_M: list[str] = []
MOD_RES_N: list[str] = []
MOD_ITEM_M: list[str] = []
MOD_ITEM_N: list[str] = []
MOD_IMP_FN_N: list[str] = []
MOD_IMP_FN_M: list[str] = []
MOD_IMP_FN_F: list[str] = []
MOD_ALIAS_N: list[str] = []
MOD_ALIAS_M: list[str] = []
MOD_GLOB_N: list[str] = []
MOD_GLOB_T: list[str] = []


def mod_row_parts(row: str) -> list[str]:
    # 按 '|' 切行（表内字段不含 '|'；字符串值里的 | 已在生成时排除）。
    parts: list[str] = []
    cur: str = ""
    i: int = 0
    while i < len(row):
        c: str = row[i]
        if c == "|":
            parts.append(cur)
            cur = ""
        else:
            cur += c
        i += 1
    parts.append(cur)
    return parts


def mod_split(s: str, sep: str) -> list[str]:
    out: list[str] = []
    cur: str = ""
    i: int = 0
    while i < len(s):
        c: str = s[i]
        if c == sep:
            out.append(cur)
            cur = ""
        else:
            cur += c
        i += 1
    out.append(cur)
    return out


def mod_csv(s: str) -> list[str]:
    # 逗号分隔字段（空串 = 空列表：无默认值时与「全空」区分由调用点处理）。
    out: list[str] = []
    if s == "":
        return out
    return mod_split(s, ",")


def mod_is_native(nm: str) -> int:
    i: int = 0
    while i < len(MOD_NATIVE):
        if MOD_NATIVE[i] == nm:
            return 1
        i += 1
    return 0


def mod_member_special(mod: str, member: str) -> int:
    key: str = mod + "." + member
    i: int = 0
    while i < len(MOD_SPECIAL):
        if MOD_SPECIAL[i] == key:
            return 1
        i += 1
    return 0


def mod_fn_row(mod: str, member: str) -> str:
    i: int = 0
    while i < len(MOD_FUNCS):
        ps: list[str] = mod_row_parts(MOD_FUNCS[i])
        if ps[0] == mod and ps[1] == member:
            return MOD_FUNCS[i]
        i += 1
    return ""


def mod_const_row(mod: str, member: str) -> str:
    i: int = 0
    while i < len(MOD_CONSTS):
        ps: list[str] = mod_row_parts(MOD_CONSTS[i])
        if ps[0] == mod and ps[1] == member:
            return MOD_CONSTS[i]
        i += 1
    return ""


def mod_ty_of(s: str) -> str:
    if s == "float":
        return IR_FLOAT
    if s == "int":
        return IR_INT
    if s == "bool":
        return IR_BOOL
    if s == "str":
        return IR_STR
    if s == "bytes":
        return "bytes"
    # R47 B04：声明里的容器/元组类型文本与 stage0 IR 文本逐字相同，直接透传
    #（list[str]、tuple[str, str]、tuple[float, int] 等；值面由调用点按既有
    # RC 口径处理：堆返回进临时栈、tuple 下标走 index.get）。
    if len(s) > 5 and (s[0:5] == "list[" or s[0:5] == "dict["):
        return s
    if len(s) > 6 and s[0:6] == "tuple[":
        return s
    # R47 B04：native 特殊结果对象（os.uname 的 posix.uname_result）。
    if s == "posix.uname_result":
        return s
    # R61 T-COV B04：Optional[str]（os.getenv 的 str | None）与 file（os.fdopen）。
    if s == "optstr":
        return "str | None"
    if s == "file":
        return IR_FILE
    return IR_NONE


def uname_field_idx(attr: str) -> int:
    # stage0 typecheck/expr_attr.cpp + lower/expr_assign.cpp 的 uname 字段序。
    names: list[str] = ["sysname", "nodename", "release", "version", "machine"]
    i: int = 0
    while i < len(names):
        if names[i] == attr:
            return i
        i += 1
    return -1


def mod_alias_add(bind: str, mod: str) -> None:
    i: int = 0
    while i < len(MOD_ALIAS_N):
        if MOD_ALIAS_N[i] == bind:
            MOD_ALIAS_M[i] = mod
            return
        i += 1
    MOD_ALIAS_N.append(bind)
    MOD_ALIAS_M.append(mod)


def mod_alias_find(bind: str) -> str:
    i: int = 0
    while i < len(MOD_ALIAS_N):
        if MOD_ALIAS_N[i] == bind:
            return MOD_ALIAS_M[i]
        i += 1
    return ""


def mod_glob_add(nm: str, ty: str) -> None:
    i: int = 0
    while i < len(MOD_GLOB_N):
        if MOD_GLOB_N[i] == nm:
            MOD_GLOB_T[i] = ty
            return
        i += 1
    MOD_GLOB_N.append(nm)
    MOD_GLOB_T.append(ty)


def mod_glob_ty(nm: str) -> str:
    i: int = 0
    while i < len(MOD_GLOB_N):
        if MOD_GLOB_N[i] == nm:
            return MOD_GLOB_T[i]
        i += 1
    return ""


def mod_imp_fn_find(bind: str) -> int:
    i: int = 0
    while i < len(MOD_IMP_FN_N):
        if MOD_IMP_FN_N[i] == bind:
            return 1
        i += 1
    return 0


def mod_native_reset() -> None:
    while len(MOD_RES_M) > 0:
        MOD_RES_M.pop()
        MOD_RES_N.pop()
    while len(MOD_ITEM_M) > 0:
        MOD_ITEM_M.pop()
        MOD_ITEM_N.pop()
    while len(MOD_IMP_FN_N) > 0:
        MOD_IMP_FN_N.pop()
        MOD_IMP_FN_M.pop()
        MOD_IMP_FN_F.pop()
    while len(MOD_ALIAS_N) > 0:
        MOD_ALIAS_N.pop()
        MOD_ALIAS_M.pop()
    while len(MOD_GLOB_N) > 0:
        MOD_GLOB_N.pop()
        MOD_GLOB_T.pop()


def mod_func_ty_text(row: str) -> str:
    # from-import native 函数的全局类型文本：stage0 的 func(...) 带默认值标记 `=?`。
    ps: list[str] = mod_row_parts(row)
    params: list[str] = mod_csv(ps[3])
    defs: list[str] = mod_csv(ps[5])
    s: str = "func("
    i: int = 0
    while i < len(params):
        if i > 0:
            s += ", "
        s += mod_ty_of(params[i])
        if i < len(defs):
            if defs[i] != "":
                s += "=?"
        i += 1
    s += ") -> "
    s += mod_ty_of(ps[4])
    return s


def mod_default_emit(m: IrMod, f: IrFn, ty: str, enc: str) -> int:
    # 缺省实参 / 常量初始化：按编码值发射与 stage0 完全相同的 const 指令。
    if ty == IR_FLOAT:
        return e_const_float(m, f, float(enc[1:len(enc)]))
    if ty == IR_INT:
        return e_const_int(m, f, int(enc[1:len(enc)]))
    if ty == IR_BOOL:
        bv: int = 0
        if enc == "b1":
            bv = 1
        return e_const_bool(m, f, bv)
    if ty == IR_STR:
        return e_const_str(m, f, intern_str(m, enc[1:len(enc)]))
    return e_const_none(m, f)


def mod_const_emit(m: IrMod, f: IrFn, mod: str, member: str) -> int:
    row: str = mod_const_row(mod, member)
    if row == "":
        unsup("import " + mod + " member " + member + " (模块成员表未建模)")
    ps: list[str] = mod_row_parts(row)
    return mod_default_emit(m, f, mod_ty_of(ps[2]), ps[3])


def mod_const_ty(mod: str, member: str) -> str:
    row: str = mod_const_row(mod, member)
    if row == "":
        return ""
    ps: list[str] = mod_row_parts(row)
    return mod_ty_of(ps[2])


def mod_fn_ret_ty(mod: str, member: str) -> str:
    row: str = mod_fn_row(mod, member)
    if row == "":
        return ""
    ps: list[str] = mod_row_parts(row)
    return mod_ty_of(ps[4])


def mod_res_call_ret(m: IrMod, env: Env, n: Node, mod: str, member: str) -> str:
    # from-import 绑定名调用的结果类型：asyncio 成员按 asyncio_call 规则（R59），
    # 其余走 native 成员表。
    if mod == "asyncio":
        return asyncio_call_ret(m, env, n, member)
    return mod_fn_ret_ty(mod, member)


def mod_node_module(n: Node) -> str:
    # 把 `os` / `os.path` 形态的模块引用解析成模块名（依赖 import 别名表）。
    if n.kind == "LEAF" and n.head[0:5] == "Name(":
        return mod_alias_find(head_args(n.head))
    if n.kind == "BIN" and n.head[0:11] == "Attribute(.":
        base: str = mod_node_module(n.kids[0])
        if base == "":
            return ""
        sub: str = base + "." + n.head[11:len(n.head) - 1]
        if mod_is_native(sub) == 1:
            return sub
    return ""


def mod_resolve_attr(n: Node) -> int:
    # Attribute 节点解析：0=不是 native 模块成员（回落原路径）、1=命中本表、
    # 2=模块已识别但该成员未建模（fail-closed，错误归 B04 模块成员表）。
    if n.kind != "BIN" or n.head[0:11] != "Attribute(.":
        return 0
    mod: str = mod_node_module(n.kids[0])
    if mod == "":
        return 0
    nm: str = n.head[11:len(n.head) - 1]
    if mod_member_special(mod, nm) == 1:
        return 0
    while len(MOD_RES_M) > 0:
        MOD_RES_M.pop()
        MOD_RES_N.pop()
    MOD_RES_M.append(mod)
    MOD_RES_N.append(nm)
    # R57 T-COV async：asyncio.run/sleep 是 lower 专路径（不是普通 native 表成员），
    # 这里返回 1 让 gen_call 走 mod_call 的 asyncio 分派。
    # R59 B07：asyncio 模块成员表（typecheck/call_modules.cpp + call_asyncio.cpp）；
    # 都是 lower 专路径（不是普通 native 表成员），返回 1 让 gen_call 走 asyncio 分派。
    if mod == "asyncio" and asyncio_name_ok(nm) == 1:
        return 1
    if mod_fn_row(mod, nm) != "":
        return 1
    if mod_const_row(mod, nm) != "":
        return 1
    if mod == "os.path" and nm == "join":
        return 1
    # R61 T-COV B04：operator 的调用点特化成员（不是表成员：结果类型按实参）。
    if mod == "operator":
        if nm == "index" or nm == "length_hint":
            return 1
        if nm == "setitem" or nm == "delitem":
            return 1
    # R74 模块链：random 的 rng 首参成员（stage0 import_native 手工装配；
    # 实参在 mod_call_special 发射，返回类型 int/float）。
    if mod == "random" and (nm == "getrandbits" or nm == "randrange"):
        return 1
    return 2


def mod_resolve_call_name(cnm: str) -> int:
    i: int = 0
    while i < len(MOD_IMP_FN_N):
        if MOD_IMP_FN_N[i] == cnm:
            while len(MOD_RES_M) > 0:
                MOD_RES_M.pop()
                MOD_RES_N.pop()
            MOD_RES_M.append(MOD_IMP_FN_M[i])
            MOD_RES_N.append(MOD_IMP_FN_F[i])
            return 1
        i += 1
    return 0


def mod_import_items(h: str) -> int:
    # `Import a as b, c` 头解析：填 MOD_ITEM_M（模块名）/MOD_ITEM_N（绑定名），
    # 返回条目数；非 native 模块 / 无 as 的点号导入在这里 fail-closed。
    while len(MOD_ITEM_M) > 0:
        MOD_ITEM_M.pop()
        MOD_ITEM_N.pop()
    tokens: list[str] = mod_split(h[7:].replace(",", " "), " ")
    toks: list[str] = []
    i0: int = 0
    while i0 < len(tokens):
        if tokens[i0] != "":
            toks.append(tokens[i0])
        i0 += 1
    i: int = 0
    while i < len(toks):
        mname: str = toks[i]
        bind: str = mname
        if i + 2 < len(toks):
            if toks[i + 1] == "as":
                bind = toks[i + 2]
                i += 2
        if bind == mname:
            if mname.find(".") >= 0:
                unsup("import " + mname)
        if mod_is_native(mname) == 0:
            unsup("import " + mname)
        MOD_ITEM_M.append(mname)
        MOD_ITEM_N.append(bind)
        i += 1
    return len(MOD_ITEM_M)


def mod_scan_import_lazy(h: str) -> None:
    # 惰性版 import 预扫描：只登记能解析的 native 模块别名，不报错
    #（校验在 gen_stmt 里按语句顺序做）。
    toks: list[str] = mod_split(h[7:].replace(",", " "), " ")
    items: list[str] = []
    i0: int = 0
    while i0 < len(toks):
        if toks[i0] != "":
            items.append(toks[i0])
        i0 += 1
    i: int = 0
    while i < len(items):
        mname: str = items[i]
        bind: str = mname
        if i + 2 < len(items):
            if items[i + 1] == "as":
                bind = items[i + 2]
                i += 2
        if mod_is_native(mname) == 1:
            mod_alias_add(bind, mname)
        i += 1


def mod_scan_import_from(st: Node) -> None:
    # 惰性版 from-import 预扫描：登记可建模成员的全局类型/函数别名，不报错
    #（未知模块/成员留给 gen_stmt 按语句顺序 fail-closed）。
    h: str = st.head
    mod: str = h[11:len(h) - 1]
    if mod_is_native(mod) == 0:
        return
    labels: list[str] = st.labels
    if len(labels) == 1:
        if labels[0] == "*":
            return
    i: int = 0
    while i < len(labels):
        nm: str = labels[i]
        if mod_member_special(mod, nm) == 1:
            i += 1
            continue
        if mod == "asyncio":
            # R59 B07：asyncio 成员的 from-import 绑定（全局类型文本见
            # ASYNCIO_IMP_TYS）；未知成员留给 gen_stmt 按语句顺序 fail-closed。
            asy_ity: str = asyncio_imp_ty(nm)
            if asy_ity != "":
                mod_glob_add(nm, asy_ity)
                MOD_IMP_FN_N.append(nm)
                MOD_IMP_FN_M.append(mod)
                MOD_IMP_FN_F.append(nm)
            i += 1
            continue
        if mod == "os.path" and nm == "join":
            # stage0 变长 native 函数的全局类型文本：func(*str) -> str。
            mod_glob_add(nm, "func(*str) -> str")
            MOD_IMP_FN_N.append(nm)
            MOD_IMP_FN_M.append(mod)
            MOD_IMP_FN_F.append(nm)
            i += 1
            continue
        # R57 T-COV B04：原生类构造器（from pathlib import Path）与原生模块函数
        # （from re import compile）：绑定名按 imp_names（as 别名后的名字）登记。
        bind_nm: str = nm
        if i < len(st.imp_names):
            bind_nm = st.imp_names[i]
        if natcls_scan_from(mod, nm, bind_nm) == 1:
            i += 1
            continue
        row: str = mod_fn_row(mod, nm)
        if row != "":
            mod_glob_add(nm, mod_func_ty_text(row))
            MOD_IMP_FN_N.append(nm)
            MOD_IMP_FN_M.append(mod)
            MOD_IMP_FN_F.append(nm)
        else:
            cty: str = mod_const_ty(mod, nm)
            if cty != "":
                mod_glob_add(nm, cty)
        i += 1


def mod_scan_imports(stmts: list[Node]) -> None:
    # 模块级 import 预处理（stage0 hoist_globals + 编译期 module_aliases 的
    # 对应物）：只登记可建模的绑定，**不**在这里报错 —— 错误必须按语句顺序
    # 在 gen_stmt 里出（与 stage0 首错口径一致：注解/类 prescan 等更早的门
    # 仍应先命中）。IF/WHILE/FOR 体内的模块级 import 也按其扫描。
    i: int = 0
    while i < len(stmts):
        st: Node = stmts[i]
        k: str = st.kind
        if k == "LEAF":
            h: str = st.head
            if h[0:7] == "Import ":
                mod_scan_import_lazy(h)
            elif h[0:11] == "ImportFrom(":
                mod_scan_import_from(st)
        elif k == "IF" or k == "WHILE" or k == "FOR":
            j2: int = 0
            while j2 < len(st.groups):
                lab: str = st.groups[j2].label
                if lab == "body:" or lab == "orelse:":
                    mod_scan_imports(st.groups[j2].kids)
                j2 += 1
        i += 1


def mod_coerce_raw(m: IrMod, f: IrFn, av: int, aty: str, want: str) -> int:
    # 已求值实参按签名 coerce：stage0 bind_args 同口径（int→float 发 convert；
    # bool 是 int 子类型，不发指令；其余类型不匹配 fail-closed）。
    if aty == want:
        return av
    # R61 T-COV B04：str/None -> Optional[str]（os.getenv 的形参/默认值口径）。
    if want == "str | None":
        if aty == IR_STR or aty == IR_NONE:
            return av
    # R61 T-COV B04：path-like 协议（0.951）—— Path -> str 走 pa_path_str
    # 实际转换（只放宽 assignable 不转换会把 Path 指针当字符串读）。
    if want == IR_STR and aty == "pathlib.Path":
        pv: int = e_call_rt(m, f, "pa_path_str", IR_STR, [av])
        rc_temp_push(m, f, pv)
        return pv
    if want == IR_FLOAT:
        if aty == IR_INT or aty == IR_BOOL:
            return fn_def(m, f, IR_FLOAT, "convert " + vs(av))
    if want == IR_INT and aty == IR_BOOL:
        return av
    unsup("native 调用实参类型 " + aty + " -> " + want)
    return -1


def mod_arg(m: IrMod, f: IrFn, env: Env, an: Node, want: str) -> int:
    aty: str = expr_type(m, env, an)
    av: int = gen_expr(m, f, env, an)
    return mod_coerce_raw(m, f, av, aty, want)


def mod_join_call(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    # os.path.join(*parts)：stage0 bind_args 的变长实参装配（pa_list_new(0, 1)
    # + 逐元素 retain+append），结果串进临时栈。
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) == 0:
        unsup("os.path.join 需要至少 1 个实参")
    lv: int = -1
    i: int = 0
    while i < len(args):
        aty: str = expr_type(m, env, args[i])
        av: int = gen_expr(m, f, env, args[i])
        # R61 T-COV B04：Path 实参按 path-like 协议转 str（stage0 bind_args 的
        # coerce 口径），其余类型不匹配 fail-closed。
        av = mod_coerce_raw(m, f, av, aty, IR_STR)
        rc_inc(m, f, av)
        if lv < 0:
            z0: int = e_const_int(m, f, 0)
            k0: int = e_const_int(m, f, 1)
            lv = e_call_rt(m, f, "pa_list_new", "list[str]", [z0, k0])
            rc_temp_push(m, f, lv)
        hk: int = e_const_int(m, f, 1)
        e_call_rt_void(m, f, "pa_list_append", [lv, av, hk])
        i += 1
    rv: int = e_call_rt(m, f, "pa_os_path_join", IR_STR, [lv])
    rc_temp_push_borrowed(m, f, rv)
    return rv


def mod_call(m: IrMod, f: IrFn, env: Env, n: Node, mod: str, member: str) -> int:
    # R57 T-COV async：asyncio 专路径（run -> pa_asyncio_run，sleep -> pa_asyncio_sleep）。
    if mod == "asyncio":
        return gen_asyncio_call(m, f, env, n, member)
    if mod == "os.path" and member == "join":
        return mod_join_call(m, f, env, n)
    # R61 T-COV B04：operator.index/length_hint 与 os.makedirs 的调用点特化
    # （实参绑定/发射形态在 lower_native2.py；-1 = 不命中回落通用表路径）。
    sp: int = mod_call_special(m, f, env, n, mod, member)
    if sp >= 0:
        return sp
    row: str = mod_fn_row(mod, member)
    if row == "":
        unsup("import " + mod + " member " + member + " (模块成员表未建模)")
    ps: list[str] = mod_row_parts(row)
    sym: str = ps[2]
    ret: str = mod_ty_of(ps[4])
    # R61 T-COV B04：通用实参绑定（关键字实参 + 缺省值 + coerce 两遍序，
    # 与 stage0 Lowerer::bind_args 同口径；见 lower_native2.mod_bind_args）。
    argv: list[int] = mod_bind_args(m, f, env, n, mod, member)
    v: int = e_call_rt(m, f, sym, ret, argv)
    if ret != IR_NONE:
        if is_heap(ret) == 1:
            rc_temp_push_borrowed(m, f, v)
    return v
# ── R60 T-COV B04：collections 容器族（Counter/defaultdict/OrderedDict + deque 方法）──
# stage0 对照：import_stdlib_coll.cpp 的三个构造器 + method_native.cpp 的 TyKind::Deque
# 分支；表/生成器按 stage0 -O0 的 IR 形态逐字节发射，形态不匹配一律 fail-closed。

# from-import 绑定表（Counter/defaultdict/OrderedDict → 成员名）。
COLL_IMP_N: list[str] = []
COLL_IMP_M: list[str] = []

def coll_is_member(mod: str, member: str) -> int:
    if mod != "collections":
        return 0
    if member == "Counter" or member == "defaultdict" or member == "OrderedDict":
        return 1
    return 0

def coll_glob_ty(member: str) -> str:
    # from-import 全局类型文本 = stage0 hoist_globals 的 func 文本（实测）。
    if member == "Counter":
        return "func(list[unknown]) -> dict[unknown, int]"
    if member == "defaultdict":
        return "func(*unknown) -> dict[unknown, unknown]"
    return "func(unknown=?) -> dict[str, unknown]"

def coll_imp_add(bind: str, member: str) -> None:
    i: int = 0
    while i < len(COLL_IMP_N):
        if COLL_IMP_N[i] == bind:
            COLL_IMP_M[i] = member
            return
        i += 1
    COLL_IMP_N.append(bind)
    COLL_IMP_M.append(member)

def coll_imp_member(bind: str) -> str:
    i: int = 0
    while i < len(COLL_IMP_N):
        if COLL_IMP_N[i] == bind:
            return COLL_IMP_M[i]
        i += 1
    return ""

# defaultdict 工厂表：名字|factory 常量码|值类型文本（stage0 import_stdlib_coll.cpp
# 的常量码 + typecheck/call_modules.cpp 的值类型；0 = 非内置工厂）。
COLL_FACT: list[str] = [
    "int|1|int", "float|2|float", "bool|3|bool", "str|4|str",
    "list|5|list[unknown]", "dict|6|dict[unknown, unknown]",
    "set|7|set[unknown]", "tuple|8|tuple[unknown, ...]",
]

def coll_fact_row(nm: str) -> str:
    i: int = 0
    while i < len(COLL_FACT):
        p: list[str] = mod_row_parts(COLL_FACT[i])
        if p[0] == nm:
            return COLL_FACT[i]
        i += 1
    return ""

def coll_factory_code(nm: str) -> int:
    row: str = coll_fact_row(nm)
    if row == "":
        return 0
    return int(mod_row_parts(row)[1])

def coll_factory_ty(nm: str) -> str:
    row: str = coll_fact_row(nm)
    if row == "":
        return ""
    return mod_row_parts(row)[2]

def coll_name_arg(an: Node) -> str:
    # 实参是未遮蔽的内置名（defaultdict(int) 的工厂判定）→ 名字；否则空串。
    if an.kind != "LEAF" or an.head[0:5] != "Name(":
        return ""
    nm: str = head_args(an.head)
    if coll_factory_code(nm) == 0:
        return ""
    return nm

def coll_iter_elem_ty(ty: str) -> str:
    # Counter/OrderedDict 可迭代实参的元素类型：list[T] → T；tuple 各元素 join。
    if ty_is_list_ty(ty) == 1:
        return list_inner_ty(ty)
    if ty_is_tuple_ty(ty) == 1:
        ets: list[str] = tuple_elem_tys(ty)
        if len(ets) == 0:
            return "unknown"
        et: str = ets[0]
        i: int = 1
        while i < len(ets):
            et = infer_join(et, ets[i])
            i += 1
        return et
    return ""

def coll_tuple2_tys(ty: str) -> list[str]:
    # tuple[K, V] → [K, V]；非二元 tuple 返回空列表。
    if ty_is_tuple_ty(ty) != 1:
        return []
    ets: list[str] = tuple_elem_tys(ty)
    if len(ets) != 2:
        return []
    return ets

def coll_expect_off(m: IrMod) -> str:
    # collections 构造器的可迭代实参没有形参类型可回填：stage0 的空 list 字面量
    # 在这里停在 list[unknown]（期望类型置空后的默认），不是 list[int]。
    ex: str = m.expect
    m.expect = "list[unknown]"
    return ex

def coll_ret_ty(m: IrMod, env: Env, n: Node, member: str) -> str:
    # 构造表达式静态类型（stage0 typecheck/call_modules.cpp 的 collections_call）。
    args: list[Node] = maybe_grp(n, "args:")
    if member == "Counter":
        et: str = "unknown"
        if len(args) > 0:
            ex0: str = coll_expect_off(m)
            at: str = expr_type(m, env, args[0])
            m.expect = ex0
            if at == IR_STR:
                et = IR_STR
            else:
                ie: str = coll_iter_elem_ty(at)
                if ie != "":
                    et = ie
        return "dict[" + et + ", " + IR_INT + "]"
    if member == "defaultdict":
        kt: str = "unknown"
        vt: str = "unknown"
        if len(args) > 0:
            fnm: str = coll_name_arg(args[0])
            if fnm != "":
                vt = coll_factory_ty(fnm)
        if len(args) == 2:
            it: str = expr_type(m, env, args[1])
            if ty_is_dict_ty(it) == 1:
                kt = dict_key_ty(it)
                vt = dict_val_ty(it)
        return "dict[" + kt + ", " + vt + "]"
    # OrderedDict
    if len(args) == 0:
        return "dict[" + IR_STR + ", unknown]"
    exo: str = coll_expect_off(m)
    xt: str = expr_type(m, env, args[0])
    m.expect = exo
    if ty_is_dict_ty(xt) == 1:
        return xt
    ie2: str = coll_iter_elem_ty(xt)
    if ie2 != "":
        if ty_is_tuple_ty(ie2) == 1 or ty_is_list_ty(ie2) == 1:
            p: list[str] = []
            if ty_is_tuple_ty(ie2) == 1:
                p = coll_tuple2_tys(ie2)
            else:
                p = [list_inner_ty(ie2)]
            if len(p) == 2:
                return "dict[" + p[0] + ", " + p[1] + "]"
        if ie2 == IR_STR:
            return "dict[" + IR_STR + ", " + IR_STR + "]"
    return "dict[unknown, unknown]"
def coll_dict_new(m: IrMod, f: IrFn, ty: str) -> int:
    # stage0 lower_dict 的空表形态：pa_dict_new(hash_kind, key_own, val_own, hslot, eslot)。
    kt: str = dict_key_ty(ty)
    vt: str = dict_val_ty(ty)
    if kt == "" or vt == "":
        unsup("collections 容器类型 " + ty)
    kk: int = e_const_int(m, f, key_kind_of(kt))
    ko: int = e_const_int(m, f, own_kind_of(kt))
    vo: int = e_const_int(m, f, own_kind_of(vt))
    hs: int = e_const_int(m, f, -1)
    es: int = e_const_int(m, f, -1)
    d: int = e_call_rt(m, f, "pa_dict_new", ty, [kk, ko, vo, hs, es])
    rc_temp_push_borrowed(m, f, d)
    return d
def coll_gen(m: IrMod, f: IrFn, env: Env, n: Node, member: str) -> int:
    if call_has_keywords(n) == 1:
        unsup("collections." + member + "() 不收关键字实参")
    args: list[Node] = maybe_grp(n, "args:")
    ret: str = coll_ret_ty(m, env, n, member)
    if member == "Counter":
        if len(args) != 1:
            unsup("collections.Counter() 实参数")
        ex1: str = coll_expect_off(m)
        at: str = expr_type(m, env, args[0])
        av: int = gen_expr(m, f, env, args[0])
        m.expect = ex1
        et: str = "unknown"
        if at == IR_STR:
            # Counter('abc')：str 先转字符 list（stage0 StrToList + push_temp）。
            av = e_call_rt(m, f, "pa_str_to_list", "list[str]", [av])
            rc_temp_push_borrowed(m, f, av)
            et = IR_STR
        elif ty_is_list_ty(at) == 1:
            # stage0 lower 的 kind 常量只对 List/Str 取元素类型；tuple 实参的
            # 静态类型虽是 dict[join,int]，kind 仍按 unknown（3/2）发。
            et = list_inner_ty(at)
        kk2: int = e_const_int(m, f, key_kind_of(et))
        ko2: int = e_const_int(m, f, own_kind_of(et))
        v: int = e_call_rt(m, f, "pa_collections_counter", ret, [av, kk2, ko2])
        rc_temp_push_borrowed(m, f, v)
        return v
    if member == "defaultdict":
        if len(args) > 2:
            unsup("collections.defaultdict() 实参过多")
        code: int = 0
        if len(args) > 0:
            fnm: str = coll_name_arg(args[0])
            if fnm == "":
                unsup("collections.defaultdict() 工厂实参")
            code = coll_factory_code(fnm)
        d2: int = coll_dict_new(m, f, ret)
        if code > 0:
            cv: int = e_const_int(m, f, code)
            e_call_rt_void(m, f, "pa_dict_set_default_factory", [d2, cv])
        if len(args) == 2:
            init: int = gen_expr(m, f, env, args[1])
            e_call_rt_void(m, f, "pa_dict_update", [d2, init])
        return d2
    # OrderedDict
    if len(args) > 1:
        unsup("collections.OrderedDict() 实参过多")
    if len(args) == 0:
        return coll_dict_new(m, f, ret)
    exo2: str = coll_expect_off(m)
    at2: str = expr_type(m, env, args[0])
    if ty_is_dict_ty(at2) == 1:
        # stage0 委托 builtin dict(x)：dict 实参 → pa_dict_copy。
        src: int = gen_expr(m, f, env, args[0])
        m.expect = exo2
        cp: int = e_call_rt(m, f, "pa_dict_copy", ret, [src])
        rc_temp_push_borrowed(m, f, cp)
        return cp
    m.expect = exo2
    if ty_is_list_ty(at2) != 1:
        unsup("collections.OrderedDict() 实参类型 " + at2)
    kt3: str = dict_key_ty(ret)
    vt3: str = dict_val_ty(ret)
    if kt3 == "" or vt3 == "":
        unsup("collections.OrderedDict() 结果类型 " + ret)
    exo3: str = coll_expect_off(m)
    xs: int = gen_expr(m, f, env, args[0])
    m.expect = exo3
    kk3: int = e_const_int(m, f, key_kind_of(kt3))
    ko3: int = e_const_int(m, f, own_kind_of(kt3))
    vo3: int = e_const_int(m, f, own_kind_of(vt3))
    hs3: int = e_const_int(m, f, -1)
    es3: int = e_const_int(m, f, -1)
    d3: int = e_call_rt(m, f, "pa_dict_from_pairs", ret, [xs, kk3, ko3, vo3, hs3, es3])
    rc_temp_push_borrowed(m, f, d3)
    return d3

# ── deque 方法（stage0 method_native.cpp 的 TyKind::Deque 分支）──────────
def dq_elem_ty(recv_ty: str) -> str:
    # 未标注 deque 的元素类型是 unknown（annotated deque[T] 未建模）。
    return "unknown"
def dq_retain(m: IrMod, f: IrFn, v: int) -> None:
    # stage0 retain_elem(v, ko)：静态堆类型 rc_inc；unknown 走 rc_inc_unknown。
    # （不做 fresh_take——deque 写入点 stage0 直接 retain。）
    vt: str = f.vtypes[v]
    if is_heap(vt) == 1:
        rc_inc(m, f, v)
        return
    if vt == "unknown":
        rc_inc_unknown(m, f, v)
def dq_arg_int(m: IrMod, f: IrFn, env: Env, an: Node) -> int:
    v: int = gen_expr(m, f, env, an)
    return coerce(m, f, v, expr_type(m, env, an), IR_INT)
def dq_meth_ret(attr: str) -> str:
    if attr == "pop" or attr == "popleft":
        return "unknown"
    if attr == "count" or attr == "index" or attr == "maxlen":
        return IR_INT
    if attr == "copy":
        return "collections.deque"
    if attr == "append" or attr == "appendleft" or attr == "extend":
        return IR_NONE
    if attr == "extendleft" or attr == "insert" or attr == "remove":
        return IR_NONE
    if attr == "rotate" or attr == "clear" or attr == "reverse":
        return IR_NONE
    return ""
def dq_meth_gen(m: IrMod, f: IrFn, env: Env, n: Node, fn0: Node, attr: str) -> int:
    if call_has_keywords(n) == 1:
        unsup("deque." + attr + "() 关键字实参未建模")
    args: list[Node] = maybe_grp(n, "args:")
    et: str = dq_elem_ty("collections.deque")
    ko: int = own_kind_of(et)
    if attr == "append" or attr == "appendleft":
        if len(args) != 1:
            unsup("deque." + attr + " 实参数")
        recv: int = gen_expr(m, f, env, fn0.kids[0])
        v: int = gen_expr(m, f, env, args[0])
        dq_retain(m, f, v)
        sym: str = "pa_deque_append"
        if attr == "appendleft":
            sym = "pa_deque_appendleft"
        e_call_rt_void(m, f, sym, [recv, v])
        return e_const_none(m, f)
    if attr == "pop" or attr == "popleft":
        if len(args) != 0:
            unsup("deque." + attr + " 实参数")
        recv2: int = gen_expr(m, f, env, fn0.kids[0])
        sym2: str = "pa_deque_pop"
        if attr == "popleft":
            sym2 = "pa_deque_popleft"
        v2: int = e_call_rt(m, f, sym2, "unknown", [recv2])
        rc_temp_push_unknown(m, f, v2)
        return v2
    if attr == "rotate":
        if len(args) != 1:
            unsup("deque.rotate 实参数")
        recv3: int = gen_expr(m, f, env, fn0.kids[0])
        dv: int = dq_arg_int(m, f, env, args[0])
        e_call_rt_void(m, f, "pa_deque_rotate", [recv3, dv])
        return e_const_none(m, f)
    if attr == "clear" or attr == "reverse":
        if len(args) != 0:
            unsup("deque." + attr + " 实参数")
        recv4: int = gen_expr(m, f, env, fn0.kids[0])
        sym4: str = "pa_deque_clear"
        if attr == "reverse":
            sym4 = "pa_deque_reverse"
        e_call_rt_void(m, f, sym4, [recv4])
        return e_const_none(m, f)
    if attr == "extend" or attr == "extendleft":
        if len(args) != 1:
            unsup("deque." + attr + " 实参数")
        recv5: int = gen_expr(m, f, env, fn0.kids[0])
        xs: int = gen_expr(m, f, env, args[0])
        sym5: str = "pa_deque_extend"
        if attr == "extendleft":
            sym5 = "pa_deque_extendleft"
        e_call_rt_void(m, f, sym5, [recv5, xs])
        return e_const_none(m, f)
    if attr == "insert":
        if len(args) != 2:
            unsup("deque.insert 实参数")
        recv6: int = gen_expr(m, f, env, fn0.kids[0])
        iv: int = dq_arg_int(m, f, env, args[0])
        vv: int = gen_expr(m, f, env, args[1])
        dq_retain(m, f, vv)
        e_call_rt_void(m, f, "pa_deque_insert", [recv6, iv, vv])
        return e_const_none(m, f)
    if attr == "remove" or attr == "count" or attr == "index":
        if len(args) != 1:
            unsup("deque." + attr + " 实参数")
        recv7: int = gen_expr(m, f, env, fn0.kids[0])
        xv: int = gen_expr(m, f, env, args[0])
        kv: int = e_const_int(m, f, key_kind_of("unknown"))  # 第 3 实参=key_kind(et)
        sym7: str = "pa_deque_remove"
        if attr == "count":
            sym7 = "pa_deque_count"
        if attr == "index":
            sym7 = "pa_deque_index"
        if attr == "remove":
            # stage0：remove 的 call_runtime 带 dst（None），随后单独发 const.none。
            e_call_rt(m, f, sym7, IR_NONE, [recv7, xv, kv])
            return e_const_none(m, f)
        v7: int = e_call_rt(m, f, sym7, IR_INT, [recv7, xv, kv])
        return v7
    if attr == "copy":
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
