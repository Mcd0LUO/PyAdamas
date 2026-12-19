import sys
class Ins:
    dst: int
    sidx: int
    def __init__(self, d: int, s: int) -> None:
        self.dst = d
        self.sidx = s
class St:
    lc: list[int]
    def __init__(self) -> None:
        self.lc = [0, 0, 0]
def note(st: St, ins: Ins, def_count: list[int]) -> None:
    st.lc[0] += 1
    def_count[ins.dst] += 1
def main() -> int:
    st: St = St()
    ins: Ins = Ins(1, 2)
    dc: list[int] = [0, 0, 0]
    note(st, ins, dc)
    note(st, ins, dc)
    print(st.lc[0])
    print(dc[1])
    return 0
sys.exit(main())
