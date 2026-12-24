"""argparse 模块的 pyadamas 子集（CLI 解析，纯 pyadamas 源码）。

覆盖日常 CLI 面：ArgumentParser(prog/description/epilog/add_help/
allow_abbrev/usage/argument_default/parents)、add_argument（store/store_true/
store_false/store_const/append/append_const/extend/count/help/version；
nargs None/?/*/+/整数；type=int/float/str/自定义可调用；choices；default；
required；metavar；dest；help；SUPPRESS 隐藏）、位置参数、--long=value、
短选项 bundling（-abc/-fval/-f=val）、-- 分隔、长选项唯一前缀缩写、
parse_args/parse_known_args（可传 namespace）、parse_intermixed_args、
Namespace（动态属性：直读/直写/getattr/setattr/hasattr/vars）、
add_argument_group/add_mutually_exclusive_group/add_subparsers、
set_defaults/get_default、format_usage/format_help/print_usage/print_help、
error/exit（退出码 2，usage+错误到 stderr）、ArgumentTypeError/ArgumentError。

错误消息与 CPython 对齐（expected one argument / expected N
arguments / expected at least one argument / invalid int value /
invalid choice / ignored explicit argument / ambiguous option /
unrecognized arguments / the following arguments are required /
not allowed with argument / one of the arguments ... is required /
conflicting option string）。help 排版按 CPython 默认 HelpFormatter
（帮助列 min(最长调用+2, 24)、宽度 78、options: 节名、参数组节、互斥组
usage 合并、子命令区）。

语义边界：
- Namespace 的 bool/None 值在动态域按 0.953 规范单例盒表示：print(args.flag)
  显示 False/True，未提供值显示 None（不再裸成 1/0）。
- type=自定义函数/可调用类实例时，转换错误消息的类型名用 value（CPython 对
  实例用 repr，对函数用 __name__）。
- prog 省略时取 sys.argv[0] 的 basename（同 CPython 规则；编译产物与
  脚本名不同，对拍请显式传 prog）。
- help 宽度固定 78（CPython 按终端宽度）；超长 usage 不折行。
- 提供 HelpFormatter/RawDescriptionHelpFormatter/RawTextHelpFormatter/
  ArgumentDefaultsHelpFormatter/MetavarTypeHelpFormatter/FileType/
  BooleanOptionalAction；formatter_class 按类名识别常见行为，
  %(default)s/%(prog)s/%(type)s/%(choices)s/%(dest)s/%(const)s/%(version)s
  帮助占位符会展开。RawTextHelpFormatter 保留 help 内换行与逐行缩进。
- BooleanOptionalAction 传类对象使用（字符串 "BooleanOptionalAction" 按
  CPython 抛 ValueError）；--no-xxx 按 CPython 展开 --no-xxx/--no-no-xxx。
- type 接受内置类型、自定义函数、Path 等类对象、FileType 实例与定义了
  __call__ 的类实例；type 传普通整数/浮点/列表/字典/元组或非内建名字符串
  在注册期抛 ValueError。PyAdamas 跨模块 object 关键字装箱使 "int"/"float"/
  "str"/"bool" 与同名类型对象同形，这四个字符串按内建转换器接受（边界）。
- FileType 打开失败抛 ArgumentTypeError，报错为 can't open '<path>': <错误>。
- exit_on_error=False 时参数值/nargs/choices/显式多余值/默认值转换/互斥冲突
  抛 ArgumentError（str(e) 含 argument <名>: 前缀）；缺 required、必填互斥组、
  ambiguous option、parse_args 未知参数仍走 error 退出码 2（同 CPython）。
- sys.exit 在 PyAdamas 直接终止进程（C exit），exit(2) 不能被 except SystemExit
  捕获；choices 报错候选列表按 repr(str(c)) 拼接（如 'a', 'b'，与 CPython 一致）。
- 负数样式 token（-数字 或 -.数字/-数字.数字且小数点后至少一位数字）在解析器
  没有负数样式选项名时视为参数值；注册了 -1 这类选项名后按选项处理（同 CPython）。
- 元组 metavar 支持 len 与 nargs 匹配的组合（nargs=None/? 需单元素元组，+ 与
  二元素元组，N 与 N 元素元组，* 支持一或二元素元组），注册期校验长度；位置
  参数元组 metavar 在 CPython 3.11 的 format_help 自身会崩溃，本实现输出非崩溃文本。
- prefix_chars 支持自定义前缀：单前缀短选项 bundling（如 +ab）、双前缀长选项与
  -- 风格缩写；单前缀多字符选项按精确选项名匹配。负数样式判断仍只认 '-' 开头。
- fromfile_prefix_chars 支持逐行读取文件、递归展开并调用 convert_arg_line_to_args；
  文件打开失败抛 ArgumentError（exit_on_error=True 时转 error 退出码 2）。
- conflict_handler 支持 "error"（默认）与 "resolve"：resolve 移除旧 action 冲突的选项串，
  旧 action 无选项串后从解析器/分组/互斥组摘除；其他值构造期抛 ValueError。
- 自定义 Action 子类不作分派：action 不是内建字符串也不是 BooleanOptionalAction 类对象时
  构造期显式抛 ValueError（不静默按 store 处理）。
- 模块级常量用字符串（SUPPRESS 等；pyadamas 的模块成员表不导出 list/对象）。
"""

import sys
from os.path import basename

SUPPRESS = "==SUPPRESS=="
OPTIONAL = "?"
ZERO_OR_MORE = "*"
ONE_OR_MORE = "+"
REMAINDER = "..."
PARSER = "A..."


class HelpFormatter:
    pass


class RawDescriptionHelpFormatter(HelpFormatter):
    pass


class RawTextHelpFormatter(RawDescriptionHelpFormatter):
    pass


class ArgumentDefaultsHelpFormatter(HelpFormatter):
    pass


class MetavarTypeHelpFormatter(HelpFormatter):
    pass


class BooleanOptionalAction:
    pass


class FileType:
    """argparse.FileType 的基础实现：按 mode 打开路径或返回 stdin/stdout。"""

    mode: str

    def __init__(self, mode: str = "r", bufsize: int = -1,
                 encoding: object = None, errors: object = None) -> None:
        self.mode = mode

    def __call__(self, string: str) -> object:
        if string == "-":
            if "r" in self.mode:
                return sys.stdin
            if "w" in self.mode or "a" in self.mode or "x" in self.mode:
                return sys.stdout
            raise ValueError('argument "-" with mode ' + repr(self.mode))
        try:
            return open(string, self.mode)
        except OSError as e:
            raise ArgumentTypeError("can't open '" + string + "': " + str(e))


class ArgumentTypeError(Exception):
    pass


class ArgumentError(Exception):
    pass


class Namespace:
    """解析结果命名空间：成员存在运行期动态属性表里。"""

    def __init__(self, **kwargs: object) -> None:
        for k in kwargs:
            setattr(self, k, kwargs[k])

    def __repr__(self) -> str:
        d = vars(self)
        parts: list[str] = []
        for k in d:
            parts.append(k + "=" + repr(d[k]))
        return "Namespace(" + ", ".join(parts) + ")"

    def __contains__(self, key: Any) -> bool:
        return hasattr(self, key)


_UNSET = "==ARG_UNSET=="


def _type_name(conv: object) -> str:
    if conv is None:
        return "str"
    name = str(conv)
    if name == "int" or name == "float" or name == "str" or name == "bool":
        return name
    return "value"


def _is_code_addr_int(v: object) -> bool:
    # 跨模块把函数/Path 等类对象经 object 关键字传入时，运行期装箱为代码地址整数；
    # 普通整数/浮点位模式不是合法代码指针。x86-64 用户态代码地址必落在低半规范区间
    # [0x10000, 2^47) 内（低 64KB 页不可执行/不映射），据此与 type=123 等普通整数区分。
    if not isinstance(v, int) or isinstance(v, bool):
        return False
    s = str(v)
    if len(s) == 0 or not s.isdigit():
        return False
    iv = int(s)
    return iv >= 65536 and iv < 140737488355328


def _is_noncallable_primitive(v: object) -> bool:
    return isinstance(v, str) or isinstance(v, int) or \
        isinstance(v, bool) or isinstance(v, float) or \
        isinstance(v, list) or isinstance(v, dict) or isinstance(v, tuple)


def _convert_value(conv: object, s: str) -> object:
    if conv is None:
        return s
    name = str(conv)
    if name == "int":
        return int(s)
    if name == "float":
        return float(s)
    if name == "str":
        return s
    if name == "bool":
        return bool(s)
    # PyAdamas 对类实例直调 conv(s) 会段错误；实例走 __call__ 正常。
    # 函数/Path 代码指针（int）直调 conv(s) 正常（先用地址区间排除非函数整数）；
    # 本地类对象（如 MyClass）动态 __call__ 会抛固定文案 TypeError，回退直调构造。
    if isinstance(conv, FileType):
        return conv.__call__(s)
    if _is_noncallable_primitive(conv):
        if _is_code_addr_int(conv):
            return conv(s)
        raise ValueError(repr(conv) + " is not callable")
    try:
        return conv.__call__(s)
    except TypeError as e:
        if str(e) == "dynamic method call: receiver is not an instance":
            return conv(s)
        raise


def _is_zero_action(action: str) -> bool:
    return action == "store_true" or action == "store_false" or \
        action == "store_const" or action == "count" or \
        action == "help" or action == "version" or action == "append_const" or \
        action == "BooleanOptionalAction"


def _in_actions(actions: list[_Action], target: _Action) -> bool:
    for x in actions:
        if x is target:
            return True
    return False


def _list_remove_action(items: list[_Action], target: _Action) -> None:
    i = 0
    while i < len(items):
        if items[i] is target:
            del items[i]
            return
        i += 1


def _split_file_lines(text: str) -> list[str]:
    # str.splitlines 的 ASCII/CRLF 子集：按 \r、\n、\r\n 分行，不带行尾。
    lines: list[str] = []
    cur: list[str] = []
    i = 0
    while i < len(text):
        c = text[i]
        if c == "\r":
            if i + 1 < len(text) and text[i + 1] == "\n":
                i += 1
            lines.append("".join(cur))
            cur = []
            i += 1
            continue
        if c == "\n":
            lines.append("".join(cur))
            cur = []
            i += 1
            continue
        cur.append(c)
        i += 1
    if len(cur) > 0:
        lines.append("".join(cur))
    return lines


class _Action:
    option_strings: list[str]
    dest: str
    action: str
    nargs: object
    const: object
    default: object
    type: object
    choices: object
    required: bool
    help: object
    metavar: object
    container: object
    version: object
    sub_prog: str
    name_map: dict[str, ArgumentParser]
    subchoices: list[_Action]
    neg_options: list[str]

    def __init__(self, option_strings: list[str], dest: str, action: str,
                 nargs: object, const: object, default: object, type: object,
                 choices: object, required: bool, help: object,
                 metavar: object) -> None:
        self.option_strings = option_strings
        self.dest = dest
        self.action = action
        self.nargs = nargs
        self.const = const
        self.default = default
        self.type = type
        self.choices = choices
        self.required = required
        self.help = help
        self.metavar = metavar
        self.container = None
        self.version = None
        self.sub_prog = ""
        nm: dict[str, ArgumentParser] = {}
        self.name_map = nm
        sc: list[_Action] = []
        self.subchoices = sc
        no: list[str] = []
        self.neg_options = no

    def add_parser(self, name: str, help: object = _UNSET,
                   aliases: object = None, prog: object = _UNSET,
                   description: object = None, epilog: object = None,
                   add_help: bool = True, allow_abbrev: bool = True,
                   usage: str = "", parents: object = None,
                   formatter_class: object = None,
                   argument_default: object = None,
                   prefix_chars: str = "-",
                   conflict_handler: str = "error",
                   fromfile_prefix_chars: object = None,
                   exit_on_error: bool = True) -> ArgumentParser:
        if name in self.name_map:
            raise ValueError("conflicting subparser: " + name)
        if not (aliases is None):
            alist0: list[str] = aliases
            for al0 in alist0:
                if al0 in self.name_map:
                    raise ValueError("conflicting subparser alias: " + al0)
        childprog = self.sub_prog + " " + name
        if not (prog == _UNSET):
            childprog = str(prog)
        cp = ArgumentParser(prog=childprog, description=description,
                            epilog=epilog, add_help=add_help,
                            allow_abbrev=allow_abbrev, usage=usage,
                            parents=parents, formatter_class=formatter_class,
                            argument_default=argument_default,
                            prefix_chars=prefix_chars,
                            conflict_handler=conflict_handler,
                            fromfile_prefix_chars=fromfile_prefix_chars,
                            exit_on_error=exit_on_error)
        self.name_map[name] = cp
        mv = name
        if not (aliases is None):
            alist: list[str] = aliases
            for al in alist:
                self.name_map[al] = cp
                mv = mv + ", " + al
        ch: list[object] = self.choices
        ch.append(name)
        if not (aliases is None):
            alist2: list[str] = aliases
            for al in alist2:
                ch.append(al)
        if not (help == _UNSET):
            if not (aliases is None):
                alist3: list[str] = aliases
                mv = name + " (" + ", ".join(alist3) + ")"
            else:
                mv = name
            pa = _Action([], name, "store", None, None, None, None, None,
                         False, help, mv)
            self.subchoices.append(pa)
        return cp


def _action_display(a: _Action) -> str:
    if len(a.option_strings) > 0:
        parts: list[str] = []
        for s in a.option_strings:
            parts.append(s)
        return "/".join(parts)
    mv = a.metavar
    if not (mv is None) and mv != SUPPRESS:
        return str(mv)
    if a.dest != SUPPRESS:
        return a.dest
    if not (a.choices is None):
        ch: list[object] = a.choices
        names: list[str] = []
        for c in ch:
            names.append(str(c))
        return "{" + ",".join(names) + "}"
    return "None"


class _ArgumentGroup:
    parser: ArgumentParser
    title: object
    description: str
    _group_actions: list[_Action]

    def __init__(self, parser: ArgumentParser, title: object = None,
                 description: str = "") -> None:
        self.parser = parser
        self.title = title
        self.description = description
        self._group_actions = []

    def add_argument(self, *name_or_flags: str, action: object = "store",
                     nargs: object = None, const: object = None,
                     default: object = _UNSET, type: object = None,
                     choices: object = None, required: bool = False,
                     help: object = _UNSET, metavar: object = None,
                     dest: object = _UNSET, version: object = None) -> _Action:
        names: list[str] = []
        for s in name_or_flags:
            names.append(s)
        return self.parser._add_argument_impl(self, None, names, action, nargs,
            const, default, type, choices, required, help, metavar, dest, version)

    def add_argument_group(self, *args: object, **kwargs: object) -> _ArgumentGroup:
        raise ValueError("argument groups cannot be nested")

    def add_mutually_exclusive_group(self, required: bool = False) -> _MutuallyExclusiveGroup:
        return self.parser._new_mutex(self, required)


class _MutuallyExclusiveGroup:
    parser: ArgumentParser
    container: object
    required: bool
    _group_actions: list[_Action]

    def __init__(self, parser: ArgumentParser, container: object,
                 required: bool) -> None:
        self.parser = parser
        self.container = container
        self.required = required
        self._group_actions = []

    def add_argument(self, *name_or_flags: str, action: object = "store",
                     nargs: object = None, const: object = None,
                     default: object = _UNSET, type: object = None,
                     choices: object = None, required: bool = False,
                     help: object = _UNSET, metavar: object = None,
                     dest: object = _UNSET, version: object = None) -> _Action:
        names: list[str] = []
        for s in name_or_flags:
            names.append(s)
        return self.parser._add_argument_impl(self.container, self, names, action,
            nargs, const, default, type, choices, required, help, metavar, dest,
            version)

    def add_argument_group(self, *args: object, **kwargs: object) -> _ArgumentGroup:
        raise ValueError("argument groups cannot be nested")

    def add_mutually_exclusive_group(self, required: bool = False) -> _MutuallyExclusiveGroup:
        raise ValueError("mutually exclusive groups cannot be nested")


def _is_negative_number(s: str) -> bool:
    # CPython ^-\d+$|^-\d*\.\d+$：小数点后至少要有一位数字（"-5." 不匹配）
    if len(s) < 2 or s[0] != "-":
        return False
    seen_dot = False
    after_dot = 0
    i = 1
    while i < len(s):
        c = s[i]
        if c == "." and not seen_dot:
            seen_dot = True
        elif c.isdigit():
            if seen_dot:
                after_dot += 1
        else:
            return False
        i += 1
    if seen_dot:
        return after_dot > 0
    return True


def _is_multi_metavar(m: object) -> bool:
    # 元组 metavar 经 add_argument -> _add_argument_impl 方法转发后在运行期成为 list；
    # 这里把 list/tuple 都按多段 metavar 序列处理，使字符串形态与 CPython 元组一致。
    return isinstance(m, tuple) or isinstance(m, list)


def _tuple_metavar_list(m: object) -> list[str]:
    out: list[str] = []
    if isinstance(m, tuple) or isinstance(m, list):
        for x in m:
            out.append(str(x))
    return out


def _tuple_nargs_text(n: object, mt: object) -> str:
    """元组 metavar 按 CPython HelpFormatter._format_args 展开，长度不符抛 ValueError。"""
    parts = _tuple_metavar_list(mt)
    L = len(parts)
    err = "length of metavar tuple does not match nargs"
    if n == SUPPRESS:
        return ""
    if n is None:
        if L != 1:
            raise ValueError(err)
        return parts[0]
    if n == "?":
        if L != 1:
            raise ValueError(err)
        return "[" + parts[0] + "]"
    if n == "*":
        if L == 2:
            return "[" + parts[0] + " [" + parts[1] + " ...]]"
        if L == 1:
            return "[" + parts[0] + " ...]"
        raise ValueError(err)
    if n == "+":
        if L == 2:
            return parts[0] + " [" + parts[1] + " ...]"
        raise ValueError(err)
    if n == "...":
        return "..."
    if n == "A...":
        if L != 1:
            raise ValueError(err)
        return parts[0] + " ..."
    ni = _nargs_int(n)
    if ni >= 0:
        if L != ni:
            raise ValueError(err)
        return " ".join(parts)
    raise ValueError(err)


def _is_long(s: str) -> bool:
    return len(s) > 2 and s[0] == "-" and s[1] == "-"


def _nargs_int(n: object) -> int:
    """nargs 是整数时返回其值，否则 -1。unknown 域没有 int 标签，
    isinstance(n, int) 不可用；按 str(n) 是否全数字判定（None 先排除）。"""
    if n is None:
        return -1
    s = str(n)
    if len(s) == 0:
        return -1
    i = 0
    while i < len(s):
        c = s[i]
        if c < "0" or c > "9":
            return -1
        i += 1
    return int(s)


class ArgumentParser:
    prog: str
    description: object
    epilog: object
    add_help: bool
    allow_abbrev: bool
    usage: str
    argument_default: object
    formatter_class: object
    exit_on_error: bool
    prefix_chars: str
    conflict_handler: str
    fromfile_prefix_chars: object
    _actions: list[_Action]
    _defaults: dict[str, object]
    _action_groups: list[_ArgumentGroup]
    _mutually_exclusive_groups: list[_MutuallyExclusiveGroup]
    _positionals: _ArgumentGroup
    _optionals: _ArgumentGroup
    _subparsers: object
    _has_negative_number_optionals: bool

    def __init__(self, prog: str = "", description: object = None, epilog: object = None,
                 add_help: bool = True, allow_abbrev: bool = True,
                 usage: str = "", parents: object = None,
                 formatter_class: object = None, argument_default: object = None,
                 prefix_chars: str = "-", conflict_handler: str = "error",
                 fromfile_prefix_chars: object = None,
                 exit_on_error: bool = True) -> None:
        if len(prog) == 0:
            prog = basename(sys.argv[0])
        self.prog = prog
        self.description = description
        self.epilog = epilog
        self.add_help = add_help
        self.allow_abbrev = allow_abbrev
        self.usage = usage
        self.argument_default = argument_default
        self.formatter_class = formatter_class
        self.exit_on_error = exit_on_error
        self.prefix_chars = prefix_chars
        if conflict_handler != "error" and conflict_handler != "resolve":
            raise ValueError("invalid conflict_resolution value: '" + conflict_handler + "'")
        self.conflict_handler = conflict_handler
        self.fromfile_prefix_chars = fromfile_prefix_chars
        self._actions = []
        self._defaults = {}
        self._action_groups = []
        self._mutually_exclusive_groups = []
        self._positionals = self.add_argument_group("positional arguments")
        self._optionals = self.add_argument_group("options")
        self._subparsers = None
        self._has_negative_number_optionals = False
        if add_help:
            self.add_argument("-h", "--help", action="help", default=SUPPRESS,
                              help="show this help message and exit")
        plist: list[ArgumentParser] = []
        if not (parents is None):
            if isinstance(parents, list):
                plist = parents
        for parent in plist:
            if not isinstance(parent, ArgumentParser):
                raise TypeError("parents must be a list of ArgumentParser")
            self._merge_parent(parent)

    def _find_group_index(self, title: object) -> int:
        i = 0
        while i < len(self._action_groups):
            if self._action_groups[i].title == title:
                return i
            i += 1
        return -1

    def _check_conflict_for(self, a: _Action) -> None:
        for prev in self._actions:
            for os2 in prev.option_strings:
                for s in a.option_strings:
                    if os2 == s:
                        names: list[str] = []
                        for x in a.option_strings:
                            names.append(x)
                        conflicts: list[str] = []
                        for x in prev.option_strings:
                            conflicts.append(x)
                        raise ArgumentError("argument " + "/".join(names) +
                            ": conflicting option strings: " + ", ".join(conflicts))

    def _remove_action(self, target: _Action) -> None:
        _list_remove_action(self._actions, target)
        for g in self._action_groups:
            _list_remove_action(g._group_actions, target)
        for m in self._mutually_exclusive_groups:
            _list_remove_action(m._group_actions, target)

    def _resolve_option_conflict(self, s: str) -> None:
        # conflict_handler="resolve"：把冲突的旧选项串从旧 action 移除；
        # 旧 action 没有任何选项串后从解析器/分组/互斥组摘除（同 CPython）。
        acts: list[_Action] = []
        for a in self._actions:
            acts.append(a)
        for a in acts:
            found = False
            kept: list[str] = []
            for os2 in a.option_strings:
                if os2 == s:
                    found = True
                else:
                    kept.append(os2)
            if found:
                a.option_strings = kept
                if len(kept) == 0:
                    self._remove_action(a)

    def _merge_parent(self, parent: ArgumentParser) -> None:
        for pa in parent._actions:
            self._check_conflict_for(pa)
            title: object = None
            desc = ""
            src = pa.container
            if isinstance(src, _ArgumentGroup):
                title = src.title
                desc = src.description
            idx = self._find_group_index(title)
            target: _ArgumentGroup
            if idx >= 0:
                target = self._action_groups[idx]
            else:
                target = self.add_argument_group(title, desc)
            target._group_actions.append(pa)
            self._actions.append(pa)
            pa.container = target
        for dk in parent._defaults:
            self._defaults[dk] = parent._defaults[dk]
        for pm in parent._mutually_exclusive_groups:
            m = self._new_mutex(None, pm.required)
            for pa in pm._group_actions:
                for ca in self._actions:
                    if ca is pa:
                        m._group_actions.append(ca)

    # ── 注册 ──────────────────────────────────────────────────

    def add_argument(self, *name_or_flags: str, action: object = "store",
                     nargs: object = None, const: object = None,
                     default: object = _UNSET, type: object = None,
                     choices: object = None, required: bool = False,
                     help: object = _UNSET, metavar: object = None,
                     dest: object = _UNSET, version: object = None) -> _Action:
        names: list[str] = []
        for s in name_or_flags:
            names.append(s)
        return self._add_argument_impl(None, None, names, action, nargs, const,
            default, type, choices, required, help, metavar, dest, version)

    def add_argument_group(self, title: object = None,
                           description: object = None) -> _ArgumentGroup:
        d = ""
        if not (description is None):
            d = str(description)
        g = _ArgumentGroup(self, title, d)
        self._action_groups.append(g)
        return g

    def _new_mutex(self, container: object,
                   required: bool) -> _MutuallyExclusiveGroup:
        m = _MutuallyExclusiveGroup(self, container, required)
        self._mutually_exclusive_groups.append(m)
        return m

    def add_mutually_exclusive_group(self, required: bool = False) -> _MutuallyExclusiveGroup:
        return self._new_mutex(None, required)

    def set_defaults(self, **kwargs: object) -> None:
        for k in kwargs:
            self._defaults[k] = kwargs[k]
            for a in self._actions:
                if a.dest == k:
                    a.default = kwargs[k]

    def get_default(self, dest: str) -> object:
        for a in self._actions:
            if a.dest == dest and not (a.default is None):
                return a.default
        if dest in self._defaults:
            return self._defaults[dest]
        return None

    def _add_argument_impl(self, container: object, mutex: object,
                           names: list[str], action: object, nargs: object,
                           const: object, default: object, type: object,
                           choices: object, required: bool, help: object,
                           metavar: object, dest: object,
                           version: object) -> _Action:
        act_name: str = ""
        if isinstance(action, str):
            act_name = action
            if act_name == "BooleanOptionalAction":
                raise ValueError('unknown action "BooleanOptionalAction"')
        else:
            sname: str = str(action)
            if "BooleanOptionalAction" in sname:
                act_name = "BooleanOptionalAction"
            else:
                raise ValueError("unknown action '" + sname + "'")
        if len(names) == 0:
            raise ValueError("expected one argument")
        known = act_name == "store" or act_name == "store_true" or \
            act_name == "store_false" or act_name == "store_const" or \
            act_name == "append" or act_name == "append_const" or \
            act_name == "extend" or act_name == "count" or \
            act_name == "help" or act_name == "version" or \
            act_name == "BooleanOptionalAction"
        if not known:
            raise ValueError("unknown action '" + act_name + "'")
        if _is_zero_action(act_name) and not (nargs is None):
            cls = "_StoreAction"
            if act_name == "store_true":
                cls = "_StoreTrueAction"
            elif act_name == "store_false":
                cls = "_StoreFalseAction"
            elif act_name == "store_const":
                cls = "_StoreConstAction"
            elif act_name == "count":
                cls = "_CountAction"
            elif act_name == "help":
                cls = "_HelpAction"
            elif act_name == "version":
                cls = "_VersionAction"
            elif act_name == "append_const":
                cls = "_AppendConstAction"
            elif act_name == "BooleanOptionalAction":
                cls = "BooleanOptionalAction"
            raise TypeError(cls + ".__init__() got an unexpected keyword argument 'nargs'")
        if not (nargs is None):
            n_ok: bool = False
            if isinstance(nargs, str):
                if nargs == "?" or nargs == "*" or nargs == "+" or \
                        nargs == "..." or nargs == "A..." or nargs == SUPPRESS:
                    n_ok = True
            elif _nargs_int(nargs) >= 0:
                n_ok = True
            if not n_ok:
                raise ValueError("invalid nargs value")
            if _nargs_int(nargs) == 0 and act_name == "store":
                raise ValueError("nargs for store actions must be != 0; if you have nothing to store, actions such as store true or store const may be more appropriate")

        # type 注册期可调用性校验：object 关键字装箱后 int/float/str/bool 类型对象
        # 表现为同名字符串（与显式传 "int" 不可区分，按内建转换器处理），函数/Path
        # 表现为代码地址整数，其余原始非可调用字面量在此按 CPython 抛 ValueError。
        if not (type is None):
            if isinstance(type, str):
                if type != "int" and type != "float" and \
                        type != "str" and type != "bool":
                    raise ValueError(repr(type) + " is not callable")
            elif _is_noncallable_primitive(type):
                if not _is_code_addr_int(type):
                    raise ValueError(repr(type) + " is not callable")
        optional = names[0][0] in self.prefix_chars
        orig_strings: list[str] = []
        option_strings: list[str] = []
        negs: list[str] = []
        d = ""
        if optional:
            for s in names:
                if not (s[0] in self.prefix_chars):
                    raise ValueError("invalid option string " + repr(s) +
                        ": must start with a character " + repr(self.prefix_chars))
            for s in names:
                if self.conflict_handler == "resolve":
                    self._resolve_option_conflict(s)
                else:
                    for prev in self._actions:
                        for os2 in prev.option_strings:
                            if os2 == s:
                                confl: list[str] = []
                                for ns3 in names:
                                    for os3 in prev.option_strings:
                                        if os3 == ns3:
                                            confl.append(ns3)
                                sep = " option string: "
                                if len(confl) > 1:
                                    sep = " option strings: "
                                allnames = "/".join(names)
                                raise ArgumentError("argument " + allnames +
                                    ": conflicting" + sep + ", ".join(confl))
                orig_strings.append(s)
            option_strings = list(orig_strings)
            if act_name == "BooleanOptionalAction":
                dd: str = self.prefix_chars[0] + self.prefix_chars[0]
                expanded: list[str] = []
                for s0 in option_strings:
                    expanded.append(s0)
                    if len(s0) >= 2 and s0[0] == dd[0] and s0[1] == dd[1]:
                        expanded.append(dd + "no-" + s0[2:])
                for s0 in expanded:
                    if len(s0) >= len(dd) + 3 and s0[:len(dd) + 3] == dd + "no-":
                        negs.append(s0)
                option_strings = expanded
                if self.conflict_handler == "resolve":
                    for s1 in option_strings:
                        self._resolve_option_conflict(s1)
                else:
                    for prev in self._actions:
                        for os2 in prev.option_strings:
                            for s1 in option_strings:
                                if os2 == s1:
                                    raise ArgumentError("argument " + "/".join(option_strings) +
                                        ": conflicting option string: " + s1)
                nargs = 0
            # dest 由调用者原始给的选项名推断（CPython _get_optional_kwargs）
            # 跨模块默认参数与模块内 _UNSET 不保证同一身份，用 == 比较
            if dest == _UNSET or dest is None:
                d = orig_strings[0]
                for s in orig_strings:
                    if len(s) > 1 and s[0] in self.prefix_chars and s[1] in self.prefix_chars:
                        d = s
                        break
                i_d = 0
                while i_d < len(d) and d[i_d] in self.prefix_chars:
                    i_d += 1
                d2 = d[i_d:]
                if len(d2) == 0:
                    raise TypeError("dest= is required for options like " + repr(orig_strings[0]))
                d = d2.replace("-", "_")
            else:
                d = str(dest)
        else:
            if len(names) != 1:
                raise ValueError("expected one positional name")
            if not (dest == _UNSET):
                raise ValueError("dest supplied twice for positional argument")
            d = names[0]
            if act_name == "store_true" or act_name == "store_false" or \
                act_name == "store_const" or act_name == "count" or \
                act_name == "help" or act_name == "version" or \
                act_name == "BooleanOptionalAction":
                raise ValueError("action '" + act_name + "' is not valid for positionals")
        for ns_opt in option_strings:
            if _is_negative_number(ns_opt):
                self._has_negative_number_optionals = True
        if (isinstance(metavar, tuple) or isinstance(metavar, list)) and not _is_zero_action(act_name):
            _tuple_nargs_text(nargs, metavar)
        dp = default
        if dp == _UNSET:
            if d in self._defaults:
                dp = self._defaults[d]
            elif not (self.argument_default is None):
                dp = self.argument_default
        if act_name == "store_true":
            if dp == _UNSET:
                dp = False
            const = True
        elif act_name == "store_false":
            if dp == _UNSET:
                dp = True
            const = False
        elif act_name == "count":
            if dp == _UNSET:
                dp = None
        elif act_name == "store_const" or act_name == "append_const":
            if const is None:
                raise ValueError("const is required for action '" + act_name + "'")
            if dp == _UNSET:
                dp = None
        elif act_name == "help":
            if dp == _UNSET:
                dp = SUPPRESS
            if help == _UNSET:
                help = "show this help message and exit"
            const = None
        elif act_name == "version":
            if dp == _UNSET:
                dp = SUPPRESS
            if help == _UNSET:
                help = "show program's version number and exit"
            const = None
        else:
            if dp == _UNSET:
                dp = None
        if help == _UNSET:
            help = ""
        if not optional:
            if nargs == "?" or nargs == "*":
                required = False
            else:
                required = True
        a = _Action(option_strings, d, act_name, nargs, const, dp, type,
                    choices, required, help, metavar)
        a.neg_options = negs
        if act_name == "version":
            a.version = version
        target = self._positionals
        if optional:
            target = self._optionals
        if isinstance(container, _ArgumentGroup):
            target = container
        if isinstance(mutex, _MutuallyExclusiveGroup):
            if a.required:
                raise ValueError("mutually exclusive arguments must be optional")
            mutex._group_actions.append(a)
        target._group_actions.append(a)
        a.container = target
        self._actions.append(a)
        return a

    def add_subparsers(self, dest: object = SUPPRESS, required: bool = False,
                       help: object = _UNSET, title: object = _UNSET,
                       description: object = _UNSET, metavar: object = None,
                       prog: str = "", parser_class: object = None) -> _Action:
        if not (self._subparsers is None):
            raise ValueError("cannot have multiple subparser arguments")
        group = self._positionals
        if not (title == _UNSET) or not (description == _UNSET):
            tval: object = "subcommands"
            if not (title == _UNSET):
                tval = title
            dval = ""
            if not (description == _UNSET) and not (description is None):
                dval = str(description)
            group = self.add_argument_group(tval, dval)
        hval: object = ""
        if not (help == _UNSET) and not (help is None):
            hval = help
        prefix = prog
        if len(prefix) == 0:
            prefix = self.prog
            for a in self._actions:
                if len(a.option_strings) == 0 and str(a.help) != SUPPRESS:
                    prefix = prefix + " " + self._usage_part(a)
        ch: list[object] = []
        a = _Action([], dest if isinstance(dest, str) else SUPPRESS, "parsers",
                    PARSER, None, None, None, ch, required, hval, metavar)
        a.sub_prog = prefix
        action_obj: _Action = a
        self._subparsers = action_obj
        group._group_actions.append(a)
        self._actions.append(a)
        return a

    # ──  metavar / usage / help ────────────────────────────────

    def _fmt_is(self, name: str) -> bool:
        if self.formatter_class is None:
            return False
        return name in str(self.formatter_class)

    def _looks_like_option(self, s: str) -> bool:
        if len(s) < 2 or not (s[0] in self.prefix_chars):
            return False
        if _is_negative_number(s) and not self._has_negative_number_optionals:
            return False
        return True

    def _is_long_opt(self, s: str) -> bool:
        return len(s) > 2 and s[0] in self.prefix_chars and s[1] in self.prefix_chars

    def _metavar(self, a: _Action) -> str:
        if _is_multi_metavar(a.metavar):
            return " ".join(_tuple_metavar_list(a.metavar))
        if not (a.metavar is None):
            return str(a.metavar)
        if not (a.choices is None):
            ch: list[object] = a.choices
            parts: list[str] = []
            for c in ch:
                parts.append(str(c))
            return "{" + ",".join(parts) + "}"
        if self._fmt_is("MetavarTypeHelpFormatter") and not (a.type is None):
            return _type_name(a.type)
        if len(a.option_strings) == 0:
            return a.dest
        return a.dest.upper()

    def _val_text(self, v: object) -> str:
        if isinstance(v, str):
            return v
        if isinstance(v, int):
            return str(v)
        if isinstance(v, float):
            return str(v)
        if v is None:
            return "None"
        return str(v)

    def _expand_help(self, a: _Action) -> str:
        raw: str = str(a.help)
        appended: str = raw
        if self._fmt_is("ArgumentDefaultsHelpFormatter") and len(raw) > 0:
            if not (a.default is None) and a.default != _UNSET \
                    and a.default != SUPPRESS \
                    and not ("%(default)" in raw):
                appended = raw + " (default: " + self._val_text(a.default) + ")"
        out: list[str] = []
        i: int = 0
        n: int = len(appended)
        while i < n:
            c: str = appended[i]
            if c != "%":
                out.append(c)
                i += 1
                continue
            if i + 1 < n and appended[i + 1] == "%":
                out.append("%")
                i += 2
                continue
            if i + 1 < n and appended[i + 1] == "(":
                close = appended.find(")", i + 2)
                if close > 0 and close + 1 < n:
                    key = appended[i + 2:close]
                    conv = appended[close + 1]
                    val: object = ""
                    known: bool = True
                    if key == "prog":
                        val = self.prog
                    elif key == "default":
                        val = self._val_text(a.default)
                    elif key == "type":
                        if a.type is None:
                            val = "None"
                        else:
                            val = _type_name(a.type)
                    elif key == "dest":
                        val = a.dest
                    elif key == "const":
                        val = self._val_text(a.const)
                    elif key == "metavar":
                        val = self._metavar(a)
                    elif key == "version":
                        val = self._val_text(a.version)
                    elif key == "choices":
                        if a.choices is None:
                            val = "None"
                        else:
                            ch2: list[object] = a.choices
                            parts2: list[str] = []
                            for c2 in ch2:
                                parts2.append(str(c2))
                            val = ", ".join(parts2)
                    else:
                        known = False
                    if known:
                        out.append(self._val_text(val))
                        i = close + 2
                        continue
            out.append(c)
            i += 1
        return "".join(out)

    def _args_string(self, a: _Action, mv: str) -> str:
        n = a.nargs
        if n is None:
            return mv
        if n == "?":
            return "[" + mv + "]"
        if n == "*":
            return "[" + mv + " ...]"
        if n == "+":
            return mv + " [" + mv + " ...]"
        if n == "...":
            return "..."
        if n == "A...":
            return mv + " ..."
        ni = _nargs_int(n)
        if ni >= 0:
            parts: list[str] = []
            i = 0
            while i < ni:
                parts.append(mv)
                i += 1
            return " ".join(parts)
        return mv

    def _format_nargs(self, a: _Action) -> str:
        if _is_multi_metavar(a.metavar):
            return _tuple_nargs_text(a.nargs, a.metavar)
        return self._args_string(a, self._metavar(a))

    def _usage_body(self, a: _Action) -> str:
        if len(a.option_strings) == 0:
            return self._format_nargs(a)
        if a.action == "BooleanOptionalAction" and len(a.option_strings) > 1:
            return " | ".join(a.option_strings)
        s = a.option_strings[0]
        if not _is_zero_action(a.action):
            s = s + " " + self._format_nargs(a)
        return s

    def _usage_part(self, a: _Action) -> str:
        body = self._usage_body(a)
        if len(a.option_strings) > 0 and not a.required:
            return "[" + body + "]"
        return body

    def _mutex_for(self, a: _Action) -> object:
        for m in self._mutually_exclusive_groups:
            if _in_actions(m._group_actions, a):
                return m
        return None

    def _usage_lines(self, parts: list[str], indent: str,
                     start_len: int) -> list[str]:
        width = 78
        lines: list[str] = []
        line: list[str] = []
        line_len = start_len
        for part in parts:
            if line_len + 1 + len(part) > width and len(line) > 0:
                lines.append(indent + " ".join(line))
                line = []
                line_len = len(indent) - 1
            line.append(part)
            line_len += len(part) + 1
        if len(line) > 0:
            lines.append(indent + " ".join(line))
        return lines

    def _usage_lists(self) -> tuple[list[str], list[str]]:
        opt_parts: list[str] = []
        pos_parts: list[str] = []
        used: list[_Action] = []
        for a in self._actions:
            if str(a.help) == SUPPRESS:
                continue
            if _in_actions(used, a):
                continue
            if len(a.option_strings) > 0:
                m = self._mutex_for(a)
                if isinstance(m, _MutuallyExclusiveGroup):
                    members: list[_Action] = []
                    for ma in m._group_actions:
                        if str(ma.help) != SUPPRESS and len(ma.option_strings) > 0:
                            members.append(ma)
                    if len(members) > 1:
                        bodies: list[str] = []
                        for ma in members:
                            bodies.append(self._usage_body(ma))
                            used.append(ma)
                        joined = " | ".join(bodies)
                        if m.required:
                            opt_parts.append("(" + joined + ")")
                        else:
                            opt_parts.append("[" + joined + "]")
                        continue
                opt_parts.append(self._usage_part(a))
            else:
                pos_parts.append(self._usage_part(a))
        return (opt_parts, pos_parts)

    def format_usage(self) -> str:
        if len(self.usage) > 0:
            return "usage: " + self.usage.replace("%(prog)s", self.prog) + "\n"
        parts = self._usage_lists()
        opt_parts: list[str] = parts[0]
        pos_parts: list[str] = parts[1]
        prog = self.prog
        full = prog
        for p in opt_parts:
            full += " " + p
        for p in pos_parts:
            full += " " + p
        if 7 + len(full) <= 78:
            return "usage: " + full + "\n"
        lines: list[str] = []
        if 7 + len(prog) <= 58:
            indent = " " * (7 + len(prog) + 1)
            first: list[str] = [prog]
            first.extend(opt_parts)
            lines = self._usage_lines(first, indent, 6)
            if len(lines) > 0:
                lines[0] = "usage: " + lines[0][len(indent):]
            lines.extend(self._usage_lines(pos_parts, indent, len(indent) - 1))
        else:
            indent = " " * 7
            allp: list[str] = []
            allp.extend(opt_parts)
            allp.extend(pos_parts)
            wrapped = self._usage_lines(allp, indent, 6)
            lines.append(prog)
            lines.extend(wrapped)
            lines[0] = "usage: " + lines[0]
        return "\n".join(lines) + "\n"

    def _invocation(self, a: _Action) -> str:
        if len(a.option_strings) == 0:
            if _is_multi_metavar(a.metavar):
                return self._format_nargs(a)
            return self._metavar(a)
        if _is_multi_metavar(a.metavar) and not _is_zero_action(a.action):
            at = self._format_nargs(a)
            tparts: list[str] = []
            for os_t in a.option_strings:
                tparts.append(os_t + " " + at)
            return ", ".join(tparts)
        s = ", ".join(a.option_strings)
        if not _is_zero_action(a.action):
            s += " " + self._args_string(a, self._metavar(a))
        return s

    def _fill(self, text: str, width: int, indent: str) -> str:
        words = text.split()
        if len(words) == 0:
            return ""
        lines: list[str] = []
        cur = indent + words[0]
        i = 1
        while i < len(words):
            if len(cur) + 1 + len(words[i]) > width:
                lines.append(cur)
                cur = indent + words[i]
            else:
                cur += " " + words[i]
            i += 1
        lines.append(cur)
        return "\n".join(lines)

    def format_help(self) -> str:
        width = 78
        out = self.format_usage()
        raw_desc: bool = self._fmt_is("RawTextHelpFormatter") or self._fmt_is("RawDescriptionHelpFormatter")
        if not (self.description is None) and len(self.description) > 0:
            dtext: str = str(self.description)
            if raw_desc:
                out += "\n" + dtext + "\n"
            else:
                out += "\n" + self._fill(dtext, width, "") + "\n"
        maxlen = 0
        for a in self._actions:
            if str(a.help) != SUPPRESS:
                inv = self._invocation(a)
                if len(inv) + 2 > maxlen:
                    maxlen = len(inv) + 2
            for sub in a.subchoices:
                if str(sub.help) != SUPPRESS:
                    si = self._invocation(sub)
                    if len(si) + 4 > maxlen:
                        maxlen = len(si) + 4
        help_pos = maxlen + 2
        if help_pos > 24:
            help_pos = 24
        for g in self._action_groups:
            body = ""
            if len(g.description) > 0 and g.description != SUPPRESS:
                body += self._fill(g.description, width - 2, "  ") + "\n\n"
            for a in g._group_actions:
                if str(a.help) == SUPPRESS:
                    continue
                body += self._help_entry(a, 2, help_pos, width)
            if len(body) == 0:
                continue
            heading = ""
            if not (g.title is None) and g.title != SUPPRESS:
                heading = str(g.title) + ":\n"
            out += "\n" + heading + body + "\n"
        if not (self.epilog is None) and len(self.epilog) > 0:
            etext: str = str(self.epilog)
            if raw_desc:
                out += "\n" + etext + "\n"
            else:
                out += "\n" + self._fill(etext, width, "") + "\n"
        while out.find("\n\n\n") >= 0:
            out = out.replace("\n\n\n", "\n\n")
        while len(out) > 0 and out[len(out) - 1] == "\n":
            out = out[:len(out) - 1]
        return out + "\n"

    def _help_entry(self, a: _Action, indent: int, help_pos: int,
                    width: int) -> str:
        inv = self._invocation(a)
        hs = self._expand_help(a)
        header = " " * indent + inv
        if len(hs) == 0:
            out = header + "\n"
        else:
            action_width = help_pos - indent - 2
            first = header
            if len(inv) <= action_width:
                pad = action_width - len(inv) + 2
                spaces = ""
                i = 0
                while i < pad:
                    spaces += " "
                    i += 1
                first = header + spaces
            else:
                first = header + "\n" + " " * help_pos
            help_width = width - help_pos
            if help_width < 11:
                help_width = 11
            if self._fmt_is("RawTextHelpFormatter"):
                rlines = hs.split("\n")
                if len(rlines) > 1 and rlines[len(rlines) - 1] == "":
                    rlines = rlines[:len(rlines) - 1]
                out = first + rlines[0] + "\n"
                for rln in rlines[1:]:
                    out += " " * help_pos + rln + "\n"
            else:
                wrapped = self._fill(hs, help_width, "")
                nl = wrapped.find("\n")
                if nl < 0:
                    out = first + wrapped + "\n"
                else:
                    out = first + wrapped[:nl] + "\n"
                    rest = wrapped[nl + 1:]
                    for ln in rest.split("\n"):
                        out += " " * help_pos + ln + "\n"
        for sub in a.subchoices:
            if str(sub.help) == SUPPRESS:
                continue
            out += self._help_entry(sub, indent + 2, help_pos, width)
        return out

    def print_usage(self, f: file = None) -> None:
        if f is None:
            f = sys.stdout
        f.write(self.format_usage())

    def print_help(self, f: file = None) -> None:
        if f is None:
            f = sys.stdout
        f.write(self.format_help())

    # ── 错误 / 退出 ────────────────────────────────────────────

    def exit(self, status: int = 0, message: str = "") -> None:
        if len(message) > 0:
            sys.stderr.write(message)
        sys.exit(status)

    def error(self, message: str) -> None:
        self.print_usage(sys.stderr)
        self.exit(2, self.prog + ": error: " + message + "\n")

    # ── 解析 ──────────────────────────────────────────────────

    def _find_exact(self, name: str) -> Optional[_Action]:
        for a in self._actions:
            for s in a.option_strings:
                if s == name:
                    return a
        return None

    def _match_long(self, name: str, orig: str = "") -> Optional[_Action]:
        exact: list[_Action] = []
        prefix: list[_Action] = []
        for a in self._actions:
            for s in a.option_strings:
                if s == name:
                    exact.append(a)
                elif self.allow_abbrev and len(s) > len(name) and s[:len(name)] == name:
                    prefix.append(a)
        if len(exact) > 0:
            return exact[0]
        if len(prefix) == 1:
            return prefix[0]
        if len(prefix) > 1:
            names: list[str] = []
            for a in prefix:
                for s in a.option_strings:
                    if len(s) > len(name) and s[:len(name)] == name:
                        names.append(s)
            disp = name
            if len(orig) > 0:
                disp = orig
            self.error("ambiguous option: " + disp + " could match " + ", ".join(names))
        return None

    def _check_choices(self, a: _Action, value: object) -> None:
        if a.choices is None:
            return
        ch: list[object] = a.choices
        if value in ch:
            return
        parts: list[str] = []
        for c in ch:
            parts.append(repr(str(c)))
        raise ArgumentError("argument " + _action_display(a) + ": invalid choice: " +
                            repr(value) + " (choose from " + ", ".join(parts) + ")")

    def _convert(self, a: _Action, s: str) -> object:
        # type 省略或 str：值本身就是 str，不走 object 返回的转换路径
        # （leaf str × unknown 返回的 RC 机制见 docs/archive/stdlib-batch1.md 已知问题）。
        label = _action_display(a)
        if a.type is None:
            self._check_choices(a, s)
            return s
        if str(a.type) == "str":
            self._check_choices(a, s)
            return s
        try:
            v = _convert_value(a.type, s)
        except ArgumentTypeError as e:
            raise ArgumentError("argument " + label + ": " + str(e))
        except (ValueError, TypeError):
            raise ArgumentError("argument " + label + ": invalid " + _type_name(a.type) +
                                " value: " + repr(s))
        self._check_choices(a, v)
        return v

    def _convert_default(self, a: _Action, s: str) -> object:
        if a.type is None or str(a.type) == "str":
            return s
        label = _action_display(a)
        try:
            return _convert_value(a.type, s)
        except ArgumentTypeError as e:
            raise ArgumentError("argument " + label + ": " + str(e))
        except (ValueError, TypeError):
            raise ArgumentError("argument " + label + ": invalid " + _type_name(a.type) +
                                " value: " + repr(s))

    def _store(self, a: _Action, ns: Namespace, value: object) -> None:
        if a.action == "help" or a.action == "version":
            return
        if a.action == "store" or a.action == "store_const" or \
                a.action == "BooleanOptionalAction":
            setattr(ns, a.dest, value)
        elif a.action == "append" or a.action == "append_const":
            cur = getattr(ns, a.dest)
            items: list[object] = []
            if not (cur is None):
                items = list(cur)
            items.append(value)
            setattr(ns, a.dest, items)
        elif a.action == "extend":
            cur2 = getattr(ns, a.dest)
            eitems: list[object] = []
            if not (cur2 is None):
                eitems = list(cur2)
            if isinstance(value, str):
                for ch2 in value:
                    eitems.append(ch2)
            elif isinstance(value, list):
                for x2 in value:
                    eitems.append(x2)
            else:
                eitems.append(value)
            setattr(ns, a.dest, eitems)
        elif a.action == "count":
            cur3 = getattr(ns, a.dest)
            n = 0
            if not (cur3 is None):
                n = cur3
            setattr(ns, a.dest, n + 1)
        else:
            setattr(ns, a.dest, value)

    def _take_values(self, a: _Action, name: str, argv: list[str], i: int,
                     explicit: object, only_pos: bool) -> tuple[int, object]:
        """从 argv[i:] 取值；返回 (新下标, 值)。值按 nargs 口径。"""
        n = a.nargs
        label = _action_display(a)
        if _is_zero_action(a.action):
            if not (explicit is None):
                raise ArgumentError("argument " + label + ": ignored explicit argument " +
                                    repr(explicit))
            if a.action == "store_true":
                return (i, True)
            if a.action == "store_false":
                return (i, False)
            if a.action == "count":
                return (i, 1)
            if a.action == "BooleanOptionalAction":
                # 与 CPython BooleanOptionalAction.__call__ 一致：
                # 按实际命中的选项串是否以 --no- 开头决定 True/False（精确名优先于前缀）。
                matched = name
                found_exact = False
                for s2 in a.option_strings:
                    if s2 == name:
                        matched = s2
                        found_exact = True
                        break
                if not found_exact:
                    for s3 in a.option_strings:
                        if len(name) >= 2 and len(name) < len(s3) and s3[:len(name)] == name:
                            matched = s3
                            break
                return (i, not (len(matched) >= 5 and matched[:5] == "--no-"))
            return (i, a.const)
        if not (explicit is None):
            v = self._convert(a, explicit)
            if n == "*" or n == "+" or (_nargs_int(n) >= 0 and _nargs_int(n) != 1):
                vs: list[object] = [v]
                return (i, vs)
            return (i, v)
        # 从后续 token 收集
        vals: list[str] = []
        j = i
        if n is None:
            if j >= len(argv) or (not only_pos and self._looks_like_option(argv[j])):
                raise ArgumentError("argument " + label + ": expected one argument")
            vals.append(argv[j])
            j += 1
            return (j, self._convert(a, vals[0]))
        ni = _nargs_int(n)
        if ni >= 0:
            k = 0
            while k < ni:
                if j >= len(argv) or (not only_pos and self._looks_like_option(argv[j])):
                    word = " argument"
                    if ni != 1:
                        word = " arguments"
                    raise ArgumentError("argument " + label + ": expected " + str(ni) + word)
                vals.append(argv[j])
                j += 1
                k += 1
            out: list[object] = []
            for s in vals:
                out.append(self._convert(a, s))
            return (j, out)
        if n == "?":
            if j < len(argv) and (only_pos or not self._looks_like_option(argv[j])):
                v = self._convert(a, argv[j])
                return (j + 1, v)
            return (j, a.const)
        if n == "*":
            while j < len(argv) and (only_pos or not self._looks_like_option(argv[j])):
                vals.append(argv[j])
                j += 1
            out2: list[object] = []
            for s in vals:
                out2.append(self._convert(a, s))
            return (j, out2)
        if n == "+":
            if j >= len(argv) or (not only_pos and self._looks_like_option(argv[j])):
                raise ArgumentError("argument " + label + ": expected at least one argument")
            while j < len(argv) and (only_pos or not self._looks_like_option(argv[j])):
                vals.append(argv[j])
                j += 1
            out3: list[object] = []
            for s in vals:
                out3.append(self._convert(a, s))
            return (j, out3)
        return (i, None)

    def _check_mutex(self, a: _Action, seen_non_default: list[_Action]) -> None:
        for m in self._mutually_exclusive_groups:
            if _in_actions(m._group_actions, a):
                for other in m._group_actions:
                    if other is a:
                        continue
                    if _in_actions(seen_non_default, other):
                        raise ArgumentError("argument " + _action_display(a) +
                                            ": not allowed with argument " + _action_display(other))

    def _do_version(self, a: _Action) -> None:
        v = a.version
        if v is None:
            if not hasattr(self, "version"):
                raise AttributeError("'ArgumentParser' object has no attribute 'version'")
            v = getattr(self, "version")
        s = str(v)
        s = s.replace("%(prog)s", self.prog)
        sys.stdout.write(s + "\n")
        self.exit(0)

    def convert_arg_line_to_args(self, arg_line: str) -> list[str]:
        return [arg_line]

    def _read_args_from_files(self, arg_strings: list[str]) -> list[str]:
        # fromfile_prefix_chars：以前缀字符开头的实参从文件逐行读取并递归展开。
        fc: str = ""
        if isinstance(self.fromfile_prefix_chars, str):
            fc = self.fromfile_prefix_chars
        if len(fc) == 0:
            return arg_strings
        new_args: list[str] = []
        for arg_string in arg_strings:
            if len(arg_string) == 0 or not (arg_string[0] in fc):
                new_args.append(arg_string)
                continue
            path = arg_string[1:]
            try:
                fp = open(path)
                try:
                    text = fp.read()
                finally:
                    fp.close()
            except OSError as err:
                raise ArgumentError(str(err))
            lines = _split_file_lines(text)
            file_args: list[str] = []
            for line in lines:
                for arg in self.convert_arg_line_to_args(line):
                    file_args.append(arg)
            expanded = self._read_args_from_files(file_args)
            for arg in expanded:
                new_args.append(arg)
        return new_args

    def _count_option_values(self, a: _Action, args: list[str],
                             start: int) -> int:
        if _is_zero_action(a.action):
            return 0
        n = a.nargs
        if n is None:
            if start < len(args) and not self._looks_like_option(args[start]):
                return 1
            return 0
        if n == "?":
            if start < len(args) and not self._looks_like_option(args[start]):
                return 1
            return 0
        if n == "*" or n == "+" or n == "...":
            cnt = 0
            j = start
            while j < len(args) and not self._looks_like_option(args[j]):
                cnt += 1
                j += 1
            return cnt
        ni = _nargs_int(n)
        if ni >= 0:
            cnt2 = 0
            j2 = start
            while cnt2 < ni and j2 < len(args) and not self._looks_like_option(args[j2]):
                cnt2 += 1
                j2 += 1
            return cnt2
        return 0

    def _reorder_intermixed(self, args: list[str]) -> list[str]:
        opts: list[str] = []
        pos: list[str] = []
        i = 0
        only_pos = False
        while i < len(args):
            tok = args[i]
            if only_pos:
                pos.append(tok)
                i += 1
                continue
            if tok == "--":
                i += 1
                while i < len(args):
                    pos.append(args[i])
                    i += 1
                break
            if not self._looks_like_option(tok):
                pos.append(tok)
                i += 1
                continue
            take = 0
            eq0 = tok.find("=")
            name0 = tok if eq0 < 0 else tok[:eq0]
            if self._is_long_opt(tok) or self._find_exact(name0) is not None:
                eq = eq0
                name = name0
                a = self._match_long(name, tok)
                if a is None:
                    opts.append(tok)
                    i += 1
                    continue
                if eq < 0:
                    take = self._count_option_values(a, args, i + 1)
            else:
                body = tok[1:]
                eq2 = body.find("=")
                if eq2 >= 0:
                    head = body[:eq2]
                    rest_val: object = body[eq2 + 1:]
                else:
                    head = body
                    rest_val = None
                k = 0
                while k < len(head):
                    opt = tok[0] + head[k]
                    a2 = self._find_exact(opt)
                    if a2 is None:
                        break
                    if _is_zero_action(a2.action):
                        k += 1
                        continue
                    if k + 1 < len(head) or not (rest_val is None):
                        take = 0
                    else:
                        take = self._count_option_values(a2, args, i + 1)
                    break
            opts.append(tok)
            z = i + 1
            stop = i + 1 + take
            while z < stop:
                opts.append(args[z])
                z += 1
            i = stop
        if len(pos) == 0:
            return opts
        res: list[str] = []
        for x in opts:
            res.append(x)
        res.append("--")
        for x in pos:
            res.append(x)
        return res

    def _parse_known(self, args: list[str],
                     namespace: Optional[Namespace]) -> tuple[Namespace, list[str]]:
        if self.fromfile_prefix_chars is not None:
            args = self._read_args_from_files(args)
        ns = Namespace()
        if not (namespace is None):
            ns = namespace
        for a in self._actions:
            if a.dest == SUPPRESS:
                continue
            if not hasattr(ns, a.dest):
                if a.default != SUPPRESS:
                    setattr(ns, a.dest, a.default)
        for dk in self._defaults:
            if not hasattr(ns, dk):
                setattr(ns, dk, self._defaults[dk])
        positionals: list[_Action] = []
        for a in self._actions:
            if len(a.option_strings) == 0:
                positionals.append(a)
        seen_actions: list[_Action] = []
        seen_non_default: list[_Action] = []
        extras: list[str] = []
        i = 0
        pos_idx = 0
        only_pos = False
        while i < len(args):
            tok = args[i]
            if not only_pos and tok == "--":
                only_pos = True
                i += 1
                continue
            if not only_pos and self._looks_like_option(tok):
                eq0 = tok.find("=")
                name0 = tok if eq0 < 0 else tok[:eq0]
                if self._is_long_opt(tok) or self._find_exact(name0) is not None:
                    eq = eq0
                    name = name0
                    explicit: object = None
                    if eq >= 0:
                        explicit = tok[eq + 1:]
                    a = self._match_long(name, tok)
                    if a is None:
                        extras.append(tok)
                        i += 1
                        continue
                    if a.action == "help":
                        self.print_help()
                        self.exit(0)
                    if a.action == "version":
                        self._do_version(a)
                    j, v = self._take_values(a, name, args, i + 1, explicit, only_pos)
                    self._check_mutex(a, seen_non_default)
                    self._store(a, ns, v)
                    seen_actions.append(a)
                    seen_non_default.append(a)
                    i = j
                else:
                    # 短选项：-abc bundling / -fval / -f=val / -f val
                    body = tok[1:]
                    eq = body.find("=")
                    if eq >= 0:
                        head = body[:eq]
                        rest_val: object = body[eq + 1:]
                    else:
                        head = body
                        rest_val = None
                    k = 0
                    consumed_next = False
                    while k < len(head):
                        opt = tok[0] + head[k]
                        a = None
                        for act in self._actions:
                            for s in act.option_strings:
                                if s == opt:
                                    a = act
                        if a is None:
                            extras.append(tok)
                            break
                        if a.action == "help":
                            self.print_help()
                            self.exit(0)
                        if a.action == "version":
                            self._do_version(a)
                        if _is_zero_action(a.action):
                            j, v = self._take_values(a, opt, args, i + 1, None, only_pos)
                            self._check_mutex(a, seen_non_default)
                            self._store(a, ns, v)
                            seen_actions.append(a)
                            seen_non_default.append(a)
                            k += 1
                            continue
                        #  takes value：bundling 剩余部分或 = 后的部分是值
                        attached: object = None
                        if k + 1 < len(head):
                            attached = head[k + 1:]
                        elif not (rest_val is None):
                            attached = rest_val
                        j = i + 1
                        if not (attached is None):
                            j, v = self._take_values(a, opt, args, i + 1, attached, only_pos)
                        else:
                            j, v = self._take_values(a, opt, args, i + 1, None, only_pos)
                        self._check_mutex(a, seen_non_default)
                        self._store(a, ns, v)
                        seen_actions.append(a)
                        seen_non_default.append(a)
                        consumed_next = j > i + 1
                        break
                    if consumed_next:
                        i = j
                    else:
                        i += 1
                continue
            # 位置参数
            if pos_idx < len(positionals):
                a = positionals[pos_idx]
                if a.action == "parsers":
                    names = a.name_map
                    if not (tok in names):
                        nm = a.dest
                        if nm == SUPPRESS:
                            nm = self._metavar(a)
                        ch: list[object] = a.choices
                        parts: list[str] = []
                        for c in ch:
                            parts.append(repr(str(c)))
                        raise ArgumentError("argument " + nm + ": invalid choice: " +
                                            repr(tok) + " (choose from " + ", ".join(parts) + ")")
                    child = names[tok]
                    if a.dest != SUPPRESS:
                        setattr(ns, a.dest, tok)
                    child_ns, child_extras = child.parse_known_args(args[i + 1:], None)
                    cd = vars(child_ns)
                    for ck in cd:
                        setattr(ns, ck, cd[ck])
                    for e2 in child_extras:
                        extras.append(e2)
                    seen_actions.append(a)
                    seen_non_default.append(a)
                    pos_idx += 1
                    i = len(args)
                    continue
                n = a.nargs
                if n is None:
                    v = self._convert(a, tok)
                    self._store(a, ns, v)
                    seen_actions.append(a)
                    seen_non_default.append(a)
                    pos_idx += 1
                    i += 1
                    continue
                if n == "?":
                    v = self._convert(a, tok)
                    self._store(a, ns, v)
                    seen_actions.append(a)
                    seen_non_default.append(a)
                    pos_idx += 1
                    i += 1
                    continue
                # * / + / N：连续吃非选项 token
                vals: list[str] = []
                j = i
                while j < len(args) and (only_pos or not self._looks_like_option(args[j])):
                    vals.append(args[j])
                    j += 1
                ni = _nargs_int(n)
                if ni >= 0:
                    if len(vals) < ni:
                        word = " argument"
                        if ni != 1:
                            word = " arguments"
                        raise ArgumentError("argument " + _action_display(a) +
                                            ": expected " + str(ni) + word)
                    vals = vals[:ni]
                    j = i + ni
                elif n == "+" and len(vals) == 0:
                    raise ArgumentError("argument " + _action_display(a) +
                                        ": expected at least one argument")
                out: list[object] = []
                for s in vals:
                    out.append(self._convert(a, s))
                self._store(a, ns, out)
                seen_actions.append(a)
                seen_non_default.append(a)
                pos_idx += 1
                i = j
                continue
            extras.append(tok)
            i += 1
        # 未出现的位置参数：按 nargs 补默认
        while pos_idx < len(positionals):
            a = positionals[pos_idx]
            n = a.nargs
            if a.action == "parsers":
                pos_idx += 1
                continue
            if n == "*":
                if a.dest != SUPPRESS:
                    if a.default is None:
                        empty: list[object] = []
                        setattr(ns, a.dest, empty)
                    elif a.default != SUPPRESS:
                        setattr(ns, a.dest, a.default)
            pos_idx += 1
        # required 检查 + 未出现 action 的字符串默认值转换（同 CPython）
        missing: list[str] = []
        for a in self._actions:
            if not _in_actions(seen_actions, a):
                if a.required:
                    missing.append(_action_display(a))
                else:
                    d0 = a.default
                    if not (d0 is None) and isinstance(d0, str):
                        if hasattr(ns, a.dest) and d0 is getattr(ns, a.dest):
                            v2 = self._convert_default(a, d0)
                            setattr(ns, a.dest, v2)
        if len(missing) > 0:
            self.error("the following arguments are required: " + ", ".join(missing))
        for m in self._mutually_exclusive_groups:
            if m.required:
                found = False
                for ma in m._group_actions:
                    if _in_actions(seen_non_default, ma):
                        found = True
                        break
                if not found:
                    names2: list[str] = []
                    for ma in m._group_actions:
                        if str(ma.help) != SUPPRESS:
                            names2.append(_action_display(ma))
                    self.error("one of the arguments " + " ".join(names2) + " is required")
        return (ns, extras)

    def _parse_known_guarded(self, args: list[str],
                             namespace: Optional[Namespace]) -> tuple[Namespace, list[str]]:
        # CPython parse_known_args：exit_on_error=True 时捕获 ArgumentError 转 error()，
        # False 时让 ArgumentError 直接抛给调用方；error() 自身始终退出码 2。
        if self.exit_on_error:
            try:
                return self._parse_known(args, namespace)
            except ArgumentError as e:
                self.error(str(e))
                return (Namespace(), [])
        return self._parse_known(args, namespace)

    def parse_known_args(self, argv: Optional[list[str]] = None,
                         namespace: Optional[Namespace] = None) -> tuple[Namespace, list[str]]:
        args: list[str] = []
        if argv is None:
            args = sys.argv[1:]
        else:
            args = argv
        return self._parse_known_guarded(args, namespace)

    def parse_args(self, args: Optional[list[str]] = None,
                   namespace: Optional[Namespace] = None) -> Namespace:
        ns, extras = self.parse_known_args(args, namespace)
        if len(extras) > 0:
            self.error("unrecognized arguments: " + " ".join(extras))
        return ns

    def parse_known_intermixed_args(self, args: Optional[list[str]] = None,
                                    namespace: Optional[Namespace] = None) -> tuple[Namespace, list[str]]:
        argv: list[str] = []
        if args is None:
            argv = sys.argv[1:]
        else:
            argv = args
        for a in self._actions:
            if len(a.option_strings) == 0:
                if a.nargs == "..." or a.nargs == "A...":
                    raise TypeError("parse_intermixed_args: positional arg with nargs=" + str(a.nargs))
        reordered = self._reorder_intermixed(argv)
        return self._parse_known_guarded(reordered, namespace)

    def parse_intermixed_args(self, args: Optional[list[str]] = None,
                              namespace: Optional[Namespace] = None) -> Namespace:
        ns, extras = self.parse_known_intermixed_args(args, namespace)
        if len(extras) > 0:
            self.error("unrecognized arguments: " + " ".join(extras))
        return ns
