"""CPython __future__ feature declarations (compile-time no-ops for pyadamas).

pyadamas is statically compiled: function and variable annotations only take part
in type checking and are never evaluated at runtime, so

    from __future__ import annotations

has no semantic effect here. The module exists so that code written in CPython
style still resolves the import and passes contract checks. The feature objects
mirror CPython's _Feature for `import __future__` or reflective reads; the
compiler never consults them. all_feature_names lists the same 10 names as
CPython 3.14, in the same order.
"""


class _Feature:
    """Minimal stand-in for CPython __future__._Feature: optional/mandatory release numbers.

    CPython stores 5-tuple versions (3, 7, 0, "beta", 1); tuple elements must
    share one type here, so the values degrade to integers (0 meaning "irrelevant
    to this compiler"). Reflective code that inspects release numbers is out of
    scope for the bootstrap.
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
