# Compiler source review edfca3eddb97

Tracked src/**/*.py at HEAD. Lines exclude blanks and full-line comments. Edges are lexical direct calls to unique top-level names; not runtime dependencies.

| Module | Lines | Top-level functions | while |
|---|---:|---:|---:|
| backend | 18234 | 608 | 619 |
| driver | 5089 | 141 | 111 |
| frontend | 5989 | 123 | 131 |
| ir | 930 | 63 | 42 |
| lower | 48033 | 2083 | 1550 |
| opt | 12433 | 451 | 753 |
| shared | 289 | 18 | 6 |
| typecheck | 4877 | 46 | 72 |

```mermaid
flowchart LR
    m_backend[backend]
    m_driver[driver]
    m_frontend[frontend]
    m_ir[ir]
    m_lower[lower]
    m_opt[opt]
    m_shared[shared]
    m_typecheck[typecheck]
    m_backend -->|14| m_shared
    m_driver -->|160| m_backend
    m_driver -->|6| m_frontend
    m_driver -->|6| m_ir
    m_driver -->|22| m_lower
    m_driver -->|6| m_opt
    m_frontend -->|1| m_shared
    m_lower -->|4| m_backend
    m_lower -->|3| m_driver
    m_lower -->|93| m_frontend
    m_lower -->|211| m_shared
    m_opt -->|1| m_backend
    m_opt -->|580| m_ir
    m_opt -->|1| m_lower
    m_opt -->|4| m_shared
```

## Duplicate body candidates

- `src/backend/o2_devirt.py:42 dv_has_eh` / `src/backend/o2_pin.py:103 pin_has_eh_regions` (5 lines)
- `src/frontend/atom.py:742 main` / `src/frontend/frontend.py:17 main` (8 lines)
- `src/backend/parse.py:204 find_sub_from` / `src/ir/model.py:246 ir_find_sub_from` (7 lines)
- `src/backend/data.py:103 mul64` / `src/lower/base.py:548 u_mul64` (13 lines)
- `src/backend/data.py:141 u_utf8` / `src/lower/base.py:567 u_utf8` (7 lines)
- `src/lower/builtin3.py:111 tuple_scalar_kind` / `src/lower/call_b.py:528 tuple_repr_scalar_kind` (11 lines)
- `src/backend/abi.py:102 ext_struct_tok` / `src/lower/cimport.py:370 cabi_struct_tok` (7 lines)
- `src/backend/parse_meta.py:990 imp_src_sort` / `src/lower/imports.py:239 imp_sort_names` (14 lines)
- `src/lower/async_ops.py:527 ty_join_narrow` / `src/lower/infer.py:64 inf_join` (11 lines)
- `src/lower/fixed.py:7 is_fixed_wide_ty` / `src/lower/op_eq.py:261 fixed_int_ty` (5 lines)
- `src/backend/analysis.py:823 mangle_component` / `src/lower/pymodimp.py:365 pymodcls_mangle` (30 lines)
- `src/lower/closure.py:657 same_str_list` / `src/opt/bce.py:816 bce_lists_eq` (6 lines)
- `src/lower/base_a.py:66 float_ir_text` / `src/opt/fold.py:111 opt_float_text` (73 lines)
- `src/opt/cse.py:179 cse_has_eh_markers` / `src/opt/gpromote.py:237 gp_has_eh_markers` (9 lines)
- `src/opt/exc.py:63 xc_def_index` / `src/opt/ifconv.py:83 ifc_def_index_in_block` (6 lines)
- `src/opt/gpromote.py:352 gp_new_inst` / `src/opt/ifconv.py:134 ifc_new_inst` (5 lines)
- `src/ir/model.py:302 ir_minus_list` / `src/opt/inline.py:44 inl_minus_list` (6 lines)
- `src/opt/bce.py:283 bce_vreg_tys` / `src/opt/licm.py:283 licm_vreg_tys` (17 lines)
- `src/lower/closure.py:657 same_str_list` / `src/opt/licm.py:773 ir_lists_eq` (6 lines)
- `src/opt/gpromote.py:352 gp_new_inst` / `src/opt/lptr.py:84 lptr_new_inst` (5 lines)
- `src/opt/exc.py:63 xc_def_index` / `src/opt/parity.py:44 pf_def_index` (6 lines)
- `src/opt/exc.py:266 xc_new_inst` / `src/opt/parity.py:135 pf_new_inst` (5 lines)
- `src/opt/rotate.py:40 rot_is_generator` / `src/opt/unroll.py:223 unr_is_generator` (9 lines)
- `src/ir/model.py:265 ir_strip` / `src/shared/type_rules.py:90 type_trim` (7 lines)

Repeated bodies (5+ lines): 24

| Metric | 94eae5dd54c3 | edfca3eddb97 | Delta |
|---|---:|---:|---:|
| Fragments | 145 | 145 | 0 |
| Lines | 95756 | 95874 | 118 |
| Top-level functions | 3523 | 3533 | 10 |
| while | 3291 | 3284 | -7 |
