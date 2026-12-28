# Compiler shard (concatenation order defined in tools/selfhost_manifest.py).
# Plans describe source order only. The adapter owns defaults, roots and ABI order.
class KeywordSegment:
    def __init__(self, name: str, value: Node, slot: int, mapping: bool) -> None:
        self.name: str = name
        self.value: Node = value
        self.slot: int = slot
        # Each mapping ends the previous run of explicit keys before its evaluation.
        self.mapping: bool = mapping


class BindingPlan:
    def __init__(self, args: list[Node], npos: int) -> None:
        self.positional: list[Node] = args
        self.npos: int = npos
        self.keywords: list[KeywordSegment] = []

    def deferred_star(self, index: int, filled: int, variadic: int, ty: str, allow_unknown: bool) -> bool:
        # Decide at this segment: earlier tuple expansions determine the cursor.
        if variadic == 1 and (index + 1 != len(self.positional) or filled >= self.npos):
            return False
        return ty_is_list_ty(ty) == 1 or ty_is_tuple_ty(ty) == 1 or (allow_unknown and ty == "unknown")


def plan_binding(n: Node, args: list[Node], names: list[str], npos: int, skip: int,
                 limit: int, imported_params: list[str]) -> BindingPlan:
    plan: BindingPlan = BindingPlan(args, npos)
    for group in n.groups:
        lab: str = group.label
        if not lab.startswith("keyword "):
            continue
        key: str = lab[8:len(lab) - 1]
        slot: int = -1
        for i in range(skip, limit):
            if i < len(names) and names[i] == key:
                # Raw imported signatures include a bare separator and use last match.
                if imported_params:
                    if imported_params[i] != "*":
                        slot = i
                else:
                    slot = i
                    break
        plan.keywords.append(KeywordSegment(key, group.kids[0], slot, lab == "keyword **:"))
    return plan


def imported_binding_plan(n: Node, params: list[str], names: list[str]) -> BindingPlan:
    npos: int = 0
    while npos < len(params) and not params[npos].startswith("*"):
        npos += 1
    return plan_binding(n, maybe_grp(n, "args:"), names, npos, 0, len(params), params)


def static_binding_error(plan: BindingPlan, names: list[str], meta: list[int]) -> str:
    # Unknown lengths and keys defer validation to expansion and merge guards.
    args: list[Node] = plan.positional
    for arg in args:
        if arg.head == "Starred":
            return ""
    npos: int = meta[0]
    nb: int = npos + meta[1]
    seen: list[int] = []
    for i in range(nb):
        seen.append(1 if i < npos and i < len(args) else 0)
    bad: str = ""
    if len(args) > npos and meta[2] == 0:
        bad = "too many positional arguments"
    for segment in plan.keywords:
        if segment.mapping:
            return ""
        key: str = segment.name
        pos: int = segment.slot
        if pos < 0:
            if meta[3] == 0:
                bad = "unexpected keyword argument: " + key
        elif seen[pos] == 1:
            bad = "multiple values for argument: " + key
        else:
            seen[pos] = 1
    for j in range(nb):
        if seen[j] == 0 and meta[4 + j] == 0 and bad == "":
            bad = "missing required argument: " + names[j]
    return bad
