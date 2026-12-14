# R31 asm3：多个 return 分布在嵌套 if 分支
def sign3(x: int) -> int:
    if x > 0:
        if x > 100:
            return 2
        return 1
    if x < 0:
        return -1
    return 0

def main() -> int:
    print(sign3(5))
    print(sign3(500))
    print(sign3(-5))
    print(sign3(0))
    return 0

main()
