# 离线启动与种子更新

正式构建只用 PyAdamas 和 C 工具链。Linux x86-64 用户在仓库根目录运行：

```sh
bash bootstrap/bootstrap.sh
./build/native/pyadamas --version
cmake --build build/native
```

- `seed.lock` 记录已验收 R89 的源码提交和解压后 SHA-256；`seeds/linux-x86_64.xz` 是压缩的本地种子，不随应用包分发。无网络下载。
- `build.py` 在私有临时目录解压、逐块核验后才设置可执行权限。校验失败即中止；`-DPYADAMAS_SEED=/absolute/path` 可指定相同指纹的裸二进制或 `.xz`。哈希保护完整性，不替代对源码树和发布者的信任。
- CMake 以 C 工具链生成 `rt.o`，按清单固定顺序生成 L5，然后由种子以 `-O0` 构建 `pyadamas`。编译成功且版本查询正常后才原子替换输出；拼合日志和指纹位于构建目录的 `bootstrap/`。
- `PYADAMAS_BUILD_DIR` 可指定构建目录，`BUILD_JOBS` 控制并发。仓库外运行请用 `cmake --install build/native --prefix /absolute/path`，或设置 `PYADAMAS_STDLIB_DIR` 指向本仓库的 `stdlib/`。
- 改编译器时不要按文件名排序手工拼合。新分片需登记在 `tools/selfhost_manifest.py`，逻辑名到物理路径的映射位于 `tools/compiler_layout.py`。`tools/selfhost_*` 名称保留给现有工具调用者，不是第二份编译器。

## 校验与更新

`CHECKALL_FIXEDPOINT_FRESH=1 bash tools/checkall.sh --merge` 执行实际运行、规范产物、失败路径以及无缓存自举。分片顺序检查需要 Git 历史；源代码快照能独立构建，但完整历史对拍应在完整克隆运行。`--stage0` 是旧脚本的参数名，此处传入的是新构建的原生二进制。

要升级种子，先用现有种子构建候选并保留版本和指纹，跑双档独立语料和三代固定点，再单独评审、更新压缩包及锁文件；不得把未验证的输出自动提升成下一轮种子。旧种子和源码分别保存在 `bootstrap-r89` 和 `selfhost-r89` 标签。没有现成 Linux 种子的平台仍需先移植引导程序。
