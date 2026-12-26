# expect: does not support float elements
# collections.deque 不接受 float 元素（0.951：从段错误改成编译错）。
#
# 缺陷：list[float] 的元素是**裸 double 位模式**、elem_kind 4；而 deque 只认
# elem_kind 0/1/2 的所有权口径（double 不是堆指针）。pa_deque_from_list 把
# kind4 归一到 0，于是那些位模式被当成 int 存进 deque：
#   `deque([1.5, 2.5])` 迭代 → 按堆指针 RC → **SIGSEGV（exit 139）**
#   `deque([1.5])[0]`      → 静默给 0.0
#
# 这还违背 docs/reference/compatibility.md 里 deque 那条「不会崩」的承诺。
#
# 修法（短期，按 heapq 的先例）：类型层明确拒绝，运行期再兜一道
# （unknown 路径里 `deque(xs)` 的 xs 运行期可能是 list[float]）。
# 要真正支持需要给 deque 加 kind4 通路（真 double 存储 + 读取按 float 解释），
# 记在 docs 的待办里。

import collections

d = collections.deque([1.5, 2.5])
