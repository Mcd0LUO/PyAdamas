// common/tag_defs.h —— unknown 值平行 tag 的编码与静态类型映射（P3 + P2 扩展）
//
// 从 backend/impl.h 拆出（文件规模硬限制 1200 行）。tag 是编译器内部
// 旁路：值仍是 8B i64，UNK(0) 一律回退探针（正确性不依赖传播完备）。
//
// 编号（PaTag，定义在 common/type.h，与 runtime/rt_any.c 的 PA_TAG_* 逐字对应）：
//   P3 默认：UNK/INT/FRAW/FBOX/STR/HEAP，堆 ⇔ tag>=3。
//   P2（PYADAMAS_TYPE_TAGS）在**不改动 P3 既有取值**的前提下追加：
//   非堆标量：NONE=6 / BOOL=7；堆子类：TUPLE=8 / SET=9 / BYTES=10 / CLASS=11 / BIG=12。
// per-kind 映射在 common/type.h 的 ty_kind_traits（tag / tag_typed / tag_gated）。
#pragma once

#include <cstdint>

#include "common/type.h"

namespace pyadamas {

// 运行期类型码（pa_any_type 的返回值 / pa_any_type_is 的谓词实参）。
// 与 runtime/rt_any.c 的 PA_TYPE_* 逐字对应（docs/numeric-types-design.md §2.2）。
// isinstance(x, int) 对 BOOL 也为真（CPython 里 bool 是 int 的子类），由
// pa_any_type_is 处理；object 匹配一切。
enum PaTypeCode : int64_t {
    kTypeNone = 0,
    kTypeBool = 1,
    kTypeInt = 2,
    kTypeFloat = 3,
    kTypeStr = 4,
    kTypeBytes = 5,
    kTypeList = 6,
    kTypeDict = 7,
    kTypeTuple = 8,
    kTypeSet = 9,
    kTypeObject = 10,
    kTypeClass = 11,
    kTypeOther = 12,
    kTypeBig = 13,
};

// 静态类型导出的 tag（typed vreg 作 unknown 实参/存储源时用）。
// Optional 的机器表示是「内层值或 0」，内层可能是指针也可能是标量，保守 UNK。
// type_tags=true 时 None/Bool/Tuple/Set/Bytes/类对象各得专 tag（见 traits 表）；
// 关闭时这些 kind 回落（Bool/None→INT，堆子类→HEAP），与旧 switch 逐 kind 等价。
inline int64_t static_tag_of(const TypePtr& t, bool type_tags) {
    if (!t) return kTagUnk;
    return runtime_tag_of(t->kind, type_tags);
}

}  // namespace pyadamas
