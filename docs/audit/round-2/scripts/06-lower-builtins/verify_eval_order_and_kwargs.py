"""CPython semantics checks for round-2 partition 06.

This script only uses the host CPython standard library and does not import
or execute PyAdamas build artifacts.
"""
import sys


def check(name, fn):
    events = []
    try:
        result = fn(events)
        print(f"{name}: ok result={result!r} events={events!r}")
    except Exception as exc:  # noqa: BLE001 - intended behavior probe
        print(f"{name}: {type(exc).__name__}: {exc} events={events!r}")


def enumerate_order(events):
    def source():
        events.append("iterable")
        return ["a", "b"]

    def start():
        events.append("start")
        return 10

    return list(enumerate(source(), start=start()))


def sum_order(events):
    def source():
        events.append("iterable")
        return [1, 2]

    def start():
        events.append("start")
        return 100

    return sum(source(), start=start())


def empty_star_enumerate(events):
    return list(enumerate(["a"], **{}))


def empty_star_sum(events):
    return sum([1], **{})


def float_identity(events):
    a = float("1.0")
    b = float("1.0")
    return id(a) == id(b)


def missing_dict_pop_keyerror(events):
    try:
        {}.pop("missing-key")
    except KeyError as exc:
        return (type(exc).__name__, exc.args, str(exc))
    return None


print(f"python={sys.version.split()[0]}")
check("enumerate-eval-order", enumerate_order)
check("sum-eval-order", sum_order)
check("enumerate-empty-star-kwargs", empty_star_enumerate)
check("sum-empty-star-kwargs", empty_star_sum)
check("equal-float-identity", float_identity)
check("dict-pop-keyerror", missing_dict_pop_keyerror)
