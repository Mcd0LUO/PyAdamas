#!/usr/bin/env python3
# tools/netbench/ab.py —— 兼容壳：旧 A/B 脚本（写死 p17-netio worktree、不绑核、无门禁）
# 已被 gate.py 取代；保留此入口只做参数转发，避免旧文档/习惯命令失效。
#   ab.py <outdir> [--runs N] [--only kind] [--ms 1,8]  ==  gate.py --out <outdir> ...
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))


def main() -> int:
    if len(sys.argv) < 2 or sys.argv[1].startswith('-'):
        sys.stderr.write('用法: ab.py <outdir> [--runs N] [--only kind] [--ms 1,8]\n'
                         '（转发到 gate.py；完整口径见 gate.py -h）\n')
        return 2
    args = ['--out', sys.argv[1]] + sys.argv[2:]
    os.execv(sys.executable, [sys.executable, os.path.join(HERE, 'gate.py')] + args)
    return 1


if __name__ == '__main__':
    sys.exit(main())