# True/False are singleton patterns: CPython compares with is, and only matches when the subject's static type is bool
# itself. Previously Bool was merged into numeric comparison and 'match 1: case True' matched.

def on_bool(b: bool) -> str:
    match b:
        case True:
            return "T"
        case False:
            return "F"

def true_pattern_on_int(n: int) -> str:
    match n:
        case True:
            return "true-pattern"
        case _:
            return "other"

def false_pattern_on_int(n: int) -> str:
    match n:
        case False:
            return "false-pattern"
        case _:
            return "other"

print(on_bool(True), on_bool(False))
print(true_pattern_on_int(1), true_pattern_on_int(0), true_pattern_on_int(2))
print(false_pattern_on_int(0))
# --- expect ---
# T F
# other other other
# other
