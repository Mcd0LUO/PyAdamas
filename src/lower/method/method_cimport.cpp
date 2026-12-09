// lower/method_cimport.cpp —— cimport 调用点降级 + 结构体 ABI 分类
//
// 0.751：从 method.cpp 拆出（method.cpp 1166 行 → 约 946 行）。
// struct_abi 的 SysV chunk 分类与 lower_cimport_call 强耦合，两者一起搬。
#include "lower/impl.h"
#include <cstdio>

#include "cimport/native_sigs.h"
#include "common/pa_format.h"
#include "cimport/cimport.h"
#include "typecheck/tc_query.h"

namespace pyadamas {
namespace {

IRStructABI struct_abi(const StructInfo* st) {
    IRStructABI abi;
    if (!st) return abi;
    abi.size = st->size;
    size_t n = static_cast<size_t>((st->size + 7) / 8);
    abi.chunk_fp.assign(n, 0);
    for (auto& f : st->fields) {
        bool fp = f.ty && f.ty->kind == TyKind::Float;
        if (!fp) continue;
        size_t b = static_cast<size_t>(f.offset / 8);
        size_t e = static_cast<size_t>((f.offset + f.size - 1) / 8);
        for (size_t c = b; c <= e && c < n; ++c) abi.chunk_fp[c] = 1;
    }
    // float32 只有 4 字节，可能与整数字段共用同一个 chunk；double 天然 8 字节
    // 对齐不会共享。共用时 SysV 会把这个 chunk 拆到两个寄存器类，这里标记出来。
    for (auto& f : st->fields) {
        if (!f.ty || f.ty->kind != TyKind::Float || f.size != 4) continue;
        size_t chunk = static_cast<size_t>(f.offset / 8);
        if (chunk >= n) continue;
        for (auto& g : st->fields) {
            if (g.name == f.name) continue;
            if (g.offset / 8 != static_cast<int64_t>(chunk)) continue;
            if (g.ty && g.ty->kind == TyKind::Float) continue;
            abi.mixed = 1;
        }
    }
    return abi;
}

}  // namespace

VReg Lowerer::lower_cimport_call(Attribute& at, Call& c) {
    auto* n = static_cast<Name*>(at.value.get());
    const CImportDecl* decl = tc_.cmodule(n->id);
    const CExtern* ex = nullptr;
    for (auto& e : decl->externs)
        if (e.py_name == at.attr) ex = &e;
    if (!ex) {
        // 0.562：.cpya 的 C struct 构造（c.pair() / c.pair(1.0, 2.0)）：
        // 值语义 + C 布局，直接复用值类型 struct 的构造路径。
        for (auto& cs : decl->structs) {
            if (cs.name != at.attr) continue;
            if (StructInfo* st = tc_.struct_info(cs.name))
                return lower_struct_construct(c, st);
            break;
        }
        err(c.line, c.col,
            pa_format("cimport '{}' has no function '{}'", n->id, at.attr));
        return const_none();
    }
    if (c.args.size() > ex->params.size() && !ex->varargs) {
        err(c.line, c.col,
            pa_format("'{}' takes {} arguments but {} were given", at.attr,
                        ex->params.size(), c.args.size()));
        return const_none();
    }

    // 按 .cpya 的参数顺序收集实参；位置参数在前，关键字参数按名字补齐。
    size_t nparams = ex->params.size();
    size_t nsrcs = c.args.size() > nparams ? c.args.size() : nparams;
    std::vector<Expr*> srcs(nsrcs, nullptr);
    for (size_t i = 0; i < c.args.size(); ++i) srcs[i] = c.args[i].get();
    for (auto& kw : c.keywords) {
        bool found = false;
        for (size_t i = 0; i < ex->params.size(); ++i) {
            if (ex->params[i].name != kw.arg) continue;
            if (srcs[i]) {
                err(c.line, c.col,
                    pa_format("'{}' got multiple values for argument '{}'", at.attr, kw.arg));
                return const_none();
            }
            srcs[i] = kw.value.get();
            found = true;
            break;
        }
        if (!found) {
            err(c.line, c.col,
                pa_format("'{}' got an unexpected keyword argument '{}'", at.attr, kw.arg));
            return const_none();
        }
    }
    for (size_t i = 0; i < srcs.size(); ++i) {
        if (!srcs[i]) {
            err(c.line, c.col,
                pa_format("'{}' missing required argument '{}'", at.attr,
                            ex->params[i].name));
            return const_none();
        }
    }

    std::vector<VReg> args;
    std::vector<uint8_t> cargs;
    args.reserve(srcs.size());
    cargs.reserve(srcs.size());
    for (size_t i = 0; i < srcs.size(); ++i) {
        TypePtr aty = tc_.type_of(srcs[i]);
        VReg v = expr(*srcs[i]);
        if (i >= ex->params.size()) {
            // varargs 额外实参：按 PyAdamas 实参类型选择 C 编组。
            CKind k = CKind::Int;
            if (aty && aty->kind == TyKind::Float) {
                k = CKind::Float;
            } else if (aty && aty->kind == TyKind::Str) {
                k = CKind::Str;
            } else if (aty && aty->kind == TyKind::Optional && !aty->sub.empty() &&
                       aty->sub[0]->kind == TyKind::Str) {
                k = CKind::OptStr;
            } else if (aty && aty->kind == TyKind::Optional) {
                k = CKind::Ptr;
            } else if (aty && (aty->kind == TyKind::Int || aty->kind == TyKind::Bool)) {
                k = CKind::Int;
            } else {
                err(srcs[i]->line, srcs[i]->col,
                    pa_format("varargs argument type '{}' is not supported", type_name(aty)), "E3001");
            }
            if (k == CKind::OptStr) v = coerce(v, aty, t_str());
            cargs.push_back(static_cast<uint8_t>(k));
            args.push_back(v);
            continue;
        }
        CKind k = ex->params[i].kind;
        // ptr/ptr[T] 接 list/bytes 时不转换，直接把对象指针交给 codegen；
        // codegen 按 Buf* 取 data 字段。
        if (k == CKind::Ptr && aty && !ex->params[i].opaque) {
            if (aty->kind == TyKind::List && !aty->sub.empty() && aty->sub[0]) {
                TyKind e = aty->sub[0]->kind;
                if (e == TyKind::Float) k = CKind::BufF64;
                else if (e == TyKind::Int) k = CKind::BufI64;
            } else if (aty->kind == TyKind::Bytes) {
                k = CKind::BufBytes;
            } else if (aty->kind == TyKind::Buffer) {
                k = CKind::BufBuffer;
            }
        }
        if (k == CKind::BufF64 || k == CKind::BufI64 || k == CKind::BufBytes ||
            k == CKind::BufBuffer) {
            cargs.push_back(static_cast<uint8_t>(k));
            args.push_back(v);
            continue;
        }
        // 按值结构体已经是等布局的 payload 指针，不需要转换。
        if (k == CKind::Struct) {
            if (StructInfo* st = tc_.struct_info(ex->params[i].ptr_struct)) {
                if (struct_abi(st).mixed) {
                    err(srcs[i]->line, srcs[i]->col,
                        pa_format("struct '{}' 的同一个 8 字节块里混有 float32 与整数字段，"
                                    "SysV 按值传递要拆成两个寄存器类，暂不支持；"
                                    "改用它指针形态 ptr[{}]",
                                    st->name, st->name));
                    return const_none();
                }
            }
            cargs.push_back(static_cast<uint8_t>(k));
            args.push_back(v);
            continue;
        }
        // 回调实参是 PyAdamas 函数值；codegen 负责登记闭包并换成跳板地址。
        if (k == CKind::Callback) {
            cargs.push_back(static_cast<uint8_t>(k));
            args.push_back(v);
            continue;
        }
        switch (k) {
            case CKind::Float:
            case CKind::Float32: v = coerce(v, aty, t_float()); break;
            case CKind::Str: v = coerce(v, aty, t_str()); break;
            case CKind::Bool: v = coerce(v, aty, t_bool()); break;
            case CKind::OptStr:
                if (aty && aty->kind != TyKind::None) v = coerce(v, aty, t_str());
                break;
            case CKind::Ptr:
                if (aty && aty->kind != TyKind::None) v = coerce(v, aty, t_int());
                break;
            case CKind::None: break;
            default: v = coerce(v, aty, t_int()); break;
        }
        cargs.push_back(static_cast<uint8_t>(k));
        args.push_back(v);
    }

    int idx = -1;
    for (size_t i = 0; i < mod_.externs.size(); ++i) {
        if (mod_.externs[i].symbol == ex->symbol) {
            idx = static_cast<int>(i);
            break;
        }
    }
    if (idx < 0) {
        IRExtern ent;
        ent.symbol = ex->symbol;
        ent.ret = ex->ret;
        ent.varargs = ex->varargs;
        ent.param_abi.reserve(ex->params.size());
        ent.param_cb.reserve(ex->params.size());
        for (auto& p : ex->params) {
            ent.params.push_back(p.kind);
            ent.param_abi.push_back(
                p.kind == CKind::Struct ? struct_abi(tc_.struct_info(p.ptr_struct))
                                        : IRStructABI{});
            if (p.kind == CKind::Callback) {
                IRCallbackSig sig;
                sig.params = p.cb_params;
                sig.ret = p.cb_ret;
                mod_.cb_sigs.push_back(std::move(sig));
                ent.param_cb.push_back(static_cast<int>(mod_.cb_sigs.size()) - 1);
            } else {
                ent.param_cb.push_back(-1);
            }
        }
        if (ex->ret == CKind::Struct)
            ent.ret_abi = struct_abi(tc_.struct_info(ex->ret_struct));
        mod_.externs.push_back(std::move(ent));
        idx = static_cast<int>(mod_.externs.size()) - 1;
    }

    Inst in;
    in.op = IrOp::CallExtern;
    in.idx = Operand::ext(idx);
    in.args = std::move(args);
    in.cargs = std::move(cargs);
    TypePtr rty = ckind_type(ex->ret);
    if (ex->ret == CKind::Struct) {
        if (StructInfo* st = tc_.struct_info(ex->ret_struct)) {
            if (struct_abi(st).mixed) {
                err(c.line, c.col,
                    pa_format("struct '{}' 的同一个 8 字节块里混有 float32 与整数字段，"
                                "按值返回的 ABI 尚未支持；请改用 ptr[{}] 返回",
                                st->name, st->name));
                return const_none();
            }
            rty = mk_struct(st);
        }
    }
    // **先把类型取出来再 move in。** 同一实参列表里 in.ty 与 std::move(in)
    // 的求值顺序未指定；GCC 会先构造 by-value 的 Inst 参数（移走 in.ty），
    // 再读 in.ty 就得到空指针，vreg 被记成 unknown。cimport 返回 float 的
    // 调用点因此长期是「机器值在 xmm、静态类型 unknown」，0.324 的
    // unknown -> float 解盒第一次把它暴露成数值错误。
    TypePtr out_ty = rty;
    in.ty = out_ty;
    return def_heap(out_ty, std::move(in));
}


// 方法值：把 `obj.m` / `C.m` 合成成一个普通函数值的闭包。闭包的签名由
// typecheck 的 mk_method_value 决定，这里只负责在调用时把捕获的接收者
// 补回去：
//   - 实例上的普通方法：VCall，运行期按对象 vtable 分派；
//   - 实例上的静态/类方法：VCallStatic（类方法补 cls id）；
//   - 类上的静态/类方法：CallDirect 到该类 vtable 的最终实现；
//   - 装饰后的普通方法：捕获实例，调用类属性里的包装函数并补 self。
// B1-min：接收者类型是否足够确定（列表/字典/集合/字符串/具体类实例）。
}  // namespace pyadamas
