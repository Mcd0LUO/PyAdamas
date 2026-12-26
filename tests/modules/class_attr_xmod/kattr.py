# A8-3 cross-module class attribute case: class attributes (unannotated assignments in the class body) must be readable across modules.
class C:
    LIMIT = 42
    NAME = "hi"
    TAGS = "abc"

    def get_limit(self) -> int:
        return C.LIMIT

    def bump(self) -> None:
        C.LIMIT = C.LIMIT + 1


class Base:
    X = 7


class Sub(Base):
    pass


class Annotated:
    LIMIT: int = 42     # annotated = instance field, not a class attribute (A8-1 rule)
