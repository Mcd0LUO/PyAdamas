# canonical: module class uuid.UUID -- construction + field.get(hex) + __str__/__repr__ vcall.
import uuid

u = uuid.UUID("6ba7b810-9dad-11d1-80b4-00c04fd430c8")
print(u.hex)
print(str(u))
print(repr(u))
