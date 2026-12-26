# expect: unsupported: import helper_nonlit.base member f
# Imported functions with non-literal defaults share the field-init path (interface tag 6
# decode bug); call sites used to pass None/0 silently. Now rejected at build time.
from helper_nonlit.base import f

print(f())
