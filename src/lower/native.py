# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：lower_native.py —— native 成员表与网关降级。
# 顺序契约：lower_import.py → lower_native.py
# ── R43-SPLIT-HEADER 结束 ──
def cls_id_hash(s: str) -> int:
    # fnv1a64（类 id；有符号 int64 文本口径）。
    # 末尾用 cast_u64→cast_i64 归一化符号（pyadamas 的 int 本就是 i64 位模式；
    # CPython 侧 shim 用同两内建做补码回绕，两边一致）。
    data: list[int] = u_utf8(s)
    h: int = 1469598103934665603
    i: int = 0
    while i < len(data):
        h = u_mul64(h ^ data[i], 1099511628211)
        i += 1
    return cast_i64(cast_u64(h))

# ──网关：native 模块成员表（B03 from-import + B04 import 模块）──────────
# 背景：canonical lower 此前只认 sys/time 的少量 native 成员，`import <module>` /
# `from <module> import ...` 一律 fail-closed（语料缺口 B04 179 / B03 41）。
# 本段把『声明式 native 签名』（stdlib/sigs/*.pysig）里标量可降级的
# 成员搬成运行期数据表，并 -O0 的 IR 形态降级：
#   * `import <native>`：无 IR（仅名字声明；语句级 mark vreg 空洞由 gen_stmt 统一）；
#     模块别名（`import os.path as op`）登记为编译期别名；
#   * `from <native> import fn`：模块级全局声明（func 类型，默认参数带 `=?`），
# 调用点发射 `call.rt pa_<mod>_<fn>(...)`（from 名不初始化，同口径）；
#   * `from <native> import const`：全局声明 + import 语句处 const 初始化；
#   * `<mod>.<const>`：常量折叠（const.int/float/str/bool/none）；
# 实参按签名转换，缺省实参补字面量，堆返回值进入临时栈；写槽时需保留引用。
# 表由 stdlib/sigs/*.pysig 机械生成（只收 float/int/bool/str/bytes/None 标量面）；
# 特殊降级成员（sys.exit、os.makedirs、re.search/findall、random.randrange 等）
# 不进表，仍走原专用路径或 fail-closed —— 见 MOD_SPECIAL 与 gen_call 的既有分支。
#
# 口径要点（实测）：
#   * import 原生模块 = 0 条 IR 指令；语句级 mark vreg 空洞由 gen_stmt 统一分配；
#   * from-import 名**总是**占模块级全局槽（hoist_globals 同口径），函数名不初始化；
#   * 全局类型文本：`func(float, float=?) -> float`（有默认值形参标 `=?`）。
#
# 覆盖的 native 模块 = builtin_module（IN import 无 import.module IR 的那些）。
MOD_NATIVE: list[str] = [
    "asyncio", "c", "collections", "datetime", "dylib", "json", "math",
    "net", "operator", "os", "os.path", "pathlib", "random", "re",
    "subprocess", "sys", "time",
]

# 需要按实参类型或平台分派的成员使用专门的降级路径，例如 sys.exit 和 time.strftime。
MOD_SPECIAL: list[str] = [
    "sys.exit", "sys.exc_info", "sys.argv", "sys.executable",
    "sys.float_info", "sys.flags", "sys.version_info", "sys.prefix",
    "sys.exec_prefix", "sys.path", "sys.stdin", "sys.stdout", "sys.stderr",
    # os.environ 走 mod_const_row/emit 的运行期快照（.pysig 表达不了容器常量）；
    # 保留在 SPECIAL 使 mod_scan_import_from 不误入标量常量导入路径。
    "os.environ",
]

# ── 表（stdlib/sigs/*.pysig 机械生成；行格式见各函数注释）──────────────
# MOD_CONSTS 行：mod|member|类型|编码值；编码值 c[0]：i=int(十进制)、f=float
# （float() 可解析）、b=bool(0/1)、s=str；类型 None 时编码值为空。
# MOD_FUNCS 行：mod|member|运行期符号|形参类型(逗号分隔)|返回类型|默认值(逗号分隔)
# 默认值编码同上（空 = 该形参无默认值）。
MOD_CONSTS: list[str] = [
    "math|pi|float|f3.141592653589793",
    "math|e|float|f2.718281828459045",
    "math|tau|float|f6.283185307179586",
    # B04：inf/nan（IR 文本 "inf"/"nan"；asm 位模式在 asm_analysis.f64_bits 特判）。
    "math|inf|float|finf",
    "math|nan|float|fnan",
    # Top-level native modules have a static name and an empty package name.
    "math|__name__|str|smath",
    "math|__package__|str|s",
    "os|F_OK|int|i0",
    "os|X_OK|int|i1",
    "os|W_OK|int|i2",
    "os|R_OK|int|i4",
    "os|sep|str|s/",
    "os|linesep|str|s\n",
    "os|name|str|sposix",
    "os|curdir|str|s.",
    "os|pardir|str|s..",
    "os|altsep|optstr|",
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
    # re 标志位（CPython 3.14 数值；re 常量）。
    "re|I|int|i2",
    "re|IGNORECASE|int|i2",
    "re|M|int|i8",
    "re|MULTILINE|int|i8",
    "re|S|int|i16",
    "re|DOTALL|int|i16",
    "re|X|int|i64",
    "re|VERBOSE|int|i64",
    # datetime 的年界常量（stdlib/sigs/datetime.pysig 同值；CPython 口径）。
    "datetime|MINYEAR|int|i1",
    "datetime|MAXYEAR|int|i9999",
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
    # 数学容器函数 / 元组返回（-O0 均为普通 rt 调用；tuple 返回在 %rax）。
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
    "dylib|load|pa_dylib_load|str|dylib|",
    "dylib|close|pa_dylib_close|dylib|int|",
    "os|system|pa_os_system|str|int|",
    "os|close|pa_os_close|int|None|",
    "os|open|pa_os_open|str,int,int|int|,,i511",
    "os|read|pa_os_read|int,int|bytes|,",
    "os|write|pa_os_write|int,bytes|int|,",
    "os|lseek|pa_os_lseek|int,int,int|int|,,",
    "os|dup|pa_os_dup|int|int|",
    # T-COV B04：os 成员表余项（标量表外成员：容器/union/file 返回 + 专路径）。
    # 类型 token：optstr = "str | None"（os.getenv 的 Optional[str]）；file = IR file 类型。
    "os|listdir|pa_os_listdir|str|list[str]|s.",
    "os|umask|pa_os_umask|int|int|",
    # del os.environ[k] 的 lower 内部专用入口（仅编译器降级合成调用，不进 .pysig）。
    "os|_environ_unset|pa_os_environ_unset|str|None|",
    "os|walk|pa_os_walk|str|list[tuple[str, list[str], list[str]]]|",
    "os|fdopen|pa_os_fdopen|int,str|file|,sr",
    "os|getenv|pa_os_getenv|str,optstr|optstr|,n",
    "os|makedirs|pa_os_makedirs|str,bool|None|,b0",
    "os|urandom|pa_os_urandom|int|bytes|",
    # B04：os.uname()（属性走 pa_os_uname_field(which)，见 uname_field_idx）。
    "os|uname|pa_os_uname||posix.uname_result|",
    "os|strerror|pa_os_strerror|int|str|",
    "os|_disk_usage|pa_os_disk_usage|str|list[int]|",
    "os|replace|pa_os_rename|str,str|None|,",
    # os.stat / os.lstat（运行期是 10 个 int 的 list；属性读 = ListGet）。
    "os|stat|pa_os_stat|str|stat_result|",
    "os|lstat|pa_os_lstat|str|stat_result|",
    "os.path|exists|pa_os_path_exists|str|bool|",
    "os.path|isdir|pa_os_path_isdir|str|bool|",
    "os.path|isfile|pa_os_path_isfile|str|bool|",
    "os.path|islink|pa_os_path_islink|str|bool|",
    "os.path|isabs|pa_os_path_isabs|str|bool|",
    "os.path|commonprefix|pa_os_path_commonprefix|list[str]|str|",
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
    # B04：元组返回的路径函数（heap tuple 返回，调用点进临时栈，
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
    # time 的 struct_time 族（localtime/gmtime/strptime 返回 struct_time）。
    # 形参/返回类型文本与 stdlib/sigs/time.pysig 同口径（struct_time 是 9 个
    # int 的 list 形态：下标 + tm_* 字段）。secs 的缺省哨兵是 -1e300（取当前
    # 时间），与 runtime/rt_time.c 的 pa_time_localtime/gmtime 约定一致。
    "time|localtime|pa_time_localtime|float|struct_time|f-1e300",
    "time|gmtime|pa_time_gmtime|float|struct_time|f-1e300",
    "time|strptime|pa_time_strptime|str,str|struct_time|,",
    # strftime(fmt[, t]) / mktime(t)：第二实参是 9 元组/9 元列表，参数在
    # mod_call_special 里手工装配（声明只负责类型检查放行）。
    "time|strftime|pa_time_strftime|str|str|",
    "time|mktime|pa_time_mktime|tuple[int, ...]|float|",
    "sys|intern|pa_sys_intern|str|str|",
    "sys|getrecursionlimit|pa_sys_getrecursionlimit||int|",
    "sys|setrecursionlimit|pa_sys_setrecursionlimit|int|int|",
    "random|random|pa_random_gnext||float|",
    "random|randint|pa_random_grandint|int,int|int|,",
    "random|uniform|pa_random_guniform|float,float|float|,",
    "random|shuffle|pa_random_gshuffle|list[object]|None|",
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
    # B04：元组返回的套接字函数。
    "net|socketpair|pa_net_socketpair||tuple[int, int]|",
    "net|recvfrom|pa_net_recvfrom|int,int|tuple[bytes, str, int]|,",
]

# 原生名字与 Python 导入共享 PyImportScope；正数留给 Python 成员。
NATIVE_MODULE: int = -2
NATIVE_FUNCTION: int = -3
NATIVE_CONSTANT: int = -4
NATIVE_CLASS: int = -5
NATIVE_FACTORY: int = -6
NATIVE_COLLECTION: int = -7


def mod_row_parts(row: str) -> list[str]:
    # 按 '|' 切行（表内字段不含 '|'；字符串值里的 | 已在生成时排除）。
    return row.split("|")


def mod_split(s: str, sep: str) -> list[str]:
    # All module-table separators are single characters.
    return s.split(sep)


def mod_csv(s: str) -> list[str]:
    # 逗号分隔字段（空串 = 空列表：无默认值时与「全空」区分由调用点处理）。
    out: list[str] = []
    if s == "":
        return out
    return mod_split(s, ",")


def mod_is_native(nm: str) -> bool:
    i: int = 0
    while i < len(MOD_NATIVE):
        if MOD_NATIVE[i] == nm:
            return True
        i += 1
    return False


def mod_member_special(mod: str, member: str) -> bool:
    key: str = mod + "." + member
    i: int = 0
    while i < len(MOD_SPECIAL):
        if MOD_SPECIAL[i] == key:
            return True
        i += 1
    return False


def mod_fn_row(mod: str, member: str) -> str:
    i: int = 0
    while i < len(MOD_FUNCS):
        ps: list[str] = mod_row_parts(MOD_FUNCS[i])
        if ps[0] == mod and ps[1] == member:
            return MOD_FUNCS[i]
        i += 1
    return ""


def mod_const_row(options: LowerOptions, mod: str, member: str) -> str:
    # os.environ 走伪常量行让 mod_resolve_attr/expr_type/expr2 统一命中本模块表
    # （支持 import os as o 别名；编码 env 在 mod_const_emit 专支处理）。
    if mod == "os" and member == "environ":
        return "os|environ|dict[str, str]|env"
    if options.win64 == 1:
        if mod == "os":
            if member == "name":
                return "os|name|str|snt"
            if member == "sep":
                return "os|sep|str|s\\"
            if member == "linesep":
                return "os|linesep|str|s\r\n"
            if member == "altsep":
                return "os|altsep|optstr|s/"
            if member == "pathsep":
                return "os|pathsep|str|s;"
            if member == "devnull":
                return "os|devnull|str|snul"
        elif mod == "sys" and member == "platform":
            return "sys|platform|str|swin32"
    i: int = 0
    while i < len(MOD_CONSTS):
        ps: list[str] = mod_row_parts(MOD_CONSTS[i])
        if ps[0] == mod and ps[1] == member:
            return MOD_CONSTS[i]
        i += 1
    return ""


def mod_ty_of(s: str) -> str:
    if s == "dylib":
        return s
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
    # 声明里的容器/元组类型文本 IR 文本逐字相同，直接透传
    # （list[str]、tuple[str, str]、tuple[float, int] 等；值面由调用点按既有
    # RC 口径处理：堆返回进临时栈、tuple 下标走 index.get）。
    if len(s) > 5 and (s.startswith("list[") or s.startswith("dict[")):
        return s
    if len(s) > 6 and s.startswith("tuple["):
        return s
    # B04：native 特殊结果对象（os.uname 的 posix.uname_result）。
    if s == "posix.uname_result":
        return s
    # time.struct_time（TyKind::StructTime 的 type_name 同文本）。
    if s == "struct_time":
        return IR_STRUCT_TIME
    # os.stat_result（TyKind::StatResult 的 type_name 同文本）。
    if s == "stat_result":
        return IR_STAT_RESULT
    # T-COV B04：Optional[str]（os.getenv 的 str | None）与 file（os.fdopen）。
    if s == "optstr":
        return "str | None"
    if s == "file":
        return IR_FILE
    return IR_NONE


def uname_field_idx(attr: str) -> int:
    # + uname 字段序。
    names: list[str] = ["sysname", "nodename", "release", "version", "machine"]
    for i, item in enumerate(names):
        if item == attr:
            return i
    return -1


# ── time.struct_time────────────────────
# 运行期就是「9 个 int 的 list」（runtime/rt_time.c 的 tm_to_tuple），所以：
#   * 下标读 = pa_list_get(recv, idx)（负下标归一、越界抛 IndexError）；
#   * 切片 = pa_list_slice（结果仍是 9 元 int 元组的 list 形态）；
# tm_* 字段读取按存储顺序索引列表。
def struct_time_field_idx(attr: str) -> int:
    # 字段从 tm_year 到 tm_isdst，共九项。
    names: list[str] = ["tm_year", "tm_mon",  "tm_mday", "tm_hour",
                         "tm_min",  "tm_sec",  "tm_wday", "tm_yday",
                         "tm_isdst"]
    for i, item in enumerate(names):
        if item == attr:
            return i
    return -1


def stat_result_field_idx(attr: str) -> int:
    # 前 10 项与 CPython stat_result 的十个整数项一致；尾部追加三个纳秒字段。
    names: list[str] = ["st_mode",  "st_ino",  "st_dev",   "st_nlink",
                         "st_uid",   "st_gid",  "st_size",  "st_atime",
                         "st_mtime", "st_ctime",
                         "st_atime_ns", "st_mtime_ns", "st_ctime_ns"]
    for i, item in enumerate(names):
        if item == attr:
            return i
    return -1


def mod_alias_add(imports_ctx: PyImportContext, bind: str, mod: str) -> None:
    mod_glob_add(imports_ctx, bind, mod, "", NATIVE_MODULE, "")


def mod_alias_find(imports_ctx: PyImportContext, bind: str) -> str:
    return py_lookup(imports_ctx, bind).native_qualifier


def mod_glob_add(imports_ctx: PyImportContext, bind: str, mod: str, member: str, kind: int, ty: str) -> None:
    scope: PyImportScope = py_scope_current(imports_ctx)
    binding: PySymbolBinding = PySymbolBinding(bind, mod, member, kind, ty)
    if kind == NATIVE_MODULE:
        binding.native_qualifier = mod
    elif kind == NATIVE_FUNCTION and bind in scope.symbols:
        # 原生接口允许同一作用域显式导入模块及其同名函数：
        # time() 与 time.CLOCK_REALTIME 共存。不能从外层或其他模块继承。
        if scope.symbols[bind].native_qualifier == mod and member == bind:
            binding.native_qualifier = mod
    scope.symbols[bind] = binding


def mod_glob_ty(imports_ctx: PyImportContext, nm: str) -> str:
    binding: PySymbolBinding = py_lookup(imports_ctx, nm)
    if binding.kind in (NATIVE_FUNCTION, NATIVE_CONSTANT, NATIVE_CLASS, NATIVE_FACTORY, NATIVE_COLLECTION):
        return binding.ty
    return ""


def mod_imp_fn_find(imports_ctx: PyImportContext, bind: str) -> PySymbolBinding:
    binding: PySymbolBinding = py_lookup(imports_ctx, bind)
    if binding.kind == NATIVE_FUNCTION:
        return binding
    return PY_UNBOUND


def mod_func_ty_text(row: str) -> str:
    # from-import native 函数的全局类型文本：func(...) 带默认值标记 `=?`。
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
    # 缺省实参 / 常量初始化：按编码值发射完全相同的 const 指令。
    if ty == IR_FLOAT:
        return e_const_float(m, f, float(enc[1:len(enc)]))
    if ty == IR_INT:
        return e_const_int(m, f, int(enc[1:len(enc)]))
    if ty == IR_BOOL:
        bv: int = 0
        if enc == "b1":
            bv = 1
        return e_const_bool(m, f, bv)
    if ty == IR_STR or (ty == "str | None" and enc[0:1] == "s"):
        # optstr（str | None）的非空 s 编码给字符串常量（如 Win64 os.altsep='/'），
        # 空编码/None 编码落到下方 const.none。
        return e_const_str(m, f, intern_str(m, enc[1:len(enc)]))
    return e_const_none(m, f)


def mod_const_emit(m: IrMod, f: IrFn, mod: str, member: str) -> int:
    if mod == "os" and member == "environ":
        # 每次访问重新构造进程环境快照 dict[str,str]（+1 进临时栈）。
        envv: int = e_call_rt(m, f, "pa_os_environ", "dict[str, str]", [])
        rc_temp_push(m, f, envv)
        return envv
    row: str = mod_const_row(m.options, mod, member)
    if row == "":
        unsup("import " + mod + " member " + member + " (模块成员表未建模)")
    ps: list[str] = mod_row_parts(row)
    return mod_default_emit(m, f, mod_ty_of(ps[2]), ps[3])


def mod_const_ty(options: LowerOptions, mod: str, member: str) -> str:
    row: str = mod_const_row(options, mod, member)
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
    # from-import 绑定名调用的结果类型：asyncio 成员按 asyncio_call 规则，
    # 其余走 native 成员表。
    if mod == "c":
        return lazy_result(m, env, n)
    if mod == "asyncio":
        return asyncio_call_ret(m, env, n, member)
    if mod == "json":
        return json_ret(m, env, n, member)
    # random 的 rng 首参成员（getrandbits/randrange）不在 MOD_FUNCS。
    if mod == "random" and rnd_imp_row(member) != "":
        return IR_INT
    # operator 成员按实参特化返回类型。
    if mod == "operator":
        return mod_special_ret_ty(m, env, n, mod, member)
    return mod_fn_ret_ty(mod, member)


def mod_node_module(imports_ctx: PyImportContext, n: Node) -> str:
    # 把 `os` / `os.path` 形态的模块引用解析成模块名（依赖 import 别名表）。
    if is_name_expr(n):
        return mod_alias_find(imports_ctx, head_args(n.head))
    if is_attribute_expr(n):
        base: str = mod_node_module(imports_ctx, n.kids[0])
        if base == "":
            return ""
        sub: str = base + "." + n.head[11:len(n.head) - 1]
        if mod_is_native(sub):
            return sub
    return ""


def mod_resolve_attr(imports_ctx: PyImportContext, n: Node) -> PyMemberRef:
    # Attribute 节点解析：0=不是 native 模块成员（回落原路径）、1=命中本表、
    # 2=模块已识别但该成员未建模（fail-closed，错误归 B04 模块成员表）。
    if not is_attribute_expr(n):
        return PY_NO_MEMBER
    mod: str = mod_node_module(imports_ctx, n.kids[0])
    if mod == "":
        return PY_NO_MEMBER
    nm: str = n.head[11:len(n.head) - 1]
    if mod == "os" and nm == "environ":
        return PyMemberRef(mod, nm, 1)
    if mod_member_special(mod, nm) and not (mod == "sys" and nm == "exc_info"):
        return PY_NO_MEMBER
    if mod == "json" or (mod == "sys" and nm == "exc_info"):
        return PyMemberRef(mod, nm, 1)
    # T-COV async：asyncio.run/sleep 是 lower 专路径（不是普通 native 表成员），
    # 这里返回 1 让 gen_call 走 mod_call 的 asyncio 分派。
    # asyncio 模块成员表（+ ）；
    # 都是 lower 专路径（不是普通 native 表成员），返回 1 让 gen_call 走 asyncio 分派。
    if mod == "asyncio" and asyncio_name_ok(nm) == 1:
        return PyMemberRef(mod, nm, 1)
    if mod_fn_row(mod, nm) != "":
        return PyMemberRef(mod, nm, 1)
    if mod_const_row(imports_ctx.options, mod, nm) != "":
        return PyMemberRef(mod, nm, 1)
    if mod == "os.path" and nm == "join":
        return PyMemberRef(mod, nm, 1)
    # T-COV B04：operator 的调用点特化成员（不是表成员：结果类型按实参）。
    if mod == "operator":
        if operator_special_member(nm):
            return PyMemberRef(mod, nm, 1)
    # 模块链：random 的 rng 首参成员（import_native 手工装配；
    # 实参在 mod_call_special 发射，返回类型 int/float）。
    if mod == "random" and (nm in ("getrandbits", "randrange")):
        return PyMemberRef(mod, nm, 1)
    if mod == "random" and rnd_extra_member(nm):
        return PyMemberRef(mod, nm, 1)
    return PyMemberRef(mod, nm, 2)


def mod_is_environ_ref(imports_ctx: PyImportContext, n: Node) -> bool:
    # 静态可识别的 `os.environ`（含 `import os as o` 的 `o.environ`）属性节点。
    if not is_attribute_expr(n):
        return False
    if n.head[11:len(n.head) - 1] != "environ":
        return False
    return mod_node_module(imports_ctx, n.kids[0]) == "os"


def mod_resolve_call_name(imports_ctx: PyImportContext, cnm: str) -> PyMemberRef:
    binding: PySymbolBinding = mod_imp_fn_find(imports_ctx, cnm)
    if binding.kind == NATIVE_FUNCTION:
        return PyMemberRef(binding.mod, binding.member, 1)
    return PY_NO_MEMBER


def mod_import_items(h: str) -> list[PyImportItem]:
    items: list[PyImportItem] = pymod_parse_import_head(h)
    for item in items:
        if (item.bind == item.mod and item.mod.find(".") >= 0) or not mod_is_native(item.mod):
            unsup("import " + item.mod)
    return items


def mod_scan_import_lazy(imports_ctx: PyImportContext, h: str) -> None:
    for item in pymod_parse_import_head(h):
        if mod_is_native(item.mod):
            mod_alias_add(imports_ctx, item.bind, item.mod)


def mod_scan_import_from(imports_ctx: PyImportContext, st: Node) -> None:
    # 惰性版 from-import 预扫描：登记可建模成员的全局类型/函数别名，不报错
    # （未知模块/成员留给 gen_stmt 按语句顺序 fail-closed）。
    h: str = st.head
    mod: str = h[11:len(h) - 1]
    if not mod_is_native(mod):
        return
    labels: list[str] = st.labels
    if len(labels) == 1:
        if labels[0] == "*":
            return
    for i, nm in enumerate(labels):
        if mod_scan_extra(imports_ctx, st, i, mod, nm) == 1 or mod_member_special(mod, nm):
            continue
        bind: str = st.imp_names[i] if i < len(st.imp_names) else nm
        ty: str = ""
        if mod == "asyncio":
            ty = asyncio_imp_ty(nm)
        elif mod == "os.path" and nm == "join":
            ty = "func(*str) -> str"
        elif mod == "c":
            ty = "func(*unknown) -> None"
        elif natcls_scan_from(imports_ctx, mod, nm, bind):
            continue
        elif mod == "random" and rnd_imp_row(nm) != "":
            ty = mod_row_parts(rnd_imp_row(nm))[1]
        else:
            row: str = mod_fn_row(mod, nm)
            if row != "":
                ty = mod_func_ty_text(row)
            else:
                cty: str = mod_const_ty(imports_ctx.options, mod, nm)
                if cty != "":
                    mod_glob_add(imports_ctx, bind, mod, nm, NATIVE_CONSTANT, cty)
        if ty != "":
            mod_glob_add(imports_ctx, bind, mod, nm, NATIVE_FUNCTION, ty)


def mod_scan_imports(imports_ctx: PyImportContext, stmts: list[Node]) -> None:
    # 在当前作用域内预登记原生导入；不进入嵌套函数，不提前报告不支持的成员。
    i: int = 0
    while i < len(stmts):
        st: Node = stmts[i]
        k: str = st.kind
        if k == "LEAF":
            h: str = st.head
            if h.startswith("Import "):
                mod_scan_import_lazy(imports_ctx, h)
            elif h.startswith("ImportFrom("):
                mod_scan_import_from(imports_ctx, st)
        elif k in ("IF", "WHILE", "FOR"):
            j2: int = 0
            while j2 < len(st.groups):
                lab: str = st.groups[j2].label
                if lab in ("body:", "orelse:"):
                    mod_scan_imports(imports_ctx, st.groups[j2].kids)
                j2 += 1
        i += 1


def gen_dunder_unary_vreg(m: IrMod, f: IrFn, v: int, oty: str, name: str) -> int:
    # 已求值操作数的一元 dunder 调用（native 实参 coerce 复用；-1 = 不匹配）。
    ci: int = cls_find(m.imports, oty)
    if ci >= 0 and m.imports.registry.items[ci].is_exc == 0:
        mi: int = cls_lk_find(m.imports.registry.items[ci], name)
        if mi < 0 or not dunder_lk_sig_ok(m.imports, m.imports.registry.items[ci], mi, 0):
            return -1
        ret: str = m.imports.registry.items[ci].lk_rets[mi]
        if ret == "":
            ret = "unknown"
        res: int = e_vcall(m, f, m.imports.registry.items[ci].lk_slots[mi], ret, [v])
        rc_method_result(m, f, res, ret)
        return res
    pci: int = pymodcls_by_ty(m.imports, oty)
    if pci >= 0:
        row: int = pymodcls_method_row(m.imports, pci, name)
        if row < 0 or m.imports.methods[row].kind != 0 or len(m.imports.methods[row].signature.params) != 0:
            return -1
        ret2: str = m.imports.methods[row].signature.ret
        if ret2 == "":
            return -1
        res2: int = e_vcall(m, f, m.imports.methods[row].slot, ret2, [v])
        rc_method_result(m, f, res2, ret2)
        return res2
    return -1


def mod_coerce_raw(m: IrMod, f: IrFn, av: int, aty: str, want: str) -> int:
    # 已求值实参按签名 coerce：bind_args 同口径（int→float 发 convert；
    # bool 是 int 子类型，不发指令；其余类型不匹配 fail-closed）。
    if aty == want:
        return av
    # T-COV B04：str/None -> Optional[str]（os.getenv 的形参/默认值口径）。
    if want == "str | None":
        if aty == IR_STR or aty == IR_NONE:
            return av
    # T-COV B04：path-like 协议（0.951）—— Path -> str 走 pa_path_str
    # 实际转换（只放宽 assignable 不转换会把 Path 指针当字符串读）。
    if want == IR_STR and aty == "pathlib.Path":
        pv: int = e_call_rt(m, f, "pa_path_str", IR_STR, [av])
        rc_temp_push(m, f, pv)
        return pv
    if want == IR_FLOAT:
        if aty == IR_INT or aty == IR_BOOL:
            return builder_def(m, f, IR_FLOAT, rec_unary("convert", av))
        if aty == "unknown" or aty == "object" or aty == "Any" or aty == "" or ty_union_domain(aty) == 1:
            return e_call_rt(m, f, "pa_any_to_f64", IR_FLOAT, [av])
        if dunder_unary_ret(m.imports, "__float__", aty) == IR_FLOAT:
            fv: int = gen_dunder_unary_vreg(m, f, av, aty, "__float__")
            if fv >= 0:
                return fv
    if want == IR_INT and aty == IR_BOOL:
        return av
    if want == "list[object]" and aty == "list[unknown]":
        return av
    unsup("native 调用实参类型 " + aty + " -> " + want)
    return -1


def mod_arg(m: IrMod, f: IrFn, env: Env, an: Node, want: str) -> int:
    aty: str = expr_type(m, env, an)
    av: int = gen_expr(m, f, env, an)
    return mod_coerce_raw(m, f, av, aty, want)


def mod_join_call(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    # os.path.join(*parts)：bind_args 的变长实参装配（pa_list_new(0, 1)
    # + 逐元素 retain+append），结果串进临时栈。
    args: list[Node] = maybe_grp(n, "args:")
    if not args:
        unsup("os.path.join 需要至少 1 个实参")
    lv: int = -1
    i: int = 0
    while i < len(args):
        aty: str = expr_type(m, env, args[i])
        av: int = gen_expr(m, f, env, args[i])
        # Path 实参按 path-like 协议转 str（bind_args 的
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
    # T-COV async：asyncio 专路径（run -> pa_asyncio_run，sleep -> pa_asyncio_sleep）。
    if mod == "c":
        return lazy_invoke(m, f, env, n, member, -1)
    if mod == "asyncio":
        return gen_asyncio_call(m, f, env, n, member)
    if mod == "json":
        return json_call(m, f, env, n, member)
    if mod == "os.path" and member == "join":
        return mod_join_call(m, f, env, n)
    # T-COV B04：operator.index/length_hint 与 os.makedirs 的调用点特化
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
    # T-COV B04：通用实参绑定（关键字实参 + 缺省值 + coerce 两遍序，
    # Lowerer::bind_args 同口径；见 lower_native2.mod_bind_args）。
    argv: list[int] = mod_bind_args(m, f, env, n, mod, member)
    v: int = e_call_rt(m, f, sym, ret, argv)
    if ret != IR_NONE:
        if is_heap(m.imports, ret) == 1:
            rc_temp_push_borrowed(m, f, v)
    return v
# ── T-COV B04：collections 容器族（Counter/defaultdict/OrderedDict + deque 方法）──
# 对照：三个构造器 + TyKind::Deque
# 分支；表/生成器 -O0 的 IR 形态逐字节发射，形态不匹配一律 fail-closed。

def coll_is_member(mod: str, member: str) -> bool:
    if mod != "collections":
        return False
    if member in ("Counter", "defaultdict", "OrderedDict"):
        return True
    return False

def coll_glob_ty(member: str) -> str:
    # from-import 全局类型文本 = hoist_globals 的 func 文本（实测）。
    if member == "Counter":
        return "func(list[unknown]) -> dict[unknown, int]"
    if member == "defaultdict":
        return "func(*unknown) -> dict[unknown, unknown]"
    return "func(unknown=?) -> dict[str, unknown]"

def coll_imp_add(imports_ctx: PyImportContext, bind: str, member: str) -> None:
    mod_glob_add(imports_ctx, bind, "collections", member, NATIVE_COLLECTION, coll_glob_ty(member))


def coll_imp_member(imports_ctx: PyImportContext, bind: str) -> str:
    binding: PySymbolBinding = py_lookup(imports_ctx, bind)
    if binding.kind == NATIVE_COLLECTION:
        return binding.member
    return ""

# defaultdict 工厂表：名字|factory 常量码|值类型文本（
# 的常量码 + 值类型；0 = 非内置工厂）。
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
    if not is_name_expr(an):
        return ""
    nm: str = head_args(an.head)
    if coll_factory_code(nm) == 0:
        return ""
    return nm

def coll_is_none_arg(an: Node) -> bool:
    # defaultdict(None)：
    # `none && none->ck == Constant::CK::None` 分支 —— 与普通 dict 一样，
    # 缺省读取抛 KeyError（不挂工厂）。这里只判形状，不改求值顺序。
    if an.kind == "LEAF" and an.head == "Constant(None)":
        return True
    return False

def coll_iter_elem_ty(scope_ctx: PyImportContext, ty: str) -> str:
    # Counter/OrderedDict 可迭代实参的元素类型：list[T] → T；tuple 各元素 join。
    if ty_is_list_ty(ty) == 1:
        return scope_ctx.semantic.types.list_element(ty)
    if ty_is_tuple_ty(ty) == 1:
        ets: list[str] = scope_ctx.semantic.types.tuple_elements(ty)
        if not ets:
            return "unknown"
        et: str = ets[0]
        i: int = 1
        while i < len(ets):
            et = infer_join(et, ets[i])
            i += 1
        return et
    return ""

def coll_tuple2_tys(scope_ctx: PyImportContext, ty: str) -> list[str]:
    # tuple[K, V] → [K, V]；非二元 tuple 返回空列表。
    if ty_is_tuple_ty(ty) != 1:
        return []
    ets: list[str] = scope_ctx.semantic.types.tuple_elements(ty)
    if len(ets) != 2:
        return []
    return ets

def coll_expect_off(m: IrMod) -> str:
    # collections 构造器的可迭代实参没有形参类型可回填：空 list 字面量
    # 在这里停在 list[unknown]（期望类型置空后的默认），不是 list[int]。
    ex: str = m.expect
    m.expect = "list[unknown]"
    return ex

def coll_ret_ty(m: IrMod, env: Env, n: Node, member: str) -> str:
    # 构造表达式静态类型（collections_call）。
    args: list[Node] = maybe_grp(n, "args:")
    if member == "Counter":
        et: str = "unknown"
        if args:
            ex0: str = coll_expect_off(m)
            at: str = expr_type(m, env, args[0])
            m.expect = ex0
            if at == IR_STR:
                et = IR_STR
            else:
                ie: str = coll_iter_elem_ty(m.imports, at)
                if ie != "":
                    et = ie
        return "dict[" + et + ", " + IR_INT + "]"
    if member == "defaultdict":
        kt: str = "unknown"
        vt: str = "unknown"
        if args:
            fnm: str = coll_name_arg(args[0])
            if fnm != "":
                vt = coll_factory_ty(fnm)
        if len(args) == 2:
            it: str = expr_type(m, env, args[1])
            if ty_is_dict_ty(it):
                kt = m.semantic.types.dict_key(it)
                vt = m.semantic.types.dict_value(it)
        return "dict[" + kt + ", " + vt + "]"
    # OrderedDict
    if not args:
        return "dict[" + IR_STR + ", unknown]"
    exo: str = coll_expect_off(m)
    xt: str = expr_type(m, env, args[0])
    m.expect = exo
    if ty_is_dict_ty(xt):
        return xt
    ie2: str = coll_iter_elem_ty(m.imports, xt)
    if ie2 != "":
        if ty_is_tuple_ty(ie2) == 1 or ty_is_list_ty(ie2) == 1:
            p: list[str] = []
            if ty_is_tuple_ty(ie2) == 1:
                p = coll_tuple2_tys(m.imports, ie2)
            else:
                p = [m.semantic.types.list_element(ie2)]
            if len(p) == 2:
                return "dict[" + p[0] + ", " + p[1] + "]"
        if ie2 == IR_STR:
            return "dict[" + IR_STR + ", " + IR_STR + "]"
    return "dict[unknown, unknown]"
def coll_dict_new(m: IrMod, f: IrFn, ty: str) -> int:
    # lower_dict 的空表形态：pa_dict_new(hash_kind, key_own, val_own, hslot, eslot)。
    kt: str = m.semantic.types.dict_key(ty)
    vt: str = m.semantic.types.dict_value(ty)
    if kt == "" or vt == "":
        unsup("collections 容器类型 " + ty)
    kk: int = e_const_int(m, f, key_kind_of(kt))
    ko: int = e_const_int(m, f, own_kind_of(m.imports, kt))
    vo: int = e_const_int(m, f, own_kind_of(m.imports, vt))
    hs: int = e_const_int(m, f, -1)
    es: int = e_const_int(m, f, -1)
    d: int = e_call_rt(m, f, "pa_dict_new", ty, [kk, ko, vo, hs, es])
    mark_dict_typed(m, f, d, ty)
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
            # Counter('abc')：str 先转字符 list（StrToList + push_temp）。
            av = e_call_rt(m, f, "pa_str_to_list", "list[str]", [av])
            rc_temp_push_borrowed(m, f, av)
            et = IR_STR
        elif ty_is_list_ty(at) == 1:
            # lower 的 kind 常量只对 List/Str 取元素类型；tuple 实参的
            # 静态类型虽是 dict[join,int]，kind 仍按 unknown（3/2）发。
            et = m.semantic.types.list_element(at)
        kk2: int = e_const_int(m, f, key_kind_of(et))
        ko2: int = e_const_int(m, f, own_kind_of(m.imports, et))
        v: int = e_call_rt(m, f, "pa_collections_counter", ret, [av, kk2, ko2])
        rc_temp_push_borrowed(m, f, v)
        return v
    if member == "defaultdict":
        if len(args) > 2:
            unsup("collections.defaultdict() 实参过多")
        code: int = 0
        if args:
            if coll_is_none_arg(args[0]):
                # defaultdict(None)：不挂工厂（缺省读抛 KeyError）。
                # 仍先求值 None 实参（const.none 是死指令，IR 里保留）。
                gen_expr(m, f, env, args[0])
            else:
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
    if not args:
        return coll_dict_new(m, f, ret)
    exo2: str = coll_expect_off(m)
    at2: str = expr_type(m, env, args[0])
    if ty_is_dict_ty(at2):
        # 委托 builtin dict(x)：dict 实参 → pa_dict_copy。
        src: int = gen_expr(m, f, env, args[0])
        m.expect = exo2
        cp: int = e_call_rt(m, f, "pa_dict_copy", ret, [src])
        rc_temp_push_borrowed(m, f, cp)
        return cp
    m.expect = exo2
    if ty_is_list_ty(at2) != 1:
        unsup("collections.OrderedDict() 实参类型 " + at2)
    kt3: str = m.semantic.types.dict_key(ret)
    vt3: str = m.semantic.types.dict_value(ret)
    if kt3 == "" or vt3 == "":
        unsup("collections.OrderedDict() 结果类型 " + ret)
    exo3: str = coll_expect_off(m)
    xs: int = gen_expr(m, f, env, args[0])
    m.expect = exo3
    kk3: int = e_const_int(m, f, key_kind_of(kt3))
    ko3: int = e_const_int(m, f, own_kind_of(m.imports, kt3))
    vo3: int = e_const_int(m, f, own_kind_of(m.imports, vt3))
    hs3: int = e_const_int(m, f, -1)
    es3: int = e_const_int(m, f, -1)
    d3: int = e_call_rt(m, f, "pa_dict_from_pairs", ret, [xs, kk3, ko3, vo3, hs3, es3])
    mark_dict_typed(m, f, d3, ret)
    rc_temp_push_borrowed(m, f, d3)
    return d3

# ── deque 方法（TyKind::Deque 分支）──────────
def dq_elem_ty(recv_ty: str) -> str:
    # 未标注 deque 的元素类型是 unknown（annotated deque[T] 未建模）。
    return "unknown"
