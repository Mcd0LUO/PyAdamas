"""CPython __future__ 的未来特性声明（pyadamas 里是编译期 no-op）。

pyadamas 是静态编译语言：函数/变量的注解只在编译期参与类型检查，运行期
从不求值（不存在 CPython 的「注解求值时机」问题）。因此

    from __future__ import annotations

对本编译器没有语义影响，本模块只为让按 CPython 习惯书写的代码能通过
import 解析与契约检查（R19 自举缺口：3 个 tools 文件首行即 `cannot find
module '__future__'`）。特性对象与 CPython 同形（_Feature），供
`import __future__` 或反射式用法读取；编译器本身从不读取它们。

本次补齐 all_feature_names（CPython 3.14 相同的 10 个特性名，按同序）。
"""


class _Feature:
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
        return "<future feature %s>" % self.name


nested_scopes: _Feature = _Feature("nested_scopes", 0, 0)
generators: _Feature = _Feature("generators", 0, 0)
division: _Feature = _Feature("division", 0, 0)
absolute_import: _Feature = _Feature("absolute_import", 0, 0)
with_statement: _Feature = _Feature("with_statement", 0, 0)
print_function: _Feature = _Feature("print_function", 0, 0)
unicode_literals: _Feature = _Feature("unicode_literals", 0, 0)
generator_stop: _Feature = _Feature("generator_stop", 0, 0)
barry_as_FLUFL: _Feature = _Feature("barry_as_FLUFL", 0, 0)
annotations: _Feature = _Feature("annotations", 0, 0)

all_feature_names: list[str] = [
    "nested_scopes",
    "generators",
    "division",
    "absolute_import",
    "with_statement",
    "print_function",
    "unicode_literals",
    "barry_as_FLUFL",
    "generator_stop",
    "annotations",
]
