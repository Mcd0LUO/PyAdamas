// ir/ir.cpp —— IR 的可读打印
//
// 打印器的用处不只是调试：`pyadamas ir x.py` 的输出是降级阶段的验收标准。
// 每条指令都带结果类型注释，能一眼看出前端推出来的类型对不对。
#include "ir/ir.h"
#include "typecheck/types.h"  // type_name / FuncInfo（IR dump 用；IR 数据本身只依赖 common/type.h）

#include <charconv>
#include <deque>
#include <iterator>
#include <string_view>
#include <vector>
#include "common/pa_format.h"
#include <cstdlib>
#include <cstdio>
#include <ostream>

namespace pyadamas {
namespace {

// 注释热路径每指令要拿到 "	%N" 这样的 vreg 文本。原来每次 std::format
// 一个新串（每条指令 3 个操作数 + 目标 → 3~4 次分配）；改成按 vreg 编号缓存，
// 文本完全相同（"%N"，N 为十进制）。
std::string_view vreg_str(VReg r) {
    static constexpr std::string_view kNone = "_";
    // deque 而非 vector：resize 在尾部追加元素**不失效已有元素的引用/指针**。
    // vector resize 会重分配搬移所有 std::string，使先前返回的 string_view 悬空
    // （text_into 单条 format_to 里多个 vreg_str 实参先求值，大 r 触发 resize
    // 使小 r 的 view 失效 → heap-use-after-free，ASan 编译器构建实测）。
    // P1-C2：整段模块并行的前置改造 —— 缓存必须线程私有。同一份文本
    // 在每个线程内各自缓存，输出字节不变（缓存只影响分配，不影响内容）。
    static thread_local std::deque<std::string> cache;
    if (r == kNoReg) return kNone;
    if (static_cast<size_t>(r) >= cache.size()) cache.resize(static_cast<size_t>(r) + 1);
    std::string& s = cache[r];
    if (s.empty()) {
        char b[12];
        auto rr = std::to_chars(b, b + sizeof b, r);
        s.reserve(static_cast<size_t>(rr.ptr - b) + 1);
        s += '%';
        s.append(b, rr.ptr);
    }
    return s;
}

}  // namespace

// 重新扫描整个函数，重建稳定 ID 与 use-def 索引。
//
// 触发时机：任何会改动块/指令结构的 pass 之后（内联、循环旋转、
// 边界版本化、DCE 删除）。代价 O(指令数)，相对那些 pass 本身可忽略。
//
// 索引的语义（刻意保持简单）：
//   def_of[v]   = 定义 v 的最后一条指令 id（多次定义只留最后一条）
//   uses_of[v]  = 所有把 v 当操作数读的指令 id（按扫描顺序）
// 不做 SSA 那套精确单定义检查 —— 这个 IR 的 vreg 本来就是可多次定义的
// 临时值，索引只服务「快速找到使用点」，不承担正确性判定。
void IRFunction::rebuild_use_def() {
    block_by_id.clear();
    for (int b = 0; b < static_cast<int>(blocks.size()); ++b)
        block_by_id[ensure_block_id(blocks[static_cast<size_t>(b)])] = b;
    // inst_by_id / def_of / uses_of 已无读者，不再重建（见 ir/types.h 注释）。
    // 指令 id 本身仍要分配：pass 新建指令后 id 保持唯一、0 只表示未分配。
    for (auto& blk : blocks)
        for (Inst& in : blk.insts) ensure_inst_id(in);
}
// 调试期校验：op 与 idx.kind 是否匹配。
//
// 这是 Operand 存在的**主要理由**：原来 idx 是裸 int32_t，op 说它是
// 槽号、代码里却填了全局号，编译器完全不管。现在 kind 被记下来，
// 这里能在 dump / 断言时抓出来。迁移期 kind 可能是 None（存量代码还没
// 改成显式构造），所以 None 一律放行 —— 等迁移完成再收紧成必填。
static bool idx_kind_ok(IrOp op, Operand::Kind k) {
    if (k == Operand::None) return true;  // 迁移期放行
    switch (op) {
        case IrOp::LoadSlot:
        case IrOp::StoreSlot:
        case IrOp::SlotAddr:
            return k == Operand::Slot;
        case IrOp::LoadGlobal:
        case IrOp::StoreGlobal:
        case IrOp::GlobalAddr:
            return k == Operand::Global;
        case IrOp::ConstStr:
            return k == Operand::Str;
        case IrOp::ConstBig:
            return k == Operand::Big;
        // FuncAddr / FuncCode / ClassAddr 把目标下标放在 **imm** 里（idx 保持 -1），
        // 不该参与 idx.kind 校验（0.635）：原来要求 Operand::Func/Class，只因迁移期
        // 「None 一律放行」才没误报。CallDirect 同样走 imm。
        case IrOp::CallDirect:
            return k == Operand::Func;
        case IrOp::CallExtern:
        case IrOp::LoadExtern:
        case IrOp::StoreExtern:
            return k == Operand::Extern;
        case IrOp::FieldLoad:
        case IrOp::FieldStore:
            return k == Operand::Field;
        default:
            return true;  // 该 op 不用 idx
    }
}

// 指令文本：直接写进调用方缓冲区。
//
// 每条指令在 codegen 里都会发一条 asm 注释（注释是 asm 输出的一部分，
// 必须逐字节保留）。原实现每次都 std::format 出新串，调用方再拼前缀、
// 再拷进 MItem：每指令 3~5 次堆分配。format_to 追加到复用缓冲区后，
// 分配次数降到 1（MItem 自己那一份），文本逐字节相同。
void Inst::text_into(std::string& buf) const {
    static const bool ir_check = std::getenv("PYADAMAS_IR_CHECK") != nullptr;
    if (ir_check && !idx_kind_ok(op, idx.kind))
        std::fprintf(stderr, "[ir] op=%s idx.kind=%d 不匹配（值 %d）\n",
                     irop_name(op), static_cast<int>(idx.kind), idx.value);
    std::string& out = buf;
    switch (op) {
        case IrOp::ConstInt:
            out += pa_format("{} = const.int {}", vreg_str(dst), imm);
            return;
        case IrOp::ConstFloat:
            out += pa_format("{} = const.float {}", vreg_str(dst), fimm);
            return;
        case IrOp::ConstStr:
            out += pa_format("{} = const.str #{}", vreg_str(dst), idx.value);
            return;
        case IrOp::ConstNone:
            out += pa_format("{} = const.none", vreg_str(dst));
            return;
        case IrOp::ConstBig:
            out += pa_format("{} = const.big #{}", vreg_str(dst), idx.value);
            return;
        case IrOp::FuncAddr:
            out += pa_format("{} = func.addr f{}", vreg_str(dst), imm);
            return;
        case IrOp::FuncCode:
            out += pa_format("{} = func.code f{}", vreg_str(dst), imm);
            return;
        case IrOp::Mov:
            out += pa_format("{} = mov {}", vreg_str(dst), vreg_str(a));
            return;
        case IrOp::Bin:
            out += pa_format("{} = bin.{} {}, {}", vreg_str(dst), bin_name(bop), vreg_str(a),
                           vreg_str(b));
            return;
        case IrOp::Un:
            out += pa_format("{} = un.{} {}", vreg_str(dst), un_name(uop), vreg_str(a));
            return;
        case IrOp::Cmp:
            out += pa_format("{} = cmp.{} {}, {}", vreg_str(dst), cmp_name(cop), vreg_str(a),
                           vreg_str(b));
            return;
        case IrOp::Convert:
            out += pa_format("{} = convert {}", vreg_str(dst), vreg_str(a));
            return;
        case IrOp::LoadSlot:
            out += pa_format("{} = load.slot s{}", vreg_str(dst), idx.value);
            return;
        case IrOp::StoreSlot:
            out += pa_format("store.slot s{}, {}", idx.value, vreg_str(a));
            return;
        case IrOp::LoadGlobal:
            out += pa_format("{} = load.global g{}", vreg_str(dst), idx.value);
            return;
        case IrOp::StoreGlobal:
            out += pa_format("store.global g{}, {}", idx.value, vreg_str(a));
            return;
        case IrOp::GlobalAddr:
            out += pa_format("{} = global.addr g{}", vreg_str(dst), idx.value);
            return;
        case IrOp::ClassAddr:
            out += pa_format("{} = class.addr c{}", vreg_str(dst), imm);
            return;
        case IrOp::MakeList:
        case IrOp::MakeTuple: {
            out += pa_format("{} = {}{{", vreg_str(dst),
                           op == IrOp::MakeList ? "list.new" : "tuple.new");
            for (size_t i = 0; i < args.size(); ++i) {
                if (i) buf += ", ";
                buf += vreg_str(args[i]);
            }
            buf += '}';
            return;
        }
        case IrOp::IndexLoad:
            out += pa_format("{} = index.get {}[{}]", vreg_str(dst), vreg_str(a), vreg_str(b));
            return;
        case IrOp::IndexLoadUnchecked:
            out += pa_format("{} = index.get.unchecked {}[{}]", vreg_str(dst), vreg_str(a),
                           vreg_str(b));
            return;
        case IrOp::IndexStore:
            out += pa_format("index.set {}[{}] = {}", vreg_str(a), vreg_str(b), vreg_str(c));
            return;
        case IrOp::IndexStoreUnchecked:
            out += pa_format("index.set.unchecked {}[{}] = {}", vreg_str(a), vreg_str(b),
                           vreg_str(c));
            return;
        case IrOp::Len:
            out += pa_format("{} = len {}", vreg_str(dst), vreg_str(a));
            return;
        case IrOp::ObjNew:
            out += pa_format("{} = obj.new c{}", vreg_str(dst), imm);
            return;
        case IrOp::FieldLoad:
            out += pa_format("{} = field.get {}+{}", vreg_str(dst), vreg_str(a), imm);
            return;
        case IrOp::FieldStore:
            out += pa_format("field.set {}+{} = {}", vreg_str(a), imm, vreg_str(b));
            return;
        case IrOp::PtrLoad:
            out += pa_format("{} = ptr.load {}[{}]", vreg_str(dst), vreg_str(a), vreg_str(b));
            return;
        case IrOp::PtrStore:
            out += pa_format("ptr.store {}[{}] = {}", vreg_str(a), vreg_str(b), vreg_str(c));
            return;
        case IrOp::VCall: {
            out += pa_format("{} = vcall {}[{}]({}", vreg_str(dst), vreg_str(a), imm,
                           vreg_str(a));
            for (size_t i = 0; i < args.size(); ++i) {
                buf += ", ";
                buf += vreg_str(args[i]);
            }
            buf += ')';
            // P8：2 路守卫直调的静态候选（只在 PYADAMAS_DEVIRT_GUARD 开启时设置）。
            if (guard_fn0 >= 0) {
                out += pa_format(" guard=(f{}", guard_fn0);
                if (guard_fn1 >= 0) out += pa_format(",f{}", guard_fn1);
                out += ')';
            }
            return;
        }
        case IrOp::VCallStatic: {
            out += pa_format("{} = vcall.static {}[{}](", vreg_str(dst), vreg_str(a), imm);
            for (size_t i = 0; i < args.size(); ++i) {
                if (i) buf += ", ";
                buf += vreg_str(args[i]);
            }
            buf += ')';
            return;
        }
        case IrOp::SuperVCall: {
            out += pa_format("{} = super[{}] {}[{}]({}", vreg_str(dst), idx.value, vreg_str(a), imm,
                           vreg_str(a));
            for (size_t i = 0; i < args.size(); ++i) {
                buf += ", ";
                buf += vreg_str(args[i]);
            }
            buf += ')';
            return;
        }
        case IrOp::CallDirect: {
            out += pa_format("{} = call.direct f{}(", vreg_str(dst), idx.value);
            for (size_t i = 0; i < args.size(); ++i) {
                if (i) buf += ", ";
                buf += vreg_str(args[i]);
            }
            buf += ')';
            return;
        }
        case IrOp::CallPtr: {
            out += pa_format("{} = call.ptr {}(", vreg_str(dst), vreg_str(a));
            for (size_t i = 0; i < args.size(); ++i) {
                if (i) buf += ", ";
                buf += vreg_str(args[i]);
            }
            buf += ')';
            return;
        }
        case IrOp::StructNew:
            out += pa_format("{} = struct.new {}", vreg_str(dst), imm);
            return;
        case IrOp::StructCopy:
            out += pa_format("{} = struct.copy {}, {}", vreg_str(dst), vreg_str(a), imm);
            return;
        case IrOp::Call: {
            out += pa_format("{} = call {}(", vreg_str(dst), vreg_str(a));
            for (size_t i = 0; i < args.size(); ++i) {
                if (i) buf += ", ";
                buf += vreg_str(args[i]);
            }
            buf += ')';
            return;
        }
        case IrOp::CallRt: {
            out += pa_format("{} = call.rt {}(", vreg_str(dst),
                           rt_name(static_cast<RtFn>(imm)));
            for (size_t i = 0; i < args.size(); ++i) {
                if (i) buf += ", ";
                buf += vreg_str(args[i]);
            }
            buf += ')';
            return;
        }
        case IrOp::CallExtern: {
            out += pa_format("{} = call.extern e{}(", vreg_str(dst), idx.value);
            for (size_t i = 0; i < args.size(); ++i) {
                if (i) buf += ", ";
                buf += vreg_str(args[i]);
            }
            buf += ')';
            return;
        }
        case IrOp::LoadExtern:
            out += pa_format("{} = load.extern v{}", vreg_str(dst), idx.value);
            return;
        case IrOp::StoreExtern:
            out += pa_format("store.extern v{}, {}", idx.value, vreg_str(a));
            return;
        case IrOp::Setjmp:
            out += pa_format("{} = setjmp {}", vreg_str(dst), vreg_str(a));
            return;
        case IrOp::EhBegin:
            buf += "eh.begin";
            return;
        case IrOp::EhEnd:
            buf += "eh.end";
            return;
        case IrOp::EhLandingPad:
            buf += "eh.landing.pad";
            return;
        case IrOp::ImportModule:
            out += pa_format("import.module m{}", imm);
            return;
        case IrOp::SlotAddr:
            out += pa_format("{} = slot.addr s{}", vreg_str(dst), idx.value);
            return;
        case IrOp::GenNew:
            out += pa_format("{} = gen.new g{}", vreg_str(dst), imm);
            return;
        case IrOp::GenSetSlot:
            out += pa_format("gen.set {}, s{}, {}",
                           args.empty() ? std::string_view("_") : vreg_str(args[0]), idx.value,
                           args.size() > 1 ? vreg_str(args[1]) : std::string_view("_"));
            return;
        case IrOp::GenGetState:
            out += pa_format("{} = gen.state", vreg_str(dst));
            return;
        case IrOp::GenClosing:
            out += pa_format("{} = gen.closing", vreg_str(dst));
            return;
        case IrOp::GenSent:
            out += pa_format("{} = gen.sent", vreg_str(dst));
            return;
        case IrOp::GenYield:
            out += pa_format("gen.yield {}, state={}", vreg_str(a), imm);
            return;
        case IrOp::GenAwait:
            out += pa_format("gen.await {}, state={}", vreg_str(a), imm);
            return;
        case IrOp::GenGetExc:
            out += pa_format("{} = gen.exc", vreg_str(dst));
            return;
        case IrOp::GenTakeExc:
            out += pa_format("{} = gen.take.exc", vreg_str(dst));
            return;
        case IrOp::GenRethrow:
            buf += "gen.rethrow";
            return;
        case IrOp::GenDone:
            if (a == kNoReg) {
                buf += "gen.done";
            } else {
                out += pa_format("gen.done {}", vreg_str(a));
            }
            return;
        case IrOp::Jump:
            out += pa_format("jump bb{}", target);
            return;
        case IrOp::Branch:
            out += pa_format("branch {}, bb{}, bb{}", vreg_str(a), target, target2);
            return;
        case IrOp::Return:
            if (a == kNoReg) {
                buf += "return none";
            } else {
                out += pa_format("return {}", vreg_str(a));
            }
            return;
    }
    buf += '?';
}

std::string Inst::text() const {
    std::string s;
    s.reserve(64);
    text_into(s);
    return s;
}

bool ir_type_contains_unknown(const TypePtr& t) {
    // 容器元素类型可能递归指回容器自身，限制深度避免无限下钻。
    struct Walk {
        static bool go(const TypePtr& x, int depth) {
            if (!x || depth > 8) return false;
            if (x->kind == TyKind::Unknown) return true;
            for (const auto& s : x->sub)
                if (go(s, depth + 1)) return true;
            if (x->fn) {
                for (const auto& p : x->fn->pos)
                    if (go(p.ty, depth + 1)) return true;
                for (const auto& p : x->fn->kwonly)
                    if (go(p.ty, depth + 1)) return true;
                if (go(x->fn->ret, depth + 1)) return true;
                if (go(x->fn->vararg_ty, depth + 1)) return true;
                if (go(x->fn->kwarg_ty, depth + 1)) return true;
                if (go(x->fn->async_result, depth + 1)) return true;
            }
            return false;
        }
    };
    return Walk::go(t, 0);
}

/* 判断一个类型里的 unknown 是否只出现在**容器元素**位置。
 *
 * 这是方案 B 的核心：全局 rc_index 的作用是「拿一个机器字反查它是不是堆对象」。
 * 只有下面两种情况真的需要它：
 *
 *   1. 一个**槽 / 返回值 / 参数**的静态类型是 unknown —— 这个字可能是堆指针，
 *      也可能是整数，release 时必须反查；
 *   2. 容器元素类型是 unknown 且该容器**没有**逐元素位图覆盖。
 *
 * 而 `list[unknown]` 这种「unknown 只在元素位置」的情况，方案 A 的 heap_bits
 * 已经在写入点按静态类型记录了每个元素是不是堆指针，销毁时不需要反查。
 *
 * 所以：容器（list/tuple/set/dict 的 value）内部的 unknown 不算「需要索引」。 */
static bool unknown_only_in_containers(const TypePtr& t, int depth) {
    if (!t || depth > 8) return true;
    switch (t->kind) {
        case TyKind::Unknown:
            return false;   // 裸 unknown：需要索引
        case TyKind::List:
        case TyKind::Set:
        case TyKind::Tuple:
        case TyKind::Dict:
            // 0.952：**装 unknown 的容器不安全**。元素类型是 unknown 时容器的
            // own 类别是 2（未定型），销毁 / clear 走 pa_own_dec(2, v) →
            // pa_rc_dec_unknown(v) → 查 RC 索引；索引维护一关探针恒 false，
            // 堆元素永不释放（未标注 set 20 万次 add/clear 泄漏 30MB）。
            for (const auto& sub : t->sub)
                if (!unknown_only_in_containers(sub, depth + 1)) return false;
            return true;
        case TyKind::Optional:
            // Optional[unknown] 等价于裸 unknown。
            if (t->sub.empty()) return true;
            return unknown_only_in_containers(t->sub[0], depth + 1);
        case TyKind::Func:
            if (t->fn) {
                for (const auto& p : t->fn->pos)
                    if (!unknown_only_in_containers(p.ty, depth + 1)) return false;
                for (const auto& p : t->fn->kwonly)
                    if (!unknown_only_in_containers(p.ty, depth + 1)) return false;
                if (!unknown_only_in_containers(t->fn->ret, depth + 1)) return false;
                if (!unknown_only_in_containers(t->fn->vararg_ty, depth + 1)) return false;
                if (!unknown_only_in_containers(t->fn->kwarg_ty, depth + 1)) return false;
            }
            return true;
        default:
            return true;
    }
}

/* 判断模块能否关闭**索引维护**（方案 C）。
 *
 * 与 needs_unknown_index 的区别：
 *   - needs_unknown_index=true  → 代码里有「反查这个字是不是堆对象」的
 *     依赖，索引必须建；
 *   - needs_unknown_index=false → exact-RC，索引完全不建；
 *   - **本函数**回答第三种情况：代码里有 unknown 值，但那些值只走
 *     「容器位图 / 帧记录」等不依赖索引的路径 —— 索引建了也没人查，
 *     维护它是纯开销。
 *
 * 实测依据（关闭索引维护跑全量 205 个用例）：45 个失败全部集中在
 * 生成器 / 协程 / 异常类 / 类对象 / 裸 unknown 槽这几类。反过来说，
 * 不含这些特性的模块可以安全关闭 —— bench_rc_gen 正是这种，省 22ms。
 *
 * 保守起见这里只放行**明确安全**的特征组合，任何一项可疑都返回 false。 */
static bool type_mentions_unknown(const TypePtr& t) {
    if (!t) return false;
    if (t->kind == TyKind::Unknown) return true;
    for (const auto& sub : t->sub)
        if (type_mentions_unknown(sub)) return true;
    return false;
}

bool ir_module_can_skip_index_maint(const IRModule& m) {
    // 生成器 / 协程：运行时用 unknown 保守 retain 帧值，依赖索引。
    if (!m.generators.empty()) return false;
    // **只要不是纯内置运算就排除。**
    //
    // 运行时内部的实现细节会用 pa_rc_inc_unknown / pa_rc_dec_unknown 处理
    // 动态值，那些调用在 IR 里只是一个普通 CallRt，看不出它依赖索引：
    //   - 185_fnmatch / 186_copy → 列表元素丢失；
    //   - 86_popen → 字符串被多包一层引号（IsStr 判断失效）。
    //
    // m.imports 记不到 subprocess 这类内置模块（它们不走 import 列表），
    // 所以用更硬的判据：**全局变量只允许内置标量 / 容器类型**。
    //
    // 86_popen 的全局是 `subprocess.Popen`，它的运行时实现会调用 IsStr 之类
    // 依赖索引的判定（表现为字符串被多包一层引号）。只放行纯内置类型的模块。
    if (m.funcs.size() > 1) return false;
    if (!m.imports.empty()) return false;
    /* 0.954：函数内出现含 unknown 的类型也不许关索引。
       含 unknown 值的内联 dict/list 在 readonly 时不会进 RC 索引，
       而运行期探针只查索引 → 活对象被判成整数（第 179 轮 json 动态序列化
       实测；同类已第 4 次：readonly 叶子/内联元组/静态字面量/含 unknown 容器）。 */
    for (const auto& uf : m.funcs) {
        if (!uf) continue;
        for (const auto& t : uf->vreg_ty)
            if (type_mentions_unknown(t)) return false;
        for (const auto& t : uf->slot_ty)
            if (type_mentions_unknown(t)) return false;
    }
    for (const auto& g : m.globals) {
        if (!g.ty) continue;
        switch (g.ty->kind) {
            case TyKind::Unknown:
                // 与 needs_unknown_index 同一口径（0.635）：裸 unknown 全局的值
                // 可能是整数也可能是堆指针，exact-RC 的回退探测要查索引；
                // 关掉索引后 release_globals 会读已释放对象的头部（UAF）。
                // 只有「unknown 仅出现在容器元素位置」才安全。
                if (!unknown_only_in_containers(g.ty, 0)) return false;
                break;
            case TyKind::None:
            case TyKind::Bool:
            case TyKind::Int:
            case TyKind::Float:
            case TyKind::Str:
            case TyKind::Bytes:
            case TyKind::List:
            case TyKind::Dict:
            case TyKind::Tuple:
            case TyKind::Set:
            case TyKind::Range:
            case TyKind::Optional:
                // 0.952：容器元素含 unknown 时，销毁/clear 的释放走 RC 索引探针，
                // 不能关闭索引维护。
                if (!unknown_only_in_containers(g.ty, 0)) return false;
                break;
            default:
                // Class / File / Popen / Regex / DateTime … 都可能依赖索引。
                return false;
        }
    }
    for (const auto& fp : m.funcs) {
        const IRFunction& f = *fp;
        for (const auto& b : f.blocks)
            for (const auto& in : b.insts) {
                // 0.952：只要指令里出现 unknown 结果/操作数，运行期就可能走
                // pa_unknown_is_heap 探针；readonly 模式（不维护索引）下探针对
                // untracked 叶子失效（判等静默错值 / 容器元素泄漏）。
                // 所以含 unknown 的模块一律不允许关闭索引维护。
                {
                    auto unk = [](const TypePtr& t) {
                        return t && t->kind == TyKind::Unknown;
                    };
                    if (unk(in.ty)) return false;
                    for (VReg r : in.args)
                        if (r < static_cast<VReg>(f.vreg_ty.size()) && unk(f.vreg_ty[r])) return false;
                    for (VReg r : {in.dst, in.a, in.b, in.c})
                        if (r != kNoReg && r < static_cast<VReg>(f.vreg_ty.size()) && unk(f.vreg_ty[r]))
                            return false;
                }
                if (in.op != IrOp::CallRt) continue;
                RtFn fn = static_cast<RtFn>(in.imm);
                switch (fn) {
                    // 类 / 异常 / 运行期类型检查：靠索引确认「这个字是哪个类」。
                    case RtFn::IsInstance:
                    case RtFn::IsInstanceClass:
                    case RtFn::ClassNew:
                    case RtFn::ClassName:
                    case RtFn::ClassRepr:
                    case RtFn::IsNamedClass:
                    case RtFn::IsException:
                    case RtFn::IsSeq:
                    case RtFn::IsDict:
                    case RtFn::IsStr:
                    case RtFn::IsComplex:
                    case RtFn::StrEqUnknown:
                    case RtFn::ComplexEqUnknown:
                    // unknown 真值 / repr 打印 / 通用打印都要靠索引确认
                    // 「这个机器字确实是堆对象」；索引只读（跳过维护）会让
                    // 字面量 str 探不到（空串恒真、打印出地址）。
                    case RtFn::TruthAny:
                    case RtFn::PrintAny:
                    case RtFn::PrintAnyRepr:
                        return false;
                    // CPython 桥：结果是 unknown 机器字，float 盒/容器在
                    // 运行时分配，必须进存活索引才能被探针/print/temp 认出。
                    // 索引只读（skip maint）会让这些对象「看不见」。
                    case RtFn::CpyCall:
                    case RtFn::RcTempUnknown:
                    // dict 的 keys/values/items 在运行时按 key_own/val_own 的
                    // 混合种类（2）追加元素；ty=float/int 的标量会以 heap=2
                    // 走 unknown 探针。索引关闭时探针走「16 字节对齐 + 读
                    // marked」的 exact-RC 回退，任意 double 位模式都可能
                    // 恰好对齐并被当指针解引用（231_float_dict 实测 SIGSEGV）。
                    // 这些入口只放行到「索引照建」的模式。
                    case RtFn::DictItems:
                    case RtFn::DictValues:
                    case RtFn::DictKeys:
                        return false;
                    default:
                        break;
                }
            }
        // 裸 unknown 的槽 / 返回值 / 参数：dec 时可能反查。
        if (!unknown_only_in_containers(f.ret, 0)) return false;
        for (const auto& p : f.params)
            if (!unknown_only_in_containers(p.ty, 0)) return false;
        for (const auto& t : f.slot_ty)
            if (!unknown_only_in_containers(t, 0)) return false;
    }
    return true;
}

bool ir_module_uses_c_sym_default(const IRModule& m) {
    // from c import X 走 dlsym(RTLD_DEFAULT)：符号名是运行期字符串，可能
    // 指向任何进程全局符号（包括运行时 pa_*）。链接期 --gc-sections 的静态
    // 可达性看不见这种引用，会把「只被 dlsym 找」的函数剥掉。只要任一模块
    // 用了这种绑定，整程序保守关 gc（link_program 读 Program 聚合标志）。
    for (const auto& e : m.externs)
        if (e.lazy == 1) return true;
    return false;
}

bool ir_module_needs_unknown_index(const IRModule& m) {
    // asyncio / 生成器运行时内部无条件地用 unknown 保守 retain 等待结果
    // 和帧值（rt_async.c / rt_task.c / rt_agen.c），这些调用在 IR 里
    // 看不出来，只能按模块整体保守打开。
    if (!m.generators.empty()) return true;
    for (const auto& name : m.imports)
        if (name == "asyncio") return true;
    for (const auto& g : m.globals)
        // **全局变量：用 maybe_unknown 标志判断，而不是看类型。**
        //
        // 一个全局变量的静态类型是 unknown，并不代表它的**当前值**可能是
        // 非堆整数：lower_impl_slots 已经维护了 maybe_unknown —— 只有真正
        // 以 unknown 值写入过才置位，且旧值释放本来就走 rc_dec_unknown。
        //
        // 而 rc_dec_unknown 在索引关闭（exact-RC）时有完整回退路径
        // （untracked leaf 看 marked 位、真容器遍历堆链），语义正确。
        // 所以这类全局变量不再阻塞 exact-RC。
        // 裸 unknown 全局变量**必须**保留索引：它的值可能是整数也可能是堆指针，
        // 而 exact-RC 模式下 unknown_is_heap 的回退（marked 位 + 遍历堆链）
        // 在对象已被 GC 释放后会读悬空内存（实测 heap-use-after-free）。
        if (!unknown_only_in_containers(g.ty, 0)) return true;

    // **0.650：动态元素容器的探测是 O(n) 的。**
    // `list[unknown]` / `set[unknown]` / `dict[unknown, *]` 这类容器的元素
    // 走动态探针（pa_rc_inc_unknown / pa_rc_dec_unknown）：索引关闭时
    // unknown_is_heap 只能**线性遍历堆链**确认「这个字是不是堆对象」。
    // 200K 自引用 list 的基准里这一步占 93.7%（perf 实测 mov (%rax),%rax），
    // 整体 8.6 秒；索引开着时是 O(1) 位图查询。
    //
    // 判据取「容器元素域是 unknown」——这是唯一会走动态探针的形态；
    // 元素域具体（list[int] 等）的容器走 elem_kind 位图，不需要索引。
    for (const auto& fp : m.funcs) {
        for (const auto& vt : fp->vreg_ty) {
            if (!vt) continue;
            switch (vt->kind) {
                case TyKind::List:
                case TyKind::Set:
                case TyKind::Deque:
                    if (!vt->sub.empty() && vt->sub[0] &&
                        vt->sub[0]->kind == TyKind::Unknown)
                        return true;
                    break;
                case TyKind::Dict:
                    for (const auto& sub : vt->sub)
                        if (sub && sub->kind == TyKind::Unknown) return true;
                    break;
                default: break;
            }
        }
    }
    // 运行期类型检查也靠这张注册表确认「这个机器字确实是某类堆对象」：
    // super()、isinstance、异常匹配、unknown 值上的容器/字符串模式。
    // 这些调用即使操作数静态类型确定也会走索引，不能关。
    auto registry_rtfn = [](RtFn fn) {
        switch (fn) {
            case RtFn::IsInstance:
            case RtFn::IsInstanceClass:
            case RtFn::ClassNew:
            case RtFn::ClassName:
            case RtFn::ClassRepr:
            case RtFn::IsNamedClass:
            case RtFn::IsException:
            case RtFn::IsSeq:
            case RtFn::IsDict:
            case RtFn::StrEqUnknown:
            case RtFn::ComplexEqUnknown:
            case RtFn::IsStr:
            case RtFn::IsComplex:
            // unknown 的真值判断与 repr 打印都要靠注册表确认「这个机器字
            // 确实是堆对象」：索引一关，字面量 str 会被当成整数（真值恒真、
            // 打印出地址）—— filter(None, 异构列表) 的静默错就来自这里。
            case RtFn::TruthAny:
            case RtFn::PrintAny:
            case RtFn::PrintAnyRepr:
            // CPython 桥结果是 unknown 机器字（可能是堆对象）：
            // RcTempUnknown / print / marshalling 探针都靠注册表，
            // 用了桥的模块必须保留索引。
            case RtFn::CpyCall:
            // dict 的 keys/values/items 在运行时按 key_own/val_own 混合种类
            // 以 heap=2 追加元素；值为 int/float 时这些字会被 unknown 探针
            // 检查。索引关闭后 exact-RC 回退会把对齐的 double 位模式当指针
            // 解引用（231_float_dict 实测 SIGSEGV）。必须保留索引。
            case RtFn::DictItems:
            case RtFn::DictValues:
            case RtFn::DictKeys:
            // 0.324 unknown 域 float 盒：创建（AnyFromF64）后要靠索引被探针
            // 认出；解盒/动态算术/比较/真值也都要查索引。
            case RtFn::AnyFromF64:
            case RtFn::AnyToF64:
            case RtFn::AnyToI64:
            case RtFn::AnyArith:
            case RtFn::AnyCmp:
            case RtFn::AnyNeg:
            case RtFn::AnyBigBinary:
            case RtFn::AnyInvert:
            case RtFn::AnyIsFloat:
            case RtFn::AnyIterList:
            case RtFn::ReprAny:
            case RtFn::RcTempUnknown:
            // P3 tag 版入口：tag==UNK 回退探针，同样依赖索引。
            case RtFn::AnyArithT:
            case RtFn::AnyCmpT:
            case RtFn::AnyNegT:
            case RtFn::AnyIsFloatT:
            case RtFn::AnyToF64T:
            case RtFn::AnyToI64T:
            case RtFn::AnyLoadTag:
            case RtFn::AnyTypeIs:   // P2：UNK tag 回退探针，依赖索引
            case RtFn::AnyDictItems:
            // 动态 JSON：值在 unknown 域里靠「探针 + 头 kind」判型
            // （null/bool 盒、CPYFLOAT 盒、str/list/dict 全是 indexed 堆
            // 对象），stringify 的动态描述符 'u' 分支同样依赖索引。
            case RtFn::JsonParse:
            case RtFn::JsonOp:
                return true;
            default:
                return false;
        }
    };

    for (const auto& fp : m.funcs) {
        const IRFunction& f = *fp;
        // **方案 B：按位置区分 unknown 的危害。**
        //
        // 裸 unknown 出现在槽 / 返回值 / 参数上时，这个机器字可能是堆指针也
        // 可能是整数，release 必须靠全局索引反查 —— 保留索引。
        //
        // 但 list[unknown] 这种「unknown 只作为容器元素」的情况不需要：
        // 方案 A 的 heap_bits 已在写入点按静态类型记下每个元素是不是堆指针，
        // 销毁时按位图 dec，不查索引。放宽这一条让 bench_rc_gen 这类
        // 「混合类型列表」的模块也能走 exact-RC（实测 83ms → 56ms）。
        if (!unknown_only_in_containers(f.ret, 0)) return true;
        for (const auto& p : f.params)
            if (!unknown_only_in_containers(p.ty, 0)) return true;
        for (const auto& t : f.slot_ty)
            if (!unknown_only_in_containers(t, 0)) return true;
        // **vreg 上的 unknown：区分「只是过手给 rc_*_unknown」和「真的被当值用」。**
        //
        // 形如 `%62 = load.global g4` 然后 `pa_rc_dec_unknown(%62)` 的 vreg，
        // 它的 unknown 唯一去处就是 rc_dec_unknown —— 那个函数在索引关闭时
        // 有完整回退（untracked leaf 看 marked、真容器遍历堆链），不需要索引。
        //
        // 其余用途（参与运算、比较、传给别的运行时函数）才真的需要索引。
        std::vector<char> unknown_only_for_rc(f.vreg_ty.size(), 0);
        for (const auto& b : f.blocks)
            for (const auto& in : b.insts) {
                if (in.op != IrOp::CallRt) continue;
                RtFn fn = static_cast<RtFn>(in.imm);
                // 这些函数把参数**当容器对象**用（拿的是列表指针），不按
                // 「可能是整数」对待，所以操作数上的 unknown 不需要索引。
                bool container_use = fn == RtFn::ListPrep || fn == RtFn::ListAppend ||
                                    fn == RtFn::ListExtend || fn == RtFn::ListSetLen ||
                                    fn == RtFn::ListCopyRange || fn == RtFn::ListFill ||
                                    fn == RtFn::RcIncUnknown || fn == RtFn::RcDecUnknown;
                if (!container_use) continue;
                // 只有**接收容器**那几个实参才算「当容器指针用」（0.635）。
                // ListAppend(list, elem, heap) 的 elem 是被追加的值：容器是
                // list[unknown] 时 heap=2，运行时要查索引判断 elem 是不是堆指针，
                // 把 elem 也标成 container_use 会掩盖这个依赖。
                size_t arg_limit = in.args.size();
                switch (fn) {
                    case RtFn::ListAppend:
                    case RtFn::ListFill:
                    case RtFn::ListSetLen: arg_limit = 1; break;
                    case RtFn::ListCopyRange:
                    case RtFn::ListExtend: arg_limit = 2; break;
                    default: break;
                }
                for (size_t ai = 0; ai < arg_limit && ai < in.args.size(); ++ai) {
                    VReg a = in.args[ai];
                    if (a < unknown_only_for_rc.size()) unknown_only_for_rc[a] = 1;
                }
            }
        for (size_t vi = 0; vi < f.vreg_ty.size(); ++vi)
            if (!unknown_only_in_containers(f.vreg_ty[vi], 0) && !unknown_only_for_rc[vi]) return true;
        for (const auto& b : f.blocks)
            for (const auto& in : b.insts) {
                if (in.op == IrOp::SuperVCall) return true;
                if (in.op == IrOp::CallRt) {
                    RtFn fn = static_cast<RtFn>(in.imm);
                    // RcIncUnknown / RcDecUnknown：只在**操作数是裸 unknown**
                    // 时才需要索引。若该 vreg 的静态类型是具体容器（元素由
                    // 位图覆盖），这些调用是容器内部的元素计数，不反查。
                    // 未显式类型的 `{}`：pa_dict_new 的 key_kind 可能是 3（未知）
                    // 或 9（raw-or-big）。运行时要按内容哈希/比较 str 键，必须用
                    // 精确堆索引探针（索引关闭只剩堆链回退），这里强制保留。
                    if (fn == RtFn::DictNew && !in.args.empty()) {
                        int64_t kk = -1;
                        for (const auto& cb : f.blocks)
                            for (const auto& ci : cb.insts)
                                if (ci.op == IrOp::ConstInt && ci.dst == in.args[0]) kk = ci.imm;
                        if (kk == 3 || kk == 9) return true;
                    }
                    if (fn == RtFn::RcIncUnknown || fn == RtFn::RcDecUnknown) {
                        // 同上：裸 unknown 操作数保留索引。
                        TypePtr at = !in.args.empty() && in.args[0] < f.vreg_ty.size()
                                          ? f.vreg_ty[in.args[0]]
                                          : nullptr;
                        if (!unknown_only_in_containers(at, 0)) return true;
                        continue;
                    }
                    if (registry_rtfn(fn)) return true;
                }
            }
    }
    return false;
}

void dump_ir(const IRModule& m, std::ostream& os) {
    os << pa_format("; globals: {}\n", m.globals.size());
    for (size_t i = 0; i < m.globals.size(); ++i)
        os << pa_format("global g{} {} : {}\n", i, m.globals[i].name,
                          type_name(m.globals[i].ty));
    for (size_t i = 0; i < m.strings.size(); ++i)
        os << pa_format("string #{} = {} (pub {})\n", i,
                          Constant::quote(m.strings[i].text), m.strings[i].pub);
    for (size_t i = 0; i < m.classes.size(); ++i) {
        const auto& c = m.classes[i];
        os << pa_format("class c{} {} ({} fields, vtable:", i, c.name, c.n_fields);
        for (int f : c.vtable) os << pa_format(" f{}", f);
        os << ")\n";
    }
    os << "\n";

    for (size_t fi = 0; fi < m.funcs.size(); ++fi) {
        const auto& f = *m.funcs[fi];
        os << pa_format("func f{} {}(", fi, f.name);
        for (size_t i = 0; i < f.params.size(); ++i) {
            if (i) os << ", ";
            os << pa_format("s{}:{}", f.params[i].slot, type_name(f.params[i].ty));
        }
        os << pa_format(") -> {} {{\n", type_name(f.ret));
        os << "  slots:";
        for (size_t i = 0; i < f.slot_ty.size(); ++i)
            os << pa_format(" s{}={}", i, type_name(f.slot_ty[i]));
        os << "\n";

        for (size_t bi = 0; bi < f.blocks.size(); ++bi) {
            const auto& b = f.blocks[bi];
            os << pa_format("bb{} ({}):\n", bi, b.name);
            for (const auto& in : b.insts) {
                // R29（后端自举）：自举 asm 发射器需要源行号来重建 .loc/
                // 调试表。行号是 IR 的调试属性，不影响 codegen；追加在类型
                // 注解之后（" ; <ty> @<line>"），无行号时输出与旧格式相同。
                os << "  " << in.text();
                std::string note;
                if (in.dst != kNoReg && in.ty) note = type_name(in.ty);
                if (in.line > 0) {
                    if (!note.empty()) note += pa_format(" @{}", in.line);
                    else note = pa_format("@{}", in.line);
                }
                if (!note.empty()) os << "  ; " << note;
                os << "\n";
            }
        }
        os << "}\n\n";
    }
}

}  // namespace pyadamas
