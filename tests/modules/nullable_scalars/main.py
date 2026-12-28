from nullable_lib import echo, flip, update

print(echo(), echo(0.0), echo(-0.0), echo(1.25))
print(flip(None), flip(False), flip(True))
row: list[object] = [0.0, None]
rows: list[object] = [row]
update(rows)
print(row[0], row[1])
row.append(False)
try:
    update(rows)
except TypeError:
    print("rejected", row[0], row[2])

# --- expect ---
# None 0.0 -0.0 1.25
# None True False
# 2.5 None
# rejected 2.5 False
