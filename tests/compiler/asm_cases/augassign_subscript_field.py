import sys
class St:
    lc: list[int]
    def __init__(self) -> None:
        self.lc = [0, 0, 0]
    def bump(self, i: int) -> int:
        self.lc[i] += 1
        return self.lc[i]
def main() -> int:
    st: St = St()
    print(st.bump(0))
    print(st.bump(0))
    print(st.bump(2))
    print(st.lc[0] + st.lc[1] + st.lc[2])
    return 0
sys.exit(main())
