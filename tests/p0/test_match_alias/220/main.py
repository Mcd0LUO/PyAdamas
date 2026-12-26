
import redmod as other
import bluemod as redmod
obj = redmod.Box()
match obj:
    case redmod.Box():
        print("yes")
    case _:
        print("no")

# --- expect ---
# yes
