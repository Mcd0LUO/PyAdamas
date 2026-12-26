# generic subscript on a class name (type params erased, stage0 lowers to plain construction).
# CPython rejects class subscripting (runtime TypeError: type 'Box' is not subscriptable),
# so the generic construction sits in an **uncalled** helper: canonical IR/asm still covers
# path; run-ok (stage0 build -O0 stdout vs CPython) runs only plain construction, output matches.
class Box:
    v: int

    def __init__(self, v: int) -> None:
        self.v = v


def build() -> Box:
    # Plain classes are not subscriptable in CPython (Box[int] raises TypeError), so this form
    # lives in an uncalled function: canonical still covers generic-subscript IR/asm, run-ok matches CPython.
    return Box[int](3)


b: Box = Box(3)
print(b.v)
