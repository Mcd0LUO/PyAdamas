#!/usr/bin/env python3
"""audit_dict_writes.py -- 解析 PYADAMAS_AUDIT_DICT_WRITES 日志（P2-2 S0）。

编译器侧开关（默认关，见 src/typecheck/dict_audit.h）：
  PYADAMAS_AUDIT_DICT_WRITES=1        事件写 stderr
  PYADAMAS_AUDIT_DICT_WRITES=<路径>   追加写文件（套件跨进程累积）

日志每行 13 列（TAB）：
  DICTAUDIT v1 pid seq phase act val unit origin cls imported ptr site
  phase=front/lower；act=write/read；write 的 val 是写前旧值。

本脚本回答 S0 的问题「lower 阶段的 needs_dict 写是否都是 front 已置位的重复」：
  * 严格判据（与 docs/arch/16-parallel-design.md §3 一致）：对每个 lower 写事件，
    查同一 (pid, ClassInfo*) 上是否有更早的 front 写；没有 -> 违例。
  * front 读若读到「只由 lower 置位的 true」也单独列出（串行可见性语义的证据）。

用法（--rebuild 必须：否则 modcache/progcache 命中会跳过 front/lower，日志为空）：
  # 单用例：stderr 直出
  PYADAMAS_AUDIT_DICT_WRITES=1 build/lead/pyadamas build --rebuild -o /tmp/t \
      tests/run/257_dynattr_cross.py 2> /tmp/dict.log
  python3 tools/audit_dict_writes.py /tmp/dict.log

  # 全套件：写文件（多进程 append）
  rm -f /tmp/dict.log
  PYADAMAS_AUDIT_DICT_WRITES=/tmp/dict.log bash tests/run_tests.sh build/lead build/lead/pyadamas
  python3 tools/audit_dict_writes.py /tmp/dict.log

退出码：0=PASS（本语料上 lower 写 ⊆ front 写），1=FAIL（有违例），
        2=INCONCLUSIVE（日志无事件/只有读）或用法错误。
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass, field
from pathlib import Path

TAG = "DICTAUDIT"
FMT = "v1"
NCOLS = 13

# Expected lower-phase write sites used to report which sites the corpus exercised.
LOWER_WRITE_SITES = [
    "lower:reflect:nonliteral-name",
    "lower:reflect:hasattr-missing",
    "lower:reflect:getattr-missing",
    "lower:reflect:setattr-missing",
    "lower:expr:attr-read-fallback",
    "lower:expr:attr-store-fallback",
]
FRONT_WRITE_SITES = [
    "tc:builtin:nonliteral-name",
    "tc:builtin:hasattr-missing",
    "tc:builtin:setattr-missing",
    "tc:builtin:getattr-default",
    "iface:decode",
]


@dataclass(frozen=True)
class Event:
    pid: int
    seq: int
    phase: str
    act: str
    val: int
    unit: str
    origin: str
    cls: str
    imported: int
    ptr: str
    site: str

    @property
    def is_write(self) -> bool:
        return self.act == "write"


@dataclass
class ObjState:
    pid: int
    ptr: str
    unit: str = ""
    origin: str = ""
    cls: str = ""
    imported: int = 0
    first_seq: int = 1 << 62
    front_writes: int = 0
    lower_writes: int = 0
    reads: int = 0
    # Strict invariant: no lower write before a front write on the same object.
    novel_lower: list = field(default_factory=list)
    novel_root: list = field(default_factory=list)
    # Monotonicity check: val=0 after a recorded write indicates corrupted/misgrouped logs.
    inconsistent: int = 0
    # Mechanism check: a read observed true without a prior front write.
    front_reads_after_lower: list = field(default_factory=list)
    lower_reads_after_lower: list = field(default_factory=list)


@dataclass
class Report:
    events: list
    malformed: int
    ignored: int
    processes: int
    objects: list
    verdict: str
    reason: str
    inconsistent: int = 0


def parse_lines(lines) -> tuple[list[Event], int, int]:
    events: list[Event] = []
    malformed = 0
    ignored = 0
    for raw in lines:
        line = raw.rstrip("\r\n")
        if not line:
            continue
        if not line.startswith(TAG + "\t"):
            ignored += 1
            continue
        cols = line.split("\t")
        if len(cols) != NCOLS or cols[0] != TAG or cols[1] != FMT:
            malformed += 1
            continue
        try:
            pid = int(cols[2])
            seq = int(cols[3])
            phase = cols[4]
            act = cols[5]
            val = int(cols[6])
            imported = int(cols[10])
        except ValueError:
            malformed += 1
            continue
        if phase not in ("front", "lower") or act not in ("write", "read") or val not in (0, 1):
            malformed += 1
            continue
        events.append(Event(pid=pid, seq=seq, phase=phase, act=act, val=val,
                             unit=cols[7], origin=cols[8], cls=cols[9],
                             imported=imported, ptr=cols[11], site=cols[12]))
    return events, malformed, ignored


def module_label(st: ObjState) -> str:
    if st.origin:
        return st.origin
    return Path(st.unit).stem if st.unit else "<unknown>"


def class_label(st: ObjState) -> str:
    if st.origin:
        return f"{st.origin}.{st.cls}"
    return f"{module_label(st)}:{st.cls}（本地类）"


def analyze(events: list[Event], malformed: int = 0, ignored: int = 0) -> Report:
    events.sort(key=lambda e: (e.pid, e.seq))
    objs: dict[tuple[int, str], ObjState] = {}
    for e in events:
        key = (e.pid, e.ptr)
        st = objs.get(key)
        if st is None:
            st = ObjState(pid=e.pid, ptr=e.ptr)
            objs[key] = st
        if st.first_seq > e.seq:
            st.first_seq = e.seq
            st.unit = e.unit
            st.origin = e.origin
            st.cls = e.cls
            st.imported = e.imported
        if e.is_write:
            had_write = st.front_writes + st.lower_writes > 0
            if e.val == 0 and had_write:
                st.inconsistent += 1  # monotonic invariant
            if e.phase == "front":
                st.front_writes += 1
            else:
                st.lower_writes += 1
                if e.val == 0 or st.front_writes == 0:
                    st.novel_lower.append(e)
                if e.val == 0:
                    st.novel_root.append(e)
        else:
            st.reads += 1
            if e.val == 1 and st.front_writes == 0:
                if e.phase == "front":
                    st.front_reads_after_lower.append(e)
                else:
                    st.lower_reads_after_lower.append(e)

    # Check whether any front write occurred in the process (all front writes run before lower once frozen).
    for st in objs.values():
        if st.front_writes > 0:
            st.lower_reads_after_lower.clear()

    obj_list = sorted(objs.values(), key=lambda s: (s.pid, s.first_seq))
    processes = len({st.pid for st in obj_list})
    inconsistent = sum(st.inconsistent for st in obj_list)
    novel = [ev for st in obj_list for ev in st.novel_lower]
    writes = sum(1 for e in events if e.is_write)
    lower_writes_total = sum(st.lower_writes for st in obj_list)
    if not events:
        verdict, reason = "INCONCLUSIVE", "日志里没有任何 DICTAUDIT 事件（语料未覆盖 needs_dict）"
    elif writes == 0:
        verdict, reason = "INCONCLUSIVE", "只有读事件、没有写事件，无法判定写点覆盖"
    elif lower_writes_total == 0:
        verdict, reason = ("INCONCLUSIVE",
                          "没有 lower 写事件（语料未触发 lower 写点），S0 前提无法验证")
    elif novel:
        verdict, reason = ("FAIL",
                          f"{len(novel)} 个 lower 写事件在其对象上没有前置 front 写"
                          "（S0 简化路径前提不成立）")
    else:
        verdict, reason = ("PASS",
                          f"{lower_writes_total} 个 lower 写事件全部"
                          "有同对象的更早 front 写（本语料上 lower 写 ⊆ front 写）")
    return Report(events=events, malformed=malformed, ignored=ignored,
                  processes=processes, objects=obj_list, verdict=verdict, reason=reason,
                  inconsistent=inconsistent)


def load(path: str) -> tuple[list[Event], int, int]:
    p = Path(path)
    if not p.exists():
        raise SystemExit(f"audit_dict_writes: 日志不存在: {path}")
    return parse_lines(p.read_text(encoding="utf-8", errors="replace").splitlines())


def _count_by(items, key) -> list[tuple[str, int]]:
    counts: dict[str, int] = {}
    for it in items:
        k = key(it)
        counts[k] = counts.get(k, 0) + 1
    return sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))


def print_report(rep: Report, log_path: str, max_detail: int) -> None:
    events = rep.events
    fw = sum(1 for e in events if e.is_write and e.phase == "front")
    lw = sum(1 for e in events if e.is_write and e.phase == "lower")
    fr = sum(1 for e in events if not e.is_write and e.phase == "front")
    lr = sum(1 for e in events if not e.is_write and e.phase == "lower")
    novel = [ev for st in rep.objects for ev in st.novel_lower]
    root = [ev for st in rep.objects for ev in st.novel_root]
    fr_read = [ev for st in rep.objects for ev in st.front_reads_after_lower]
    lr_read = [ev for st in rep.objects for ev in st.lower_reads_after_lower]
    print("== needs_dict 写/读审计（P2-2 S0）==")
    print(f"日志: {log_path}")
    print(f"事件: {len(events)}（front: write {fw} / read {fr}；lower: write {lw} / read {lr}）"
          f"；进程 {rep.processes} 个；坏行 {rep.malformed}；非审计行忽略 {rep.ignored}")
    objs_with_front = sum(1 for st in rep.objects if st.front_writes > 0)
    objs_lower_only = sum(1 for st in rep.objects if st.front_writes == 0 and st.lower_writes > 0)
    print(f"对象(ClassInfo*): {len(rep.objects)}（有 front 写 {objs_with_front} /"
          f" 仅 lower 写 {objs_lower_only}）")
    if rep.inconsistent:
        print(f"[警告] 日志内部不一致（val=0 出现在已有写之后）: {rep.inconsistent} 次；"
              "检查是否混入了旧日志/指针复用，或合并了不同编译器的日志")
    lower_site_counts = _count_by([e for e in events if e.is_write and e.phase == "lower"],
                                  lambda e: e.site)
    front_site_counts = _count_by([e for e in events if e.is_write and e.phase == "front"],
                                  lambda e: e.site)
    if lower_site_counts or front_site_counts:
        print()
        print("[写点覆盖] 静态已知写点（0=本次语料未触发，其行为不被本结论覆盖）:")
        lm = dict(lower_site_counts)
        for site in LOWER_WRITE_SITES + sorted(set(lm) - set(LOWER_WRITE_SITES)):
            print(f"  lower  {lm.get(site, 0):5d}  {site}")
        fm = dict(front_site_counts)
        for site in FRONT_WRITE_SITES + sorted(set(fm) - set(FRONT_WRITE_SITES)):
            print(f"  front  {fm.get(site, 0):5d}  {site}")
    if novel:
        print()
        print(f"[违例] lower 写且此前无 front 置位：{len(novel)} 个事件 /"
              f" {len({(st.pid, st.ptr) for st in rep.objects if st.novel_lower})} 个对象")
        print(f"  其中首次置位(root, val=0) {len(root)} 个；仅在 lower 链内重复 {len(novel) - len(root)} 个")
        print("  按模块:")
        for label, n in _count_by([(st, ev) for st in rep.objects for ev in st.novel_lower],
                                  lambda x: module_label(x[0])):
            print(f"    {n:5d}  {label}")
        print("  按类:")
        for label, n in _count_by([(st, ev) for st in rep.objects for ev in st.novel_lower],
                                  lambda x: class_label(x[0])):
            print(f"    {n:5d}  {label}")
        print("  按站点:")
        for site, n in _count_by(novel, lambda ev: ev.site):
            print(f"    {n:5d}  {site}")
        print(f"  明细（前 {min(max_detail, len(novel))} 条）:")
        for ev in novel[:max_detail]:
            st = next(s for s in rep.objects if s.pid == ev.pid and s.ptr == ev.ptr)
            print(f"    pid={ev.pid} seq={ev.seq} phase={ev.phase} val={ev.val}"
                  f" site={ev.site} unit={ev.unit} class={class_label(st)} ptr={ev.ptr}")
    elif lw > 0:
        print()
        print("[违例] 无（本语料上每个 lower 写事件都有同对象的更早 front 写）")
    else:
        print()
        print("[违例] 无法判定（日志里没有 lower 写事件）")
    if fr_read or lr_read:
        print()
        print("[机理证据] 读到仅由 lower 置位的 true（串行可见性语义的直接证据）:")
        print(f"  front 读: {len(fr_read)} 次 / {len({(e.pid, e.ptr) for e in fr_read})} 个对象")
        for label, n in _count_by([(st, ev) for st in rep.objects
                                   for ev in st.front_reads_after_lower],
                                  lambda x: class_label(x[0]))[:5]:
            print(f"    {n:5d}  {label}")
        print(f"  lower 读: {len(lr_read)} 次 / {len({(e.pid, e.ptr) for e in lr_read})} 个对象")
    print()
    print(f"VERDICT: {rep.verdict}")
    print(f"[结论] {rep.verdict}：{rep.reason}")
    if rep.verdict == "INCONCLUSIVE":
        print("  提示：用 --rebuild 编译含 setattr/getattr/hasattr/vars 的用例"
              "（如 tests/run/257_dynattr_cross.py、156_dynamic_attr.py）；"
              "套件跑法见本脚本文件头。")


def to_json(rep: Report, log_path: str) -> dict:
    events = rep.events
    novel = [ev for st in rep.objects for ev in st.novel_lower]
    by_class = {}
    by_module = {}
    by_site = {}
    lower_site_map = dict(_count_by(
        [e for e in events if e.is_write and e.phase == "lower"], lambda e: e.site))
    front_site_map = dict(_count_by(
        [e for e in events if e.is_write and e.phase == "front"], lambda e: e.site))
    for st in rep.objects:
        for ev in st.novel_lower:
            label = class_label(st)
            mod = module_label(st)
            by_class[label] = by_class.get(label, 0) + 1
            by_module[mod] = by_module.get(mod, 0) + 1
            by_site[ev.site] = by_site.get(ev.site, 0) + 1
    return {
        "log": log_path,
        "verdict": rep.verdict,
        "reason": rep.reason,
        "events": len(events),
        "malformed": rep.malformed,
        "ignored": rep.ignored,
        "inconsistent": rep.inconsistent,
        "processes": rep.processes,
        "objects": len(rep.objects),
        "writes": {
            "front": sum(1 for e in events if e.is_write and e.phase == "front"),
            "lower": sum(1 for e in events if e.is_write and e.phase == "lower"),
        },
        "reads": {
            "front": sum(1 for e in events if not e.is_write and e.phase == "front"),
            "lower": sum(1 for e in events if not e.is_write and e.phase == "lower"),
        },
        "novel_lower_events": len(novel),
        "novel_root_events": sum(len(st.novel_root) for st in rep.objects),
        "novel_lower_objects": len({(st.pid, st.ptr) for st in rep.objects if st.novel_lower}),
        "front_reads_after_lower": sum(len(st.front_reads_after_lower) for st in rep.objects),
        "lower_reads_after_lower": sum(len(st.lower_reads_after_lower) for st in rep.objects),
        "violations_by_class": dict(sorted(by_class.items(), key=lambda kv: (-kv[1], kv[0]))),
        "violations_by_module": dict(sorted(by_module.items(), key=lambda kv: (-kv[1], kv[0]))),
        "violations_by_site": dict(sorted(by_site.items(), key=lambda kv: (-kv[1], kv[0]))),
        "lower_write_sites": {s: lower_site_map.get(s, 0) for s in LOWER_WRITE_SITES},
        "front_write_sites": {s: front_site_map.get(s, 0) for s in FRONT_WRITE_SITES},
    }


def _line(pid, seq, phase, act, val, unit, origin, cls, imported, ptr, site):
    return "\t".join([TAG, FMT, str(pid), str(seq), phase, act, str(val), unit,
                      origin, cls, str(imported), ptr, site])


def selftest() -> int:
    def run(lines, malformed=0):
        ev, bad, ignored = parse_lines(lines)
        assert bad == malformed, (bad, malformed)
        return analyze(ev, bad, ignored)

    # PASS: front write before repeated lower write and read.
    r = run([
        _line(1, 1, "front", "write", 0, "a.py", "", "A", 0, "0x1", "tc:x"),
        _line(1, 2, "lower", "write", 1, "a.py", "", "A", 0, "0x1", "low:x"),
        _line(1, 3, "lower", "read", 1, "a.py", "", "A", 0, "0x1", "low:r"),
    ])
    assert r.verdict == "PASS", r.verdict
    # FAIL: lower performed initial write (val=0).
    r = run([_line(1, 1, "lower", "write", 0, "a.py", "", "A", 0, "0x1", "low:x")])
    assert r.verdict == "FAIL" and len(r.objects[0].novel_lower) == 1, r
    # FAIL: repeated lower write (val=1) with no front write.
    r = run([
        _line(1, 1, "lower", "write", 0, "a.py", "", "A", 0, "0x1", "low:x"),
        _line(1, 2, "lower", "write", 1, "a.py", "", "A", 0, "0x1", "low:y"),
    ])
    assert r.verdict == "FAIL" and len(r.objects[0].novel_lower) == 2, r
    # Distinct pids with the same ptr represent distinct objects.
    r = run([
        _line(1, 1, "lower", "write", 0, "a.py", "", "A", 0, "0x1", "low:x"),
        _line(2, 1, "front", "write", 0, "b.py", "", "B", 0, "0x1", "tc:x"),
    ])
    assert len(r.objects) == 2 and r.processes == 2, r
    # Ignore malformed or non-audit lines.
    r = run([
        "cdecl: warning: noise",
        _line(1, 1, "front", "write", 0, "a.py", "", "A", 0, "0x1", "tc:x"),
        _line(1, 2, "lower", "write", 1, "a.py", "", "A", 0, "0x1", "low:x"),
        TAG + "\tv1\tbroken",
    ], malformed=1)
    assert r.verdict == "PASS" and r.ignored == 1, r
    # Front read observing true written only by lower flags violation and mechanism.
    r = run([
        _line(1, 1, "lower", "write", 0, "a.py", "", "A", 0, "0x1", "low:x"),
        _line(1, 2, "front", "read", 1, "b.py", "", "A", 0, "0x1", "tc:r"),
    ])
    assert r.verdict == "FAIL" and len(r.objects[0].front_reads_after_lower) == 1, r
    # Empty log must report INCONCLUSIVE rather than PASS.
    assert run([]).verdict == "INCONCLUSIVE"
    # Front-only log with no lower writes must report INCONCLUSIVE.
    r = run([_line(1, 1, "front", "write", 0, "a.py", "", "A", 0, "0x1", "tc:x")])
    assert r.verdict == "INCONCLUSIVE", r.verdict
    print("selftest: OK（8 个用例）")
    return 0


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(
        description="解析 PYADAMAS_AUDIT_DICT_WRITES 日志，报告 lower 写且 front 未置位的违例")
    ap.add_argument("log", nargs="?", help="审计日志路径（compiler stderr 重定向或 env 指定的文件）")
    ap.add_argument("--json", action="store_true", help="输出 JSON 摘要")
    ap.add_argument("--max-detail", type=int, default=20, help="明细最多打印条数（默认 20）")
    ap.add_argument("--selftest", action="store_true", help="不读日志，跑内置自检")
    args = ap.parse_args(argv)
    if args.selftest:
        return selftest()
    if not args.log:
        ap.error("需要日志路径（或 --selftest）")
    events, malformed, ignored = load(args.log)
    rep = analyze(events, malformed, ignored)
    if args.json:
        json.dump(to_json(rep, args.log), sys.stdout, ensure_ascii=False, indent=2)
        sys.stdout.write("\n")
    else:
        print_report(rep, args.log, max(0, args.max_detail))
    return {"PASS": 0, "FAIL": 1}.get(rep.verdict, 2)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
