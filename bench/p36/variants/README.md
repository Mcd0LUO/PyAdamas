# P36 non-isomorphic variants

`variants.json` is the **generation/audit configuration** for the variants; currently no independent five-language sources have been generated or timed for all variants. The reason is that most variants deliberately change data layout, copy counts, or algorithmic workload; even with identical output, they cannot be aggregated with the primary canonical tasks under the same cost model.

| Variant | Relation to primary task | Status |
|---|---|---|
| `obj_dispatch_flat_tagged_union` | Output can match; tagged union/switch changes dispatch and layout cost | Specification ready; independent implementation pending |
| `rec_memo_fixed_array` | Output can match; fixed array replaces dynamic hash table | Specification ready; independent implementation pending |
| `sort_struct_struct_of_arrays` | Output can match; SoA and index permutation change layout and indirection | Specification ready; independent implementation pending |
| `queue_ring_buffer` | Output can match; ring buffer avoids tail copy, different workload | Specification ready; independent implementation pending |
| `dict_wordfreq_linear_topk` | Only Top-K selection matches; full-table sort removed, different algorithmic workload | Must not be folded into full word-frequency ranking |
| `str_build_fixed_byte_buffer` | Output can match; preallocated byte buffer changes allocation/copy model | Specification ready; independent implementation pending |
| `str_build_repeated_concat` | Final text may match; repeated-concatenation copy complexity depends on runtime optimization and is uncontrolled | Diagnostic only; excluded from primary aggregation |

Only after five-language sources, a unified input/output protocol, recorded actual operation counts, and independent validation are complete can a variant be promoted from `display_only` to a separately reported rankable experiment; the primary P36 geometric mean still includes only the six `primary` canonical tasks.
