# canonical: pure Python stdlib source module (textwrap) -- indirect module function calls + default arg fill.
import textwrap

print(textwrap.dedent("    a\n      b\n"))
print(textwrap.fill("the quick brown fox", 9))
