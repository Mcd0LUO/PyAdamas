# M>1 并发下的容器/排序/JSON 用例（0.951 并发审计的回归锚点）。
#
# 背景：mn 闸门原有 10 个用例全是「标量 + 标量 channel」，而三个 P0 都要求
# vthread 里用**容器/排序/json**：
#   P0-1 `rt_list.c` 的元素缓冲 freelist 不是 TLS → 并发 append 双重 free；
#   P0-2 排序比较器靠 `g_cmp_desc` 等全局静态传递描述符 → int 被当 str 解引用；
#   P0-3 `json.dumps(sort_keys=True)` 用 `g_json_sort_dict` 等全局传上下文。
# 三条在 M=1 下都正常，M=2 起崩 18/20、10/10、8/8。
#
# 输出与 M=1 逐字节一致（闸门会逐一 diff）。

import json


# 注意：两个 worker 打印的**行内容必须相同**，否则 M>1 下两行顺序不定，
# 闸门的逐字节 diff 会失败（这是并发语义，不是 bug）。所以只让它们各自
# 算、最后汇到一个固定的汇总行。
def list_worker(idx: int, results: list[int]) -> None:
    total = 0
    for i in range(200):
        a: list[int] = []
        for j in range(20):
            a.append(j)
        for j in range(20):
            total += a[j]
        a.clear()
    results[idx] = total


def sort_int_worker(results: list[int]) -> None:
    acc = 0
    for i in range(200):
        x: list[tuple[int, int]] = [(3, 1), (1, 2), (2, 3)]
        x.sort()
        acc += x[0][0]
    results[0] = acc


def sort_str_worker(results: list[str]) -> None:
    acc = ''
    for i in range(200):
        y: list[tuple[str, str]] = [('c', 'a'), ('a', 'b'), ('b', 'c')]
        y.sort()
        acc = y[0][0]
    results[0] = acc


def json_worker(idx: int, results: list[str]) -> None:
    last = ''
    for i in range(200):
        last = json.dumps({'b': 2, 'a': 1, 'c': 3}, sort_keys=True)
    results[idx] = last


def main() -> None:
    lr: list[int] = [0, 0]
    h1 = go list_worker(0, lr)
    h2 = go list_worker(1, lr)
    join(h1)
    join(h2)
    print('list totals', lr[0] + lr[1])

    si: list[int] = [0]
    ss: list[str] = ['']
    h3 = go sort_int_worker(si)
    h4 = go sort_str_worker(ss)
    join(h3)
    join(h4)
    print('sort', si[0], ss[0])

    jr: list[str] = ['', '']
    h5 = go json_worker(0, jr)
    h6 = go json_worker(1, jr)
    join(h5)
    join(h6)
    print('json same', jr[0] == jr[1], jr[0])

    print('all done')


main()

# --- expect ---
# list totals 76000
# sort 200 a
# json same True {"a": 1, "b": 2, "c": 3}
# all done
