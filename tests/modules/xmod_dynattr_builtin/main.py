# 跨模块：内建 getattr()/hasattr() 的完整解析（定义模块 + 导入方两侧）。
import defmod

p = defmod.make(7)
k_base = "base"
k_tag = "tag"
k_nope = "nope"
# 定义模块内的非字面量 getattr：静态字段 / dict / __getattr__ / 缺省
print(defmod.lookup(p, k_base, -1))
print(defmod.lookup(p, k_tag, -1))
print(defmod.lookup(p, k_nope, -1))
print(defmod.has(p, k_base), defmod.has(p, k_tag), defmod.has(p, k_nope))
# 导入方自己的非字面量 getattr/hasattr（跨模块同一套运行期元数据）
print(getattr(p, k_base), getattr(p, k_tag), getattr(p, k_nope))
print(hasattr(p, k_base), hasattr(p, k_tag), hasattr(p, k_nope))
# 没有钩子的类：静态字段可解析，缺属性走缺省 / False
q = defmod.make_plain(3)
qk = "x"
qn = "missing"
print(defmod.lookup_plain(q, qk, -1))
print(defmod.lookup_plain(q, qn, -5))
print(defmod.has_plain(q, qk), defmod.has_plain(q, qn))
print(getattr(q, qk), getattr(q, qn, -7))
print(hasattr(q, qk), hasattr(q, qn))
# --- expect ---
# 7
# 10
# 42
# True True True
# 7 10 42
# True True True
# 3
# -5
# True False
# 3 -7
# True False
