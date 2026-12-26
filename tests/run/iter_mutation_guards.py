# Container mutation during iteration: dict, zip, comprehension guards
# Sections: dict iteration mutation, zip iteration mutation, comprehension iteration guard
# Each section is wrapped in its own function to avoid name/class conflicts across sections.

# -- dict iteration mutation --
def _case_1() -> None:
    # Modifying dict/set during iteration must raise a catchable RuntimeError (CPython semantics).
    # Old behavior had two failure modes: after deleting all entries, index upper bound silently ended (silent),
    # or out-of-bounds read panicked (process exited, except could not catch).


    def dict_del() -> str:
        d: dict[int, int] = {1: 1}
        try:
            for k in d:
                del d[k]
        except RuntimeError as e:
            return "RuntimeError: " + str(e)
        return "no error"


    def set_add() -> str:
        s: set[int] = set()
        s.add(1)
        try:
            for x in s:
                s.add(2)
        except RuntimeError as e:
            return str(e)
        return "no error"


    def dict_add() -> str:
        d: dict[int, int] = {1: 1, 2: 2}
        try:
            for k in d:
                d[99] = 9
        except RuntimeError as e:
            return "RuntimeError: " + str(e)
        return "no error"


    def enum_mut() -> str:
        d: dict[str, int] = {"a": 1}
        try:
            for i, k in enumerate(d):
                d["b"] = 2
        except RuntimeError as e:
            return "RuntimeError: " + str(e)
        return "no error"


    def plain() -> str:
        d: dict[int, int] = {1: 10, 2: 20}
        out: str = ""
        for k in d:
            out = out + str(k) + "=" + str(d[k]) + " "
        s: set[int] = set()
        s.add(7)
        s.add(8)
        n: int = 0
        for v in s:
            n = n + v
        return out + "/" + str(n)


    print(dict_del())
    print(set_add())
    print(dict_add())
    print(enum_mut())
    print(plain())

# -- zip iteration mutation --
def _case_2() -> None:
    # Modifying dict/set during zip iteration must also raise catchable RuntimeError (same as for k in d).
    # zip length is min(len a, len b) computed at entry; shortening one changes their relative relation,
    # so both operands store entry length and compare each round.


    def del_first() -> str:
        d: dict[str, int] = {"a": 1, "b": 2}
        e: dict[str, int] = {"x": 1, "y": 2}
        try:
            for k, v in zip(d, e):
                del d[k]
        except RuntimeError as err:
            return "RuntimeError: " + str(err)
        return "no error"


    def del_second() -> str:
        a: dict[str, int] = {"x": 1, "y": 2}
        b: dict[str, int] = {"x": 3, "y": 4}
        try:
            for k, v in zip(a, b):
                del b[k]
                print("never")
        except RuntimeError as err:
            return "RuntimeError: " + str(err)
        return "no error"


    def set_mutate() -> str:
        s: set[int] = set()
        s.add(1)
        t: set[int] = set()
        t.add(2)
        try:
            for x, y in zip(s, t):
                s.add(3)
        except RuntimeError as err:
            return str(err)
        return "no error"


    def plain() -> str:
        a: dict[str, int] = {"a": 1, "b": 2}
        b: dict[str, int] = {"x": 1, "y": 2}
        out: str = ""
        for k, v in zip(a, b):
            out = out + k + str(v)
        l1: list[int] = [1, 2, 3]
        l2: list[int] = [4, 5]
        n: int = 0
        for x, y in zip(l1, l2):
            n = n + x * y
        return out + "/" + str(n)


    print(del_first())
    print(del_second())
    print(set_mutate())
    print(plain())

# -- comprehension iteration guard --
def _case_3() -> None:
    # Iterating dict/set in a comprehension must also raise catchable RuntimeError when container size changes.
    # Previously no guard, fell into DictKeyAt out-of-bounds panic (process exited, except could not catch);
    # statement-level for already has the guard.


    d: dict[int, int] = {1: 1, 2: 2, 3: 3}
    try:
        xs = [d.pop(k) for k in d]
    except RuntimeError as e:
        print("caught", e)

    s: set[int] = set([1, 2])
    ys = [x * 2 for x in s]
    print(ys)

    e: dict[str, int] = {"a": 1}
    try:
        zs = [e.setdefault(k + "x", 1) for k in e]
    except RuntimeError as err:
        print("caught2", err)

_case_1()
_case_2()
_case_3()

# --- expect ---
# RuntimeError: dictionary changed size during iteration
# Set changed size during iteration
# RuntimeError: dictionary changed size during iteration
# RuntimeError: dictionary changed size during iteration
# 1=10 2=20 /15
# RuntimeError: dictionary changed size during iteration
# never
# RuntimeError: dictionary changed size during iteration
# Set changed size during iteration
# axby/14
# caught dictionary changed size during iteration
# [2, 4]
# caught2 dictionary changed size during iteration
