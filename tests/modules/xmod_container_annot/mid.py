# BUG_XMOD_CONTAINER workaround regression: container element from unknown param into a
# typed local lets lowering emit a vcall. Alternative: annotate the param (xs: list[Box]).
# Contract migration: places accepting dynamic values are annotated Any.
from defs import Box


def f_annot(xs: Any) -> int:
    first: Box = xs[0]
    return first.get()


def f_param(xs: list[Box]) -> int:
    first = xs[0]
    return first.get()
