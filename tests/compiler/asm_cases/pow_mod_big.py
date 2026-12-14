# R56 covunk：内建 pow —— 2 参标量 bin.pow、3 参（全 int / 含 big）big 模幂。
print(pow(2, 10))
print(pow(2.0, 3))
print(pow(2, 10, 1000))
b: big = 123456789012345678901234567890
print(pow(b, 5, 1000000007))
print(pow(2, 100, 1000000007))
