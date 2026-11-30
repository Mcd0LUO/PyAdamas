// M3（0.873）：动态分派数据层单元测试。
// 直接构造类元数据 / vtable / MRO / 名字表，验证「名字 → 槽」解析。
#include <assert.h>
#include <stdio.h>
#include <string.h>

#include "rt_internal.h"

// rt_dyn.c 的实例路径引用 rc_index_has；本测试只走纯函数路径，给个 stub。
int rc_index_has(PyAdamasRc* h) {
    (void)h;
    return 0;
}

int main(void) {
    // 基类：get -> slot 0。
    static int64_t base_names[] = {1, (int64_t)(uintptr_t)"get", 0};
    static int64_t base_meta[10];
    static int64_t base_mro[2];
    static int64_t base_vt[2];
    base_meta[0] = (int64_t)(uintptr_t)base_mro;
    base_meta[8] = 0x1111;
    base_mro[0] = 1;
    base_mro[1] = (int64_t)(uintptr_t)base_meta;
    base_vt[0] = (int64_t)(uintptr_t)0xAAAA;

    // 派生类：get2 -> slot 0，MRO = [自己, 基类]。
    static int64_t der_names[] = {1, (int64_t)(uintptr_t)"get2", 0};
    static int64_t der_meta[10];
    static int64_t der_mro[3];
    static int64_t der_vt[2];
    der_meta[0] = (int64_t)(uintptr_t)der_mro;
    der_meta[8] = 0x2222;
    der_mro[0] = 2;
    der_mro[1] = (int64_t)(uintptr_t)der_meta;
    der_mro[2] = (int64_t)(uintptr_t)base_meta;
    der_vt[0] = (int64_t)(uintptr_t)0xBBBB;

    // 注册表：stable_id -> names。
    static int64_t reg[] = {2, 0x1111, 0, 0x2222, 0};
    reg[2] = (int64_t)(uintptr_t)base_names;
    reg[4] = (int64_t)(uintptr_t)der_names;
    pa_dyn_register_meta(reg);

    assert(pa_dyn_slot_in_vtable(base_vt, "get") == 0);
    assert(pa_dyn_slot_in_vtable(base_vt, "nope") == -1);
    // 派生类自身方法 + 继承方法（MRO 回溯）。
    assert(pa_dyn_slot_in_vtable(der_vt, "get2") == 0);
    assert(pa_dyn_slot_in_vtable(der_vt, "get") == 0);
    assert(pa_dyn_slot_in_vtable(der_vt, "nope") == -1);
    assert(pa_dyn_slot_in_vtable(NULL, "get") == -1);

    printf("dyn_meta ok\n");
    return 0;
}
