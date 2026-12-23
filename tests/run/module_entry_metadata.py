import math
import os

print(__name__)
print(__package__ is None)
print(__spec__ is None)
print(os.path.abspath(__file__) == __file__)
print(os.path.basename(__file__))
print(math.__name__)
print(math.__package__ == "")

# --- expect ---
# __main__
# True
# True
# True
# module_entry_metadata.py
# math
# True
