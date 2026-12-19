// runtime/rt_win_abi.c —— Win64 ABI 桥（0.743）
//
// `pa_any_*_t` 返回 PaAnyPair（{i64,i64}）：SysV 用 %rax/%rdx 双寄存器返回，
// 但 Microsoft x64 ABI 对 16 字节结构体**用隐藏指针返回**（RCX=结果地址，实参
// 整体右移），生成代码按 %rax/%rdx 读会拿到垃圾。
//
// 处理方式：Win64 上生成代码改调 `*_win` 包装函数；包装函数用正常 C ABI
// 调用原函数（C 到 C 的隐藏指针是正确的），把结果写进两个全局槽，生成代码
// 调用后从全局槽取 payload/tag。单线程运行期下没有重入窗口（调用返回后
// 立刻读取，中间不调用任何东西）。
#include "rt_internal.h"

#if defined(_WIN32)

int64_t pa_win_abi_pair[2];   /* [0]=payload, [1]=tag */

void pa_any_arith_t_win(int64_t op, int64_t a, int64_t tag_a, int64_t b, int64_t tag_b,
                        int64_t reuse_ok) {
    PaAnyPair p = pa_any_arith_t(op, a, tag_a, b, tag_b, reuse_ok);
    pa_win_abi_pair[0] = p.v;
    pa_win_abi_pair[1] = p.tag;
}

void pa_any_neg_t_win(int64_t v, int64_t tag, int64_t reuse_ok) {
    PaAnyPair p = pa_any_neg_t(v, tag, reuse_ok);
    pa_win_abi_pair[0] = p.v;
    pa_win_abi_pair[1] = p.tag;
}

void pa_any_big_binary_t_win(int64_t op, int64_t a, int64_t tag_a, int64_t b,
                             int64_t tag_b) {
    PaAnyPair p = pa_any_big_binary_t(op, a, tag_a, b, tag_b);
    pa_win_abi_pair[0] = p.v;
    pa_win_abi_pair[1] = p.tag;
}

void pa_any_invert_t_win(int64_t v, int64_t tag) {
    PaAnyPair p = pa_any_invert_t(v, tag);
    pa_win_abi_pair[0] = p.v;
    pa_win_abi_pair[1] = p.tag;
}

void pa_dyn_from_optional_t_win(int64_t v, int64_t tag) {
    PaAnyPair p = pa_dyn_from_optional_t(v, tag);
    pa_win_abi_pair[0] = p.v;
    pa_win_abi_pair[1] = p.tag;
}

#endif
