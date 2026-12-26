
from eastside import Box as Number
from westside import Box as Word
def use(a: Number, b: Word) -> str:
    return b.value() + str(a.value())
print(use(Number(7), Word("ok")))

# --- expect ---
# ok!8
