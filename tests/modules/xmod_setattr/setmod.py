# P2-C2: cross-module setattr -- the defining module opens the dynamic attribute slot itself.
#
# The dynamic attribute slot (needs_dict) computes dict_off from the local class chain in
# the defining module's lower collect_classes. So only when the defining module's frontend
# set needs_dict (here setattr(self, ...) in put(), see src/typecheck/builtin.cpp) is
# importer setattr/dynamic read safe. The reverse (importer writes, defining module
# did not open the slot) hits the runtime panic (setattr() on an object without
# dynamic attributes, see design notes section 2c); not asserted as a positive case here.
class Store:
    def __init__(self, tag: int) -> None:
        self.tag: int = tag

    def put(self, name: str, value: object) -> None:
        setattr(self, name, value)

    def get(self, name: str, dflt: object) -> object:
        return getattr(self, name, dflt)


def make(tag: int) -> Store:
    return Store(tag)
