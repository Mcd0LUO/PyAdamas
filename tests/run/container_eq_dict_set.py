# dict / set 相等：裸容器（dict[unknown]/set[unknown]）与具体字面量比较。
#
# 三条缺陷，都已在 0.951 修掉（前两条基线是段错误，第三条基线是静默错值）：
#
#  1. `x == {'k':'v'}` 恒为 False —— lower_container_eq 的 Dict 分支
#     链不同时直接 return kNoReg（退回指针比较）。改成与 list 分支同款：
#     一边全 'x' 时两边都降级成 'x'（只降级、不升级）。
#  2. dict 混合键段错误 —— chain_dict_eq 用 b 的 key_kind 解释 a 的键；
#     b 是 str 表而 a 的键是裸 int 时，把整数当 PyAdamasStr* 读 s->chash。
#     改成：种类不兼容时走 raw(3) 模式的 O(n²) 线性比对（罕见路径）。
#  3. set 同款段错误 —— chain_set_eq 加同一判据。
#
# 对拍：python3 tests/run/container_eq_dict_set.py 逐字节一致。


def dict_via_param(d: dict) -> None:
    d['k'] = 'v'


def main() -> None:
    # 1) 裸 dict 变量经裸 dict 形参后与字面量比较（基线 False）。
    x: dict = {}
    dict_via_param(x)
    print('dict-param', x == {'k': 'v'}, x == {'k': 'w'})

    # 2) dict 基本语义。
    print('dict-basic', {'a': 1} == {'a': 1}, {'a': 1} == {'a': 2})
    print('dict-len', {'a': 1} == {'a': 1, 'b': 2})
    print('dict-empty', {} == {})
    print('dict-nested', {'a': [1, 2]} == {'a': [1, 2]})

    # 3) dict 混合键：种类不同必须不等，且**不能崩**（基线段错误）。
    a: dict = {}
    a[1] = 2
    b: dict = {}
    b['k'] = 1
    print('dict-cross', a == b)

    # 4) set：裸 set 变量与字面量。
    s: set = set()
    s.add(1)
    print('set-int', s == {1}, s == {2})
    t: set = set()
    t.add('x')
    print('set-str', t == {'x'})
    print('set-empty', set() == set())

    # 5) set 跨种类：不能崩（基线段错误）。
    print('set-cross', s == {'a'})

    # 6) 混合键的 set 字面量。
    print('set-mixed', {1, 'a'} == {1, 'a'})


main()

# --- expect ---
# dict-param True False
# dict-basic True False
# dict-len False
# dict-empty True
# dict-nested True
# dict-cross False
# set-int True False
# set-str True
# set-empty True
# set-cross False
# set-mixed True
