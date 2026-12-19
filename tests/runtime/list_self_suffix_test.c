// R34：pa_list_self_suffix 的路径覆盖测试（hot / handoff / pool 满 / 边界）。
//
// 编译期 lower/list_suffix.cpp 只对「唯一持有者 list 后缀原地收缩」的 IR 形态
// 发 pa_list_self_suffix，普通 pa 源码很难构造出「前缀里含非 ITUPLE 元素」的
// 触发条件 —— 这条 handoff 冷路径在套件里没有实测覆盖，所以这里直接对运行时
// 函数做单元测试：
//   1) hot 路径：kind1 列表 + 干净 ITUPLE 元素 + lo=1..4（hi==len）；
//   2) handoff：前缀里混入 str（rc==1 但 kind/marked 不是 LIST|ITUPLE），
//      逐元素交回 pa_rc_dec_slow，剩余后缀前搬/收缩必须与慢路径一致；
//   3) pool 满：先释放 >512 个 ITUPLE 灌满专用池，hot 路径的整段容量判定必须
//      交回冷路径；
//   4) 边界：空表 / lo==hi / 非法区间（原语义是清空，不得崩、不得读越界）。
#include <stdlib.h>
#include <stdint.h>
#include <stdio.h>

#include "rt_internal.h"

/* 项目正常 Release 构建给测试 TU 带 -DNDEBUG（assert 被编掉），这里用
   始终生效的 CHECK：断言失败必须让 ctest 真的红。 */
#define CHECK(cond)                                                       \
    do {                                                                  \
        if (!(cond)) {                                                    \
            fprintf(stderr, "CHECK FAILED %s:%d: %s\n", __FILE__, __LINE__, \
                    #cond);                                               \
            abort();                                                      \
        }                                                                 \
    } while (0)

static void* roots[2];

static PyAdamasList* make_int_tuple_list(int n) {
    PyAdamasList* l = pa_list_new(0, 1);
    for (int i = 0; i < n; ++i) {
        PyAdamasList* t = pa_tuple_new_filled(2, 0, 100 + i, 200 + i, 0, 0);
        pa_list_append(l, (int64_t)(uintptr_t)t, 1);
    }
    return l;
}

static void check_int_tuple_list(const PyAdamasList* l, int lo, int n) {
    CHECK(l->len == n - lo);
    for (int64_t k = 0; k < l->len; ++k) {
        const PyAdamasList* t = (const PyAdamasList*)(uintptr_t)l->data[k];
        CHECK(t->data[0] == 100 + lo + k && t->data[1] == 200 + lo + k);
    }
}

int main(void) {
    void* sp = __builtin_frame_address(0);
    pa_gc_init(roots, 0, sp);
    pa_rc_stats_init();
    pa_disable_unknown_index();

    /* 1) hot 路径：lo=1..4（hi==len 的队列前进形态）。 */
    for (int lo = 1; lo <= 4; ++lo) {
        PyAdamasList* l = make_int_tuple_list(6);
        const int n = 6;
        pa_list_self_suffix(l, lo, n);
        check_int_tuple_list(l, lo, n);
        pa_rc_dec(l);
    }

    /* 2) handoff 冷路径：前缀里混入 str 元素（形状不符，逐元素交回慢路径）。 */
    for (int lo = 1; lo <= 4; ++lo) {
        PyAdamasList* l = pa_list_new(0, 1);
        for (int i = 0; i < 6; ++i) {
            if (i % 2 == 0) {
                pa_list_append(l, (int64_t)(uintptr_t)pa_str_from_cstr("s"), 1);
            } else {
                PyAdamasList* t = pa_tuple_new_filled(2, 0, 10 + i, 20 + i, 0, 0);
                pa_list_append(l, (int64_t)(uintptr_t)t, 1);
            }
        }
        pa_list_self_suffix(l, lo, 6);
        CHECK(l->len == 6 - lo);
        pa_rc_dec(l);
    }

    /* 3) pool 满：释放 600 个干净 ITUPLE 把专用池灌满，hot 路径必须整段回退。 */
    {
        PyAdamasList* big = make_int_tuple_list(600);
        pa_rc_dec(big);
        PyAdamasList* l = make_int_tuple_list(6);
        pa_list_self_suffix(l, 4, 6);
        check_int_tuple_list(l, 4, 6);
        pa_rc_dec(l);
    }

    /* 4) 边界：空表、lo==hi、非法区间。 */
    {
        PyAdamasList* l = pa_list_new(0, 1);
        pa_list_self_suffix(l, 0, 0);
        CHECK(l->len == 0);
        pa_list_self_suffix(l, 3, 2);
        CHECK(l->len == 0);
        pa_rc_dec(l);
    }

    printf("list_self_suffix_test: ALL OK\n");
    return 0;
}
