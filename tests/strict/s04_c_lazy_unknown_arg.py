# expect: unsupported: unprototyped C argument unknown
# C lazy-call argument types must be inferable for C marshalling; args backfilled as
# unknown by polymorphism are rejected at build time (instead of passed as int).
from c import some_c_fn
def take(x):
    some_c_fn(x)
take(1)
take("s")
