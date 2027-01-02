# expect: unsupported: __len__ return type str
class Bad:
    def __len__(self):
        return "two"

print(len(Bad()))
