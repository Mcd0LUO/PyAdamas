# Common typing API parity; @overload runtime semantics difference is noted in stdlib/typing.py comments.
import typing
print("cast", typing.cast(int, 5))
print("TC", typing.TYPE_CHECKING)
T = typing.TypeVar("T")
print("tv", str(T) != "")
print("ov", typing.overload is not None)

# --- expect ---
# cast 5
# TC False
# tv True
# ov True
