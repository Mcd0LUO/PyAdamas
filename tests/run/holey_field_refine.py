# 带洞字段（裸 list 注解）在同类「先定义的方法」里迭代、由「后定义的方法」细化
# 元素类型：count 里的 f() 必须收到 add 里 append(_Fn(...)) 的细化，否则 f 停在
# unknown，f() 退化成泛化间接调用（call *(%r11)）→ 运行期跳非可执行地址。
# R16 回归锚点（EXPORT_INFER 字段读隔离粒度：定义类检查期内保持共享别名）。


class _Fn:
    def __init__(self, v):
        self.v = v

    def __call__(self):
        return self.v


class Box:
    items: list

    def __init__(self):
        self.items = []

    def count(self):
        n = 0
        for f in self.items:
            if f() is not None:
                n += 1
        return n

    def add(self, v):
        self.items.append(_Fn(v))


b = Box()
b.add(1)
b.add(2)
print(b.count(), b.add(3) is None, b.count())

# --- expect ---
# 2 True 3
