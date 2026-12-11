#!/usr/bin/env python3
# check_pass_order.py —— opt pass 顺序契约检查
#
# 契约两处，必须同时维护（本脚本 + 源码注释表）：
#   1. src/opt/opt.cpp 顶部的 PASS-ORDER-BEGIN/END 注释表（顺序理由、依赖前序、为什么重复）；
#   2. 本文件的 EXPECTED 列表（机器可读的唯一真相）。
#
# 检查内容：
#   * 源码里 opt_stats_run("name", ...) 的实际出现顺序 == EXPECTED；
#   * 顶部契约表的 pass 名序列 == EXPECTED（防止只改代码不改表，或反之）；
#   * 新增 pass 未登记 / 删除 pass / 顺序互换 都报错并 exit 1。
#
# 用法：
#   python3 tools/check_pass_order.py             # 闸门模式（tests/check_size.sh 调用）
#   python3 tools/check_pass_order.py --print     # 打印期望顺序（写文档时抄）
#   python3 tools/check_pass_order.py --file F    # 检查指定文件（调试用）
#   python3 tools/check_pass_order.py --selftest  # 自检：注入顺序错误必须报红，全绿 exit 0
#
# 口径：只解析 opt_stats_run 的注册点（25 个）；fold_dce 走 opt_stats_observe，
# 不在这 25 个里（首尾各一次，见 opt.cpp 注释「注 1」）。
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OPT_CPP = os.path.join(ROOT, 'src', 'opt', 'opt.cpp')

# O1/O2 pass 固定顺序（26 个 opt_stats_run；20 个不同变换）。
# 改这里 = 改契约：必须同步改 src/opt/opt.cpp 顶部契约表，并在提交信息里说明理由。
EXPECTED = [
    'inline#1',
    'rewrite_direct_calls',
    'inline#2',
    'tailr1',
    'self_unroll',
    'exc_direct',
    'licm',
    'forward_slot_loads#1',
    'unroll_const_loops',
    'forward_global_loads',
    'fuse_dict_bump',
    'fuse_dict_tryget',
    'if_convert_accumulators#1',
    'promote_globals_in_loops',
    'fuse_dict_tryget#2',
    'if_convert_accumulators#2',
    'version_bounds_function',
    'rotate_loops_function#1',
    'forward_slot_loads#2',
    'cse#1',
    'dedup_block_loads',
    'cse#2',
    'thread_jump_blocks',
    'version_bounds_affine',
    'loop_bound_bce',
    'rotate_loops_function#2',
    'rc_redundant_pairs',
    'parity_fuse',
    'rc_unknown_specialize',
    'rc_immortal_elide',
    'inline_tuple_load',
    'list_data_ptr',
    'and_chain',
    'arg_hoist',
]

REG_RE = re.compile(r'opt_stats_run\s*\(\s*"([^"]+)"')
TABLE_RE = re.compile(r'^\s*//\s*(\d+)\.?\s{2,}([^\s（(]+)', re.M)


def extract_passes(text):
    return REG_RE.findall(text)


def extract_table(text):
    m = re.search(r'PASS-ORDER-BEGIN(.*?)PASS-ORDER-END', text, re.S)
    if not m:
        return None
    names = [name for _num, name in TABLE_RE.findall(m.group(1))]
    return names


def compare(actual, expected):
    errors = []
    n = max(len(actual), len(expected))
    for i in range(n):
        if i >= len(actual):
            errors.append('第 %d 个 pass 缺失：期望 %s（实际列表提前结束）' % (i + 1, expected[i]))
            continue
        if i >= len(expected):
            errors.append('第 %d 个 pass 未登记：实际多出 %s（EXPECTED 只有 %d 个）' % (i + 1, actual[i], len(expected)))
            continue
        if actual[i] != expected[i]:
            errors.append('第 %d 个 pass 顺序不符：期望 %s，实际 %s' % (i + 1, expected[i], actual[i]))
    known = set(expected)
    for name in actual:
        if name not in known:
            errors.append('新增 pass 未登记：%s（必须同时登记到 EXPECTED 和 opt.cpp 契约表）' % name)
    return errors


def check_text(text, expected):
    errors = []
    actual = extract_passes(text)
    errors.extend(compare(actual, expected))
    table = extract_table(text)
    if table is None:
        errors.append('opt.cpp 里找不到 PASS-ORDER-BEGIN/END 契约表')
    else:
        errors.extend('契约表：' + e for e in compare(table, expected))
    return actual, errors


def print_expected():
    for i, name in enumerate(EXPECTED, 1):
        print('%2d  %s' % (i, name))
    print('共 %d 个注册点 / %d 个不同变换' % (len(EXPECTED), len({n.split('#')[0] for n in EXPECTED})))


def synth(names):
    body = '\n'.join('    opt_stats_run("%s", *f, [&] { f(); });' % n for n in names)
    return body


def selftest():
    cases = []

    def case(desc, actual_names, expect_fail, expected=EXPECTED, table=None):
        text = synth(actual_names)
        errors = compare(actual_names, expected)
        ok = (not expect_fail and not errors) or (expect_fail and bool(errors))
        cases.append((desc, ok, errors))

    case('基线顺序', list(EXPECTED), False)
    case('互换 inline#1/inline#2', ['inline#2', 'rewrite_direct_calls', 'inline#1'] + list(EXPECTED[3:]), True)
    case('删除最后一个 pass', list(EXPECTED[:-1]), True)
    case('尾部新增未登记 pass', list(EXPECTED) + ['brand_new_pass'], True)
    case('中间插入未登记 pass', list(EXPECTED[:12]) + ['oops_pass'] + list(EXPECTED[12:]), True)
    case('调整 LOOP_OPT 门控顺序', list(EXPECTED[:20]) + ['thread_jump_blocks', 'cse#2'] + list(EXPECTED[22:]), True)

    # 契约表漂移：表少一行也必须报红
    body = '\n'.join('//  %2d  %s  x  y' % (i + 1, n) for i, n in enumerate(EXPECTED[:-1]))
    table_text = '// PASS-ORDER-BEGIN\n' + body + '\n// PASS-ORDER-END\n'
    table = extract_table(table_text)
    errs = compare(table if table is not None else [], EXPECTED)
    cases.append(('契约表漂移（少一行）', bool(errs), errs))

    bad = 0
    for desc, ok, errs in cases:
        print(('  PASS  ' if ok else '  FAIL  ') + desc + ('' if ok else '（应有错误但比较通过/无错误）'))
        if not ok:
            bad += 1
    if bad:
        print('SELFTEST FAIL：%d/%d 用例未按预期报红/报绿' % (bad, len(cases)))
        return 1
    print('SELFTEST PASS：%d/%d（顺序互换、删除、新增未登记、门控改动、契约表漂移均能报红）' % (len(cases), len(cases)))
    return 0


def main(argv):
    if '--print' in argv:
        print_expected()
        return 0
    if '--selftest' in argv:
        return selftest()
    path = OPT_CPP
    if '--file' in argv:
        path = argv[argv.index('--file') + 1]
    try:
        text = open(path, encoding='utf-8', errors='replace').read()
    except OSError as exc:
        print('结果：读不到 %s（%s）' % (path, exc))
        return 1
    actual, errors = check_text(text, EXPECTED)
    if errors:
        print('== opt pass 顺序契约 ==')
        for err in errors:
            print('  ✗ ' + err)
        print('结果：pass 顺序契约失败（源码/契约表/EXPECTED 三者要一致；新增 pass 必须登记）。')
        return 1
    print('== opt pass 顺序契约 ==')
    print('  通过：%d 个 opt_stats_run / %d 个不同变换，顺序与契约表一致。'
          % (len(actual), len({n.split('#')[0] for n in actual})))
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
