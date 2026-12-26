# Self-documenting f-string format specifiers / comments inside f-string expressions
x = 3.14
print(f"{x=:.1f}")
print(f"{x=}")

y = 1
print(f"""{
    y  # comment with closing brace and colon
}""")

print(f"{y:#b}")

# --- expect ---
# x=3.1
# x=3.14
# 1
# 0b1
