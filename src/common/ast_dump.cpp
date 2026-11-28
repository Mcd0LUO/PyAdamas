// common/ast_dump.cpp —— AST dump 实现（从 ast.h 内联搬出）
//
// 为什么不在头里：dump 需要完整的 std::ostream，而 <ostream> 单头预处理 ~6.7 万行；
// ast.h 被 143 个 TU 传递包含，内联 dump 让所有 TU 都为它付解析费。搬到这里后
// ast.h 只用 <iosfwd> 前置声明，dump 实现只在本 TU 编译。
#include "common/ast.h"

#include <ostream>

namespace pyadamas {
namespace {

void pad(std::ostream& os, int n) {
    for (int i = 0; i < n; ++i) os << "  ";
}

}  // namespace

void Constant::dump(std::ostream& os, int ind) const {
        pad(os, ind);
        switch (ck) {
            case CK::None: os << "Constant(None)\n"; break;
            case CK::Bool: os << "Constant(" << (b ? "True" : "False") << ")\n"; break;
            case CK::Int:
                if (u64_lit) os << "Constant(" << static_cast<uint64_t>(i) << "u64)\n";
                else os << "Constant(" << i << ")\n";
                break;
            case CK::Big: os << "Constant(big " << s << ")\n"; break;
            case CK::Float: os << "Constant(" << f << ")\n"; break;
            case CK::Complex: os << "Constant(" << im << "j)\n"; break;
            case CK::Str: os << "Constant(" << quote(s) << ")\n"; break;
            case CK::Bytes: os << "Constant(b" << quote(s) << ")\n"; break;
            case CK::Ellipsis: os << "Constant(Ellipsis)\n"; break;
        }
    }
void Name::dump(std::ostream& os, int ind) const {
        pad(os, ind);
        os << "Name(" << id << ")\n";
    }
void FormattedValue::dump(std::ostream& os, int ind) const {
        pad(os, ind);
        os << "FormattedValue(conv=" << conversion << ")\n";
        pad(os, ind + 1);
        os << "value:\n";
        value->dump(os, ind + 2);
        if (format_spec) {
            pad(os, ind + 1);
            os << "format_spec:\n";
            format_spec->dump(os, ind + 2);
        }
    }
void JoinedStr::dump(std::ostream& os, int ind) const {
        pad(os, ind);
        os << "JoinedStr\n";
        for (auto& v : values) v->dump(os, ind + 1);
    }
void ListExpr::dump(std::ostream& os, int ind) const {
        pad(os, ind);
        os << "List\n";
        for (auto& e : elts) e->dump(os, ind + 1);
    }
void TupleExpr::dump(std::ostream& os, int ind) const {
        pad(os, ind);
        os << "Tuple\n";
        for (auto& e : elts) e->dump(os, ind + 1);
    }
void SetExpr::dump(std::ostream& os, int ind) const {
        pad(os, ind);
        os << "Set\n";
        for (auto& e : elts) e->dump(os, ind + 1);
    }
void DictExpr::dump(std::ostream& os, int ind) const {
        pad(os, ind);
        os << "Dict\n";
        for (size_t i = 0; i < values.size(); ++i) {
            if (keys[i]) {
                pad(os, ind + 1);
                os << "key:\n";
                keys[i]->dump(os, ind + 2);
            } else {
                pad(os, ind + 1);
                os << "unpack:\n";
            }
            pad(os, ind + 1);
            os << "value:\n";
            values[i]->dump(os, ind + 2);
        }
    }
void BinOp::dump(std::ostream& os, int ind) const {
        pad(os, ind);
        os << "BinOp(" << tok_name(op) << ")\n";
        left->dump(os, ind + 1);
        right->dump(os, ind + 1);
    }
void UnaryOp::dump(std::ostream& os, int ind) const {
        pad(os, ind);
        os << "UnaryOp(" << tok_name(op) << ")\n";
        operand->dump(os, ind + 1);
    }
void BoolOp::dump(std::ostream& os, int ind) const {
        pad(os, ind);
        os << "BoolOp(" << tok_name(op) << ")\n";
        for (auto& v : values) v->dump(os, ind + 1);
    }
void Compare::dump(std::ostream& os, int ind) const {
        pad(os, ind);
        os << "Compare\n";
        left->dump(os, ind + 1);
        for (size_t i = 0; i < ops.size(); ++i) {
            pad(os, ind + 1);
            os << "op: " << cmp_name(ops[i]) << "\n";
            comparators[i]->dump(os, ind + 1);
        }
    }
void Call::dump(std::ostream& os, int ind) const {
        pad(os, ind);
        os << "Call\n";
        pad(os, ind + 1);
        os << "func:\n";
        func->dump(os, ind + 2);
        if (!args.empty()) {
            pad(os, ind + 1);
            os << "args:\n";
            for (auto& a : args) a->dump(os, ind + 2);
        }
        for (auto& k : keywords) {
            pad(os, ind + 1);
            os << "keyword " << (k.arg.empty() ? "**" : k.arg) << ":\n";
            k.value->dump(os, ind + 2);
        }
    }
void SliceExpr::dump(std::ostream& os, int ind) const {
        pad(os, ind);
        os << "Slice\n";
        if (lower) { pad(os, ind + 1); os << "lower:\n"; lower->dump(os, ind + 2); }
        if (upper) { pad(os, ind + 1); os << "upper:\n"; upper->dump(os, ind + 2); }
        if (step) { pad(os, ind + 1); os << "step:\n"; step->dump(os, ind + 2); }
    }
void Subscript::dump(std::ostream& os, int ind) const {
        pad(os, ind);
        os << "Subscript\n";
        value->dump(os, ind + 1);
        slice->dump(os, ind + 1);
    }
void Attribute::dump(std::ostream& os, int ind) const {
        pad(os, ind);
        os << "Attribute(." << attr << ")\n";
        value->dump(os, ind + 1);
    }
void Comprehension::dump(std::ostream& os, int ind) const {
        pad(os, ind);
        os << "Comprehension" << (is_async ? " async" : "") << "\n";
        pad(os, ind + 1);
        os << "target:\n";
        target->dump(os, ind + 2);
        pad(os, ind + 1);
        os << "iter:\n";
        iter->dump(os, ind + 2);
        for (auto& c : ifs) {
            pad(os, ind + 1);
            os << "if:\n";
            c->dump(os, ind + 2);
        }
    }
void ListComp::dump(std::ostream& os, int ind) const {
        pad(os, ind);
        os << "ListComp\n";
        pad(os, ind + 1);
        os << "elt:\n";
        elt->dump(os, ind + 2);
        for (auto& g : generators) g->dump(os, ind + 1);
    }
void SetComp::dump(std::ostream& os, int ind) const {
        pad(os, ind);
        os << "SetComp\n";
        elt->dump(os, ind + 1);
        for (auto& g : generators) g->dump(os, ind + 1);
    }
void DictComp::dump(std::ostream& os, int ind) const {
        pad(os, ind);
        os << "DictComp\n";
        pad(os, ind + 1); os << "key:\n"; key->dump(os, ind + 2);
        pad(os, ind + 1); os << "value:\n"; value->dump(os, ind + 2);
        for (auto& g : generators) g->dump(os, ind + 1);
    }
void GeneratorExp::dump(std::ostream& os, int ind) const {
        pad(os, ind);
        os << "GeneratorExp\n";
        elt->dump(os, ind + 1);
        for (auto& g : generators) g->dump(os, ind + 1);
    }
void Lambda::dump(std::ostream& os, int ind) const {
        pad(os, ind);
        os << "Lambda\n";
        pad(os, ind + 1);
        os << "params:";
        for (auto& a : args.args) os << " " << a.name;
        os << "\n";
        body->dump(os, ind + 1);
    }
void IfExp::dump(std::ostream& os, int ind) const {
        pad(os, ind);
        os << "IfExp\n";
        pad(os, ind + 1); os << "test:\n"; test->dump(os, ind + 2);
        pad(os, ind + 1); os << "body:\n"; body->dump(os, ind + 2);
        pad(os, ind + 1); os << "orelse:\n"; orelse->dump(os, ind + 2);
    }
void Starred::dump(std::ostream& os, int ind) const {
        pad(os, ind);
        os << "Starred\n";
        value->dump(os, ind + 1);
    }
void NamedExpr::dump(std::ostream& os, int ind) const {
        pad(os, ind);
        os << "NamedExpr\n";
        target->dump(os, ind + 1);
        value->dump(os, ind + 1);
    }
void Await::dump(std::ostream& os, int ind) const {
        pad(os, ind); os << "Await\n";
        value->dump(os, ind + 1);
    }
void GoExpr::dump(std::ostream& os, int ind) const {
        pad(os, ind); os << "Go\n";
        call->dump(os, ind + 1);
    }
void Yield::dump(std::ostream& os, int ind) const {
        pad(os, ind); os << "Yield\n";
        if (value) value->dump(os, ind + 1);
    }
void YieldFrom::dump(std::ostream& os, int ind) const {
        pad(os, ind); os << "YieldFrom\n";
        value->dump(os, ind + 1);
    }
void ExprStmt::dump(std::ostream& os, int ind) const {
        pad(os, ind);
        os << "ExprStmt\n";
        value->dump(os, ind + 1);
    }
void Assign::dump(std::ostream& os, int ind) const {
        pad(os, ind);
        os << "Assign\n";
        for (auto& t : targets) {
            pad(os, ind + 1); os << "target:\n"; t->dump(os, ind + 2);
        }
        pad(os, ind + 1); os << "value:\n"; value->dump(os, ind + 2);
    }
void AugAssign::dump(std::ostream& os, int ind) const {
        pad(os, ind);
        os << "AugAssign(" << tok_name(op) << ")\n";
        pad(os, ind + 1); os << "target:\n"; target->dump(os, ind + 2);
        pad(os, ind + 1); os << "value:\n"; value->dump(os, ind + 2);
    }
void AnnAssign::dump(std::ostream& os, int ind) const {
        pad(os, ind);
        os << "AnnAssign\n";
        pad(os, ind + 1); os << "target:\n"; target->dump(os, ind + 2);
        pad(os, ind + 1); os << "annotation:\n"; annotation->dump(os, ind + 2);
        if (value) { pad(os, ind + 1); os << "value:\n"; value->dump(os, ind + 2); }
    }
void Return::dump(std::ostream& os, int ind) const {
        pad(os, ind);
        os << "Return\n";
        if (value) value->dump(os, ind + 1);
    }
void Break::dump(std::ostream& os, int ind) const { pad(os, ind); os << "Break\n"; }
void Continue::dump(std::ostream& os, int ind) const { pad(os, ind); os << "Continue\n"; }
void Pass::dump(std::ostream& os, int ind) const { pad(os, ind); os << "Pass\n"; }
void If::dump(std::ostream& os, int ind) const {
        pad(os, ind);
        os << "If\n";
        for (auto& b : branches) {
            pad(os, ind + 1); os << "branch(test):\n"; b.cond->dump(os, ind + 2);
            pad(os, ind + 1); os << "body:\n";
            for (auto& s : b.body) s->dump(os, ind + 2);
        }
        if (!orelse.empty()) {
            pad(os, ind + 1); os << "orelse:\n";
            for (auto& s : orelse) s->dump(os, ind + 2);
        }
    }
void While::dump(std::ostream& os, int ind) const {
        pad(os, ind);
        os << "While\n";
        pad(os, ind + 1); os << "cond:\n"; cond->dump(os, ind + 2);
        pad(os, ind + 1); os << "body:\n";
        for (auto& s : body) s->dump(os, ind + 2);
        if (!orelse.empty()) {
            pad(os, ind + 1); os << "orelse:\n";
            for (auto& s : orelse) s->dump(os, ind + 2);
        }
    }
void For::dump(std::ostream& os, int ind) const {
        pad(os, ind);
        os << "For" << (is_async ? " async" : "") << "\n";
        pad(os, ind + 1); os << "target:\n"; target->dump(os, ind + 2);
        pad(os, ind + 1); os << "iter:\n"; iter->dump(os, ind + 2);
        pad(os, ind + 1); os << "body:\n";
        for (auto& s : body) s->dump(os, ind + 2);
        if (!orelse.empty()) {
            pad(os, ind + 1); os << "orelse:\n";
            for (auto& s : orelse) s->dump(os, ind + 2);
        }
    }
void FunctionDef::dump(std::ostream& os, int ind) const {
        pad(os, ind);
        os << "FunctionDef(" << name << ")" << (is_async ? " async" : "") << "\n";
        for (auto& d : decorators) {
            pad(os, ind + 1); os << "decorator:\n"; d->dump(os, ind + 2);
        }
        pad(os, ind + 1);
        os << "params:";
        for (auto& a : args.posonly) os << " " << a.name << "/";
        for (auto& a : args.args) {
            os << " " << a.name;
            if (a.annotation) os << ":<annot>";
            if (!args.defaults.empty()) os << "";
        }
        if (args.vararg) os << " *" << args.vararg->name;
        for (auto& a : args.kwonly) os << " " << a.name;
        if (args.kwarg) os << " **" << args.kwarg->name;
        os << "\n";
        if (returns) {
            pad(os, ind + 1); os << "returns:\n"; returns->dump(os, ind + 2);
        }
        pad(os, ind + 1); os << "body:\n";
        for (auto& s : body) s->dump(os, ind + 2);
    }
void ClassDef::dump(std::ostream& os, int ind) const {
        pad(os, ind);
        os << "ClassDef(" << name << ")\n";
        for (auto& b : bases) b->dump(os, ind + 1);
        pad(os, ind + 1); os << "body:\n";
        for (auto& s : body) s->dump(os, ind + 2);
    }
void StructDef::dump(std::ostream& os, int ind) const {
        pad(os, ind);
        os << "StructDef(" << name << ")\n";
        for (auto& f : fields) {
            pad(os, ind + 1);
            os << "field " << f.name << ":\n";
            f.type->dump(os, ind + 2);
        }
    }
void Try::dump(std::ostream& os, int ind) const {
        pad(os, ind);
        os << "Try\n";
        pad(os, ind + 1); os << "body:\n";
        for (auto& s : body) s->dump(os, ind + 2);
        for (auto& h : handlers) {
            pad(os, ind + 1); os << "except " << h.name << ":\n";
            for (auto& s : h.body) s->dump(os, ind + 2);
        }
        if (!finalbody.empty()) {
            pad(os, ind + 1); os << "finally:\n";
            for (auto& s : finalbody) s->dump(os, ind + 2);
        }
    }
void With::dump(std::ostream& os, int ind) const {
        pad(os, ind);
        os << "With" << (is_async ? " async" : "") << "\n";
        for (auto& it : items) it.context->dump(os, ind + 1);
        for (auto& s : body) s->dump(os, ind + 2);
    }
void Raise::dump(std::ostream& os, int ind) const {
        pad(os, ind); os << "Raise\n";
        if (exc) exc->dump(os, ind + 1);
        if (cause) cause->dump(os, ind + 1);
    }
void Assert::dump(std::ostream& os, int ind) const {
        pad(os, ind); os << "Assert\n";
        test->dump(os, ind + 1);
    }
void Import::dump(std::ostream& os, int ind) const {
        pad(os, ind);
        os << "Import";
        for (auto& a : names) os << " " << a.name << (a.asname.empty() ? "" : " as " + a.asname);
        os << "\n";
    }
void CImport::dump(std::ostream& os, int ind) const {
        pad(os, ind);
        os << "CImport";
        for (auto& a : names)
            os << " " << a.name << (a.asname.empty() ? "" : " as " + a.asname);
        os << "\n";
    }
void ImportFrom::dump(std::ostream& os, int ind) const {
        pad(os, ind);
        os << "ImportFrom(" << module << ")\n";
    }
void Global::dump(std::ostream& os, int ind) const {
        pad(os, ind); os << "Global";
        for (auto& n : names) os << " " << n;
        os << "\n";
    }
void Nonlocal::dump(std::ostream& os, int ind) const {
        pad(os, ind); os << "Nonlocal";
        for (auto& n : names) os << " " << n;
        os << "\n";
    }
void Match::dump(std::ostream& os, int ind) const {
        pad(os, ind);
        os << "Match\n";
        subject->dump(os, ind + 1);
        for (auto& c : cases) {
            pad(os, ind + 1);
            os << "case guard=" << (c.guard ? "yes" : "no") << "\n";
            for (auto& s : c.body) s->dump(os, ind + 2);
        }
    }
void Delete::dump(std::ostream& os, int ind) const {
        pad(os, ind); os << "Delete\n";
        for (auto& t : targets) t->dump(os, ind + 1);
    }
void Module::dump(std::ostream& os) const {
        os << "Module\n";
        for (auto& s : body) s->dump(os, 1);
    }

}  // namespace pyadamas
