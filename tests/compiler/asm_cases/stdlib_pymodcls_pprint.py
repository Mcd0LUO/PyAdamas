# canonical: module class pprint.PrettyPrinter -- constructor default args + pformat/pprint.
import pprint

pp = pprint.PrettyPrinter()
print(pp.pformat(123))
pp.pprint("x")
pp2 = pprint.PrettyPrinter(indent=2, width=20)
print(pp2.pformat(123))
