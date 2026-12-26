# Scalar comparisons only. Membership and identity have different grammar
# and evaluation rules. Row order is the backend predicate ID; the dynamic
# comparison ABI is deliberately a separate number. No target opcodes here.
class ScalarRelation:
    """Mapping between a scalar comparison token, IR opcode, reflection, and dynamic ABI ID."""

    def __init__(self, token: str, kind: str, reflected: str, dynamic: int) -> None:
        self.token: str = token
        self.kind: str = kind
        self.reflected: str = reflected
        self.dynamic: int = dynamic
        self.ir: str = "cmp." + kind


RELATIONS: list[ScalarRelation] = [
    ScalarRelation("<",  "lt", "gt", 2),
    ScalarRelation("<=", "le", "ge", 3),
    ScalarRelation(">",  "gt", "lt", 4),
    ScalarRelation(">=", "ge", "le", 5),
    ScalarRelation("==", "eq", "eq", 0),
    ScalarRelation("!=", "ne", "ne", 1),
]


def relation_token(token: str) -> int:
    for i in range(len(RELATIONS)):
        if RELATIONS[i].token == token:
            return i
    return -1


def relation_kind(kind: str) -> int:
    for i in range(len(RELATIONS)):
        if RELATIONS[i].kind == kind:
            return i
    return -1


def relation_ir(op: str) -> int:
    if len(op) != 6 or not op.startswith("cmp."):
        return -1
    for i in range(len(RELATIONS)):
        if RELATIONS[i].ir == op:
            return i
    return -1


def reflected_kind(kind: str) -> str:
    i: int = relation_kind(kind)
    if i < 0:
        raise ValueError("unknown scalar comparison: " + kind)
    return RELATIONS[i].reflected
