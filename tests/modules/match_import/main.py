# Imports inside match case bodies must enter the dependency graph
def run(n: int) -> int:
    match n:
        case 0:
            import helper
            return helper.twice(n)
        case _:
            return n


print(run(5))

# --- expect ---
# 5
