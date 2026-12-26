# P2-C2：跨模块 setattr —— 定义模块**自己**开启动态属性槽（§2c 的正确半边）。
#
# 动态属性槽（needs_dict）在定义模块 lower 的 collect_classes 里按本地类链算
# dict_off。所以只有定义模块自己的 front 置过 needs_dict（这里是 put() 里的
# setattr(self, ...)，cpp-final:src/typecheck/builtin.cpp:554），导入方对实例 setattr/动态读
# 才安全。反过来「定义模块没开槽、只有导入方写」会命中运行期 panic
# （`setattr() on an object without dynamic attributes`，见 historical design notes §2c）；
# 那条路径没法写成期望输出的正例，未在本用例断言。
class Store:
    def __init__(self, tag: int) -> None:
        self.tag: int = tag

    def put(self, name: str, value: object) -> None:
        setattr(self, name, value)

    def get(self, name: str, dflt: object) -> object:
        return getattr(self, name, dflt)


def make(tag: int) -> Store:
    return Store(tag)
