# 值位置泛型别名文本化 + 用户类 @（__matmul__）分发。
class A:
    def __matmul__(self, other) -> int:
        return 7


print(str(list[int]), str(list[float]))
print(str(dict[str, float]), str(list[list[int]]))
print(A() @ A())

# --- expect ---
# list[int] list[float]
# dict[str, float] list[list[int]]
# 7
