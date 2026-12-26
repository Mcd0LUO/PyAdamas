# Runtime cross-check for cross-module exported-interface type convergence.
# lib.py's first_token relies on (1) branch-merge typing, tag_all on (2) generator
# expression recheck; baseline failed the contract check at non-entry module build.
from lib import first_token, tag_all, use

print(first_token('ab cd'))
print(first_token('x y z'))
print(tag_all(['x', 'y']))
print(use())

# --- expect ---
# ab
# x
# ['x!', 'y!']
# ['a!']
