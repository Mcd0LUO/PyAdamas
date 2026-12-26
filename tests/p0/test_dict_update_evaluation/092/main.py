
import mappinglib
d: dict[str, float] = {"x": 1.5}
def fail() -> float:
    print("called")
    raise ValueError("stop")
try:
    d.update(mappinglib.make(), y=fail())
except ValueError:
    print(d["x"], "y" in d)
d.update(mappinglib.make())
print(d["x"])

# --- expect ---
# called
# 1.5 False
# 3.0
