"""Independent CPython reference and structural validators for P36.

This module is not a benchmark timing target.  It defines the deterministic
P36 workloads, the exact newline-normalized output, and specialized checks
for ordering, queue dequeue sequence, and word-frequency tie ordering.
"""

from __future__ import annotations

MOD = 1 << 31
MASK64 = (1 << 32) - 1
FNV_OFFSET = 2166136261
FNV_PRIME = 16777619
LCG_MULT = 1103515245
LCG_INC = 12345
WORD_COUNT = 16
WORD_LEN = 400
RECORD_COUNT = 500
STRING_LEN = 60
QUEUE_STEPS = 200
SHAPE_COUNT = 100
FIB_N = 25

WORDS = [
    "alpha", "beta", "gamma", "delta", "epsilon", "zeta", "eta", "theta",
    "iota", "kappa", "lambda", "mu", "nu", "xi", "omicron", "pi",
]


def fnv_update(digest: int, data: bytes) -> int:
    for byte in data:
        digest ^= byte
        digest = (digest * FNV_PRIME) & MASK64
    return digest


def fnv_text(digest: int, text: str) -> int:
    return fnv_update(digest, text.encode("ascii"))


def fnv_int(digest: int, value: int) -> int:
    return fnv_text(digest, str(value) + "\n")


def lcg_next(x: int) -> int:
    return (x * LCG_MULT + LCG_INC) % MOD


def make_words(seed: int, count: int = WORD_LEN):
    x = seed
    out = []
    for _ in range(count):
        x = lcg_next(x)
        out.append(WORDS[x % WORD_COUNT])
    return out


def make_records(seed: int, count: int = RECORD_COUNT):
    x = seed
    out = []
    for _ in range(count):
        x = lcg_next(x)
        a = x % 1000
        x = lcg_next(x)
        b = x % 1000
        out.append((a, b, a + b))
    return out


def object_output(n: int) -> str:
    shapes = []
    for i in range(SHAPE_COUNT):
        if i % 3 == 0:
            shapes.append((0, 0, 0))
        elif i % 3 == 1:
            shapes.append((1, i, i + 1))
        else:
            shapes.append((2, i, i))

    total = 0
    digest = FNV_OFFSET
    for _ in range(n):
        for kind, w, h in shapes:
            if kind == 0:
                area = 0
            elif kind == 1:
                area = w * h
            else:
                area = w * w
            total += area
            digest = fnv_int(digest, area)

    return "\n".join([
        "P36_OBJ",
        "N=%d" % n,
        "total=%d" % total,
        "area_hash=%08x" % digest,
        "",
    ])


def fib_memo(n: int, memo) -> int:
    if n < 2:
        return n
    if n in memo:
        return memo[n]
    value = fib_memo(n - 1, memo) + fib_memo(n - 2, memo)
    memo[n] = value
    return value


def memo_output(n: int) -> str:
    total = 0
    final_memo = {}
    for _ in range(n):
        memo = {}
        total += fib_memo(FIB_N, memo)
        final_memo = memo

    digest = FNV_OFFSET
    for key in range(FIB_N + 1):
        value = key if key < 2 else final_memo[key]
        digest = fnv_int(digest, value)

    return "\n".join([
        "P36_MEMO",
        "N=%d" % n,
        "total=%d" % total,
        "memo_hash=%08x" % digest,
        "",
    ])


def sort_output(n: int) -> str:
    total = 0
    digest = FNV_OFFSET
    last = []
    for seed in range(n):
        records = make_records(seed)
        records.sort()
        last = records
        for a, b, c in records:
            total += c
            digest = fnv_text(digest, "%d,%d,%d\n" % (a, b, c))

    lines = [
        "P36_SORT",
        "N=%d" % n,
        "sum=%d" % total,
        "record_hash=%08x" % digest,
        "last_count=%d" % len(last),
    ]
    lines.extend("%d,%d,%d" % row for row in last)
    lines.append("")
    return "\n".join(lines)


def queue_simulate(steps: int = QUEUE_STEPS):
    """FIFO prefix expiration with monotonically increasing deadlines.

    Delay is 3 + (t mod 4); arrivals occur every three ticks.  The deadline
    sequence is therefore nondecreasing, so the queue head is the only event
    that may be due.  The returned arrival hash is the exact dequeue order.
    """
    pending = []
    done = 0
    dequeued_hash = FNV_OFFSET
    tail_hash = FNV_OFFSET
    dequeued_trace = []

    for t in range(steps):
        if t % 3 == 0:
            pending.append((t, 3 + (t % 4)))

        head = 0
        while head < len(pending):
            arrival, delay = pending[head]
            deadline = arrival + delay
            if deadline <= t:
                done += 1
                dequeued_hash = fnv_int(dequeued_hash, arrival)
                dequeued_trace.append((arrival, deadline, t))
                head += 1
            else:
                break

        if head > 0:
            pending = pending[head:]

    for arrival, _ in pending:
        tail_hash = fnv_int(tail_hash, arrival)

    return done, dequeued_hash, len(pending), tail_hash, dequeued_trace


def queue_output(n: int) -> str:
    done = 0
    final_count = 0
    dequeued_hash = FNV_OFFSET
    final_hash = FNV_OFFSET

    for _ in range(n):
        d, dh, count, fh, _trace = queue_simulate()
        done += d
        dequeued_hash = dh
        final_count += count
        final_hash = fh

    return "\n".join([
        "P36_QUEUE",
        "N=%d" % n,
        "done=%d" % done,
        "dequeued_hash=%08x" % dequeued_hash,
        "final_count=%d" % final_count,
        "final_hash=%08x" % final_hash,
        "",
    ])


def wordfreq_output(n: int) -> str:
    total_words = 0
    entry_hash = FNV_OFFSET
    top3_hash = FNV_OFFSET
    last_rows = []

    for seed in range(n):
        counts = {}
        for word in make_words(seed):
            counts[word] = counts.get(word, 0) + 1
        total_words += WORD_LEN

        # (-count, word) gives count descending and word ascending on ties.
        rows = [(-counts[word], word, counts[word]) for word in counts]
        rows.sort()
        last_rows = [(word, count) for _, word, count in rows]

        for _, word, count in rows:
            entry_hash = fnv_text(entry_hash, "%s,%d\n" % (word, count))
        for word, _ in last_rows[:3]:
            top3_hash = fnv_text(top3_hash, word + "\n")

    lines = [
        "P36_WORDFREQ",
        "N=%d" % n,
        "words=%d" % total_words,
        "entry_hash=%08x" % entry_hash,
        "top3_hash=%08x" % top3_hash,
        "last_count=%d" % len(last_rows),
    ]
    lines.extend("%s,%d" % row for row in last_rows)
    lines.append("")
    return "\n".join(lines)


def string_transform(line: str) -> str:
    out = []
    for ch in line:
        if ch == "0":
            out.append("_")
        else:
            out.append(ch)
    return "".join(out)


def string_output(n: int) -> str:
    total_len = 0
    content_hash = FNV_OFFSET
    last_line = ""

    for seed in range(n):
        x = seed
        parts = []
        for _ in range(STRING_LEN):
            x = lcg_next(x)
            parts.append(str(x % 10))
        line = "".join(parts)
        transformed = string_transform(line)
        total_len += len(transformed)
        content_hash = fnv_text(content_hash, transformed + "\n")
        last_line = transformed

    return "\n".join([
        "P36_STRING",
        "N=%d" % n,
        "total_len=%d" % total_len,
        "content_hash=%08x" % content_hash,
        "last_len=%d" % len(last_line),
        "last_line=%s" % last_line,
        "",
    ])


EXPECTED = {
    "obj_dispatch": object_output,
    "rec_memo": memo_output,
    "sort_struct": sort_output,
    "queue_sim": queue_output,
    "dict_wordfreq": wordfreq_output,
    "str_build": string_output,
}

VALIDATOR_KIND = {
    "obj_dispatch": "sequence_fnv",
    "rec_memo": "memo_table_fnv",
    "sort_struct": "full_sorted_table_and_fnv",
    "queue_sim": "fifo_dequeue_sequence_fnv",
    "dict_wordfreq": "full_word_table_tie_order_and_fnv",
    "str_build": "byte_content_fnv_and_final_line",
}


def parse_header(text: str):
    lines = text.splitlines()
    header = {}
    for line in lines:
        if "=" not in line or line.startswith("P36_"):
            continue
        key, value = line.split("=", 1)
        header[key] = value
    return lines, header


def data_after_count(lines, count_key: str, count: int):
    start = 0
    for i, line in enumerate(lines):
        if line.startswith(count_key + "="):
            start = i + 1
            break
    return lines[start:start + count]


def structural_validate(task: str, text: str, n: int):
    """Return explicit invariant checks.

    The exact byte comparison against EXPECTED is performed separately by
    run_p36.py.  These checks make the specialized ordering semantics visible
    in JSON even if a future output format is extended.
    """
    lines, header = parse_header(text)
    checks = []

    def add(name, ok, detail=""):
        checks.append({"name": name, "ok": bool(ok), "detail": detail})

    add("header_n", header.get("N") == str(n),
        "expected %s, got %s" % (n, header.get("N")))

    if task == "sort_struct":
        count = int(header.get("last_count", "-1"))
        rows = []
        for line in data_after_count(lines, "last_count", count):
            a, b, c = line.split(",")
            rows.append((int(a), int(b), int(c)))
        add("last_table_complete", len(rows) == count == RECORD_COUNT,
            "rows=%d declared=%s" % (len(rows), count))
        add("lexicographic_order", all(rows[i] <= rows[i + 1]
                                      for i in range(len(rows) - 1)))
        add("third_column_is_sum", all(c == a + b for a, b, c in rows))
        expected_last = sorted(make_records(max(n - 1, 0)))
        add("last_table_matches_lcg_reference",
            rows == expected_last,
            "parsed %d rows; expected final seed %d" % (len(rows), n - 1))

    elif task == "queue_sim":
        expected_done, expected_dh, expected_count, expected_fh, trace = queue_simulate()
        # The dequeue hash covers the complete final-run arrival sequence.
        add("dequeue_sequence_fnv",
            header.get("dequeued_hash") == "%08x" % expected_dh,
            "expected final-run arrival-sequence hash %s" % expected_dh)
        deadlines = [deadline for _arrival, deadline, _tick in trace]
        deadlines_monotonic = all(
            deadlines[i] <= deadlines[i + 1] for i in range(len(deadlines) - 1))
        expired_at_dequeue = all(
            deadline <= tick for _arrival, deadline, tick in trace)
        add("fifo_monotonic_deadlines_and_due_prefix",
            deadlines_monotonic and expired_at_dequeue,
            "dequeued=%d; monotonic=%s; all_due=%s" % (
                len(trace), deadlines_monotonic, expired_at_dequeue))
        add("final_queue_count",
            int(header.get("final_count", "-1")) == n * expected_count)
        add("aggregate_expired_count",
            int(header.get("done", "-1")) == n * expected_done,
            "expected %d" % (n * expected_done))

    elif task == "dict_wordfreq":
        count = int(header.get("last_count", "-1"))
        rows = []
        for line in data_after_count(lines, "last_count", count):
            word, value = line.rsplit(",", 1)
            rows.append((word, int(value)))
        add("complete_word_table", len(rows) == count == WORD_COUNT,
            "rows=%d declared=%s" % (len(rows), count))
        ordered = all(
            rows[i][1] > rows[i + 1][1] or (
                rows[i][1] == rows[i + 1][1] and
                rows[i][0] < rows[i + 1][0])
            for i in range(len(rows) - 1)
        )
        add("count_desc_word_asc_ties", ordered)
        add("last_iteration_word_total",
            sum(value for _, value in rows) == WORD_LEN)
        expected_last = []
        top3_digest = FNV_OFFSET
        for seed in range(n):
            expected_counts = {}
            for word in make_words(seed):
                expected_counts[word] = expected_counts.get(word, 0) + 1
            expected_order = sorted(
                (-count, word, count)
                for word, count in expected_counts.items())
            expected_last = [(word, count)
                             for _, word, count in expected_order]
            for word, _count in expected_last[:3]:
                top3_digest = fnv_text(top3_digest, word + "\n")
        add("last_table_matches_lcg_reference", rows == expected_last,
            "parsed %d words; expected final seed %d" % (len(rows), n - 1))
        add("top3_hash_matches",
            header.get("top3_hash") == "%08x" % top3_digest,
            "expected cumulative hash %s" % ("%08x" % top3_digest))

    elif task == "str_build":
        last_line = header.get("last_line", "")
        add("final_line_length",
            len(last_line) == int(header.get("last_len", "-1")) == STRING_LEN)
        add("ascii_digit_or_underscore",
            all(ch in "0123456789_" for ch in last_line))
        add("transform_zero_to_underscore",
            all((ch == "_") or ch.isdigit() for ch in last_line))

    elif task == "obj_dispatch":
        add("area_hash_present", len(header.get("area_hash", "")) == 8)
        add("aggregate_total_present", "total" in header)

    elif task == "rec_memo":
        add("memo_hash_present", len(header.get("memo_hash", "")) == 8)
        add("fib25_value", header.get("total") is not None)

    return checks


def expected_output(task: str, n: int) -> str:
    # Language sources print a final empty line after the last data row, so
    # the exact protocol ends with two LF bytes.
    return EXPECTED[task](n) + "\n"
