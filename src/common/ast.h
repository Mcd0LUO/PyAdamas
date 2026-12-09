// common/ast.h —— 抽象语法树
//
// 节点划分对齐 CPython 的 ast 模块，方便对照与后续扩展。
// 暂不支持的语法也有对应节点，parser 会在构造时报错，而不是让架构缺一块。
#pragma once

#include <cstdint>
#include <memory>
#include <iosfwd>
#include <string>
#include <vector>

#include "common/token.h"

namespace pyadamas {

struct Expr;
struct Stmt;
using ExprPtr = std::unique_ptr<Expr>;
using StmtPtr = std::unique_ptr<Stmt>;

// ────────────────────────────── 表达式 ──────────────────────────────

enum class ExprKind : uint8_t {
    Constant, Name, FormattedValue,
    List, Tuple, Set, Dict,
    BinOp, UnaryOp, BoolOp, Compare,
    Call, Subscript, Attribute, Slice,
    ListComp, SetComp, DictComp, GeneratorExp, Comprehension,
    Lambda, IfExp, Starred, NamedExpr,
    Await, Yield, YieldFrom, JoinedStr,
    Go,  // go f(args)：spawn 虚拟线程，值是 handle（vthread 先验）
};

// 比较运算符。`is` / `is not` / `not in` 必须与 `==` / `!=` / `in` 分开：
// 三者语义完全不同（身份 vs 相等、成员测试 vs 全等），后端不能靠猜。
enum class CmpOp : uint8_t {
    Lt, Le, Gt, Ge, Eq, Ne, In, NotIn, Is, IsNot,
};

inline const char* cmp_name(CmpOp op) {
    switch (op) {
        case CmpOp::Lt: return "<";
        case CmpOp::Le: return "<=";
        case CmpOp::Gt: return ">";
        case CmpOp::Ge: return ">=";
        case CmpOp::Eq: return "==";
        case CmpOp::Ne: return "!=";
        case CmpOp::In: return "in";
        case CmpOp::NotIn: return "not in";
        case CmpOp::Is: return "is";
        case CmpOp::IsNot: return "is not";
    }
    return "?";
}

struct Expr {
    ExprKind kind;
    int line = 1;
    int col = 1;
    explicit Expr(ExprKind k) : kind(k) {}
    virtual ~Expr() = default;
    virtual void dump(std::ostream& os, int ind) const = 0;
};


struct Constant : Expr {
    enum class CK : uint8_t { None, Bool, Int, Float, Str, Bytes, Complex, Ellipsis, Big } ck = CK::None;
    bool b = false;
    int64_t i = 0;
    // 十进制 u64 范围字面量（>INT64_MAX）：i 存无符号位模式，
    // 只有 u64 上下文能消费它（见 TypeChecker::accept_literal_into）。
    bool u64_lit = false;
    double f = 0.0;
    double im = 0.0;  // CK::Complex 的虚部，实部固定 0
    std::string s;

    Constant() : Expr(ExprKind::Constant) {}
    static ExprPtr none() {
        auto c = std::make_unique<Constant>();
        c->ck = CK::None;
        return c;
    }
    static ExprPtr boolean(bool v) {
        auto c = std::make_unique<Constant>();
        c->ck = CK::Bool;
        c->b = v;
        return c;
    }
    static ExprPtr integer(int64_t v) {
        auto c = std::make_unique<Constant>();
        c->ck = CK::Int;
        c->i = v;
        return c;
    }
    static ExprPtr floating(double v) {
        auto c = std::make_unique<Constant>();
        c->ck = CK::Float;
        c->f = v;
        return c;
    }
    static ExprPtr string(std::string v) {
        auto c = std::make_unique<Constant>();
        c->ck = CK::Str;
        c->s = std::move(v);
        return c;
    }
    static ExprPtr ellipsis() {
        auto c = std::make_unique<Constant>();
        c->ck = CK::Ellipsis;
        return c;
    }
    void dump(std::ostream& os, int ind) const override;
    static std::string quote(const std::string& v) {
        std::string out = "\"";
        for (char c : v) {
            if (c == '"') out += "\\\"";
            else if (c == '\\') out += "\\\\";
            else if (c == '\n') out += "\\n";
            else if (c == '\t') out += "\\t";
            else out += c;
        }
        return out + "\"";
    }
};

struct Name : Expr {
    std::string id;
    explicit Name(std::string n) : Expr(ExprKind::Name), id(std::move(n)) {}
    void dump(std::ostream& os, int ind) const override;
};

// f-string 的组成部分
struct JoinedStr;
struct FormattedValue : Expr {
    ExprPtr value;
    // 转换标志: -1 无, 's'/'r'/'a' 各对应 !s !r !a
    int conversion = -1;
    ExprPtr format_spec;  // 可空，对应 :>10 这类
    std::string expr_src;  // 0.567：t-string 的 Interpolation.expression（源码原文）
    FormattedValue() : Expr(ExprKind::FormattedValue) {}
    void dump(std::ostream& os, int ind) const override;
};

// 既是 f-string 容器，也承载格式说明符里的字面量拼接
struct JoinedStr : Expr {
    std::vector<ExprPtr> values;  // Constant(str) 或 FormattedValue
    bool is_template = false;     // 0.567：t"..." -> Template 对象，不是 str
    JoinedStr() : Expr(ExprKind::JoinedStr) {}
    void dump(std::ostream& os, int ind) const override;
};

struct ListExpr : Expr {
    std::vector<ExprPtr> elts;
    ListExpr() : Expr(ExprKind::List) {}
    void dump(std::ostream& os, int ind) const override;
};

struct TupleExpr : Expr {
    std::vector<ExprPtr> elts;
    TupleExpr() : Expr(ExprKind::Tuple) {}
    void dump(std::ostream& os, int ind) const override;
};

struct SetExpr : Expr {
    std::vector<ExprPtr> elts;
    SetExpr() : Expr(ExprKind::Set) {}
    void dump(std::ostream& os, int ind) const override;
};

struct DictExpr : Expr {
    std::vector<ExprPtr> keys;    // nullptr 表示 **unpack
    std::vector<ExprPtr> values;
    DictExpr() : Expr(ExprKind::Dict) {}
    void dump(std::ostream& os, int ind) const override;
};

struct BinOp : Expr {
    Tok op = Tok::PLUS;
    ExprPtr left, right;
    BinOp() : Expr(ExprKind::BinOp) {}
    BinOp(Tok o, ExprPtr l, ExprPtr r)
        : Expr(ExprKind::BinOp), op(o), left(std::move(l)), right(std::move(r)) {}
    void dump(std::ostream& os, int ind) const override;
};

struct UnaryOp : Expr {
    Tok op = Tok::MINUS;
    ExprPtr operand;
    UnaryOp() : Expr(ExprKind::UnaryOp) {}
    UnaryOp(Tok o, ExprPtr v) : Expr(ExprKind::UnaryOp), op(o), operand(std::move(v)) {}
    void dump(std::ostream& os, int ind) const override;
};

struct BoolOp : Expr {
    Tok op;  // KW_AND / KW_OR
    std::vector<ExprPtr> values;
    BoolOp() : Expr(ExprKind::BoolOp), op(Tok::KW_AND) {}
    void dump(std::ostream& os, int ind) const override;
};

struct Compare : Expr {
    ExprPtr left;
    std::vector<CmpOp> ops;
    std::vector<ExprPtr> comparators;
    Compare() : Expr(ExprKind::Compare) {}
    void dump(std::ostream& os, int ind) const override;
};

struct Keyword {
    std::string arg;   // 空字符串表示 **kwargs
    ExprPtr value;
};

struct Call : Expr {
    ExprPtr func;
    std::vector<ExprPtr> args;
    std::vector<Keyword> keywords;
    Call() : Expr(ExprKind::Call) {}
    void dump(std::ostream& os, int ind) const override;
};

struct SliceExpr : Expr {
    ExprPtr lower, upper, step;  // 任一可空
    SliceExpr() : Expr(ExprKind::Slice) {}
    void dump(std::ostream& os, int ind) const override;
};

struct Subscript : Expr {
    ExprPtr value;
    ExprPtr slice;  // 普通表达式或 SliceExpr
    Subscript() : Expr(ExprKind::Subscript) {}
    void dump(std::ostream& os, int ind) const override;
};

struct Attribute : Expr {
    ExprPtr value;
    std::string attr;
    Attribute() : Expr(ExprKind::Attribute) {}
    void dump(std::ostream& os, int ind) const override;
};

// 推导式的 for 子句
struct Comprehension : Expr {
    ExprPtr target;
    ExprPtr iter;
    std::vector<ExprPtr> ifs;
    bool is_async = false;
    Comprehension() : Expr(ExprKind::Comprehension) {}
    void dump(std::ostream& os, int ind) const override;
};

struct ListComp : Expr {
    ExprPtr elt;
    std::vector<ExprPtr> generators;
    ListComp() : Expr(ExprKind::ListComp) {}
    void dump(std::ostream& os, int ind) const override;
};

struct SetComp : Expr {
    ExprPtr elt;
    std::vector<ExprPtr> generators;
    SetComp() : Expr(ExprKind::SetComp) {}
    void dump(std::ostream& os, int ind) const override;
};

struct DictComp : Expr {
    ExprPtr key, value;
    std::vector<ExprPtr> generators;
    DictComp() : Expr(ExprKind::DictComp) {}
    void dump(std::ostream& os, int ind) const override;
};

struct GeneratorExp : Expr {
    ExprPtr elt;
    std::vector<ExprPtr> generators;
    GeneratorExp() : Expr(ExprKind::GeneratorExp) {}
    void dump(std::ostream& os, int ind) const override;
};

struct Arg {
    std::string name;
    ExprPtr annotation;  // 可空
};

struct Arguments {
    std::vector<Arg> posonly;
    std::vector<Arg> args;
    std::unique_ptr<Arg> vararg;   // *args
    std::vector<Arg> kwonly;
    std::vector<ExprPtr> kw_defaults;
    std::unique_ptr<Arg> kwarg;    // **kwargs
    std::vector<ExprPtr> defaults;
};

struct Lambda : Expr {
    Arguments args;
    ExprPtr body;
    Lambda() : Expr(ExprKind::Lambda) {}
    void dump(std::ostream& os, int ind) const override;
};

struct IfExp : Expr {
    ExprPtr test, body, orelse;
    IfExp() : Expr(ExprKind::IfExp) {}
    void dump(std::ostream& os, int ind) const override;
};

struct Starred : Expr {
    ExprPtr value;
    Starred() : Expr(ExprKind::Starred) {}
    void dump(std::ostream& os, int ind) const override;
};

struct NamedExpr : Expr {
    ExprPtr target, value;
    NamedExpr() : Expr(ExprKind::NamedExpr) {}
    void dump(std::ostream& os, int ind) const override;
};

struct Await : Expr {
    ExprPtr value;
    Await() : Expr(ExprKind::Await) {}
    void dump(std::ostream& os, int ind) const override;
};

struct GoExpr : Expr {
    ExprPtr call;  // 必须是 Call（typecheck 校验）
    GoExpr() : Expr(ExprKind::Go) {}
    void dump(std::ostream& os, int ind) const override;
};

struct Yield : Expr {
    ExprPtr value;  // 可空
    Yield() : Expr(ExprKind::Yield) {}
    void dump(std::ostream& os, int ind) const override;
};

struct YieldFrom : Expr {
    ExprPtr value;
    YieldFrom() : Expr(ExprKind::YieldFrom) {}
    void dump(std::ostream& os, int ind) const override;
};

// ────────────────────────────── 语句 ──────────────────────────────

enum class StmtKind : uint8_t {
    Expr, Assign, AugAssign, AnnAssign,
    Return, Break, Continue, Pass,
    If, While, For,
    FunctionDef, ClassDef,
    Try, With, Raise, Assert,
    Import, ImportFrom, Global, Nonlocal, Delete, Match, CImport, StructDef,
};

struct Stmt {
    StmtKind kind;
    int line = 1;
    int col = 1;
    explicit Stmt(StmtKind k) : kind(k) {}
    virtual ~Stmt() = default;
    virtual void dump(std::ostream& os, int ind) const = 0;
};

struct ExprStmt : Stmt {
    ExprPtr value;
    ExprStmt() : Stmt(StmtKind::Expr) {}
    void dump(std::ostream& os, int ind) const override;
};

struct Assign : Stmt {
    std::vector<ExprPtr> targets;
    ExprPtr value;
    Assign() : Stmt(StmtKind::Assign) {}
    void dump(std::ostream& os, int ind) const override;
};

struct AugAssign : Stmt {
    ExprPtr target;
    Tok op;
    ExprPtr value;
    AugAssign() : Stmt(StmtKind::AugAssign), op(Tok::PLUSEQUAL) {}
    void dump(std::ostream& os, int ind) const override;
};

struct AnnAssign : Stmt {
    ExprPtr target;
    ExprPtr annotation;
    ExprPtr value;  // 可空（仅声明）
    AnnAssign() : Stmt(StmtKind::AnnAssign) {}
    void dump(std::ostream& os, int ind) const override;
};

struct Return : Stmt {
    ExprPtr value;  // 可空
    Return() : Stmt(StmtKind::Return) {}
    void dump(std::ostream& os, int ind) const override;
};

struct Break : Stmt {
    Break() : Stmt(StmtKind::Break) {}
    void dump(std::ostream& os, int ind) const override;
};

struct Continue : Stmt {
    Continue() : Stmt(StmtKind::Continue) {}
    void dump(std::ostream& os, int ind) const override;
};

struct Pass : Stmt {
    Pass() : Stmt(StmtKind::Pass) {}
    void dump(std::ostream& os, int ind) const override;
};

struct If : Stmt {
    struct Branch {
        ExprPtr cond;
        std::vector<StmtPtr> body;
    };
    std::vector<Branch> branches;
    std::vector<StmtPtr> orelse;
    If() : Stmt(StmtKind::If) {}
    void dump(std::ostream& os, int ind) const override;
};

struct While : Stmt {
    ExprPtr cond;
    std::vector<StmtPtr> body;
    std::vector<StmtPtr> orelse;
    While() : Stmt(StmtKind::While) {}
    void dump(std::ostream& os, int ind) const override;
};

struct For : Stmt {
    ExprPtr target;
    ExprPtr iter;
    std::vector<StmtPtr> body;
    std::vector<StmtPtr> orelse;
    bool is_async = false;
    For() : Stmt(StmtKind::For) {}
    void dump(std::ostream& os, int ind) const override;
};

struct FunctionDef : Stmt {
    std::string name;
    Arguments args;
    ExprPtr returns;                    // 返回标注，可空
    std::vector<StmtPtr> body;
    std::vector<ExprPtr> decorators;
    bool is_async = false;
    FunctionDef() : Stmt(StmtKind::FunctionDef) {}
    void dump(std::ostream& os, int ind) const override;
};

struct ClassDef : Stmt {
    std::string name;
    std::vector<ExprPtr> bases;
    std::vector<Keyword> keywords;
    std::vector<StmtPtr> body;
    std::vector<ExprPtr> decorators;
    // @dataclass 编译期展开只做一次：result-hint 重查会用新的 TypeChecker
    // 对同一份 Module AST 再跑一遍 classdef（合成方法已在 body 里），这里
    // 记下「已展开」，重查轮直接跳过展开，避免对已改写的类体重复校验。
    bool dc_expanded = false;
    ClassDef() : Stmt(StmtKind::ClassDef) {}
    void dump(std::ostream& os, int ind) const override;
};

// 值类型 struct 的字段声明：`x: float`。
struct StructFieldDef {
    std::string name;
    ExprPtr type;  // 只允许 int / float / bool 的 Name
    int line = 1;
    int col = 1;
};

// `struct Point:` 块。布局与 C 结构体一致，字段按声明顺序排列。
struct StructDef : Stmt {
    std::string name;
    std::vector<StructFieldDef> fields;
    StructDef() : Stmt(StmtKind::StructDef) {}
    void dump(std::ostream& os, int ind) const override;
};

struct ExceptHandler {
    ExprPtr type;      // 可空
    std::string name;  // 可空
    std::vector<StmtPtr> body;
};

struct Try : Stmt {
    std::vector<StmtPtr> body;
    std::vector<ExceptHandler> handlers;
    std::vector<StmtPtr> orelse;
    std::vector<StmtPtr> finalbody;
    Try() : Stmt(StmtKind::Try) {}
    void dump(std::ostream& os, int ind) const override;
};

struct WithItem {
    ExprPtr context;
    ExprPtr optional_vars;  // 可空
};

struct With : Stmt {
    std::vector<WithItem> items;
    std::vector<StmtPtr> body;
    bool is_async = false;
    With() : Stmt(StmtKind::With) {}
    void dump(std::ostream& os, int ind) const override;
};

struct Raise : Stmt {
    ExprPtr exc;   // 可空
    ExprPtr cause; // 可空
    Raise() : Stmt(StmtKind::Raise) {}
    void dump(std::ostream& os, int ind) const override;
};

struct Assert : Stmt {
    ExprPtr test;
    ExprPtr msg;  // 可空
    Assert() : Stmt(StmtKind::Assert) {}
    void dump(std::ostream& os, int ind) const override;
};

struct Alias {
    std::string name;
    std::string asname;  // 可空
};

struct Import : Stmt {
    std::vector<Alias> names;
    Import() : Stmt(StmtKind::Import) {}
    void dump(std::ostream& os, int ind) const override;
};

struct CImport : Stmt {
    std::vector<Alias> names;
    CImport() : Stmt(StmtKind::CImport) {}
    void dump(std::ostream& os, int ind) const override;
};

struct ImportFrom : Stmt {
    std::string module;
    std::vector<Alias> names;
    int level = 0;  // 相对导入的点数
    ImportFrom() : Stmt(StmtKind::ImportFrom) {}
    void dump(std::ostream& os, int ind) const override;
};

struct Global : Stmt {
    std::vector<std::string> names;
    Global() : Stmt(StmtKind::Global) {}
    void dump(std::ostream& os, int ind) const override;
};

struct Nonlocal : Stmt {
    std::vector<std::string> names;
    Nonlocal() : Stmt(StmtKind::Nonlocal) {}
    void dump(std::ostream& os, int ind) const override;
};

enum class PatternKind : uint8_t {
    Literal, Capture, Wildcard, Sequence, Or, Mapping, Class, Value, As,
};

struct Pattern;
using PatternPtr = std::shared_ptr<Pattern>;

struct Pattern {
    PatternKind kind = PatternKind::Wildcard;
    int line = 1;
    int col = 1;
    ExprPtr lit;                 // Literal / Value（点分名字）
    std::string name;            // Capture / As
    std::vector<PatternPtr> items;  // Sequence / Or / As（items[0]）
    int star = -1;               // Sequence：* 模式的下标
    std::vector<std::pair<ExprPtr, PatternPtr>> pairs;  // Mapping：key → pattern
    std::string rest;            // Mapping：**rest 的绑定名（空 = 无）
    std::string cls;             // Class：类名（可能带点）
    std::string qualname;        // Class：解析后的模块限定名（跨模块模式用）
    std::vector<PatternPtr> positional;                    // Class：位置子模式
    std::vector<std::pair<std::string, PatternPtr>> attrs; // Class：属性子模式
};

struct MatchCase {
    PatternPtr pattern;
    ExprPtr guard;
    std::vector<StmtPtr> body;
};

struct Match : Stmt {
    ExprPtr subject;
    std::vector<MatchCase> cases;
    Match() : Stmt(StmtKind::Match) {}
    void dump(std::ostream& os, int ind) const override;
};

struct Delete : Stmt {
    std::vector<ExprPtr> targets;
    Delete() : Stmt(StmtKind::Delete) {}
    void dump(std::ostream& os, int ind) const override;
};

// 一个源文件
struct Module {
    std::vector<StmtPtr> body;
    void dump(std::ostream& os) const;
};

// ────────────────────────── 构造辅助 ──────────────────────────
// unique_ptr 的所有权在这些函数里完整转移，避免在 parser 里手写 make_unique

inline ExprPtr make_binop(Tok op, ExprPtr lhs, ExprPtr rhs, int line, int col) {
    auto n = std::make_unique<BinOp>(op, std::move(lhs), std::move(rhs));
    n->line = line;
    n->col = col;
    return n;
}

inline ExprPtr make_unary(Tok op, ExprPtr operand, int line, int col) {
    // P3：±big 字面量折叠成带符号常量（-18446744073709551616 是一个 big
    // 常量，不是运行期 neg）。只影响新的 CK::Big，既有常量路径逐字不变。
    if (operand && operand->kind == ExprKind::Constant &&
        (op == Tok::MINUS || op == Tok::PLUS)) {
        auto& c = static_cast<Constant&>(*operand);
        if (c.ck == Constant::CK::Big) {
            if (op == Tok::MINUS) {
                if (!c.s.empty() && c.s[0] == '-') c.s.erase(0, 1);
                else c.s.insert(c.s.begin(), '-');
            }
            return operand;
        }
    }
    auto n = std::make_unique<UnaryOp>(op, std::move(operand));
    n->line = line;
    n->col = col;
    return n;
}

}  // namespace pyadamas
