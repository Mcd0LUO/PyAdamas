# R54：深嵌套容器的链式释放（C 递归深度闸 / trashcan）
# 纯迭代构造深链后一次性 drop：基线在 N≈6 万爆栈 SIGSEGV（R53 发现），
# 修复后 N=10 万级仍然正常完成；退出路径（不显式 drop）同样覆盖。

N = 100000

# (1) list 深链：显式 drop（生成代码 dec 归零 → dtor 级联）
node = []
i = 0
while i < N:
    node = [node]
    i += 1
print('list built')
node = None
print('list dropped')

# (2) dict 深链：value 是下一层 dict
node = {}
i = 0
while i < N:
    node = {'k': node}
    i += 1
print('dict built')
node = None
print('dict dropped')

# (3) list/dict 交替链
node = 0
i = 0
while i < N // 2:
    node = [node]
    node = {'k': node}
    i += 1
print('mix built')
node = None
print('mix dropped')

# (4) 实例链（每个节点带 next；dtor 级联同样受深度闸保护）
class Link:
    def __init__(self, v: int) -> None:
        self.v = v
        self.next = None

head = None
i = 0
while i < N:
    n = Link(i)
    n.next = head
    head = n
    i += 1
print('link built')
head = None
print('link dropped')

# (5) 活到进程退出：全局根上的深链由退出清理释放（同一条 dtor 级联）
alive = []
i = 0
while i < N:
    alive = [alive]
    i += 1
print('exit chain built')
# --- expect ---
# list built
# list dropped
# dict built
# dict dropped
# mix built
# mix dropped
# link built
# link dropped
# exit chain built
