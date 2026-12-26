#!/usr/bin/env python3
# tools/selfhost_fallback_matrix.py -- "self-hosted default + automatic fallback" coverage matrix / fallback drill / behavior parity probe
#
# Role: read-only analysis tool. Does not modify selfhost/ or src/runtime, does not build the
# reference compiler (caller builds it first). All artifacts go to --work (default
# build/r72-fallback, under the gitignored build/ dir).
#
# Three subcommands:
#   matrix   : enumerate tests/run/*.py; for each case:
#              1) whether the reference compiler `build -O2` accepts it (= fallback availability);
#              2) whether the self-hosted seed (reference -O2 output of L5) `--mode=canonical` accepts it;
#                 on rejection, classify the first error with the B-bucket rules in tools/selfhost_corpus_gaps.py;
#              3) when both sides produce runnable binaries, compare stdout+rc and use the embedded
#                 `# --- expect ---` output as a third-party oracle to flag correctness bug candidates (P0).
#              Writes matrix.json + matrix-summary.txt.
#   fallback : pick representative "reference accepts, pa rejects" samples from matrix.json (default 48,
#              stratified by bucket), run the automatic fallback driver in this script (try pa first;
#              reject/timeout/link failure -> reference), and verify the fallback output stdout+rc is
#              byte-identical to pure reference output. Writes fallback.json.
#   summary  : reprint the summary from matrix.json/fallback.json only.
#
# Definitions (see historical design notes):
#  - pa accepts = seed `--mode=canonical` exits 0 and cc link succeeds (= production canonical chain);
#  - reference accepts = reference `build -O2` exits 0;
#  - per-case compile switches mirror run_test_extra_env in tests/run_tests.sh (reads first 8 header lines);
#  - default run cwd is work/rundir (expected tests/run output does not depend on repo cwd);
#  - PYADAMAS_* are stripped from the inherited env and rebuilt only from per-case header switches, so the matrix is reproducible.
#
# Usage (run from repo root):
#   python3 tools/selfhost_fallback_matrix.py matrix [--seed P] [--rt-o P]
#       [--corpus tests/run] [--work build/r72-fallback] [--jobs 16] [--limit N]
#       [--run-timeout 20] [--compile-timeout 120] [--no-parity]
#   python3 tools/selfhost_fallback_matrix.py fallback [--work build/r72-fallback]
#       [--samples 48] [--jobs 8] [--seed P] [--rt-o P]
#   python3 tools/selfhost_fallback_matrix.py summary [--work build/r72-fallback]
#   (the reference-compiler path flag is accepted by matrix/fallback/bugs; see --help)
#
# Exit codes: 0 ok (matrix does not fail on pa rejects/parity diffs; diffs are data, not failure);
#             1 fallback samples mismatch; 2 environment/argument error.
import argparse
import hashlib
import json
import math
import select
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOLS = os.path.join(ROOT, 'tools')
NL = chr(10)
EXPECT_MARK = '# --- expect ---'

# Mirror of run_test_extra_env in tests/run_tests.sh (must match, otherwise matrix and suite diverge).
RUN_EXTRA_ENV = [
    ('type-tags', 'PYADAMAS_TYPE_TAGS', '1'),
    ('lang-gaps', 'PYADAMAS_LANG_GAPS', '1'),
    ('loop-opt', 'PYADAMAS_LOOP_OPT', '1'),
    ('bce', 'PYADAMAS_BCE', '1'),
    ('vdevirt', 'PYADAMAS_DEVIRT_VCALL', '1'),
    ('devirt-guard', 'PYADAMAS_DEVIRT_GUARD', '1'),
    ('inline-list', 'PYADAMAS_INLINE_LIST', '1'),
    ('list-suffix', 'PYADAMAS_LIST_SUFFIX', '1'),
    ('borrow', 'PYADAMAS_BORROW_OPT', '1'),
    ('vt-isolate', 'PYADAMAS_VT_ISOLATE', '1'),
    ('strict-contract', 'PYADAMAS_STRICT_CONTRACT', '1'),
]

LANG = threading.RLock()  # say() is reentrant (tasks print while holding the lock)


def say(text=''):
    with LANG:
        sys.stdout.write(str(text) + NL)
        sys.stdout.flush()


def sha16(data):
    return hashlib.sha256(data).hexdigest()[:16]


def sha16_file(path):
    h = hashlib.sha256()
    try:
        with open(path, 'rb') as f:
            for chunk in iter(lambda: f.read(1 << 20), b''):
                h.update(chunk)
    except OSError:
        return ''
    return h.hexdigest()[:16]


def read_text(path):
    with open(path, 'r', encoding='utf-8', errors='surrogateescape') as f:
        return f.read()


def write_text(path, text):
    d = os.path.dirname(path)
    if d:
        os.makedirs(d, exist_ok=True)
    with open(path, 'w', encoding='utf-8', errors='surrogateescape') as f:
        f.write(text)


def first_line(text, limit=220):
    for ln in text.split(NL):
        if ln.strip():
            return ln.strip()[:limit]
    return ''


def last_line(text, limit=220):
    lines = [ln.strip() for ln in text.split(NL) if ln.strip()]
    return lines[-1][:limit] if lines else ''


def err_summary(text):
    'First line + last line (for tracebacks the first line is Traceback and the last line is the cause).'
    return dict(head=first_line(text), tail=last_line(text),
                traceback=text.lstrip().startswith('Traceback'))


# ---------------------------------------------------------------- env / case switches
def base_env():
    'Strip inherited PYADAMAS_*; keep only a fixed base env (matrix reproducibility).'
    env = dict((k, v) for (k, v) in os.environ.items() if not k.startswith('PYADAMAS_'))
    env['LC_ALL'] = 'C'
    return env


def case_env(src):
    'Mirror tests/run_tests.sh run_test_extra_env: read first 8 header lines, return per-case PYADAMAS_*.'
    head = NL.join(read_text(src).split(NL)[:8])
    out = {}
    flags = []
    for tag, key, val in RUN_EXTRA_ENV:
        if ('# pyadamas: ' + tag) in head:
            out[key] = val
            flags.append(tag)
    return out, flags


def expected_stdout(src):
    'Extract lines after `# --- expect ---` as tests/run_tests.sh does (strip leading # or # plus space).'
    lines = read_text(src).split(NL)
    idx = -1
    for i, ln in enumerate(lines):
        if ln == EXPECT_MARK:
            idx = i
            break
    if idx < 0:
        return None
    body = lines[idx + 1:]
    out = []
    for ln in body:
        out.append(re.sub(r'^# ?', '', ln))
    return NL.join(out)


# ---------------------------------------------------------------- process wrappers
def _kill_tree_win(pid):
    'On Windows terminate the process tree (gcc/cc1/as etc.) so leftover processes do not lock intermediate files.'
    try:
        subprocess.run(['taskkill', '/PID', str(pid), '/T', '/F'],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        pass


def run_cmd(argv, timeout, cwd, env, stdout_path=None):
    'Run short compiler-like commands: return (rc, stdout_bytes, stderr_text, ms, timed_out). Kill the process group on timeout.'
    t0 = time.perf_counter()
    timed = False
    out = b''
    err = ''
    rc = 125
    fo = None
    if stdout_path is not None:
        fo = open(stdout_path, 'wb')
    try:
        p = subprocess.Popen(argv, stdout=(fo if fo is not None else subprocess.PIPE),
                             stderr=subprocess.PIPE, cwd=cwd, env=env,
                             start_new_session=True)
        try:
            o, e = p.communicate(timeout=timeout)
            out = o if o is not None else b''
            err = e.decode('utf-8', 'replace') if e else ''
            rc = p.returncode
        except subprocess.TimeoutExpired:
            timed = True
            if os.name == 'nt':
                _kill_tree_win(p.pid)
            else:
                try:
                    os.killpg(p.pid, signal.SIGKILL)
                except OSError:
                    pass
            try:
                p.communicate(timeout=10)
            except subprocess.TimeoutExpired:
                pass
            rc = 124
            err = 'timeout'
    except OSError as e:
        rc, err = 127, str(e)
    finally:
        if fo is not None:
            fo.close()
    ms = int((time.perf_counter() - t0) * 1000.0)
    return rc, out, err, ms, timed


PRLIMIT = shutil.which("prlimit")


def wait_program(proc, timeout):
    """Wait for the child itself, not stdout EOF or a backoff timer."""
    if timeout is None or not hasattr(os, "pidfd_open"):
        return proc.wait(timeout=timeout)
    deadline = time.monotonic() + timeout
    try:
        fd = os.pidfd_open(proc.pid)
        try:
            watcher = select.poll()
            watcher.register(fd, select.POLLIN)
            watcher.poll(max(0, math.ceil(1000 * (deadline - time.monotonic()))))
        finally:
            os.close(fd)
    except OSError:
        # Older kernels, container restrictions or descriptor pressure.
        pass
    return proc.wait(timeout=max(0, deadline - time.monotonic()))


def run_prog(binary, cwd, env, timeout, cap_mb=16, *, merge_stderr=False):
    'Separate streams by default; fixed-expectation tests may merge in 2>&1 order like run_tests.sh.'
    os.makedirs(cwd, exist_ok=True)
    # One exec wrapper instead of the shell + timeout + a separate status file.
    # Set RLIMIT_FSIZE in the child only. preexec_fn is unsafe with a thread pool.
    cap = int(cap_mb) * 1024 * 1024
    if os.name == 'nt':
        # Windows has no RLIMIT_FSIZE/prlimit; redirect to temp files to avoid pipe blocking,
        # truncate to cap on read, and report clipped via len(out) >= cap below.
        args = [str(binary)]
    elif PRLIMIT:
        args = [PRLIMIT, f"--fsize={cap}:{cap}", "--", binary]
    else:
        args = ["bash", "-c", 'ulimit -f "$1" && exec "$2"', "--", str(cap // 1024), binary]
    t0 = time.perf_counter()
    timed = False
    try:
        with tempfile.TemporaryFile(dir=cwd) as stdout, tempfile.TemporaryFile(dir=cwd) as stderr:
            with subprocess.Popen(args, cwd=cwd, env=env, stdout=stdout, start_new_session=True,
                                  stderr=subprocess.STDOUT if merge_stderr else stderr) as proc:
                try:
                    rc = wait_program(proc, timeout)
                    if os.name != 'nt' and rc < 0:
                        rc = 128 - rc
                except subprocess.TimeoutExpired:
                    timed = True
                    if os.name == 'nt':
                        _kill_tree_win(proc.pid)
                    else:
                        try:
                            os.killpg(proc.pid, signal.SIGKILL)
                        except ProcessLookupError:
                            pass
                    proc.wait()
                    rc = 124
            stdout.seek(0)
            stderr.seek(0)
            out = stdout.read(cap)
            err = stderr.read(16384).decode("utf-8", "replace")[:4096]
    except OSError as exc:
        rc, out, err = 127, b"", str(exc)
    ms = int((time.perf_counter() - t0) * 1000.0)
    return rc, out, err, ms, len(out) >= cap, timed


def run_text_list(argv, timeout=30):
    try:
        p = subprocess.run(argv, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=timeout)
        return p.stdout.decode('utf-8', 'replace').strip().split(NL)[0]
    except (OSError, subprocess.TimeoutExpired):
        return ''


# ---------------------------------------------------------------- bucket classification
def load_buckets():
    'Reuse the B-bucket rules from tools/selfhost_corpus_gaps.py (single source, avoids two rule sets).'
    if TOOLS not in sys.path:
        sys.path.insert(0, TOOLS)
    try:
        import selfhost_corpus_gaps as gaps
    except (ImportError, SyntaxError):
        return None, None
    return gaps, dict((b['id'], b['title']) for b in gaps.BUCKETS)


def classify(gaps, err_text):
    if gaps is None:
        return 'BXX', ''
    first = first_line(err_text)
    detail = gaps.strip_pc_prefix(first)
    try:
        bucket, _detail = gaps.classify_detail(first, {})
    except Exception:
        bucket = 'B99'
    return bucket, detail


# ---------------------------------------------------------------- matrix
def case_files(corpus):
    return sorted(os.path.join(corpus, n) for n in os.listdir(corpus) if n.endswith('.py'))


def scan_one(job):
    cfg, name, src = job
    stage0 = cfg['stage0']
    seed = cfg['seed']
    rt_o = cfg['rt_o']
    work = cfg['work']
    cdir = os.path.join(work, 'cases', name)
    os.makedirs(cdir, exist_ok=True)
    env = dict(cfg['base_env'])
    cenv, flags = case_env(src)
    env.update(cenv)
    rec = dict(file=name, flags=flags,
               stage0=dict(build_rc=None, build_err='', build_ms=0),
               pa=dict(bucket='', detail='', canon_rc=None, canon_err='', canon_ms=0,
                       link_rc=None, link_err=''),
               run=dict(s0=None, pa=None, parity=None),
               p0_candidate=False)
    s0_bin = os.path.join(cdir, 's0.bin')
    pa_s = os.path.join(cdir, 'pa.s')
    pa_bin = os.path.join(cdir, 'pa.bin')

    # 1) whether the reference compiler accepts (fallback availability)
    rc, _out, err, ms, timed = run_cmd([stage0, 'build', '-O2', '-o', s0_bin, src],
                                       cfg['compile_timeout'], ROOT, env)
    rec['stage0'].update(build_rc=rc, build_ms=ms, build_err='' if rc == 0 else first_line(err),
                         build_timed_out=timed)
    s0_ok = (rc == 0 and os.path.isfile(s0_bin))

    # 2) whether the self-hosted seed canonical accepts
    rc, _out, err, ms, timed = run_cmd([seed, src, pa_s, '--mode=canonical'] + cfg.get('pa_extra', []),
                                       cfg['compile_timeout'], ROOT, env)
    rec['pa'].update(canon_rc=rc, canon_ms=ms, canon_timed_out=timed,
                     canon_err='' if rc == 0 else (first_line(err) + ' | ' + last_line(err))[:500])
    bucket, detail = classify(cfg['gaps'], err) if rc != 0 else ('', '')
    rec['pa']['bucket'] = bucket
    rec['pa']['detail'] = detail

    pa_bin_ok = False
    link_rc = None
    if rc == 0 and cfg['parity']:
        link_rc, _o2, lerr, _ms2, _t2 = run_cmd(
            ['cc', '-O0', '-o', pa_bin, pa_s, rt_o, '-lm', '-lpthread', '-ldl'],
            cfg['compile_timeout'], ROOT, env)
        rec['pa']['link_rc'] = link_rc
        rec['pa']['link_err'] = '' if link_rc == 0 else first_line(lerr)
        if link_rc != 0:
            low = lerr
            rec['pa']['link_kind'] = ('module_symbols' if ('undefined reference to `pyadamas$' in low
                                      or 'undefined reference to ' in low) else 'other')
        pa_bin_ok = (link_rc == 0 and os.path.isfile(pa_bin))
    elif rc == 0:
        pa_bin_ok = True  # --no-parity: accepts = canonical rc0 (no link, no run)

    # 3) behavior parity (only when both sides run; oracle = embedded expect)
    exp = expected_stdout(src)
    rec['run']['s0'] = None
    rec['run']['pa'] = None
    s0_out = b''
    pa_out = b''
    if cfg['parity'] and s0_ok:
        rrc, s0_out, _rerr, rms, trunc, rtimed = run_prog(
            s0_bin, cfg['rundir'], env, cfg['run_timeout'])
        rec['run']['s0'] = dict(rc=rrc, out_sha=sha16(s0_out), out_len=len(s0_out),
                                exp_ok=(exp is not None and s0_out == exp.encode('utf-8', 'surrogateescape')),
                                truncated=trunc, timed_out=rtimed, run_ms=rms)
    if cfg['parity'] and pa_bin_ok:
        rrc, pa_out, _rerr, rms, trunc, rtimed = run_prog(
            pa_bin, cfg['rundir'], env, cfg['run_timeout'])
        rec['run']['pa'] = dict(rc=rrc, out_sha=sha16(pa_out), out_len=len(pa_out),
                                exp_ok=(exp is not None and pa_out == exp.encode('utf-8', 'surrogateescape')),
                                truncated=trunc, timed_out=rtimed, run_ms=rms)
    if rec['run']['s0'] is not None and rec['run']['pa'] is not None:
        a = rec['run']['s0']
        b = rec['run']['pa']
        same = (a['out_sha'] == b['out_sha'] and a['out_len'] == b['out_len'] and a['rc'] == b['rc'])
        rec['run']['parity'] = dict(stdout_same=(a['out_sha'] == b['out_sha'] and a['out_len'] == b['out_len']),
                                    rc_same=(a['rc'] == b['rc']), same=same)
        if not same and a['exp_ok']:
            rec['p0_candidate'] = True
            # Keep both stdouts and first-diff-line evidence for manual minimization
            try:
                with open(os.path.join(cdir, 's0.stdout'), 'wb') as fs:
                    fs.write(s0_out)
                with open(os.path.join(cdir, 'pa.stdout'), 'wb') as fp:
                    fp.write(pa_out)
                la = s0_out.decode('utf-8', 'replace').split(NL)
                lb = pa_out.decode('utf-8', 'replace').split(NL)
                i = 0
                while i < len(la) and i < len(lb) and la[i] == lb[i]:
                    i += 1
                rec['run']['first_diff'] = dict(
                    line=i + 1,
                    s0=(la[i] if i < len(la) else '<eof>')[:200],
                    pa=(lb[i] if i < len(lb) else '<eof>')[:200])
            except OSError:
                pass

    # Status classification
    if not s0_ok:
        rec['status'] = 'stage0_reject'
    elif rc != 0:
        rec['status'] = 'pa_reject'
    elif not pa_bin_ok:
        rec['status'] = 'pa_link_fail'
    elif rec['p0_candidate']:
        rec['status'] = 'p0_candidate'
    else:
        rec['status'] = 'pa_ok'

    # Keep only diff evidence; delete binaries/assembly otherwise to save disk.
    keep = rec['p0_candidate'] or rec['status'] in ('pa_link_fail', 'stage0_reject')
    for p in (s0_bin, pa_s, pa_bin):
        if not keep:
            try:
                os.remove(p)
            except OSError:
                pass
    if not keep:
        try:
            os.rmdir(cdir)
        except OSError:
            pass
    return rec


def build_meta(cfg):
    meta = dict(
        generated_at=time.strftime('%Y-%m-%dT%H:%M:%S%z'),
        root=ROOT,
        git_head=run_text_list(['git', '-C', ROOT, 'rev-parse', 'HEAD']),
        git_branch=run_text_list(['git', '-C', ROOT, 'rev-parse', '--abbrev-ref', 'HEAD']),
        stage0=os.path.abspath(cfg['stage0']),
        stage0_version=run_text_list([cfg['stage0'], '--version']),
        stage0_sha16=sha16_file(cfg['stage0']),
        stage0_size=os.path.getsize(cfg['stage0']) if os.path.isfile(cfg['stage0']) else 0,
        seed=os.path.abspath(cfg['seed']),
        seed_sha16=sha16_file(cfg['seed']),
        seed_size=os.path.getsize(cfg['seed']) if os.path.isfile(cfg['seed']) else 0,
        rt_o=os.path.abspath(cfg['rt_o']),
        rt_o_sha16=sha16_file(cfg['rt_o']),
        cc=run_text_list(['cc', '--version']),
        as_ver=run_text_list(['as', '--version']),
        uname=run_text_list(['uname', '-srm']),
        nproc=os.cpu_count(),
        loadavg=open('/proc/loadavg').read().strip() if os.path.isfile('/proc/loadavg') else '',
        corpus=os.path.abspath(cfg['corpus']),
        jobs=cfg['jobs'],
        run_timeout=cfg['run_timeout'],
        compile_timeout=cfg['compile_timeout'],
        env_policy='base env 剥离 PYADAMAS_*；用例级开关镜像 tests/run_tests.sh run_test_extra_env（文件头 8 行）',
        accept_def='C++ 接受=stage0 build -O2 rc0；pa 接受=seed --mode=canonical rc0，可运行=再 cc 链接成功',
        pa_extra=list(cfg.get('pa_extra', [])),
        run_cwd=cfg['rundir'],
    )
    man = os.path.join(os.path.dirname(os.path.abspath(cfg['seed'])), 'manifest.json')
    if os.path.isfile(man):
        try:
            meta['seed_manifest'] = json.loads(read_text(man))
        except ValueError:
            pass
    return meta


def summarize(cases, bucket_titles):
    total = len(cases)
    s0_ok = [c for c in cases if c['status'] != 'stage0_reject']
    s0_rej = [c for c in cases if c['status'] == 'stage0_reject']
    pa_rej = [c for c in s0_ok if c['status'] == 'pa_reject']
    link_fail = [c for c in s0_ok if c['status'] == 'pa_link_fail']
    link_module = [c for c in link_fail if c['pa'].get('link_kind') == 'module_symbols']
    p0 = [c for c in cases if c['p0_candidate']]
    pa_ok = [c for c in s0_ok if c['status'] in ('pa_ok', 'p0_candidate')]
    parity_same = [c for c in pa_ok if c['run']['parity'] and c['run']['parity']['same']]
    parity_diff = [c for c in pa_ok if c['run']['parity'] and not c['run']['parity']['same']]
    s0_exp_bad = [c for c in cases if c['run']['s0'] and not c['run']['s0']['exp_ok']]
    buckets = {}
    for c in pa_rej:
        b = c['pa']['bucket'] or 'BXX'
        buckets[b] = buckets.get(b, 0) + 1
    bucket_rows = []
    for b in sorted(buckets, key=lambda k: (-buckets[k], k)):
        files = [c['file'] for c in pa_rej if (c['pa']['bucket'] or 'BXX') == b]
        bucket_rows.append(dict(bucket=b, title=bucket_titles.get(b, b), count=buckets[b], files=files))
    ret = dict(
        total=total,
        stage0_accept=len(s0_ok),
        stage0_reject=len(s0_rej),
        pa_accept=len(pa_ok),
        pa_reject=len(pa_rej),
        pa_link_fail=len(link_fail),
        pa_link_fail_module_symbols=len(link_module),
        pa_accept_rate=(round(100.0 * len(pa_ok) / len(s0_ok), 2) if s0_ok else 0.0),
        buckets=bucket_rows,
        bucket_count=len(bucket_rows),
        parity_same=len(parity_same),
        parity_diff=len(parity_diff),
        p0_candidates=len(p0),
        p0_files=[c['file'] for c in p0],
        s0_exp_ok=False if s0_exp_bad else True,
        s0_exp_bad_files=[c['file'] for c in s0_exp_bad],
        stage0_reject_files=[c['file'] for c in s0_rej],
        pa_link_fail_files=[c['file'] for c in link_fail],
    )
    return ret


def print_summary(summary, bucket_titles, emit=None):
    emit = emit or say
    emit('矩阵口径：total=%d；C++ stage0 接受 %d，拒绝 %d；pa 接受 %d (%.2f%% of C++)，拒绝 %d，链接失败 %d'
         % (summary['total'], summary['stage0_accept'], summary['stage0_reject'],
            summary['pa_accept'], summary['pa_accept_rate'], summary['pa_reject'],
            summary['pa_link_fail']))
    emit('行为对拍：pa_ok=%d，stdout+rc 相同 %d，不同 %d（P0 候选 %d）'
         % (summary['pa_accept'], summary['parity_same'], summary['parity_diff'],
            summary['p0_candidates']))
    if summary['stage0_reject']:
        emit('  ! C++ stage0 拒绝（矩阵外）：' + ', '.join(summary['stage0_reject_files'][:10]))
    if summary['pa_link_fail']:
        emit('  ! pa 编译成功但链接失败：%d（其中缺模块符号 %d）：%s'
             % (summary['pa_link_fail'], summary['pa_link_fail_module_symbols'],
                ', '.join(summary['pa_link_fail_files'][:10])))
    if not summary['s0_exp_ok']:
        emit('  ! C++ 产物输出与用例 expect 不符（口径告警）：'
             + ', '.join(summary['s0_exp_bad_files'][:10]))
    if summary['p0_candidates']:
        emit('  ! P0 行为差异候选（pa 接受但 stdout/rc 与 C++ 不同，且 C++ 与 expect 一致）：')
        for name in summary['p0_files']:
            emit('      ' + name)
    emit('B 桶（pa 拒绝，按用例数降序）：')
    for row in summary['buckets']:
        emit('  %-4s %5d  %s' % (row['bucket'], row['count'], row['title']))


def cmd_matrix(args):
    gaps, bucket_titles = load_buckets()
    if gaps is None:
        say('[warn] tools/selfhost_corpus_gaps.py 不可导入，桶归类降级为 BXX')
        bucket_titles = {}
    cfg = dict(
        stage0=os.path.abspath(args.stage0),
        seed=os.path.abspath(args.seed),
        rt_o=os.path.abspath(args.rt_o),
        corpus=os.path.abspath(args.corpus),
        work=os.path.abspath(args.work),
        jobs=args.jobs,
        run_timeout=args.run_timeout,
        compile_timeout=args.compile_timeout,
        base_env=base_env(),
        gaps=gaps,
        parity=not args.no_parity,
        verbose=args.verbose,
        pa_extra=(args.pa_extra.split() if args.pa_extra else []),
    )
    for key, label in (('stage0', 'stage0'), ('seed', 'seed'), ('rt_o', 'rt.o')):
        if not os.path.isfile(cfg[key]):
            say('matrix: ' + label + ' 不存在: ' + cfg[key])
            return 2
    cfg['rundir'] = os.path.join(cfg['work'], 'rundir')
    os.makedirs(cfg['rundir'], exist_ok=True)
    files = case_files(cfg['corpus'])
    if args.limit:
        files = files[:args.limit]
    say('[matrix] corpus=%s files=%d jobs=%d stage0=%s seed=%s'
        % (cfg['corpus'], len(files), cfg['jobs'], cfg['stage0'], cfg['seed']))
    t0 = time.perf_counter()
    recs = []
    done = [0]
    def task(job):
        rec = scan_one(job)
        with LANG:
            done[0] += 1
            if cfg['verbose'] or done[0] % 50 == 0 or done[0] == len(files):
                say('[matrix] %d/%d %-40s %-14s s0=%dms pa=%dms (%.1fs)'
                    % (done[0], len(files), rec['file'], rec['status'],
                       rec['stage0']['build_ms'], rec['pa']['canon_ms'],
                       time.perf_counter() - t0))
        return rec
    jobs = [(cfg, os.path.basename(f), f) for f in files]
    with ThreadPoolExecutor(max_workers=cfg['jobs']) as ex:
        recs = list(ex.map(task, jobs))
    recs.sort(key=lambda r: r['file'])
    summary = summarize(recs, bucket_titles)
    meta = build_meta(cfg)
    meta['elapsed_s'] = round(time.perf_counter() - t0, 1)
    out = dict(meta=meta, summary=summary, bucket_titles=bucket_titles, cases=recs)
    os.makedirs(cfg['work'], exist_ok=True)
    json_path = os.path.join(cfg['work'], 'matrix.json')
    write_text(json_path, json.dumps(out, ensure_ascii=False, indent=1) + NL)
    buf = []
    def cap(text=''):
        buf.append(str(text))
    print_summary(summary, bucket_titles, emit=cap)
    write_text(os.path.join(cfg['work'], 'matrix-summary.txt'), NL.join(buf) + NL)
    for line in buf:
        say(line)
    say('[matrix] 产物：' + json_path)
    say('[matrix] 墙钟：%.1fs' % (time.perf_counter() - t0))
    return 0


# ---------------------------------------------------------------- fallback drill
def pick_samples(matrix, want):
    'Pick "reference accepts, pa rejects" samples stratified by bucket: one per bucket first, then round-robin to fill for coverage.'
    pool = [c for c in matrix['cases']
            if c['status'] == 'pa_reject']
    by_bucket = {}
    for c in pool:
        by_bucket.setdefault(c['pa']['bucket'] or 'BXX', []).append(c)
    order = sorted(by_bucket, key=lambda k: (-len(by_bucket[k]), k))
    for b in order:
        by_bucket[b].sort(key=lambda c: c['file'])
    picked = []
    seen = set()
    for b in order:
        c = by_bucket[b][0]
        picked.append(c)
        seen.add(c['file'])
    idx = 1
    while len(picked) < want and idx < 100:
        progressed = False
        for b in order:
            if len(by_bucket[b]) <= idx:
                continue
            c = by_bucket[b][idx]
            picked.append(c)
            seen.add(c['file'])
            progressed = True
            if len(picked) >= want:
                break
        if not progressed:
            break
        idx += 1
    return picked[:want]


def pick_link_samples(matrix, want):
    'Pick "reference accepts, pa canonical accepts but link fails" samples (fallback trigger must be at link time).'
    pool = sorted([c for c in matrix['cases'] if c['status'] == 'pa_link_fail'],
                  key=lambda c: c['file'])
    return pool[:want]


def fallback_driver(cfg, name, src, work, keep=False):
    'Automatic fallback driver (production semantics): try pa canonical+link first; any failure/timeout -> fall back to reference build.'
    d = os.path.join(work, 'fallback', name)
    shutil.rmtree(d, ignore_errors=True)
    os.makedirs(d, exist_ok=True)
    env = dict(cfg['base_env'])
    cenv, _flags = case_env(src)
    env.update(cenv)
    rec = dict(file=name, used='', trigger='', pa_canon_rc=None, pa_canon_ms=0,
               pa_link_rc=None, link_attempted=False, fallback_build_ms=0,
               wasted_ms=0, pure_build_ms=0, pure_rc=None, fb_rc=None,
               stdout_same=False, rc_same=False, bin_sha_same=False, err='')
    pa_s = os.path.join(d, 'pa.s')
    pa_bin = os.path.join(d, 'pa.bin')
    # 1) pa attempt
    rc, _o, err, ms, timed = run_cmd([cfg['seed'], src, pa_s, '--mode=canonical'],
                                     cfg['compile_timeout'], ROOT, env)
    rec['pa_canon_rc'] = rc
    rec['pa_canon_ms'] = ms
    rec['wasted_ms'] += ms
    if timed:
        rec['trigger'] = 'pa_timeout'
    elif rc != 0:
        rec['trigger'] = 'pa_reject'
    else:
        lrc, _o2, lerr, lms, _lt = run_cmd(
            ['cc', '-O0', '-o', pa_bin, pa_s, cfg['rt_o'], '-lm', '-lpthread', '-ldl'],
            cfg['compile_timeout'], ROOT, env)
        rec['link_attempted'] = True
        rec['pa_link_rc'] = lrc
        rec['wasted_ms'] += lms
        if lrc != 0:
            rec['trigger'] = 'pa_link_fail'
    # 2) fallback (or use pa directly when it succeeds -- but samples are all pa_reject, so fallback is normal)
    fb_bin = os.path.join(d, 'fb.bin')
    if rec['trigger'] == '':
        rec['used'] = 'pa'
        fb_bin = pa_bin
    else:
        rec['used'] = 'stage0'
        if os.path.exists(fb_bin):
            os.remove(fb_bin)
        rc2, _o3, err2, ms2, timed2 = run_cmd([cfg['stage0'], 'build', '-O2', '-o', fb_bin, src],
                                              cfg['compile_timeout'], ROOT, env)
        rec['fallback_build_ms'] = ms2
        if rc2 != 0 or not os.path.isfile(fb_bin):
            rec['err'] = 'fallback stage0 build failed: ' + first_line(err2)
            rec['trigger'] = 'fallback_build_fail'
            return rec
    # 3) pure reference output (separate dir/binary path to avoid sharing artifacts)
    pure_dir = os.path.join(d, 'pure')
    os.makedirs(pure_dir, exist_ok=True)
    pure_bin = os.path.join(pure_dir, 'pure.bin')
    rc3, _o4, err3, ms3, _t3 = run_cmd([cfg['stage0'], 'build', '-O2', '-o', pure_bin, src],
                                       cfg['compile_timeout'], ROOT, env)
    rec['pure_build_ms'] = ms3
    if rc3 != 0 or not os.path.isfile(pure_bin):
        rec['err'] = 'pure stage0 build failed: ' + first_line(err3)
        return rec
    # 4) run both sides and compare stdout+rc byte-for-byte
    r1, o1, e1, _m1, t1, _ = run_prog(pure_bin, os.path.join(d, 'run-pure'), env, cfg['run_timeout'])
    r2, o2, e2, _m2, t2, _ = run_prog(fb_bin, os.path.join(d, 'run-fb'), env, cfg['run_timeout'])
    rec['pure_rc'] = r1
    rec['fb_rc'] = r2
    rec['pure_timed_out'] = t1
    rec['fb_timed_out'] = t2
    rec['stdout_same'] = (o1 == o2)
    rec['rc_same'] = (r1 == r2)
    rec['bin_sha_same'] = (sha16_file(pure_bin) == sha16_file(fb_bin))
    if not rec['stdout_same']:
        rec['stdout_diff'] = dict(pure_len=len(o1), fb_len=len(o2),
                                  pure_sha=sha16(o1), fb_sha=sha16(o2))
    # Keep evidence only when outputs differ
    ok = rec['stdout_same'] and rec['rc_same'] and rec['used'] == 'stage0'
    if ok and not keep:
        shutil.rmtree(d, ignore_errors=True)
    else:
        rec['artifacts'] = d
    rec['pass'] = ok
    return rec


def cmd_fallback(args):
    work = os.path.abspath(args.work)
    mpath = os.path.join(work, 'matrix.json')
    if not os.path.isfile(mpath):
        say('fallback: 缺 matrix.json，先跑 matrix: ' + mpath)
        return 2
    matrix = json.loads(read_text(mpath))
    stage0 = os.path.abspath(args.stage0 or matrix['meta']['stage0'])
    seed = os.path.abspath(args.seed or matrix['meta']['seed'])
    rt_o = os.path.abspath(args.rt_o or matrix['meta']['rt_o'])
    for key, label in (('stage0', stage0), ('seed', seed), ('rt_o', rt_o)):
        pass
    cfg = dict(stage0=stage0, seed=seed, rt_o=rt_o, work=work,
               run_timeout=args.run_timeout, compile_timeout=args.compile_timeout,
               base_env=base_env())
    for p, label in ((stage0, 'stage0'), (seed, 'seed'), (rt_o, 'rt.o')):
        if not os.path.isfile(p):
            say('fallback: ' + label + ' 不存在: ' + p)
            return 2
    corpus_dir = os.path.abspath(args.corpus)
    if not os.path.isdir(corpus_dir) and matrix['meta'].get('corpus'):
        corpus_dir = matrix['meta']['corpus']
    samples = [(c, 'reject') for c in pick_samples(matrix, args.samples)]
    if len(samples) < args.samples:
        say('[fallback] 注意：可用 reject 样本 %d < 目标 %d' % (len(samples), args.samples))
    link_samples = [(c, 'link_fail') for c in pick_link_samples(matrix, args.link_samples)]
    say('[fallback] 样本 %d（reject %d 覆盖桶 %d + link_fail %d）'
        % (len(samples) + len(link_samples), len(samples),
           len(set(c['pa']['bucket'] for (c, _g) in samples)), len(link_samples)))
    t0 = time.perf_counter()
    recs = []
    done = [0]
    total = len(samples) + len(link_samples)
    def task(item):
        c, group = item
        src = os.path.join(corpus_dir, c['file'])
        rec = fallback_driver(cfg, c['file'], src, work, keep=args.keep)
        rec['bucket'] = c['pa']['bucket']
        rec['detail'] = c['pa']['detail']
        rec['group'] = group
        with LANG:
            done[0] += 1
            if done[0] % 10 == 0 or done[0] == total:
                say('[fallback] %d/%d (%.1fs)' % (done[0], total, time.perf_counter() - t0))
        return rec
    with ThreadPoolExecutor(max_workers=args.jobs) as ex:
        recs = list(ex.map(task, samples + link_samples))
    recs.sort(key=lambda r: r['file'])
    npass = sum(1 for r in recs if r['pass'])
    nfail = len(recs) - npass
    triggers = {}
    wasted = []
    for r in recs:
        triggers[r['trigger']] = triggers.get(r['trigger'], 0) + 1
        if r['used'] == 'stage0':
            wasted.append(r['wasted_ms'])
    wasted.sort()
    def pct(p):
        if not wasted:
            return 0
        return wasted[min(len(wasted) - 1, int(len(wasted) * p))]
    group_counts = {}
    for r in recs:
        group_counts[r['group']] = group_counts.get(r['group'], 0) + 1
    summary = dict(
        samples=len(recs),
        pass_count=npass,
        fail_count=nfail,
        groups=group_counts,
        buckets=sorted(set(r['bucket'] for r in recs)),
        triggers=triggers,
        wasted_ms=dict(min=(wasted[0] if wasted else 0), median=pct(0.5),
                       p95=pct(0.95), max=(wasted[-1] if wasted else 0),
                       total=sum(wasted)),
        all_used_stage0=all(r['used'] == 'stage0' for r in recs),
        all_stdout_same=all(r['stdout_same'] for r in recs),
        all_rc_same=all(r['rc_same'] for r in recs),
    )
    out = dict(meta=dict(generated_at=time.strftime('%Y-%m-%dT%H:%M:%S%z'),
                         stage0=stage0, seed=seed, stage0_sha16=sha16_file(stage0),
                         seed_sha16=sha16_file(seed),
                         elapsed_s=round(time.perf_counter() - t0, 1),
                         rule='pa canonical+link 失败/超时 -> stage0 build -O2；比对 pure stage0 产物 stdout+rc'),
               summary=summary, samples=recs)
    jpath = os.path.join(work, 'fallback.json')
    write_text(jpath, json.dumps(out, ensure_ascii=False, indent=1) + NL)
    say('[fallback] 结果：%d/%d 通过（回退产物 stdout+rc == 纯 C++）' % (npass, len(recs)))
    say('[fallback] 触发分布：' + ', '.join('%s=%d' % (k, v) for (k, v) in sorted(triggers.items())))
    say('[fallback] 分组：' + ', '.join('%s=%d' % (k, v) for (k, v) in sorted(group_counts.items())))
    say('[fallback] 覆盖桶：' + ' '.join(summary['buckets']))
    say('[fallback] 失败 pa 尝试浪费耗时：median=%dms p95=%dms max=%dms total=%.1fs'
        % (summary['wasted_ms']['median'], summary['wasted_ms']['p95'],
           summary['wasted_ms']['max'], summary['wasted_ms']['total'] / 1000.0))
    for r in recs:
        if not r['pass']:
            say('  FAIL ' + r['file'] + ' :: ' + str(r))
    say('[fallback] 产物：' + jpath)
    return 0 if nfail == 0 else 1


# ---------------------------------------------------------------- bugs triage (P0 list)
# Canonical contract ENV matching tools/selfhost_asm_diff.sh / corpus_gaps: used to answer
# whether the premise "pa canonical target semantics = contract -O0 (TYPE_TAGS=0 etc.)" masks
# semantic differences under production defaults (-O2 auto-enabling tags etc.).
CONTRACT_ENV = {
    'PYADAMAS_NO_RA': '1', 'PYADAMAS_FWD_TEMP': '0', 'PYADAMAS_SLOT_FWD': '0',
    'PYADAMAS_FWD_GLOBAL': '0', 'PYADAMAS_CALL_LEA': '0', 'PYADAMAS_INT_TESTFUSE': '0',
    'PYADAMAS_STG_FWD': '0', 'PYADAMAS_LEN_CMP': '0', 'PYADAMAS_IDX_FAST': '0',
    'PYADAMAS_RA_SLOTALIAS': '0', 'PYADAMAS_EXIT_DEC_ELIDE': '0',
    'PYADAMAS_STR_INT_INLINE': '1', 'PYADAMAS_I2S_RANGE': '0', 'PYADAMAS_TYPE_TAGS': '0',
}


def same_text_file(a, b):
    try:
        return open(a, 'rb').read() == open(b, 'rb').read()
    except OSError:
        return False


def verify_one(cfg, name, src, d):
    'Serially re-verify a single P0 candidate: pa output vs pure reference output + contract-shape attribution.'
    os.makedirs(d, exist_ok=True)
    env = dict(cfg['base_env'])
    cenv_case, flags = case_env(src)
    env.update(cenv_case)
    penv = dict(env)
    penv['CANON_IR_TEXT'] = '1'
    pa_s = os.path.join(d, 'pa.s')
    pa_bin = os.path.join(d, 'pa.bin')
    s0_bin = os.path.join(d, 's0.bin')
    rec = dict(file=name, flags=flags, pa_canon_rc=None, pa_link_rc=None,
               s0_build_rc=None, pa_deterministic=None, s0_deterministic=None,
               first_diff=None, family='', ir_contract_identical=None,
               contract_build_rc=None, contract_behavior_same_as_pa=None,
               contract_behavior_matches_expected=None, pa_expected_ok=None,
               s0_expected_ok=None, pa_rc=None, s0_rc=None, note='')
    rc, _o, err, _ms, _t = run_cmd([cfg['seed'], src, pa_s, '--mode=canonical'],
                                   cfg['compile_timeout'], ROOT, penv)
    rec['pa_canon_rc'] = rc
    if rc != 0:
        rec['family'] = 'pa_reject'
        rec['note'] = first_line(err)
        return rec
    lrc, _o2, lerr, _m2, _t2 = run_cmd(
        ['cc', '-O0', '-o', pa_bin, pa_s, cfg['rt_o'], '-lm', '-lpthread', '-ldl'],
        cfg['compile_timeout'], ROOT, env)
    rec['pa_link_rc'] = lrc
    rc2, _o3, err2, _m3, _t3 = run_cmd([cfg['stage0'], 'build', '-O2', '-o', s0_bin, src],
                                       cfg['compile_timeout'], ROOT, env)
    rec['s0_build_rc'] = rc2
    exp = expected_stdout(src)
    exp_b = exp.encode('utf-8', 'surrogateescape') if exp is not None else None
    pa_out = s0_out = b''
    pa_runs = []
    s0_runs = []
    if lrc == 0:
        for _i in range(3):
            r = run_prog(pa_bin, os.path.join(d, 'run-pa'), env, cfg['run_timeout'])
            pa_runs.append((r[0], sha16(r[1]), len(r[1])))
            pa_out = r[1]
        rec['pa_rc'] = pa_runs[0][0]
        rec['pa_deterministic'] = len(set(pa_runs)) == 1
        rec['pa_expected_ok'] = (exp_b is not None and pa_out == exp_b)
    if rc2 == 0:
        for _i in range(3):
            r = run_prog(s0_bin, os.path.join(d, 'run-s0'), env, cfg['run_timeout'])
            s0_runs.append((r[0], sha16(r[1]), len(r[1])))
            s0_out = r[1]
        rec['s0_rc'] = s0_runs[0][0]
        rec['s0_deterministic'] = len(set(s0_runs)) == 1
        rec['s0_expected_ok'] = (exp_b is not None and s0_out == exp_b)
    if lrc == 0 and rc2 == 0:
        la = s0_out.decode('utf-8', 'replace').split(NL)
        lb = pa_out.decode('utf-8', 'replace').split(NL)
        i = 0
        while i < len(la) and i < len(lb) and la[i] == lb[i]:
            i += 1
        rec['first_diff'] = dict(line=i + 1,
                                 s0=(la[i] if i < len(la) else '<eof>')[:200],
                                 pa=(lb[i] if i < len(lb) else '<eof>')[:200],
                                 s0_rc=s0_runs[0][0], pa_rc=pa_runs[0][0])
        with open(os.path.join(d, 's0.stdout'), 'wb') as f:
            f.write(s0_out)
        with open(os.path.join(d, 'pa.stdout'), 'wb') as f:
            f.write(pa_out)
    # Contract-shape attribution: whether contract -O0 IR is byte-identical to pa .ir; whether contract build behavior equals pa
    cenv = dict(env)
    cenv.update(CONTRACT_ENV)
    ref_ir = os.path.join(d, 'ref.ir')
    rc4, _o4, _e4, _m4, _t4 = run_cmd([cfg['stage0'], 'ir', '-O0', src],
                                      cfg['compile_timeout'], ROOT, cenv, stdout_path=ref_ir)
    pa_ir = pa_s + '.ir'
    rec['ir_contract_identical'] = (rc4 == 0 and os.path.isfile(pa_ir)
                                    and same_text_file(ref_ir, pa_ir)) if os.path.isfile(pa_ir) else None
    cbin = os.path.join(d, 'contract.bin')
    rc5, _o5, _e5, _m5, _t5 = run_cmd([cfg['stage0'], 'build', '-O2', '-o', cbin, src],
                                      cfg['compile_timeout'], ROOT, cenv)
    rec['contract_build_rc'] = rc5
    if rc5 == 0 and lrc == 0:
        r = run_prog(cbin, os.path.join(d, 'run-c'), cenv, cfg['run_timeout'])
        c_out = r[1]
        rec['contract_behavior_same_as_pa'] = (c_out == pa_out and r[0] == rec['pa_rc'])
        rec['contract_behavior_matches_expected'] = (exp_b is not None and c_out == exp_b)
    # Attribution family
    if lrc == 0 and rc2 == 0:
        if rec.get('contract_behavior_same_as_pa'):
            rec['family'] = 'contract_mask'
        elif rec.get('contract_behavior_matches_expected'):
            rec['family'] = 'lowering_divergence'
        else:
            rec['family'] = 'mixed'
    elif lrc != 0:
        rec['family'] = 'link_fail'
    else:
        rec['family'] = 's0_reject'
    return rec


def cmd_bugs(args):
    work = os.path.abspath(args.work)
    mpath = os.path.join(work, 'matrix.json')
    if not os.path.isfile(mpath):
        say('bugs: 缺 matrix.json: ' + mpath)
        return 2
    matrix = json.loads(read_text(mpath))
    meta = matrix['meta']
    stage0 = os.path.abspath(args.stage0 or meta['stage0'])
    seed = os.path.abspath(args.seed or meta['seed'])
    rt_o = os.path.abspath(args.rt_o or meta['rt_o'])
    cfg = dict(stage0=stage0, seed=seed, rt_o=rt_o,
               run_timeout=args.run_timeout, compile_timeout=args.compile_timeout,
               base_env=base_env())
    corpus = args.corpus or meta.get('corpus') or os.path.join(ROOT, 'tests', 'run')
    cands = [c for c in matrix['cases'] if c['p0_candidate']]
    say('[bugs] P0 候选 %d（串行复核，避免 /tmp 固定路径并行干扰）' % len(cands))
    outdir = os.path.join(work, 'bugs')
    recs = []
    for c in cands:
        src = os.path.join(corpus, c['file'])
        d = os.path.join(outdir, c['file'])
        rec = verify_one(cfg, c['file'], src, d)
        recs.append(rec)
        say('  %-36s %-22s ir_contract=%-5s pa_rc=%-4s s0_rc=%-4s'
            % (c['file'], rec['family'], str(rec['ir_contract_identical']),
               str(rec['pa_rc']), str(rec['s0_rc'])))
        if rec['first_diff']:
            say('       首差 L%s: C++=%r  pa=%r'
                % (rec['first_diff']['line'], rec['first_diff']['s0'], rec['first_diff']['pa']))
    fam = {}
    for r in recs:
        fam[r['family']] = fam.get(r['family'], 0) + 1
    summary = dict(candidates=len(recs), families=fam,
                   contract_masked=[r['file'] for r in recs if r['family'] == 'contract_mask'],
                   lowering=[r['file'] for r in recs if r['family'] == 'lowering_divergence'],
                   link_fail=[r['file'] for r in recs if r['family'] == 'link_fail'])
    out = dict(meta=dict(generated_at=time.strftime('%Y-%m-%dT%H:%M:%S%z'),
                         stage0=stage0, seed=seed, stage0_sha16=sha16_file(stage0),
                         seed_sha16=sha16_file(seed),
                         rule=('P0 候选 = pa canonical+link 接受、可运行、stdout+rc 与 stage0 build -O2 不同，'
                               '且 C++ 与用例 expect 一致；family: contract_mask=contract -O0 IR 逐字节相同且',
                               ' contract build 行为==pa（生产默认语义被契约口径掩盖）；lowering_divergence=',
                               ' contract build 行为==C++（pa lower 自身语义不同）')),
               summary=summary, cases=recs)
    jpath = os.path.join(work, 'bugs.json')
    write_text(jpath, json.dumps(out, ensure_ascii=False, indent=1) + NL)
    say('[bugs] 族分布：' + ', '.join('%s=%d' % (k, v) for (k, v) in sorted(fam.items())))
    say('[bugs] 产物：' + jpath)
    return 0


def cmd_summary(args):
    work = os.path.abspath(args.work)
    mpath = os.path.join(work, 'matrix.json')
    if not os.path.isfile(mpath):
        say('summary: 缺 matrix.json: ' + mpath)
        return 2
    matrix = json.loads(read_text(mpath))
    print_summary(matrix['summary'], matrix.get('bucket_titles', {}))
    meta = matrix['meta']
    say('')
    say('元数据：head=%s stage0=%s (%s) seed=%s (%dB sha=%s) elapsed=%ss'
        % (meta.get('git_head', '')[:12], meta.get('stage0_version'), meta.get('stage0_sha16'),
           meta.get('seed'), meta.get('seed_size', 0), meta.get('seed_sha16'),
           meta.get('elapsed_s')))
    fpath = os.path.join(work, 'fallback.json')
    if os.path.isfile(fpath):
        fb = json.loads(read_text(fpath))
        s = fb['summary']
        say('回退演练：%d/%d 通过；触发=%s；浪费耗时 median=%dms p95=%dms max=%dms'
            % (s['pass_count'], s['samples'], s['triggers'],
               s['wasted_ms']['median'], s['wasted_ms']['p95'], s['wasted_ms']['max']))
    return 0


# ---------------------------------------------------------------- CLI
def main(argv):
    ap = argparse.ArgumentParser(description='R72 自举默认+自动回退覆盖矩阵/演练（只读）')
    sub = ap.add_subparsers(dest='cmd')
    m = sub.add_parser('matrix', help='枚举语料，跑接受/拒绝/parity 矩阵')
    m.add_argument('--stage0', default=os.path.join(ROOT, 'build', 'r72-fallback-matrix', 'pyadamas'))
    m.add_argument('--seed', default=os.path.join(ROOT, 'build', 'r72-fallback-matrix', 'seed', 'seed'))
    m.add_argument('--rt-o', default='')
    m.add_argument('--corpus', default=os.path.join(ROOT, 'tests', 'run'))
    m.add_argument('--work', default=os.path.join(ROOT, 'build', 'r72-fallback'))
    m.add_argument('--jobs', type=int, default=16)
    m.add_argument('--limit', type=int, default=0)
    m.add_argument('--run-timeout', type=int, default=20)
    m.add_argument('--compile-timeout', type=int, default=120)
    m.add_argument('--no-parity', action='store_true', help='只跑接受矩阵，不出可执行/对拍')
    m.add_argument('--verbose', action='store_true', help='每例打印状态')
    m.add_argument('--pa-extra', default='', help='额外传给 seed canonical 的参数（空格分隔），如 --opt-level=2')
    f = sub.add_parser('fallback', help='回退演练：C++ 接受/pa 拒绝样本的自动回退等价比对')
    f.add_argument('--stage0', default='')
    f.add_argument('--seed', default='')
    f.add_argument('--rt-o', default='')
    f.add_argument('--corpus', default=os.path.join(ROOT, 'tests', 'run'))
    f.add_argument('--work', default=os.path.join(ROOT, 'build', 'r72-fallback'))
    f.add_argument('--samples', type=int, default=48)
    f.add_argument('--link-samples', type=int, default=0,
                   help='额外抽「canonical 接受但链接失败」样本数（默认 0）')
    f.add_argument('--jobs', type=int, default=8)
    f.add_argument('--run-timeout', type=int, default=20)
    f.add_argument('--compile-timeout', type=int, default=120)
    f.add_argument('--keep', action='store_true')
    b = sub.add_parser('bugs', help='P0 候选串行复核 + contract 口径归因')
    b.add_argument('--stage0', default='')
    b.add_argument('--seed', default='')
    b.add_argument('--rt-o', default='')
    b.add_argument('--corpus', default='')
    b.add_argument('--work', default=os.path.join(ROOT, 'build', 'r72-fallback'))
    b.add_argument('--run-timeout', type=int, default=20)
    b.add_argument('--compile-timeout', type=int, default=120)
    s = sub.add_parser('summary', help='重印汇总')
    s.add_argument('--work', default=os.path.join(ROOT, 'build', 'r72-fallback'))
    args = ap.parse_args(argv)
    if args.cmd == 'matrix':
        if not args.rt_o:
            args.rt_o = os.path.join(os.path.dirname(os.path.abspath(args.stage0)), 'rt.o')
        return cmd_matrix(args)
    if args.cmd == 'fallback':
        return cmd_fallback(args)
    if args.cmd == 'bugs':
        return cmd_bugs(args)
    if args.cmd == 'summary':
        return cmd_summary(args)
    ap.print_help()
    return 2


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
