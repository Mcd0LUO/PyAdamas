# bench/realistic - realistic long-running program benchmarks

Most classic benchmarks in `bench/compare/` are **numeric/array-dense** loops and do not cover the most common real-program shapes: dictionaries, object dispatch, string building, recursion, sorting, and event queues.

These 6 cases fill that gap. Each has `.py` and `.go` implementations of the same algorithm at the same data size, with byte-identical output (cross-validated).

## Cases

| File | Coverage | Typical bottleneck |
|---|---|---|
| `dict_wordfreq` | dictionary counting + sorting | hash table, `dict.get` |
| `obj_dispatch` | class inheritance + virtual method dispatch | method calls, object layout |
| `str_build` | string concatenation / slicing | string allocation and copying |
| `rec_memo` | recursion + memoization | call overhead, small dictionaries |
| `sort_struct` | tuple sorting and aggregation | tuple construction, `list.sort` |
| `queue_sim` | event queue | list insert/remove, tuple allocation |

## Running

**Recommended: runner (pin-min methodology, both languages pinned to the same idle core, 15 alternating rounds):**

```bash
# pa/Go comparison; pin is default, --no-pin falls back to the old methodology
PYADAMAS_BIN=$PWD/build/native/pyadamas python3 bench/realistic/run_realistic.py \
    --rounds 15 --json /tmp/real.json --md /tmp/real.md

# selected cases / specific core
PYADAMAS_BIN=$PWD/build/native/pyadamas python3 bench/realistic/run_realistic.py \
    queue_sim str_build --rounds 21 --cpu 30
```

**Manual single runs (for investigation; do not use to draw +/-10% conclusions):**

```bash
# PyAdamas
for f in bench/realistic/*.py; do
  ./build/native/pyadamas build "$f" -o /tmp/$(basename "$f" .py)
  taskset -c 30 /tmp/$(basename "$f" .py)
done

# Go
for f in bench/realistic/*.go; do
  go build -o /tmp/$(basename "$f" .go)_go "$f"
  taskset -c 30 /tmp/$(basename "$f" .go)_go
done

# run a single PyAdamas artifact (the same .py source is the pa source; there is no interpreter comparison anymore)
for f in bench/realistic/*.py; do /tmp/$(basename "$f" .py); done
```

Wall-clock methodology and interpretation rules are in the "Wall-clock methodology: pin-min only" section of [../README.md](../README.md): min is primary; rows with median/min >1.10 are untrustworthy.

## Scale methodology

Each file's `N` is calibrated so PyAdamas runs **250-290 ms** (`taskset -c 0`, minimum). Go is much faster, so it runs only 20-250 ms at the same N.

## Known pitfalls

1. **The first version of `queue_sim` had a defect**: `pending` was never cleared, and `while i < len(pending)` scanned the whole list every round -> O(steps^2); it measured a combined "quadratic scan + indexed access" cost, not queue semantics. It now performs a real dequeue, and queue length stays O(1).
2. **`str_build` uses `"".join(parts)`**: the Go side uses `strings.Builder`. Both are semantically equivalent but follow different implementation paths; note this when comparing.
3. **`sort_struct` tuples are heap objects**: Python semantics require `(a, b, c)` to be an independent object, while Go's `Rec{a,b,c}` is a value type in a slice. This difference is **determined by language semantics**, not an implementation defect - but PyAdamas can make small fixed-size tuples cheaper (see below).

## What this benchmark set found

(Around 2026-11-17, around commit `0.266`)

| Benchmark | Before fix | After fix | Gain |
|---|---|---|---|
| `sort_struct` | 288.6ms | 167.4ms | **-42.0%** |
| `queue_sim` | 254.7ms | 213.8ms | **-16.0%** |
| `dict_wordfreq` | 255.4ms | 249.2ms | -2.4% |
| `str_build` | 272.9ms | 268.7ms | -1.5% |
| Total | 1587.6ms | 1417.8ms | **-10.7%** |

The root cause was two tuple/list construction wastes:

1. **Unconditional `heap_bits` allocation**: `pa_list_append` unconditionally called `list_bits_reserve` when `len==0`, but the bitmap is only read when `elem_kind == 2` (unknown element). `tuple[int, int]` is kind=0, and that bitmap was never read.
2. **Tuple construction took N+1 function calls**: `tuple.new{a,b}` compiled to `pa_list_new` + 2 `pa_list_append` calls. `pa_list_new_filled` was added to fill in one call and skip the bitmap.

Both were **pure implementation issues, not language semantics**.
