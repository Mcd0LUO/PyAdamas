import os

import helper
import pkg
import pkg.sub as sub
from helper import __package__ as helper_from_package
from pkg.sub import __package__ as sub_from_package

print("helper_name", helper.__name__)
print("helper_package_empty", helper.__package__ == "")
print("helper_from_package_empty", helper_from_package == "")
print("pkg_name", pkg.__name__)
print("pkg_package", pkg.__package__)
print("sub_name", sub.__name__)
print("sub_package", sub.__package__)
print("sub_from_package", sub_from_package)
print("entry_name", __name__)
print("entry_package_none", __package__ is None)
print("entry_spec_none", __spec__ is None)
print("entry_file_abs", os.path.abspath(__file__) == __file__)
print("entry_file_name", os.path.basename(__file__))
print("helper_file_abs", os.path.abspath(helper.__file__) == helper.__file__)
print("helper_file_name", os.path.basename(helper.__file__))
print("pkg_file_name", os.path.basename(pkg.__file__))
print("sub_file_name", os.path.basename(sub.__file__))

# --- expect ---
# helper_name helper
# helper_package_empty True
# helper_from_package_empty True
# pkg_name pkg
# pkg_package pkg
# sub_name pkg.sub
# sub_package pkg
# sub_from_package pkg
# entry_name __main__
# entry_package_none True
# entry_spec_none True
# entry_file_abs True
# entry_file_name main.py
# helper_file_abs True
# helper_file_name helper.py
# pkg_file_name __init__.py
# sub_file_name sub.py
