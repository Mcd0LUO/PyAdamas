# PyAdamas

PyAdamas 是一门采用 Python 风格语法、直接编译为原生机器码的静态类型编译型语言，编译器自身也使用 PyAdamas 实现。整条编译管线从词法分析一路走到汇编发射（不经过 C 中间代码），生成独立的原生可执行文件或目标文件。

它不以完全兼容 CPython 动态语义为目标，而是保留 Python 简洁可读的语法，并在编译期确定类型与对象布局——从而兼顾原生性能、零虚拟机依赖与直接的 C ABI 互操作。

## 快速感受

```python
def fib(n: int) -> int:
    if n < 2:
        return n
    return fib(n - 1) + fib(n - 2)


class Point:
    x: int
    y: int

    def __init__(self, x: int, y: int) -> None:
        self.x = x
        self.y = y

    def norm2(self) -> int:
        return self.x * self.x + self.y * self.y


print(fib(30), Point(3, 4).norm2())
```

```bash
pyadamas run hello.py
# 832040 25
```

更多与 CPython / Go / C++ 的实测性能对照见 [bench/compare/](bench/compare/)。

## 核心特性

- **静态类型的 Python 风格语法**：支持类型标注、局部类型推导、函数与闭包、`class`（多继承 / `super()` / `@property`）、`match/case` 模式匹配、异常处理、推导式、`with`、生成器以及 `async/await` 协程。
- **直接生成原生机器码**：内建前端、类型检查、IR 优化与 `x86-64` 代码生成；提供 `-O0` 快速编译与 `-O2` 优化两档。
- **自动化内存管理**：围绕静态类型生成编译期引用计数，并辅以循环收集器处理动态容器与引用环；纯标量逻辑无额外 RC 开销。
- **内置常用标准库与 C 互操作**：开箱包含基础系统、文本、数学、正则、并发与序列化模块，并通过 `struct` 与 `cimport`/`cdecl` 直接对接 C 库。
- **跨平台目标**：支持 Linux (`x86_64-sysv`) 与 Windows (`x86_64-win64`，支持交叉生成 `.exe` 及原生 Windows 构建与运行)。

## 命令行用法

```bash
pyadamas check script.py              # 静态检查可编译性
pyadamas build -O2 -o app script.py   # 编译生成可执行文件
pyadamas run -O2 script.py            # 编译并直接运行
pyadamas asm -O2 script.py            # 输出目标汇编
pyadamas deps --json script.py        # 导出模块依赖图
```

交叉编译 Windows 可执行文件或仅输出目标文件：

```bash
pyadamas build --target=win64 -O2 -o app.exe script.py
pyadamas build -c -O2 -o module.o script.py
```

## 与 CPython 的主要差异

PyAdamas 的设计取舍决定了一些行为与 CPython 不同：

- **变量类型固定**：已确定类型的变量不能在后续被赋值为不兼容类型，类字段与方法布局在编译期固定。
- **默认定宽数值**：普通 `int` 与 `float` 映射为机器字宽标量（`int64` 回绕溢出），大整数需显式使用 `big` 类型或字面量。
- **字符串按码点索引**：底层采用 UTF-8 存储，索引与 `len()` 按 Unicode 码点语义计算，字节长度通过 `.encode()` 获取。
- **聚焦可静态编译子集**：`eval`/`exec`、运行时动态改写类成员等高动态特性不在支持范围内。

完整语法与语义规范见 [docs/language.md](docs/language.md)，与 CPython 的详细差异见 [docs/compatibility.md](docs/compatibility.md)。

## 从源码构建

### Linux (`x86_64`)

依赖：CMake 3.28+、Ninja、Python 3.10+、C11 编译器与 binutils。

```bash
bash bootstrap/bootstrap.sh
./build/native/pyadamas --version
ctest --test-dir build/native --output-on-failure
```

或使用 CMake Preset（`dev` / `release`）：

```bash
cmake --preset release && cmake --build --preset release
```

### Windows (`x86_64`)

依赖：CMake 3.28+、Ninja、MinGW-w64 GCC/Binutils 和 Python 3.10+。

```powershell
cmake -S . -B build/win -G Ninja -DCMAKE_BUILD_TYPE=Release
cmake --build build/win -j 8
.\build\win\pyadamas.exe --version
ctest --test-dir build/win --output-on-failure
```

自举机制与缓存选项详见 [bootstrap/README.md](bootstrap/README.md)。

## 目录结构

```text
src/
  frontend/     词法分析、语法解析与语法糖展开
  typecheck/    静态类型检查与窄化
  ir/           中间表示与元数据
  lower/        语义降级与模块接线
  opt/          优化遍
  backend/      x86-64 代码生成、寄存器分配与 ABI 适配
  driver/       命令行驱动、缓存与链接
  shared/       编译期共享基础定义
runtime/        C11 运行期库（RC/GC、容器、系统与并发支持）
stdlib/         内置标准库与接口签名
bootstrap/      离线自举构建脚本、并行单元切分与校验
tests/          语言特性、回归测试、运行期单测与严格拒绝用例
docs/           设计与架构文档
tools/          测试回归、基准对比与辅助工具
```

## 文档

更多设计细节与开发指引：

- [文档总览](docs/index.md) — 文档导航与维护约定
- [语言规范](docs/language.md) — 语法子集、类型系统与求值语义
- [兼容性说明](docs/compatibility.md) — 与 CPython 的边界差异及取舍
- [架构设计](docs/architecture.md) — 编译流水线、IR、代码生成与运行期概览
- [开发与测试](docs/development.md) — 开发工作流、调试与 [测试闸门说明](docs/testing.md)

变更历史见 [CHANGELOG.md](CHANGELOG.md)，参与贡献见 [CONTRIBUTING.md](CONTRIBUTING.md)。

## 许可证

PyAdamas 采用 [Apache 2.0-NC License](LICENSE)（`LicenseRef-Apache-2.0-NC`），版权声明见 [NOTICE](NOTICE)。这里的 **NC 指 No Claude，不是非商业**。未被排除的使用者可按条款进行商业使用、修改和再分发。

第 10 条不向 Anthropic, PBC 及该条定义的其他被排除方授予许可，并限制向其转授或提供本作品。独立用户为自身、非 Anthropic 目的选择工具的权利不受该条限制，但这不授予 Anthropic 或其关联方留存、训练或评估等权利。

这是[基于 Apache 2.0 的源码可用许可](https://github.com/try-works/apachenc)，不是标准 Apache-2.0，也不属于 OSI 定义的开源许可。此前已按 Apache-2.0 授权的版本仍适用其原有条款；另有许可的第三方内容按各自条款使用。

Copyright 2026 Mcd0_LUO.
