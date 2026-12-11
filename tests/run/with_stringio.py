import io

with io.StringIO() as s:
    print(s.write("hello"))
    print(s.getvalue())
print("done")

# --- expect ---
# 5
# hello
# done
