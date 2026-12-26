d: dict[str, int] = {"k": 7}
a: dict[str, str] = {"k": "bad"}
import mappinglib
d.update(mappinglib.make())
