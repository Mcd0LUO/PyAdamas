# PyAdamas 编译器源码

源码按 `frontend → typecheck → ir / lower → opt → backend → driver` 分区。这里的次序描述职责，**不是拼合顺序**。文件保留原分片正文与逻辑名称；相邻分片可能跨越类体或函数体，不能把它们当作可独立导入的 Python 模块。

- `python3 tools/selfhost_manifest.py --list`：查看逻辑组。
- `python3 tools/selfhost_manifest.py --group lower`：查看真实相对路径。
- `bash tests/check_size.sh`：验证文件覆盖、分片上限、历史声明次序和签名。
- `bash bootstrap/bootstrap.sh`：用固定种子构建；此后使用 `cmake --build build/native`。

迁移前的分片记录见 `git show selfhost-r89:selfhost/README.md`，原 C++ 版本见 `git show cpp-final:src/main.cpp`。迁移没有改变编译器语言语义，目前仍拼合为一个 L5 编译单元，尚非独立模块增量编译。
