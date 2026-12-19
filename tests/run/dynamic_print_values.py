from typing import Any

def display(x: Any) -> None:
    print(x)

display(2.5)
display([1, 2, 3])
display({"num": 3})
display("hi")

# --- expect ---
# 2.5
# [1, 2, 3]
# {'num': 3}
# hi
