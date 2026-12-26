# canonical: pure Python stdlib source module (stat) -- import.module + constant extern globals + indirect function calls.
import stat

print(stat.S_IFREG)
print(stat.S_IFDIR)
print(stat.S_ISREG(stat.S_IFREG))
print(stat.S_ISDIR(stat.S_IFREG))
print(stat.S_IRUSR + stat.S_IWUSR)
