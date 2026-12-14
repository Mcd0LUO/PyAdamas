# R48 P0：模块级 `b = []` 在没有任何细化证据时 stage0 类型停在
# list[unknown]（typecheck 的洞未回填）：list.new{} 的 elem_kind = 3，
# print/list 元素按 unknown 域走 pa_print_any_repr。
b = []
print(b)
print(len(b))
b.append(5)
print(b)
