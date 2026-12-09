#!/usr/bin/env python3
# tu_time_report.py —— 编译器自身各 C++ TU 的编译时间排行（.ninja_log 口径，只读）
#
# 用途：回答「clean build 的总 CPU 花在哪些 TU 上」「Top10 占多少」，
# 为编译速度立项（拆 TU / 降 -O / PCH）提供可复现的基线。数据来源是 ninja 的
# .ninja_log（每个构建边 start/end 毫秒；同一 output 出现多次时取最后一次构建）
# 与 compile_commands.json（确定当前源文件集合，过滤历史遗留条目）。
#
# 用法：
#   python3 tools/tu_time_report.py                 # 默认 build/lead
#   python3 tools/tu_time_report.py build/release
#   python3 tools/tu_time_report.py build/lead --top 25
#
# 注意：.ninja_log 里的时间是**并发墙钟段**，求和只是「CPU·秒近似」，
# 多租户负载下绝对值会漂移；比较不同提交请用同一 build 目录的相邻两次 clean 构建。
import json
import os
import sys


def load_tu_times(build_dir):
    log = os.path.join(build_dir, '.ninja_log')
    cc = os.path.join(build_dir, 'compile_commands.json')
    if not os.path.isfile(log) or not os.path.isfile(cc):
        raise SystemExit('缺少 %s 或 %s（先配置并构建一次）' % (log, cc))
    entries = json.load(open(cc, encoding='utf-8'))
    wanted = set()
    for e in entries:
        src = e['file']
        if not src.endswith('.cpp'):
            continue
        rel = src.split('/src/')[-1] if '/src/' in src else os.path.basename(src)
        wanted.add('CMakeFiles/pyadamas.dir/src/' + rel + '.o')
    times = {}
    for line in open(log, encoding='utf-8', errors='replace'):
        if line.startswith('#'):
            continue
        parts = line.rstrip('\n').split('\t')
        if len(parts) < 4:
            continue
        try:
            start, end = int(parts[0]), int(parts[1])
        except ValueError:
            continue
        out = parts[3]
        if out in wanted:
            times[out] = (end - start) / 1000.0  # 后出现的条目覆盖先前的（取最近一次构建）
    return wanted, times


def main(argv):
    build_dir = 'build/lead'
    top = 15
    i = 0
    while i < len(argv):
        if argv[i] == '--top' and i + 1 < len(argv):
            top = int(argv[i + 1])
            i += 2
            continue
        if argv[i].startswith('-'):
            raise SystemExit('未知参数 ' + argv[i])
        build_dir = argv[i]
        i += 1
    wanted, times = load_tu_times(build_dir)
    if not times:
        raise SystemExit('%s 的 .ninja_log 里没有当前 TU 的记录' % build_dir)
    ranked = sorted(times.items(), key=lambda kv: -kv[1])
    total = sum(times.values())
    print('构建目录：%s' % os.path.abspath(build_dir))
    print('C++ TU：%d 个有记录（compile_commands 共 %d 个），合计 %.1f CPU·s' % (
        len(times), len(wanted), total))
    print('')
    print('%-4s %9s %7s  %s' % ('#', '秒', '占比', 'TU'))
    for n, (out, t) in enumerate(ranked[:top], 1):
        print('%-4d %9.2f %6.1f%%  %s' % (n, t, 100.0 * t / total, out.split('/src/')[-1]))
    print('')
    for k in (10, 20):
        if len(ranked) >= k:
            print('Top%-2d 合计占比：%.1f%%' % (k, 100.0 * sum(t for _, t in ranked[:k]) / total))
    print('提示：单 TU 拆分不减少 -O3 IPA/内联；热 TU 时间构成用 -ftime-report 查（见 docs/compile-speed.md §16）。')


if __name__ == '__main__':
    main(sys.argv[1:])
