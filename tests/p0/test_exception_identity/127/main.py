
from alpha import Oops as A
from beta import Oops as B
class Oops(A):
    pass
try:
    raise Oops("hi")
except Exception:
    print("yes")
try:
    raise A("one")
except B:
    print("wrong")
except A as err:
    print("right", type(err).__name__)
try:
    raise Oops("two")
except A:
    print("parent")

# --- expect ---
# yes
# right Oops
# parent
