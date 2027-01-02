# Compiler shard (concatenation order defined in tools/selfhost_manifest.py).


class TargetABI:
    def __init__(self, target_name: str) -> None:
        is_w: int = 1 if target_name == "x86_64-win64" else 0
        self.name: str = target_name
        self.arch: str = "aarch64" if target_name == "aarch64-linux" else "x86_64"
        self.stack_align: int = 16
        self.win64: int = is_w
        self.gnu_cfi: int = 0 if is_w == 1 else 1
        self.positional: int = is_w
        self.shadow_space: int = 32 if is_w == 1 else 0
        self.n_arg_int: int = 4 if is_w == 1 else 6
        self.n_arg_fp: int = 4 if is_w == 1 else 8
        self.fp_prefix: str = "d" if self.arch == "aarch64" else "%xmm"
        self.result_int: str = "x0" if self.arch == "aarch64" else "%rax"
        self.result_fp: str = self.fp_prefix + "0"
        self.stack_slot: int = 8
        self.arg_int: list[str] = ["%rcx", "%rdx", "%r8", "%r9"] if is_w == 1 else ["%rdi", "%rsi", "%rdx", "%rcx", "%r8", "%r9"]
        self.arg_int32: list[str] = ["%ecx", "%edx", "%r8d", "%r9d"] if is_w == 1 else ["%edi", "%esi", "%edx", "%ecx", "%r8d", "%r9d"]
        self.arg_int16: list[str] = ["%cx", "%dx", "%r8w", "%r9w"] if is_w == 1 else ["%di", "%si", "%dx", "%cx", "%r8w", "%r9w"]
        self.arg_int8: list[str] = ["%cl", "%dl", "%r8b", "%r9b"] if is_w == 1 else ["%dil", "%sil", "%dl", "%cl", "%r8b", "%r9b"]
        self.scratch_len: str = "%r10" if is_w == 1 else "%rcx"
        self.scratch_ptr: str = "%r11" if is_w == 1 else "%rdx"
        self.scratch_val: str = "%rax" if is_w == 1 else "%r8"
        self.scratch_field: str = "%r10" if is_w == 1 else "%rcx"
        self.div_reg: str = "%r10" if is_w == 1 else "%rcx"
        self.setjmp_sym: str = "pa_win_setjmp" if is_w == 1 else "_setjmp"
        self.longjmp_sym: str = "pa_win_longjmp" if is_w == 1 else "_longjmp"
        self.var_caller: list[str] = [] if is_w == 1 else ["%r11"]
        # Win64 treats %rsi and %rdi as callee-saved, providing 8 GPR slot registers.
        self.slot_regs: list[str] = (["%rbx", "%r12", "%r13", "%r14", "%r15", "%rbp", "%rsi", "%rdi"]
                                     if is_w == 1 else ["%rbx", "%r12", "%r13", "%r14", "%r15", "%rbp"])
        self.max_slot_regs: int = len(self.slot_regs)
        if self.arch == "aarch64":
            self.n_arg_int = 8
            self.arg_int = ["x0", "x1", "x2", "x3", "x4", "x5", "x6", "x7"]
            self.arg_int32 = ["w0", "w1", "w2", "w3", "w4", "w5", "w6", "w7"]
            self.arg_int16 = self.arg_int32
            self.arg_int8 = self.arg_int32
            self.scratch_len = "x9"
            self.scratch_ptr = "x10"
            self.scratch_val = "x11"
            self.scratch_field = "x12"
            self.div_reg = "x13"
            self.var_caller = []


ABI_SYSV: TargetABI = TargetABI("x86_64-sysv")
ABI_WIN64: TargetABI = TargetABI("x86_64-win64")

ABI_AARCH64: TargetABI = TargetABI("aarch64-linux")

class TargetSpec:
    """Single description of a target platform: ABI, object format, toolchain, runtime, and capability flags."""

    def __init__(self, name: str, aliases: list[str], os_name: str,
                 abi: TargetABI, object_format: str, exe_suffix: str,
                 obj_suffix: str, run_name: str,
                 cc_env: str, cc_env_win: str,
                 cc_default_unix: str, cc_default_win: str,
                 as_env: str, as_default: str,
                 runtime_env: str, runtime_env_alt: str,
                 runtime_names: list[str], runtime_min_names: list[str],
                 runtime_label: str, strict_runtime_env: int,
                 asan_env: str, asan_names: list[str],
                 link_libs: list[str], link_stack: str, link_init_symbol: str,
                 runner: str, asan_ok: int, cdecl_long_bits: int,
                 zero_cost_eh: bool, runtime_profile: str) -> None:
        self.name: str = name
        self.aliases: list[str] = aliases
        self.os_name: str = os_name
        self.abi: TargetABI = abi
        self.object_format: str = object_format
        self.exe_suffix: str = exe_suffix
        self.obj_suffix: str = obj_suffix
        self.run_name: str = run_name
        self.cc_env: str = cc_env
        self.cc_env_win: str = cc_env_win
        self.cc_default_unix: str = cc_default_unix
        self.cc_default_win: str = cc_default_win
        self.as_env: str = as_env
        self.as_default: str = as_default
        self.runtime_env: str = runtime_env
        self.runtime_env_alt: str = runtime_env_alt
        self.runtime_names: list[str] = runtime_names
        self.runtime_min_names: list[str] = runtime_min_names
        self.runtime_label: str = runtime_label
        self.strict_runtime_env: int = strict_runtime_env
        self.asan_env: str = asan_env
        self.asan_names: list[str] = asan_names
        self.link_libs: list[str] = link_libs
        self.link_stack: str = link_stack
        self.link_init_symbol: str = link_init_symbol
        self.runner: str = runner
        self.asan_ok: int = asan_ok
        self.cdecl_long_bits: int = cdecl_long_bits
        self.zero_cost_eh: bool = zero_cost_eh
        self.runtime_profile: str = runtime_profile


TARGET_SYSV: TargetSpec = TargetSpec(
    "x86_64-sysv", ["sysv", "x86_64-sysv", "linux"], "linux",
    ABI_SYSV, "elf", "", ".o", "prog.bin",
    "PYADAMAS_CC", "PYADAMAS_CC", "cc", "cc",
    "PYADAMAS_AS", "as",
    "PYADAMAS_RT_O", "BOOTSTRAP_RT_O",
    ["rt.o"], [], "runtime object", 0,
    "PYADAMAS_RT_ASAN_O", ["rt_asan.o"],
    ["-ldl", "-lm", "-lpthread"], "", "",
    "", 1, 64, True, "full")

TARGET_WIN64: TargetSpec = TargetSpec(
    "x86_64-win64", ["win64", "x86_64-win64", "windows"], "windows",
    ABI_WIN64, "coff", ".exe", ".o", "prog.exe",
    "PYADAMAS_CROSS_CC", "PYADAMAS_CC", "x86_64-w64-mingw32-gcc", "gcc",
    "PYADAMAS_WIN64_AS", "",
    "PYADAMAS_WIN64_RT", "PYADAMAS_WIN64_RT_A",
    ["rt_win64_full.a", "win64/rt_win64_full.a"],
    ["rt_win_min.o", "win64/rt_win_min.o"], "Win64 runtime object", 1,
    "", [],
    ["-lws2_32", "-ladvapi32"], "-Wl,--stack,16777216", "pa_win32_init",
    "wine", 0, 32, False, "full")

TARGET_AARCH64: TargetSpec = TargetSpec(
    "aarch64-linux", ["aarch64-linux", "arm64", "aarch64"], "linux",
    ABI_AARCH64, "elf", "", ".o", "prog.bin",
    "PYADAMAS_ARM64_CC", "", "aarch64-linux-gnu-gcc", "aarch64-linux-gnu-gcc",
    "PYADAMAS_ARM64_AS", "",
    "PYADAMAS_ARM64_RT", "PYADAMAS_ARM64_RT_O", ["rt_arm64.o"], [],
    "AArch64 scalar runtime", 1, "", [], ["-lm"], "-static", "",
    "qemu-aarch64", 0, 64, False, "scalar")

TARGET_SPECS: list[TargetSpec] = [TARGET_SYSV, TARGET_WIN64, TARGET_AARCH64]


def normalize_target_name(raw: str) -> str:
    for spec in TARGET_SPECS:
        if raw in spec.aliases:
            return spec.name
    return ""


def target_spec(raw: str) -> TargetSpec:
    norm: str = normalize_target_name(raw)
    for spec in TARGET_SPECS:
        if spec.name == norm:
            return spec
    raise ValueError("unknown target: " + raw)


def target_names_text() -> str:
    out: str = ""
    for spec in TARGET_SPECS:
        if out != "":
            out += " or "
        out += spec.name
    return out


def target_abi_for(name: str) -> TargetABI:
    return target_spec(name).abi


def abi_tls_for(abi: TargetABI, sym: str) -> str:
    if abi.win64 == 1:
        return sym + "(%rip)"
    return "%fs:" + sym + "@tpoff"


def abi_any_pair_win(rt: str) -> int:
    return 1 if abi_pair_result(rt) and rt != "pa_dyn_from_optional" else 0


def abi_win64_byval_size(size: int) -> bool:
    # MS x64 ABI: 1/2/4/8-byte structs return in RAX or pass by integer value;
    # other sizes use hidden sret pointer / caller-allocated pointer reference.
    if size == 1 or size == 2 or size == 4 or size == 8:
        return True
    return False


EXT_RET_CHARS: str = "idfsvBuSFxXhHWbPA"
EXT_ARG_CHARS: str = "idfsbluygFxXhHWSB"
EXT_IDENT_CHARS: str = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_$"
EXT_CB_PARAM_CHARS: str = "idufBbxXhHW"
EXT_CB_RET_CHARS: str = "idufvBbxXhHW"


def ext_cb_count(ch: str) -> int:
    return (ord(ch[1]) - 48) * 10 + (ord(ch[2]) - 48)


def ext_cb_ok(ch: str) -> bool:
    if len(ch) < 4:
        return False
    d1: int = ord(ch[1]) - 48
    d2: int = ord(ch[2]) - 48
    if d1 < 0 or d1 > 9 or d2 < 0 or d2 > 9:
        return False
    n: int = d1 * 10 + d2
    if len(ch) != 4 + n:
        return False
    if EXT_CB_RET_CHARS.find(ch[3]) < 0:
        return False
    j: int = 0
    while j < n:
        if EXT_CB_PARAM_CHARS.find(ch[4 + j]) < 0:
            return False
        j += 1
    return True


def ext_struct_tok(tok: str) -> list[int]:
    if len(tok) < 5 or tok[0] != "A":
        return []
    p: int = tok.find(".")
    e: int = tok.find(";")
    if p <= 1 or e <= p + 1:
        return []
    return [int(tok[1:p]), int(tok[p + 1:e])]


def ext_sig_tokens(sig: str) -> list[str]:
    toks: list[str] = []
    i: int = 0
    while i < len(sig):
        c: str = sig[i]
        if c == "V":
            i += 1
            continue
        if c == "C":
            if i + 3 >= len(sig):
                return []
            d1: int = ord(sig[i + 1]) - 48
            d2: int = ord(sig[i + 2]) - 48
            if d1 < 0 or d1 > 9 or d2 < 0 or d2 > 9:
                return []
            cn: int = d1 * 10 + d2
            ce: int = i + 4 + cn
            if ce > len(sig):
                return []
            ct: str = sig[i:ce]
            if not ext_cb_ok(ct):
                return []
            toks.append(ct)
            i = ce
            continue
        if c == "A":
            j: int = i + 1
            while j < len(sig) and sig[j] >= "0" and sig[j] <= "9":
                j += 1
            if j < len(sig) and sig[j] == ".":
                k: int = j + 1
                while k < len(sig) and sig[k] >= "0" and sig[k] <= "9":
                    k += 1
                if k < len(sig) and sig[k] == ";":
                    toks.append(sig[i:k + 1])
                    i = k + 1
                    continue
            return []
        toks.append(c)
        i += 1
    return toks


def ext_split(rt: str) -> list[str]:
    u: int = rt.find("_")
    if u <= 0 or u + 1 >= len(rt):
        return ["", ""]
    return [rt[0:u], rt[u + 1:]]
