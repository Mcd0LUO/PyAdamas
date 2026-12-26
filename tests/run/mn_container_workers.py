# Container/sort/JSON cases under M>1 concurrency (regression anchor for the concurrency audit).
#
# Background: the old mn gate had 10 cases all "scalar + scalar channel", while three P0s required
# containers/sorting/json in vthreads:
#   P0-1 rt_list.c element buffer freelist is not TLS -> concurrent append double free;
#   P0-2 sort comparator passes descriptor via globals like g_cmp_desc -> int dereferenced as str;
#   P0-3 json.dumps(sort_keys=True) passes context via globals like g_json_sort_dict.
# All three work at M=1, crash 18/20, 10/10, 8/8 from M=2.
#
# Output matches M=1 byte-for-byte (the gate diffs each one).

import json


# Note: the two workers must print identical line content, otherwise M>1 line order is nondeterministic
# and the gate's byte diff fails (this is concurrency semantics, not a bug). So let them each
# compute independently and finally merge into one fixed summary line.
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
