# net.gethostname（0.779）：本机主机名（gethostname 包装）。
import net

h = net.gethostname()
print(type(h) == str)
print(len(h) > 0)

# --- expect ---
# True
# True
