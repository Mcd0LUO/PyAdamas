# unsupported: unsupported: append on list[int] | None
# Same family as tests/run/narrow_falsy_reassign.py but NOT fixed: in a falsy branch
# there is no assignment, just Optional used as a container (if not v: v.append(1)).
# v may be None; statically T|None must not narrow to T (would allow None method calls).
# Assignment-based narrowing (PYADAMAS_NARROW_FALSY) only covers in-branch assignment.
def add_one(d: dict[str, list[int]], k: str) -> int:
    v = d.get(k)
    if not v:
        v.append(1)
    return len(v)


print(add_one({}, 'a'))
