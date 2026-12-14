# R48 P0：for-range 循环体产生临时堆值时，stage0 保留循环水位 mark/cleanup
# （body/incr/orelse/end 各一条）；净 push 为 0 时整条脚手架删除（对照分支）。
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
