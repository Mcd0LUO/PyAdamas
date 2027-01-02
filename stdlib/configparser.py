"""INI configuration parsing (subset of configparser).

Implements ConfigParser, RawConfigParser and SectionProxy: read / read_string /
read_file / read_dict, '[section]' headers with arbitrary trailing text,
'key=value' and 'key:value' pairs split at the leftmost delimiter, indented
continuation lines, blank lines inside multi-line values, full-line '#'/';'
comments, strict duplicate detection (strict=False lets the last one win),
sections/options/defaults/has_section/has_option/items/get, getint/getfloat/
getboolean, set/add_section/remove_section/remove_option/write, the mapping
protocol, and BasicInterpolation of %(key)s with a 10-level depth limit.

Design constraints:
- An omitted fallback (and an omitted read_file source) is encoded with the
  private string sentinel _UNSET: default arguments in PyAdamas accept literal
  constants only, so an object sentinel is impossible. The sentinel text can
  never be a user value, so "omitted" and an explicit None stay distinct.
- Omitting fallback in get/getint/getfloat/getboolean re-raises; an explicit
  fallback (None included) is returned as given.
- Error messages match CPython verbatim on the paths pinned by the existing
  tests ([line %2d], repr(line), the three interpolation messages); the other
  paths only need a reasonable message.
- strict=False does not raise on a duplicate section/option, but parse errors
  still raise ParsingError (same as CPython).
- Deliberately skipped and pinned by negative tests: allow_no_value (valueless
  options read as None), custom delimiters/comment_prefixes/
  inline_comment_prefixes, empty_lines_in_values=False, dict_type, converters,
  ExtendedInterpolation (${section:key}), popitem, allow_unnamed_section /
  UNNAMED_SECTION, MultilineContinuationError / UnnamedSectionDisabledError,
  and the .section/.option/.source attributes of error objects (only type and
  message are guaranteed).
- SectionProxy is created fresh for every c['sec'] (CPython caches proxies, so
  `is` does not hold here).
- get is statically typed as returning object (fallback may be any value);
  plain string use is unaffected, call str(...) before concatenating.
- Sections and options parsed before a failure stay in the parser (CPython's
  _read also commits first and raises afterwards, joining multi-line values in
  a finally block).
"""

import os
from os.path import exists

# Sentinel for an omitted fallback / read_file(source): default arguments in
# PyAdamas accept literal constants only, so a private string that can never
# appear in a config file is used instead (equality on it is stable by content).
_UNSET: str = "__configparser_unset_9f3c__"


def _is_unset(x: object) -> bool:
    """Test for the sentinel.

    A default-argument literal may not be the same object across compilation
    units, so compare with is first and then with ==.
    """
    if x is _UNSET:
        return True
    return x == _UNSET


DEFAULTSECT: str = "DEFAULT"
MAX_INTERPOLATION_DEPTH: int = 10
_NOVALUE: str = "\x00__configparser_no_value__"


def _preferred_encoding() -> str:
    """Approximate locale.getpreferredencoding(False) from POSIX locale variables."""
    loc: str = os.getenv("LC_ALL", "")
    if loc == "":
        loc = os.getenv("LC_CTYPE", "")
    if loc == "":
        loc = os.getenv("LANG", "")
    if loc == "":
        return "utf-8"
    at: int = loc.find("@")
    if at >= 0:
        loc = loc[0:at]
    if loc == "C" or loc == "POSIX":
        return "utf-8"
    dot: int = loc.find(".")
    if dot < 0 or dot + 1 >= len(loc):
        return "utf-8"
    enc: str = loc[dot + 1:len(loc)]
    norm: str = enc.lower().replace("_", "").replace("-", "")
    if norm == "utf8":
        return "utf-8"
    if norm == "latin1" or norm == "iso88591":
        return "latin-1"
    if norm == "gbk" or norm == "gb2312" or norm == "cp936":
        return "gbk"
    if norm == "gb18030":
        return "gb18030"
    if norm == "ascii" or norm == "usascii" or norm == "ansix341968":
        return "ascii"
    return enc


def _is_novalue(v: str) -> bool:
    return v == _NOVALUE


class Error(Exception):
    pass


class NoSectionError(Error):
    pass


class DuplicateSectionError(Error):
    pass


class DuplicateOptionError(Error):
    pass


class NoOptionError(Error):
    pass


class InterpolationError(Error):
    pass


class InterpolationMissingOptionError(InterpolationError):
    pass


class InterpolationSyntaxError(InterpolationError):
    pass


class InterpolationDepthError(InterpolationError):
    pass


class ParsingError(Error):
    pass


class MissingSectionHeaderError(ParsingError):
    pass


class InvalidWriteError(Error):
    pass


def _repr_str(s: str) -> str:
    """Reproduce CPython str repr for error messages.

    Double quotes are preferred when the text contains single but no double
    quotes.
    """
    quote: str = "'"
    has_sq: bool = False
    has_dq: bool = False
    for c in s:
        if c == "'":
            has_sq = True
        elif c == '"':
            has_dq = True
    if has_sq and not has_dq:
        quote = '"'
    out: str = quote
    for c in s:
        if c == "\\":
            out += "\\\\"
        elif c == "\n":
            out += "\\n"
        elif c == "\r":
            out += "\\r"
        elif c == "\t":
            out += "\\t"
        elif c == quote:
            out += "\\" + c
        else:
            out += c
    return out + quote


def _line_tag(lineno: int) -> str:
    n: str = str(lineno)
    if len(n) < 2:
        n = " " + n
    return "[line " + n + "]"


def _indent_of(line: str) -> int:
    i: int = 0
    while i < len(line):
        c: str = line[i]
        if c not in (" ", "\t"):
            break
        i += 1
    return i


class Interpolation:
    """Marker class: values pass through unchanged.

    Used by RawConfigParser and ConfigParser(interpolation=None).
    """


class BasicInterpolation(Interpolation):
    """Marker class: %(key)s interpolation.

    Implemented inline in the RawConfigParser value lookup path.
    """


class ExtendedInterpolation(Interpolation):
    """Marker class: ${section:option} / ${option} interpolation ($$ is a literal dollar sign)."""


class SectionProxy:
    """View of one section (returned by parser['sec']).

    The DEFAULT section exposes the default options.
    """

    parser: "RawConfigParser"
    name: str

    def __init__(self, parser: "RawConfigParser", name: str) -> None:
        self.parser = parser
        self.name = name

    def __repr__(self) -> str:
        return "<Section: " + self.name + ">"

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
        if not (self.parser.has_option(self.name, key) and
                self.parser.remove_option(self.name, key)):
            raise KeyError(key)

    def __contains__(self, key: Any) -> bool:
        return self.parser.has_option(self.name, key)

    def __len__(self) -> int:
        return len(self._options())

    def __iter__(self) -> object:
        return iter(self._options())

    def get(self, option: str, fallback: object = None, *, raw: bool = False,
            vars: object = None) -> object:
        return self.parser.get(self.name, option, raw=raw, vars=vars,
                               fallback=fallback)

    def getint(self, option: str, fallback: object = None, *,
               raw: bool = False, vars: object = None) -> object:
        return self.parser.getint(self.name, option, raw=raw, vars=vars,
                                  fallback=fallback)

    def getfloat(self, option: str, fallback: object = None, *,
                 raw: bool = False, vars: object = None) -> object:
        return self.parser.getfloat(self.name, option, raw=raw, vars=vars,
                                    fallback=fallback)

    def getboolean(self, option: str, fallback: object = None, *,
                   raw: bool = False, vars: object = None) -> bool:
        return self.parser.getboolean(self.name, option, raw=raw, vars=vars,
                                      fallback=fallback)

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

    def setdefault(self, key: str, default: str = "") -> str:
        if self.parser.has_option(self.name, key):
            return self[key]
        self[key] = default
        return default

    def pop(self, key: str,
            default: object = "__configparser_unset_9f3c__") -> object:
        if not self.parser.has_option(self.name, key):
            if _is_unset(default):
                raise KeyError(key)
            return default
        v: str = self[key]
        self.parser.remove_option(self.name, key)
        return v

    def clear(self) -> None:
        for k in list(self._options()):
            self.parser.remove_option(self.name, k)


class RawConfigParser:
    """INI parser without interpolation (or with an explicit BasicInterpolation)."""

    _sections: dict[str, dict[str, str]]
    _defaults: dict[str, str]
    _interp: bool
    _interp_kind: str
    _strict: bool
    _allow_no_value: bool
    _delimiters: list[str]
    _comment_prefixes: list[str]
    _inline_prefixes: list[str]
    _empty_lines: bool
    default_section: str

    def __init__(self, defaults: object = None,
                 dict_type: object = None,
                 allow_no_value: bool = False, *,
                 interpolation: object = "none",
                 strict: bool = True,
                 delimiters: object = None,
                 comment_prefixes: object = None,
                 inline_comment_prefixes: object = None,
                 empty_lines_in_values: bool = True,
                 default_section: str = "DEFAULT",
                 converters: object = None) -> None:
        self._sections = {}
        self._defaults = {}
        self._interp = isinstance(interpolation, BasicInterpolation) or \
            isinstance(interpolation, ExtendedInterpolation)
        self._interp_kind = "none"
        if isinstance(interpolation, ExtendedInterpolation):
            self._interp_kind = "extended"
        elif isinstance(interpolation, BasicInterpolation):
            self._interp_kind = "basic"
        elif isinstance(interpolation, str):
            if interpolation == "basic":
                self._interp = True
                self._interp_kind = "basic"
            elif interpolation == "extended":
                self._interp = True
                self._interp_kind = "extended"
        self._strict = strict
        self._allow_no_value = allow_no_value
        self._delimiters = ["=", ":"]
        if not (delimiters is None):
            dl: list[str] = []
            if isinstance(delimiters, str):
                dstr: str = delimiters
                for c in dstr:
                    dl.append(c)
            else:
                dl = delimiters
            self._delimiters = dl
        self._comment_prefixes = ["#", ";"]
        if not (comment_prefixes is None):
            cp: list[str] = []
            if isinstance(comment_prefixes, str):
                cp.append(comment_prefixes)
            else:
                cp = comment_prefixes
            self._comment_prefixes = cp
        self._inline_prefixes = []
        if not (inline_comment_prefixes is None):
            ip: list[str] = []
            if isinstance(inline_comment_prefixes, str):
                ip.append(inline_comment_prefixes)
            else:
                ip = inline_comment_prefixes
            self._inline_prefixes = ip
        self._empty_lines = empty_lines_in_values
        self.default_section = default_section
        self._install_defaults(defaults)

    def _install_defaults(self, defaults: object) -> None:
        # Lightweight contract: defaults values must already be str (CPython
        # calls str() on any value; the object representation layer in PyAdamas
        # crashes on str() of a non-str value, so nothing is converted here --
        # see the module header for the constraint).
        if defaults is None:
            return
        d: dict[str, str] = defaults
        for k in d:
            v: str = d[k]
            self._defaults[self.optionxform(k)] = v

    def optionxform(self, optionstr: str) -> str:
        return optionstr.lower()

    # -- Queries --------------------------------------------------------------

    def defaults(self) -> dict[str, str]:
        return self._defaults

    def sections(self) -> list[str]:
        return list(self._sections.keys())

    def add_section(self, section: str) -> None:
        if section == self.default_section:
            raise ValueError("Invalid section name: " + _repr_str(section))
        if section in self._sections:
            raise DuplicateSectionError("Section " + _repr_str(section) +
                                        " already exists")
        self._sections[section] = {}

    def has_section(self, section: str) -> bool:
        return section in self._sections

    def options(self, section: str) -> list[str]:
        if section not in self._sections:
            raise NoSectionError("No section: " + _repr_str(section))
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

    # -- Reading --------------------------------------------------------------

    def read(self, filenames: object, encoding: object = None) -> list[str]:
        files: list[str] = []
        if isinstance(filenames, str):
            one: str = filenames
            files.append(one)
        else:
            files = filenames
        enc: str = ""
        if encoding is None:
            enc = _preferred_encoding()
        else:
            wanted: str = encoding
            if len(wanted) > 0:
                enc = wanted
            else:
                enc = _preferred_encoding()
        out: list[str] = []
        for fn in files:
            if not exists(fn):
                continue
            try:
                f = open(fn, "r", encoding=enc)
                text: str = f.read()
                f.close()
            except OSError:
                continue
            self._read(text, fn)
            out.append(fn)
        return out

    def read_string(self, string: str, source: str = "<string>") -> None:
        self._read(string, source)

    def read_file(self, f: file,
                  source: object = "__configparser_unset_9f3c__") -> None:
        src: str = ""
        if _is_unset(source):
            try:
                src = f.name
            except AttributeError:
                src = "<???>"
        else:
            given: str = source
            src = given
        self._read(f.read(), src)

    def read_dict(self, dictionary: object, source: str = "<dict>") -> None:
        d: dict[str, dict[str, str]] = dictionary
        seen_secs: list[str] = []
        seen_opts: list[str] = []
        for sname in d:
            keys: dict[str, str] = d[sname]
            repeated: bool = sname in seen_secs
            if len(sname) > 0 and sname != self.default_section:
                if repeated:
                    if self._strict:
                        raise DuplicateSectionError(
                            "Section " + _repr_str(sname) + " already exists")
                elif sname not in self._sections:
                    self.add_section(sname)
                seen_secs.append(sname)
            for key in keys:
                k: str = self.optionxform(key)
                v: str = keys[key]
                if v is None:
                    v = ""
                pair: str = sname + "\x00" + k
                if self._strict and pair in seen_opts:
                    raise DuplicateOptionError(
                        "While reading from " + _repr_str(source) + ": option " +
                        _repr_str(k) + " in section " + _repr_str(sname) +
                        " already exists")
                seen_opts.append(pair)
                self.set(sname, k, str(v))

    def _read(self, text: str, source: str) -> None:
        if "\r" in text:
            text = text.replace("\r\n", "\n").replace("\r", "\n")
        secs: dict[str, dict[str, list[str]]] = {}
        defs: dict[str, list[str]] = {}
        cur: dict[str, list[str]] = {}
        seen_secs: list[str] = []
        seen_opts: list[str] = []
        have_section: bool = False
        has_opt: bool = False
        sectname: str = ""
        optname: str = ""
        indent_level: int = 0
        err_lines: list[int] = []
        err_texts: list[str] = []
        raw_lines: list[str] = text.split("\n")
        nraw: int = len(raw_lines)
        lineno: int = 0
        for raw in raw_lines:
            lineno += 1
            line: str = raw
            if lineno < nraw:
                line = raw + "\n"
            elif len(raw) == 0:
                continue
            trimmed: str = line.strip()
            clean: str = trimmed
            has_comments: bool = False
            if len(trimmed) > 0:
                for cp0 in self._comment_prefixes:
                    if len(cp0) > 0 and trimmed[:len(cp0)] == cp0:
                        clean = ""
                        has_comments = True
                        break
            if len(clean) > 0 and len(self._inline_prefixes) > 0:
                cut: int = -1
                kk: int = 0
                while kk < len(clean):
                    for ip0 in self._inline_prefixes:
                        if len(ip0) > 0 and clean[kk:kk + len(ip0)] == ip0:
                            if kk == 0 or clean[kk - 1] == " " or clean[kk - 1] == "\t":
                                if cut < 0:
                                    cut = kk
                    kk += 1
                if cut >= 0:
                    clean = clean[:cut].rstrip()
            if len(clean) == 0:
                if not has_comments and have_section and has_opt and optname in cur:
                    if self._empty_lines:
                        cur[optname].append("")
                    else:
                        has_opt = False
                        optname = ""
                continue
            cur_indent: int = _indent_of(line)
            # Continuation line: indented deeper than the previous key/section line
            if have_section and has_opt and cur_indent > indent_level:
                if optname in cur:
                    cur[optname].append(clean)
                continue
            indent_level = cur_indent
            # Section header: starts with '[' and has a later ']'; trailing text
            # after it is allowed (SECTCRE.match rule)
            if len(clean) >= 2 and clean[0] == "[":
                last: int = clean.rfind("]")
                if last >= 2:
                    sectname = clean[1:last]
                    has_opt = False
                    optname = ""
                    indent_level = cur_indent
                    have_section = True
                    if sectname == self.default_section:
                        cur = defs
                        continue
                    if sectname in seen_secs:
                        if self._strict:
                            raise DuplicateSectionError(
                                "While reading from " + _repr_str(source) + " " +
                                _line_tag(lineno) + ": section " +
                                _repr_str(sectname) + " already exists")
                    else:
                        seen_secs.append(sectname)
                    if sectname in secs:
                        cur = secs[sectname]
                    else:
                        cur = {}
                        secs[sectname] = cur
                    continue
            if not have_section:
                raise MissingSectionHeaderError(
                    "File contains no section headers.\nfile: " +
                    _repr_str(source) + ", line: " + str(lineno) + "\n" +
                    _repr_str(line))
            # Key/value line: split at the leftmost delimiter (default '=' / ':'),
            # rstrip the key and strip both ends of the value
            delim: int = -1
            for dc in self._delimiters:
                if len(dc) == 0:
                    continue
                p0: int = clean.find(dc)
                if p0 >= 0 and (delim < 0 or p0 < delim):
                    delim = p0
            if delim < 0:
                if self._allow_no_value:
                    opt0: str = clean.rstrip()
                    optname = self.optionxform(opt0)
                    if len(optname) == 0:
                        err_lines.append(lineno)
                        err_texts.append(line)
                        has_opt = False
                        continue
                    has_opt = True
                    pair0: str = sectname + "\x00" + optname
                    if self._strict and pair0 in seen_opts:
                        raise DuplicateOptionError(
                            "While reading from " + _repr_str(source) + " " +
                            _line_tag(lineno) + ": option " +
                            _repr_str(optname) + " in section " +
                            _repr_str(sectname) + " already exists")
                    seen_opts.append(pair0)
                    cur[optname] = [_NOVALUE]
                    continue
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
            pair: str = sectname + "\x00" + optname
            if self._strict and pair in seen_opts:
                raise DuplicateOptionError(
                    "While reading from " + _repr_str(source) + " " +
                    _line_tag(lineno) + ": option " + _repr_str(optname) +
                    " in section " + _repr_str(sectname) + " already exists")
            seen_opts.append(pair)
            cur[optname] = [val]
        # Commit (including multi-line join/rstrip): the parts parsed so far must
        # survive a parse error, as in CPython
        for sname in secs:
            merged: dict[str, str] = {}
            if sname in self._sections:
                prev: dict[str, str] = self._sections[sname]
                for k in prev:
                    merged[k] = prev[k]
            src: dict[str, list[str]] = secs[sname]
            for k in src:
                lst0: list[str] = src[k]
                if len(lst0) > 0 and _is_novalue(lst0[0]):
                    merged[k] = _NOVALUE
                else:
                    merged[k] = "\n".join(lst0).rstrip()
            self._sections[sname] = merged
        for k in defs:
            dlst: list[str] = defs[k]
            if len(dlst) > 0 and _is_novalue(dlst[0]):
                self._defaults[k] = _NOVALUE
            else:
                self._defaults[k] = "\n".join(dlst).rstrip()
        if len(err_lines) > 0:
            msg: str = "Source contains parsing errors: " + _repr_str(source)
            i: int = 0
            while i < len(err_lines):
                msg += "\n\t" + _line_tag(err_lines[i]) + ": " + _repr_str(
                    err_texts[i])
                i += 1
            raise ParsingError(msg)

    # -- Values ---------------------------------------------------------------

    def _unify_values(self, section: str, vars: object) -> dict[str, str]:
        d: dict[str, str] = {}
        if section == self.default_section:
            pass
        elif section not in self._sections:
            raise NoSectionError("No section: " + _repr_str(section))
        else:
            sec: dict[str, str] = self._sections[section]
            for k in sec:
                d[k] = sec[k]
        for k in self._defaults:
            if k not in d:
                d[k] = self._defaults[k]
        if not (vars is None):
            vd: dict[str, str] = vars
            for k in vd:
                v: str = vd[k]
                if v is None:
                    d[self.optionxform(k)] = ""
                else:
                    d[self.optionxform(k)] = str(v)
        return d

    def get(self, section: str, option: str, *, raw: bool = False,
            vars: object = None,
            fallback: object = "__configparser_unset_9f3c__") -> object:
        opt: str = self.optionxform(option)
        if vars is None:
            has_sec: bool = section != self.default_section
            sec: dict[str, str] = self._defaults
            if has_sec:
                if section not in self._sections:
                    if _is_unset(fallback):
                        raise NoSectionError("No section: " + _repr_str(section))
                    return fallback
                sec = self._sections[section]
            value: str = ""
            if has_sec and opt in sec:
                value = sec[opt]
            elif opt in self._defaults:
                value = self._defaults[opt]
            else:
                if _is_unset(fallback):
                    raise NoOptionError("No option " + _repr_str(opt) +
                                        " in section: " + _repr_str(section))
                return fallback
            if _is_novalue(value):
                return None
            if raw or not self._interp:
                return value
            if self._interp_kind == "extended":
                if "$" not in value:
                    return value
                d_ext: dict[str, str] = self._unify_values(section, None)
                return self._interp_ext(section, opt, value, d_ext, 1, value)
            if "%" not in value:
                return value
            accum: list[str] = []
            self._interp_some_fast(section, opt, accum, value, sec, has_sec, 1,
                                   value)
            return "".join(accum)
        try:
            d: dict[str, str] = self._unify_values(section, vars)
        except NoSectionError:
            if _is_unset(fallback):
                raise
            return fallback
        if opt not in d:
            if _is_unset(fallback):
                raise NoOptionError("No option " + _repr_str(opt) +
                                    " in section: " + _repr_str(section))
            return fallback
        value = d[opt]
        if _is_novalue(value):
            return None
        if raw:
            return value
        return self._interp_value(section, opt, value, d)

    def getint(self, section: str, option: str, *, raw: bool = False,
               vars: object = None,
               fallback: object = "__configparser_unset_9f3c__") -> object:
        try:
            v: object = self.get(section, option, raw=raw, vars=vars)
        except (NoSectionError, NoOptionError):
            if _is_unset(fallback):
                raise
            return fallback
        s: str = v
        return int(s)

    def getfloat(self, section: str, option: str, *, raw: bool = False,
                 vars: object = None,
                 fallback: object = "__configparser_unset_9f3c__") -> object:
        try:
            v: object = self.get(section, option, raw=raw, vars=vars)
        except (NoSectionError, NoOptionError):
            if _is_unset(fallback):
                raise
            return fallback
        s: str = v
        return float(s)

    def getboolean(self, section: str, option: str, *, raw: bool = False,
                   vars: object = None,
                   fallback: object = "__configparser_unset_9f3c__") -> bool:
        try:
            v: object = self.get(section, option, raw=raw, vars=vars)
        except (NoSectionError, NoOptionError):
            if _is_unset(fallback):
                raise
            return fallback
        s: str = v
        lv: str = s.lower()
        if lv == "1" or lv == "yes" or lv == "true" or lv == "on":
            return True
        if lv == "0" or lv == "no" or lv == "false" or lv == "off":
            return False
        raise ValueError("Not a boolean: " + s)

    def items(self, section: str, *, raw: bool = False,
              vars: object = None) -> list[tuple[str, str]]:
        d: dict[str, str] = {}
        for k in self._defaults:
            d[k] = self._defaults[k]
        if section != self.default_section:
            if section not in self._sections:
                raise NoSectionError("No section: " + _repr_str(section))
            sec: dict[str, str] = self._sections[section]
            for k in sec:
                d[k] = sec[k]
        orig: list[str] = list(d.keys())
        if not (vars is None):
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

    # -- Basic interpolation --------------------------------------------------

    def _interp_value(self, section: str, option: str, value: str,
                      d: dict[str, str]) -> str:
        if not self._interp:
            return value
        if self._interp_kind == "extended":
            return self._interp_ext(section, option, value, d, 1, value)
        accum: list[str] = []
        self._interp_some(section, option, accum, value, d, 1, value)
        return "".join(accum)

    def _interp_ext(self, section: str, option: str, rest: str,
                    d: dict[str, str], depth: int, rawval: str) -> str:
        if depth > MAX_INTERPOLATION_DEPTH:
            raise InterpolationDepthError(
                "Recursion limit exceeded in value substitution: option " +
                _repr_str(option) + " in section " + _repr_str(section) +
                " contains an interpolation key which cannot be substituted " +
                "in 10 steps. Raw value: " + _repr_str(rawval))
        out: list[str] = []
        i: int = 0
        n: int = len(rest)
        while i < n:
            c: str = rest[i]
            if c != "$":
                out.append(c)
                i += 1
                continue
            if i + 1 < n and rest[i + 1] == "$":
                out.append("$")
                i += 2
                continue
            if i + 1 < n and rest[i + 1] == "{":
                close: int = rest.find("}", i + 2)
                if close < 0:
                    raise InterpolationSyntaxError(
                        "bad interpolation variable reference " +
                        _repr_str(rest[i:]))
                key: str = rest[i + 2:close]
                if len(key) == 0:
                    raise InterpolationSyntaxError(
                        "bad interpolation variable reference " +
                        _repr_str(rest[i:close + 1]))
                colon: int = key.find(":")
                sec2: str = section
                opt2: str = key
                if colon >= 0:
                    sec2 = key[:colon]
                    opt2 = key[colon + 1:]
                opt2 = self.optionxform(opt2)
                val: str = ""
                found: bool = False
                d2: dict[str, str] = d
                if sec2 == section:
                    if opt2 in d:
                        val = d[opt2]
                        found = True
                else:
                    try:
                        d2 = self._unify_values(sec2, None)
                    except NoSectionError:
                        d2 = {}
                    if opt2 in d2:
                        val = d2[opt2]
                        found = True
                if not found:
                    raise InterpolationMissingOptionError(
                        "Bad value substitution: option " + _repr_str(option) +
                        " in section " + _repr_str(section) +
                        " contains an interpolation key " + _repr_str(key) +
                        " which is not a valid option name. Raw value: " +
                        _repr_str(rawval))
                if "$" in val:
                    out.append(self._interp_ext(sec2, opt2, val, d2,
                                                depth + 1, rawval))
                else:
                    out.append(val)
                i = close + 1
                continue
            out.append("$")
            i += 1
        return "".join(out)

    def _interp_some_fast(self, section: str, option: str, accum: list[str],
                          rest: str, sec: dict[str, str], has_sec: bool,
                          depth: int, rawval: str) -> None:
        if depth > 10:
            raise InterpolationDepthError(
                "Recursion limit exceeded in value substitution: option " +
                _repr_str(option) + " in section " + _repr_str(section) +
                " contains an interpolation key which cannot be substituted " +
                "in 10 steps. Raw value: " + _repr_str(rawval))
        while len(rest) > 0:
            p: int = rest.find("%")
            if p < 0:
                accum.append(rest)
                # break (not return): keep loop-exit slot release (see _interp_some).
                break
            if p > 0:
                accum.append(rest[:p])
            rest = rest[p:]
            c: str = rest[1:2]
            if c == "%":
                accum.append("%")
                rest = rest[2:]
                continue
            if c == "(":
                close: int = rest.find(")")
                ok: bool = False
                var: str = ""
                if close > 2 and close + 1 < len(rest) and rest[close + 1] == "s":
                    ok = True
                    var = rest[2:close]
                if not ok:
                    raise InterpolationSyntaxError(
                        "bad interpolation variable reference " + _repr_str(rest))
                rest = rest[close + 2:]
                var = self.optionxform(var)
                v: str = ""
                if has_sec and var in sec:
                    v = sec[var]
                elif var in self._defaults:
                    v = self._defaults[var]
                else:
                    raise InterpolationMissingOptionError(
                        "Bad value substitution: option " + _repr_str(option) +
                        " in section " + _repr_str(section) +
                        " contains an interpolation key " + _repr_str(var) +
                        " which is not a valid option name. Raw value: " +
                        _repr_str(rawval))
                if "%" in v:
                    self._interp_some_fast(section, option, accum, v, sec,
                                           has_sec, depth + 1, rawval)
                else:
                    accum.append(v)
                continue
            raise InterpolationSyntaxError(
                "'%' must be followed by '%' or '(', found: " + _repr_str(rest))

    def _interp_some(self, section: str, option: str, accum: list[str],
                     rest: str, d: dict[str, str], depth: int,
                     rawval: str) -> None:
        if depth > 10:
            raise InterpolationDepthError(
                "Recursion limit exceeded in value substitution: option " +
                _repr_str(option) + " in section " + _repr_str(section) +
                " contains an interpolation key which cannot be substituted " +
                "in 10 steps. Raw value: " + _repr_str(rawval))
        while len(rest) > 0:
            p: int = rest.find("%")
            if p < 0:
                accum.append(rest)
                # break (not return): the loop exit releases every local slot.
                # An early return degrades before the first heap write of var/v,
                # so the compiler's single-pass release_slots cannot see the
                # ownership marker and misses the dec (string RC leak). No
                # statements follow the loop, so break and return are equivalent.
                break
            if p > 0:
                accum.append(rest[:p])
            rest = rest[p:]
            c: str = rest[1:2]
            if c == "%":
                accum.append("%")
                rest = rest[2:]
                continue
            if c == "(":
                close: int = rest.find(")")
                ok: bool = False
                var: str = ""
                if close > 2 and close + 1 < len(rest) and rest[close + 1] == "s":
                    ok = True
                    var = rest[2:close]
                if not ok:
                    raise InterpolationSyntaxError(
                        "bad interpolation variable reference " + _repr_str(rest))
                rest = rest[close + 2:]
                var = self.optionxform(var)
                if var not in d:
                    raise InterpolationMissingOptionError(
                        "Bad value substitution: option " + _repr_str(option) +
                        " in section " + _repr_str(section) +
                        " contains an interpolation key " + _repr_str(var) +
                        " which is not a valid option name. Raw value: " +
                        _repr_str(rawval))
                v: str = d[var]
                if "%" in v:
                    self._interp_some(section, option, accum, v, d, depth + 1,
                                      rawval)
                else:
                    accum.append(v)
                continue
            raise InterpolationSyntaxError(
                "'%' must be followed by '%' or '(', found: " + _repr_str(rest))

    # -- Mutation -------------------------------------------------------------

    def set(self, section: str, option: str, value: str = "") -> None:
        if len(value) > 0 and self._interp:
            if self._interp_kind == "extended":
                self._check_interp_syntax_ext(value)
            else:
                self._check_interp_syntax(value)
        if len(section) == 0 or section == self.default_section:
            self._defaults[self.optionxform(option)] = value
            return
        if section not in self._sections:
            raise NoSectionError("No section: " + _repr_str(section))
        sec: dict[str, str] = self._sections[section]
        sec[self.optionxform(option)] = value

    def _check_interp_syntax(self, value: str) -> None:
        if "%" not in value:
            return
        tmp: str = value.replace("%%", "")
        i: int = 0
        n: int = len(tmp)
        out_len: int = 0
        while i < n:
            pct: int = tmp.find("%", i)
            if pct < 0:
                break
            out_len += pct - i
            if pct + 1 < n and tmp[pct + 1] == "(":
                close: int = tmp.find(")", pct + 2)
                if close > pct + 2 and close + 1 < n and tmp[close + 1] == "s":
                    i = close + 2
                    continue
            raise ValueError("invalid interpolation syntax in " +
                             _repr_str(value) + " at position " +
                             str(out_len))

    def _check_interp_syntax_ext(self, value: str) -> None:
        i: int = 0
        n: int = len(value)
        while i < n:
            if value[i] != "$":
                i += 1
                continue
            if i + 1 < n and value[i + 1] == "$":
                i += 2
                continue
            if i + 1 < n and value[i + 1] == "{":
                close: int = value.find("}", i + 2)
                if close < 0 or close == i + 2:
                    raise ValueError(
                        "invalid interpolation syntax in " +
                        _repr_str(value) + " at position " + str(i))
                i = close + 1
                continue
            i += 1


    def remove_option(self, section: str, option: str) -> bool:
        if len(section) == 0 or section == self.default_section:
            o: str = self.optionxform(option)
            existed: bool = o in self._defaults
            if existed:
                del self._defaults[o]
            return existed
        if section not in self._sections:
            raise NoSectionError("No section: " + _repr_str(section))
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
        if len(key) >= 2 and key[0] == "[" and key.rfind("]") >= 2:
            raise InvalidWriteError("Cannot write key " + key +
                                    "; begins with section pattern")
        if "=" in key:
            raise InvalidWriteError("Cannot write key " + key +
                                    "; contains delimiter =")
        if ":" in key:
            raise InvalidWriteError("Cannot write key " + key +
                                    "; contains delimiter :")

    def _write_section(self, fp: file, name: str,
                       sec: dict[str, str], delim: str) -> None:
        fp.write("[" + name + "]\n")
        for k in sec:
            self._validate_key_contents(k)
            v: str = sec[k]
            if _is_novalue(v):
                fp.write(k + "\n")
                continue
            if v is None:
                v = ""
            fp.write(k + delim + v.replace("\n", "\n\t") + "\n")
        fp.write("\n")

    def write(self, fp: file, space_around_delimiters: bool = True) -> None:
        delim: str = " = "
        if not space_around_delimiters:
            delim = "="
        if len(self._defaults) > 0:
            self._write_section(fp, self.default_section, self._defaults,
                                delim)
        for sname in self._sections:
            self._write_section(fp, sname, self._sections[sname], delim)

    # -- Mapping protocol -----------------------------------------------------

    def __getitem__(self, key: str) -> SectionProxy:
        if key != self.default_section and key not in self._sections:
            raise KeyError(key)
        return SectionProxy(self, key)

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
            raise ValueError("Cannot remove the default section.")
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


class ConfigParser(RawConfigParser):
    """Configuration parser with BasicInterpolation (CPython's default class)."""

    def __init__(self, defaults: object = None, dict_type: object = None,
                 allow_no_value: bool = False, *,
                 interpolation: object = "basic",
                 strict: bool = True,
                 delimiters: object = None,
                 comment_prefixes: object = None,
                 inline_comment_prefixes: object = None,
                 empty_lines_in_values: bool = True,
                 default_section: str = "DEFAULT",
                 converters: object = None) -> None:
        super().__init__(None, dict_type, allow_no_value,
                         interpolation=interpolation, strict=strict,
                         delimiters=delimiters,
                         comment_prefixes=comment_prefixes,
                         inline_comment_prefixes=inline_comment_prefixes,
                         empty_lines_in_values=empty_lines_in_values,
                         default_section=default_section,
                         converters=converters)
        if isinstance(interpolation, ExtendedInterpolation):
            self._interp = True
            self._interp_kind = "extended"
        elif isinstance(interpolation, BasicInterpolation):
            self._interp = True
            self._interp_kind = "basic"
        elif isinstance(interpolation, Interpolation):
            self._interp = False
            self._interp_kind = "none"
        elif interpolation is None:
            self._interp = False
            self._interp_kind = "none"
        elif isinstance(interpolation, str) and interpolation == "extended":
            self._interp = True
            self._interp_kind = "extended"
        else:
            self._interp = True
            self._interp_kind = "basic"
        self._install_defaults(defaults)

