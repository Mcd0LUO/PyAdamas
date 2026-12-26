"""Declarative ABC / abstractmethod subset enforced by the compiler.

`class Shape(ABC)` with `@abstractmethod` works for real:
- @abstractmethod marks a method (a compile-time fact; at runtime the decorator
  is the identity function);
- a class with unimplemented abstract methods cannot be instantiated: the
  compiler reports "cannot instantiate abstract class 'A' (abstract method 'f'
  is not implemented)";
- a subclass that implements every abstract method becomes instantiable (a plain
  method may override an abstract one).

get_cache_token (always 0) and update_abstractmethods (returns the class) exist
for import compatibility; abstractclassmethod / abstractstaticmethod are identity
decorators.

Limits: ABCMeta cannot be used as a metaclass (metaclass= is not modeled),
__isabstractmethod__ is not a runtime attribute, and abc.register() virtual
subclasses plus a real abstractproperty descriptor are unsupported.
"""


class ABC:
    pass


class ABCMeta:
    pass


def abstractmethod(f: Any) -> Any:
    """Mark a method abstract: the type checker records it at compile time and the runtime returns the function unchanged."""
    return f


def abstractclassmethod(f: Any) -> Any:
    return f


def abstractstaticmethod(f: Any) -> Any:
    return f


def get_cache_token() -> int:
    """Virtual-subclass cache token placeholder: pa has no abc.register, so this always returns 0."""
    return 0


def update_abstractmethods(cls: Any) -> Any:
    """Placeholder: the abstract method set is fixed at compile time, so the class is returned unchanged."""
    return cls
