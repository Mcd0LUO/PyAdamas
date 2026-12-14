# import sys：语句本身不发 IR（只有语句级 rc_mark 空洞）；sys.argv 借用全局列表。
import sys

def main() -> int:
    return len(sys.argv) - 1

print(main())
