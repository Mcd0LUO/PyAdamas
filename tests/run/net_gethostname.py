# net.gethostname: local hostname (gethostname wrapper).
import net

h = net.gethostname()
print(type(h) == str)
print(len(h) > 0)

# --- expect ---
# True
# True
