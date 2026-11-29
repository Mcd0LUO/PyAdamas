// lower/print.cpp —— print 与值输出降级
#include "lower/impl.h"
#include "common/pa_format.h"
#include <functional>

namespace pyadamas {

void Lowerer::print_value(VReg v, TypePtr ty, int line, int col) {
    if (print_file_slot_ >= 0) {
        print_value_to_file(v, ty, line, col);
        return;
    }
    if (!ty) ty = t_unknown();
    // 静态类型推不出来、但 **vreg 自己的类型已知**时按 vreg 走（A1 静默错值）：
    // 类实例下标 `b[1]` 的类型来自 `__getitem__` 的返回标注，`tc_.type_of` 在
    // 这里给的是 unknown，于是 float 结果被 pa_print_any 当机器字打成整数位模式。
    // 只对 **float** 兜底：unknown 域里整型与堆指针同形，把 Int 当兜底会把
    // 字符串指针打成整数（122_gen_throw 实测）。
    if (ty->kind == TyKind::Unknown) {
        TypePtr vt = vreg_ty(v);
        if (vt && vt->kind == TyKind::Float) ty = vt;
    }
    switch (ty->kind) {
        case TyKind::None: call_void(RtFn::PrintNone, {}); break;
        case TyKind::Bool: call_void(RtFn::PrintBool, {v}); break;
        case TyKind::Float: call_void(RtFn::PrintF64, {v}); break;
        case TyKind::Str: call_void(RtFn::PrintStr, {v}); break;
        case TyKind::Bytes: call_void(RtFn::PrintBytes, {v}); break;
        case TyKind::Int:
        case TyKind::I8:
        case TyKind::I16:
        case TyKind::I32:
        case TyKind::U8:
        case TyKind::U16:
        case TyKind::U32: call_void(RtFn::PrintI64, {v}); break;
        // u64 必须按无符号打印：≥ 2^63 的值走 pa_print_i64 会打出负数。
        case TyKind::U64: call_void(RtFn::PrintU64, {v}); break;
        case TyKind::List: print_seq(v, ty, false, false, line, col); break;
        case TyKind::Range: {
            // range 打印成 "range(0, 10)"，和 CPython 一样
            VReg s = call_runtime(RtFn::RangeRepr, t_str(), {v});
            push_temp(s);
            call_void(RtFn::PrintStr, {s});
            break;
        }
        case TyKind::Tuple: print_seq(v, ty, true, false, line, col); break;
        case TyKind::Template: {  // 0.567：t-string
            VReg s = call_runtime(RtFn::TemplateRepr, t_str(), {v});
            push_temp(s);
            call_void(RtFn::PrintStr, {s});
            break;
        }
        case TyKind::TypeObj:
            call_void(RtFn::PrintStr, {const_str("<class '")});
            call_void(RtFn::PrintStr, {v});
            call_void(RtFn::PrintStr, {const_str("'>")});
            break;
        case TyKind::ClassObj: {
            VReg s = call_runtime(RtFn::ClassRepr, t_str(), {v});
            push_temp(s);
            call_void(RtFn::PrintStr, {s});
            break;
        }
        case TyKind::Dict: print_dict(v, ty, false, line, col); break;
        case TyKind::Set: print_set(v, ty, false, line, col); break;
        case TyKind::Random:
            call_void(RtFn::PrintStr, {const_str("<random.Random object>")});
            break;
        case TyKind::CompletedProcess:
            call_void(RtFn::PrintStr, {const_str("<subprocess.CompletedProcess object>")});
            break;
        case TyKind::StatResult:
            call_void(RtFn::PrintStr, {const_str("<os.stat_result object>")});
            break;
        case TyKind::StructTime:
            call_void(RtFn::PrintStr, {const_str("<time.struct_time object>")});
            break;
        case TyKind::UnameInfo:
            call_void(RtFn::PrintStr, {const_str("<posix.uname_result object>")});
            break;
        case TyKind::Popen:
            call_void(RtFn::PrintStr, {const_str("<subprocess.Popen object>")});
            break;
        case TyKind::DateTime: {
            VReg s = call_runtime(RtFn::DateTimeIsoformat, t_str(), {v});
            push_temp(s);
            call_void(RtFn::PrintStr, {s});
            break;
        }
        case TyKind::TimeDelta: {
            VReg s = call_runtime(RtFn::TimeDeltaStr, t_str(), {v});
            push_temp(s);
            call_void(RtFn::PrintStr, {s});
            break;
        }
        case TyKind::Path: {
            VReg s = call_runtime(RtFn::PathStr, t_str(), {v});
            push_temp(s);
            call_void(RtFn::PrintStr, {s});
            break;
        }
        case TyKind::Deque:
            call_void(RtFn::PrintStr, {const_str("<deque object>")});
            break;
        case TyKind::DYLIB:
            call_void(RtFn::PrintStr, {const_str("<dylib handle>")});
            break;
        case TyKind::Exception: {
            VReg s = call_runtime(RtFn::ExcValueStr, t_str(), {v});
            push_temp(s);
            call_void(RtFn::PrintStr, {s});
            break;
        }
        case TyKind::Complex: {
            VReg s = call_runtime(RtFn::ComplexStr, t_str(), {v});
            push_temp(s);
            call_void(RtFn::PrintStr, {s});
            break;
        }
        case TyKind::Big: {
            // P3 big：十进制输出（pa_big_str，任意长）。
            VReg s = call_runtime(RtFn::BigStr, t_str(), {v});
            push_temp(s);
            call_void(RtFn::PrintStr, {s});
            break;
        }
        case TyKind::Optional: {
            TypePtr inner = ty->sub.empty() ? t_unknown() : ty->sub[0];
            int some = new_block("print.opt.some");
            int none = new_block("print.opt.none");
            int end = new_block("print.opt.end");
            Inst br;
            br.op = IrOp::Branch;
            br.a = v;
            br.target = some;
            br.target2 = none;
            emit(std::move(br));
            switch_to(none);
            call_void(RtFn::PrintNone, {});
            {
                Inst j;
                j.op = IrOp::Jump;
                j.target = end;
                emit(std::move(j));
            }
            switch_to(some);
            print_value(v, inner, line, col);
            {
                Inst j;
                j.op = IrOp::Jump;
                j.target = end;
                emit(std::move(j));
            }
            switch_to(end);
            break;
        }
        case TyKind::Class: {
            // 有 __str__（或只有 __repr__）就调它；否则按 CPython 的形状
            // 打一个 `<Point object>`。
            VReg s = dunder_str(v, ty, false);
            if (s != kNoReg) {
                call_void(RtFn::PrintStr, {s});
                break;
            }
            std::string name = ty->cls ? ty->cls->name : "object";
            call_void(RtFn::PrintStr, {const_str("<" + name + " object>")});
            break;
        }
        default:
            // 推断不出来时交给运行时：先查 GC 的地址索引，是堆对象就按
            // 真实类型分派（目前认 str），否则按整数输出。
            (void)line;
            (void)col;
            call_void(RtFn::PrintAny, {v});
            break;
    }
}

// print(..., file=f)：值先按 Print 的类型规则转成字符串，再写到文件。
void Lowerer::print_value_to_file(VReg v, TypePtr ty, int line, int col) {
    if (!ty) ty = t_unknown();
    if (ty->kind == TyKind::Unknown) {  // 与 print_value 同一兜底（只认 float）
        TypePtr vt = vreg_ty(v);
        if (vt && vt->kind == TyKind::Float) ty = vt;
    }
    VReg f = load_slot(print_file_slot_, t_file());
    switch (ty->kind) {
        case TyKind::List: print_seq(v, ty, false, true, line, col); return;
        case TyKind::Range: {
            VReg s = call_runtime(RtFn::RangeRepr, t_str(), {v});
            push_temp(s);
            call_void(RtFn::FileWrite, {f, s});
            return;
        }
        case TyKind::Tuple: print_seq(v, ty, true, true, line, col); return;
        case TyKind::TypeObj: {
            call_void(RtFn::FileWrite, {f, const_str("<class '")});
            call_void(RtFn::FileWrite, {f, v});
            call_void(RtFn::FileWrite, {f, const_str("'>")});
            return;
        }
        case TyKind::ClassObj: {
            VReg s = call_runtime(RtFn::ClassRepr, t_str(), {v});
            push_temp(s);
            call_void(RtFn::FileWrite, {f, s});
            return;
        }
        case TyKind::Dict: print_dict(v, ty, true, line, col); return;
        case TyKind::Set: print_set(v, ty, true, line, col); return;
        case TyKind::Random:
            call_void(RtFn::FileWrite, {f, const_str("<random.Random object>")});
            return;
        case TyKind::CompletedProcess:
            call_void(RtFn::FileWrite, {f, const_str("<subprocess.CompletedProcess object>")});
            return;
        case TyKind::StatResult:
            call_void(RtFn::FileWrite, {f, const_str("<os.stat_result object>")});
            return;
        case TyKind::StructTime:
            call_void(RtFn::FileWrite, {f, const_str("<time.struct_time object>")});
            return;
        case TyKind::UnameInfo:
            call_void(RtFn::FileWrite, {f, const_str("<posix.uname_result object>")});
            return;
        case TyKind::Popen:
            call_void(RtFn::FileWrite, {f, const_str("<subprocess.Popen object>")});
            return;
        case TyKind::DateTime: {
            VReg s = call_runtime(RtFn::DateTimeIsoformat, t_str(), {v});
            push_temp(s);
            call_void(RtFn::FileWrite, {f, s});
            return;
        }
        case TyKind::TimeDelta: {
            VReg s = call_runtime(RtFn::TimeDeltaStr, t_str(), {v});
            push_temp(s);
            call_void(RtFn::FileWrite, {f, s});
            return;
        }
        case TyKind::Path: {
            VReg s = call_runtime(RtFn::PathStr, t_str(), {v});
            push_temp(s);
            call_void(RtFn::FileWrite, {f, s});
            return;
        }
        case TyKind::Deque:
            call_void(RtFn::FileWrite, {f, const_str("<deque object>")});
            return;
        case TyKind::Class: {
            VReg s = dunder_str(v, ty, false);
            if (s != kNoReg) {
                call_void(RtFn::FileWrite, {f, s});
                return;
            }
            std::string name = ty->cls ? ty->cls->name : "object";
            call_void(RtFn::FileWrite, {f, const_str("<" + name + " object>")});
            return;
        }
        case TyKind::Optional: {
            TypePtr inner = ty->sub.empty() ? t_unknown() : ty->sub[0];
            int some = new_block("print.opt.some");
            int none = new_block("print.opt.none");
            int end = new_block("print.opt.end");
            Inst br;
            br.op = IrOp::Branch;
            br.a = v;
            br.target = some;
            br.target2 = none;
            emit(std::move(br));
            switch_to(none);
            call_void(RtFn::FileWrite, {load_slot(print_file_slot_, t_file()),
                                        const_str("None")});
            {
                Inst j;
                j.op = IrOp::Jump;
                j.target = end;
                emit(std::move(j));
            }
            switch_to(some);
            print_value_to_file(v, inner, line, col);
            {
                Inst j;
                j.op = IrOp::Jump;
                j.target = end;
                emit(std::move(j));
            }
            switch_to(end);
            return;
        }
        case TyKind::U64: {
            // 无符号：必须走 u64 转字符串，按有符号转会在大数上静默变负。
            VReg s = call_runtime(RtFn::StrFromU64, t_str(), {v});
            push_temp(s);
            call_void(RtFn::FileWrite, {load_slot(print_file_slot_, t_file()), s});
            return;
        }
        case TyKind::Complex: {
            VReg s = call_runtime(RtFn::ComplexStr, t_str(), {v});
            push_temp(s);
            call_void(RtFn::FileWrite, {load_slot(print_file_slot_, t_file()), s});
            return;
        }
        case TyKind::Big: {
            VReg s = call_runtime(RtFn::BigStr, t_str(), {v});
            push_temp(s);
            call_void(RtFn::FileWrite, {load_slot(print_file_slot_, t_file()), s});
            return;
        }
        case TyKind::Exception: {
            VReg s = call_runtime(RtFn::ExcValueStr, t_str(), {v});
            push_temp(s);
            call_void(RtFn::FileWrite, {load_slot(print_file_slot_, t_file()), s});
            return;
        }
        case TyKind::Template: {
            VReg s = call_runtime(RtFn::TemplateRepr, t_str(), {v});
            push_temp(s);
            call_void(RtFn::FileWrite, {load_slot(print_file_slot_, t_file()), s});
            return;
        }
        case TyKind::DYLIB:
            call_void(RtFn::FileWrite, {load_slot(print_file_slot_, t_file()),
                                         const_str("<dylib handle>")});
            return;
        default: {
            VReg s = convert_to(v, ty, t_str());
            call_void(RtFn::FileWrite, {load_slot(print_file_slot_, t_file()), s});
            return;
        }
    }
}

}  // namespace pyadamas
