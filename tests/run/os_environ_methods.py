# os.environ.pop()/update() really write back to the process environment: positional/keyword/alias module/error paths/cleanup.
import os
import os as o

pid_s = str(os.getpid())
k1 = "PYADAMAS_TEST_POP_A_" + pid_s
k2 = "PYADAMAS_TEST_POP_B_" + pid_s
k3 = "PYADAMAS_TEST_POP_C_" + pid_s
ku = "pya弹键_" + pid_s

try:
    os.environ[k1] = "v1"
    print("pop_hit", os.environ.pop(k1), k1 not in os.environ, os.getenv(k1) is None)
    os.environ[k1] = "v2"
    print("pop_default_unused", os.environ.pop(k1, "fallback"), k1 not in os.environ)
    print("pop_missing_default", os.environ.pop(k1, "fallback"), os.getenv(k1) is None)
    try:
        os.environ.pop(k1)
        print("bad_missing_pop")
    except KeyError:
        print("pop_missing_keyerror")
    os.environ[ku] = "中文值"
    print("pop_unicode", os.environ.pop(ku), os.getenv(ku) is None)

    o.environ[k2] = "alias"
    print("pop_alias", o.environ.pop(k2), k2 not in os.environ)

    os.environ.update({k1: "u1", k2: "u2", ku: "u值"})
    print("update_dict", os.getenv(k1), os.environ[k2], os.getenv(ku))
    os.environ.update({k1: "u1b"})
    print("update_overwrite", os.getenv(k1), os.environ[k1])
    o.environ.update({k2: "alias_upd"})
    print("update_alias", o.environ[k2], os.getenv(k2))

    # For update(k=...) the key is the literal keyword identifier (as in CPython), not the value of a same-named variable.
    os.environ.update(PYADAMAS_TEST_KW_A="kw值")
    print("update_kw", os.environ["PYADAMAS_TEST_KW_A"], os.getenv("PYADAMAS_TEST_KW_A"))
    o.environ.update(PYADAMAS_TEST_KW_B="kw2", PYADAMAS_TEST_KW_C="kw键")
    print("update_kw_multi", o.environ["PYADAMAS_TEST_KW_B"], os.environ["PYADAMAS_TEST_KW_C"])
    os.environ.update({})
    print("update_empty", os.environ[k1], os.environ["PYADAMAS_TEST_KW_A"])

    copied: dict[str, str] = dict(os.environ)
    print("copy_snapshot", copied[k1], copied["PYADAMAS_TEST_KW_A"])
finally:
    for kk in [k1, k2, k3, ku, "PYADAMAS_TEST_KW_A", "PYADAMAS_TEST_KW_B", "PYADAMAS_TEST_KW_C"]:
        if kk in os.environ:
            del os.environ[kk]
print("cleaned", k1 not in os.environ and k2 not in os.environ and k3 not in os.environ and ku not in os.environ
      and "PYADAMAS_TEST_KW_A" not in os.environ and "PYADAMAS_TEST_KW_C" not in os.environ)
# --- expect ---
# pop_hit v1 True True
# pop_default_unused v2 True
# pop_missing_default fallback True
# pop_missing_keyerror
# pop_unicode 中文值 True
# pop_alias alias True
# update_dict u1 u2 u值
# update_overwrite u1b u1b
# update_alias alias_upd alias_upd
# update_kw kw值 kw值
# update_kw_multi kw2 kw键
# update_empty u1b kw值
# copy_snapshot u1b kw值
# cleaned True
