"""Round-2 audit 03: host-CPython semantics for fail-closed / eval-order claims.

Read-only; no PyAdamas binary or build artifacts are used.
Run: python docs/audit/round-2/scripts/03-lower-core/cpython_semantics.py
"""
from dataclasses import dataclass, InitVar
import random


def mi_overlapping_sibling_fields():
    # CPython: sibling bases may declare the same instance attribute name;
    # the MRO winner owns the single __dict__ key, and the derived class also
    # gets the second base's distinct field. This is the shape the compiler
    # now rejects with "multiple inheritance conflicting field layout".
    class A:
        x = 0

    class B:
        y = 0
        x = 0

        def getx(self):
            return self.x

    class C(A, B):
        def __init__(self):
            self.x = 1
            self.y = 2

    c = C()
    return c.getx(), c.y, sorted(c.__dict__)


def dataclass_initvar_post_init():
    # CPython passes InitVar fields to __post_init__ and does not store them
    # as ordinary instance attributes.
    @dataclass
    class D:
        a: int
        extra: InitVar[int] = 0

        def __post_init__(self, extra):
            self.a += extra

    d = D(1, 40)
    return d.a, hasattr(d, "extra")


def random_sample_eval_order():
    log = []

    def seq():
        log.append("population")
        return [1, 2, 3]

    def k():
        log.append("k")
        return 1

    random.sample(seq(), k())
    return list(log)


def to_bytes_kw_source_order():
    log = []

    def length():
        log.append("length")
        return 4

    def signed():
        log.append("signed")
        return False

    (7).to_bytes(signed=signed(), length=length())
    return list(log)


def named_group_syntax():
    import re
    try:
        pat = re.compile(r"(?<n>a)(b)")
        return ("accepted", pat.findall("ab"), pat.groupindex)
    except re.error as exc:
        # CPython 3.13 only supports (?P<name>...); (?<name>...) is a .NET/JS form.
        return ("re.error: " + str(exc))


def initvar_instance_dict():
    from dataclasses import dataclass, InitVar

    @dataclass
    class D2:
        a: int
        extra: InitVar[int]

        def __post_init__(self, extra):
            self.a += extra

    d = D2(1, 40)
    return d.a, ("extra" in d.__dict__)


if __name__ == "__main__":
    print("MI overlap CPython (getx,y,dict):", mi_overlapping_sibling_fields())
    print("InitVar post_init (a,has_extra):", dataclass_initvar_post_init())
    print("random.sample eval order:", random_sample_eval_order())
    print("to_bytes kw eval order:", to_bytes_kw_source_order())
    print("named (?<n>) findall:", named_group_syntax())
    print("InitVar no-default (a,in_dict):", initvar_instance_dict())
