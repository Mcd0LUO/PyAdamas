#!/usr/bin/env python3
# check_doc_numbers.py —— 校验 docs/arch/ 里可机读的「现状」数字与仓库一致
#
# 目的：文档里的规模/结构数字会随重构漂移（P0-2 把 typecheck.h 传递扇入从 184 降到 118，
# 但 00-overview 的对应句子还写着 184）。本脚本把「文档声称的当前值」与实测值钉在一起：
#   * 文档数字对、仓库也对 → exit 0；
#   * 任一侧漂移（文档没跟上，或数字写错）→ 打印 文档声称/仓库实测 并 exit 1。
#
# 被校验的数字（都是结构性、改动时应同步更新文档的）：
#   1. 00-overview「现状 N cpp」= src/ 下 .cpp 文件数；
#   2. 00-overview「A/B 个 .cpp 已经 ≤300 行」= 短 .cpp 数 / .cpp 总数；
#   3. 00-overview「N 个 pass」= src/opt/opt.cpp 里 opt_stats_run 注册点数；
#   4. 00-overview typecheck.h 传递扇入行里出现当前实测值（P0-2 后 = 118；
#      历史值 184 是「改之前」的口径，不可机检，不算）。
#
# 口径：扇入 = src/ 全部 .cpp 沿 #include "..." 图的传递闭包（与 check_structure.py 同一实现）。
# 用法：python3 tools/check_doc_numbers.py [--print]
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import check_pass_order  # noqa: E402  （复用 opt.cpp 解析）
import check_structure   # noqa: E402  （复用 include 图/扇入口径）

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OVERVIEW = os.path.join(ROOT, 'docs', 'arch', '00-overview.md')


def read(path):
    with open(path, encoding='utf-8', errors='replace') as fh:
        return fh.read()


def cpp_files():
    return check_structure.src_files({'.cpp'})


def cpp_lines(path):
    return len(read(path).splitlines())


def actual_fanin(header):
    graph, roots = check_structure.build_include_graph()
    target = os.path.join(ROOT, 'src', header)
    return check_structure.transitive_fanin(graph, roots, target)


def actual_pass_count():
    text = read(os.path.join(ROOT, 'src', 'opt', 'opt.cpp'))
    return len(check_pass_order.extract_passes(text))


def check(desc, doc, claimed, actual):
    if claimed == actual:
        return True, ('  通过  %s：文档 %s = 实测 %s' % (desc, claimed, actual)), None
    msg = '  超限  %s：文档 %s / 实测 %s（%s）' % (desc, claimed, actual, doc)
    return False, None, msg


def main(argv):
    show = '--print' in argv
    text = read(OVERVIEW)
    ok_n, fail = 0, 0
    details = []

    # 1. 现状 N cpp
    m = re.search(r'现状\s*(\d+)\s*cpp', text)
    if not m:
        fail += 1
        details.append('  ✗ 00-overview 里找不到「现状 N cpp」')
    else:
        ok, good, bad = check('cpp 文件数', '00-overview.md 现状 N cpp', int(m.group(1)), len(cpp_files()))
        ok_n += ok; fail += (not ok)
        details.append(good or bad)

    # 2. A/B 个 .cpp 已经 <=300 行
    m = re.search(r'(\d+)\s*/\s*(\d+)\s*个\s*\.cpp', text)
    files = cpp_files()
    if not m:
        fail += 1
        details.append('  ✗ 00-overview 里找不到「A/B 个 .cpp」')
    else:
        short = sum(1 for p in files if cpp_lines(p) <= 300)
        for desc, claimed, actual in (
                ('.cpp 总数', int(m.group(2)), len(files)),
                ('≤300 行的 .cpp 数', int(m.group(1)), short)):
            ok, good, bad = check(desc, '00-overview.md A/B 个 .cpp', claimed, actual)
            ok_n += ok; fail += (not ok)
            details.append(good or bad)

    # 3. N 个 pass
    matches = re.findall(r'(\d+)\s*个\s*pass', text)
    if not matches:
        fail += 1
        details.append('  ✗ 00-overview 里找不到「N 个 pass」')
    else:
        for claimed in matches:
            ok, good, bad = check('opt pass 注册点数', '00-overview.md N 个 pass',
                                  int(claimed), actual_pass_count())
            ok_n += ok; fail += (not ok)
            details.append(good or bad)

    # 4. typecheck.h 传递扇入：文档里必须出现当前实测值（P0-2 后 118）
    fanin = actual_fanin('typecheck/typecheck.h')
    fanin_lines = [ln for ln in text.splitlines()
                   if 'typecheck' in ln and ('扇入' in ln or 'TU' in ln)]
    if not fanin_lines:
        fail += 1
        details.append('  ✗ 00-overview 里找不到 typecheck.h 传递扇入行')
    else:
        found = any(str(fanin) in re.findall(r'\d+', ln) for ln in fanin_lines)
        if found:
            ok_n += 1
            details.append('  通过  typecheck.h 传递扇入：文档含实测值 %d' % fanin)
        else:
            fail += 1
            details.append('  超限  typecheck.h 传递扇入：文档行未出现实测值 %d（%s）'
                           % (fanin, fanin_lines[0].strip()[:80]))

    if fail:
        print('== 文档数字校验（docs/arch/00-overview.md）==')
        for line in details:
            print(line)
        print('结果：文档数字与仓库不一致（改结构后同步更新 docs/arch/00-overview.md 或数字口径）。')
        return 1
    if show:
        print('== 文档数字校验（docs/arch/00-overview.md）==')
        for line in details:
            print(line)
    print('结果：文档数字校验通过（%d 项）。' % ok_n)
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))