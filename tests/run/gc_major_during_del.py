# R54：析构级联中途触发 GC 的 UAF（基线 master 可复现）
# 容器 dtor 会对每个元素 dec；子对象归零时先跑 __del__ 再走 dtor。
# 基线在 __del__ 里做大量 tracked 分配 → 触发 major GC 时，父容器已经
# 从 GC 堆链上摘掉，但它的缓冲里还挂着尚未处理的兄弟元素 —— 这些节点
# 从根不可达，被当垃圾 free 掉；随后父容器的 dtor 继续 dec 已释放块。
# 修复：dtor 级联期间不发起新收集（推迟到级联结束后的下一次分配）。
# ASan 下基线是确定性 heap-use-after-free；普通构建是静默堆破坏。


class Holder:
    def __del__(self) -> None:
        # 纯 tracked 分配（list 里含 str，进入 GC 记账），把 major 阈值顶穿。
        junk = []
        i = 0
        while i < 200000:
            junk.append(['xxxxxxxxxx'])
            i += 1
        junk = None


payload = [Holder(), [1, 2, 3, 4, 5]]
payload = None
print('cascade done')
# --- expect ---
# cascade done
