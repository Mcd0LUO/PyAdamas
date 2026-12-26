# os.environ subscript write-back to real process env: write/overwrite/+=/*=/delete/alias/non-ASCII keys and values/single evaluation.
import os
import os as o

pid_s = str(os.getpid())
k1 = "PYADAMAS_TEST_ENV_A_" + pid_s
k2 = "PYADAMAS_TEST_ENV_B_" + pid_s
k3 = "PYADAMAS_TEST_ENV_C_" + pid_s
ku = "pya测试键_" + pid_s


def env_key_once() -> str:
    global calls
    calls += 1
    return k1


calls = 0
try:
    os.environ[k1] = "v1"
    print("write_read", os.environ[k1], os.getenv(k1), k1 in os.environ, os.environ.get(k1))
    os.environ[k1] = "v2"
    print("overwrite", os.environ[k1] == "v2" and os.getenv(k1) == "v2")
    os.environ[k1] = "a"
    for piece in ["b", "c", "尾"]:
        os.environ[k1] += piece
    print("plus_loop", os.environ[k1], os.getenv(k1))
    os.environ[k2] = "xy"
    os.environ[k2] *= 3
    print("repeat", os.environ[k2])

    o.environ[k2] = "别名"
    print("alias_write", o.environ[k2], os.environ[k2], o.environ.get(k2))
    o.environ[k2] += "!"
    print("alias_plus", os.getenv(k2))
    del o.environ[k2]
    print("alias_del", k2 not in os.environ and o.environ.get(k2) is None)

    os.environ[ku] = "值🙂汉字"
    print("unicode_value", os.environ[ku] == "值🙂汉字", os.getenv(ku) == "值🙂汉字", ku in os.environ)
    os.environ[ku] = "值🙂二"
    print("unicode_overwrite", os.getenv(ku) == "值🙂二", os.environ[ku] == "值🙂二")
    del os.environ[ku]
    print("unicode_del", ku not in os.environ and os.getenv(ku) is None)

    # del with multiple targets in order: environ key written back, plain dict index deleted, key expr evaluated once.
    os.environ[k1] = "mix"
    d = {"x": 10, "y": 20}
    del os.environ[env_key_once()], d["x"]
    print("mixed_del_once", calls == 1, k1 not in os.environ, len(d), "y" in d)

    try:
        del os.environ[k1]
        print("bad_missing_del")
    except KeyError:
        print("missing_del_keyerror")
    try:
        os.environ[k1] += "z"
        print("bad_missing_plus")
    except KeyError:
        print("missing_plus_keyerror")
    print("env_nonempty", len(os.environ) > 0 and len(o.environ) > 0)
finally:
    for kk in [k1, k2, k3, ku]:
        if kk in os.environ:
            del os.environ[kk]
print("cleaned", k1 not in os.environ and ku not in os.environ)
# --- expect ---
# write_read v1 v1 True v1
# overwrite True
# plus_loop abc尾 abc尾
# repeat xyxyxy
# alias_write 别名 别名 别名
# alias_plus 别名!
# alias_del True
# unicode_value True True True
# unicode_overwrite True True
# unicode_del True
# mixed_del_once True True 1 True
# missing_del_keyerror
# missing_plus_keyerror
# env_nonempty True
# cleaned True
