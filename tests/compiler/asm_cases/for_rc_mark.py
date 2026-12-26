# when a for-range body produces temporary heap values, stage0 keeps loop watermark mark/cleanup
# (one each at body/incr/orelse/end); whole scaffolding removed when net push is 0 (control branch).
out = []
for i in range(4):
    out.append(str(i))
print(out)

n = 0
acc = ""
for i in range(3):
    n = n + i
    acc = acc + str(i)
print(n, acc)

for j in range(2):
    n = n + 1
print(n)
