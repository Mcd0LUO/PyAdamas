# readonly 索引维护模式下，untracked 叶子（kind0 小元组）必须能被 unknown 探针识别（0.952）。
# 回归点：模块没有容器全局 → 编译器判「可跳过索引维护」→ 叶子不进索引 →
# pa_unknown_is_heap 恒 false → 元组判等走错分支（静默错值）。
print([(1, 2)] == [(1, 2)])
print(list(enumerate([(1, 2), (3,)]))[0][1] == (1, 2))
print(list(enumerate([(1, 2), (3,)]))[1][1] == (9, 9))
print(list(enumerate([(1, 2)]))[0][1] == (1, 3))

# --- expect ---
# True
# True
# False
# False
