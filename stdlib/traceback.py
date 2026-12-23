"""traceback —— 异常栈格式化（P4 块3，PYADAMAS_LANG_GAPS，纯 pyadamas 源码）。

sys.exc_info() 取当前异常上下文，__pa_tb_frames(tb) 物化帧链
（list[(file, line, func)]，外→内），源行运行期读文件 + 模块级缓存。

本次补齐：extract_tb / format_list / format_tb / format_exception（3.14
单参新式与旧式 (etype, value, tb) 两种调用）/ format_exception_only /
print_tb / print_exception / print_exc / print_list / clear_frames；
limit 语义对齐 CPython：None 表示不限制帧数，负数取末尾 -limit 帧，
0 不输出帧。

CPython 对拍口径（docs/lang-gaps-landing.md §8 块3）：
- 与 CPython 3.14 **PYTHONNODEBUGRANGES=1**（-X no_debug_ranges）逐字节
  一致：3.13+ 默认给调用行加 ~~~^^^ 锚点，pa 的调试表只有行号没有列范围，
  锚点场景文档化边界（显式 raise 行本身无锚点，调用行锚点不复刻）。
- 帧函数名：<module>（模块体）/ 裸函数名 / 裸方法名（codegen 门控开时
  填 debug_name）；内部包装帧（构造/绑定方法）不进栈。
- 门控关时帧捕获不启用：exc_info 仍返回 (类值, 异常值, tb)，但 tb 帧链
  为空——format_exc 只有头尾没有帧（与 suppress 的门控语义同口径）。
  入口模块出现 `import traceback` / `from traceback import ...` 时编译器
  自动开启门控（运行期/编译器行为，不在本文件控制）。
- format_exc / format_exception 只格式化当前异常；__cause__/__context__ 链
  的递归格式化不在本轮（ExcValue 带 cause 但 tb 链只有一份）。
- print_* 写 sys.stderr 默认；file= 支持 sys.stdout/sys.stderr 与带
  .write() 的类实例（如 io.StringIO），显式传入的裸 file 对象不在动态
  方法分派范围内。
- extract_tb 返回 (file, line, func, src) 四元组列表（CPython 是
  FrameSummary 对象，pa 没有运行期属性面，元组口径）；format_list 只接受
  这种四元组。
- 新式 format_exception(instance) 在没有当前异常上下文时（在 except 之外
  构造的异常实例），用内置异常 isinstance 链取类型名；自定义异常实例在
  except 之外无法拿到类名（运行期异常值不暴露 __class__），文档化边界。
- extract_stack / print_stack / format_stack / TracebackException 需要
  调用栈帧内省，未实现。
"""
import sys

_src_cache: dict[str, list[str]] = {}


def _source_line(filename: str, lineno: int) -> str:
    """读源文件第 lineno 行（strip 后）；读不到返回空串（CPython 同口径）。"""
    if filename not in _src_cache:
        try:
            f = open(filename, "r")
            _src_cache[filename] = f.readlines()
            f.close()
        except OSError:
            _src_cache[filename] = []
    lines: list[str] = _src_cache[filename]
    if lineno < 1 or lineno > len(lines):
        return ""
    return lines[lineno - 1].strip()


def _class_name_from_token(t: Any) -> str:
    s = str(t)
    if s.startswith("<class '") and s.endswith("'>"):
        inner = s[8:len(s) - 2]
        dot = inner.rfind(".")
        if dot >= 0:
            return inner[dot + 1:]
        return inner
    return s


def _builtin_exc_name(v: Any) -> str:
    if isinstance(v, FileNotFoundError):
        return "FileNotFoundError"
    if isinstance(v, PermissionError):
        return "PermissionError"
    if isinstance(v, IsADirectoryError):
        return "IsADirectoryError"
    if isinstance(v, ZeroDivisionError):
        return "ZeroDivisionError"
    if isinstance(v, OverflowError):
        return "OverflowError"
    if isinstance(v, UnicodeDecodeError):
        return "UnicodeDecodeError"
    if isinstance(v, UnicodeEncodeError):
        return "UnicodeEncodeError"
    if isinstance(v, ValueError):
        return "ValueError"
    if isinstance(v, TypeError):
        return "TypeError"
    if isinstance(v, KeyError):
        return "KeyError"
    if isinstance(v, IndexError):
        return "IndexError"
    if isinstance(v, LookupError):
        return "LookupError"
    if isinstance(v, RuntimeError):
        return "RuntimeError"
    if isinstance(v, RecursionError):
        return "RecursionError"
    if isinstance(v, NotImplementedError):
        return "NotImplementedError"
    if isinstance(v, AttributeError):
        return "AttributeError"
    if isinstance(v, NameError):
        return "NameError"
    if isinstance(v, AssertionError):
        return "AssertionError"
    if isinstance(v, OSError):
        return "OSError"
    if isinstance(v, ImportError):
        return "ImportError"
    if isinstance(v, MemoryError):
        return "MemoryError"
    if isinstance(v, StopIteration):
        return "StopIteration"
    if isinstance(v, ArithmeticError):
        return "ArithmeticError"
    if isinstance(v, SyntaxError):
        return "SyntaxError"
    if isinstance(v, EOFError):
        return "EOFError"
    if isinstance(v, SystemExit):
        return "SystemExit"
    if isinstance(v, KeyboardInterrupt):
        return "KeyboardInterrupt"
    if isinstance(v, GeneratorExit):
        return "GeneratorExit"
    if isinstance(v, BaseException):
        return "Exception"
    return "Exception"


def _exc_name_of_instance(v: Any) -> str:
    if v is None:
        return "NoneType"
    t0, v0, tb0 = sys.exc_info()
    if v0 is not None and v0 is v and t0 is not None:
        return _class_name_from_token(t0)
    return _builtin_exc_name(v)


def _raw_frames(tb: Any) -> list[tuple[str, int, str, str]]:
    out: list[tuple[str, int, str, str]] = []
    for fr in __pa_tb_frames(tb):
        file: str = fr[0]
        line: int = fr[1]
        func: str = fr[2]
        out.append((file, line, func, _source_line(file, line)))
    return out


_NO_LIMIT = -2147483648


def _apply_limit(frames: list[tuple[str, int, str, str]],
                 limit: unknown) -> list[tuple[str, int, str, str]]:
    if limit is None:
        return frames
    if not isinstance(limit, int):
        limit = int(limit)
    if limit == _NO_LIMIT:
        return frames
    out: list[tuple[str, int, str, str]] = []
    n = len(frames)
    if limit >= 0:
        i = 0
        while i < n and i < limit:
            out.append(frames[i])
            i = i + 1
        return out
    start = n + limit
    if start < 0:
        start = 0
    i = start
    while i < n:
        out.append(frames[i])
        i = i + 1
    return out


def extract_tb(tb: unknown, limit: unknown = _NO_LIMIT) -> list[tuple[str, int, str, str]]:
    """帧链物化成 (file, line, func, 源行) 列表，外→内；None 不限制帧数。"""
    return _apply_limit(_raw_frames(tb), limit)


def _format_frame(file: str, line: int, func: str, src: str) -> str:
    out = '  File "' + file + '", line ' + str(line) + ", in " + func + "\n"
    if src != "":
        out = out + "    " + src + "\n"
    return out


def format_list(extracted_list: list) -> list[str]:
    """把 extract_tb 产出的四元组列表格式化成逐帧字符串列表。"""
    out: list[str] = []
    for item in extracted_list:
        file: str = item[0]
        line: int = item[1]
        func: str = item[2]
        src: str = item[3]
        out.append(_format_frame(file, line, func, src))
    return out


def format_tb(tb: Any, limit: unknown = _NO_LIMIT) -> list[str]:
    """format 一个 traceback 对象，返回逐帧字符串列表。"""
    return format_list(extract_tb(tb, limit))


def format_exception_only(exc: Any, value: Any = None,
                          show_group: bool = False) -> list[str]:
    """只格式化异常行（Name: msg）。支持 3.14 单参与旧式 (etype, value)。"""
    if value is None:
        v = exc
        if v is None:
            return ["NoneType: None\n"]
        name = _exc_name_of_instance(v)
    else:
        v = value
        if exc is None:
            name = _exc_name_of_instance(v)
        else:
            name = _class_name_from_token(exc)
    if v is None:
        return ["NoneType: None\n"]
    msg = str(v)
    if msg != "":
        return [name + ": " + msg + "\n"]
    return [name + "\n"]


def _format_exception_impl(name: str, v: Any, tb: Any, limit: unknown) -> list[str]:
    out: list[str] = []
    frames = _apply_limit(_raw_frames(tb), limit)
    if len(frames) > 0:
        out.append("Traceback (most recent call last):\n")
        for fr in frames:
            out.append(_format_frame(fr[0], fr[1], fr[2], fr[3]))
    msg = str(v)
    if msg != "":
        out.append(name + ": " + msg + "\n")
    else:
        out.append(name + "\n")
    return out


def format_exception(exc: Any, value: Any = None, tb: Any = None,
                     limit: unknown = _NO_LIMIT, chain: bool = True) -> list[str]:
    """格式化异常与 traceback 行列表；支持 3.14 单参和旧式 (etype, value, tb)。"""
    if value is None:
        v = exc
        if v is None:
            return ["NoneType: None\n"]
        name = _exc_name_of_instance(v)
        use_tb = tb
        if use_tb is None:
            t0, v0, tb0 = sys.exc_info()
            if v0 is not None and v0 is v:
                use_tb = tb0
        return _format_exception_impl(name, v, use_tb, limit)
    if exc is None:
        name = _exc_name_of_instance(value)
    else:
        name = _class_name_from_token(exc)
    return _format_exception_impl(name, value, tb, limit)


def format_exc(limit: unknown = _NO_LIMIT, chain: bool = True) -> str:
    """当前异常的完整 traceback 文本（含尾换行）；outside except →
    'NoneType: None\n'（CPython 口径）。"""
    t, v, tb = sys.exc_info()
    if t is None:
        return "NoneType: None\n"
    out = ""
    frames = _apply_limit(_raw_frames(tb), limit)
    if len(frames) > 0:
        out = "Traceback (most recent call last):\n"
    for fr in frames:
        out = out + _format_frame(fr[0], fr[1], fr[2], fr[3])
    name = _class_name_from_token(t)
    msg = str(v)
    if msg != "":
        out = out + name + ": " + msg + "\n"
    else:
        out = out + name + "\n"
    return out


def _write_out(file: Any, text: str) -> None:
    if file is None or file is sys.stderr:
        sys.stderr.write(text)
    elif file is sys.stdout:
        sys.stdout.write(text)
    else:
        file.write(text)


def print_tb(tb: Any, limit: unknown = _NO_LIMIT, file: Any = None) -> None:
    text = "".join(format_tb(tb, limit))
    _write_out(file, text)


def print_list(extracted_list: list, file: Any = None) -> None:
    text = "".join(format_list(extracted_list))
    _write_out(file, text)


def print_exception(exc: Any, value: Any = None, tb: Any = None,
                    limit: unknown = _NO_LIMIT, file: Any = None,
                    chain: bool = True) -> None:
    text = "".join(format_exception(exc, value, tb, limit, chain))
    _write_out(file, text)


def print_exc(limit: unknown = _NO_LIMIT, file: Any = None, chain: bool = True) -> None:
    """把当前异常 traceback 写到 sys.stderr（CPython print_exc 口径）。"""
    _write_out(file, format_exc(limit, chain))


def clear_frames(tb: Any) -> None:
    """占位：pa 的帧链由运行期物化，没有可清空的帧局部引用。"""
    pass
