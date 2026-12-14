# R48 P0：模块级 try 的 except-as 绑定名占模块级全局槽（IR 类型 unknown），
# 出口 release_globals 走 pa_rc_dec_unknown。函数级 except-as 仍绑定局部位槽。
def g(kind: int) -> int:
    try:
        if kind == 0:
            raise ValueError("zero")
        return kind
    except ValueError as e:
        return len(str(e))


s = 0
try:
    raise ValueError("boom")
except ValueError as e:
    print("caught", str(e))
    s = s + 1
print(s, g(0), g(5))
