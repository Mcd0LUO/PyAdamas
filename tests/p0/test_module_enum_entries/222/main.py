
import states
print(len(states.Status))
for entry in states.Status:
    print(entry.name, entry.value)
print(states.Status(5).name)

# --- expect ---
# 2
# READY 5
# STOP 2
# READY
