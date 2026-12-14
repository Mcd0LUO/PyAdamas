# tests/selfhost/io_cases —— R33 运行期 I/O 子集 e2e 用例

每个 `.py` 是一份合法 pa 源码；harness `tools/selfhost_io_e2e.sh` 用自举 pa_compiler 的 native 后端
编译、cc 链接 stage0 `rt.o` 运行，并与 CPython 3 的 stdout/退出码逐字节比对。

* 可选同名 `.args`：每行一个实参（用例自己创建输入文件，不依赖仓库内数据）。
* 每例还会校验：两次发射 `.s` 逐字节相同、`--mode=auto` 产物与 native 逐字节相同、
  `--mode=canonical` fail-closed（rc=2 零产物）、stage0 `build -O0` 运行等于 CPython。
* 负例在 `../io_neg_cases/`；语义约定与缺口量化见 `docs/arch/79-r33-ioglue.md`。
