from typing import cast
import sys
from os.path import basename
from os.path import exists
import re
from typing import Callable
import os
from os.path import exists, isdir, join
import hashlib
import heapq
import time
import base64
import random
import math

class _k00m00_Feature:
    """CPython __future__._Feature 的最小同形：optional/mandatory 版本号。

    版本号在 CPython 里是 5 元组（3, 7, 0, "beta", 1），pyadamas 的元组元素
    类型必须一致，这里退化成整数（0 表示「与本编译器无关」）；真要用版本
    判断的反射代码不在自举范围内。
    """

    def __init__(self, name: str, optional: int, mandatory: int) -> None:
        self.name = name
        self.optional = optional
        self.mandatory = mandatory

    def getOptionalRelease(self) -> int:
        return self.optional

    def getMandatoryRelease(self) -> int:
        return self.mandatory

    def __repr__(self) -> str:
        return '<future feature %s>' % self.name
k00m00_nested_scopes: _k00m00_Feature = _k00m00_Feature('nested_scopes', 0, 0)
k00m00_generators: _k00m00_Feature = _k00m00_Feature('generators', 0, 0)
k00m00_division: _k00m00_Feature = _k00m00_Feature('division', 0, 0)
k00m00_absolute_import: _k00m00_Feature = _k00m00_Feature('absolute_import', 0, 0)
k00m00_with_statement: _k00m00_Feature = _k00m00_Feature('with_statement', 0, 0)
k00m00_print_function: _k00m00_Feature = _k00m00_Feature('print_function', 0, 0)
k00m00_unicode_literals: _k00m00_Feature = _k00m00_Feature('unicode_literals', 0, 0)
k00m00_generator_stop: _k00m00_Feature = _k00m00_Feature('generator_stop', 0, 0)
k00m00_barry_as_FLUFL: _k00m00_Feature = _k00m00_Feature('barry_as_FLUFL', 0, 0)
k00m00_annotations: _k00m00_Feature = _k00m00_Feature('annotations', 0, 0)

def k00m01_read_bin(path: str) -> bytes:
    f = open(path, 'rb')
    data: bytes = cast(bytes, f.read())
    f.close()
    return data
def k00m01_write_bin(path: str, data: bytes) -> None:
    f = open(path, 'wb')
    f.write(cast(str, data))
    f.close()

class k00m02_ABC:
    pass
class k00m02_ABCMeta:
    pass
def k00m02_abstractmethod(f: Any) -> Any:
    """抽象方法标记：编译期由 typecheck 识别并记录，运行期原样返回函数。"""
    return f
def k00m02_abstractclassmethod(f: Any) -> Any:
    return f
def k00m02_abstractstaticmethod(f: Any) -> Any:
    return f

class k00m03_ArgumentTypeError(Exception):
    pass
class k00m03_ArgumentError(Exception):
    pass
class k00m03_Namespace:
    """解析结果命名空间：成员存在运行期动态属性表里。"""

    def __init__(self, **kwargs: object) -> None:
        for k in kwargs:
            setattr(self, k, kwargs[k])

    def __repr__(self) -> str:
        d = vars(self)
        parts: list[str] = []
        for k in d:
            parts.append(k + '=' + repr(d[k]))
        return 'Namespace(' + ', '.join(parts) + ')'

    def __contains__(self, key: Any) -> bool:
        return hasattr(self, key)
def _k00m03_type_name(conv: object) -> str:
    if conv is None:
        return 'str'
    name = str(conv)
    if name == 'int' or name == 'float' or name == 'str' or (name == 'bool'):
        return name
    return 'value'
def _k00m03_convert_value(conv: object, s: str) -> object:
    if conv is None:
        return s
    name = str(conv)
    if name == 'int':
        return int(s)
    if name == 'float':
        return float(s)
    if name == 'str':
        return s
    if name == 'bool':
        return bool(s)
    return conv(s)
class _k00m03_Action:
    option_strings: list[str]
    dest: str
    action: str
    nargs: object
    const: object
    default: object
    type: object
    choices: object
    required: bool
    help: str
    metavar: object

    def __init__(self, option_strings: list[str], dest: str, action: str, nargs: object, const: object, default: object, type: object, choices: object, required: bool, help: str, metavar: object) -> None:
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
def _k00m03_looks_like_option(s: str) -> bool:
    if len(s) < 2 or s[0] != '-':
        return False
    if s[1:].isdigit():
        return False
    return True
def _k00m03_is_long(s: str) -> bool:
    return len(s) > 2 and s[0] == '-' and (s[1] == '-')
def _k00m03_nargs_int(n: object) -> int:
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
        if c < '0' or c > '9':
            return -1
        i += 1
    return int(s)
class k00m03_ArgumentParser:
    prog: str
    description: str
    epilog: str
    add_help: bool
    allow_abbrev: bool
    usage: str
    _actions: list[_k00m03_Action]

    def __init__(self, prog: str='', description: str='', epilog: str='', add_help: bool=True, allow_abbrev: bool=True, usage: str='') -> None:
        if len(prog) == 0:
            prog = basename(sys.argv[0])
        self.prog = prog
        self.description = description
        self.epilog = epilog
        self.add_help = add_help
        self.allow_abbrev = allow_abbrev
        self.usage = usage
        self._actions = []
        if add_help:
            self.add_argument('-h', '--help', action='help', help='show this help message and exit')

    def add_argument(self, *name_or_flags: str, action: str='store', nargs: object=None, const: object=None, default: object=None, type: object=None, choices: object=None, required: bool=False, help: str='', metavar: object=None, dest: str='') -> _k00m03_Action:
        if len(name_or_flags) == 0:
            raise ValueError('expected one argument')
        known = action == 'store' or action == 'store_true' or action == 'store_false' or (action == 'store_const') or (action == 'append') or (action == 'append_const') or (action == 'count') or (action == 'help')
        if not known:
            raise ValueError("unknown action '" + action + "'")
        zero_nargs = action == 'store_true' or action == 'store_false' or action == 'store_const' or (action == 'count') or (action == 'help') or (action == 'append_const')
        if zero_nargs and (not nargs is None):
            cls = '_StoreAction'
            if action == 'store_true':
                cls = '_StoreTrueAction'
            elif action == 'store_false':
                cls = '_StoreFalseAction'
            elif action == 'store_const':
                cls = '_StoreConstAction'
            elif action == 'count':
                cls = '_CountAction'
            elif action == 'help':
                cls = '_HelpAction'
            elif action == 'append_const':
                cls = '_AppendConstAction'
            raise TypeError(cls + ".__init__() got an unexpected keyword argument 'nargs'")
        optional = name_or_flags[0][0] == '-'
        option_strings: list[str] = []
        d = dest
        if optional:
            for s in name_or_flags:
                if s[0] != '-':
                    raise ValueError("expected an option starting with '-'")
                for prev in self._actions:
                    for os2 in prev.option_strings:
                        if os2 == s:
                            raise k00m03_ArgumentError('argument ' + s + ': conflicting option string: ' + s)
                option_strings.append(s)
            if len(d) == 0:
                d = option_strings[0]
                for s in option_strings:
                    if len(s) > 2 and s[0] == '-' and (s[1] == '-'):
                        d = s
                        break
                d = d.lstrip('-').replace('-', '_')
            if action == 'store_true':
                if default is None:
                    default = False
                const = True
            elif action == 'store_false':
                if default is None:
                    default = True
                const = False
            elif action == 'count':
                pass
            elif action == 'store_const' or action == 'append_const':
                if const is None:
                    raise ValueError("const is required for action '" + action + "'")
        else:
            if len(name_or_flags) != 1:
                raise ValueError('expected one positional name')
            if len(d) == 0:
                d = name_or_flags[0]
            if action == 'store_true' or action == 'store_false' or action == 'store_const' or (action == 'count') or (action == 'help'):
                raise ValueError("action '" + action + "' is not valid for positionals")
            required = True
            if not nargs is None and (nargs == '?' or nargs == '*'):
                required = False
        a = _k00m03_Action(option_strings, d, action, nargs, const, default, type, choices, required, help, metavar)
        self._actions.append(a)
        return a

    def _metavar(self, a: _k00m03_Action) -> str:
        if not a.metavar is None:
            return str(a.metavar)
        if not a.choices is None:
            ch: list[object] = a.choices
            parts: list[str] = []
            for c in ch:
                parts.append(str(c))
            return '{' + ','.join(parts) + '}'
        if len(a.option_strings) == 0:
            return a.dest
        return a.dest.upper()

    def _args_string(self, a: _k00m03_Action, mv: str) -> str:
        n = a.nargs
        if n is None:
            return mv
        ni = _k00m03_nargs_int(n)
        if ni >= 0:
            parts: list[str] = []
            i = 0
            while i < ni:
                parts.append(mv)
                i += 1
            return ' '.join(parts)
        if n == '?':
            return '[' + mv + ']'
        if n == '*':
            return '[' + mv + ' ...]'
        if n == '+':
            return mv + ' [' + mv + ' ...]'
        return mv

    def _usage_part(self, a: _k00m03_Action) -> str:
        mv = self._metavar(a)
        if len(a.option_strings) == 0:
            n = a.nargs
            if n == '?':
                return '[' + mv + ']'
            if n == '*':
                return '[' + mv + ' ...]'
            if n == '+':
                return mv + ' [' + mv + ' ...]'
            ni = _k00m03_nargs_int(n)
            if ni >= 0 and ni != 1:
                return self._args_string(a, mv)
            return mv
        zero = a.action == 'store_true' or a.action == 'store_false' or a.action == 'store_const' or (a.action == 'count') or (a.action == 'help') or (a.action == 'append_const')
        s = a.option_strings[0]
        if not zero:
            s = s + ' ' + self._args_string(a, mv)
        if a.required:
            return s
        return '[' + s + ']'

    def _usage_lines(self, parts: list[str], indent: str, start_len: int) -> list[str]:
        width = 78
        lines: list[str] = []
        line: list[str] = []
        line_len = start_len
        for part in parts:
            if line_len + 1 + len(part) > width and len(line) > 0:
                lines.append(indent + ' '.join(line))
                line = []
                line_len = len(indent) - 1
            line.append(part)
            line_len += len(part) + 1
        if len(line) > 0:
            lines.append(indent + ' '.join(line))
        return lines

    def format_usage(self) -> str:
        if len(self.usage) > 0:
            return 'usage: ' + self.usage.replace('%(prog)s', self.prog) + '\n'
        opt_parts: list[str] = []
        pos_parts: list[str] = []
        for a in self._actions:
            if len(a.option_strings) > 0:
                opt_parts.append(self._usage_part(a))
            else:
                pos_parts.append(self._usage_part(a))
        prog = self.prog
        full = prog
        for p in opt_parts:
            full += ' ' + p
        for p in pos_parts:
            full += ' ' + p
        if 7 + len(full) <= 78:
            return 'usage: ' + full + '\n'
        lines: list[str] = []
        if 7 + len(prog) <= 58:
            indent = ' ' * (7 + len(prog) + 1)
            first: list[str] = [prog]
            first.extend(opt_parts)
            lines = self._usage_lines(first, indent, 6)
            if len(lines) > 0:
                lines[0] = 'usage: ' + lines[0][len(indent):]
            lines.extend(self._usage_lines(pos_parts, indent, len(indent) - 1))
        else:
            indent = ' ' * 7
            allp: list[str] = []
            allp.extend(opt_parts)
            allp.extend(pos_parts)
            wrapped = self._usage_lines(allp, indent, 6)
            lines.append(prog)
            lines.extend(wrapped)
            lines[0] = 'usage: ' + lines[0]
        return '\n'.join(lines) + '\n'

    def _invocation(self, a: _k00m03_Action) -> str:
        if len(a.option_strings) == 0:
            return self._metavar(a)
        s = ', '.join(a.option_strings)
        zero = a.action == 'store_true' or a.action == 'store_false' or a.action == 'store_const' or (a.action == 'count') or (a.action == 'help') or (a.action == 'append_const')
        if not zero:
            s += ' ' + self._args_string(a, self._metavar(a))
        return s

    def _fill(self, text: str, width: int, indent: str) -> str:
        words = text.split()
        if len(words) == 0:
            return ''
        lines: list[str] = []
        cur = indent + words[0]
        i = 1
        while i < len(words):
            if len(cur) + 1 + len(words[i]) > width:
                lines.append(cur)
                cur = indent + words[i]
            else:
                cur += ' ' + words[i]
            i += 1
        lines.append(cur)
        return '\n'.join(lines)

    def format_help(self) -> str:
        width = 78
        out = self.format_usage()
        if len(self.description) > 0:
            out += '\n' + self._fill(self.description, width, '') + '\n'
        positionals: list[_k00m03_Action] = []
        optionals: list[_k00m03_Action] = []
        for a in self._actions:
            if len(a.option_strings) == 0:
                positionals.append(a)
            else:
                optionals.append(a)
        maxlen = 0
        for a in self._actions:
            inv = self._invocation(a)
            if len(inv) > maxlen:
                maxlen = len(inv)
        help_pos = maxlen + 4
        if help_pos > 24:
            help_pos = 24
        if len(positionals) > 0:
            out += '\npositional arguments:\n'
            for a in positionals:
                out += self._help_entry(a, help_pos, width)
        if len(optionals) > 0:
            out += '\noptions:\n'
            for a in optionals:
                out += self._help_entry(a, help_pos, width)
        if len(self.epilog) > 0:
            out += '\n' + self._fill(self.epilog, width, '') + '\n'
        return out

    def _help_entry(self, a: _k00m03_Action, help_pos: int, width: int) -> str:
        inv = self._invocation(a)
        header = '  ' + inv
        if len(a.help) == 0:
            return header + '\n'
        if len(header) + 2 <= help_pos:
            pad = help_pos - len(header)
            spaces = ''
            i = 0
            while i < pad:
                spaces += ' '
                i += 1
            first = header + spaces
        else:
            first = header + '\n' + ' ' * help_pos
        help_width = width - help_pos
        if help_width < 10:
            help_width = 10
        wrapped = self._fill(a.help, help_width, '')
        nl = wrapped.find('\n')
        if nl < 0:
            return first + wrapped + '\n'
        out = first + wrapped[:nl] + '\n'
        rest = wrapped[nl + 1:]
        for ln in rest.split('\n'):
            out += ' ' * help_pos + ln + '\n'
        return out

    def print_usage(self, f: file=None) -> None:
        if f is None:
            f = sys.stdout
        f.write(self.format_usage())

    def print_help(self, f: file=None) -> None:
        if f is None:
            f = sys.stdout
        f.write(self.format_help())

    def exit(self, status: int=0, message: str='') -> None:
        if len(message) > 0:
            sys.stderr.write(message)
        sys.exit(status)

    def error(self, message: str) -> None:
        self.print_usage(sys.stderr)
        self.exit(2, self.prog + ': error: ' + message + '\n')

    def _match_long(self, name: str) -> Optional[_k00m03_Action]:
        exact: list[_k00m03_Action] = []
        prefix: list[_k00m03_Action] = []
        for a in self._actions:
            for s in a.option_strings:
                if s == name:
                    exact.append(a)
                elif self.allow_abbrev and len(s) > len(name) and (s[:len(name)] == name):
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
            self.error('ambiguous option: ' + name + ' could match ' + ', '.join(names))
        return None

    def _check_choices(self, a: _k00m03_Action, name: str, value: object) -> None:
        if a.choices is None:
            return
        ch: list[object] = a.choices
        if value in ch:
            return
        parts: list[str] = []
        for c in ch:
            parts.append(str(c))
        self.error('argument ' + name + ': invalid choice: ' + repr(value) + ' (choose from ' + ', '.join(parts) + ')')

    def _convert(self, a: _k00m03_Action, name: str, s: str) -> object:
        if a.type is None:
            self._check_choices(a, name, s)
            return s
        if str(a.type) == 'str':
            self._check_choices(a, name, s)
            return s
        try:
            v = _k00m03_convert_value(a.type, s)
        except k00m03_ArgumentTypeError as e:
            self.error('argument ' + name + ': ' + str(e))
            return None
        except (ValueError, TypeError):
            self.error('argument ' + name + ': invalid ' + _k00m03_type_name(a.type) + ' value: ' + repr(s))
            return None
        self._check_choices(a, name, v)
        return v

    def _store(self, a: _k00m03_Action, ns: k00m03_Namespace, value: object) -> None:
        if a.action == 'store' or a.action == 'store_const' or a.action == 'help':
            setattr(ns, a.dest, value)
        elif a.action == 'append' or a.action == 'append_const':
            cur = getattr(ns, a.dest)
            items: list[object] = []
            if not cur is None:
                items = list(cur)
            items.append(value)
            setattr(ns, a.dest, items)
        elif a.action == 'count':
            cur = getattr(ns, a.dest)
            n = 0
            if not cur is None:
                n = cur
            setattr(ns, a.dest, n + 1)
        else:
            setattr(ns, a.dest, value)

    def _take_values(self, a: _k00m03_Action, name: str, argv: list[str], i: int, explicit: object, only_pos: bool) -> tuple[int, object]:
        """从 argv[i:] 取值；返回 (新下标, 值)。值按 nargs 口径。"""
        n = a.nargs
        zero = a.action == 'store_true' or a.action == 'store_false' or a.action == 'store_const' or (a.action == 'count') or (a.action == 'help') or (a.action == 'append_const')
        if zero:
            if not explicit is None:
                self.error('argument ' + name + ': ignored explicit argument ' + repr(explicit))
            if a.action == 'store_true':
                return (i, True)
            if a.action == 'store_false':
                return (i, False)
            if a.action == 'count':
                return (i, 1)
            return (i, a.const)
        if not explicit is None:
            v = self._convert(a, name, explicit)
            if n == '*' or n == '+' or (_k00m03_nargs_int(n) >= 0 and _k00m03_nargs_int(n) != 1):
                vs: list[object] = [v]
                return (i, vs)
            return (i, v)
        vals: list[str] = []
        j = i
        if n is None:
            if j >= len(argv) or (not only_pos and _k00m03_looks_like_option(argv[j])):
                self.error('argument ' + name + ': expected one argument')
            vals.append(argv[j])
            j += 1
            return (j, self._convert(a, name, vals[0]))
        ni = _k00m03_nargs_int(n)
        if ni >= 0:
            k = 0
            while k < ni:
                if j >= len(argv) or (not only_pos and _k00m03_looks_like_option(argv[j])):
                    word = ' argument'
                    if ni != 1:
                        word = ' arguments'
                    self.error('argument ' + name + ': expected ' + str(ni) + word)
                vals.append(argv[j])
                j += 1
                k += 1
            out: list[object] = []
            for s in vals:
                out.append(self._convert(a, name, s))
            return (j, out)
        if n == '?':
            if j < len(argv) and (only_pos or not _k00m03_looks_like_option(argv[j])):
                v = self._convert(a, name, argv[j])
                return (j + 1, v)
            return (j, a.const)
        if n == '*':
            while j < len(argv) and (only_pos or not _k00m03_looks_like_option(argv[j])):
                vals.append(argv[j])
                j += 1
            out2: list[object] = []
            for s in vals:
                out2.append(self._convert(a, name, s))
            return (j, out2)
        if n == '+':
            if j >= len(argv) or (not only_pos and _k00m03_looks_like_option(argv[j])):
                self.error('argument ' + name + ': expected at least one argument')
            while j < len(argv) and (only_pos or not _k00m03_looks_like_option(argv[j])):
                vals.append(argv[j])
                j += 1
            out3: list[object] = []
            for s in vals:
                out3.append(self._convert(a, name, s))
            return (j, out3)
        return (i, None)

    def parse_known_args(self, argv: Optional[list[str]]=None) -> tuple[k00m03_Namespace, list[str]]:
        args: list[str] = []
        if argv is None:
            args = sys.argv[1:]
        else:
            args = argv
        ns = k00m03_Namespace()
        for a in self._actions:
            if a.action == 'help':
                continue
            if not hasattr(ns, a.dest):
                setattr(ns, a.dest, a.default)
        positionals: list[_k00m03_Action] = []
        for a in self._actions:
            if len(a.option_strings) == 0:
                positionals.append(a)
        seen: list[str] = []
        extras: list[str] = []
        i = 0
        pos_idx = 0
        only_pos = False
        while i < len(args):
            tok = args[i]
            if not only_pos and tok == '--':
                only_pos = True
                i += 1
                continue
            if not only_pos and _k00m03_looks_like_option(tok):
                if _k00m03_is_long(tok):
                    eq = tok.find('=')
                    name = tok
                    explicit: object = None
                    if eq >= 0:
                        name = tok[:eq]
                        explicit = tok[eq + 1:]
                    a = self._match_long(name)
                    if a is None:
                        extras.append(tok)
                        i += 1
                        continue
                    if a.action == 'help':
                        self.print_help()
                        self.exit(0)
                    j, v = self._take_values(a, name, args, i + 1, explicit, only_pos)
                    self._store(a, ns, v)
                    seen.append(a.dest)
                    i = j
                else:
                    body = tok[1:]
                    eq = body.find('=')
                    if eq >= 0:
                        head = body[:eq]
                        rest_val: object = body[eq + 1:]
                    else:
                        head = body
                        rest_val = None
                    k = 0
                    consumed_next = False
                    while k < len(head):
                        opt = '-' + head[k]
                        a = None
                        for act in self._actions:
                            for s in act.option_strings:
                                if s == opt:
                                    a = act
                        if a is None:
                            extras.append(tok)
                            break
                        if a.action == 'help':
                            self.print_help()
                            self.exit(0)
                        zero = a.action == 'store_true' or a.action == 'store_false' or a.action == 'store_const' or (a.action == 'count') or (a.action == 'append_const')
                        if zero:
                            j, v = self._take_values(a, opt, args, i + 1, None, only_pos)
                            self._store(a, ns, v)
                            seen.append(a.dest)
                            k += 1
                            continue
                        attached: object = None
                        if k + 1 < len(head):
                            attached = head[k + 1:]
                        elif not rest_val is None:
                            attached = rest_val
                        j = i + 1
                        if not attached is None:
                            j, v = self._take_values(a, opt, args, i + 1, attached, only_pos)
                        else:
                            j, v = self._take_values(a, opt, args, i + 1, None, only_pos)
                        self._store(a, ns, v)
                        seen.append(a.dest)
                        consumed_next = j > i + 1
                        break
                    if consumed_next:
                        i = j
                    else:
                        i += 1
                continue
            if pos_idx < len(positionals):
                a = positionals[pos_idx]
                n = a.nargs
                if n is None:
                    v = self._convert(a, a.dest, tok)
                    self._store(a, ns, v)
                    seen.append(a.dest)
                    pos_idx += 1
                    i += 1
                    continue
                if n == '?':
                    v = self._convert(a, a.dest, tok)
                    self._store(a, ns, v)
                    seen.append(a.dest)
                    pos_idx += 1
                    i += 1
                    continue
                vals: list[str] = []
                j = i
                while j < len(args) and (only_pos or not _k00m03_looks_like_option(args[j])):
                    vals.append(args[j])
                    j += 1
                ni = _k00m03_nargs_int(n)
                if ni >= 0:
                    if len(vals) < ni:
                        word = ' argument'
                        if ni != 1:
                            word = ' arguments'
                        self.error('argument ' + a.dest + ': expected ' + str(ni) + word)
                    vals = vals[:ni]
                    j = i + ni
                elif n == '+' and len(vals) == 0:
                    self.error('argument ' + a.dest + ': expected at least one argument')
                out: list[object] = []
                for s in vals:
                    out.append(self._convert(a, a.dest, s))
                self._store(a, ns, out)
                seen.append(a.dest)
                pos_idx += 1
                i = j
                continue
            extras.append(tok)
            i += 1
        while pos_idx < len(positionals):
            a = positionals[pos_idx]
            n = a.nargs
            if n == '?':
                if not a.default is None:
                    setattr(ns, a.dest, a.default)
                else:
                    setattr(ns, a.dest, a.const)
            elif n == '*':
                if not a.default is None:
                    setattr(ns, a.dest, a.default)
                else:
                    setattr(ns, a.dest, [])
            pos_idx += 1
        missing: list[str] = []
        for a in self._actions:
            if a.required and a.dest not in seen:
                if len(a.option_strings) > 0:
                    missing.append(a.option_strings[0])
                else:
                    missing.append(a.dest)
        if len(missing) > 0:
            self.error('the following arguments are required: ' + ', '.join(missing))
        return (ns, extras)

    def parse_args(self, args: Optional[list[str]]=None) -> k00m03_Namespace:
        ns, extras = self.parse_known_args(args)
        if len(extras) > 0:
            self.error('unrecognized arguments: ' + ' '.join(extras))
        return ns

_k00m04_B64 = 'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/'
_k00m04_URL = 'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_'
_k00m04_B32 = 'ABCDEFGHIJKLMNOPQRSTUVWXYZ234567'
_k00m04_HEX = '0123456789abcdef'
_k00m04_b32_lookup: list[int] = []
_k00m04_i = 0
while _k00m04_i < 256:
    _k00m04_b32_lookup.append(-1)
    _k00m04_i += 1
_k00m04_i = 0
while _k00m04_i < 32:
    _k00m04_b32_lookup[ord(_k00m04_B32[_k00m04_i])] = _k00m04_i
    _k00m04_i += 1
_k00m04_hex_lookup: list[int] = []
_k00m04_i = 0
while _k00m04_i < 256:
    _k00m04_hex_lookup.append(-1)
    _k00m04_i += 1
_k00m04_i = 0
while _k00m04_i < 10:
    _k00m04_hex_lookup[48 + _k00m04_i] = _k00m04_i
    _k00m04_i += 1
_k00m04_i = 0
while _k00m04_i < 6:
    _k00m04_hex_lookup[97 + _k00m04_i] = 10 + _k00m04_i
    _k00m04_hex_lookup[65 + _k00m04_i] = 10 + _k00m04_i
    _k00m04_i += 1
def k00m04_b64encode(data: bytes) -> bytes:
    return __pa_b64encode(data, 0)
def k00m04_urlsafe_b64encode(data: bytes) -> bytes:
    return __pa_b64encode(data, 1)
def k00m04_b64decode(data: bytes) -> bytes:
    return __pa_b64decode(data)
def k00m04_standard_b64encode(data: bytes) -> bytes:
    return __pa_b64encode(data, 0)
def k00m04_standard_b64decode(data: bytes) -> bytes:
    return __pa_b64decode(data)
def k00m04_b16encode(data: bytes) -> bytes:
    out: list[int] = []
    for b in data:
        out.append(ord(_k00m04_HEX[b >> 4 & 15]))
        out.append(ord(_k00m04_HEX[b & 15]))
    return bytes(out)
def k00m04_b16decode(data: bytes) -> bytes:
    out: list[int] = []
    n = len(data)
    if n % 2 != 0:
        raise ValueError('Non-base16 digit found')
    i = 0
    while i + 1 < n:
        hi = _k00m04_hex_lookup[data[i]]
        lo = _k00m04_hex_lookup[data[i + 1]]
        if hi < 0 or lo < 0:
            raise ValueError('Non-base16 digit found')
        out.append(hi << 4 | lo)
        i += 2
    return bytes(out)
def k00m04_b32encode(data: bytes) -> bytes:
    out: list[int] = []
    buf = 0
    bits = 0
    for b in data:
        buf = buf << 8 | b
        bits += 8
        while bits >= 5:
            bits -= 5
            out.append(ord(_k00m04_B32[buf >> bits & 31]))
    if bits > 0:
        out.append(ord(_k00m04_B32[buf << 5 - bits & 31]))
    while len(out) % 8 != 0:
        out.append(61)
    return bytes(out)
def k00m04_b32decode(data: bytes) -> bytes:
    out: list[int] = []
    buf = 0
    bits = 0
    for ch in data:
        if ch == 61:
            continue
        v = _k00m04_b32_lookup[ch]
        if v < 0:
            raise ValueError('invalid base32 character')
        buf = buf << 5 | v
        bits += 5
        if bits >= 8:
            bits -= 8
            out.append(buf >> bits & 255)
            buf = buf & (1 << bits) - 1
    return bytes(out)
def k00m04_encodebytes(data: bytes) -> bytes:
    enc = k00m04_b64encode(data)
    out: list[int] = []
    i = 0
    while i < len(enc):
        chunk = enc[i:i + 76]
        for ch in chunk:
            out.append(ch)
        out.append(10)
        i += 76
    return bytes(out)
def k00m04_decodebytes(data: bytes) -> bytes:
    out: list[int] = []
    for ch in data:
        if ch == 10 or ch == 13:
            continue
        out.append(ch)
    return k00m04_b64decode(bytes(out))
def k00m04_urlsafe_b64decode(data: bytes) -> bytes:
    return __pa_b64decode(data)

class k00m05_Error(ValueError):
    pass
_k00m05_HEX = '0123456789abcdef'
_k00m05_VAL: list[int] = []
_k00m05_i = 0
while _k00m05_i < 256:
    _k00m05_VAL.append(-1)
    _k00m05_i += 1
_k00m05_i = 0
while _k00m05_i < 10:
    _k00m05_VAL[48 + _k00m05_i] = _k00m05_i
    _k00m05_i += 1
_k00m05_i = 0
while _k00m05_i < 6:
    _k00m05_VAL[97 + _k00m05_i] = 10 + _k00m05_i
    _k00m05_VAL[65 + _k00m05_i] = 10 + _k00m05_i
    _k00m05_i += 1
def k00m05_hexlify(data: bytes) -> bytes:
    out: list[int] = []
    for b in data:
        out.append(ord(_k00m05_HEX[b >> 4 & 15]))
        out.append(ord(_k00m05_HEX[b & 15]))
    return bytes(out)
def k00m05_unhexlify(data: bytes) -> bytes:
    out: list[int] = []
    n = len(data)
    if n % 2 != 0:
        raise k00m05_Error('Odd-length string')
    i = 0
    while i + 1 < n:
        hi = _k00m05_VAL[data[i]]
        lo = _k00m05_VAL[data[i + 1]]
        if hi < 0 or lo < 0:
            raise k00m05_Error('Non-hexadecimal digit found')
        out.append(hi << 4 | lo)
        i += 2
    return bytes(out)
def k00m05_b2a_hex(data: bytes) -> bytes:
    return k00m05_hexlify(data)
def k00m05_a2b_hex(data: bytes) -> bytes:
    return k00m05_unhexlify(data)

def k00m06_bisect_left(a: list[int], x: int, lo: int=0, hi: int=0) -> int:
    if hi <= 0 or hi > len(a):
        hi = len(a)
    while lo < hi:
        mid = (lo + hi) // 2
        if a[mid] < x:
            lo = mid + 1
        else:
            hi = mid
    return lo
def k00m06_bisect_right(a: list[int], x: int, lo: int=0, hi: int=0) -> int:
    if hi <= 0 or hi > len(a):
        hi = len(a)
    while lo < hi:
        mid = (lo + hi) // 2
        if x < a[mid]:
            hi = mid
        else:
            lo = mid + 1
    return lo
def k00m06_bisect(a: list[int], x: int, lo: int=0, hi: int=0) -> int:
    return k00m06_bisect_right(a, x, lo, hi)
def k00m06_insort_left(a: list[int], x: int, lo: int=0, hi: int=0) -> None:
    a.insert(k00m06_bisect_left(a, x, lo, hi), x)
def k00m06_insort_right(a: list[int], x: int, lo: int=0, hi: int=0) -> None:
    a.insert(k00m06_bisect_right(a, x, lo, hi), x)
def k00m06_insort(a: list[int], x: int, lo: int=0, hi: int=0) -> None:
    k00m06_insort_right(a, x, lo, hi)

k00m07_mdays: list[int] = [0, 31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31]
k00m07_day_name: list[str] = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday']
k00m07_day_abbr: list[str] = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun']
k00m07_month_name: list[str] = ['', 'January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December']
k00m07_month_abbr: list[str] = ['', 'Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']
k00m07_error: Any = ValueError
k00m07_MONDAY: int = 0
k00m07_TUESDAY: int = 1
k00m07_WEDNESDAY: int = 2
k00m07_THURSDAY: int = 3
k00m07_FRIDAY: int = 4
k00m07_SATURDAY: int = 5
k00m07_SUNDAY: int = 6
_k00m07_MINYEAR = 1
_k00m07_MAXYEAR = 9999
class k00m07_IllegalMonthError(ValueError):
    """月份不在 1..12。"""
class k00m07_IllegalWeekdayError(ValueError):
    """星期不在 0..6。"""
_k00m07_firstweekday = 0
def k00m07_firstweekday() -> int:
    """当前每周第一天（0=周一）。"""
    return _k00m07_firstweekday
def k00m07_setfirstweekday(firstweekday: int) -> None:
    """设置每周第一天（0=周一 .. 6=周日）。"""
    global _firstweekday
    if firstweekday < 0 or firstweekday > 6:
        raise k00m07_IllegalWeekdayError('bad weekday number ' + str(firstweekday) + '; must be 0 (Monday) to 6 (Sunday)')
    _k00m07_firstweekday = firstweekday
def k00m07_isleap(year: int) -> bool:
    """闰年判定。"""
    return year % 4 == 0 and (year % 100 != 0 or year % 400 == 0)
def k00m07_leapdays(y1: int, y2: int) -> int:
    """[y1, y2) 区间内的闰年数。"""
    a = y1 - 1
    b = y2 - 1
    return b // 4 - a // 4 - (b // 100 - a // 100) + (b // 400 - a // 400)
def _k00m07_days_from_civil(y: int, m: int, d: int) -> int:
    """公历日期到 1970-01-01 的天数（可正可负）。"""
    yy = y
    if m <= 2:
        yy = y - 1
    era = yy // 400
    yoe = yy - era * 400
    mp = (m + 9) % 12
    doy = (153 * mp + 2) // 5 + d - 1
    doe = yoe * 365 + yoe // 4 - yoe // 100 + doy
    return era * 146097 + doe - 719468
def _k00m07_monthlen(year: int, month: int) -> int:
    base = k00m07_mdays[month]
    if month == 2 and k00m07_isleap(year):
        return base + 1
    return base
def _k00m07_validate_month(month: int) -> None:
    if month < 1 or month > 12:
        raise k00m07_IllegalMonthError('bad month number ' + str(month) + '; must be 1-12')
def k00m07_weekday(year: int, month: int, day: int) -> int:
    """返回星期（0=周一 .. 6=周日）。"""
    y = year
    if y < _k00m07_MINYEAR or y > _k00m07_MAXYEAR:
        y = 2000 + y % 400
    _k00m07_validate_month(month)
    limit = _k00m07_monthlen(y, month)
    if day < 1 or day > limit:
        raise ValueError('day is out of range for month')
    n = _k00m07_days_from_civil(y, month, day)
    return (n + 3) % 7
def k00m07_monthrange(year: int, month: int) -> tuple[int, int]:
    """返回 (该月 1 号的星期, 该月天数)。"""
    _k00m07_validate_month(month)
    day1 = k00m07_weekday(year, month, 1)
    return (day1, _k00m07_monthlen(year, month))
def _k00m07_monthdays(year: int, month: int, first: int) -> list[int]:
    """该月的日历网格（扁平，7 个一行，月外补 0）。"""
    day1, ndays = k00m07_monthrange(year, month)
    out: list[int] = []
    before = (day1 - first) % 7
    i = 0
    while i < before:
        out.append(0)
        i += 1
    d = 1
    while d <= ndays:
        out.append(d)
        d += 1
    after = (first - day1 - ndays) % 7
    i = 0
    while i < after:
        out.append(0)
        i += 1
    return out
def k00m07_monthcalendar(year: int, month: int) -> list[list[int]]:
    """该月的星期矩阵：每行 7 个日号，月外为 0。"""
    flat = _k00m07_monthdays(year, month, _k00m07_firstweekday)
    rows: list[list[int]] = []
    i = 0
    while i + 7 <= len(flat):
        row: list[int] = []
        j = 0
        while j < 7:
            row.append(flat[i + j])
            j += 1
        rows.append(row)
        i += 7
    return rows
def k00m07_timegm(tm: tuple[int, ...]) -> int:
    """把 UTC 时间元组（年, 月, 日, 时, 分, 秒）换算成 Unix 时间戳。"""
    year = tm[0]
    month = tm[1]
    day = tm[2]
    hour = tm[3]
    minute = tm[4]
    second = tm[5]
    days = _k00m07_days_from_civil(year, month, 1) + day - 1
    hours = days * 24 + hour
    minutes = hours * 60 + minute
    return minutes * 60 + second
def _k00m07_center(s: str, width: int) -> str:
    """CPython str.center 的补白规则（奇数补白多的一侧在左）。"""
    marg = width - len(s)
    if marg <= 0:
        return s
    left = marg // 2
    if marg & width & 1 != 0:
        left = left + 1
    return ' ' * left + s + ' ' * (marg - left)
def k00m07_formatweekday(day: int, width: int) -> str:
    """一天的名字按 width 居中（width>=9 用全名，否则缩写）。"""
    names = k00m07_day_abbr
    if width >= 9:
        names = k00m07_day_name
    return _k00m07_center(names[day][:width], width)
def k00m07_formatweekheader(width: int) -> str:
    """周标题行。"""
    return ' '.join((k00m07_formatweekday(i, width) for i in range(7)))
def k00m07_weekheader(width: int) -> str:
    """周标题行（模块级入口）。"""
    return k00m07_formatweekheader(width)
def k00m07_formatweekheader_from(first: int, width: int) -> str:
    """从 first 开始的周标题（firstweekday 非 0 时用）。"""
    out: list[str] = []
    i = 0
    while i < 7:
        d = (first + i) % 7
        out.append(k00m07_formatweekday(d, width))
        i += 1
    return ' '.join(out)
def k00m07_formatmonthname(year: int, month: int, width: int, withyear: bool) -> str:
    """月份标题。"""
    name = k00m07_month_name[month]
    if withyear:
        name = name + ' ' + str(year)
    return _k00m07_center(name, width)
def k00m07_formatday(day: int, width: int) -> str:
    if day == 0:
        return ' ' * width
    return _k00m07_center(str(day).rjust(2), width)
def k00m07_formatweek(week: list[int], width: int) -> str:
    out: list[str] = []
    for d in week:
        out.append(k00m07_formatday(d, width))
    return ' '.join(out)
def k00m07_formatstring(cols: list[str], colwidth: int, spacing: int) -> str:
    sep = ' ' * spacing
    parts: list[str] = []
    for c in cols:
        parts.append(_k00m07_center(c, colwidth))
    return sep.join(parts)
def k00m07_formatmonth(year: int, month: int, w: int=0, l: int=0) -> str:
    """该月的多行文本日历。"""
    width = w
    if width < 2:
        width = 2
    lines = l
    if lines < 1:
        lines = 1
    head = k00m07_formatmonthname(year, month, 7 * (width + 1) - 1, True).rstrip()
    parts: list[str] = [head + '\n' * lines]
    parts.append(k00m07_formatweekheader(width).rstrip() + '\n' * lines)
    rows = k00m07_monthcalendar(year, month)
    for row in rows:
        parts.append(k00m07_formatweek(row, width).rstrip() + '\n' * lines)
    return ''.join(parts)
def k00m07_month(year: int, month: int, w: int=0, l: int=0) -> str:
    """该月的多行文本日历（模块级入口）。"""
    return k00m07_formatmonth(year, month, w, l)
def k00m07_prmonth(year: int, month: int, w: int=0, l: int=0) -> None:
    """打印该月的文本日历。"""
    print(k00m07_formatmonth(year, month, w, l), end='')
def k00m07_formatyear(year: int, w: int=2, l: int=1, c: int=6, m: int=3) -> str:
    """整年的多行文本日历（m 个月一行，列间距 c）。"""
    width = w
    if width < 2:
        width = 2
    lines = l
    if lines < 1:
        lines = 1
    spacing = c
    if spacing < 2:
        spacing = 2
    cols = m
    if cols < 1:
        cols = 1
    colwidth = (width + 1) * 7 - 1
    parts: list[str] = []
    parts.append(_k00m07_center(str(year), colwidth * cols + spacing * (cols - 1)).rstrip())
    parts.append('\n' * lines)
    header = k00m07_formatweekheader(width)
    nrows = (12 + cols - 1) // cols
    ri = 0
    while ri < nrows:
        start = cols * ri + 1
        end = cols * (ri + 1) + 1
        if end > 13:
            end = 13
        parts.append('\n' * lines)
        names: list[str] = []
        k = start
        while k < end:
            names.append(k00m07_formatmonthname(year, k, colwidth, False))
            k += 1
        parts.append(k00m07_formatstring(names, colwidth, spacing).rstrip())
        parts.append('\n' * lines)
        headers: list[str] = []
        k = start
        while k < end:
            headers.append(header)
            k += 1
        parts.append(k00m07_formatstring(headers, colwidth, spacing).rstrip())
        parts.append('\n' * lines)
        cals: list[list[int]] = []
        k = start
        while k < end:
            cals.append(_k00m07_monthdays(year, k, _k00m07_firstweekday))
            k += 1
        height = 0
        for cal in cals:
            h = len(cal) // 7
            if h > height:
                height = h
        j = 0
        while j < height:
            weeks: list[str] = []
            for cal in cals:
                if j * 7 >= len(cal):
                    weeks.append('')
                else:
                    weeks.append(k00m07_formatweek(cal[j * 7:(j + 1) * 7], width))
            parts.append(k00m07_formatstring(weeks, colwidth, spacing).rstrip())
            parts.append('\n' * lines)
            j += 1
        ri += 1
    return ''.join(parts)
def k00m07_calendar(year: int, w: int=2, l: int=1, c: int=6, m: int=3) -> str:
    """整年的多行文本日历（模块级入口）。"""
    return k00m07_formatyear(year, w, l, c, m)
def k00m07_prcal(year: int, w: int=2, l: int=1, c: int=6, m: int=3) -> None:
    """打印整年的文本日历。"""
    print(k00m07_formatyear(year, w, l, c, m), end='')

def k00m08_encode(s: str, encoding: str='utf-8') -> bytes:
    """等价于 CPython codecs.encode(s, encoding)。"""
    return s.encode(encoding)
def k00m08_decode(b: bytes, encoding: str='utf-8') -> str:
    """等价于 CPython codecs.decode(b, encoding)。"""
    return b.decode(encoding)

_k00m09_UNSET: str = '__configparser_unset_9f3c__'
def _k00m09_is_unset(x: object) -> bool:
    """哨兵判定：默认参数字面量在不同编译单元里可能不是同一对象，先 is 再 ==。"""
    if x is _k00m09_UNSET:
        return True
    return x == _k00m09_UNSET
class k00m09_Error(Exception):
    pass
class k00m09_NoSectionError(k00m09_Error):
    pass
class k00m09_DuplicateSectionError(k00m09_Error):
    pass
class k00m09_DuplicateOptionError(k00m09_Error):
    pass
class k00m09_NoOptionError(k00m09_Error):
    pass
class k00m09_InterpolationError(k00m09_Error):
    pass
class k00m09_InterpolationMissingOptionError(k00m09_InterpolationError):
    pass
class k00m09_InterpolationSyntaxError(k00m09_InterpolationError):
    pass
class k00m09_InterpolationDepthError(k00m09_InterpolationError):
    pass
class k00m09_ParsingError(k00m09_Error):
    pass
class k00m09_MissingSectionHeaderError(k00m09_ParsingError):
    pass
class k00m09_InvalidWriteError(k00m09_Error):
    pass
def _k00m09_repr_str(s: str) -> str:
    """CPython str repr 口径（错误消息用）：含单引号不含双引号时用双引号。"""
    quote: str = "'"
    has_sq: bool = False
    has_dq: bool = False
    for c in s:
        if c == "'":
            has_sq = True
        elif c == '"':
            has_dq = True
    if has_sq and (not has_dq):
        quote = '"'
    out: str = quote
    for c in s:
        if c == '\\':
            out += '\\\\'
        elif c == '\n':
            out += '\\n'
        elif c == '\r':
            out += '\\r'
        elif c == '\t':
            out += '\\t'
        elif c == quote:
            out += '\\' + c
        else:
            out += c
    return out + quote
def _k00m09_line_tag(lineno: int) -> str:
    n: str = str(lineno)
    if len(n) < 2:
        n = ' ' + n
    return '[line ' + n + ']'
def _k00m09_indent_of(line: str) -> int:
    i: int = 0
    while i < len(line):
        c: str = line[i]
        if c != ' ' and c != '\t':
            break
        i += 1
    return i
class k00m09_Interpolation:
    """标记类：值原样透传（RawConfigParser 与 ConfigParser(interpolation=None)）。"""
class k00m09_BasicInterpolation(k00m09_Interpolation):
    """标记类：%(key)s 插值（实现内联在 RawConfigParser 的取值路径里）。"""
class k00m09_SectionProxy:
    """单个节的视图（parser['sec'] 返回）；DEFAULT 节返回默认项集合。"""
    parser: 'k00m09_RawConfigParser'
    name: str

    def __init__(self, parser: 'k00m09_RawConfigParser', name: str) -> None:
        self.parser = parser
        self.name = name

    def __repr__(self) -> str:
        return '<Section: ' + self.name + '>'

    def _options(self) -> list[str]:
        if self.name != self.parser.default_section:
            return self.parser.options(self.name)
        d: dict[str, str] = self.parser.defaults()
        keys: list[str] = list(d.keys())
        return keys

    def __getitem__(self, key: str) -> str:
        if not self.parser.has_option(self.name, key):
            raise KeyError(key)
        v: object = self.parser.get(self.name, key)
        s: str = v
        return s

    def __setitem__(self, key: str, value: str) -> None:
        self.parser.set(self.name, key, value)

    def __delitem__(self, key: str) -> None:
        if not (self.parser.has_option(self.name, key) and self.parser.remove_option(self.name, key)):
            raise KeyError(key)

    def __contains__(self, key: Any) -> bool:
        return self.parser.has_option(self.name, key)

    def __len__(self) -> int:
        return len(self._options())

    def __iter__(self) -> object:
        return iter(self._options())

    def get(self, option: str, fallback: object=None, *, raw: bool=False, vars: object=None) -> object:
        return self.parser.get(self.name, option, raw=raw, vars=vars, fallback=fallback)

    def getint(self, option: str, fallback: object=None, *, raw: bool=False, vars: object=None) -> object:
        return self.parser.getint(self.name, option, raw=raw, vars=vars, fallback=fallback)

    def getfloat(self, option: str, fallback: object=None, *, raw: bool=False, vars: object=None) -> object:
        return self.parser.getfloat(self.name, option, raw=raw, vars=vars, fallback=fallback)

    def getboolean(self, option: str, fallback: object=None, *, raw: bool=False, vars: object=None) -> bool:
        return self.parser.getboolean(self.name, option, raw=raw, vars=vars, fallback=fallback)

    def keys(self) -> list[str]:
        return self._options()

    def values(self) -> list[str]:
        out: list[str] = []
        for k in self._options():
            out.append(self[k])
        return out

    def items(self) -> list[tuple[str, str]]:
        out: list[tuple[str, str]] = []
        for k in self._options():
            out.append((k, self[k]))
        return out

    def copy(self) -> dict[str, str]:
        d: dict[str, str] = {}
        for k in self._options():
            d[k] = self[k]
        return d

    def update(self, other: dict[str, str]) -> None:
        o: dict[str, str] = other
        for k in o:
            self[k] = o[k]

    def setdefault(self, key: str, default: str='') -> str:
        if self.parser.has_option(self.name, key):
            return self[key]
        self[key] = default
        return default

    def pop(self, key: str, default: object='__configparser_unset_9f3c__') -> object:
        if not self.parser.has_option(self.name, key):
            if _k00m09_is_unset(default):
                raise KeyError(key)
            return default
        v: str = self[key]
        self.parser.remove_option(self.name, key)
        return v

    def clear(self) -> None:
        for k in list(self._options()):
            self.parser.remove_option(self.name, k)
class k00m09_RawConfigParser:
    """无插值（或显式 BasicInterpolation）的 INI 解析器。"""
    _sections: dict[str, dict[str, str]]
    _defaults: dict[str, str]
    _interp: bool
    _strict: bool
    default_section: str

    def __init__(self, defaults: object=None, *, interpolation: object='none', strict: bool=True) -> None:
        self._sections = {}
        self._defaults = {}
        self._interp = isinstance(interpolation, k00m09_BasicInterpolation)
        self._strict = strict
        self.default_section = 'DEFAULT'
        self._install_defaults(defaults)

    def _install_defaults(self, defaults: object) -> None:
        if defaults is None:
            return
        d: dict[str, str] = defaults
        for k in d:
            v: str = d[k]
            self._defaults[self.optionxform(k)] = v

    def optionxform(self, optionstr: str) -> str:
        return optionstr.lower()

    def defaults(self) -> dict[str, str]:
        return self._defaults

    def sections(self) -> list[str]:
        return list(self._sections.keys())

    def add_section(self, section: str) -> None:
        if section == self.default_section:
            raise ValueError('Invalid section name: ' + _k00m09_repr_str(section))
        if section in self._sections:
            raise k00m09_DuplicateSectionError('Section ' + _k00m09_repr_str(section) + ' already exists')
        self._sections[section] = {}

    def has_section(self, section: str) -> bool:
        return section in self._sections

    def options(self, section: str) -> list[str]:
        if section not in self._sections:
            raise k00m09_NoSectionError('No section: ' + _k00m09_repr_str(section))
        out: list[str] = list(self._sections[section].keys())
        for k in self._defaults:
            if k not in out:
                out.append(k)
        return out

    def has_option(self, section: str, option: str) -> bool:
        o: str = self.optionxform(option)
        if len(section) == 0 or section == self.default_section:
            return o in self._defaults
        if section not in self._sections:
            return False
        return o in self._sections[section] or o in self._defaults

    def read(self, filenames: object, encoding: object=None) -> list[str]:
        files: list[str] = []
        if isinstance(filenames, str):
            one: str = filenames
            files.append(one)
        else:
            files = filenames
        enc: str = 'utf-8'
        if not encoding is None:
            wanted: str = encoding
            if len(wanted) > 0:
                enc = wanted
        out: list[str] = []
        for fn in files:
            if not exists(fn):
                continue
            try:
                f = open(fn, 'r', encoding=enc)
                text: str = f.read()
                f.close()
            except OSError:
                continue
            self._read(text, fn)
            out.append(fn)
        return out

    def read_string(self, string: str, source: str='<string>') -> None:
        self._read(string, source)

    def read_file(self, f: file, source: object='__configparser_unset_9f3c__') -> None:
        src: str = ''
        if _k00m09_is_unset(source):
            try:
                src = f.name
            except AttributeError:
                src = '<???>'
        else:
            given: str = source
            src = given
        self._read(f.read(), src)

    def read_dict(self, dictionary: object, source: str='<dict>') -> None:
        d: dict[str, dict[str, str]] = dictionary
        seen_secs: list[str] = []
        seen_opts: list[str] = []
        for sname in d:
            keys: dict[str, str] = d[sname]
            repeated: bool = sname in seen_secs
            if len(sname) > 0 and sname != self.default_section:
                if repeated:
                    if self._strict:
                        raise k00m09_DuplicateSectionError('Section ' + _k00m09_repr_str(sname) + ' already exists')
                elif sname not in self._sections:
                    self.add_section(sname)
                seen_secs.append(sname)
            for key in keys:
                k: str = self.optionxform(key)
                v: str = keys[key]
                if v is None:
                    v = ''
                pair: str = sname + '\x00' + k
                if self._strict and pair in seen_opts:
                    raise k00m09_DuplicateOptionError('While reading from ' + _k00m09_repr_str(source) + ': option ' + _k00m09_repr_str(k) + ' in section ' + _k00m09_repr_str(sname) + ' already exists')
                seen_opts.append(pair)
                self.set(sname, k, str(v))

    def _read(self, text: str, source: str) -> None:
        if '\r' in text:
            text = text.replace('\r\n', '\n').replace('\r', '\n')
        secs: dict[str, dict[str, list[str]]] = {}
        defs: dict[str, list[str]] = {}
        cur: dict[str, list[str]] = {}
        seen_secs: list[str] = []
        seen_opts: list[str] = []
        have_section: bool = False
        has_opt: bool = False
        sectname: str = ''
        optname: str = ''
        indent_level: int = 0
        err_lines: list[int] = []
        err_texts: list[str] = []
        raw_lines: list[str] = text.split('\n')
        nraw: int = len(raw_lines)
        lineno: int = 0
        for raw in raw_lines:
            lineno += 1
            line: str = raw
            if lineno < nraw:
                line = raw + '\n'
            elif len(raw) == 0:
                continue
            trimmed: str = line.strip()
            clean: str = trimmed
            has_comments: bool = False
            if len(trimmed) > 0 and (trimmed[0] == '#' or trimmed[0] == ';'):
                clean = ''
                has_comments = True
            if len(clean) == 0:
                if not has_comments and have_section and has_opt and (optname in cur):
                    cur[optname].append('')
                continue
            cur_indent: int = _k00m09_indent_of(line)
            if have_section and has_opt and (cur_indent > indent_level):
                if optname in cur:
                    cur[optname].append(clean)
                continue
            indent_level = cur_indent
            if len(clean) >= 2 and clean[0] == '[':
                last: int = clean.rfind(']')
                if last >= 2:
                    sectname = clean[1:last]
                    has_opt = False
                    optname = ''
                    indent_level = cur_indent
                    have_section = True
                    if sectname == self.default_section:
                        cur = defs
                        continue
                    if sectname in seen_secs:
                        if self._strict:
                            raise k00m09_DuplicateSectionError('While reading from ' + _k00m09_repr_str(source) + ' ' + _k00m09_line_tag(lineno) + ': section ' + _k00m09_repr_str(sectname) + ' already exists')
                    else:
                        seen_secs.append(sectname)
                    if sectname in secs:
                        cur = secs[sectname]
                    else:
                        cur = {}
                        secs[sectname] = cur
                    continue
            if not have_section:
                raise k00m09_MissingSectionHeaderError('File contains no section headers.\nfile: ' + _k00m09_repr_str(source) + ', line: ' + str(lineno) + '\n' + _k00m09_repr_str(line))
            eq: int = clean.find('=')
            colon: int = clean.find(':')
            delim: int = -1
            if eq >= 0 and (colon < 0 or eq < colon):
                delim = eq
            elif colon >= 0:
                delim = colon
            if delim < 0:
                err_lines.append(lineno)
                err_texts.append(line)
                has_opt = False
                continue
            opt: str = clean[:delim].rstrip()
            val: str = clean[delim + 1:].strip()
            optname = self.optionxform(opt)
            has_opt = len(optname) > 0
            if not has_opt:
                err_lines.append(lineno)
                err_texts.append(line)
                continue
            pair: str = sectname + '\x00' + optname
            if self._strict and pair in seen_opts:
                raise k00m09_DuplicateOptionError('While reading from ' + _k00m09_repr_str(source) + ' ' + _k00m09_line_tag(lineno) + ': option ' + _k00m09_repr_str(optname) + ' in section ' + _k00m09_repr_str(sectname) + ' already exists')
            seen_opts.append(pair)
            cur[optname] = [val]
        for sname in secs:
            merged: dict[str, str] = {}
            if sname in self._sections:
                prev: dict[str, str] = self._sections[sname]
                for k in prev:
                    merged[k] = prev[k]
            src: dict[str, list[str]] = secs[sname]
            for k in src:
                merged[k] = '\n'.join(src[k]).rstrip()
            self._sections[sname] = merged
        for k in defs:
            self._defaults[k] = '\n'.join(defs[k]).rstrip()
        if len(err_lines) > 0:
            msg: str = 'Source contains parsing errors: ' + _k00m09_repr_str(source)
            i: int = 0
            while i < len(err_lines):
                msg += '\n\t' + _k00m09_line_tag(err_lines[i]) + ': ' + _k00m09_repr_str(err_texts[i])
                i += 1
            raise k00m09_ParsingError(msg)

    def _unify_values(self, section: str, vars: object) -> dict[str, str]:
        d: dict[str, str] = {}
        if section == self.default_section:
            pass
        elif section not in self._sections:
            raise k00m09_NoSectionError('No section: ' + _k00m09_repr_str(section))
        else:
            sec: dict[str, str] = self._sections[section]
            for k in sec:
                d[k] = sec[k]
        for k in self._defaults:
            if k not in d:
                d[k] = self._defaults[k]
        if not vars is None:
            vd: dict[str, str] = vars
            for k in vd:
                v: str = vd[k]
                if v is None:
                    d[self.optionxform(k)] = ''
                else:
                    d[self.optionxform(k)] = str(v)
        return d

    def get(self, section: str, option: str, *, raw: bool=False, vars: object=None, fallback: object='__configparser_unset_9f3c__') -> object:
        try:
            d: dict[str, str] = self._unify_values(section, vars)
        except k00m09_NoSectionError:
            if _k00m09_is_unset(fallback):
                raise
            return fallback
        opt: str = self.optionxform(option)
        if opt not in d:
            if _k00m09_is_unset(fallback):
                raise k00m09_NoOptionError('No option ' + _k00m09_repr_str(opt) + ' in section: ' + _k00m09_repr_str(section))
            return fallback
        value: str = d[opt]
        if raw:
            return value
        return self._interp_value(section, opt, value, d)

    def getint(self, section: str, option: str, *, raw: bool=False, vars: object=None, fallback: object='__configparser_unset_9f3c__') -> object:
        try:
            v: object = self.get(section, option, raw=raw, vars=vars)
        except (k00m09_NoSectionError, k00m09_NoOptionError):
            if _k00m09_is_unset(fallback):
                raise
            return fallback
        s: str = v
        return int(s)

    def getfloat(self, section: str, option: str, *, raw: bool=False, vars: object=None, fallback: object='__configparser_unset_9f3c__') -> object:
        try:
            v: object = self.get(section, option, raw=raw, vars=vars)
        except (k00m09_NoSectionError, k00m09_NoOptionError):
            if _k00m09_is_unset(fallback):
                raise
            return fallback
        s: str = v
        return float(s)

    def getboolean(self, section: str, option: str, *, raw: bool=False, vars: object=None, fallback: object='__configparser_unset_9f3c__') -> bool:
        try:
            v: object = self.get(section, option, raw=raw, vars=vars)
        except (k00m09_NoSectionError, k00m09_NoOptionError):
            if _k00m09_is_unset(fallback):
                raise
            return fallback
        s: str = v
        lv: str = s.lower()
        if lv == '1' or lv == 'yes' or lv == 'true' or (lv == 'on'):
            return True
        if lv == '0' or lv == 'no' or lv == 'false' or (lv == 'off'):
            return False
        raise ValueError('Not a boolean: ' + s)

    def items(self, section: str, *, raw: bool=False, vars: object=None) -> list[tuple[str, str]]:
        d: dict[str, str] = {}
        for k in self._defaults:
            d[k] = self._defaults[k]
        if section != self.default_section:
            if section not in self._sections:
                raise k00m09_NoSectionError('No section: ' + _k00m09_repr_str(section))
            sec: dict[str, str] = self._sections[section]
            for k in sec:
                d[k] = sec[k]
        orig: list[str] = list(d.keys())
        if not vars is None:
            vd: dict[str, str] = vars
            for k in vd:
                d[self.optionxform(k)] = str(vd[k])
        out: list[tuple[str, str]] = []
        for k in orig:
            v: str = d[k]
            if not raw:
                v = self._interp_value(section, k, v, d)
            out.append((k, v))
        return out

    def _interp_value(self, section: str, option: str, value: str, d: dict[str, str]) -> str:
        if not self._interp:
            return value
        accum: list[str] = []
        self._interp_some(section, option, accum, value, d, 1, value)
        return ''.join(accum)

    def _interp_some(self, section: str, option: str, accum: list[str], rest: str, d: dict[str, str], depth: int, rawval: str) -> None:
        if depth > 10:
            raise k00m09_InterpolationDepthError('Recursion limit exceeded in value substitution: option ' + _k00m09_repr_str(option) + ' in section ' + _k00m09_repr_str(section) + ' contains an interpolation key which cannot be substituted ' + 'in 10 steps. Raw value: ' + _k00m09_repr_str(rawval))
        while len(rest) > 0:
            p: int = rest.find('%')
            if p < 0:
                accum.append(rest)
                break
            if p > 0:
                accum.append(rest[:p])
            rest = rest[p:]
            c: str = rest[1:2]
            if c == '%':
                accum.append('%')
                rest = rest[2:]
                continue
            if c == '(':
                close: int = rest.find(')')
                ok: bool = False
                var: str = ''
                if close > 2 and close + 1 < len(rest) and (rest[close + 1] == 's'):
                    ok = True
                    var = rest[2:close]
                if not ok:
                    raise k00m09_InterpolationSyntaxError('bad interpolation variable reference ' + _k00m09_repr_str(rest))
                rest = rest[close + 2:]
                var = self.optionxform(var)
                if var not in d:
                    raise k00m09_InterpolationMissingOptionError('Bad value substitution: option ' + _k00m09_repr_str(option) + ' in section ' + _k00m09_repr_str(section) + ' contains an interpolation key ' + _k00m09_repr_str(var) + ' which is not a valid option name. Raw value: ' + _k00m09_repr_str(rawval))
                v: str = d[var]
                if '%' in v:
                    self._interp_some(section, option, accum, v, d, depth + 1, rawval)
                else:
                    accum.append(v)
                continue
            raise k00m09_InterpolationSyntaxError("'%' must be followed by '%' or '(', found: " + _k00m09_repr_str(rest))

    def set(self, section: str, option: str, value: str='') -> None:
        if len(value) > 0 and self._interp:
            self._check_interp_syntax(value)
        if len(section) == 0 or section == self.default_section:
            self._defaults[self.optionxform(option)] = value
            return
        if section not in self._sections:
            raise k00m09_NoSectionError('No section: ' + _k00m09_repr_str(section))
        sec: dict[str, str] = self._sections[section]
        sec[self.optionxform(option)] = value

    def _check_interp_syntax(self, value: str) -> None:
        tmp: str = value.replace('%%', '')
        out: str = ''
        i: int = 0
        while i < len(tmp):
            if tmp[i] == '%' and i + 1 < len(tmp) and (tmp[i + 1] == '('):
                close: int = tmp.find(')', i + 2)
                if close > i + 2 and close + 1 < len(tmp) and (tmp[close + 1] == 's'):
                    i = close + 2
                    continue
            out += tmp[i]
            i += 1
        if '%' in out:
            raise ValueError('invalid interpolation syntax in ' + _k00m09_repr_str(value) + ' at position ' + str(out.find('%')))

    def remove_option(self, section: str, option: str) -> bool:
        if len(section) == 0 or section == self.default_section:
            o: str = self.optionxform(option)
            existed: bool = o in self._defaults
            if existed:
                del self._defaults[o]
            return existed
        if section not in self._sections:
            raise k00m09_NoSectionError('No section: ' + _k00m09_repr_str(section))
        o = self.optionxform(option)
        sec: dict[str, str] = self._sections[section]
        existed = o in sec
        if existed:
            del sec[o]
        return existed

    def remove_section(self, section: str) -> bool:
        if section in self._sections:
            del self._sections[section]
            return True
        return False

    def _validate_key_contents(self, key: str) -> None:
        if len(key) >= 2 and key[0] == '[' and (key.rfind(']') >= 2):
            raise k00m09_InvalidWriteError('Cannot write key ' + key + '; begins with section pattern')
        if '=' in key:
            raise k00m09_InvalidWriteError('Cannot write key ' + key + '; contains delimiter =')
        if ':' in key:
            raise k00m09_InvalidWriteError('Cannot write key ' + key + '; contains delimiter :')

    def _write_section(self, fp: file, name: str, sec: dict[str, str], delim: str) -> None:
        fp.write('[' + name + ']\n')
        for k in sec:
            self._validate_key_contents(k)
            v: str = sec[k]
            if v is None:
                v = ''
            fp.write(k + delim + v.replace('\n', '\n\t') + '\n')
        fp.write('\n')

    def write(self, fp: file, space_around_delimiters: bool=True) -> None:
        delim: str = ' = '
        if not space_around_delimiters:
            delim = '='
        if len(self._defaults) > 0:
            self._write_section(fp, self.default_section, self._defaults, delim)
        for sname in self._sections:
            self._write_section(fp, sname, self._sections[sname], delim)

    def __getitem__(self, key: str) -> k00m09_SectionProxy:
        if key != self.default_section and key not in self._sections:
            raise KeyError(key)
        return k00m09_SectionProxy(self, key)

    def __setitem__(self, key: str, value: object) -> None:
        vals: dict[str, str] = value
        if key == self.default_section:
            old: dict[str, str] = self._defaults
            for k in list(old.keys()):
                del old[k]
        elif key in self._sections:
            sec: dict[str, str] = self._sections[key]
            for k in list(sec.keys()):
                del sec[k]
        one: dict[str, dict[str, str]] = {}
        one[key] = vals
        self.read_dict(one)

    def __delitem__(self, key: str) -> None:
        if key == self.default_section:
            raise ValueError('Cannot remove the default section.')
        if key not in self._sections:
            raise KeyError(key)
        del self._sections[key]

    def __contains__(self, key: Any) -> bool:
        return key == self.default_section or key in self._sections

    def __len__(self) -> int:
        return len(self._sections) + 1

    def __iter__(self) -> object:
        keys: list[str] = [self.default_section]
        for k in self._sections:
            keys.append(k)
        return iter(keys)
class k00m09_ConfigParser(k00m09_RawConfigParser):
    """带 BasicInterpolation 的配置解析器（CPython 的默认类）。"""

    def __init__(self, defaults: object=None, *, interpolation: object='basic', strict: bool=True) -> None:
        super().__init__(None, strict=strict)
        if isinstance(interpolation, k00m09_Interpolation) and (not isinstance(interpolation, k00m09_BasicInterpolation)):
            self._interp = False
        else:
            self._interp = not interpolation is None
        self._install_defaults(defaults)

class k00m10_nullcontext:
    """空的 with 上下文，__enter__ 原样返回 enter_result。"""
    enter_result: unknown

    def __init__(self, enter_result: unknown=None) -> None:
        self.enter_result = enter_result

    def __enter__(self) -> unknown:
        return self.enter_result

    def __exit__(self, et: Any, ev: Any, tb: Any) -> bool:
        return False
class _k00m10_GeneratorContextManager:
    """@contextmanager 包装出来的上下文对象。"""
    gen: Generator[unknown]

    def __init__(self, gen: Generator[unknown]) -> None:
        self.gen = gen

    def __enter__(self) -> unknown:
        g: Generator[unknown] = self.gen
        return next(g)

    def __exit__(self, et: Any, ev: Any, tb: Any) -> bool:
        g: Generator[unknown] = self.gen
        if et is None:
            extra = False
            for _ in g:
                extra = True
                break
            if not extra:
                return False
            g.close()
            raise RuntimeError("generator didn't stop")
        g.close()
        return False
def _k00m10_make_cm(func: unknown, args: unknown) -> _k00m10_GeneratorContextManager:
    f = func
    n = len(args)
    if n == 0:
        g = f()
    elif n == 1:
        g = f(args[0])
    elif n == 2:
        g = f(args[0], args[1])
    elif n == 3:
        g = f(args[0], args[1], args[2])
    elif n == 4:
        g = f(args[0], args[1], args[2], args[3])
    else:
        raise TypeError('contextmanager supports at most 4 positional arguments')
    return _k00m10_GeneratorContextManager(g)
def k00m10_contextmanager(func: unknown):
    """把「yield 一次的生成器函数」装饰成 with 上下文工厂。"""

    def helper(*args: Any) -> _k00m10_GeneratorContextManager:
        return _k00m10_make_cm(func, args)
    return helper
k00m10_ContextManager = _k00m10_GeneratorContextManager
class k00m10_suppress:
    """with 块里抑制指定异常（CPython contextlib.suppress 口径）。

    异常类以运行期类对象值存进 unknown 元组；__exit__ 收到的 et 是
    with 协议给的类型名串，__pa_exc_is_a 按 exc_is_a 父子链匹配。
    不匹配的异常原样外抛；正常路径（et is None）不抑制。
    """
    _exceptions: unknown

    def __init__(self, *exceptions: Any) -> None:
        self._exceptions = exceptions

    def __enter__(self) -> None:
        return None

    def __exit__(self, et: Any, ev: Any, tb: Any) -> bool:
        if et is None:
            return False
        for E in self._exceptions:
            if __pa_exc_is_a(et, E):
                return True
        return False
class k00m10_closing:
    """with 块结束时保证 thing.close()（CPython contextlib.closing 口径）。

    thing 过 unknown：file 对象由运行期直调 pa_file_close；类实例按
    方法名→槽登记表沿 MRO 找 close 实现。不抑制异常（__exit__ 恒 False）。
    """
    thing: unknown

    def __init__(self, thing: Any) -> None:
        self.thing = thing

    def __enter__(self) -> unknown:
        return self.thing

    def __exit__(self, et: Any, ev: Any, tb: Any) -> bool:
        __pa_close(self.thing)
        return False

def k00m11_copy_list(xs: list) -> list:
    """list 的浅拷贝。"""
    return xs[:]
def k00m11_copy_dict(d: dict) -> dict:
    """dict 的浅拷贝。"""
    return d.copy()
def k00m11_copy_set(s: set) -> set:
    """set 的浅拷贝。"""
    return set(s)
def k00m11_deepcopy_list(xs: list) -> list:
    """list 的深拷贝（逐层复制嵌套的 list / dict / set）。"""
    out: list = []
    i: int = 0
    while i < len(xs):
        out.append(k00m11_deepcopy_any(xs[i]))
        i += 1
    return out
def k00m11_deepcopy_dict(d: dict) -> dict:
    """dict 的深拷贝。"""
    out: dict = {}
    for k in d:
        out[k] = k00m11_deepcopy_any(d[k])
    return out
def k00m11_deepcopy_any(x: Any) -> Any:
    """按运行期类型递归复制。unknown 实参按原值返回（无法判定类型）。"""
    if isinstance(x, list):
        return k00m11_deepcopy_list(x)
    if isinstance(x, dict):
        return k00m11_deepcopy_dict(x)
    return x
def k00m11_copy(x: Any) -> Any:
    """浅拷贝入口：按运行期类型分派（list / dict / set）。

    与 CPython copy.copy 对齐：容器返回新对象（共享元素引用），
    标量/未知类型原值返回。
    """
    if isinstance(x, list):
        return k00m11_copy_list(x)
    if isinstance(x, dict):
        return k00m11_copy_dict(x)
    if isinstance(x, set):
        return k00m11_copy_set(x)
    return x
def k00m11_deepcopy(x: Any) -> Any:
    """深拷贝入口：按运行期类型递归复制（list/dict/set）。"""
    return k00m11_deepcopy_any(x)

k00m12_QUOTE_MINIMAL = 0
k00m12_QUOTE_ALL = 1
k00m12_QUOTE_NONNUMERIC = 2
k00m12_QUOTE_NONE = 3
class k00m12_Error(ValueError):
    pass
def _k00m12_parse(text: str, delimiter: str, quotechar: str) -> list[list[str]]:
    rows: list[list[str]] = []
    row: list[str] = []
    buf: list[str] = []
    i: int = 0
    n: int = len(text)
    field_started: bool = False
    quoted: bool = False
    while i < n:
        c: str = text[i]
        if quoted:
            if c == quotechar:
                if i + 1 < n and text[i + 1] == quotechar:
                    buf.append(quotechar)
                    i += 2
                    continue
                quoted = False
                i += 1
                continue
            buf.append(c)
            i += 1
            continue
        if c == quotechar and (not field_started):
            quoted = True
            field_started = True
            i += 1
            continue
        if c == delimiter:
            row.append(''.join(buf))
            buf = []
            field_started = False
            i += 1
            continue
        if c == '\n' or c == '\r':
            if field_started or len(buf) > 0 or len(row) > 0:
                row.append(''.join(buf))
            rows.append(row)
            row = []
            buf = []
            field_started = False
            i += 1
            if c == '\r' and i < n and (text[i] == '\n'):
                i += 1
            continue
        buf.append(c)
        field_started = True
        i += 1
    if quoted:
        raise k00m12_Error('unexpected end of data')
    if field_started or len(buf) > 0 or len(row) > 0:
        row.append(''.join(buf))
        rows.append(row)
    return rows
def k00m12_reader(f: file, delimiter: str=',', quotechar: str='"') -> list[list[str]]:
    """把文件内容解析成行列表（eager；只接受 file 对象）。"""
    if len(delimiter) != 1:
        raise k00m12_Error('delimiter must be a 1-character string')
    if len(quotechar) != 1:
        raise k00m12_Error('quotechar must be a 1-character string')
    text: str = f.read()
    return _k00m12_parse(text, delimiter, quotechar)
class k00m12_writer:

    def __init__(self, f: file, delimiter: str=',', quotechar: str='"', quoting: int=0, lineterminator: str='\r\n') -> None:
        if len(delimiter) != 1:
            raise k00m12_Error('delimiter must be a 1-character string')
        if len(quotechar) != 1:
            raise k00m12_Error('quotechar must be a 1-character string')
        self.f = f
        self.delimiter = delimiter
        self.quotechar = quotechar
        self.quoting = quoting
        self.lineterminator = lineterminator

    def writerow(self, row: list[object]) -> None:
        parts: list[str] = []
        quoting: int = self.quoting
        delim: str = self.delimiter
        qc: str = self.quotechar
        need_all: bool = quoting == k00m12_QUOTE_ALL or quoting == k00m12_QUOTE_NONNUMERIC
        qc2: str = qc + qc
        n: int = len(row)
        i: int = 0
        while i < n:
            field: str = str(row[i])
            need: bool = need_all
            if not need:
                if delim in field or qc in field:
                    need = True
                elif '\r' in field or '\n' in field:
                    need = True
            if need:
                if quoting == k00m12_QUOTE_NONE:
                    raise k00m12_Error('need to escape delimiter or quotechar, but quoting is QUOTE_NONE')
                body: str = field.replace(qc, qc2)
                parts.append(qc + body + qc)
            else:
                parts.append(field)
            i += 1
        self.f.write(delim.join(parts) + self.lineterminator)

    def writerows(self, rows: list[list[object]]) -> None:
        i: int = 0
        while i < len(rows):
            self.writerow(rows[i])
            i += 1
class k00m12_DictWriter:
    """按 fieldnames 把 dict 写成行；缺字段写空串。"""
    fieldnames: list[str]
    _w: k00m12_writer

    def __init__(self, f: file, fieldnames: list[str], delimiter: str=',', quotechar: str='"', quoting: int=0, lineterminator: str='\r\n') -> None:
        self.fieldnames = fieldnames
        self._w = k00m12_writer(f, delimiter, quotechar, quoting, lineterminator)

    def writeheader(self) -> None:
        self._w.writerow(self.fieldnames)

    def writerow(self, row: dict[str, str]) -> None:
        vals: list[str] = []
        for k in self.fieldnames:
            if k in row:
                vals.append(row[k])
            else:
                vals.append('')
        self._w.writerow(vals)

    def writerows(self, rows: list[dict[str, str]]) -> None:
        for row in rows:
            self.writerow(row)
def k00m12_DictReader(f: unknown, delimiter: str=',', quotechar: str='"') -> list[dict[str, str]]:
    """把首行当表头，返回 list[dict[str, str]]（eager）。

    保持原有「传 file 对象」调用方式；同时接受纯 str 文本（本次新增），
    用 isinstance 在运行期分派。两种形式输出逐字一致。
    """
    if isinstance(f, str):
        table = _k00m12_parse(f, delimiter, quotechar)
    else:
        table = k00m12_reader(f, delimiter, quotechar)
    rows: list[dict[str, str]] = []
    if len(table) == 0:
        return rows
    header = table[0]
    i = 1
    nrow: int = len(table)
    nh: int = len(header)
    while i < nrow:
        src = table[i]
        d: dict[str, str] = {}
        j = 0
        while j < nh:
            key = header[j]
            if j < len(src):
                d[key] = src[j]
            else:
                d[key] = ''
            j += 1
        rows.append(d)
        i += 1
    return rows
class k00m12_DictWriterText:
    """内存版 DictWriter：只收 fieldnames，用 getvalue() 取拼接文本。

    与现有 DictWriter(f, fieldnames) 并存，不破坏旧 API。writeheader /
    writerow / writerows 语义与 DictWriter 一致；getvalue() 返回已写入
    的全部文本（行终止符默认为 CPython csv 的 "\r
"）。
    内部用 list[str] 累积（list 默认值在 pa 编译不过，故在 __init__ 里建）。
    """
    fieldnames: list[str]
    delimiter: str
    quotechar: str
    quoting: int
    lineterminator: str
    _rows: list[str]

    def __init__(self, fieldnames: list[str], delimiter: str=',', quotechar: str='"', quoting: int=0, lineterminator: str='\r\n') -> None:
        self.fieldnames = fieldnames
        self.delimiter = delimiter
        self.quotechar = quotechar
        self.quoting = quoting
        self.lineterminator = lineterminator
        self._rows = []

    def _format(self, vals: list[str]) -> str:
        parts: list[str] = []
        quoting: int = self.quoting
        delim: str = self.delimiter
        qc: str = self.quotechar
        need_all: bool = quoting == k00m12_QUOTE_ALL or quoting == k00m12_QUOTE_NONNUMERIC
        qc2: str = qc + qc
        n: int = len(vals)
        i: int = 0
        while i < n:
            field: str = vals[i]
            need: bool = need_all
            if not need:
                if delim in field or qc in field:
                    need = True
                elif '\r' in field or '\n' in field:
                    need = True
            if need:
                if quoting == k00m12_QUOTE_NONE:
                    raise k00m12_Error('need to escape delimiter or quotechar, but quoting is QUOTE_NONE')
                body: str = field.replace(qc, qc2)
                parts.append(qc + body + qc)
            else:
                parts.append(field)
            i += 1
        return delim.join(parts) + self.lineterminator

    def writeheader(self) -> None:
        self._rows.append(self._format(self.fieldnames))

    def writerow(self, row: dict[str, str]) -> None:
        vals: list[str] = []
        for k in self.fieldnames:
            if k in row:
                vals.append(row[k])
            else:
                vals.append('')
        self._rows.append(self._format(vals))

    def writerows(self, rows: list[dict[str, str]]) -> None:
        for row in rows:
            self.writerow(row)

    def getvalue(self) -> str:
        return ''.join(self._rows)

def k00m13_dataclass(cls: unknown=None, **kwargs: object) -> unknown:
    """恒等装饰器：真实展开在编译期完成。

    0.484：签名要接受 CPython 的那套关键字参数（frozen/order/kw_only/...），
    否则 check 一加载模块接口就会先报 "unexpected keyword argument 'frozen'"，
    把 lang-gaps 展开路径里更准确的 "decorator option 'frozen' is not supported"
    盖掉（tests/fail/352..354）。选项的合法性由 typecheck/dataclass.cpp 判。
    """
    return cls
def k00m13_field(*args, **kwargs) -> unknown:
    """field() 描述符：合法形态在编译期展开（default/default_factory）。

    门控开时类体初值由 typecheck/dataclass.cpp 改写，运行期不会走到这里；
    本函数只是门控关或非法形态的兜底（非法形态在展开期已明确报错）。
    """
    raise NotImplementedError('dataclasses.field() is only supported inside a dataclass lang-gaps v2 expansion')
def k00m13_asdict(obj: unknown) -> dict[str, unknown]:
    """asdict(instance)：@dataclass 实例的字段字典（R20）。

    与 @dataclass 一样是**编译期展开**：降级层按实参静态类型的字段表生成
    dict 构造（复用 vars() 的同一条路径），运行期不走到这里。因此实参必须
    有静态已知的 @dataclass 类型；字段值直接搬运（v1 不做 CPython 的深拷贝 /
    嵌套 dataclass 递归），字段值类型为标量或容器时与 CPython 输出一致。
    """
    raise NotImplementedError('dataclasses.asdict() is a compile-time expansion; the argument must have a statically known @dataclass type')

k00m14_ROUND_HALF_EVEN: str = 'ROUND_HALF_EVEN'
k00m14_ROUND_HALF_UP: str = 'ROUND_HALF_UP'
k00m14_ROUND_DOWN: str = 'ROUND_DOWN'
k00m14_ROUND_UP: str = 'ROUND_UP'
class k00m14_Context:
    """十进制上下文：只保留 prec 与 rounding 两个字段。"""
    prec: int
    rounding: str

    def __init__(self, prec: int=28, rounding: str='ROUND_HALF_EVEN') -> None:
        self.prec = prec
        self.rounding = rounding

    def copy(self) -> k00m14_Context:
        """复制一份上下文（CPython 的 Context.copy 口径）。"""
        return k00m14_Context(self.prec, self.rounding)

    def create_decimal(self, value: unknown) -> k00m14_Decimal:
        """按**本**上下文构造 Decimal：构造后按 prec 舍入（CPython 口径）。"""
        d: k00m14_Decimal = k00m14_Decimal(value)
        d._apply_context(self)
        return d
_k00m14_context: k00m14_Context = k00m14_Context()
def k00m14_getcontext() -> k00m14_Context:
    """返回当前上下文（默认 prec=28, ROUND_HALF_EVEN）。"""
    return _k00m14_context
def k00m14_setcontext(ctx: k00m14_Context) -> None:
    """替换当前上下文（CPython 同口径：之后所有运算用新的 prec/rounding）。"""
    global _context
    _k00m14_context = ctx
class _k00m14_LocalContext:
    """localcontext() 的上下文管理器：进入时换上下文，退出时还原。

    异常路径也要还原（__exit__ 无条件执行），否则一次异常会把模块级上下文
    永久改掉。返回值 False 表示异常继续向上抛。
    """
    _saved: k00m14_Context
    _current: k00m14_Context

    def __init__(self, current: k00m14_Context) -> None:
        self._saved = k00m14_Context()
        self._current = current

    def __enter__(self) -> k00m14_Context:
        global _context
        self._saved = _k00m14_context
        _context = self._current
        return _k00m14_context

    def __exit__(self, exc_type: unknown, exc: unknown, tb: unknown) -> bool:
        global _context
        _context = self._saved
        return False
def k00m14_localcontext(ctx: unknown=0) -> _k00m14_LocalContext:
    """临时上下文：`with localcontext() as c:` 用当前上下文的副本，
    或在里面改 `c.prec`；`with localcontext(Context(5)):` 用给定上下文。
    """
    if isinstance(ctx, k00m14_Context):
        return _k00m14_LocalContext(ctx)
    return _k00m14_LocalContext(_k00m14_context.copy())
def _k00m14_pow10(k: int) -> big:
    """10 ** k，k 非负。"""
    p: big = 1
    i: int = 0
    while i < k:
        p = p * 10
        i = i + 1
    return p
def _k00m14_ndigits(c: big) -> int:
    """非负 big 的十进制位数（0 记为 1 位）。"""
    if c == 0:
        return 1
    return len(str(c))
def _k00m14_digits_list(c: big) -> list[int]:
    """非负 big 的十进制数字列表；0 → [0]。"""
    out: list[int] = []
    v: big = c
    if v == 0:
        out.append(0)
        return out
    while v > 0:
        out.append(cast_i64(v % 10))
        v = v // 10
    out.reverse()
    return out
def _k00m14_round_mag(q: big, drop: int, mode: str, sticky: bool) -> big:
    """把非负整数 q 丢弃低 drop 位，按 mode 对「被丢弃部分」舍入。

    sticky 表示被丢弃部分之后还有非零尾巴（长除的余数非零），
    用于把「正好一半」判成「大于一半」。
    """
    if mode != k00m14_ROUND_HALF_EVEN and mode != k00m14_ROUND_HALF_UP and (mode != k00m14_ROUND_DOWN) and (mode != k00m14_ROUND_UP):
        raise ValueError('invalid rounding mode: ' + mode)
    if drop <= 0:
        return q
    p: big = _k00m14_pow10(drop)
    half: big = p // 2
    lo: big = q % p
    hi: big = q // p
    inc: bool = False
    if mode == k00m14_ROUND_HALF_UP:
        if lo >= half:
            inc = True
    elif mode == k00m14_ROUND_HALF_EVEN:
        if lo > half:
            inc = True
        elif lo == half:
            if sticky:
                inc = True
            elif hi % 2 == 1:
                inc = True
    elif mode == k00m14_ROUND_UP:
        if lo != 0 or sticky:
            inc = True
    if inc:
        hi = hi + 1
    return hi
def _k00m14_round_parts(sign: int, coeff: big, exp: int, prec: int, mode: str) -> tuple[int, big, int]:
    """按有效数字位数 prec 对 (sign, coeff, exp) 舍入。"""
    n: int = _k00m14_ndigits(coeff)
    if n <= prec:
        return (sign, coeff, exp)
    drop: int = n - prec
    q: big = _k00m14_round_mag(coeff, drop, mode, False)
    exp = exp + drop
    if _k00m14_ndigits(q) > prec:
        q = q // 10
        exp = exp + 1
    return (sign, q, exp)
def _k00m14_addsub_parts(sa: int, ca: big, ea: int, sb: int, cb: big, eb: int, subtract: bool, prec: int, mode: str) -> tuple[int, big, int]:
    """加/减的精确整数内核 + 上下文舍入。"""
    sb_eff: int = sb
    if subtract:
        sb_eff = 1 - sb
    e: int = ea
    if eb < e:
        e = eb
    xa: big = ca * _k00m14_pow10(ea - e)
    xb: big = cb * _k00m14_pow10(eb - e)
    na: big = xa
    if sa == 1:
        na = 0 - xa
    nb: big = xb
    if sb_eff == 1:
        nb = 0 - xb
    n: big = na + nb
    sign: int = 0
    if n < 0:
        sign = 1
        n = 0 - n
    elif n == 0:
        sign = sa & sb_eff
    return _k00m14_round_parts(sign, n, e, prec, mode)
def _k00m14_div_parts(sa: int, ca: big, ea: int, sb: int, cb: big, eb: int, prec: int, mode: str) -> tuple[int, big, int]:
    """真除的精确整数内核：长除 + 正确舍入到 prec 位有效数字。"""
    if cb == 0:
        raise ZeroDivisionError('decimal division by zero')
    sign: int = sa ^ sb
    ideal: int = ea - eb
    if ca == 0:
        zero: big = 0
        return (sign, zero, ideal)
    da: int = _k00m14_ndigits(ca)
    db: int = _k00m14_ndigits(cb)
    k: int = prec + 1 + db - da
    if k < 0:
        k = 0
    q: big = 0
    r: big = 1
    while True:
        num: big = ca * _k00m14_pow10(k)
        q = num // cb
        r = num % cb
        if r == 0:
            break
        if _k00m14_ndigits(q) >= prec + 1:
            break
        k = k + 1
    exp: int = ideal - k
    if r == 0:
        while exp < ideal and q % 10 == 0:
            q = q // 10
            exp = exp + 1
        if _k00m14_ndigits(q) <= prec:
            return (sign, q, exp)
    nq: int = _k00m14_ndigits(q)
    drop: int = nq - prec
    if drop < 0:
        drop = 0
    q2: big = _k00m14_round_mag(q, drop, mode, r != 0)
    exp2: int = exp + drop
    if _k00m14_ndigits(q2) > prec:
        q2 = q2 // 10
        exp2 = exp2 + 1
    return (sign, q2, exp2)
def _k00m14_from_parts(sign: int, coeff: big, exp: int) -> k00m14_Decimal:
    """内部构造：直接写入 sign/coefficient/exponent。"""
    d: k00m14_Decimal = k00m14_Decimal('0')
    d._sign = sign
    d._coeff = coeff
    d._exp = exp
    return d
def _k00m14_exp_text(e: int) -> str:
    if e < 0:
        return '-' + str(0 - e)
    return '+' + str(e)
def _k00m14_cmp_parts(sa: int, ca: big, ea: int, sb: int, cb: big, eb: int) -> int:
    """数值比较（忽略零的符号位），返回 -1/0/1。"""
    za: int = 0
    if ca == 0:
        za = 1
    zb: int = 0
    if cb == 0:
        zb = 1
    if za == 1 and zb == 1:
        return 0
    if za == 1:
        if sb == 1:
            return 1
        return -1
    if zb == 1:
        if sa == 1:
            return -1
        return 1
    if sa != sb:
        if sa == 1:
            return -1
        return 1
    xa: big = ca
    xb: big = cb
    if ea > eb:
        xa = xa * _k00m14_pow10(ea - eb)
    elif eb > ea:
        xb = xb * _k00m14_pow10(eb - ea)
    m: int = 0
    if xa < xb:
        m = -1
    elif xa > xb:
        m = 1
    if sa == 1:
        m = 0 - m
    return m
def _k00m14_is_digit(ch: str) -> bool:
    return ch >= '0' and ch <= '9'
def _k00m14_is_align(ch: str) -> bool:
    return ch == '<' or ch == '>' or ch == '=' or (ch == '^')
def _k00m14_zeros(k: int) -> str:
    out: str = ''
    i: int = 0
    while i < k:
        out = out + '0'
        i = i + 1
    return out
def _k00m14_fmt_rescale(sign: int, coeff: big, exp: int, target: int, mode: str) -> tuple[int, big, int]:
    """把指数重标定到 target（CPython Decimal._rescale 口径，不检查 prec）。"""
    s: int = sign
    c: big = coeff
    e: int = target
    if c == 0:
        return (s, c, e)
    if exp >= target:
        c = c * _k00m14_pow10(exp - target)
        return (s, c, e)
    keep: int = _k00m14_ndigits(c) + exp - target
    if keep < 0:
        z: big = 0
        if mode == k00m14_ROUND_UP:
            z = 1
        c = z
        return (s, c, e)
    c = _k00m14_round_mag(c, _k00m14_ndigits(c) - keep, mode, False)
    return (s, c, e)
def _k00m14_fmt_round(sign: int, coeff: big, exp: int, places: int, mode: str) -> tuple[int, big, int]:
    """按有效数字位数 places 舍入（CPython Decimal._round 口径）。"""
    s: int = sign
    c: big = coeff
    e: int = exp
    if c == 0:
        return (s, c, e)
    adj: int = e + _k00m14_ndigits(c) - 1
    s, c, e = _k00m14_fmt_rescale(s, c, e, adj + 1 - places, mode)
    if c != 0:
        nadj: int = e + _k00m14_ndigits(c) - 1
        if nadj != adj:
            s, c, e = _k00m14_fmt_rescale(s, c, e, nadj + 1 - places, mode)
    return (s, c, e)
def _k00m14_fmt_sign(neg: int, sign: str) -> str:
    if neg == 1:
        return '-'
    if sign == '+' or sign == ' ':
        return sign
    return ''
def _k00m14_fmt_group(digits: str, sep: str, min_width: int) -> str:
    """每 3 位插入 sep；min_width > 0 时左侧补零（_insert_thousands_sep 口径）。"""
    out: str = ''
    d: str = digits
    mw: int = min_width
    while True:
        ln: int = len(d)
        w: int = mw
        if ln > w:
            w = ln
        if w < 1:
            w = 1
        if w > 3:
            w = 3
        part: str = _k00m14_zeros(w - ln)
        if ln > w:
            part = part + d[ln - w:ln]
            d = d[0:ln - w]
        else:
            part = part + d
            d = ''
        if out == '':
            out = part
        else:
            out = part + sep + out
        mw = mw - w
        if d == '' and mw <= 0:
            break
        mw = mw - len(sep)
    return out
def _k00m14_fmt_align(sign: str, body: str, fill: str, align: str, width: int) -> str:
    """补到 width 宽（_format_align 口径）。"""
    pad: int = width - len(sign) - len(body)
    if pad <= 0:
        return sign + body
    padding: str = fill * pad
    if align == '<':
        return sign + body + padding
    if align == '=':
        return sign + padding + body
    if align == '^':
        half: int = pad // 2
        return padding[0:half] + sign + body + padding[half:pad]
    return padding + sign + body
def _k00m14_fmt_body(neg: int, intpart: str, fracpart: str, exp: int, ftype: str, sign: str, alt: bool, zeropad: bool, width: int, sep: str, fsep: str, fill: str, align: str) -> str:
    """拼装小数部分、指数、% 号，再分组与填充（_format_number 口径）。"""
    sgn: str = _k00m14_fmt_sign(neg, sign)
    fp: str = fracpart
    if fp != '' and fsep != '':
        grouped: str = ''
        pos: int = 0
        while pos < len(fp):
            chunk: str = fp[pos:pos + 3]
            if grouped == '':
                grouped = chunk
            else:
                grouped = grouped + fsep + chunk
            pos = pos + 3
        fp = grouped
    if fp != '' or alt:
        fp = '.' + fp
    if exp != 0 or ftype == 'e' or ftype == 'E':
        ech: str = 'e'
        if ftype == 'E' or ftype == 'G':
            ech = 'E'
        if exp < 0:
            fp = fp + ech + '-' + str(0 - exp)
        else:
            fp = fp + ech + '+' + str(exp)
    if ftype == '%':
        fp = fp + '%'
    mw: int = 0
    if zeropad:
        mw = width - len(fp) - len(sgn)
    return _k00m14_fmt_align(sgn, _k00m14_fmt_group(intpart, sep, mw) + fp, fill, align, width)
class k00m14_Decimal:
    """定点十进制数（见模块 docstring 的表示与边界）。"""
    _sign: int
    _coeff: big
    _exp: int

    def __init__(self, value: unknown='0', context: unknown=0) -> None:
        self._sign = 0
        self._coeff = 0
        self._exp = 0
        if isinstance(value, k00m14_Decimal):
            self._copy_from(value)
        else:
            self._parse(str(value))

    def _apply_context(self, ctx: k00m14_Context) -> None:
        """按给定上下文舍入到 prec 位有效数字。"""
        self._sign, self._coeff, self._exp = _k00m14_round_parts(self._sign, self._coeff, self._exp, ctx.prec, ctx.rounding)

    def _copy_from(self, o: k00m14_Decimal) -> None:
        """复制构造：三元组原样拷贝（不经过字符串，指数与尾随零都保住）。"""
        self._sign = o._sign
        self._coeff = o._coeff
        self._exp = o._exp

    def _parse(self, s: str) -> None:
        n: int = len(s)
        if n == 0:
            raise ValueError('Decimal(): empty string')
        i: int = 0
        sign: int = 0
        c: str = s[0]
        if c == '-' or c == '+':
            if c == '-':
                sign = 1
            i = 1
        int_start: int = i
        while i < n and s[i] >= '0' and (s[i] <= '9'):
            i = i + 1
        int_end: int = i
        frac_start: int = i
        frac_end: int = i
        if i < n and s[i] == '.':
            i = i + 1
            frac_start = i
            while i < n and s[i] >= '0' and (s[i] <= '9'):
                i = i + 1
            frac_end = i
        if int_end == int_start and frac_end == frac_start:
            if int_start < n:
                c0: str = s[int_start]
                if c0 == 'n' or c0 == 'N' or c0 == 'i' or (c0 == 'I'):
                    raise ValueError('Decimal(): NaN and Infinity are not supported')
            raise ValueError('Decimal(): invalid literal')
        exp_val: int = 0
        if i < n and (s[i] == 'e' or s[i] == 'E'):
            i = i + 1
            esign: int = 1
            if i < n and (s[i] == '+' or s[i] == '-'):
                if s[i] == '-':
                    esign = -1
                i = i + 1
            estart: int = i
            while i < n and s[i] >= '0' and (s[i] <= '9'):
                i = i + 1
            if i == estart:
                raise ValueError('Decimal(): invalid exponent')
            exp_val = int(s[estart:i]) * esign
        if i != n:
            raise ValueError('Decimal(): invalid literal')
        coeff: big = 0
        j: int = int_start
        while j < int_end:
            coeff = coeff * 10 + (ord(s[j]) - 48)
            j = j + 1
        j = frac_start
        while j < frac_end:
            coeff = coeff * 10 + (ord(s[j]) - 48)
            j = j + 1
        frac_len: int = frac_end - frac_start
        self._sign = sign
        self._coeff = coeff
        self._exp = exp_val - frac_len

    def __add__(self, o: k00m14_Decimal) -> k00m14_Decimal:
        sign, coeff, exp = _k00m14_addsub_parts(self._sign, self._coeff, self._exp, o._sign, o._coeff, o._exp, False, _k00m14_context.prec, _k00m14_context.rounding)
        return _k00m14_from_parts(sign, coeff, exp)

    def __sub__(self, o: k00m14_Decimal) -> k00m14_Decimal:
        sign, coeff, exp = _k00m14_addsub_parts(self._sign, self._coeff, self._exp, o._sign, o._coeff, o._exp, True, _k00m14_context.prec, _k00m14_context.rounding)
        return _k00m14_from_parts(sign, coeff, exp)

    def __mul__(self, o: k00m14_Decimal) -> k00m14_Decimal:
        sign: int = self._sign ^ o._sign
        coeff: big = self._coeff * o._coeff
        exp: int = self._exp + o._exp
        sign, coeff, exp = _k00m14_round_parts(sign, coeff, exp, _k00m14_context.prec, _k00m14_context.rounding)
        return _k00m14_from_parts(sign, coeff, exp)

    def __truediv__(self, o: k00m14_Decimal) -> k00m14_Decimal:
        sign, coeff, exp = _k00m14_div_parts(self._sign, self._coeff, self._exp, o._sign, o._coeff, o._exp, _k00m14_context.prec, _k00m14_context.rounding)
        return _k00m14_from_parts(sign, coeff, exp)

    def __neg__(self) -> k00m14_Decimal:
        if self._coeff == 0:
            return _k00m14_from_parts(0, 0, self._exp)
        return _k00m14_from_parts(1 - self._sign, self._coeff, self._exp)

    def __abs__(self) -> k00m14_Decimal:
        if self._coeff == 0:
            return _k00m14_from_parts(0, 0, self._exp)
        return _k00m14_from_parts(0, self._coeff, self._exp)

    def __bool__(self) -> bool:
        return self._coeff != 0

    def __eq__(self, o: k00m14_Decimal) -> bool:
        return _k00m14_cmp_parts(self._sign, self._coeff, self._exp, o._sign, o._coeff, o._exp) == 0

    def __ne__(self, o: k00m14_Decimal) -> bool:
        return _k00m14_cmp_parts(self._sign, self._coeff, self._exp, o._sign, o._coeff, o._exp) != 0

    def __lt__(self, o: k00m14_Decimal) -> bool:
        return _k00m14_cmp_parts(self._sign, self._coeff, self._exp, o._sign, o._coeff, o._exp) < 0

    def __le__(self, o: k00m14_Decimal) -> bool:
        return _k00m14_cmp_parts(self._sign, self._coeff, self._exp, o._sign, o._coeff, o._exp) <= 0

    def __gt__(self, o: k00m14_Decimal) -> bool:
        return _k00m14_cmp_parts(self._sign, self._coeff, self._exp, o._sign, o._coeff, o._exp) > 0

    def __ge__(self, o: k00m14_Decimal) -> bool:
        return _k00m14_cmp_parts(self._sign, self._coeff, self._exp, o._sign, o._coeff, o._exp) >= 0

    def compare(self, o: k00m14_Decimal) -> int:
        return _k00m14_cmp_parts(self._sign, self._coeff, self._exp, o._sign, o._coeff, o._exp)

    def __hash__(self) -> int:
        c: big = self._coeff
        e: int = self._exp
        sg: int = self._sign
        while c != 0 and c % 10 == 0:
            c = c // 10
            e = e + 1
        if c == 0:
            sg = 0
            e = 0
        return cast_i64(c * 31 + e + sg * 1000003)

    def __str__(self) -> str:
        ds: str = str(self._coeff)
        exp: int = self._exp
        nd: int = len(ds)
        adj: int = exp + nd - 1
        out: str = ''
        if exp <= 0 and adj >= -6:
            if exp == 0:
                out = ds
            else:
                point: int = nd + exp
                if point > 0:
                    out = ds[0:point] + '.' + ds[point:nd]
                else:
                    zeros: str = ''
                    k: int = 0 - point
                    while k > 0:
                        zeros = zeros + '0'
                        k = k - 1
                    out = '0.' + zeros + ds
        elif nd == 1:
            out = ds + 'E' + _k00m14_exp_text(adj)
        else:
            out = ds[0:1] + '.' + ds[1:nd] + 'E' + _k00m14_exp_text(adj)
        if self._sign == 1:
            out = '-' + out
        return out

    def __repr__(self) -> str:
        return "Decimal('" + str(self) + "')"

    def __format__(self, spec: str) -> str:
        """按 CPython 3.14 Decimal.__format__ 的说明符排版（见模块头）。"""
        fill: str = ' '
        align: str = '>'
        sign: str = '-'
        ftype: str = ''
        sep: str = ''
        fsep: str = ''
        width: int = 0
        precision: int = -1
        zeropad: bool = False
        alt: bool = False
        no_neg_0: bool = False
        has_fill: bool = False
        has_align: bool = False
        n: int = len(spec)
        i: int = 0
        if n >= 2 and _k00m14_is_align(spec[1]):
            fill = spec[0]
            align = spec[1]
            has_fill = True
            has_align = True
            i = 2
        elif n >= 1 and _k00m14_is_align(spec[0]):
            align = spec[0]
            has_align = True
            i = 1
        if i < n:
            ch: str = spec[i]
            if ch == '+' or ch == ' ' or ch == '-':
                sign = ch
                i = i + 1
        if i < n and spec[i] == 'z':
            no_neg_0 = True
            i = i + 1
        if i < n and spec[i] == '#':
            alt = True
            i = i + 1
        if i < n and spec[i] == '0':
            zeropad = True
            i = i + 1
        if zeropad and (has_fill or has_align):
            raise ValueError('invalid format string')
        ws: int = i
        while i < n and _k00m14_is_digit(spec[i]):
            i = i + 1
        if i > ws:
            width = int(spec[ws:i])
        if i < n and (spec[i] == ',' or spec[i] == '_'):
            sep = spec[i]
            i = i + 1
        if i + 1 < n and spec[i] == '.':
            if _k00m14_is_digit(spec[i + 1]) or spec[i + 1] == ',' or spec[i + 1] == '_':
                i = i + 1
                ps: int = i
                while i < n and _k00m14_is_digit(spec[i]):
                    i = i + 1
                if i > ps:
                    precision = int(spec[ps:i])
                if i < n and (spec[i] == ',' or spec[i] == '_'):
                    fsep = spec[i]
                    i = i + 1
        if i < n:
            ch = spec[i]
            if ch == 'e' or ch == 'E' or ch == 'f' or (ch == 'F') or (ch == 'g') or (ch == 'G') or (ch == 'n') or (ch == '%'):
                ftype = ch
                i = i + 1
        if i != n:
            raise ValueError('invalid format string')
        if precision == 0 and (ftype == '' or ftype == 'g' or ftype == 'G' or (ftype == 'n')):
            precision = 1
        if ftype == '':
            ftype = 'G'
        if ftype == 'n':
            raise ValueError("decimal format type 'n' needs locale; not supported")
        mode: str = _k00m14_context.rounding
        s: int = self._sign
        c: big = self._coeff
        e: int = self._exp
        if ftype == '%':
            e = e + 2
        if precision >= 0:
            if ftype == 'e' or ftype == 'E':
                s, c, e = _k00m14_fmt_round(s, c, e, precision + 1, mode)
            elif ftype == 'f' or ftype == 'F' or ftype == '%':
                s, c, e = _k00m14_fmt_rescale(s, c, e, 0 - precision, mode)
            elif _k00m14_ndigits(c) > precision:
                s, c, e = _k00m14_fmt_round(s, c, e, precision, mode)
        if c == 0 and e > 0 and (ftype == 'f' or ftype == 'F' or ftype == '%'):
            s, c, e = _k00m14_fmt_rescale(s, c, e, 0, mode)
        asg: int = s
        if c == 0 and no_neg_0 and (s == 1):
            asg = 0
        nd: int = _k00m14_ndigits(c)
        left: int = e + nd
        dot: int = 1
        if ftype == 'e' or ftype == 'E':
            if c == 0 and precision >= 0:
                dot = 1 - precision
        elif ftype == 'f' or ftype == 'F' or ftype == '%':
            dot = left
        elif e <= 0 and left > -6:
            dot = left
        ds: str = str(c)
        intpart: str = ''
        fracpart: str = ''
        if dot < 0:
            intpart = '0'
            fracpart = _k00m14_zeros(0 - dot) + ds
        elif dot > nd:
            intpart = ds + _k00m14_zeros(dot - nd)
        else:
            intpart = ds[0:dot]
            if intpart == '':
                intpart = '0'
            fracpart = ds[dot:nd]
        return _k00m14_fmt_body(asg, intpart, fracpart, left - dot, ftype, sign, alt, zeropad, width, sep, fsep, fill, align)

    def is_zero(self) -> bool:
        return self._coeff == 0

    def is_signed(self) -> bool:
        return self._sign == 1

    def copy_abs(self) -> k00m14_Decimal:
        if self._coeff == 0:
            return _k00m14_from_parts(0, 0, self._exp)
        return _k00m14_from_parts(0, self._coeff, self._exp)

    def copy_negate(self) -> k00m14_Decimal:
        return _k00m14_from_parts(1 - self._sign, self._coeff, self._exp)

    def adjusted(self) -> int:
        if self._coeff == 0:
            return self._exp
        return self._exp + _k00m14_ndigits(self._coeff) - 1

    def as_tuple(self) -> tuple[int, tuple[int, ...], int]:
        lst: list[int] = _k00m14_digits_list(self._coeff)
        ds: tuple[int, ...] = tuple(lst)
        return (self._sign, ds, self._exp)

    def to_integral_value(self, rounding: str='') -> k00m14_Decimal:
        """四舍五入到整数（CPython Decimal.to_integral_value 口径）。"""
        return self.quantize(_k00m14_from_parts(0, 1, 0), rounding)

    def quantize(self, exp: k00m14_Decimal, rounding: str='') -> k00m14_Decimal:
        mode: str = rounding
        if mode == '':
            mode = _k00m14_context.rounding
        target: int = exp._exp
        sign: int = self._sign
        coeff: big = self._coeff
        cur: int = self._exp
        if cur >= target:
            coeff = coeff * _k00m14_pow10(cur - target)
        else:
            coeff = _k00m14_round_mag(coeff, target - cur, mode, False)
        if coeff == 0:
            sign = self._sign
        if _k00m14_ndigits(coeff) > _k00m14_context.prec:
            raise ValueError('quantize result has too many digits')
        return _k00m14_from_parts(sign, coeff, target)

def _k00m15_to_list(x: unknown) -> list[unknown]:
    return list(x)
def _k00m15_eq(x: unknown, y: unknown) -> bool:
    return x == y
def _k00m15_call1(f: unknown, x: unknown) -> unknown:
    return f(x)
def _k00m15_indices(d: dict[unknown, list[int]], k: unknown) -> list[int]:
    if k in d:
        return d[k]
    return []
class k00m15_Match:
    """一段匹配：a[i:a.size] == b[j:j+size]。"""
    a: int
    b: int
    size: int

    def __init__(self, a: int, b: int, size: int) -> None:
        self.a = a
        self.b = b
        self.size = size

    def __len__(self) -> int:
        return 3

    def __getitem__(self, i: int) -> int:
        if i == 0:
            return self.a
        if i == 1:
            return self.b
        if i == 2:
            return self.size
        raise IndexError('tuple index out of range')

    def __repr__(self) -> str:
        return 'Match(a=' + str(self.a) + ', b=' + str(self.b) + ', size=' + str(self.size) + ')'
class k00m15_SequenceMatcher:
    """两个序列的最长匹配块/编辑操作。"""
    isjunk: unknown
    a: list[unknown]
    b: list[unknown]
    autojunk: bool
    b2j: dict[unknown, list[int]]
    bjunk: list[unknown]
    bpopular: list[unknown]
    matching_blocks: list[k00m15_Match]
    opcodes: list[tuple[str, int, int, int, int]]

    def __init__(self, isjunk: unknown=None, a: unknown='', b: unknown='', autojunk: bool=True) -> None:
        self.isjunk = isjunk
        self.a = []
        self.b = []
        self.autojunk = autojunk
        self.b2j = {}
        self.bjunk = []
        self.bpopular = []
        self.matching_blocks = []
        self.opcodes = []
        self.set_seqs(a, b)

    def _is_junk(self, elt: unknown) -> bool:
        if self.isjunk is None:
            return False
        f = self.isjunk
        r = _k00m15_call1(f, elt)
        if r is None:
            return False
        if isinstance(r, bool):
            return r
        return r != 0

    def set_seqs(self, a: unknown, b: unknown) -> None:
        self.set_seq1(a)
        self.set_seq2(b)

    def set_seq1(self, a: unknown) -> None:
        self.a = _k00m15_to_list(a)
        self.matching_blocks = []
        self.opcodes = []

    def set_seq2(self, b: unknown) -> None:
        self.b = _k00m15_to_list(b)
        self.matching_blocks = []
        self.opcodes = []
        self._chain_b()

    def _chain_b(self) -> None:
        b = self.b
        n = len(b)
        self.b2j = {}
        self.bjunk = []
        self.bpopular = []
        i = 0
        while i < n:
            elt = b[i]
            if self._is_junk(elt):
                if elt not in self.bjunk:
                    self.bjunk.append(elt)
                i += 1
                continue
            if elt in self.b2j:
                self.b2j[elt].append(i)
            else:
                self.b2j[elt] = [i]
            i += 1
        if not self.autojunk or n < 200:
            return
        ntest = n // 100 + 1
        kept: dict[unknown, list[int]] = {}
        for elt in self.b2j:
            lst = self.b2j[elt]
            if len(lst) > ntest:
                self.bpopular.append(elt)
            else:
                kept[elt] = lst
        self.b2j = kept

    def find_longest_match(self, alo: int, ahi: int, blo: int, bhi: int) -> k00m15_Match:
        a = self.a
        b = self.b
        besti = alo
        bestj = blo
        bestsize = 0
        j2len: dict[int, int] = {}
        i = alo
        while i < ahi:
            newj2len: dict[int, int] = {}
            for j in _k00m15_indices(self.b2j, a[i]):
                if j < blo:
                    continue
                if j >= bhi:
                    break
                if j - 1 in j2len:
                    k = j2len[j - 1] + 1
                else:
                    k = 1
                newj2len[j] = k
                if k > bestsize:
                    besti = i - k + 1
                    bestj = j - k + 1
                    bestsize = k
            j2len = newj2len
            i += 1
        while besti > alo and bestj > blo:
            if self._is_junk(b[bestj - 1]):
                break
            if not _k00m15_eq(a[besti - 1], b[bestj - 1]):
                break
            besti = besti - 1
            bestj = bestj - 1
            bestsize = bestsize + 1
        while besti + bestsize < ahi and bestj + bestsize < bhi:
            if self._is_junk(b[bestj + bestsize]):
                break
            if not _k00m15_eq(a[besti + bestsize], b[bestj + bestsize]):
                break
            bestsize = bestsize + 1
        while besti > alo and bestj > blo:
            if not self._is_junk(b[bestj - 1]):
                break
            if not _k00m15_eq(a[besti - 1], b[bestj - 1]):
                break
            besti = besti - 1
            bestj = bestj - 1
            bestsize = bestsize + 1
        while besti + bestsize < ahi and bestj + bestsize < bhi:
            if not self._is_junk(b[bestj + bestsize]):
                break
            if not _k00m15_eq(a[besti + bestsize], b[bestj + bestsize]):
                break
            bestsize = bestsize + 1
        return k00m15_Match(besti, bestj, bestsize)

    def get_matching_blocks(self) -> list[k00m15_Match]:
        if len(self.matching_blocks) > 0:
            return self.matching_blocks
        queue: list[tuple[int, int, int, int]] = []
        queue.append((0, len(self.a), 0, len(self.b)))
        found: list[k00m15_Match] = []
        while len(queue) > 0:
            q = queue.pop()
            alo = q[0]
            ahi = q[1]
            blo = q[2]
            bhi = q[3]
            m = self.find_longest_match(alo, ahi, blo, bhi)
            if m.size == 0:
                continue
            found.append(m)
            if alo < m.a and blo < m.b:
                queue.append((alo, m.a, blo, m.b))
            if m.a + m.size < ahi and m.b + m.size < bhi:
                queue.append((m.a + m.size, ahi, m.b + m.size, bhi))
        found = _k00m15_sort_matches(found)
        found.append(k00m15_Match(len(self.a), len(self.b), 0))
        self.matching_blocks = found
        return self.matching_blocks

    def get_opcodes(self) -> list[tuple[str, int, int, int, int]]:
        if len(self.opcodes) > 0:
            return self.opcodes
        out: list[tuple[str, int, int, int, int]] = []
        i = 0
        j = 0
        for m in self.get_matching_blocks():
            tag = ''
            if i < m.a and j < m.b:
                tag = 'replace'
            elif i < m.a:
                tag = 'delete'
            elif j < m.b:
                tag = 'insert'
            if tag != '':
                out.append((tag, i, m.a, j, m.b))
            if m.size > 0:
                out.append(('equal', m.a, m.a + m.size, m.b, m.b + m.size))
            i = m.a + m.size
            j = m.b + m.size
        self.opcodes = out
        return self.opcodes

    def get_grouped_opcodes(self, n: int=3) -> list[list[tuple[str, int, int, int, int]]]:
        codes = self.get_opcodes()
        if len(codes) == 0:
            codes = [('equal', 0, 1, 0, 1)]
        first = codes[0]
        if first[0] == 'equal':
            i1 = first[1]
            i2 = first[2]
            j1 = first[3]
            j2 = first[4]
            start_i = i2 - n
            if i1 > start_i:
                start_i = i1
            start_j = j2 - n
            if j1 > start_j:
                start_j = j1
            codes[0] = ('equal', start_i, i2, start_j, j2)
        last = codes[len(codes) - 1]
        if last[0] == 'equal':
            i1 = last[1]
            i2 = last[2]
            j1 = last[3]
            j2 = last[4]
            end_i = i1 + n
            if i2 < end_i:
                end_i = i2
            end_j = j1 + n
            if j2 < end_j:
                end_j = j2
            codes[len(codes) - 1] = ('equal', i1, end_i, j1, end_j)
        nn = n + n
        groups: list[list[tuple[str, int, int, int, int]]] = []
        group: list[tuple[str, int, int, int, int]] = []
        for code in codes:
            tag = code[0]
            i1 = code[1]
            i2 = code[2]
            j1 = code[3]
            j2 = code[4]
            if tag == 'equal' and i2 - i1 > nn:
                stop_i = i1 + n
                if i2 < stop_i:
                    stop_i = i2
                stop_j = j1 + n
                if j2 < stop_j:
                    stop_j = j2
                group.append((tag, i1, stop_i, j1, stop_j))
                groups.append(group)
                group = []
                i1 = i2 - n
                if i1 < 0:
                    i1 = 0
                if code[1] > i1:
                    i1 = code[1]
                j1 = j2 - n
                if j1 < 0:
                    j1 = 0
                if code[3] > j1:
                    j1 = code[3]
            group.append((tag, i1, i2, j1, j2))
        if len(group) > 0:
            is_only_equal = len(group) == 1 and group[0][0] == 'equal'
            if not is_only_equal:
                groups.append(group)
        return groups

    def ratio(self) -> float:
        matches = 0
        for m in self.get_matching_blocks():
            matches = matches + m.size
        total = len(self.a) + len(self.b)
        if total == 0:
            return 1.0
        return 2.0 * matches / total

    def quick_ratio(self) -> float:
        total = len(self.a) + len(self.b)
        if total == 0:
            return 1.0
        avail: dict[unknown, int] = {}
        for elt in self.b2j:
            avail[elt] = len(self.b2j[elt])
        matches = 0
        for elt in self.a:
            if elt in avail:
                n = avail[elt]
                if n > 0:
                    matches = matches + 1
                    avail[elt] = n - 1
        return 2.0 * matches / total

    def real_quick_ratio(self) -> float:
        la = len(self.a)
        lb = len(self.b)
        if la + lb == 0:
            return 1.0
        if la < lb:
            return 2.0 * la / (la + lb)
        return 2.0 * lb / (la + lb)
def _k00m15_sort_matches(xs: list[k00m15_Match]) -> list[k00m15_Match]:
    out: list[k00m15_Match] = []
    for m in xs:
        pos = len(out)
        i = 0
        while i < len(out):
            o = out[i]
            if o.a > m.a or (o.a == m.a and o.b > m.b):
                pos = i
                break
            i += 1
        out.insert(pos, m)
    return out
def _k00m15_ratio_pair(a: unknown, b: unknown) -> float:
    sm = k00m15_SequenceMatcher(None, a, b)
    return sm.ratio()
def k00m15_get_close_matches(word: str, possibilities: list[str], n: int=3, cutoff: float=0.6) -> list[str]:
    """在 possibilities 里挑与 word 最像的 n 个（比值 >= cutoff）。"""
    if n <= 0:
        return []
    best_r: list[float] = []
    best_i: list[int] = []
    i = 0
    while i < len(possibilities):
        r = _k00m15_ratio_pair(word, possibilities[i])
        if r >= cutoff:
            pos = -1
            k = 0
            while k < len(best_r):
                if r > best_r[k]:
                    pos = k
                    break
                if r == best_r[k] and i > best_i[k]:
                    pos = k
                    break
                k += 1
            if pos < 0 and len(best_r) < n:
                pos = len(best_r)
            if pos >= 0:
                best_r.insert(pos, r)
                best_i.insert(pos, i)
                if len(best_r) > n:
                    best_r.pop()
                    best_i.pop()
        i += 1
    out: list[str] = []
    for idx in best_i:
        out.append(possibilities[idx])
    return out
def _k00m15_format_range_unified(start: int, stop: int) -> str:
    begin = start + 1
    length = stop - start
    if length == 1:
        return str(begin)
    return str(begin) + ',' + str(length)
def k00m15_unified_diff(a: list[str], b: list[str], fromfile: str='', tofile: str='', fromfiledate: str='', tofiledate: str='', n: int=3, lineterm: str='\n') -> list[str]:
    """两个行序列的 unified diff（返回行列表）。"""
    out: list[str] = []
    sm = k00m15_SequenceMatcher(None, a, b)
    groups = sm.get_grouped_opcodes(n)
    if len(groups) == 0:
        return out
    out.append('--- ' + fromfile + _k00m15_date_suffix(fromfiledate) + lineterm)
    out.append('+++ ' + tofile + _k00m15_date_suffix(tofiledate) + lineterm)
    for group in groups:
        first = group[0]
        last = group[len(group) - 1]
        r1 = _k00m15_format_range_unified(first[1], last[2])
        r2 = _k00m15_format_range_unified(first[3], last[4])
        out.append('@@ -' + r1 + ' +' + r2 + ' @@' + lineterm)
        for code in group:
            tag = code[0]
            i1 = code[1]
            i2 = code[2]
            j1 = code[3]
            j2 = code[4]
            if tag == 'equal':
                i = i1
                while i < i2:
                    out.append(' ' + a[i])
                    i += 1
            if tag == 'replace' or tag == 'delete':
                i = i1
                while i < i2:
                    out.append('-' + a[i])
                    i += 1
            if tag == 'replace' or tag == 'insert':
                j = j1
                while j < j2:
                    out.append('+' + b[j])
                    j += 1
    return out
def _k00m15_date_suffix(date: str) -> str:
    if date == '':
        return ''
    return '\t' + date
def k00m15_ndiff(a: list[str], b: list[str], lineterm: str='\n') -> list[str]:
    """逐行 ndiff（最小子集：不做 '? ' 行内字符级提示）。

    返回行列表（CPython 返回生成器）。每行前缀 '  '（相同）/ '- '（删除）/
    '+ '（插入）。lineterm 只作用于 '? ' 提示行，本子集不生成提示行，
    因此 lineterm 参数只保留接口兼容。
    """
    out: list[str] = []
    sm = k00m15_SequenceMatcher(None, a, b)
    for code in sm.get_opcodes():
        tag = code[0]
        i1 = code[1]
        i2 = code[2]
        j1 = code[3]
        j2 = code[4]
        if tag == 'equal':
            i = i1
            while i < i2:
                out.append('  ' + a[i])
                i += 1
        else:
            i = i1
            while i < i2:
                out.append('- ' + a[i])
                i += 1
            j = j1
            while j < j2:
                out.append('+ ' + b[j])
                j += 1
    return out

class k00m16_Enum:
    pass
class k00m16_IntEnum(int):
    pass
class k00m16_Flag:
    pass
class k00m16_IntFlag(int, k00m16_Flag):
    pass
class k00m16_StrEnum(str):
    pass
class k00m16_EnumMeta:
    pass
class k00m16_EnumType:
    pass
def k00m16_unique(cls: Any) -> Any:
    """重复值校验占位：类体成员在编译期已校验，直接返回类。"""
    return cls
def k00m16_verify(cls: Any) -> Any:
    """构造后校验占位：直接返回类。"""
    return cls
def k00m16_global_enum(cls: Any) -> Any:
    return cls
def k00m16_global_enum_repr(cls: Any) -> Any:
    return cls
def k00m16_global_str(cls: Any) -> Any:
    return cls
def k00m16_global_flag_repr(cls: Any) -> Any:
    return cls
def k00m16_global_flag_str(cls: Any) -> Any:
    return cls

k00m17_EPERM = 1
k00m17_ENOENT = 2
k00m17_ESRCH = 3
k00m17_EINTR = 4
k00m17_EIO = 5
k00m17_ENOMEM = 12
k00m17_EACCES = 13
k00m17_EFAULT = 14
k00m17_ENOTDIR = 20
k00m17_EISDIR = 21
k00m17_EINVAL = 22
k00m17_EMFILE = 24
k00m17_ENOSPC = 28
k00m17_EDOM = 33
k00m17_ERANGE = 34
k00m17_EAGAIN = 11
k00m17_ENOEXEC = 8
k00m17_EEXIST = 17
k00m17_EPIPE = 32
k00m17_ETIMEDOUT = 110
k00m17_EWOULDBLOCK = k00m17_EAGAIN
k00m17_errorcode = {1: 'EPERM', 2: 'ENOENT', 3: 'ESRCH', 4: 'EINTR', 5: 'EIO', 8: 'ENOEXEC', 11: 'EAGAIN', 12: 'ENOMEM', 13: 'EACCES', 17: 'EEXIST', 20: 'ENOTDIR', 21: 'EISDIR', 22: 'EINVAL', 24: 'EMFILE', 28: 'ENOSPC', 32: 'EPIPE', 33: 'EDOM', 34: 'ERANGE', 110: 'ETIMEDOUT'}

_k00m18_SPECIAL: list[int] = [0, 0, 0, 0, 0, 0, 0, 0, 0, 1, 1, 1, 1, 1, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 1, 0, 0, 1, 1, 0, 1, 0, 1, 1, 1, 1, 0, 1, 1, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 1, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 1, 1, 1, 1, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 1, 1, 1, 1, 0]
def _k00m18_escape_char(c: str) -> str:
    """等价于 re.escape(c)（单字符），只对 ASCII 走查表快路径。"""
    o: int = ord(c)
    if o < 128:
        if _k00m18_SPECIAL[o] != 0:
            return '\\' + c
        return c
    return re.escape(c)
def k00m18_translate(pat: str) -> str:
    """把 shell 通配符模式翻译成等价的正则表达式。

    缓冲用 list[str] + join；此前是逐片段 `res = res + ...`，n 个字符的
    模式会产生 O(n) 个中间字符串（二次曲线）。
    """
    parts: list[str] = []
    i: int = 0
    n: int = len(pat)
    while i < n:
        c: str = pat[i]
        i += 1
        if c == '*':
            parts.append('.*')
        elif c == '?':
            parts.append('.')
        elif c == '[':
            j: int = i
            if j < n and pat[j] == '!':
                j += 1
            if j < n and pat[j] == ']':
                j += 1
            while j < n and pat[j] != ']':
                j += 1
            if j >= n:
                parts.append('\\[')
            else:
                stuff: str = pat[i:j]
                i = j + 1
                if stuff[:1] == '!':
                    stuff = '^' + stuff[1:]
                elif stuff[:1] == '^':
                    stuff = '\\' + stuff
                parts.append('[' + stuff + ']')
        else:
            parts.append(_k00m18_escape_char(c))
    return '(?s:' + ''.join(parts) + ')\\Z'
def _k00m18_compile(pat: str):
    """编译模式，起点前置 ^。

    pa 的 re 引擎缺口（docs/stdlib-round2.md 7.1）：Pattern.match 与 search 同义
    （不锚定起点），\\Z / \\z / \\A 都不被当作锚点，只有 ^ 与 $ 有效。所以 ^ 加在
    compile 这一侧（translate() 的输出保持原样，不做隐式加锚），终点由 _fullmatch
    用 m.end() 显式补齐。等价于 CPython 的 p.match(name) + \\Z。
    """
    return re.compile('^' + k00m18_translate(pat))
def _k00m18_fullmatch(p, name: str) -> bool:
    """整串匹配：起点已由 ^ 锚住，这里只需补终点（失败路径在首字符就返回）。"""
    m = p.search(name)
    if m is None:
        return False
    return m.end() == len(name)
def k00m18_fnmatch(name: str, pat: str) -> bool:
    """测试单个文件名是否匹配模式。"""
    return _k00m18_fullmatch(_k00m18_compile(pat), name)
def k00m18_fnmatchcase(name: str, pat: str) -> bool:
    """区分大小写的匹配（本实现没有做大小写归一，所以与 fnmatch 相同）。"""
    return k00m18_fnmatch(name, pat)
def k00m18_filter(names: list, pat: str) -> list:
    """返回 names 里匹配 pat 的那些。"""
    out: list = []
    p = _k00m18_compile(pat)
    i: int = 0
    n: int = len(names)
    while i < n:
        if _k00m18_fullmatch(p, names[i]):
            out.append(names[i])
        i += 1
    return out

def _k00m19_gcd_big(a: big, b: big) -> big:
    """big 上的 Euclid 最大公约数（结果非负；gcd(0,0)=0）。"""
    x: big = a
    y: big = b
    if x < 0:
        x = -x
    if y < 0:
        y = -y
    while y != 0:
        t: big = x % y
        x = y
        y = t
    return x
class k00m19_Fraction:
    numerator: big
    denominator: big

    def __init__(self, numerator: big=0, denominator: big=1) -> None:
        if denominator == 0:
            raise ZeroDivisionError('Fraction(1, 0)')
        if denominator < 0:
            numerator = -numerator
            denominator = -denominator
        g: big = _k00m19_gcd_big(numerator, denominator)
        if g > 1:
            numerator = numerator // g
            denominator = denominator // g
        self.numerator = numerator
        self.denominator = denominator

    def __neg__(self) -> k00m19_Fraction:
        """一元负号：分子取反（分母恒正）。0.952 起可用。"""
        return k00m19_Fraction(-self.numerator, self.denominator)

    def __pos__(self) -> k00m19_Fraction:
        return k00m19_Fraction(self.numerator, self.denominator)

    def __abs__(self) -> k00m19_Fraction:
        """绝对值：分子取绝对值。"""
        return k00m19_Fraction(abs(self.numerator), self.denominator)

    def __float__(self) -> float:
        """转 float（分子/分母各自转 float 后相除）。"""
        return float(self.numerator) / float(self.denominator)

    def __add__(self, o: k00m19_Fraction) -> k00m19_Fraction:
        return k00m19_Fraction(self.numerator * o.denominator + o.numerator * self.denominator, self.denominator * o.denominator)

    def __sub__(self, o: k00m19_Fraction) -> k00m19_Fraction:
        return k00m19_Fraction(self.numerator * o.denominator - o.numerator * self.denominator, self.denominator * o.denominator)

    def __mul__(self, o: k00m19_Fraction) -> k00m19_Fraction:
        return k00m19_Fraction(self.numerator * o.numerator, self.denominator * o.denominator)

    def __truediv__(self, o: k00m19_Fraction) -> k00m19_Fraction:
        return k00m19_Fraction(self.numerator * o.denominator, self.denominator * o.numerator)

    def __eq__(self, o: k00m19_Fraction) -> bool:
        return self.numerator == o.numerator and self.denominator == o.denominator

    def __lt__(self, o: k00m19_Fraction) -> bool:
        return self.numerator * o.denominator < o.numerator * self.denominator

    def __le__(self, o: k00m19_Fraction) -> bool:
        return self.numerator * o.denominator <= o.numerator * self.denominator

    def __gt__(self, o: k00m19_Fraction) -> bool:
        return self.numerator * o.denominator > o.numerator * self.denominator

    def __ge__(self, o: k00m19_Fraction) -> bool:
        return self.numerator * o.denominator >= o.numerator * self.denominator

    def __hash__(self) -> int:
        return cast_i64(self.numerator * 31 + self.denominator)

    def __str__(self) -> str:
        if self.denominator == 1:
            return str(self.numerator)
        return str(self.numerator) + '/' + str(self.denominator)

    def __repr__(self) -> str:
        return 'Fraction(' + str(self.numerator) + ', ' + str(self.denominator) + ')'

    def is_integer(self) -> bool:
        return self.denominator == 1

k00m20_WRAPPER_ASSIGNMENTS = ('__module__', '__name__', '__qualname__', '__doc__', '__annotate__', '__type_params__')
k00m20_WRAPPER_UPDATES = ('__dict__',)
def k00m20_update_wrapper(wrapper: Any, wrapped: Any) -> Any:
    return wrapper
def k00m20_cache(func: Any) -> Any:
    return func
_k00m20_cmp_values: list = []
_k00m20_cmp_keys: list = []
_k00m20_cmp_func: object = None
def k00m20_cmp_to_key(cmp: Any) -> Callable[[Any], list[int]]:
    """把比较函数 cmp(a,b)->int 转成可用于 sorted(key=...) 的 key 函数。

    结果与 CPython functools.cmp_to_key 一致：`sorted(xs, key=cmp_to_key(cmp))`
    等价于按 cmp 定义的次序排列 xs。详见模块 docstring 的语义边界。
    """
    global _cmp_values, _cmp_keys, _cmp_func
    _k00m20_cmp_values = []
    _k00m20_cmp_keys = []
    _k00m20_cmp_func = cmp

    def key(v: object) -> list:
        _k00m20_cmp_values.append(v)
        k: list = [0]
        _k00m20_cmp_keys.append(k)
        order: list = []
        i: int = 0
        while i < len(_k00m20_cmp_values):
            x = _k00m20_cmp_values[i]
            j: int = 0
            while j < len(order):
                if _k00m20_cmp_func(x, order[j]) < 0:
                    break
                j += 1
            order.insert(j, x)
            i += 1
        i = 0
        while i < len(_k00m20_cmp_keys):
            _k00m20_cmp_keys[i][0] = order.index(_k00m20_cmp_values[i])
            i += 1
        return k
    return key

def k00m21_getuser() -> str:
    """返回当前用户名：USER > LOGNAME > USERNAME > "unknown"。"""
    u = os.getenv('USER', '')
    if u != '':
        return u
    u = os.getenv('LOGNAME', '')
    if u != '':
        return u
    u = os.getenv('USERNAME', '')
    if u != '':
        return u
    return 'unknown'

def _k00m22_has_magic(pat: str) -> bool:
    i = 0
    n = len(pat)
    while i < n:
        c = pat[i]
        if c == '*' or c == '?' or c == '[':
            return True
        i += 1
    return False
def _k00m22_in_class(c: str, pat: str, begin: int, end: int) -> bool:
    """c 是否落在 pat[begin:end] 描述的字符类里（end 是 ] 的下标）。"""
    i = begin
    while i < end:
        if i + 2 < end and pat[i + 1] == '-':
            if pat[i] <= c and c <= pat[i + 2]:
                return True
            i += 3
        else:
            if pat[i] == c:
                return True
            i += 1
    return False
def _k00m22_match(name: str, pat: str) -> bool:
    """单段通配匹配（等价于 fnmatch.fnmatchcase）。

    len(name) / len(pat) 在循环外取一次：原先每轮回溯分支都重新调 len，
    一个不匹配的模式会在每个字符上做 4 次长度查询。
    """
    ni = 0
    pi = 0
    star = -1
    mark = 0
    nn = len(name)
    pn = len(pat)
    while ni < nn:
        if pi < pn and (pat[pi] == name[ni] or pat[pi] == '?'):
            pi += 1
            ni += 1
        elif pi < pn and pat[pi] == '*':
            star = pi
            mark = ni
            pi += 1
        elif pi < pn and pat[pi] == '[':
            close = pi + 1
            if close < pn and (pat[close] == '!' or pat[close] == '^'):
                close += 1
            while close < pn and pat[close] != ']':
                close += 1
            if close >= pn:
                if name[ni] == '[':
                    pi += 1
                    ni += 1
                elif star >= 0:
                    pi = star + 1
                    mark += 1
                    ni = mark
                else:
                    return False
            else:
                negate = pat[pi + 1] == '!' or pat[pi + 1] == '^'
                start = pi + 1
                if negate:
                    start += 1
                hit = _k00m22_in_class(name[ni], pat, start, close)
                if hit != negate:
                    ni += 1
                    pi = close + 1
                elif star >= 0:
                    pi = star + 1
                    mark += 1
                    ni = mark
                else:
                    return False
        elif star >= 0:
            pi = star + 1
            mark += 1
            ni = mark
        else:
            return False
    while pi < pn and pat[pi] == '*':
        pi += 1
    return pi == pn
def _k00m22_split(pattern: str) -> list[str]:
    raw = pattern.split('/')
    parts: list[str] = []
    for p in raw:
        if len(p) > 0:
            parts.append(p)
    return parts
def _k00m22_add_all(base: str, out: list[str]) -> None:
    """** 递归：base 下所有文件与目录（含更深层）。"""
    if not isdir(base):
        return
    names = sorted(os.listdir(base))
    for name in names:
        sub = join(base, name)
        out.append(sub)
        if isdir(sub):
            _k00m22_add_all(sub, out)
def _k00m22_collect(base: str, parts: list[str], idx: int, recursive: bool, out: list[str]) -> None:
    part = parts[idx]
    last = idx + 1 >= len(parts)
    if recursive and part == '**':
        if last:
            out.append(base)
            _k00m22_add_all(base, out)
            return
        _k00m22_collect(base, parts, idx + 1, recursive, out)
        if not isdir(base):
            return
        names = sorted(os.listdir(base))
        for name in names:
            sub = join(base, name)
            if isdir(sub):
                _k00m22_collect(sub, parts, idx, recursive, out)
        return
    if _k00m22_has_magic(part):
        if not isdir(base):
            return
        names = sorted(os.listdir(base))
        allow_hidden = len(part) > 0 and part[0] == '.'
        for name in names:
            if len(name) > 0 and name[0] == '.' and (not allow_hidden):
                continue
            if _k00m22_match(name, part):
                full = join(base, name)
                if last:
                    out.append(full)
                elif isdir(full):
                    _k00m22_collect(full, parts, idx + 1, recursive, out)
        return
    full = join(base, part)
    if last:
        if exists(full):
            out.append(full)
    elif isdir(full):
        _k00m22_collect(full, parts, idx + 1, recursive, out)
def k00m22_glob(pattern: str, recursive: bool=False) -> list[str]:
    """展开通配模式，返回排序后的路径 list。"""
    if len(pattern) == 0:
        return []
    absolute = pattern[0] == '/'
    parts = _k00m22_split(pattern)
    if len(parts) == 0:
        if absolute:
            return ['/']
        return []
    base = '/' if absolute else '.'
    out: list[str] = []
    _k00m22_collect(base, parts, 0, recursive, out)
    result = sorted(out)
    if absolute:
        return result
    cleaned: list[str] = []
    for p in result:
        if p.startswith('./'):
            cleaned.append(p[2:])
        else:
            cleaned.append(p)
    return cleaned
def k00m22_iglob(pattern: str, recursive: bool=False) -> list[str]:
    """pyadamas 里没有惰性迭代器：与 glob 相同，返回 list。"""
    return k00m22_glob(pattern, recursive)
def k00m22_escape(pathname: str) -> str:
    """把 * ? [ 转义成字符类，让它们按字面匹配。

    缓冲用 list[str] + join（逐字符 `out = out + c` 是二次曲线）。
    """
    out: list[str] = []
    i = 0
    n = len(pathname)
    while i < n:
        c = pathname[i]
        if c == '*' or c == '?' or c == '[':
            out.append('[' + c + ']')
        else:
            out.append(c)
        i += 1
    return ''.join(out)

_k00m23_K_MD5 = [3614090360, 3905402710, 606105819, 3250441966, 4118548399, 1200080426, 2821735955, 4249261313, 1770035416, 2336552879, 4294925233, 2304563134, 1804603682, 4254626195, 2792965006, 1236535329, 4129170786, 3225465664, 643717713, 3921069994, 3593408605, 38016083, 3634488961, 3889429448, 568446438, 3275163606, 4107603335, 1163531501, 2850285829, 4243563512, 1735328473, 2368359562, 4294588738, 2272392833, 1839030562, 4259657740, 2763975236, 1272893353, 4139469664, 3200236656, 681279174, 3936430074, 3572445317, 76029189, 3654602809, 3873151461, 530742520, 3299628645, 4096336452, 1126891415, 2878612391, 4237533241, 1700485571, 2399980690, 4293915773, 2240044497, 1873313359, 4264355552, 2734768916, 1309151649, 4149444226, 3174756917, 718787259, 3951481745]
_k00m23_S_MD5 = [7, 12, 17, 22, 7, 12, 17, 22, 7, 12, 17, 22, 7, 12, 17, 22, 5, 9, 14, 20, 5, 9, 14, 20, 5, 9, 14, 20, 5, 9, 14, 20, 4, 11, 16, 23, 4, 11, 16, 23, 4, 11, 16, 23, 4, 11, 16, 23, 6, 10, 15, 21, 6, 10, 15, 21, 6, 10, 15, 21, 6, 10, 15, 21]
def _k00m23_rotl(x: int, s: int) -> int:
    x = x & 4294967295
    return (x << s | x >> 32 - s) & 4294967295
def _k00m23_rotr(x: int, s: int) -> int:
    x = x & 4294967295
    return (x >> s | x << 32 - s) & 4294967295
def _k00m23_le32(buf: list[int], off: int) -> int:
    return buf[off] | buf[off + 1] << 8 | buf[off + 2] << 16 | buf[off + 3] << 24
def _k00m23_be32(buf: list[int], off: int) -> int:
    return buf[off] << 24 | buf[off + 1] << 16 | buf[off + 2] << 8 | buf[off + 3]
def _k00m23_le_words(hs: list[int]) -> bytes:
    out: list[int] = []
    for h in hs:
        j = 0
        while j < 4:
            out.append(h >> 8 * j & 255)
            j += 1
    return bytes(out)
def _k00m23_be_words(hs: list[int]) -> bytes:
    out: list[int] = []
    for h in hs:
        j = 3
        while j >= 0:
            out.append(h >> 8 * j & 255)
            j -= 1
    return bytes(out)
def _k00m23_pad(data: list[int], nbytes: int, little: bool) -> list[int]:
    """追加 0x80 与长度字段；MD5/SHA-1/SHA-256 的补齐规则相同。"""
    msg: list[int] = []
    for b in data:
        msg.append(b)
    bitlen = nbytes * 8
    msg.append(128)
    while len(msg) % 64 != 56:
        msg.append(0)
    i = 0
    if little:
        while i < 8:
            msg.append(bitlen >> 8 * i & 255)
            i += 1
    else:
        i = 7
        while i >= 0:
            msg.append(bitlen >> 8 * i & 255)
            i -= 1
    return msg
def _k00m23_hexdigest(digest: bytes) -> str:
    """摘要转小写 hex（list[str] + join；逐字节拼接是二次曲线）。"""
    chars = '0123456789abcdef'
    parts: list[str] = []
    for b in digest:
        parts.append(chars[b >> 4])
        parts.append(chars[b & 15])
    return ''.join(parts)
class k00m23_MD5:

    def __init__(self, data: bytes=b'') -> None:
        self.h0 = 1732584193
        self.h1 = 4023233417
        self.h2 = 2562383102
        self.h3 = 271733878
        self.data = []
        self.nbytes = 0
        self.update(data)

    def update(self, data: bytes) -> None:
        for b in data:
            self.data.append(b)
        self.nbytes += len(data)

    def digest(self) -> bytes:
        msg = _k00m23_pad(self.data, self.nbytes, True)
        a0 = self.h0
        b0 = self.h1
        c0 = self.h2
        d0 = self.h3
        off = 0
        while off < len(msg):
            m: list[int] = []
            j = 0
            while j < 16:
                m.append(_k00m23_le32(msg, off + j * 4))
                j += 1
            a = a0
            b = b0
            c = c0
            d = d0
            i = 0
            while i < 64:
                f = 0
                g = 0
                if i < 16:
                    f = b & c | ~b & d
                    g = i
                elif i < 32:
                    f = d & b | ~d & c
                    g = (5 * i + 1) % 16
                elif i < 48:
                    f = b ^ c ^ d
                    g = (3 * i + 5) % 16
                else:
                    f = c ^ (b | ~d)
                    g = 7 * i % 16
                f = f & 4294967295
                tmp = d
                d = c
                c = b
                b = b + _k00m23_rotl(a + f + _k00m23_K_MD5[i] + m[g] & 4294967295, _k00m23_S_MD5[i]) & 4294967295
                a = tmp
                i += 1
            a0 = a0 + a & 4294967295
            b0 = b0 + b & 4294967295
            c0 = c0 + c & 4294967295
            d0 = d0 + d & 4294967295
            off += 64
        return _k00m23_le_words([a0, b0, c0, d0])

    def hexdigest(self) -> str:
        return _k00m23_hexdigest(self.digest())
def k00m23_md5(data: bytes=b'') -> k00m23_MD5:
    return k00m23_MD5(data)
_k00m23_K_SHA256 = [1116352408, 1899447441, 3049323471, 3921009573, 961987163, 1508970993, 2453635748, 2870763221, 3624381080, 310598401, 607225278, 1426881987, 1925078388, 2162078206, 2614888103, 3248222580, 3835390401, 4022224774, 264347078, 604807628, 770255983, 1249150122, 1555081692, 1996064986, 2554220882, 2821834349, 2952996808, 3210313671, 3336571891, 3584528711, 113926993, 338241895, 666307205, 773529912, 1294757372, 1396182291, 1695183700, 1986661051, 2177026350, 2456956037, 2730485921, 2820302411, 3259730800, 3345764771, 3516065817, 3600352804, 4094571909, 275423344, 430227734, 506948616, 659060556, 883997877, 958139571, 1322822218, 1537002063, 1747873779, 1955562222, 2024104815, 2227730452, 2361852424, 2428436474, 2756734187, 3204031479, 3329325298]
class k00m23_SHA1:

    def __init__(self, data: bytes=b'') -> None:
        self.h0 = 1732584193
        self.h1 = 4023233417
        self.h2 = 2562383102
        self.h3 = 271733878
        self.h4 = 3285377520
        self.data = []
        self.nbytes = 0
        self.update(data)

    def update(self, data: bytes) -> None:
        for b in data:
            self.data.append(b)
        self.nbytes += len(data)

    def digest(self) -> bytes:
        msg = _k00m23_pad(self.data, self.nbytes, False)
        h0 = self.h0
        h1 = self.h1
        h2 = self.h2
        h3 = self.h3
        h4 = self.h4
        off = 0
        while off < len(msg):
            w: list[int] = []
            j = 0
            while j < 16:
                w.append(_k00m23_be32(msg, off + j * 4))
                j += 1
            while j < 80:
                w.append(_k00m23_rotl(w[j - 3] ^ w[j - 8] ^ w[j - 14] ^ w[j - 16], 1))
                j += 1
            a = h0
            b = h1
            c = h2
            d = h3
            e = h4
            i = 0
            while i < 80:
                f = 0
                k = 0
                if i < 20:
                    f = b & c | ~b & d
                    k = 1518500249
                elif i < 40:
                    f = b ^ c ^ d
                    k = 1859775393
                elif i < 60:
                    f = b & c | b & d | c & d
                    k = 2400959708
                else:
                    f = b ^ c ^ d
                    k = 3395469782
                f = f & 4294967295
                tmp = _k00m23_rotl(a, 5) + f + e + k + w[i] & 4294967295
                e = d
                d = c
                c = _k00m23_rotl(b, 30)
                b = a
                a = tmp
                i += 1
            h0 = h0 + a & 4294967295
            h1 = h1 + b & 4294967295
            h2 = h2 + c & 4294967295
            h3 = h3 + d & 4294967295
            h4 = h4 + e & 4294967295
            off += 64
        return _k00m23_be_words([h0, h1, h2, h3, h4])

    def hexdigest(self) -> str:
        return _k00m23_hexdigest(self.digest())
class k00m23_SHA256:

    def __init__(self, data: bytes=b'') -> None:
        self.buf = b''
        self.update(data)

    def update(self, data: bytes) -> None:
        self.buf += data

    def digest(self) -> bytes:
        return __pa_sha256(self.buf)

    def hexdigest(self) -> str:
        return __pa_sha256_hex(self.buf)
def k00m23_sha1(data: bytes=b'') -> k00m23_SHA1:
    return k00m23_SHA1(data)
def k00m23_sha256(data: bytes=b'') -> k00m23_SHA256:
    return k00m23_SHA256(data)

def _k00m24_siftdown(heap: list[int], start: int, pos: int) -> None:
    newitem = heap[pos]
    while pos > start:
        parent = pos - 1 >> 1
        if newitem < heap[parent]:
            heap[pos] = heap[parent]
            pos = parent
        else:
            break
    heap[pos] = newitem
def _k00m24_siftup(heap: list[int], pos: int) -> None:
    n = len(heap)
    newitem = heap[pos]
    child = 2 * pos + 1
    while child < n:
        right = child + 1
        if right < n and heap[right] < heap[child]:
            child = right
        if heap[child] < newitem:
            heap[pos] = heap[child]
            pos = child
            child = 2 * pos + 1
        else:
            break
    heap[pos] = newitem
def k00m24_heappush(heap: list[int], item: int) -> None:
    heap.append(item)
    _k00m24_siftdown(heap, 0, len(heap) - 1)
def k00m24_heappop(heap: list[int]) -> int:
    n = len(heap)
    if n == 0:
        raise IndexError('index out of range')
    last = heap.pop()
    if n == 1:
        return last
    top = heap[0]
    heap[0] = last
    _k00m24_siftup(heap, 0)
    return top
def k00m24_heapify(heap: list[int]) -> None:
    n = len(heap)
    i = (n - 1) // 2
    while i >= 0:
        _k00m24_siftup(heap, i)
        i -= 1
def k00m24_heappushpop(heap: list[int], item: int) -> int:
    if len(heap) == 0:
        return item
    if heap[0] < item:
        top = heap[0]
        heap[0] = item
        _k00m24_siftup(heap, 0)
        return top
    return item
def k00m24_heapreplace(heap: list[int], item: int) -> int:
    if len(heap) == 0:
        raise IndexError('index out of range')
    top = heap[0]
    heap[0] = item
    _k00m24_siftup(heap, 0)
    return top
def _k00m24_keyed(values: list, key: object) -> list:
    """返回 [(key(x), x)] 这样的对列表（用两个平行 list 避免 tuple 排序）。"""
    ks: list = []
    xs: list = []
    if key is None:
        return values
    for x in values:
        ks.append(key(x))
        xs.append(x)
    return ks
def k00m24_nlargest(n: int, iterable: list, key: object=None) -> list:
    if n <= 0:
        return []
    if key is None:
        xs = sorted(iterable)
        if n >= len(xs):
            xs.reverse()
            return xs
        out = xs[len(xs) - n:]
        out.reverse()
        return out
    ks: list = []
    for x in iterable:
        ks.append(key(x))
    order: list[int] = []
    i = 0
    while i < len(ks):
        order.append(i)
        i += 1
    j = 0
    while j < len(order):
        k = j + 1
        while k < len(order):
            if ks[order[j]] < ks[order[k]]:
                t = order[j]
                order[j] = order[k]
                order[k] = t
            k += 1
        j += 1
    cnt = n
    if cnt > len(order):
        cnt = len(order)
    out: list = []
    i = 0
    while i < cnt:
        out.append(iterable[order[i]])
        i += 1
    return out
def k00m24_nsmallest(n: int, iterable: list, key: object=None) -> list:
    if n <= 0:
        return []
    if key is None:
        xs = sorted(iterable)
        if n >= len(xs):
            return xs
        return xs[:n]
    ks: list = []
    for x in iterable:
        ks.append(key(x))
    order: list[int] = []
    i = 0
    while i < len(ks):
        order.append(i)
        i += 1
    j = 0
    while j < len(order):
        k = j + 1
        while k < len(order):
            if ks[order[k]] < ks[order[j]]:
                t = order[j]
                order[j] = order[k]
                order[k] = t
            k += 1
        j += 1
    cnt = n
    if cnt > len(order):
        cnt = len(order)
    out: list = []
    i = 0
    while i < cnt:
        out.append(iterable[order[i]])
        i += 1
    return out
def k00m24_merge(*iterables: list) -> list:
    """合并多个已排序列表，返回排序后的 list（CPython 返回生成器）。"""
    out: list = []
    n = len(iterables)
    idx: list[int] = []
    i = 0
    while i < n:
        idx.append(0)
        i += 1
    remaining = n
    while remaining > 0:
        best = -1
        i = 0
        while i < n:
            if idx[i] < len(iterables[i]):
                if best < 0 or iterables[i][idx[i]] < iterables[best][idx[best]]:
                    best = i
            i += 1
        if best < 0:
            break
        out.append(iterables[best][idx[best]])
        idx[best] = idx[best] + 1
        if idx[best] >= len(iterables[best]):
            remaining = remaining - 1
    return out

def _k00m25_hash(name: str, data: bytes) -> bytes:
    if name == 'md5':
        h = hashlib.md5(data)
        return h.digest()
    if name == 'sha1':
        h = hashlib.sha1(data)
        return h.digest()
    if name == 'sha256':
        h = hashlib.sha256(data)
        return h.digest()
    raise ValueError('unsupported digestmod')
class k00m25_HMAC:

    def __init__(self, key: bytes, msg: bytes=b'', digestmod: str='sha256') -> None:
        self.key_bytes = []
        for b in key:
            self.key_bytes.append(b)
        self.data = []
        for b in msg:
            self.data.append(b)
        self.digestmod = digestmod

    def update(self, msg: bytes) -> None:
        for b in msg:
            self.data.append(b)

    def _normalized_key(self) -> bytes:
        k = bytes(self.key_bytes)
        if len(k) > 64:
            k = _k00m25_hash(self.digestmod, k)
        out: list[int] = []
        for b in k:
            out.append(b)
        while len(out) < 64:
            out.append(0)
        return bytes(out)

    def digest(self) -> bytes:
        k = self._normalized_key()
        ipad: list[int] = []
        opad: list[int] = []
        for b in k:
            ipad.append(b ^ 54)
            opad.append(b ^ 92)
        inner_data: list[int] = []
        for b in ipad:
            inner_data.append(b)
        for b in self.data:
            inner_data.append(b)
        inner = _k00m25_hash(self.digestmod, bytes(inner_data))
        outer_data: list[int] = []
        for b in opad:
            outer_data.append(b)
        for b in inner:
            outer_data.append(b)
        return _k00m25_hash(self.digestmod, bytes(outer_data))

    def hexdigest(self) -> str:
        d = self.digest()
        chars = '0123456789abcdef'
        parts: list[str] = []
        for b in d:
            parts.append(chars[b >> 4])
            parts.append(chars[b & 15])
        return ''.join(parts)
def k00m25_new(key: bytes, msg: bytes=b'', digestmod: str='sha256') -> k00m25_HMAC:
    return k00m25_HMAC(key, msg, digestmod)

class k00m26_StringIO:
    """文本内存流。初始值可选；write 从当前 pos 覆盖/追加。"""
    _buf: str
    _pos: int
    _closed: bool

    def __init__(self, initial_value: str='') -> None:
        self._buf = initial_value
        self._pos = 0
        self._closed = False

    def _check(self) -> None:
        if self._closed:
            raise ValueError('I/O operation on closed file')

    @property
    def closed(self) -> bool:
        return self._closed

    def read(self, size: int=-1) -> str:
        self._check()
        n: int = len(self._buf)
        if self._pos >= n:
            return ''
        end: int = n
        if size >= 0 and self._pos + size < n:
            end = self._pos + size
        s: str = self._buf[self._pos:end]
        self._pos = end
        return s

    def __iter__(self):
        return self

    def __next__(self) -> str:
        self._check()
        line: str = self.readline()
        if len(line) == 0:
            raise StopIteration()
        return line

    def readline(self, size: int=-1) -> str:
        self._check()
        n: int = len(self._buf)
        if self._pos >= n:
            return ''
        nl: int = self._buf.find('\n', self._pos)
        end: int = n
        if nl >= 0:
            end = nl + 1
        if size >= 0 and self._pos + size < end:
            end = self._pos + size
        s: str = self._buf[self._pos:end]
        self._pos = end
        return s

    def readlines(self, hint: int=-1) -> list[str]:
        self._check()
        out: list[str] = []
        total: int = 0
        while True:
            line: str = self.readline()
            if len(line) == 0:
                break
            out.append(line)
            total += len(line)
            if hint >= 0 and total >= hint:
                break
        return out

    def write(self, s: str) -> int:
        self._check()
        n: int = len(s)
        if n == 0:
            return 0
        buf: str = self._buf
        bl: int = len(buf)
        if self._pos > bl:
            buf = buf + '\x00' * (self._pos - bl)
            bl = self._pos
        if self._pos >= bl:
            self._buf = buf + s
        else:
            end: int = self._pos + n
            if end > bl:
                end = bl
            self._buf = buf[:self._pos] + s + buf[end:]
        self._pos += n
        return n

    def writelines(self, lines: list[str]) -> None:
        self._check()
        for line in lines:
            self.write(line)

    def seek(self, offset: int, whence: int=0) -> int:
        self._check()
        if whence != 0 and whence != 1 and (whence != 2):
            raise ValueError('Invalid whence (' + str(whence) + ', should be 0, 1 or 2)')
        if whence != 0 and offset != 0:
            raise OSError("Can't do nonzero cur-relative seeks")
        base: int = 0
        if whence == 1:
            base = self._pos
        elif whence == 2:
            base = len(self._buf)
        p: int = base + offset
        if p < 0:
            raise ValueError('Negative seek position ' + str(p))
        self._pos = p
        return p

    def tell(self) -> int:
        self._check()
        return self._pos

    def truncate(self, size: int=-1) -> int:
        self._check()
        s: int = self._pos if size < 0 else size
        if s < 0:
            raise ValueError('Negative size value ' + str(s))
        if s < len(self._buf):
            self._buf = self._buf[:s]
        return s

    def readable(self) -> bool:
        self._check()
        return True

    def writable(self) -> bool:
        self._check()
        return True

    def seekable(self) -> bool:
        self._check()
        return True

    def flush(self) -> None:
        self._check()

    def close(self) -> None:
        self._closed = True

    def getvalue(self) -> str:
        self._check()
        return self._buf

    def __enter__(self) -> k00m26_StringIO:
        return self

    def __exit__(self, et: Any, ev: Any, tb: Any) -> bool:
        self.close()
        return False
class k00m26_BytesIO:
    """二进制内存流。与 StringIO 同口径，缓冲是 bytes。"""
    _buf: bytes
    _pos: int
    _closed: bool

    def __init__(self, initial_value: bytes=b'') -> None:
        self._buf = initial_value
        self._pos = 0
        self._closed = False

    def _check(self) -> None:
        if self._closed:
            raise ValueError('I/O operation on closed file')

    @property
    def closed(self) -> bool:
        return self._closed

    def read(self, size: int=-1) -> bytes:
        self._check()
        n: int = len(self._buf)
        if self._pos >= n:
            return b''
        end: int = n
        if size >= 0 and self._pos + size < n:
            end = self._pos + size
        s: bytes = self._buf[self._pos:end]
        self._pos = end
        return s

    def readline(self, size: int=-1) -> bytes:
        self._check()
        n: int = len(self._buf)
        if self._pos >= n:
            return b''
        nl: int = self._buf.find(b'\n', self._pos)
        end: int = n
        if nl >= 0:
            end = nl + 1
        if size >= 0 and self._pos + size < end:
            end = self._pos + size
        s: bytes = self._buf[self._pos:end]
        self._pos = end
        return s

    def readlines(self, hint: int=-1) -> list[bytes]:
        self._check()
        out: list[bytes] = []
        total: int = 0
        while True:
            line: bytes = self.readline()
            if len(line) == 0:
                break
            out.append(line)
            total += len(line)
            if hint >= 0 and total >= hint:
                break
        return out

    def write(self, s: bytes) -> int:
        self._check()
        n: int = len(s)
        if n == 0:
            return 0
        buf: bytes = self._buf
        bl: int = len(buf)
        if self._pos > bl:
            buf = buf + b'\x00' * (self._pos - bl)
            bl = self._pos
        if self._pos >= bl:
            self._buf = buf + s
        else:
            end: int = self._pos + n
            if end > bl:
                end = bl
            self._buf = buf[:self._pos] + s + buf[end:]
        self._pos += n
        return n

    def writelines(self, lines: list[bytes]) -> None:
        self._check()
        for line in lines:
            self.write(line)

    def seek(self, offset: int, whence: int=0) -> int:
        self._check()
        if whence != 0 and whence != 1 and (whence != 2):
            raise ValueError('Invalid whence (' + str(whence) + ', should be 0, 1 or 2)')
        if whence != 0 and offset != 0:
            raise OSError("Can't do nonzero cur-relative seeks")
        base: int = 0
        if whence == 1:
            base = self._pos
        elif whence == 2:
            base = len(self._buf)
        p: int = base + offset
        if p < 0:
            raise ValueError('Negative seek position ' + str(p))
        self._pos = p
        return p

    def tell(self) -> int:
        self._check()
        return self._pos

    def truncate(self, size: int=-1) -> int:
        self._check()
        s: int = self._pos if size < 0 else size
        if s < 0:
            raise ValueError('Negative size value ' + str(s))
        if s < len(self._buf):
            self._buf = self._buf[:s]
        return s

    def readable(self) -> bool:
        self._check()
        return True

    def writable(self) -> bool:
        self._check()
        return True

    def seekable(self) -> bool:
        self._check()
        return True

    def flush(self) -> None:
        self._check()

    def close(self) -> None:
        self._closed = True

    def getvalue(self) -> bytes:
        self._check()
        return self._buf

    def __enter__(self) -> k00m26_BytesIO:
        return self

    def __exit__(self, et: Any, ev: Any, tb: Any) -> bool:
        self.close()
        return False

def k00m27_takewhile(predicate: Any, xs: list) -> list:
    out: list = []
    i: int = 0
    while i < len(xs):
        x = xs[i]
        if not predicate(x):
            break
        out.append(x)
        i += 1
    return out
def k00m27_dropwhile(predicate: Any, xs: list) -> list:
    out: list = []
    i: int = 0
    while i < len(xs):
        if not predicate(xs[i]):
            break
        i += 1
    while i < len(xs):
        out.append(xs[i])
        i += 1
    return out
def k00m27_filterfalse(predicate: Any, xs: list) -> list:
    out: list = []
    i: int = 0
    while i < len(xs):
        if not predicate(xs[i]):
            out.append(xs[i])
        i += 1
    return out
def k00m27_groupby(xs: list) -> list:
    out: list = []
    cur_key = None
    cur_items: list = []
    i: int = 0
    while i < len(xs):
        x = xs[i]
        if i == 0:
            cur_key = x
            cur_items = [x]
        elif x == cur_key:
            cur_items.append(x)
        else:
            out.append((cur_key, cur_items))
            cur_key = x
            cur_items = [x]
        i += 1
    if len(xs) > 0:
        out.append((cur_key, cur_items))
    return out
def k00m27_pairwise(xs: list) -> list:
    out: list = []
    i: int = 1
    while i < len(xs):
        out.append((xs[i - 1], xs[i]))
        i += 1
    return out
def k00m27_compress(data: list, selectors: list) -> list:
    out: list = []
    i: int = 0
    n: int = len(data)
    if len(selectors) < n:
        n = len(selectors)
    while i < n:
        if selectors[i]:
            out.append(data[i])
        i += 1
    return out
def k00m27_starmap(f: Any, pairs: list) -> list:
    """把 pairs 里每个子列表/元组展开成实参调用 f，返回 list。

    本项目不能对 unknown 可调用对象做 f(*row)，所以按子行的
    len 做 arity 分派（1~4 个实参）。超过 4 个实参的行抛
    ValueError。与 CPython itertools.starmap 的结果集合一致，
    但这里是立即求值、返回 list，不是惰性迭代器。
    """
    out: list = []
    i: int = 0
    while i < len(pairs):
        row = pairs[i]
        n: int = len(row)
        if n == 1:
            out.append(f(row[0]))
        elif n == 2:
            out.append(f(row[0], row[1]))
        elif n == 3:
            out.append(f(row[0], row[1], row[2]))
        elif n == 4:
            out.append(f(row[0], row[1], row[2], row[3]))
        else:
            raise ValueError('starmap: row has more than 4 items')
        i += 1
    return out
def k00m27_tee(it: list, n: int=2) -> list:
    """把 it 复制 n 份独立的 list，返回「list 的 list」。

    CPython 的 tee 返回 n 个惰性迭代器且共享底层缓存；本项目没有
    惰性迭代器，因此这里返回 n 份立即复制的 list。每份都是独立
    对象，修改其中一份不影响其它份。这比 CPython 更占内存，但
    消费序列时结果一致。
    """
    out: list = []
    i: int = 0
    while i < n:
        c: list = []
        j: int = 0
        while j < len(it):
            c.append(it[j])
            j += 1
        out.append(c)
        i += 1
    return out
def k00m27_batched(xs: list, n: int) -> list:
    """按 n 个一组切块，返回 list[tuple]（CPython 3.12+ 的 batched 是惰性
    迭代器；pa 没有通用迭代协议，这里立即求值，元素按 CPython 口径是 tuple，
    长度不足 n 的尾块保留原样）。"""
    if n < 1:
        raise ValueError('n must be at least one')
    out: list = []
    i: int = 0
    total: int = len(xs)
    while i < total:
        chunk: list = []
        j: int = 0
        while j < n and i + j < total:
            chunk.append(xs[i + j])
            j += 1
        out.append(tuple(chunk))
        i += n
    return out
def k00m27_chain_iterables(lists: list) -> list:
    """展平一层：等价于 CPython 的 itertools.chain.from_iterable(lists)。

    为什么不叫 chain.from_iterable：PA 把原生 chain 当函数对象，
    itertools.chain.from_iterable(...) 的「函数对象属性」写法会直接
    编译报错（'func' object has no method 'from_iterable'），不能给
    函数挂属性。故提供顶层函数 chain_iterables，调用方改用
    itertools.chain_iterables([[1],[2,3]]) 即可；结果一致（立即
    求值、返回 list）。
    """
    out: list = []
    i: int = 0
    while i < len(lists):
        sub = lists[i]
        j: int = 0
        while j < len(sub):
            out.append(sub[j])
            j += 1
        i += 1
    return out

k00m28_CRITICAL = 50
k00m28_FATAL = 50
k00m28_ERROR = 40
k00m28_WARNING = 30
k00m28_WARN = 30
k00m28_INFO = 20
k00m28_DEBUG = 10
k00m28_NOTSET = 0
def k00m28_getLevelName(level: int) -> str:
    if level >= k00m28_CRITICAL:
        return 'CRITICAL'
    if level >= k00m28_ERROR:
        return 'ERROR'
    if level >= k00m28_WARNING:
        return 'WARNING'
    if level >= k00m28_INFO:
        return 'INFO'
    if level >= k00m28_DEBUG:
        return 'DEBUG'
    return 'NOTSET'
class k00m28_Formatter:
    """日志格式化器；只支持 %(levelname)s / %(name)s / %(message)s。"""
    fmt: str

    def __init__(self, fmt: str='%(levelname)s:%(name)s:%(message)s') -> None:
        self.fmt = fmt

    def format(self, levelname: str, name: str, message: str) -> str:
        out: str = self.fmt
        out = out.replace('%(levelname)s', levelname)
        out = out.replace('%(name)s', name)
        out = out.replace('%(message)s', message)
        return out
class k00m28_Handler:
    """处理器基类：保存等级和 formatter，emit 由子类实现。"""
    level: int
    formatter: k00m28_Formatter

    def __init__(self) -> None:
        self.level = 0
        self.formatter = k00m28_Formatter()

    def setLevel(self, level: int) -> None:
        self.level = level

    def setFormatter(self, fmt: k00m28_Formatter) -> None:
        self.formatter = fmt

    def emit(self, levelname: str, name: str, message: str) -> None:
        pass
class k00m28_StreamHandler(k00m28_Handler):
    """输出到 sys.stderr。"""

    def __init__(self) -> None:
        self.level = 0
        self.formatter = k00m28_Formatter()

    def emit(self, levelname: str, name: str, message: str) -> None:
        s: str = self.formatter.format(levelname, name, message)
        sys.stderr.write(s + '\n')
class k00m28_FileHandler(k00m28_Handler):
    """输出到文件；打开文件用 "w"，构造时会截断已有文件。"""
    f: file

    def __init__(self, filename: str, mode: str='w') -> None:
        self.level = 0
        self.formatter = k00m28_Formatter()
        self.f = open(filename, mode)

    def emit(self, levelname: str, name: str, message: str) -> None:
        s: str = self.formatter.format(levelname, name, message)
        self.f.write(s + '\n')
        self.f.flush()

    def close(self) -> None:
        self.f.close()
class k00m28_Logger:
    name: str
    level: int
    _configured: bool
    handlers: list

    def __init__(self, name: str) -> None:
        self.name = name
        self.level = 0
        self._configured = False
        self.handlers = []

    def setLevel(self, level: int) -> None:
        self.level = level
        self._configured = True

    def addHandler(self, h: k00m28_Handler) -> None:
        self.handlers.append(h)

    def setFormatter(self, fmt: k00m28_Formatter) -> None:
        i: int = len(self.handlers) - 1
        if i >= 0:
            self.handlers[i].setFormatter(fmt)

    def getEffectiveLevel(self) -> int:
        if self._configured:
            return self.level
        return _k00m28_root_level

    def isEnabledFor(self, level: int) -> bool:
        return level >= self.getEffectiveLevel()

    def log(self, level: int, msg: str, *args: object) -> None:
        if level < self.getEffectiveLevel():
            return
        if len(args) > 0:
            msg = msg % args
        levelname: str = k00m28_getLevelName(level)
        if len(self.handlers) == 0:
            sys.stderr.write(levelname + ':' + self.name + ':' + msg + '\n')
            return
        i: int = 0
        while i < len(self.handlers):
            self.handlers[i].emit(levelname, self.name, msg)
            i += 1

    def debug(self, msg: str, *args: object) -> None:
        self.log(k00m28_DEBUG, msg, *args)

    def info(self, msg: str, *args: object) -> None:
        self.log(k00m28_INFO, msg, *args)

    def warning(self, msg: str, *args: object) -> None:
        self.log(k00m28_WARNING, msg, *args)

    def warn(self, msg: str, *args: object) -> None:
        self.log(k00m28_WARNING, msg, *args)

    def error(self, msg: str, *args: object) -> None:
        self.log(k00m28_ERROR, msg, *args)

    def critical(self, msg: str, *args: object) -> None:
        self.log(k00m28_CRITICAL, msg, *args)

    def exception(self, msg: str, *args: object) -> None:
        self.log(k00m28_ERROR, msg, *args)
_k00m28_root_level: int = k00m28_WARNING
_k00m28_loggers: dict[str, k00m28_Logger] = {}
def k00m28_basicConfig(level: int=k00m28_WARNING, filename: str='', filemode: str='a') -> None:
    global _root_level
    _k00m28_root_level = level
    lg = k00m28_getLogger('root')
    lg.setLevel(level)
    if len(filename) > 0:
        lg.addHandler(k00m28_FileHandler(filename, filemode))
def k00m28_getLogger(name: str='root') -> k00m28_Logger:
    if name in _k00m28_loggers:
        return _k00m28_loggers[name]
    lg = k00m28_Logger(name)
    _k00m28_loggers[name] = lg
    return lg
def k00m28_setLevel(level: int) -> None:
    lg = k00m28_getLogger('root')
    lg.setLevel(level)
def k00m28_isEnabledFor(level: int) -> bool:
    lg = k00m28_getLogger('root')
    return lg.isEnabledFor(level)
def k00m28_log(level: int, msg: str, *args: object) -> None:
    lg = k00m28_getLogger('root')
    lg.log(level, msg, *args)
def k00m28_debug(msg: str, *args: object) -> None:
    lg = k00m28_getLogger('root')
    lg.debug(msg, *args)
def k00m28_info(msg: str, *args: object) -> None:
    lg = k00m28_getLogger('root')
    lg.info(msg, *args)
def k00m28_warning(msg: str, *args: object) -> None:
    lg = k00m28_getLogger('root')
    lg.warning(msg, *args)
def k00m28_warn(msg: str, *args: object) -> None:
    lg = k00m28_getLogger('root')
    lg.warn(msg, *args)
def k00m28_error(msg: str, *args: object) -> None:
    lg = k00m28_getLogger('root')
    lg.error(msg, *args)
def k00m28_critical(msg: str, *args: object) -> None:
    lg = k00m28_getLogger('root')
    lg.critical(msg, *args)
def k00m28_exception(msg: str, *args: object) -> None:
    lg = k00m28_getLogger('root')
    lg.exception(msg, *args)

def k00m29_system() -> str:
    """操作系统名，按目标平台固定为 "Linux"。"""
    return 'Linux'
def k00m29_machine() -> str:
    """机器架构名，按目标平台固定为 "x86_64"。"""
    return 'x86_64'
def k00m29_release() -> str:
    """内核版本：读 PYADAMAS_OS_RELEASE，缺失返回空串。"""
    return os.getenv('PYADAMAS_OS_RELEASE', '')
def k00m29_python_version() -> str:
    """PyAdamas 的 CPython 兼容版本号（兼容形态，非编译器版本号）。"""
    return '3.12.0'

_k00m30_W: int = 80
_k00m30_IPL: int = 1
_k00m30_DEPTH: int = 0
_k00m30_COMPACT: bool = False
_k00m30_SORT: bool = True
def _k00m30_spaces(n: int) -> str:
    """n 个空格的缩进串（str * int 一次分配，不用逐字符拼接）。"""
    if n <= 0:
        return ''
    return ' ' * n
def _k00m30_is_space(c: str) -> bool:
    return c == ' ' or c == '\t' or c == '\n' or (c == '\x0b') or (c == '\x0c') or (c == '\r')
def _k00m30_splitlines_keepends(text: str) -> list[str]:
    """str.splitlines(True) 的 ASCII 子集（长字符串折行用）。"""
    lines: list[str] = []
    n: int = len(text)
    i: int = 0
    start: int = 0
    while i < n:
        c: str = text[i]
        if c == '\r':
            if i + 1 < n and text[i + 1] == '\n':
                i = i + 1
            lines.append(text[start:i + 1])
            i = i + 1
            start = i
        elif c == '\n' or c == '\x0b' or c == '\x0c' or (c == '\x1c') or (c == '\x1d') or (c == '\x1e'):
            lines.append(text[start:i + 1])
            i = i + 1
            start = i
        else:
            i = i + 1
    if start < n:
        lines.append(text[start:])
    return lines
def _k00m30_type_rank(x: object) -> str:
    """CPython _safe_key 里的 str(type(obj))：mixed 键排序的第一关键字。"""
    if isinstance(x, bool):
        return "<class 'bool'>"
    if isinstance(x, int):
        return "<class 'int'>"
    if isinstance(x, float):
        return "<class 'float'>"
    if isinstance(x, str):
        return "<class 'str'>"
    if isinstance(x, bytes):
        return "<class 'bytes'>"
    if isinstance(x, list):
        return "<class 'list'>"
    if isinstance(x, tuple):
        return "<class 'tuple'>"
    if isinstance(x, dict):
        return "<class 'dict'>"
    if isinstance(x, set):
        return "<class 'set'>"
    if x is None:
        return "<class 'NoneType'>"
    return "<class 'object'>"
def _k00m30_safe_lt(a: object, b: object) -> bool:
    """可比就比较；不可比（混类型）按 (类型名, repr) 排（CPython 的 Py2 式兜底）。"""
    try:
        if a < b:
            return True
        if b < a:
            return False
    except TypeError:
        pass
    ra: str = _k00m30_type_rank(a)
    rb: str = _k00m30_type_rank(b)
    if ra != rb:
        return ra < rb
    return repr(a) < repr(b)
def _k00m30_merge_sort(items: list[object]) -> list[object]:
    """稳定归并排序（不依赖 sorted() 的 unknown 比较路径）。"""
    n: int = len(items)
    if n <= 1:
        return items
    mid: int = n // 2
    left: list[object] = _k00m30_merge_sort(items[:mid])
    right: list[object] = _k00m30_merge_sort(items[mid:])
    out: list[object] = []
    i: int = 0
    j: int = 0
    while i < len(left) and j < len(right):
        if _k00m30_safe_lt(right[j], left[i]):
            out.append(right[j])
            j = j + 1
        else:
            out.append(left[i])
            i = i + 1
    while i < len(left):
        out.append(left[i])
        i = i + 1
    while j < len(right):
        out.append(right[j])
        j = j + 1
    return out
def _k00m30_items_of(obj: object) -> list[object]:
    """unknown 容器的元素列表（list/tuple/set 都支持 for 迭代）。"""
    items: list[object] = []
    for x in obj:
        items.append(x)
    return items
def _k00m30_pairs_of(obj: object) -> list[object]:
    """unknown dict 的 (key, value) 对列表（按插入顺序）。"""
    return __pa_any_items(obj)
def _k00m30_sorted_items(items: list[object]) -> list[object]:
    return _k00m30_merge_sort(items)
def _k00m30_safe_repr(obj: object, level: int) -> str:
    """CPython _safe_repr 的单行口径（sort_dicts / set 排序 / 深度截断）。"""
    if isinstance(obj, dict):
        pairs: list[object] = _k00m30_pairs_of(obj)
        if len(pairs) == 0:
            return '{}'
        if _k00m30_DEPTH > 0 and level >= _k00m30_DEPTH:
            return '{...}'
        if _k00m30_SORT and len(pairs) > 1:
            pairs = _k00m30_sorted_by_key(pairs)
        parts: list[str] = ['{']
        i: int = 0
        for p in pairs:
            if i > 0:
                parts.append(', ')
            parts.append(_k00m30_safe_repr(p[0], level + 1))
            parts.append(': ')
            parts.append(_k00m30_safe_repr(p[1], level + 1))
            i = i + 1
        parts.append('}')
        return ''.join(parts)
    if isinstance(obj, list):
        items: list[object] = _k00m30_items_of(obj)
        if len(items) == 0:
            return '[]'
        if _k00m30_DEPTH > 0 and level >= _k00m30_DEPTH:
            return '[...]'
        lparts: list[str] = ['[']
        i = 0
        for x in items:
            if i > 0:
                lparts.append(', ')
            lparts.append(_k00m30_safe_repr(x, level + 1))
            i = i + 1
        lparts.append(']')
        return ''.join(lparts)
    if isinstance(obj, tuple):
        items = _k00m30_items_of(obj)
        if len(items) == 0:
            return '()'
        if _k00m30_DEPTH > 0 and level >= _k00m30_DEPTH:
            return '(...)'
        tparts: list[str] = ['(']
        i = 0
        for x in items:
            if i > 0:
                tparts.append(', ')
            tparts.append(_k00m30_safe_repr(x, level + 1))
            i = i + 1
        if len(items) == 1:
            tparts.append(',')
        tparts.append(')')
        return ''.join(tparts)
    if isinstance(obj, set):
        items = _k00m30_items_of(obj)
        if len(items) == 0:
            return 'set()'
        items = _k00m30_sorted_items(items)
        sparts: list[str] = ['{']
        i = 0
        for x in items:
            if i > 0:
                sparts.append(', ')
            sparts.append(_k00m30_safe_repr(x, level))
            i = i + 1
        sparts.append('}')
        return ''.join(sparts)
    return repr(obj)
def _k00m30_sorted_by_key(pairs: list[object]) -> list[object]:
    """按 p[0] 稳定排序的键值对（归并排序，混类型走 _safe_lt 兜底）。"""
    n: int = len(pairs)
    if n <= 1:
        return pairs
    mid: int = n // 2
    left: list[object] = _k00m30_sorted_by_key(pairs[:mid])
    right: list[object] = _k00m30_sorted_by_key(pairs[mid:])
    out: list[object] = []
    i: int = 0
    j: int = 0
    while i < len(left) and j < len(right):
        if _k00m30_safe_lt(right[j][0], left[i][0]):
            out.append(right[j])
            j = j + 1
        else:
            out.append(left[i])
            i = i + 1
    while i < len(left):
        out.append(left[i])
        i = i + 1
    while j < len(right):
        out.append(right[j])
        j = j + 1
    return out
def _k00m30_format(obj: object, indent: int, allowance: int, level: int) -> str:
    """单行 repr 放得下就用它，否则按容器类型断行（CPython 口径）。"""
    rep: str = _k00m30_safe_repr(obj, level)
    if len(rep) <= _k00m30_W - indent - allowance:
        return rep
    if isinstance(obj, dict):
        return _k00m30_dict_text(obj, indent, allowance, level + 1)
    if isinstance(obj, list):
        return _k00m30_seq_text(obj, '[', ']', indent, allowance + 1, level + 1)
    if isinstance(obj, tuple):
        items: list[object] = _k00m30_items_of(obj)
        if len(items) == 1:
            return _k00m30_seq_items_text(items, '(', ',)', indent, allowance + 2, level + 1)
        return _k00m30_seq_text(obj, '(', ')', indent, allowance + 1, level + 1)
    if isinstance(obj, set):
        return _k00m30_set_text(obj, indent, allowance + 1, level + 1)
    if isinstance(obj, str):
        return _k00m30_str_text(obj, indent, allowance, level + 1)
    return rep
def _k00m30_dict_text(obj: object, indent: int, allowance: int, level: int) -> str:
    """dict 的断行排版：每行一个 key: value，续行缩进 indent+IPL。"""
    parts: list[str] = ['{']
    if _k00m30_IPL > 1:
        parts.append(_k00m30_spaces(_k00m30_IPL - 1))
    pairs: list[object] = _k00m30_pairs_of(obj)
    if len(pairs) > 1 and _k00m30_SORT:
        pairs = _k00m30_sorted_by_key(pairs)
    if len(pairs) > 0:
        parts.append(_k00m30_dict_items_text(pairs, indent, allowance + 1, level))
    parts.append('}')
    return ''.join(parts)
def _k00m30_dict_items_text(pairs: list[object], indent: int, allowance: int, level: int) -> str:
    indent2: int = indent + _k00m30_IPL
    delimnl: str = ',\n' + _k00m30_spaces(indent2)
    parts: list[str] = []
    last_index: int = len(pairs) - 1
    i: int = 0
    while i <= last_index:
        p: object = pairs[i]
        last: bool = i == last_index
        krepr: str = _k00m30_safe_repr(p[0], level)
        parts.append(krepr)
        parts.append(': ')
        parts.append(_k00m30_format(p[1], indent2 + len(krepr) + 2, allowance if last else 1, level))
        if not last:
            parts.append(delimnl)
        i = i + 1
    return ''.join(parts)
def _k00m30_set_text(obj: object, indent: int, allowance: int, level: int) -> str:
    items: list[object] = _k00m30_items_of(obj)
    if len(items) == 0:
        return repr(obj)
    items = _k00m30_sorted_items(items)
    return _k00m30_seq_items_text(items, '{', '}', indent, allowance, level)
def _k00m30_seq_text(obj: object, opener: str, closer: str, indent: int, allowance: int, level: int) -> str:
    items: list[object] = _k00m30_items_of(obj)
    return _k00m30_seq_items_text(items, opener, closer, indent, allowance, level)
def _k00m30_seq_items_text(items: list[object], opener: str, closer: str, indent: int, allowance: int, level: int) -> str:
    parts: list[str] = [opener]
    if _k00m30_IPL > 1:
        parts.append(_k00m30_spaces(_k00m30_IPL - 1))
    indent2: int = indent + _k00m30_IPL
    delimnl: str = ',\n' + _k00m30_spaces(indent2)
    delim: str = ''
    n: int = len(items)
    if n == 0:
        parts.append(closer)
        return ''.join(parts)
    width: int = _k00m30_W - indent2 + 1
    max_width: int = width
    i: int = 0
    last: bool = False
    while not last:
        ent: object = items[i]
        i = i + 1
        if i >= n:
            last = True
            width = width - allowance
            max_width = max_width - allowance
        if _k00m30_COMPACT:
            rep: str = _k00m30_safe_repr(ent, level)
            w: int = len(rep) + 2
            if width < w:
                width = max_width
                if delim != '':
                    delim = delimnl
            if width >= w:
                width = width - w
                parts.append(delim)
                delim = ', '
                parts.append(rep)
                continue
        parts.append(delim)
        delim = delimnl
        parts.append(_k00m30_format(ent, indent2, allowance if last else 1, level))
    parts.append(closer)
    return ''.join(parts)
def _k00m30_parts(line: str) -> list[str]:
    """CPython re.findall(r'\\S*\\s*', line) 的等价切分（末尾带空串）。"""
    parts: list[str] = []
    n: int = len(line)
    i: int = 0
    while i < n:
        j: int = i
        while j < n and (not _k00m30_is_space(line[j])):
            j = j + 1
        while j < n and _k00m30_is_space(line[j]):
            j = j + 1
        parts.append(line[i:j])
        i = j
    parts.append('')
    return parts
def _k00m30_str_text(s: str, indent: int, allowance: int, level: int) -> str:
    """长字符串折行（CPython _pprint_str 口径）。"""
    if len(s) == 0:
        return repr(s)
    chunks: list[str] = []
    lines: list[str] = _k00m30_splitlines_keepends(s)
    if level == 1:
        indent = indent + 1
        allowance = allowance + 1
    max_width: int = _k00m30_W - indent
    max_width1: int = max_width
    rep: str = repr(s)
    i: int = 0
    while i < len(lines):
        line: str = lines[i]
        rep = repr(line)
        if i == len(lines) - 1:
            max_width1 = max_width1 - allowance
        if len(rep) <= max_width1:
            chunks.append(rep)
        else:
            parts: list[str] = _k00m30_parts(line)
            if len(parts) > 0 and parts[len(parts) - 1] == '':
                parts.pop()
            max_width2: int = max_width
            current: str = ''
            j: int = 0
            while j < len(parts):
                part: str = parts[j]
                candidate: str = current + part
                if j == len(parts) - 1 and i == len(lines) - 1:
                    max_width2 = max_width2 - allowance
                if len(repr(candidate)) > max_width2:
                    if current != '':
                        chunks.append(repr(current))
                    current = part
                else:
                    current = candidate
                j = j + 1
            if current != '':
                chunks.append(repr(current))
        i = i + 1
    if len(chunks) == 1:
        return rep
    sep: str = '\n' + _k00m30_spaces(indent)
    body: str = sep.join(chunks)
    if level == 1:
        return '(' + body + ')'
    return body
def _k00m30_setup(indent: int, width: int, depth: int, compact: bool, sort_dicts: bool) -> None:
    if indent < 0:
        raise ValueError('indent must be >= 0')
    if depth != -1 and depth <= 0:
        raise ValueError('depth must be > 0')
    if width == 0:
        raise ValueError('width must be != 0')
    global _W, _IPL, _DEPTH, _COMPACT, _SORT
    _k00m30_W = width
    _k00m30_IPL = indent
    _k00m30_DEPTH = depth
    _k00m30_COMPACT = compact
    _k00m30_SORT = sort_dicts
def k00m30_pformat(obj: object, indent: int=1, width: int=80, depth: int=-1, compact: bool=False, sort_dicts: bool=True) -> str:
    """把 obj 格式化成字符串（参数口径见模块头）。"""
    _k00m30_setup(indent, width, depth, compact, sort_dicts)
    return _k00m30_format(obj, 0, 0, 0)
def k00m30_pprint(obj: object, indent: int=1, width: int=80, depth: int=-1, compact: bool=False, sort_dicts: bool=True) -> None:
    """pformat 之后写到标准输出（带换行）。"""
    print(k00m30_pformat(obj, indent, width, depth, compact, sort_dicts))
class k00m30_PrettyPrinter:
    """CPython PrettyPrinter 的子集（无 stream 参数：pa 侧直接写 stdout）。"""
    indent: int
    width: int
    depth: int
    compact: bool
    sort_dicts: bool

    def __init__(self, indent: int=1, width: int=80, depth: int=-1, compact: bool=False, sort_dicts: bool=True) -> None:
        _k00m30_setup(indent, width, depth, compact, sort_dicts)
        self.indent = indent
        self.width = width
        self.depth = depth
        self.compact = compact
        self.sort_dicts = sort_dicts

    def pformat(self, obj: object) -> str:
        return k00m30_pformat(obj, self.indent, self.width, self.depth, self.compact, self.sort_dicts)

    def pprint(self, obj: object) -> None:
        print(self.pformat(obj))

_k00m31_POLL = 0.001
class k00m31_Empty(Exception):
    """队列为空（get_nowait / get(timeout=...)）。"""
class k00m31_Full(Exception):
    """队列已满（put_nowait / put(timeout=...)，仅 maxsize>0）。"""
class k00m31_Queue:
    """FIFO 队列。"""
    maxsize: int
    _items: list[unknown]
    _head: int
    _unfinished: int

    def __init__(self, maxsize: int=0) -> None:
        self.maxsize = maxsize
        self._items = []
        self._head = 0
        self._unfinished = 0

    def qsize(self) -> int:
        return len(self._items) - self._head

    def empty(self) -> bool:
        return self.qsize() == 0

    def full(self) -> bool:
        if self.maxsize <= 0:
            return False
        return self.qsize() >= self.maxsize

    def _enqueue(self, item: unknown) -> None:
        self._items.append(item)

    def _dequeue(self) -> unknown:
        item = self._items[self._head]
        self._head = self._head + 1
        if self._head > 64 and self._head * 2 > len(self._items):
            keep: list[unknown] = []
            i = self._head
            while i < len(self._items):
                keep.append(self._items[i])
                i += 1
            self._items = keep
            self._head = 0
        return item

    def put(self, item: unknown, block: bool=True, timeout: float=-1.0) -> None:
        if not block:
            if self.full():
                raise k00m31_Full
            self._enqueue(item)
            self._unfinished = self._unfinished + 1
            return
        if timeout < 0.0:
            while self.full():
                time.sleep(_k00m31_POLL)
        else:
            end = time.monotonic() + timeout
            while self.full():
                if time.monotonic() >= end:
                    raise k00m31_Full
                time.sleep(_k00m31_POLL)
        self._enqueue(item)
        self._unfinished = self._unfinished + 1

    def put_nowait(self, item: unknown) -> None:
        self.put(item, False, -1.0)

    def get(self, block: bool=True, timeout: float=-1.0) -> unknown:
        if not block:
            if self.empty():
                raise k00m31_Empty
            return self._dequeue()
        if timeout < 0.0:
            while self.empty():
                time.sleep(_k00m31_POLL)
        else:
            end = time.monotonic() + timeout
            while self.empty():
                if time.monotonic() >= end:
                    raise k00m31_Empty
                time.sleep(_k00m31_POLL)
        return self._dequeue()

    def get_nowait(self) -> unknown:
        return self.get(False, -1.0)

    def task_done(self) -> None:
        if self._unfinished <= 0:
            raise ValueError('task_done() called too many times')
        self._unfinished = self._unfinished - 1

    def join(self) -> None:
        while self._unfinished > 0:
            time.sleep(_k00m31_POLL)
class k00m31_LifoQueue(k00m31_Queue):
    """后进先出队列（栈）。"""

    def _enqueue(self, item: unknown) -> None:
        self._items.append(item)

    def _dequeue(self) -> unknown:
        item = self._items.pop()
        self._head = 0
        return item

    def qsize(self) -> int:
        return len(self._items)

    def empty(self) -> bool:
        return len(self._items) == 0
class k00m31_PriorityQueue(k00m31_Queue):
    """优先级队列（heapq 最小堆）。"""

    def _enqueue(self, item: unknown) -> None:
        heapq.heappush(self._items, item)

    def _dequeue(self) -> unknown:
        item = heapq.heappop(self._items)
        self._head = 0
        return item

    def qsize(self) -> int:
        return len(self._items)

    def empty(self) -> bool:
        return len(self._items) == 0
class k00m31_SimpleQueue:
    """无上限、无 task_done 的简单 FIFO（同 CPython queue.SimpleQueue 面）。"""
    _items: list[unknown]
    _head: int

    def __init__(self) -> None:
        self._items = []
        self._head = 0

    def qsize(self) -> int:
        return len(self._items) - self._head

    def empty(self) -> bool:
        return self.qsize() == 0

    def put(self, item: unknown, block: bool=True, timeout: float=-1.0) -> None:
        self._items.append(item)

    def put_nowait(self, item: unknown) -> None:
        self._items.append(item)

    def get(self, block: bool=True, timeout: float=-1.0) -> unknown:
        while self.empty():
            time.sleep(_k00m31_POLL)
        item = self._items[self._head]
        self._head = self._head + 1
        return item

    def get_nowait(self) -> unknown:
        if self.empty():
            raise k00m31_Empty
        item = self._items[self._head]
        self._head = self._head + 1
        return item

_k00m32_HEX = '0123456789abcdef'
_k00m32_DEFAULT_BYTES = 32
def k00m32_token_bytes(nbytes: int=-1) -> bytes:
    """返回 nbytes 个随机字节（默认 32）。"""
    n = nbytes
    if n < 0:
        n = _k00m32_DEFAULT_BYTES
    out: list[int] = []
    i = 0
    while i < n:
        out.append(random.getrandbits(8))
        i += 1
    return bytes(out)
def k00m32_token_hex(nbytes: int=-1) -> str:
    """返回 2*nbytes 个十六进制字符（默认 64）。"""
    data = k00m32_token_bytes(nbytes)
    out: list[str] = []
    for b in data:
        out.append(_k00m32_HEX[b >> 4])
        out.append(_k00m32_HEX[b & 15])
    return ''.join(out)
def k00m32_token_urlsafe(nbytes: int=-1) -> str:
    """返回 URL 安全的 base64 文本（去掉 = 填充）。"""
    data = k00m32_token_bytes(nbytes)
    text = base64.urlsafe_b64encode(data).decode('ascii')
    n = len(text)
    while n > 0:
        if text[n - 1] == '=':
            n -= 1
        else:
            break
    return text[:n]
def k00m32_randbits(k: int) -> int:
    """返回 k 个随机比特组成的 int（k <= 63 时非负）。"""
    if k < 0:
        raise ValueError('number of bits must be non-negative')
    if k == 0:
        return 0
    value = 0
    remaining = k
    while remaining > 0:
        take = 8
        if remaining < 8:
            take = remaining
        value = value * 256 + random.getrandbits(take)
        remaining -= take
    return value
def k00m32_randbelow(n: int) -> int:
    """返回 [0, n) 的随机 int（拒绝采样，无模偏差）。"""
    if n <= 0:
        raise ValueError('Upper bound must be positive.')
    k = n.bit_length()
    r = k00m32_randbits(k)
    while r >= n:
        r = k00m32_randbits(k)
    return r
def _k00m32_choice_list(seq: list[unknown]) -> unknown:
    n = len(seq)
    if n == 0:
        raise IndexError('Cannot choose from an empty sequence')
    return seq[k00m32_randbelow(n)]
def _k00m32_choice_str(seq: str) -> str:
    n = len(seq)
    if n == 0:
        raise IndexError('Cannot choose from an empty sequence')
    return seq[k00m32_randbelow(n)]
def k00m32_choice(seq: unknown) -> unknown:
    """从非空序列（list/tuple/str）里等概率取一个元素。"""
    if isinstance(seq, str):
        return _k00m32_choice_str(seq)
    return _k00m32_choice_list(seq)
def _k00m32_str_bytes(s: str) -> bytes:
    return s.encode()
def _k00m32_bytes_id(b: bytes) -> bytes:
    return b
def _k00m32_digest_bytes(x: unknown, what: str) -> bytes:
    if isinstance(x, bytes):
        return _k00m32_bytes_id(x)
    if isinstance(x, str):
        return _k00m32_str_bytes(x)
    raise TypeError(what + ' must be bytes or str')
def k00m32_compare_digest(a: unknown, b: unknown) -> bool:
    """恒定时间比较两个 str/bytes（长度不同直接 False）。

    pa 的 bytes 与 str 共用运行期表示，unknown 实参上传进来分不出类型，
    所以 CPython 的「str/bytes 混比抛 TypeError」不复刻；同类型输入
    （含任意字节值的 bytes）比较结果一致。
    """
    left = _k00m32_digest_bytes(a, 'a')
    right = _k00m32_digest_bytes(b, 'b')
    if len(left) != len(right):
        return False
    diff = 0
    i = 0
    while i < len(left):
        diff = diff | left[i] ^ right[i]
        i += 1
    return diff == 0

def _k00m33_is_safe(c: str) -> bool:
    if c >= 'a' and c <= 'z':
        return True
    if c >= 'A' and c <= 'Z':
        return True
    if c >= '0' and c <= '9':
        return True
    return c == '_' or c == '@' or c == '%' or (c == '+') or (c == '=') or (c == ':') or (c == ',') or (c == '.') or (c == '/') or (c == '-')
def k00m33_quote(s: str) -> str:
    """按 CPython shlex.quote 的规则给单个词加 shell 引号。

    缓冲用 list[str] + join：原先逐字符 `out = out + s[i]` 是 O(n) 次分配
    的二次曲线（n=100k 时约 0.19s）。
    """
    if s == '':
        return "''"
    n: int = len(s)
    safe: bool = True
    i: int = 0
    while i < n:
        if not _k00m33_is_safe(s[i]):
            safe = False
            break
        i += 1
    if safe:
        return s
    parts: list[str] = ["'"]
    i = 0
    while i < n:
        c: str = s[i]
        if c == "'":
            parts.append("'" + chr(34) + "'" + chr(34) + "'")
        else:
            parts.append(c)
        i += 1
    parts.append("'")
    return ''.join(parts)
def k00m33_join(parts: list[str]) -> str:
    """把词列表拼成可用 split 还原的 shell 命令行字符串。

    缓冲用 list[str] + join（逐次 `out = out + ...` 是二次曲线）。
    """
    out: list[str] = []
    i: int = 0
    n: int = len(parts)
    while i < n:
        if i > 0:
            out.append(' ')
        out.append(k00m33_quote(parts[i]))
        i += 1
    return ''.join(out)
def k00m33_split(s: str) -> list[str]:
    """按 posix shell 词法切分字符串，返回词列表。"""
    words: list[str] = []
    buf: list[str] = []
    started: bool = False
    i: int = 0
    n: int = len(s)
    while i < n:
        c = s[i]
        if c == ' ' or c == '\t' or c == '\n' or (c == '\r'):
            if started:
                words.append(''.join(buf))
                buf = []
                started = False
            i += 1
            continue
        if c == "'":
            started = True
            i += 1
            closed: bool = False
            while i < n:
                if s[i] == "'":
                    closed = True
                    i += 1
                    break
                buf.append(s[i])
                i += 1
            if not closed:
                raise ValueError('No closing quotation')
            continue
        if c == '"':
            started = True
            i += 1
            closed = False
            while i < n:
                ch = s[i]
                if ch == '"':
                    closed = True
                    i += 1
                    break
                if ch == '\\':
                    if i + 1 < n and (s[i + 1] == '"' or s[i + 1] == '\\'):
                        buf.append(s[i + 1])
                        i += 2
                        continue
                    buf.append('\\')
                    i += 1
                    continue
                buf.append(ch)
                i += 1
            if not closed:
                raise ValueError('No closing quotation')
            continue
        if c == '\\':
            started = True
            if i + 1 >= n:
                raise ValueError('No escaped character')
            buf.append(s[i + 1])
            i += 2
            continue
        buf.append(c)
        started = True
        i += 1
    if started:
        words.append(''.join(buf))
    return words

k00m34_S_IFMT = 61440
k00m34_S_IFDIR = 16384
k00m34_S_IFREG = 32768
k00m34_S_IFLNK = 40960
k00m34_S_IFIFO = 4096
k00m34_S_IFSOCK = 49152
k00m34_S_IRUSR = 256
k00m34_S_IWUSR = 128
k00m34_S_IXUSR = 64
k00m34_S_IRGRP = 32
k00m34_S_IWGRP = 16
k00m34_S_IXGRP = 8
k00m34_S_IROTH = 4
k00m34_S_IWOTH = 2
k00m34_S_IXOTH = 1
def k00m34_S_ISDIR(mode: int) -> bool:
    return mode & k00m34_S_IFMT == k00m34_S_IFDIR
def k00m34_S_ISREG(mode: int) -> bool:
    return mode & k00m34_S_IFMT == k00m34_S_IFREG
def k00m34_S_ISLNK(mode: int) -> bool:
    return mode & k00m34_S_IFMT == k00m34_S_IFLNK
def k00m34_S_ISFIFO(mode: int) -> bool:
    return mode & k00m34_S_IFMT == k00m34_S_IFIFO
def k00m34_S_ISSOCK(mode: int) -> bool:
    return mode & k00m34_S_IFMT == k00m34_S_IFSOCK

class k00m35_StatisticsError(ValueError):
    pass
class k00m35_LinearRegression:
    """linear_regression 的返回值：slope/intercept 两个字段。"""
    slope: float
    intercept: float

    def __init__(self, slope: float, intercept: float) -> None:
        self.slope = slope
        self.intercept = intercept

    def __repr__(self) -> str:
        return 'LinearRegression(slope=' + str(self.slope) + ', intercept=' + str(self.intercept) + ')'
def _k00m35_fmean(data: list[float]) -> float:
    n = len(data)
    if n < 1:
        raise k00m35_StatisticsError('mean requires at least one data point')
    pos_inf = False
    neg_inf = False
    has_nan = False
    for v in data:
        if math.isnan(v):
            has_nan = True
        elif math.isinf(v):
            if v > 0.0:
                pos_inf = True
            else:
                neg_inf = True
    if has_nan:
        return math.nan
    if pos_inf and neg_inf:
        raise ValueError('-inf + inf in fsum')
    if pos_inf:
        return math.inf
    if neg_inf:
        return -math.inf
    return math.fsum(data) / n
def _k00m35_center(data: list[float], mu: object) -> float:
    if mu is None:
        return _k00m35_fmean(data)
    return float(mu)
def _k00m35_ss(data: list[float], mu: object) -> float:
    """sum((x - mu)**2)；mu 为 None 时用 fsum 均值。

    含 nan/inf 时按 CPython _ss 的特殊值分支：mu 省略时返回非有限值的
    和（inf/-inf/nan 的传播），mu 显式给出时返回 (x-mu)**2 的和。
    """
    n = len(data)
    if n < 1:
        return 0.0
    special = 0.0
    has_special = False
    for v in data:
        if math.isnan(v) or math.isinf(v):
            has_special = True
            if mu is None:
                special = special + v
            else:
                d = v - float(mu)
                special = special + d * d
    if has_special:
        return special
    c = _k00m35_center(data, mu)
    devs: list[float] = []
    for v in data:
        d = v - c
        devs.append(d * d)
    return math.fsum(devs)
def _k00m35_sqrtprod(x: float, y: float) -> float:
    """sqrt(x*y)，带溢出/下溢缩放（同 CPython _sqrtprod 的思路）。"""
    h = math.sqrt(x * y)
    if not math.isfinite(h):
        if math.isinf(h) and (not math.isinf(x)) and (not math.isinf(y)):
            scale = math.pow(2.0, -512.0)
            return _k00m35_sqrtprod(scale * x, scale * y) / scale
        return h
    if h == 0.0:
        if x != 0.0 and y != 0.0:
            scale = math.pow(2.0, 537.0)
            return _k00m35_sqrtprod(scale * x, scale * y) / scale
        return h
    d = x * y - h * h
    return h + d / (2.0 * h)
def _k00m35_rank(data: list[float], start: float) -> list[float]:
    """平均并列秩（CPython _rank 的 ties='average' 口径）。

    原实现逐对比较是 O(n^2)；这里对有序副本做两次二分，O(n log n)。
    比较口径不变（< 与 == 都保持原序），并列平均秩公式不变。
    """
    n = len(data)
    s = sorted(data)
    out: list[float] = []
    for i in range(n):
        v = data[i]
        lo: int = 0
        hi: int = n
        while lo < hi:
            mid: int = (lo + hi) // 2
            if s[mid] < v:
                lo = mid + 1
            else:
                hi = mid
        less: int = lo
        lo = less
        hi = n
        while lo < hi:
            mid = (lo + hi) // 2
            if v < s[mid]:
                hi = mid
            else:
                lo = mid + 1
        equal: int = lo - less
        rank: float = start - 1.0 + less + (equal + 1.0) / 2.0
        out.append(rank)
    return out
def k00m35_mean(data: list[float]) -> float:
    """算术平均（float 口径，见模块头的精度说明）。

    特殊值按 CPython 口径：nan 传染；+inf/-inf 单独出现时返回对应 inf；
    两者同时出现返回 nan（CPython mean 用精确和，fmean 走 fsum 会抛
    ValueError，这里两种口径分开实现）。
    """
    n = len(data)
    if n < 1:
        raise k00m35_StatisticsError('mean requires at least one data point')
    pos_inf = False
    neg_inf = False
    has_nan = False
    for v in data:
        if math.isnan(v):
            has_nan = True
        elif math.isinf(v):
            if v > 0.0:
                pos_inf = True
            else:
                neg_inf = True
    if has_nan:
        return math.nan
    if pos_inf and neg_inf:
        return math.nan
    if pos_inf:
        return math.inf
    if neg_inf:
        return -math.inf
    return math.fsum(data) / n
def k00m35_fmean(data: list[float]) -> float:
    """快速浮点平均（等价于 mean 的 float 路径）。"""
    return _k00m35_fmean(data)
def k00m35_geometric_mean(data: list[float]) -> float:
    """几何平均；允许 0（返回 0.0），负数抛 StatisticsError，nan/inf 传染。"""
    n = 0
    found_zero = False
    found_nan = False
    found_inf = False
    logs: list[float] = []
    for v in data:
        n += 1
        if math.isnan(v):
            found_nan = True
        elif math.isinf(v):
            if v > 0.0:
                found_inf = True
            else:
                raise k00m35_StatisticsError('No negative inputs allowed')
        elif v > 0.0:
            logs.append(math.log(v))
        elif v == 0.0:
            found_zero = True
        else:
            raise k00m35_StatisticsError('No negative inputs allowed')
    if n < 1:
        raise k00m35_StatisticsError('Must have a non-empty dataset')
    if found_nan:
        return math.nan
    if found_inf:
        if found_zero:
            return math.nan
        return math.inf
    total = math.fsum(logs)
    if math.isnan(total):
        return math.nan
    if found_zero:
        return 0.0
    return math.exp(total / n)
def k00m35_harmonic_mean(data: list[float]) -> float:
    """调和平均；允许 0（整体返回 0.0），负数抛 StatisticsError。"""
    n = len(data)
    if n < 1:
        raise k00m35_StatisticsError('harmonic_mean requires at least one data point')
    if n == 1:
        x = data[0]
        if x < 0.0:
            raise k00m35_StatisticsError('harmonic mean does not support negative values')
        return x
    inv: list[float] = []
    for v in data:
        if v < 0.0:
            raise k00m35_StatisticsError('harmonic mean does not support negative values')
        if v == 0.0:
            return 0.0
        inv.append(1.0 / v)
    total = math.fsum(inv)
    if total <= 0.0:
        raise k00m35_StatisticsError('Weighted sum must be positive')
    return float(n) / total
def _k00m35_sorted(data: list[float]) -> list[float]:
    if len(data) < 1:
        raise k00m35_StatisticsError('no median for empty data')
    return sorted(data)
def k00m35_median(data: list[float]) -> float:
    xs = _k00m35_sorted(data)
    n = len(xs)
    mid = n // 2
    if n % 2 == 1:
        return xs[mid]
    return (xs[mid - 1] + xs[mid]) / 2.0
def k00m35_median_low(data: list[float]) -> float:
    xs = _k00m35_sorted(data)
    return xs[(len(xs) - 1) // 2]
def k00m35_median_high(data: list[float]) -> float:
    xs = _k00m35_sorted(data)
    return xs[len(xs) // 2]
def k00m35_median_grouped(data: list[float], interval: float=1.0) -> float:
    """分组数据中位数；interval 是组距，默认 1.0。"""
    xs = sorted(data)
    n = len(xs)
    if n == 0:
        raise k00m35_StatisticsError('no median for empty data')
    x = xs[n // 2]
    iv = float(interval)
    xf = float(x)
    i = 0
    while i < n and xs[i] < x:
        i += 1
    j = i
    while j < n and xs[j] == x:
        j += 1
    L = xf - iv / 2.0
    cf = i
    f = j - i
    return L + iv * (n / 2.0 - cf) / f
def k00m35_mode(data: list[int]) -> int:
    """众数：并列时返回最先出现的值（CPython 3.14 口径）。"""
    n = len(data)
    if n == 0:
        raise k00m35_StatisticsError('no mode for empty data')
    best = data[0]
    best_count = 0
    for v in data:
        c = 0
        for w in data:
            if w == v:
                c += 1
        if c > best_count:
            best = v
            best_count = c
    return best
def k00m35_multimode(data: list[int]) -> list[int]:
    """所有众数，按首次出现顺序返回；空数据返回空列表。"""
    n = len(data)
    out: list[int] = []
    if n == 0:
        return out
    values: list[int] = []
    counts: list[int] = []
    for v in data:
        k = 0
        found = -1
        while k < len(values):
            if values[k] == v:
                found = k
                break
            k += 1
        if found < 0:
            values.append(v)
            counts.append(1)
        else:
            counts[found] = counts[found] + 1
    best = 0
    for c in counts:
        if c > best:
            best = c
    k = 0
    while k < len(values):
        if counts[k] == best:
            out.append(values[k])
        k += 1
    return out
def k00m35_pvariance(data: list[float], mu: object=None) -> float:
    """总体方差；可选 mu 参数避免重复求均值。"""
    n = len(data)
    if n < 1:
        raise k00m35_StatisticsError('pvariance requires at least one data point')
    return _k00m35_ss(data, mu) / n
def k00m35_variance(data: list[float], xbar: object=None) -> float:
    """样本方差（n-1 自由度）；可选 xbar 参数。"""
    n = len(data)
    if n < 2:
        raise k00m35_StatisticsError('variance requires at least two data points')
    return _k00m35_ss(data, xbar) / (n - 1)
def k00m35_pstdev(data: list[float], mu: object=None) -> float:
    mss = k00m35_pvariance(data, mu)
    if math.isnan(mss) or math.isinf(mss):
        raise ValueError('inf or nan encountered in data')
    return math.sqrt(mss)
def k00m35_stdev(data: list[float], xbar: object=None) -> float:
    mss = k00m35_variance(data, xbar)
    if math.isnan(mss) or math.isinf(mss):
        raise ValueError('inf or nan encountered in data')
    return math.sqrt(mss)
def k00m35_quantiles(data: list[float], n: int=4, method: str='exclusive') -> list[float]:
    """把数据分成 n 个等概率区间，返回 n-1 个切分点。

    method="exclusive"（默认，样本分位数）/ "inclusive"（总体分位数），
    与 CPython 3.14 同公式（exclusive 的 j 钳制到 1..ld-1）；数据只有
    1 个点时返回 n-1 个该值；空数据抛 StatisticsError；未知 method 抛
    ValueError（CPython 3.14 同口径）。
    """
    if n < 1:
        raise k00m35_StatisticsError('n must be at least 1')
    xs = sorted(data)
    ld = len(xs)
    if ld < 2:
        if ld == 1:
            out1: list[float] = []
            i = 0
            while i < n - 1:
                out1.append(xs[0])
                i += 1
            return out1
        raise k00m35_StatisticsError('must have at least one data point')
    if method == 'inclusive':
        m = ld - 1
        out: list[float] = []
        i = 1
        while i < n:
            j = i * m // n
            delta = i * m - j * n
            out.append((xs[j] * (n - delta) + xs[j + 1] * delta) / n)
            i += 1
        return out
    if method == 'exclusive':
        m = ld + 1
        out2: list[float] = []
        i = 1
        while i < n:
            j = i * m // n
            if j < 1:
                j = 1
            if j > ld - 1:
                j = ld - 1
            delta = i * m - j * n
            out2.append((xs[j - 1] * (n - delta) + xs[j] * delta) / n)
            i += 1
        return out2
    raise ValueError("Unknown method: '" + method + "'")
def k00m35_covariance(x: list[float], y: list[float]) -> float:
    n = len(x)
    if len(y) != n:
        raise k00m35_StatisticsError('covariance requires that both inputs have same number of data points')
    if n < 2:
        raise k00m35_StatisticsError('covariance requires at least two data points')
    xbar = math.fsum(x) / n
    ybar = math.fsum(y) / n
    prods: list[float] = []
    for i in range(n):
        prods.append((x[i] - xbar) * (y[i] - ybar))
    return math.fsum(prods) / (n - 1)
def _k00m35_pearson(x: list[float], y: list[float]) -> float:
    n = len(x)
    xbar = math.fsum(x) / n
    ybar = math.fsum(y) / n
    xs: list[float] = []
    ys: list[float] = []
    for v in x:
        xs.append(v - xbar)
    for v in y:
        ys.append(v - ybar)
    sxy = math.fsum([xs[i] * ys[i] for i in range(n)])
    sxx = math.fsum([xs[i] * xs[i] for i in range(n)])
    syy = math.fsum([ys[i] * ys[i] for i in range(n)])
    den = _k00m35_sqrtprod(sxx, syy)
    if den == 0.0:
        raise k00m35_StatisticsError('at least one of the inputs is constant')
    return sxy / den
def _k00m35_spearman(x: list[float], y: list[float]) -> float:
    n = len(x)
    start = (n - 1) / -2.0
    xs = _k00m35_rank(x, start)
    ys = _k00m35_rank(y, start)
    sxy = math.fsum([xs[i] * ys[i] for i in range(n)])
    sxx = math.fsum([xs[i] * xs[i] for i in range(n)])
    syy = math.fsum([ys[i] * ys[i] for i in range(n)])
    den = _k00m35_sqrtprod(sxx, syy)
    if den == 0.0:
        raise k00m35_StatisticsError('at least one of the inputs is constant')
    return sxy / den
def k00m35_correlation(x: list[float], y: list[float], *, method: str='linear') -> float:
    """Pearson（method="linear"）或 Spearman（method="ranked"）相关系数。"""
    n = len(x)
    if len(y) != n:
        raise k00m35_StatisticsError('correlation requires that both inputs have same number of data points')
    if n < 2:
        raise k00m35_StatisticsError('correlation requires at least two data points')
    if method == 'linear':
        return _k00m35_pearson(x, y)
    if method == 'ranked':
        return _k00m35_spearman(x, y)
    raise ValueError("Unknown method: '" + method + "'")
def k00m35_linear_regression(x: list[float], y: list[float], *, proportional: bool=False) -> k00m35_LinearRegression:
    """最小二乘直线 y = slope*x + intercept。"""
    n = len(x)
    if len(y) != n:
        raise k00m35_StatisticsError('linear regression requires that both inputs have same number of data points')
    if n < 2:
        raise k00m35_StatisticsError('linear regression requires at least two data points')
    if proportional:
        sxy = math.fsum([x[i] * y[i] for i in range(n)]) + 0.0
        sxx = math.fsum([x[i] * x[i] for i in range(n)])
        if sxx == 0.0:
            raise k00m35_StatisticsError('x is constant')
        return k00m35_LinearRegression(sxy / sxx, 0.0)
    xbar = math.fsum(x) / n
    ybar = math.fsum(y) / n
    dx: list[float] = []
    dy: list[float] = []
    for v in x:
        dx.append(v - xbar)
    for v in y:
        dy.append(v - ybar)
    sxy = math.fsum([dx[i] * dy[i] for i in range(n)]) + 0.0
    sxx = math.fsum([dx[i] * dx[i] for i in range(n)])
    if sxx == 0.0:
        raise k00m35_StatisticsError('x is constant')
    slope = sxy / sxx
    intercept = ybar - slope * xbar
    return k00m35_LinearRegression(slope, intercept)

k00m36_ascii_lowercase = 'abcdefghijklmnopqrstuvwxyz'
k00m36_ascii_uppercase = 'ABCDEFGHIJKLMNOPQRSTUVWXYZ'
k00m36_ascii_letters = k00m36_ascii_lowercase + k00m36_ascii_uppercase
k00m36_digits = '0123456789'
k00m36_hexdigits = k00m36_digits + 'abcdef' + 'ABCDEF'
k00m36_octdigits = '01234567'
k00m36_punctuation = '!"#$%&\'()*+,-./:;<=>?@[\\]^_`{|}~'
k00m36_whitespace = ' \t\n\r\x0b\x0c'
k00m36_printable = k00m36_digits + k00m36_ascii_letters + k00m36_punctuation + k00m36_whitespace
def _k00m36_is_id_start(c: str) -> bool:
    """Template 标识符首字符（(?a:[_a-z]) 加 IGNORECASE）。"""
    return c >= 'a' and c <= 'z' or (c >= 'A' and c <= 'Z') or c == '_'
def _k00m36_is_id_char(c: str) -> bool:
    """Template 标识符后续字符（(?a:[_a-z0-9]) 加 IGNORECASE）。"""
    return _k00m36_is_id_start(c) or (c >= '0' and c <= '9')
def _k00m36_splitlines_keepends(text: str) -> list[str]:
    """str.splitlines(True) 的 ASCII 子集（供 ValueError 行列计算）。"""
    lines: list[str] = []
    n: int = len(text)
    i: int = 0
    start: int = 0
    while i < n:
        c: str = text[i]
        if c == '\r':
            if i + 1 < n and text[i + 1] == '\n':
                i = i + 1
            lines.append(text[start:i + 1])
            i = i + 1
            start = i
        elif c == '\n' or c == '\x0b' or c == '\x0c' or (c == '\x1c') or (c == '\x1d') or (c == '\x1e'):
            lines.append(text[start:i + 1])
            i = i + 1
            start = i
        else:
            i = i + 1
    if start < n:
        lines.append(text[start:])
    return lines
def _k00m36_invalid(template: str, pos: int) -> None:
    """按 CPython Template._invalid 的口径报 ValueError（pos 是占位符后的位置）。"""
    lines: list[str] = _k00m36_splitlines_keepends(template[:pos])
    lineno: int = 1
    colno: int = 1
    if len(lines) > 0:
        before: str = ''
        i: int = 0
        while i < len(lines) - 1:
            before = before + lines[i]
            i = i + 1
        colno = pos - len(before)
        lineno = len(lines)
    raise ValueError('Invalid placeholder in string: line ' + str(lineno) + ', col ' + str(colno))
class k00m36_Template:
    """支持 $ 替换的字符串模板（CPython string.Template 子集）。"""
    template: str

    def __init__(self, template: str) -> None:
        self.template = template

    def _invalid_at(self, pos: int) -> None:
        _k00m36_invalid(self.template, pos)

    def substitute(self, mapping: object=None) -> str:
        """替换所有占位符；缺键抛 KeyError(name)，非法占位符抛 ValueError。"""
        return _k00m36_substitute(self, mapping, True)

    def safe_substitute(self, mapping: object=None) -> str:
        """同 substitute，但缺键/非法占位符按原文保留。"""
        return _k00m36_substitute(self, mapping, False)

    def is_valid(self) -> bool:
        """模板里是否没有非法占位符。"""
        text: str = self.template
        n: int = len(text)
        i: int = 0
        while i < n:
            if text[i] != '$':
                i = i + 1
                continue
            if i + 1 < n and text[i + 1] == '$':
                i = i + 2
                continue
            stop: int = _k00m36_placeholder_end(text, i)
            if stop < 0:
                return False
            i = stop
        return True

    def get_identifiers(self) -> list[str]:
        """模板引用的标识符（按首次出现顺序去重）。"""
        text: str = self.template
        n: int = len(text)
        i: int = 0
        ids: list[str] = []
        while i < n:
            if text[i] != '$':
                i = i + 1
                continue
            if i + 1 < n and text[i + 1] == '$':
                i = i + 2
                continue
            stop: int = _k00m36_placeholder_end(text, i)
            if stop < 0:
                i = i + 1
                continue
            name: str = _k00m36_placeholder_name(text, i)
            if name != '' and name not in ids:
                ids.append(name)
            i = stop
        return ids
def _k00m36_placeholder_name(text: str, i: int) -> str:
    """text[i] == "$" 且占位符合法时返回标识符名，否则空串。"""
    n: int = len(text)
    j: int = i + 1
    if j < n and text[j] == '{':
        k: int = j + 1
        start: int = k
        if k < n and _k00m36_is_id_start(text[k]):
            k = k + 1
            while k < n and _k00m36_is_id_char(text[k]):
                k = k + 1
            if k < n and text[k] == '}':
                return text[start:k]
        return ''
    start = j
    if j < n and _k00m36_is_id_start(text[j]):
        k = j + 1
        while k < n and _k00m36_is_id_char(text[k]):
            k = k + 1
        return text[start:k]
    return ''
def _k00m36_placeholder_end(text: str, i: int) -> int:
    """text[i] == "$" 的合法占位符结束位置；非法返回 -1（$$ 返回 i+2）。"""
    n: int = len(text)
    if i + 1 < n and text[i + 1] == '$':
        return i + 2
    j: int = i + 1
    if j < n and text[j] == '{':
        k: int = j + 1
        if k < n and _k00m36_is_id_start(text[k]):
            k = k + 1
            while k < n and _k00m36_is_id_char(text[k]):
                k = k + 1
            if k < n and text[k] == '}':
                return k + 1
        return -1
    if j < n and _k00m36_is_id_start(text[j]):
        k = j + 1
        while k < n and _k00m36_is_id_char(text[k]):
            k = k + 1
        return k
    return -1
def _k00m36_substitute(tpl: k00m36_Template, mapping: object, strict: bool) -> str:
    text: str = tpl.template
    n: int = len(text)
    parts: list[str] = []
    i: int = 0
    pairs: list[object] = []
    if mapping is not None:
        pairs = __pa_any_items(mapping)
    while i < n:
        c: str = text[i]
        if c != '$':
            parts.append(c)
            i = i + 1
            continue
        if i + 1 < n and text[i + 1] == '$':
            parts.append('$')
            i = i + 2
            continue
        name: str = _k00m36_placeholder_name(text, i)
        if name == '':
            if strict:
                tpl._invalid_at(i + 1)
            parts.append('$')
            i = i + 1
            continue
        stop: int = _k00m36_placeholder_end(text, i)
        value: object = None
        found: bool = False
        if mapping is not None:
            for p in pairs:
                if p[0] == name:
                    value = p[1]
                    found = True
                    break
        if found:
            parts.append(str(value))
            i = stop
            continue
        if strict:
            raise KeyError(name)
        parts.append(text[i:stop])
        i = stop
    return ''.join(parts)
def k00m36_capwords(s: str, sep: str=None) -> str:
    """按空白（或 sep）切词，每词 capitalize 后用一个空格（或 sep）连接。"""
    words: list[str] = []
    joiner: str = ' '
    if sep is None:
        words = s.split()
    else:
        words = s.split(sep)
        joiner = sep
    out: str = ''
    first: bool = True
    for w in words:
        if not first:
            out = out + joiner
        out = out + w.capitalize()
        first = False
    return out

class k00m37_error(Exception):
    """struct 的错误（格式错、参数不匹配）。"""
_k00m37_NATIVE_SIZES = {'?': 1, 'b': 1, 'B': 1, 'h': 2, 'H': 2, 'i': 4, 'I': 4, 'l': 8, 'L': 8, 'q': 8, 'Q': 8, 'f': 4, 'd': 8}
_k00m37_STD_SIZES = {'?': 1, 'b': 1, 'B': 1, 'h': 2, 'H': 2, 'i': 4, 'I': 4, 'l': 4, 'L': 4, 'q': 8, 'Q': 8, 'f': 4, 'd': 8}
_k00m37_INT_CODES = 'bBhHiIlLqQ'
_k00m37_SIGNED_CODES = 'bhilq'
class _k00m37_Layout:
    big: bool
    native: bool
    align: bool
    codes: list[str]
    counts: list[int]
    offsets: list[int]
    size: int

    def __init__(self) -> None:
        self.big = False
        self.native = False
        self.align = False
        self.codes = []
        self.counts = []
        self.offsets = []
        self.size = 0
def _k00m37_item_size(code: str, native: bool) -> int:
    if code == 's' or code == 'p' or code == 'c' or (code == 'x') or (code == '?'):
        return 1
    if native:
        if code in _k00m37_NATIVE_SIZES:
            return _k00m37_NATIVE_SIZES[code]
    elif code in _k00m37_STD_SIZES:
        return _k00m37_STD_SIZES[code]
    raise k00m37_error('unknown format code ' + repr(code))
def _k00m37_parse(fmt: str) -> _k00m37_Layout:
    lay = _k00m37_Layout()
    i = 0
    while i < len(fmt):
        ch = fmt[i]
        if ch == ' ' or ch == '\t' or ch == '\n':
            i += 1
            continue
        if ch == '<':
            lay.big = False
            lay.native = False
            lay.align = False
            i += 1
            continue
        if ch == '>':
            lay.big = True
            lay.native = False
            lay.align = False
            i += 1
            continue
        if ch == '!':
            lay.big = True
            lay.native = False
            lay.align = False
            i += 1
            continue
        if ch == '=':
            lay.native = False
            lay.align = False
            lay.big = False
            i += 1
            continue
        if ch == '@':
            lay.native = True
            lay.align = True
            lay.big = False
            i += 1
            continue
        n = 0
        digits = 0
        while i < len(fmt) and fmt[i].isdigit():
            n = n * 10 + int(fmt[i])
            i += 1
            digits += 1
        if digits == 0:
            n = 1
        if i >= len(fmt):
            raise k00m37_error('bad format string')
        code = fmt[i]
        if code not in 'xcbBhHiIlLqQfdcsp?':
            raise k00m37_error('unknown format code ' + repr(code))
        if code in 'sp':
            if n > 1:
                pass
        offset = lay.size
        if lay.align and n == 1:
            sz = _k00m37_item_size(code, lay.native)
            if sz > 1:
                pad = (sz - offset % sz) % sz
                offset = offset + pad
        if code in ('s', 'p', 'c'):
            step = 1
        else:
            step = _k00m37_item_size(code, lay.native)
        if code == 's' or code == 'p':
            offset = lay.size
            step = 1
        lay.codes.append(code)
        lay.counts.append(n)
        lay.offsets.append(offset)
        lay.size = offset + step * n
        i += 1
    return lay
def k00m37_calcsize(fmt: str) -> int:
    """格式串对应的字节数。"""
    return _k00m37_parse(fmt).size
def _k00m37_to_int(x: unknown) -> int:
    return int(x)
def _k00m37_to_float(x: unknown) -> float:
    return float(x)
def _k00m37_str_to_bytes(s: str) -> bytes:
    return s.encode()
def _k00m37_bytes_id(b: bytes) -> bytes:
    return b
def _k00m37_as_bytes(x: unknown) -> bytes:
    if isinstance(x, str):
        return _k00m37_str_to_bytes(x)
    return _k00m37_bytes_id(x)
def _k00m37_d_bits(x: float) -> tuple[int, int]:
    """double -> (高位 32 位, 低位 32 位) 的位模式。"""
    sign = 0
    if math.copysign(1.0, x) < 0.0:
        sign = 1
    v = x
    if sign == 1:
        v = -v
    if v == 0.0:
        return (sign << 31, 0)
    if math.isinf(v):
        return (sign << 31 | 2146435072, 0)
    if math.isnan(v):
        return (sign << 31 | 2146959360, 1)
    m, e = math.frexp(v)
    if e >= -1021:
        expf = e + 1022
        mant = int(m * 9007199254740992.0) - 4503599627370496
        hi = sign << 31 | expf << 20 | mant >> 32
        lo = mant & 4294967295
        return (hi, lo)
    mant = int(math.ldexp(m, e + 1074))
    return (sign << 31, mant & 4294967295)
def _k00m37_bits_d(hi: int, lo: int) -> float:
    """位模式 -> double。"""
    sign = -1.0 if hi & 2147483648 != 0 else 1.0
    expf = hi >> 20 & 2047
    mant = (hi & 1048575) * 4294967296 + lo
    if expf == 2047:
        if mant == 0:
            return sign * math.inf
        return math.nan
    if expf == 0:
        return sign * math.ldexp(mant, -1074)
    return sign * math.ldexp(mant + 4503599627370496, expf - 1075)
def _k00m37_f_bits(x: float) -> int:
    """float -> 32 位单精度位模式（就近舍入）。"""
    sign = 0
    if math.copysign(1.0, x) < 0.0:
        sign = 1
    v = x
    if sign == 1:
        v = -v
    if v == 0.0:
        return sign << 31
    if math.isinf(v):
        return sign << 31 | 2139095040
    if math.isnan(v):
        return sign << 31 | 2143289344
    m, e = math.frexp(v)
    if e > 128:
        return sign << 31 | 2139095040
    if e >= -125:
        y = m * 16777216.0
        mant = int(y)
        if y - float(mant) >= 0.5:
            mant = mant + 1
        if mant >= 16777216:
            mant = mant // 2
            e = e + 1
        expf = e + 126
        if expf >= 255:
            return sign << 31 | 2139095040
        return sign << 31 | expf << 23 | mant - 8388608
    y = math.ldexp(m, e + 149)
    mant = int(y)
    if y - float(mant) >= 0.5:
        mant = mant + 1
    if mant >= 8388608:
        return sign << 31 | 1 << 23 | 0
    return sign << 31 | mant
def _k00m37_bits_f(bits: int) -> float:
    sign = -1.0 if bits & 2147483648 != 0 else 1.0
    expf = bits >> 23 & 255
    mant = bits & 8388607
    if expf == 255:
        if mant == 0:
            return sign * math.inf
        return math.nan
    if expf == 0:
        return sign * math.ldexp(mant, -149)
    return sign * math.ldexp(mant + 8388608, expf - 150)
def _k00m37_bytes_of(v: int, n: int, big: bool) -> list[int]:
    out: list[int] = []
    i = 0
    if big:
        while i < n:
            shift = 8 * (n - 1 - i)
            out.append(v >> shift & 255)
            i += 1
    else:
        while i < n:
            out.append(v >> 8 * i & 255)
            i += 1
    return out
def _k00m37_read_uint(data: bytes, off: int, n: int, big: bool) -> int:
    v = 0
    i = 0
    if big:
        while i < n:
            v = v << 8 | data[off + i]
            i += 1
    else:
        i = n - 1
        while i >= 0:
            v = v << 8 | data[off + i]
            i -= 1
    return v
def _k00m37_read_int(data: bytes, off: int, n: int, big: bool) -> int:
    v = _k00m37_read_uint(data, off, n, big)
    if n == 8:
        return v
    if n == 1 and v & 128 != 0:
        return v - 256
    if n == 2 and v & 32768 != 0:
        return v - 65536
    if n == 4 and v & 2147483648 != 0:
        return v - 4294967296
    return v
def _k00m37_pad_to(buf: list[int], off: int) -> None:
    while len(buf) < off:
        buf.append(0)
def k00m37_pack(fmt: str, *args) -> bytes:
    """按格式串打包成 bytes。"""
    lay = _k00m37_parse(fmt)
    buf: list[int] = []
    argi = 0
    total = len(args)
    for k in range(len(lay.codes)):
        code = lay.codes[k]
        count = lay.counts[k]
        off = lay.offsets[k]
        _k00m37_pad_to(buf, off)
        if code in 'bBhHiIlLqQ':
            if argi + count > total:
                raise k00m37_error('pack expected more items for format')
            j = 0
            while j < count:
                v = _k00m37_to_int(args[argi])
                argi += 1
                size = _k00m37_item_size(code, lay.native)
                buf.extend(_k00m37_bytes_of(v, size, lay.big))
                j += 1
        elif code == 'f':
            if argi + count > total:
                raise k00m37_error('pack expected more items for format')
            j = 0
            while j < count:
                bits = _k00m37_f_bits(_k00m37_to_float(args[argi]))
                argi += 1
                buf.extend(_k00m37_bytes_of(bits, 4, lay.big))
                j += 1
        elif code == 'd':
            if argi + count > total:
                raise k00m37_error('pack expected more items for format')
            j = 0
            while j < count:
                hi, lo = _k00m37_d_bits(_k00m37_to_float(args[argi]))
                argi += 1
                hi_b = _k00m37_bytes_of(hi, 4, lay.big)
                lo_b = _k00m37_bytes_of(lo, 4, lay.big)
                if lay.big:
                    buf.extend(hi_b)
                    buf.extend(lo_b)
                else:
                    buf.extend(lo_b)
                    buf.extend(hi_b)
                j += 1
        elif code == '?':
            j = 0
            while j < count:
                v = _k00m37_to_int(args[argi])
                argi += 1
                if v != 0:
                    buf.append(1)
                else:
                    buf.append(0)
                j += 1
        elif code == 'c':
            j = 0
            while j < count:
                raw = _k00m37_as_bytes(args[argi])
                argi += 1
                if len(raw) == 0:
                    buf.append(0)
                else:
                    buf.append(raw[0])
                j += 1
        elif code == 's':
            raw = _k00m37_as_bytes(args[argi])
            argi += 1
            i = 0
            while i < count:
                if i < len(raw):
                    buf.append(raw[i])
                else:
                    buf.append(0)
                i += 1
        elif code == 'p':
            raw = _k00m37_as_bytes(args[argi])
            argi += 1
            limit = count - 1
            n = len(raw)
            if n > limit:
                n = limit
            buf.append(n)
            i = 0
            while i < limit:
                if i < n:
                    buf.append(raw[i])
                else:
                    buf.append(0)
                i += 1
        elif code == 'x':
            i = 0
            while i < count:
                buf.append(0)
                i += 1
        _k00m37_pad_to(buf, off + _k00m37_item_size(code, lay.native) * count)
    if argi < total:
        raise k00m37_error('pack expected fewer items for format')
    _k00m37_pad_to(buf, lay.size)
    return bytes(buf)
def _k00m37_unpack_at(fmt: str, data: bytes, offset: int) -> tuple[unknown, ...]:
    lay = _k00m37_parse(fmt)
    if offset + lay.size > len(data):
        raise k00m37_error('unpack requires a buffer of ' + str(lay.size) + ' bytes')
    vals: list[unknown] = []
    for k in range(len(lay.codes)):
        code = lay.codes[k]
        count = lay.counts[k]
        off = offset + lay.offsets[k]
        size = _k00m37_item_size(code, lay.native)
        if code in 'bBhHiIlLqQ':
            j = 0
            while j < count:
                p = off + j * size
                if code in _k00m37_SIGNED_CODES:
                    vals.append(_k00m37_read_int(data, p, size, lay.big))
                else:
                    vals.append(_k00m37_read_uint(data, p, size, lay.big))
                j += 1
        elif code == 'f':
            j = 0
            while j < count:
                p = off + j * 4
                bits = _k00m37_read_uint(data, p, 4, lay.big)
                vals.append(_k00m37_bits_f(bits))
                j += 1
        elif code == 'd':
            hi = _k00m37_read_uint(data, off, 4, lay.big)
            lo = _k00m37_read_uint(data, off + 4, 4, lay.big)
            if not lay.big:
                hi = _k00m37_read_uint(data, off + 4, 4, False)
                lo = _k00m37_read_uint(data, off, 4, False)
            vals.append(_k00m37_bits_d(hi, lo))
        elif code == '?':
            j = 0
            while j < count:
                vals.append(data[off + j] != 0)
                j += 1
        elif code == 'c':
            raw = data[off:off + count]
            vals.append(raw)
        elif code == 's':
            vals.append(data[off:off + count])
        elif code == 'p':
            n = data[off]
            if n > count - 1:
                n = count - 1
            vals.append(data[off + 1:off + 1 + n])
        elif code == 'x':
            pass
    return tuple(vals)
def k00m37_unpack(fmt: str, data: bytes) -> tuple[unknown, ...]:
    """按格式串解包 bytes，返回元组。"""
    return _k00m37_unpack_at(fmt, data, 0)
def k00m37_unpack_from(fmt: str, data: bytes, offset: int=0) -> tuple[unknown, ...]:
    """从 offset 开始解包。"""
    return _k00m37_unpack_at(fmt, data, offset)
def k00m37_iter_unpack(fmt: str, data: bytes) -> list[tuple[unknown, ...]]:
    """按记录大小逐条解包，返回元组列表（CPython 是迭代器）。"""
    lay = _k00m37_parse(fmt)
    if lay.size <= 0:
        raise k00m37_error('iter_unpack requires a positive record size')
    out: list[tuple[unknown, ...]] = []
    if len(data) % lay.size != 0:
        raise k00m37_error('iter_unpack requires a buffer of multiple of ' + str(lay.size))
    off = 0
    while off + lay.size <= len(data):
        out.append(_k00m37_unpack_at(fmt, data, off))
        off = off + lay.size
    return out

_k00m38_WHITESPACE = ' \t\n\x0b\x0c\r'
def _k00m38_is_space(c: str) -> bool:
    return c == ' ' or c == '\t' or c == '\n' or (c == '\x0b') or (c == '\x0c') or (c == '\r')
def _k00m38_is_letter(c: str) -> bool:
    """CPython wordsep_re 的 letter（[^\\d\\W] 的 ASCII 等价类）。"""
    return c >= 'a' and c <= 'z' or (c >= 'A' and c <= 'Z') or c == '_'
def _k00m38_is_word(c: str) -> bool:
    """ASCII 词字符 [A-Za-z0-9_]。"""
    return _k00m38_is_letter(c) or (c >= '0' and c <= '9')
def _k00m38_is_wp(c: str) -> bool:
    """CPython wordsep_re 的 word_punct：词字符 + ! " ' & . , ?"""
    if _k00m38_is_word(c):
        return True
    return c == '!' or c == '"' or c == "'" or (c == '&') or (c == '.') or (c == ',') or (c == '?')
def _k00m38_emdash_at(text: str, i: int) -> bool:
    """text[i] 起是否是「词间 em-dash」：-{2,} 且后面跟词字符。"""
    n: int = len(text)
    if i >= n or text[i] != '-':
        return False
    j: int = i
    while j < n and text[j] == '-':
        j = j + 1
    if j - i < 2 or j >= n:
        return False
    return _k00m38_is_word(text[j])
def _k00m38_hyph_behind(text: str, j: int) -> bool:
    """连字符（下标 j）前是否符合 (?<=lt{2}-) | (?<=lt-lt-)。"""
    if j >= 2 and _k00m38_is_letter(text[j - 2]) and _k00m38_is_letter(text[j - 1]):
        return True
    if j >= 3 and _k00m38_is_letter(text[j - 3]) and (text[j - 2] == '-') and _k00m38_is_letter(text[j - 1]):
        return True
    return False
def _k00m38_hyph_ahead(text: str, k: int) -> bool:
    """连字符后是否符合 (?=lt -? lt)，k 指向连字符后的第一个字符。"""
    n: int = len(text)
    if k >= n or not _k00m38_is_letter(text[k]):
        return False
    if k + 1 >= n:
        return False
    if _k00m38_is_letter(text[k + 1]):
        return True
    if text[k + 1] == '-' and k + 2 < n and _k00m38_is_letter(text[k + 2]):
        return True
    return False
def _k00m38_split_hyph(text: str) -> list[str]:
    """break_on_hyphens=True 的切块：CPython 3.14 wordsep_re 的等价扫描。

    chunk 要么是空白段，要么是「词」段；连字符断点把连字符留在前一段末尾，
    em-dash（词间 -- 以上）自成一段。
    """
    chunks: list[str] = []
    n: int = len(text)
    i: int = 0
    while i < n:
        c: str = text[i]
        if c == ' ' or c == '\t' or c == '\n' or (c == '\x0b') or (c == '\x0c') or (c == '\r'):
            j: int = i + 1
            while j < n:
                d: str = text[j]
                if not (d == ' ' or d == '\t' or d == '\n' or (d == '\x0b') or (d == '\x0c') or (d == '\r')):
                    break
                j = j + 1
            chunks.append(text[i:j])
            i = j
            continue
        if c == '-' and i > 0 and _k00m38_is_wp(text[i - 1]) and _k00m38_emdash_at(text, i):
            j = i
            while j < n and text[j] == '-':
                j = j + 1
            chunks.append(text[i:j])
            i = j
            continue
        j = i + 1
        end: int = n
        while j < n:
            ch: str = text[j]
            if ch == '-' and _k00m38_hyph_behind(text, j) and _k00m38_hyph_ahead(text, j + 1):
                end = j + 1
                break
            if ch == ' ' or ch == '\t' or ch == '\n' or (ch == '\x0b') or (ch == '\x0c') or (ch == '\r'):
                end = j
                break
            if ch == '-' and _k00m38_is_wp(text[j - 1]) and _k00m38_emdash_at(text, j):
                end = j
                break
            j = j + 1
        chunks.append(text[i:end])
        i = end
    return chunks
def _k00m38_split_simple(text: str) -> list[str]:
    """break_on_hyphens=False 的切块：只按空白段切。"""
    chunks: list[str] = []
    n: int = len(text)
    i: int = 0
    while i < n:
        j: int = i + 1
        first: str = text[i]
        if first == ' ' or first == '\t' or first == '\n' or (first == '\x0b') or (first == '\x0c') or (first == '\r'):
            while j < n:
                d: str = text[j]
                if not (d == ' ' or d == '\t' or d == '\n' or (d == '\x0b') or (d == '\x0c') or (d == '\r')):
                    break
                j = j + 1
        else:
            while j < n:
                d = text[j]
                if d == ' ' or d == '\t' or d == '\n' or (d == '\x0b') or (d == '\x0c') or (d == '\r'):
                    break
                j = j + 1
        chunks.append(text[i:j])
        i = j
    return chunks
def _k00m38_expand_tabs(text: str, tabsize: int) -> str:
    """str.expandtabs 的 ASCII 版：tab 补到下一个 tabsize 制表位。

    tabsize <= 0 时删掉 tab（与 CPython 一致）；\\n / \\r 把列号归零，
    其它字符（含 \\v / \\f）各占一列。
    """
    out: list[str] = []
    col: int = 0
    n: int = len(text)
    i: int = 0
    while i < n:
        c: str = text[i]
        if c == '\t':
            if tabsize > 0:
                k: int = tabsize - col % tabsize
                j: int = 0
                while j < k:
                    out.append(' ')
                    j = j + 1
                col = col + k
        elif c == '\n' or c == '\r':
            out.append(c)
            col = 0
        else:
            out.append(c)
            col = col + 1
        i = i + 1
    return ''.join(out)
def _k00m38_replace_ws(text: str) -> str:
    """把 \\t \\n \\v \\f \\r 逐字符换成空格（CPython unicode_whitespace_trans）。"""
    out: list[str] = []
    n: int = len(text)
    i: int = 0
    while i < n:
        c: str = text[i]
        if c == '\t' or c == '\n' or c == '\x0b' or (c == '\x0c') or (c == '\r'):
            out.append(' ')
        else:
            out.append(c)
        i = i + 1
    return ''.join(out)
def _k00m38_total_len(items: list[str]) -> int:
    total: int = 0
    for s in items:
        total = total + len(s)
    return total
def _k00m38_has_non_hyphen(s: str) -> bool:
    for c in s:
        if c != '-':
            return True
    return False
def _k00m38_sentence_end(chunk: str) -> bool:
    """CPython sentence_end_re 的等价判定：[a-z][.!?]["']? 且贴住块尾。"""
    n: int = len(chunk)
    if n >= 1 and (chunk[n - 1] == '"' or chunk[n - 1] == "'"):
        n = n - 1
    if n < 2:
        return False
    c: str = chunk[n - 1]
    if c != '.' and c != '!' and (c != '?'):
        return False
    p: str = chunk[n - 2]
    return p >= 'a' and p <= 'z'
def _k00m38_splitlines_keepends(text: str) -> list[str]:
    """str.splitlines(True) 的 ASCII 子集（见模块头的边界说明）。"""
    lines: list[str] = []
    n: int = len(text)
    i: int = 0
    start: int = 0
    while i < n:
        c: str = text[i]
        if c == '\r':
            if i + 1 < n and text[i + 1] == '\n':
                i = i + 1
            lines.append(text[start:i + 1])
            i = i + 1
            start = i
        elif c == '\n' or c == '\x0b' or c == '\x0c' or (c == '\x1c') or (c == '\x1d') or (c == '\x1e'):
            lines.append(text[start:i + 1])
            i = i + 1
            start = i
        else:
            i = i + 1
    if start < n:
        lines.append(text[start:])
    return lines
class k00m38_TextWrapper:
    """CPython TextWrapper 的 pyadamas 版（参数与语义同口径）。"""
    width: int
    initial_indent: str
    subsequent_indent: str
    expand_tabs: bool
    replace_whitespace: bool
    fix_sentence_endings: bool
    break_long_words: bool
    drop_whitespace: bool
    break_on_hyphens: bool
    tabsize: int
    max_lines: int
    placeholder: str

    def __init__(self, width: int=70, initial_indent: str='', subsequent_indent: str='', expand_tabs: bool=True, replace_whitespace: bool=True, fix_sentence_endings: bool=False, break_long_words: bool=True, drop_whitespace: bool=True, break_on_hyphens: bool=True, tabsize: int=8, max_lines: int=-1, placeholder: str=' [...]') -> None:
        self.width = width
        self.initial_indent = initial_indent
        self.subsequent_indent = subsequent_indent
        self.expand_tabs = expand_tabs
        self.replace_whitespace = replace_whitespace
        self.fix_sentence_endings = fix_sentence_endings
        self.break_long_words = break_long_words
        self.drop_whitespace = drop_whitespace
        self.break_on_hyphens = break_on_hyphens
        self.tabsize = tabsize
        self.max_lines = max_lines
        self.placeholder = placeholder

    def _munge_whitespace(self, text: str) -> str:
        """展开 tab，再把其余 ASCII 空白换成空格。"""
        if self.expand_tabs:
            text = _k00m38_expand_tabs(text, self.tabsize)
        if self.replace_whitespace:
            text = _k00m38_replace_ws(text)
        return text

    def _split(self, text: str) -> list[str]:
        if self.break_on_hyphens:
            return _k00m38_split_hyph(text)
        return _k00m38_split_simple(text)

    def _fix_sentence_endings(self, chunks: list[str]) -> None:
        i: int = 0
        while i < len(chunks) - 1:
            if chunks[i + 1] == ' ' and _k00m38_sentence_end(chunks[i]):
                chunks[i + 1] = '  '
                i = i + 2
            else:
                i = i + 1

    def _handle_long_word(self, rev: list[str], cur_line: list[str], cur_len: int, width: int) -> None:
        if width < 1:
            space_left: int = 1
        else:
            space_left = width - cur_len
        if self.break_long_words and space_left > 0:
            end: int = space_left
            chunk: str = rev[len(rev) - 1]
            if self.break_on_hyphens and len(chunk) > space_left:
                hyphen: int = chunk.rfind('-', 0, space_left)
                if hyphen > 0 and _k00m38_has_non_hyphen(chunk[:hyphen]):
                    end = hyphen + 1
            cur_line.append(chunk[:end])
            rev[len(rev) - 1] = chunk[end:]
        elif len(cur_line) == 0:
            cur_line.append(rev.pop())

    def _wrap_chunks(self, chunks: list[str]) -> list[str]:
        lines: list[str] = []
        if self.width <= 0:
            raise ValueError('invalid width ' + repr(self.width) + ' (must be > 0)')
        if self.max_lines != -1:
            if self.max_lines > 1:
                indent: str = self.subsequent_indent
            else:
                indent = self.initial_indent
            if len(indent) + len(self.placeholder.lstrip()) > self.width:
                raise ValueError('placeholder too large for max width')
        rev: list[str] = []
        i: int = len(chunks) - 1
        while i >= 0:
            rev.append(chunks[i])
            i = i - 1
        while len(rev) > 0:
            remaining: int = _k00m38_total_len(rev)
            cur_line: list[str] = []
            cur_len: int = 0
            if len(lines) > 0:
                indent = self.subsequent_indent
            else:
                indent = self.initial_indent
            width: int = self.width - len(indent)
            if self.drop_whitespace and rev[len(rev) - 1].strip() == '' and (len(lines) > 0):
                rev.pop()
            while len(rev) > 0:
                l: int = len(rev[len(rev) - 1])
                if cur_len + l <= width:
                    cur_line.append(rev.pop())
                    cur_len = cur_len + l
                else:
                    break
            if len(rev) > 0 and len(rev[len(rev) - 1]) > width:
                self._handle_long_word(rev, cur_line, cur_len, width)
                cur_len = _k00m38_total_len(cur_line)
            if self.drop_whitespace and len(cur_line) > 0 and (cur_line[len(cur_line) - 1].strip() == ''):
                cur_len = cur_len - len(cur_line[len(cur_line) - 1])
                cur_line.pop()
            if len(cur_line) > 0:
                if self.max_lines == -1 or len(lines) + 1 < self.max_lines or ((len(rev) == 0 or (self.drop_whitespace and len(rev) == 1 and (rev[0].strip() == ''))) and cur_len <= width):
                    lines.append(indent + ''.join(cur_line))
                else:
                    placed: bool = False
                    while len(cur_line) > 0:
                        if cur_line[len(cur_line) - 1].strip() != '' and cur_len + len(self.placeholder) <= width:
                            cur_line.append(self.placeholder)
                            lines.append(indent + ''.join(cur_line))
                            placed = True
                            break
                        cur_len = cur_len - len(cur_line[len(cur_line) - 1])
                        cur_line.pop()
                    if not placed:
                        if len(lines) > 0:
                            prev_line: str = lines[len(lines) - 1].rstrip()
                            if len(prev_line) + len(self.placeholder) <= self.width:
                                lines[len(lines) - 1] = prev_line + self.placeholder
                                placed = True
                        if not placed:
                            lines.append(indent + self.placeholder.lstrip())
                    break
            elif _k00m38_total_len(rev) == remaining:
                break
        return lines

    def _split_chunks(self, text: str) -> list[str]:
        return self._split(self._munge_whitespace(text))

    def wrap(self, text: str) -> list[str]:
        chunks: list[str] = self._split_chunks(text)
        if self.fix_sentence_endings:
            self._fix_sentence_endings(chunks)
        return self._wrap_chunks(chunks)

    def fill(self, text: str) -> str:
        return '\n'.join(self.wrap(text))
def k00m38_wrap(text: str, width: int=70, initial_indent: str='', subsequent_indent: str='', expand_tabs: bool=True, replace_whitespace: bool=True, fix_sentence_endings: bool=False, break_long_words: bool=True, drop_whitespace: bool=True, break_on_hyphens: bool=True, tabsize: int=8, max_lines: int=-1, placeholder: str=' [...]') -> list[str]:
    """折行，返回行列表（参数见 TextWrapper）。"""
    w = k00m38_TextWrapper(width, initial_indent, subsequent_indent, expand_tabs, replace_whitespace, fix_sentence_endings, break_long_words, drop_whitespace, break_on_hyphens, tabsize, max_lines, placeholder)
    return w.wrap(text)
def k00m38_fill(text: str, width: int=70, initial_indent: str='', subsequent_indent: str='', expand_tabs: bool=True, replace_whitespace: bool=True, fix_sentence_endings: bool=False, break_long_words: bool=True, drop_whitespace: bool=True, break_on_hyphens: bool=True, tabsize: int=8, max_lines: int=-1, placeholder: str=' [...]') -> str:
    """折行并用换行符连接（参数见 TextWrapper）。"""
    w = k00m38_TextWrapper(width, initial_indent, subsequent_indent, expand_tabs, replace_whitespace, fix_sentence_endings, break_long_words, drop_whitespace, break_on_hyphens, tabsize, max_lines, placeholder)
    return w.fill(text)
def k00m38_shorten(text: str, width: int, placeholder: str=' [...]', initial_indent: str='', subsequent_indent: str='', expand_tabs: bool=True, replace_whitespace: bool=True, fix_sentence_endings: bool=False, break_long_words: bool=True, drop_whitespace: bool=True, break_on_hyphens: bool=True, tabsize: int=8) -> str:
    """压空白后截断到 width，放不下时用 placeholder 收尾。

    参数顺序：CPython 的这些参数是 keyword-only（位置调用会 TypeError），
    pa 侧把 placeholder 放在第三位以保持旧 pa 的 shorten(text, width, "...")
    调用可用；关键字调用与 CPython 逐字一致。
    """
    w = k00m38_TextWrapper(width, initial_indent, subsequent_indent, expand_tabs, replace_whitespace, fix_sentence_endings, break_long_words, drop_whitespace, break_on_hyphens, tabsize, 1, placeholder)
    return w.fill(' '.join(text.strip().split()))
def k00m38_dedent(text: str) -> str:
    """去掉所有非空行共有的前导空白；纯空白行归一成空串。"""
    lines: list[str] = text.split('\n')
    non_blank: list[str] = []
    for line in lines:
        if len(line) > 0 and (not line.isspace()):
            non_blank.append(line)
    margin: int = 0
    if len(non_blank) > 0:
        l1: str = non_blank[0]
        l2: str = non_blank[0]
        for line in non_blank:
            if line < l1:
                l1 = line
            if line > l2:
                l2 = line
        i: int = 0
        while i < len(l1):
            c: str = l1[i]
            if c != l2[i] or (c != ' ' and c != '\t'):
                break
            margin = i + 1
            i = i + 1
    out: list[str] = []
    for line in lines:
        if line.isspace():
            out.append('')
        else:
            out.append(line[margin:])
    return '\n'.join(out)
def k00m38_indent(text: str, prefix: str, predicate: object=None) -> str:
    """给选中的行加前缀：默认给所有非纯空白的行加（含行尾换行符）。"""
    out: list[str] = []
    for line in _k00m38_splitlines_keepends(text):
        if predicate is None:
            if not line.isspace():
                out.append(prefix)
        elif predicate(line):
            out.append(prefix)
        out.append(line)
    return ''.join(out)

class k00m39_Lock:

    def __init__(self):
        self._locked = False

    def acquire(self, blocking=True):
        if not self._locked:
            self._locked = True
            return True
        if not blocking:
            return False
        raise RuntimeError('threading.Lock: blocking acquire on a held lock is not supported (cooperative vthread model)')

    def release(self):
        if not self._locked:
            raise RuntimeError('release unlocked lock')
        self._locked = False

    def locked(self):
        return self._locked

    def __enter__(self):
        self.acquire()
        return self

    def __exit__(self, exc_type, exc, tb):
        self.release()

_k00m40_src_cache: dict[str, list[str]] = {}
def _k00m40_source_line(filename: str, lineno: int) -> str:
    """读源文件第 lineno 行（strip 后）；读不到返回空串（CPython 同口径）。"""
    if filename not in _k00m40_src_cache:
        try:
            f = open(filename, 'r')
            _k00m40_src_cache[filename] = f.readlines()
            f.close()
        except OSError:
            _k00m40_src_cache[filename] = []
    lines: list[str] = _k00m40_src_cache[filename]
    if lineno < 1 or lineno > len(lines):
        return ''
    return lines[lineno - 1].strip()
def k00m40_extract_tb(tb: unknown) -> list[tuple[str, int, str, str]]:
    """帧链物化成 (file, line, func, 源行) 列表，外→内。None → 空表。"""
    out: list[tuple[str, int, str, str]] = []
    for fr in __pa_tb_frames(tb):
        file: str = fr[0]
        line: int = fr[1]
        func: str = fr[2]
        out.append((file, line, func, _k00m40_source_line(file, line)))
    return out
def k00m40_format_exc() -> str:
    """当前异常的完整 traceback 文本（含尾换行）；outside except →
    'NoneType: None
'（CPython 口径）。"""
    t, v, tb = sys.exc_info()
    if t is None:
        return 'NoneType: None\n'
    out = 'Traceback (most recent call last):\n'
    for fr in __pa_tb_frames(tb):
        file: str = fr[0]
        line: int = fr[1]
        func: str = fr[2]
        out += '  File "' + file + '", line ' + str(line) + ', in ' + func + '\n'
        src = _k00m40_source_line(file, line)
        if src != '':
            out += '    ' + src + '\n'
    name = t.__name__
    msg = str(v)
    if msg != '':
        out += name + ': ' + msg + '\n'
    else:
        out += name + '\n'
    return out
def k00m40_print_exc() -> None:
    """把当前异常 traceback 写到 sys.stderr（CPython print_exc 口径）。"""
    print(k00m40_format_exc(), end='', file=sys.stderr)

k00m41_NAMESPACE_DNS = '6ba7b810-9dad-11d1-80b4-00c04fd430c8'
k00m41_NAMESPACE_URL = '6ba7b811-9dad-11d1-80b4-00c04fd430c8'
k00m41_NAMESPACE_OID = '6ba7b812-9dad-11d1-80b4-00c04fd430c8'
k00m41_NAMESPACE_X500 = '6ba7b814-9dad-11d1-80b4-00c04fd430c8'
class k00m41_UUID:
    hex: str

    def __init__(self, hexstr: str) -> None:
        h = hexstr.replace('-', '')
        if len(h) != 32:
            raise ValueError('badly formed hexadecimal UUID string')
        self.hex = h

    def __str__(self) -> str:
        h = self.hex
        return h[0:8] + '-' + h[8:12] + '-' + h[12:16] + '-' + h[16:20] + '-' + h[20:32]

    def __repr__(self) -> str:
        return "UUID('" + str(self) + "')"
def k00m41_uuid4() -> k00m41_UUID:
    return k00m41_UUID('%032x' % random.getrandbits(128))
def k00m41_getnode() -> int:
    """没有网卡地址可读，返回固定值（文档已声明不是真实 MAC）。"""
    return 0

class k00m42_ref:
    """弱引用：不持有目标，目标最后一个引用归零时自动失效。"""

    def __init__(self, obj):
        self._t = _weakref_new(obj)

    def __call__(self):
        v = _weakref_get(self._t)
        if v is None:
            return None
        if v == 0:
            return None
        return v
def k00m42_getweakrefcount(obj):
    return 0
class k00m42_WeakSet:
    """弱集合：不持有元素引用，元素释放后自动从集合消失（访问时清扫）。

    最小切片：add/discard/__contains__/__len__/__iter__/clear。不做
    CPython 的 set 运算符与 update 族。"""

    def __init__(self, data=None):
        self._refs = []
        if data is not None:
            for x in data:
                self.add(x)

    def _purge(self):
        alive = []
        for r in self._refs:
            if r() is not None:
                alive.append(r)
        self._refs = alive

    def add(self, obj):
        self._refs.append(k00m42_ref(obj))

    def __contains__(self, obj):
        for r in self._refs:
            if r() is obj:
                return True
        return False

    def discard(self, obj):
        keep = []
        for r in self._refs:
            v = r()
            if v is not None and v is not obj:
                keep.append(r)
        self._refs = keep

    def __len__(self):
        self._purge()
        return len(self._refs)

    def __iter__(self):
        self._purge()
        for r in self._refs:
            v = r()
            if v is not None:
                yield v

    def clear(self):
        self._refs = []
class k00m42_WeakValueDictionary:
    """弱值字典：值不持有引用，值释放后条目自动消失（访问时清扫）。

    最小切片：__setitem__/__getitem__/get/__contains__/__len__/items/keys/values/pop。
    内部用并行列表（键列表 + ref 列表）而不是 dict：dict 的值类型会被
    typecheck 推成构造器，`self._vals[k]()` 会被当成 Class(...) 构造调用。"""

    def __init__(self, data=None):
        self._ks = []
        self._vs = []
        if data is not None:
            for k in data:
                self[k] = data[k]

    def _idx(self, k):
        for i in range(len(self._ks)):
            if self._ks[i] == k:
                return i
        return -1

    def _purge(self):
        nk = []
        nv = []
        for i in range(len(self._ks)):
            if self._vs[i]() is not None:
                nk.append(self._ks[i])
                nv.append(self._vs[i])
        self._ks = nk
        self._vs = nv

    def __setitem__(self, k, v):
        i = self._idx(k)
        if i >= 0:
            self._vs[i] = k00m42_ref(v)
        else:
            self._ks.append(k)
            self._vs.append(k00m42_ref(v))

    def __getitem__(self, k):
        i = self._idx(k)
        if i < 0:
            raise KeyError(k)
        v = self._vs[i]()
        if v is None:
            raise KeyError(k)
        return v

    def get(self, k):
        i = self._idx(k)
        if i < 0:
            return None
        v = self._vs[i]()
        return v

    def __contains__(self, k):
        return self.get(k) is not None

    def __len__(self):
        self._purge()
        return len(self._ks)

    def keys(self):
        self._purge()
        out = []
        for k in self._ks:
            out.append(k)
        return out

    def values(self):
        self._purge()
        out = []
        for r in self._vs:
            out.append(r())
        return out

    def items(self):
        self._purge()
        out = []
        for i in range(len(self._ks)):
            out.append((self._ks[i], self._vs[i]()))
        return out

    def pop(self, k, default=None):
        i = self._idx(k)
        if i < 0:
            return default
        v = self._vs[i]()
        self._ks.pop(i)
        self._vs.pop(i)
        return v
def g0000_loop_sum(n: int) -> int:
    total = 0
    i = 0
    while i < n:
        if i % 3 == 0:
            total = total + i
        elif i % 7 == 0:
            total = total - 1
        else:
            total = total + 2
        i = i + 1
    return total

def g0001_str_score(s: str) -> int:
    score = 0
    for ch in s:
        if ch == "a":
            score = score + 3
        elif ch == "b":
            score = score + 2
        else:
            score = score + 1
    return score

def g0002_dict_hist(n: int) -> int:
    hist: dict[int, int] = {}
    i = 0
    while i < n:
        k = i % 11
        if k in hist:
            hist[k] = hist[k] + 1
        else:
            hist[k] = 1
        i = i + 1
    total = 0
    for k in hist:
        total = total + hist[k] * k
    return total

def g0003_list_fold(xs: list[int]) -> int:
    acc = 0
    for v in xs:
        acc = acc + v * v
    return acc

def g0004_float_mix(n: int) -> float:
    acc = 0.0
    i = 0
    while i < n:
        acc = acc + 1.0 / (i + 2)
        i = i + 1
    return acc

class g0005_Acc:
    base: int

    def __init__(self, base: int) -> None:
        self.base = base

    def step(self, x: int) -> int:
        self.base = self.base + x
        return self.base

    def total(self) -> int:
        return self.base

def g0006_loop_sum(n: int) -> int:
    total = 0
    i = 0
    while i < n:
        if i % 3 == 0:
            total = total + i
        elif i % 7 == 0:
            total = total - 1
        else:
            total = total + 2
        i = i + 1
    return total

def g0007_str_score(s: str) -> int:
    score = 0
    for ch in s:
        if ch == "a":
            score = score + 3
        elif ch == "b":
            score = score + 2
        else:
            score = score + 1
    return score

def g0008_dict_hist(n: int) -> int:
    hist: dict[int, int] = {}
    i = 0
    while i < n:
        k = i % 11
        if k in hist:
            hist[k] = hist[k] + 1
        else:
            hist[k] = 1
        i = i + 1
    total = 0
    for k in hist:
        total = total + hist[k] * k
    return total

def g0009_list_fold(xs: list[int]) -> int:
    acc = 0
    for v in xs:
        acc = acc + v * v
    return acc

def g0010_float_mix(n: int) -> float:
    acc = 0.0
    i = 0
    while i < n:
        acc = acc + 1.0 / (i + 2)
        i = i + 1
    return acc

class g0011_Acc:
    base: int

    def __init__(self, base: int) -> None:
        self.base = base

    def step(self, x: int) -> int:
        self.base = self.base + x
        return self.base

    def total(self) -> int:
        return self.base

def g0012_loop_sum(n: int) -> int:
    total = 0
    i = 0
    while i < n:
        if i % 3 == 0:
            total = total + i
        elif i % 7 == 0:
            total = total - 1
        else:
            total = total + 2
        i = i + 1
    return total

def g0013_str_score(s: str) -> int:
    score = 0
    for ch in s:
        if ch == "a":
            score = score + 3
        elif ch == "b":
            score = score + 2
        else:
            score = score + 1
    return score

def g0014_dict_hist(n: int) -> int:
    hist: dict[int, int] = {}
    i = 0
    while i < n:
        k = i % 11
        if k in hist:
            hist[k] = hist[k] + 1
        else:
            hist[k] = 1
        i = i + 1
    total = 0
    for k in hist:
        total = total + hist[k] * k
    return total

def g0015_list_fold(xs: list[int]) -> int:
    acc = 0
    for v in xs:
        acc = acc + v * v
    return acc

def g0016_float_mix(n: int) -> float:
    acc = 0.0
    i = 0
    while i < n:
        acc = acc + 1.0 / (i + 2)
        i = i + 1
    return acc

class g0017_Acc:
    base: int

    def __init__(self, base: int) -> None:
        self.base = base

    def step(self, x: int) -> int:
        self.base = self.base + x
        return self.base

    def total(self) -> int:
        return self.base

def g0018_loop_sum(n: int) -> int:
    total = 0
    i = 0
    while i < n:
        if i % 3 == 0:
            total = total + i
        elif i % 7 == 0:
            total = total - 1
        else:
            total = total + 2
        i = i + 1
    return total

def g0019_str_score(s: str) -> int:
    score = 0
    for ch in s:
        if ch == "a":
            score = score + 3
        elif ch == "b":
            score = score + 2
        else:
            score = score + 1
    return score

def g0020_dict_hist(n: int) -> int:
    hist: dict[int, int] = {}
    i = 0
    while i < n:
        k = i % 11
        if k in hist:
            hist[k] = hist[k] + 1
        else:
            hist[k] = 1
        i = i + 1
    total = 0
    for k in hist:
        total = total + hist[k] * k
    return total

def g0021_list_fold(xs: list[int]) -> int:
    acc = 0
    for v in xs:
        acc = acc + v * v
    return acc

def g0022_float_mix(n: int) -> float:
    acc = 0.0
    i = 0
    while i < n:
        acc = acc + 1.0 / (i + 2)
        i = i + 1
    return acc

class g0023_Acc:
    base: int

    def __init__(self, base: int) -> None:
        self.base = base

    def step(self, x: int) -> int:
        self.base = self.base + x
        return self.base

    def total(self) -> int:
        return self.base

def g0024_loop_sum(n: int) -> int:
    total = 0
    i = 0
    while i < n:
        if i % 3 == 0:
            total = total + i
        elif i % 7 == 0:
            total = total - 1
        else:
            total = total + 2
        i = i + 1
    return total

def g0025_str_score(s: str) -> int:
    score = 0
    for ch in s:
        if ch == "a":
            score = score + 3
        elif ch == "b":
            score = score + 2
        else:
            score = score + 1
    return score

def g0026_dict_hist(n: int) -> int:
    hist: dict[int, int] = {}
    i = 0
    while i < n:
        k = i % 11
        if k in hist:
            hist[k] = hist[k] + 1
        else:
            hist[k] = 1
        i = i + 1
    total = 0
    for k in hist:
        total = total + hist[k] * k
    return total

def g0027_list_fold(xs: list[int]) -> int:
    acc = 0
    for v in xs:
        acc = acc + v * v
    return acc

def g0028_float_mix(n: int) -> float:
    acc = 0.0
    i = 0
    while i < n:
        acc = acc + 1.0 / (i + 2)
        i = i + 1
    return acc

class g0029_Acc:
    base: int

    def __init__(self, base: int) -> None:
        self.base = base

    def step(self, x: int) -> int:
        self.base = self.base + x
        return self.base

    def total(self) -> int:
        return self.base

def g0030_loop_sum(n: int) -> int:
    total = 0
    i = 0
    while i < n:
        if i % 3 == 0:
            total = total + i
        elif i % 7 == 0:
            total = total - 1
        else:
            total = total + 2
        i = i + 1
    return total

def g0031_str_score(s: str) -> int:
    score = 0
    for ch in s:
        if ch == "a":
            score = score + 3
        elif ch == "b":
            score = score + 2
        else:
            score = score + 1
    return score

def g0032_dict_hist(n: int) -> int:
    hist: dict[int, int] = {}
    i = 0
    while i < n:
        k = i % 11
        if k in hist:
            hist[k] = hist[k] + 1
        else:
            hist[k] = 1
        i = i + 1
    total = 0
    for k in hist:
        total = total + hist[k] * k
    return total

def g0033_list_fold(xs: list[int]) -> int:
    acc = 0
    for v in xs:
        acc = acc + v * v
    return acc

def g0034_float_mix(n: int) -> float:
    acc = 0.0
    i = 0
    while i < n:
        acc = acc + 1.0 / (i + 2)
        i = i + 1
    return acc

class g0035_Acc:
    base: int

    def __init__(self, base: int) -> None:
        self.base = base

    def step(self, x: int) -> int:
        self.base = self.base + x
        return self.base

    def total(self) -> int:
        return self.base

def g0036_loop_sum(n: int) -> int:
    total = 0
    i = 0
    while i < n:
        if i % 3 == 0:
            total = total + i
        elif i % 7 == 0:
            total = total - 1
        else:
            total = total + 2
        i = i + 1
    return total

def g0037_str_score(s: str) -> int:
    score = 0
    for ch in s:
        if ch == "a":
            score = score + 3
        elif ch == "b":
            score = score + 2
        else:
            score = score + 1
    return score

def g0038_dict_hist(n: int) -> int:
    hist: dict[int, int] = {}
    i = 0
    while i < n:
        k = i % 11
        if k in hist:
            hist[k] = hist[k] + 1
        else:
            hist[k] = 1
        i = i + 1
    total = 0
    for k in hist:
        total = total + hist[k] * k
    return total

def g0039_list_fold(xs: list[int]) -> int:
    acc = 0
    for v in xs:
        acc = acc + v * v
    return acc

def g0040_float_mix(n: int) -> float:
    acc = 0.0
    i = 0
    while i < n:
        acc = acc + 1.0 / (i + 2)
        i = i + 1
    return acc

class g0041_Acc:
    base: int

    def __init__(self, base: int) -> None:
        self.base = base

    def step(self, x: int) -> int:
        self.base = self.base + x
        return self.base

    def total(self) -> int:
        return self.base

def g0042_loop_sum(n: int) -> int:
    total = 0
    i = 0
    while i < n:
        if i % 3 == 0:
            total = total + i
        elif i % 7 == 0:
            total = total - 1
        else:
            total = total + 2
        i = i + 1
    return total

def g0043_str_score(s: str) -> int:
    score = 0
    for ch in s:
        if ch == "a":
            score = score + 3
        elif ch == "b":
            score = score + 2
        else:
            score = score + 1
    return score

def g0044_dict_hist(n: int) -> int:
    hist: dict[int, int] = {}
    i = 0
    while i < n:
        k = i % 11
        if k in hist:
            hist[k] = hist[k] + 1
        else:
            hist[k] = 1
        i = i + 1
    total = 0
    for k in hist:
        total = total + hist[k] * k
    return total

def g0045_list_fold(xs: list[int]) -> int:
    acc = 0
    for v in xs:
        acc = acc + v * v
    return acc

def g0046_float_mix(n: int) -> float:
    acc = 0.0
    i = 0
    while i < n:
        acc = acc + 1.0 / (i + 2)
        i = i + 1
    return acc

class g0047_Acc:
    base: int

    def __init__(self, base: int) -> None:
        self.base = base

    def step(self, x: int) -> int:
        self.base = self.base + x
        return self.base

    def total(self) -> int:
        return self.base

def g0048_loop_sum(n: int) -> int:
    total = 0
    i = 0
    while i < n:
        if i % 3 == 0:
            total = total + i
        elif i % 7 == 0:
            total = total - 1
        else:
            total = total + 2
        i = i + 1
    return total

def g0049_str_score(s: str) -> int:
    score = 0
    for ch in s:
        if ch == "a":
            score = score + 3
        elif ch == "b":
            score = score + 2
        else:
            score = score + 1
    return score

def g0050_dict_hist(n: int) -> int:
    hist: dict[int, int] = {}
    i = 0
    while i < n:
        k = i % 11
        if k in hist:
            hist[k] = hist[k] + 1
        else:
            hist[k] = 1
        i = i + 1
    total = 0
    for k in hist:
        total = total + hist[k] * k
    return total

def g0051_list_fold(xs: list[int]) -> int:
    acc = 0
    for v in xs:
        acc = acc + v * v
    return acc

def g0052_float_mix(n: int) -> float:
    acc = 0.0
    i = 0
    while i < n:
        acc = acc + 1.0 / (i + 2)
        i = i + 1
    return acc

class g0053_Acc:
    base: int

    def __init__(self, base: int) -> None:
        self.base = base

    def step(self, x: int) -> int:
        self.base = self.base + x
        return self.base

    def total(self) -> int:
        return self.base

def g0054_loop_sum(n: int) -> int:
    total = 0
    i = 0
    while i < n:
        if i % 3 == 0:
            total = total + i
        elif i % 7 == 0:
            total = total - 1
        else:
            total = total + 2
        i = i + 1
    return total

def g0055_str_score(s: str) -> int:
    score = 0
    for ch in s:
        if ch == "a":
            score = score + 3
        elif ch == "b":
            score = score + 2
        else:
            score = score + 1
    return score

def g0056_dict_hist(n: int) -> int:
    hist: dict[int, int] = {}
    i = 0
    while i < n:
        k = i % 11
        if k in hist:
            hist[k] = hist[k] + 1
        else:
            hist[k] = 1
        i = i + 1
    total = 0
    for k in hist:
        total = total + hist[k] * k
    return total

def g0057_list_fold(xs: list[int]) -> int:
    acc = 0
    for v in xs:
        acc = acc + v * v
    return acc

def g0058_float_mix(n: int) -> float:
    acc = 0.0
    i = 0
    while i < n:
        acc = acc + 1.0 / (i + 2)
        i = i + 1
    return acc

class g0059_Acc:
    base: int

    def __init__(self, base: int) -> None:
        self.base = base

    def step(self, x: int) -> int:
        self.base = self.base + x
        return self.base

    def total(self) -> int:
        return self.base

def g0060_loop_sum(n: int) -> int:
    total = 0
    i = 0
    while i < n:
        if i % 3 == 0:
            total = total + i
        elif i % 7 == 0:
            total = total - 1
        else:
            total = total + 2
        i = i + 1
    return total

def g0061_str_score(s: str) -> int:
    score = 0
    for ch in s:
        if ch == "a":
            score = score + 3
        elif ch == "b":
            score = score + 2
        else:
            score = score + 1
    return score

def g0062_dict_hist(n: int) -> int:
    hist: dict[int, int] = {}
    i = 0
    while i < n:
        k = i % 11
        if k in hist:
            hist[k] = hist[k] + 1
        else:
            hist[k] = 1
        i = i + 1
    total = 0
    for k in hist:
        total = total + hist[k] * k
    return total

def g0063_list_fold(xs: list[int]) -> int:
    acc = 0
    for v in xs:
        acc = acc + v * v
    return acc

def g0064_float_mix(n: int) -> float:
    acc = 0.0
    i = 0
    while i < n:
        acc = acc + 1.0 / (i + 2)
        i = i + 1
    return acc

class g0065_Acc:
    base: int

    def __init__(self, base: int) -> None:
        self.base = base

    def step(self, x: int) -> int:
        self.base = self.base + x
        return self.base

    def total(self) -> int:
        return self.base

def g0066_loop_sum(n: int) -> int:
    total = 0
    i = 0
    while i < n:
        if i % 3 == 0:
            total = total + i
        elif i % 7 == 0:
            total = total - 1
        else:
            total = total + 2
        i = i + 1
    return total

def g0067_str_score(s: str) -> int:
    score = 0
    for ch in s:
        if ch == "a":
            score = score + 3
        elif ch == "b":
            score = score + 2
        else:
            score = score + 1
    return score

def g0068_dict_hist(n: int) -> int:
    hist: dict[int, int] = {}
    i = 0
    while i < n:
        k = i % 11
        if k in hist:
            hist[k] = hist[k] + 1
        else:
            hist[k] = 1
        i = i + 1
    total = 0
    for k in hist:
        total = total + hist[k] * k
    return total

def g0069_list_fold(xs: list[int]) -> int:
    acc = 0
    for v in xs:
        acc = acc + v * v
    return acc

def g0070_float_mix(n: int) -> float:
    acc = 0.0
    i = 0
    while i < n:
        acc = acc + 1.0 / (i + 2)
        i = i + 1
    return acc

class g0071_Acc:
    base: int

    def __init__(self, base: int) -> None:
        self.base = base

    def step(self, x: int) -> int:
        self.base = self.base + x
        return self.base

    def total(self) -> int:
        return self.base

def g0072_loop_sum(n: int) -> int:
    total = 0
    i = 0
    while i < n:
        if i % 3 == 0:
            total = total + i
        elif i % 7 == 0:
            total = total - 1
        else:
            total = total + 2
        i = i + 1
    return total

def g0073_str_score(s: str) -> int:
    score = 0
    for ch in s:
        if ch == "a":
            score = score + 3
        elif ch == "b":
            score = score + 2
        else:
            score = score + 1
    return score

def g0074_dict_hist(n: int) -> int:
    hist: dict[int, int] = {}
    i = 0
    while i < n:
        k = i % 11
        if k in hist:
            hist[k] = hist[k] + 1
        else:
            hist[k] = 1
        i = i + 1
    total = 0
    for k in hist:
        total = total + hist[k] * k
    return total

def g0075_list_fold(xs: list[int]) -> int:
    acc = 0
    for v in xs:
        acc = acc + v * v
    return acc

def g0076_float_mix(n: int) -> float:
    acc = 0.0
    i = 0
    while i < n:
        acc = acc + 1.0 / (i + 2)
        i = i + 1
    return acc

class g0077_Acc:
    base: int

    def __init__(self, base: int) -> None:
        self.base = base

    def step(self, x: int) -> int:
        self.base = self.base + x
        return self.base

    def total(self) -> int:
        return self.base

def g0078_loop_sum(n: int) -> int:
    total = 0
    i = 0
    while i < n:
        if i % 3 == 0:
            total = total + i
        elif i % 7 == 0:
            total = total - 1
        else:
            total = total + 2
        i = i + 1
    return total

def g0079_str_score(s: str) -> int:
    score = 0
    for ch in s:
        if ch == "a":
            score = score + 3
        elif ch == "b":
            score = score + 2
        else:
            score = score + 1
    return score

def g0080_dict_hist(n: int) -> int:
    hist: dict[int, int] = {}
    i = 0
    while i < n:
        k = i % 11
        if k in hist:
            hist[k] = hist[k] + 1
        else:
            hist[k] = 1
        i = i + 1
    total = 0
    for k in hist:
        total = total + hist[k] * k
    return total

def g0081_list_fold(xs: list[int]) -> int:
    acc = 0
    for v in xs:
        acc = acc + v * v
    return acc

def g0082_float_mix(n: int) -> float:
    acc = 0.0
    i = 0
    while i < n:
        acc = acc + 1.0 / (i + 2)
        i = i + 1
    return acc

class g0083_Acc:
    base: int

    def __init__(self, base: int) -> None:
        self.base = base

    def step(self, x: int) -> int:
        self.base = self.base + x
        return self.base

    def total(self) -> int:
        return self.base

def g0084_loop_sum(n: int) -> int:
    total = 0
    i = 0
    while i < n:
        if i % 3 == 0:
            total = total + i
        elif i % 7 == 0:
            total = total - 1
        else:
            total = total + 2
        i = i + 1
    return total

def g0085_str_score(s: str) -> int:
    score = 0
    for ch in s:
        if ch == "a":
            score = score + 3
        elif ch == "b":
            score = score + 2
        else:
            score = score + 1
    return score

def g0086_dict_hist(n: int) -> int:
    hist: dict[int, int] = {}
    i = 0
    while i < n:
        k = i % 11
        if k in hist:
            hist[k] = hist[k] + 1
        else:
            hist[k] = 1
        i = i + 1
    total = 0
    for k in hist:
        total = total + hist[k] * k
    return total

def g0087_list_fold(xs: list[int]) -> int:
    acc = 0
    for v in xs:
        acc = acc + v * v
    return acc

def g0088_float_mix(n: int) -> float:
    acc = 0.0
    i = 0
    while i < n:
        acc = acc + 1.0 / (i + 2)
        i = i + 1
    return acc

class g0089_Acc:
    base: int

    def __init__(self, base: int) -> None:
        self.base = base

    def step(self, x: int) -> int:
        self.base = self.base + x
        return self.base

    def total(self) -> int:
        return self.base

def g0090_loop_sum(n: int) -> int:
    total = 0
    i = 0
    while i < n:
        if i % 3 == 0:
            total = total + i
        elif i % 7 == 0:
            total = total - 1
        else:
            total = total + 2
        i = i + 1
    return total

def g0091_str_score(s: str) -> int:
    score = 0
    for ch in s:
        if ch == "a":
            score = score + 3
        elif ch == "b":
            score = score + 2
        else:
            score = score + 1
    return score

def g0092_dict_hist(n: int) -> int:
    hist: dict[int, int] = {}
    i = 0
    while i < n:
        k = i % 11
        if k in hist:
            hist[k] = hist[k] + 1
        else:
            hist[k] = 1
        i = i + 1
    total = 0
    for k in hist:
        total = total + hist[k] * k
    return total

def g0093_list_fold(xs: list[int]) -> int:
    acc = 0
    for v in xs:
        acc = acc + v * v
    return acc

def g0094_float_mix(n: int) -> float:
    acc = 0.0
    i = 0
    while i < n:
        acc = acc + 1.0 / (i + 2)
        i = i + 1
    return acc

class g0095_Acc:
    base: int

    def __init__(self, base: int) -> None:
        self.base = base

    def step(self, x: int) -> int:
        self.base = self.base + x
        return self.base

    def total(self) -> int:
        return self.base

def g0096_loop_sum(n: int) -> int:
    total = 0
    i = 0
    while i < n:
        if i % 3 == 0:
            total = total + i
        elif i % 7 == 0:
            total = total - 1
        else:
            total = total + 2
        i = i + 1
    return total

def g0097_str_score(s: str) -> int:
    score = 0
    for ch in s:
        if ch == "a":
            score = score + 3
        elif ch == "b":
            score = score + 2
        else:
            score = score + 1
    return score

def g0098_dict_hist(n: int) -> int:
    hist: dict[int, int] = {}
    i = 0
    while i < n:
        k = i % 11
        if k in hist:
            hist[k] = hist[k] + 1
        else:
            hist[k] = 1
        i = i + 1
    total = 0
    for k in hist:
        total = total + hist[k] * k
    return total

def g0099_list_fold(xs: list[int]) -> int:
    acc = 0
    for v in xs:
        acc = acc + v * v
    return acc

def g0100_float_mix(n: int) -> float:
    acc = 0.0
    i = 0
    while i < n:
        acc = acc + 1.0 / (i + 2)
        i = i + 1
    return acc

class g0101_Acc:
    base: int

    def __init__(self, base: int) -> None:
        self.base = base

    def step(self, x: int) -> int:
        self.base = self.base + x
        return self.base

    def total(self) -> int:
        return self.base

def g0102_loop_sum(n: int) -> int:
    total = 0
    i = 0
    while i < n:
        if i % 3 == 0:
            total = total + i
        elif i % 7 == 0:
            total = total - 1
        else:
            total = total + 2
        i = i + 1
    return total

def g0103_str_score(s: str) -> int:
    score = 0
    for ch in s:
        if ch == "a":
            score = score + 3
        elif ch == "b":
            score = score + 2
        else:
            score = score + 1
    return score

def g0104_dict_hist(n: int) -> int:
    hist: dict[int, int] = {}
    i = 0
    while i < n:
        k = i % 11
        if k in hist:
            hist[k] = hist[k] + 1
        else:
            hist[k] = 1
        i = i + 1
    total = 0
    for k in hist:
        total = total + hist[k] * k
    return total

def g0105_list_fold(xs: list[int]) -> int:
    acc = 0
    for v in xs:
        acc = acc + v * v
    return acc

def g0106_float_mix(n: int) -> float:
    acc = 0.0
    i = 0
    while i < n:
        acc = acc + 1.0 / (i + 2)
        i = i + 1
    return acc

class g0107_Acc:
    base: int

    def __init__(self, base: int) -> None:
        self.base = base

    def step(self, x: int) -> int:
        self.base = self.base + x
        return self.base

    def total(self) -> int:
        return self.base

def g0108_loop_sum(n: int) -> int:
    total = 0
    i = 0
    while i < n:
        if i % 3 == 0:
            total = total + i
        elif i % 7 == 0:
            total = total - 1
        else:
            total = total + 2
        i = i + 1
    return total

def g0109_str_score(s: str) -> int:
    score = 0
    for ch in s:
        if ch == "a":
            score = score + 3
        elif ch == "b":
            score = score + 2
        else:
            score = score + 1
    return score

def g0110_dict_hist(n: int) -> int:
    hist: dict[int, int] = {}
    i = 0
    while i < n:
        k = i % 11
        if k in hist:
            hist[k] = hist[k] + 1
        else:
            hist[k] = 1
        i = i + 1
    total = 0
    for k in hist:
        total = total + hist[k] * k
    return total

def g0111_list_fold(xs: list[int]) -> int:
    acc = 0
    for v in xs:
        acc = acc + v * v
    return acc

def g0112_float_mix(n: int) -> float:
    acc = 0.0
    i = 0
    while i < n:
        acc = acc + 1.0 / (i + 2)
        i = i + 1
    return acc

class g0113_Acc:
    base: int

    def __init__(self, base: int) -> None:
        self.base = base

    def step(self, x: int) -> int:
        self.base = self.base + x
        return self.base

    def total(self) -> int:
        return self.base

def g0114_loop_sum(n: int) -> int:
    total = 0
    i = 0
    while i < n:
        if i % 3 == 0:
            total = total + i
        elif i % 7 == 0:
            total = total - 1
        else:
            total = total + 2
        i = i + 1
    return total

def g0115_str_score(s: str) -> int:
    score = 0
    for ch in s:
        if ch == "a":
            score = score + 3
        elif ch == "b":
            score = score + 2
        else:
            score = score + 1
    return score

def g0116_dict_hist(n: int) -> int:
    hist: dict[int, int] = {}
    i = 0
    while i < n:
        k = i % 11
        if k in hist:
            hist[k] = hist[k] + 1
        else:
            hist[k] = 1
        i = i + 1
    total = 0
    for k in hist:
        total = total + hist[k] * k
    return total

def g0117_list_fold(xs: list[int]) -> int:
    acc = 0
    for v in xs:
        acc = acc + v * v
    return acc

def g0118_float_mix(n: int) -> float:
    acc = 0.0
    i = 0
    while i < n:
        acc = acc + 1.0 / (i + 2)
        i = i + 1
    return acc

class g0119_Acc:
    base: int

    def __init__(self, base: int) -> None:
        self.base = base

    def step(self, x: int) -> int:
        self.base = self.base + x
        return self.base

    def total(self) -> int:
        return self.base

def g0120_loop_sum(n: int) -> int:
    total = 0
    i = 0
    while i < n:
        if i % 3 == 0:
            total = total + i
        elif i % 7 == 0:
            total = total - 1
        else:
            total = total + 2
        i = i + 1
    return total

def g0121_str_score(s: str) -> int:
    score = 0
    for ch in s:
        if ch == "a":
            score = score + 3
        elif ch == "b":
            score = score + 2
        else:
            score = score + 1
    return score

def g0122_dict_hist(n: int) -> int:
    hist: dict[int, int] = {}
    i = 0
    while i < n:
        k = i % 11
        if k in hist:
            hist[k] = hist[k] + 1
        else:
            hist[k] = 1
        i = i + 1
    total = 0
    for k in hist:
        total = total + hist[k] * k
    return total

def g0123_list_fold(xs: list[int]) -> int:
    acc = 0
    for v in xs:
        acc = acc + v * v
    return acc

def g0124_float_mix(n: int) -> float:
    acc = 0.0
    i = 0
    while i < n:
        acc = acc + 1.0 / (i + 2)
        i = i + 1
    return acc

class g0125_Acc:
    base: int

    def __init__(self, base: int) -> None:
        self.base = base

    def step(self, x: int) -> int:
        self.base = self.base + x
        return self.base

    def total(self) -> int:
        return self.base

def g0126_loop_sum(n: int) -> int:
    total = 0
    i = 0
    while i < n:
        if i % 3 == 0:
            total = total + i
        elif i % 7 == 0:
            total = total - 1
        else:
            total = total + 2
        i = i + 1
    return total

def g0127_str_score(s: str) -> int:
    score = 0
    for ch in s:
        if ch == "a":
            score = score + 3
        elif ch == "b":
            score = score + 2
        else:
            score = score + 1
    return score

def g0128_dict_hist(n: int) -> int:
    hist: dict[int, int] = {}
    i = 0
    while i < n:
        k = i % 11
        if k in hist:
            hist[k] = hist[k] + 1
        else:
            hist[k] = 1
        i = i + 1
    total = 0
    for k in hist:
        total = total + hist[k] * k
    return total

def g0129_list_fold(xs: list[int]) -> int:
    acc = 0
    for v in xs:
        acc = acc + v * v
    return acc

def g0130_float_mix(n: int) -> float:
    acc = 0.0
    i = 0
    while i < n:
        acc = acc + 1.0 / (i + 2)
        i = i + 1
    return acc

class g0131_Acc:
    base: int

    def __init__(self, base: int) -> None:
        self.base = base

    def step(self, x: int) -> int:
        self.base = self.base + x
        return self.base

    def total(self) -> int:
        return self.base

def g0132_loop_sum(n: int) -> int:
    total = 0
    i = 0
    while i < n:
        if i % 3 == 0:
            total = total + i
        elif i % 7 == 0:
            total = total - 1
        else:
            total = total + 2
        i = i + 1
    return total

def g0133_str_score(s: str) -> int:
    score = 0
    for ch in s:
        if ch == "a":
            score = score + 3
        elif ch == "b":
            score = score + 2
        else:
            score = score + 1
    return score

def g0134_dict_hist(n: int) -> int:
    hist: dict[int, int] = {}
    i = 0
    while i < n:
        k = i % 11
        if k in hist:
            hist[k] = hist[k] + 1
        else:
            hist[k] = 1
        i = i + 1
    total = 0
    for k in hist:
        total = total + hist[k] * k
    return total

def g0135_list_fold(xs: list[int]) -> int:
    acc = 0
    for v in xs:
        acc = acc + v * v
    return acc

def g0136_float_mix(n: int) -> float:
    acc = 0.0
    i = 0
    while i < n:
        acc = acc + 1.0 / (i + 2)
        i = i + 1
    return acc

class g0137_Acc:
    base: int

    def __init__(self, base: int) -> None:
        self.base = base

    def step(self, x: int) -> int:
        self.base = self.base + x
        return self.base

    def total(self) -> int:
        return self.base

def g0138_loop_sum(n: int) -> int:
    total = 0
    i = 0
    while i < n:
        if i % 3 == 0:
            total = total + i
        elif i % 7 == 0:
            total = total - 1
        else:
            total = total + 2
        i = i + 1
    return total

def g0139_str_score(s: str) -> int:
    score = 0
    for ch in s:
        if ch == "a":
            score = score + 3
        elif ch == "b":
            score = score + 2
        else:
            score = score + 1
    return score

def g0140_dict_hist(n: int) -> int:
    hist: dict[int, int] = {}
    i = 0
    while i < n:
        k = i % 11
        if k in hist:
            hist[k] = hist[k] + 1
        else:
            hist[k] = 1
        i = i + 1
    total = 0
    for k in hist:
        total = total + hist[k] * k
    return total

def g0141_list_fold(xs: list[int]) -> int:
    acc = 0
    for v in xs:
        acc = acc + v * v
    return acc

def g0142_float_mix(n: int) -> float:
    acc = 0.0
    i = 0
    while i < n:
        acc = acc + 1.0 / (i + 2)
        i = i + 1
    return acc

class g0143_Acc:
    base: int

    def __init__(self, base: int) -> None:
        self.base = base

    def step(self, x: int) -> int:
        self.base = self.base + x
        return self.base

    def total(self) -> int:
        return self.base

def g0144_loop_sum(n: int) -> int:
    total = 0
    i = 0
    while i < n:
        if i % 3 == 0:
            total = total + i
        elif i % 7 == 0:
            total = total - 1
        else:
            total = total + 2
        i = i + 1
    return total

def g0145_str_score(s: str) -> int:
    score = 0
    for ch in s:
        if ch == "a":
            score = score + 3
        elif ch == "b":
            score = score + 2
        else:
            score = score + 1
    return score

def g0146_dict_hist(n: int) -> int:
    hist: dict[int, int] = {}
    i = 0
    while i < n:
        k = i % 11
        if k in hist:
            hist[k] = hist[k] + 1
        else:
            hist[k] = 1
        i = i + 1
    total = 0
    for k in hist:
        total = total + hist[k] * k
    return total

def g0147_list_fold(xs: list[int]) -> int:
    acc = 0
    for v in xs:
        acc = acc + v * v
    return acc

def g0148_float_mix(n: int) -> float:
    acc = 0.0
    i = 0
    while i < n:
        acc = acc + 1.0 / (i + 2)
        i = i + 1
    return acc

class g0149_Acc:
    base: int

    def __init__(self, base: int) -> None:
        self.base = base

    def step(self, x: int) -> int:
        self.base = self.base + x
        return self.base

    def total(self) -> int:
        return self.base

def g0150_loop_sum(n: int) -> int:
    total = 0
    i = 0
    while i < n:
        if i % 3 == 0:
            total = total + i
        elif i % 7 == 0:
            total = total - 1
        else:
            total = total + 2
        i = i + 1
    return total

def g0151_str_score(s: str) -> int:
    score = 0
    for ch in s:
        if ch == "a":
            score = score + 3
        elif ch == "b":
            score = score + 2
        else:
            score = score + 1
    return score

def g0152_dict_hist(n: int) -> int:
    hist: dict[int, int] = {}
    i = 0
    while i < n:
        k = i % 11
        if k in hist:
            hist[k] = hist[k] + 1
        else:
            hist[k] = 1
        i = i + 1
    total = 0
    for k in hist:
        total = total + hist[k] * k
    return total

def g0153_list_fold(xs: list[int]) -> int:
    acc = 0
    for v in xs:
        acc = acc + v * v
    return acc

def g0154_float_mix(n: int) -> float:
    acc = 0.0
    i = 0
    while i < n:
        acc = acc + 1.0 / (i + 2)
        i = i + 1
    return acc

class g0155_Acc:
    base: int

    def __init__(self, base: int) -> None:
        self.base = base

    def step(self, x: int) -> int:
        self.base = self.base + x
        return self.base

    def total(self) -> int:
        return self.base

def g0156_loop_sum(n: int) -> int:
    total = 0
    i = 0
    while i < n:
        if i % 3 == 0:
            total = total + i
        elif i % 7 == 0:
            total = total - 1
        else:
            total = total + 2
        i = i + 1
    return total

def g0157_str_score(s: str) -> int:
    score = 0
    for ch in s:
        if ch == "a":
            score = score + 3
        elif ch == "b":
            score = score + 2
        else:
            score = score + 1
    return score

def g0158_dict_hist(n: int) -> int:
    hist: dict[int, int] = {}
    i = 0
    while i < n:
        k = i % 11
        if k in hist:
            hist[k] = hist[k] + 1
        else:
            hist[k] = 1
        i = i + 1
    total = 0
    for k in hist:
        total = total + hist[k] * k
    return total

def g0159_list_fold(xs: list[int]) -> int:
    acc = 0
    for v in xs:
        acc = acc + v * v
    return acc

def g0160_float_mix(n: int) -> float:
    acc = 0.0
    i = 0
    while i < n:
        acc = acc + 1.0 / (i + 2)
        i = i + 1
    return acc

class g0161_Acc:
    base: int

    def __init__(self, base: int) -> None:
        self.base = base

    def step(self, x: int) -> int:
        self.base = self.base + x
        return self.base

    def total(self) -> int:
        return self.base

def g0162_loop_sum(n: int) -> int:
    total = 0
    i = 0
    while i < n:
        if i % 3 == 0:
            total = total + i
        elif i % 7 == 0:
            total = total - 1
        else:
            total = total + 2
        i = i + 1
    return total

def g0163_str_score(s: str) -> int:
    score = 0
    for ch in s:
        if ch == "a":
            score = score + 3
        elif ch == "b":
            score = score + 2
        else:
            score = score + 1
    return score

def g0164_dict_hist(n: int) -> int:
    hist: dict[int, int] = {}
    i = 0
    while i < n:
        k = i % 11
        if k in hist:
            hist[k] = hist[k] + 1
        else:
            hist[k] = 1
        i = i + 1
    total = 0
    for k in hist:
        total = total + hist[k] * k
    return total

def g0165_list_fold(xs: list[int]) -> int:
    acc = 0
    for v in xs:
        acc = acc + v * v
    return acc

def g0166_float_mix(n: int) -> float:
    acc = 0.0
    i = 0
    while i < n:
        acc = acc + 1.0 / (i + 2)
        i = i + 1
    return acc

class g0167_Acc:
    base: int

    def __init__(self, base: int) -> None:
        self.base = base

    def step(self, x: int) -> int:
        self.base = self.base + x
        return self.base

    def total(self) -> int:
        return self.base

def g0168_loop_sum(n: int) -> int:
    total = 0
    i = 0
    while i < n:
        if i % 3 == 0:
            total = total + i
        elif i % 7 == 0:
            total = total - 1
        else:
            total = total + 2
        i = i + 1
    return total

def g0169_str_score(s: str) -> int:
    score = 0
    for ch in s:
        if ch == "a":
            score = score + 3
        elif ch == "b":
            score = score + 2
        else:
            score = score + 1
    return score

def g0170_dict_hist(n: int) -> int:
    hist: dict[int, int] = {}
    i = 0
    while i < n:
        k = i % 11
        if k in hist:
            hist[k] = hist[k] + 1
        else:
            hist[k] = 1
        i = i + 1
    total = 0
    for k in hist:
        total = total + hist[k] * k
    return total

def g0171_list_fold(xs: list[int]) -> int:
    acc = 0
    for v in xs:
        acc = acc + v * v
    return acc

def g0172_float_mix(n: int) -> float:
    acc = 0.0
    i = 0
    while i < n:
        acc = acc + 1.0 / (i + 2)
        i = i + 1
    return acc

class g0173_Acc:
    base: int

    def __init__(self, base: int) -> None:
        self.base = base

    def step(self, x: int) -> int:
        self.base = self.base + x
        return self.base

    def total(self) -> int:
        return self.base

def g0174_loop_sum(n: int) -> int:
    total = 0
    i = 0
    while i < n:
        if i % 3 == 0:
            total = total + i
        elif i % 7 == 0:
            total = total - 1
        else:
            total = total + 2
        i = i + 1
    return total

def g0175_str_score(s: str) -> int:
    score = 0
    for ch in s:
        if ch == "a":
            score = score + 3
        elif ch == "b":
            score = score + 2
        else:
            score = score + 1
    return score

def g0176_dict_hist(n: int) -> int:
    hist: dict[int, int] = {}
    i = 0
    while i < n:
        k = i % 11
        if k in hist:
            hist[k] = hist[k] + 1
        else:
            hist[k] = 1
        i = i + 1
    total = 0
    for k in hist:
        total = total + hist[k] * k
    return total

def g0177_list_fold(xs: list[int]) -> int:
    acc = 0
    for v in xs:
        acc = acc + v * v
    return acc

def g0178_float_mix(n: int) -> float:
    acc = 0.0
    i = 0
    while i < n:
        acc = acc + 1.0 / (i + 2)
        i = i + 1
    return acc

class g0179_Acc:
    base: int

    def __init__(self, base: int) -> None:
        self.base = base

    def step(self, x: int) -> int:
        self.base = self.base + x
        return self.base

    def total(self) -> int:
        return self.base

def g0180_loop_sum(n: int) -> int:
    total = 0
    i = 0
    while i < n:
        if i % 3 == 0:
            total = total + i
        elif i % 7 == 0:
            total = total - 1
        else:
            total = total + 2
        i = i + 1
    return total

def g0181_str_score(s: str) -> int:
    score = 0
    for ch in s:
        if ch == "a":
            score = score + 3
        elif ch == "b":
            score = score + 2
        else:
            score = score + 1
    return score

def g0182_dict_hist(n: int) -> int:
    hist: dict[int, int] = {}
    i = 0
    while i < n:
        k = i % 11
        if k in hist:
            hist[k] = hist[k] + 1
        else:
            hist[k] = 1
        i = i + 1
    total = 0
    for k in hist:
        total = total + hist[k] * k
    return total

def g0183_list_fold(xs: list[int]) -> int:
    acc = 0
    for v in xs:
        acc = acc + v * v
    return acc

def g0184_float_mix(n: int) -> float:
    acc = 0.0
    i = 0
    while i < n:
        acc = acc + 1.0 / (i + 2)
        i = i + 1
    return acc

class g0185_Acc:
    base: int

    def __init__(self, base: int) -> None:
        self.base = base

    def step(self, x: int) -> int:
        self.base = self.base + x
        return self.base

    def total(self) -> int:
        return self.base

def g0186_loop_sum(n: int) -> int:
    total = 0
    i = 0
    while i < n:
        if i % 3 == 0:
            total = total + i
        elif i % 7 == 0:
            total = total - 1
        else:
            total = total + 2
        i = i + 1
    return total

def g0187_str_score(s: str) -> int:
    score = 0
    for ch in s:
        if ch == "a":
            score = score + 3
        elif ch == "b":
            score = score + 2
        else:
            score = score + 1
    return score

def g0188_dict_hist(n: int) -> int:
    hist: dict[int, int] = {}
    i = 0
    while i < n:
        k = i % 11
        if k in hist:
            hist[k] = hist[k] + 1
        else:
            hist[k] = 1
        i = i + 1
    total = 0
    for k in hist:
        total = total + hist[k] * k
    return total

def g0189_list_fold(xs: list[int]) -> int:
    acc = 0
    for v in xs:
        acc = acc + v * v
    return acc

def g0190_float_mix(n: int) -> float:
    acc = 0.0
    i = 0
    while i < n:
        acc = acc + 1.0 / (i + 2)
        i = i + 1
    return acc

class g0191_Acc:
    base: int

    def __init__(self, base: int) -> None:
        self.base = base

    def step(self, x: int) -> int:
        self.base = self.base + x
        return self.base

    def total(self) -> int:
        return self.base

def g0192_loop_sum(n: int) -> int:
    total = 0
    i = 0
    while i < n:
        if i % 3 == 0:
            total = total + i
        elif i % 7 == 0:
            total = total - 1
        else:
            total = total + 2
        i = i + 1
    return total

def g0193_str_score(s: str) -> int:
    score = 0
    for ch in s:
        if ch == "a":
            score = score + 3
        elif ch == "b":
            score = score + 2
        else:
            score = score + 1
    return score

def g0194_dict_hist(n: int) -> int:
    hist: dict[int, int] = {}
    i = 0
    while i < n:
        k = i % 11
        if k in hist:
            hist[k] = hist[k] + 1
        else:
            hist[k] = 1
        i = i + 1
    total = 0
    for k in hist:
        total = total + hist[k] * k
    return total

def g0195_list_fold(xs: list[int]) -> int:
    acc = 0
    for v in xs:
        acc = acc + v * v
    return acc

def g0196_float_mix(n: int) -> float:
    acc = 0.0
    i = 0
    while i < n:
        acc = acc + 1.0 / (i + 2)
        i = i + 1
    return acc

class g0197_Acc:
    base: int

    def __init__(self, base: int) -> None:
        self.base = base

    def step(self, x: int) -> int:
        self.base = self.base + x
        return self.base

    def total(self) -> int:
        return self.base

def g0198_loop_sum(n: int) -> int:
    total = 0
    i = 0
    while i < n:
        if i % 3 == 0:
            total = total + i
        elif i % 7 == 0:
            total = total - 1
        else:
            total = total + 2
        i = i + 1
    return total

def g0199_str_score(s: str) -> int:
    score = 0
    for ch in s:
        if ch == "a":
            score = score + 3
        elif ch == "b":
            score = score + 2
        else:
            score = score + 1
    return score

def g0200_dict_hist(n: int) -> int:
    hist: dict[int, int] = {}
    i = 0
    while i < n:
        k = i % 11
        if k in hist:
            hist[k] = hist[k] + 1
        else:
            hist[k] = 1
        i = i + 1
    total = 0
    for k in hist:
        total = total + hist[k] * k
    return total

def g0201_list_fold(xs: list[int]) -> int:
    acc = 0
    for v in xs:
        acc = acc + v * v
    return acc

def g0202_float_mix(n: int) -> float:
    acc = 0.0
    i = 0
    while i < n:
        acc = acc + 1.0 / (i + 2)
        i = i + 1
    return acc

class g0203_Acc:
    base: int

    def __init__(self, base: int) -> None:
        self.base = base

    def step(self, x: int) -> int:
        self.base = self.base + x
        return self.base

    def total(self) -> int:
        return self.base

def g0204_loop_sum(n: int) -> int:
    total = 0
    i = 0
    while i < n:
        if i % 3 == 0:
            total = total + i
        elif i % 7 == 0:
            total = total - 1
        else:
            total = total + 2
        i = i + 1
    return total

def g0205_str_score(s: str) -> int:
    score = 0
    for ch in s:
        if ch == "a":
            score = score + 3
        elif ch == "b":
            score = score + 2
        else:
            score = score + 1
    return score

def g0206_dict_hist(n: int) -> int:
    hist: dict[int, int] = {}
    i = 0
    while i < n:
        k = i % 11
        if k in hist:
            hist[k] = hist[k] + 1
        else:
            hist[k] = 1
        i = i + 1
    total = 0
    for k in hist:
        total = total + hist[k] * k
    return total

def g0207_list_fold(xs: list[int]) -> int:
    acc = 0
    for v in xs:
        acc = acc + v * v
    return acc

def g0208_float_mix(n: int) -> float:
    acc = 0.0
    i = 0
    while i < n:
        acc = acc + 1.0 / (i + 2)
        i = i + 1
    return acc

class g0209_Acc:
    base: int

    def __init__(self, base: int) -> None:
        self.base = base

    def step(self, x: int) -> int:
        self.base = self.base + x
        return self.base

    def total(self) -> int:
        return self.base

def g0210_loop_sum(n: int) -> int:
    total = 0
    i = 0
    while i < n:
        if i % 3 == 0:
            total = total + i
        elif i % 7 == 0:
            total = total - 1
        else:
            total = total + 2
        i = i + 1
    return total

def g0211_str_score(s: str) -> int:
    score = 0
    for ch in s:
        if ch == "a":
            score = score + 3
        elif ch == "b":
            score = score + 2
        else:
            score = score + 1
    return score

def g0212_dict_hist(n: int) -> int:
    hist: dict[int, int] = {}
    i = 0
    while i < n:
        k = i % 11
        if k in hist:
            hist[k] = hist[k] + 1
        else:
            hist[k] = 1
        i = i + 1
    total = 0
    for k in hist:
        total = total + hist[k] * k
    return total

def g0213_list_fold(xs: list[int]) -> int:
    acc = 0
    for v in xs:
        acc = acc + v * v
    return acc

def g0214_float_mix(n: int) -> float:
    acc = 0.0
    i = 0
    while i < n:
        acc = acc + 1.0 / (i + 2)
        i = i + 1
    return acc

class g0215_Acc:
    base: int

    def __init__(self, base: int) -> None:
        self.base = base

    def step(self, x: int) -> int:
        self.base = self.base + x
        return self.base

    def total(self) -> int:
        return self.base

def g0216_loop_sum(n: int) -> int:
    total = 0
    i = 0
    while i < n:
        if i % 3 == 0:
            total = total + i
        elif i % 7 == 0:
            total = total - 1
        else:
            total = total + 2
        i = i + 1
    return total

def g0217_str_score(s: str) -> int:
    score = 0
    for ch in s:
        if ch == "a":
            score = score + 3
        elif ch == "b":
            score = score + 2
        else:
            score = score + 1
    return score

def g0218_dict_hist(n: int) -> int:
    hist: dict[int, int] = {}
    i = 0
    while i < n:
        k = i % 11
        if k in hist:
            hist[k] = hist[k] + 1
        else:
            hist[k] = 1
        i = i + 1
    total = 0
    for k in hist:
        total = total + hist[k] * k
    return total

def g0219_list_fold(xs: list[int]) -> int:
    acc = 0
    for v in xs:
        acc = acc + v * v
    return acc

def g0220_float_mix(n: int) -> float:
    acc = 0.0
    i = 0
    while i < n:
        acc = acc + 1.0 / (i + 2)
        i = i + 1
    return acc


# ---- driver (deterministic; exercises a sample of the corpus) ----
acc: int = 0
acc = acc + k00m06_bisect_left([1, 2, 3, 5, 8, 13], 5)
acc = acc + g0000_loop_sum(500)
acc = acc + g0001_str_score("aabbccddeeffgghhiijj")
acc = acc + g0002_dict_hist(64)
acc = acc + g0003_list_fold([1, 2, 3, 4, 5, 6, 7, 8])
acc = acc + int(g0004_float_mix(100) * 1000.0)
acc = acc + g0005_Acc(3).step(4)
acc = acc + g0006_loop_sum(500)
acc = acc + g0007_str_score("aabbccddeeffgghhiijj")
print("scale-ok", acc)
# pad
# pad
# pad
# pad
# pad
# pad
# pad
# pad
# pad
# pad
# pad
# pad
