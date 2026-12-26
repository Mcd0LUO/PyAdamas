# module-level b = [] with no refinement evidence stays list[unknown] in stage0
# (typecheck hole not filled): list.new{} elem_kind = 3,
# print/list elements go through pa_print_any_repr in the unknown domain.
b = []
print(b)
print(len(b))
b.append(5)
print(b)
