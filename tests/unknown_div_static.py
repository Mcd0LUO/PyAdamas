# R13（PYADAMAS_UNKNOWN_DIV）：`/` 的一侧是 unknown 时不能一律伪造 float。
#
# 单文件 `check` 不解析 import：下面前两行里 pathlib.Path 是 unknown，
# `ROOT / "x"` 旧规则判成 float，下游 `.read_text()` / `.parent` 全部报
# "'float' object has no method ..."（仓库 tools/*.py 的最大单点误报簇）。
# 另一侧非数值（str/bytes/容器/Path/类实例）时 `/` 要么是运行期 TypeError、
# 要么是自定义 __truediv__（Path / str → Path），静态上保持 unknown 交给
# 动态车道；另一侧是数值时仍是 float（Python int/int 也是 float）。
# 本用例只做静态检查（check），不参与运行。
import pathlib

ROOT = pathlib.Path(__file__).resolve().parent.parent
TEXT = (ROOT / "src" / "runtime" / "rt_core.c").read_text(encoding="utf-8")
PARENT = (ROOT / "src").parent


def load(path):
    return (path / "a" / "b").read_text()


def ratio(x, y):
    return x / y
