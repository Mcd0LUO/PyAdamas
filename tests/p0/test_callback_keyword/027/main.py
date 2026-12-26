
import options
def run(cb) -> int:
    return cb(y=7)
print(run(options.add))

# --- expect ---
# 18
