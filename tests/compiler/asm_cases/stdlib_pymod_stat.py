# R46 canonical：纯 Python stdlib 源模块（stat）—— import.module + 常量 extern 全局 + 函数值间接调用。
import stat

print(stat.S_IFREG)
print(stat.S_IFDIR)
print(stat.S_ISREG(stat.S_IFREG))
print(stat.S_ISDIR(stat.S_IFREG))
print(stat.S_IRUSR + stat.S_IWUSR)
