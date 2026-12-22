P24 GVN native examples (run with --opt=gvn --opt-report --mode=canonical).

gvn_positive.py: one local scalar load before and after a safe direct call;
  only the post-call load is redundant, so P24 should report reused_loads=1.
gvn_crossblock.py: same cross-call load reuse with the post-call load in a
  dominated child block; P24 should report reused_loads=1.
gvn_negative.py: callee appends to a global list (memory write), so the
  call is not slot-preserving; P24 must report reused_loads=0.
The positive cases intentionally contain no other duplicate load/expression
that would make a block-local GVN hit indistinguishable from the cross-call hit.

P25 fresh-field GVN fixtures (use --opt=fold,inline,gvn, without escape):

gvn_field_positive.py: direct fresh Point(x).y/x reads after __init__ inlining;
  repeated field.get on the same fresh field should decrease and reused_loads>0.
gvn_field_negative.py: a print call between two reads of the same fresh field;
  the call is a barrier, so field.get count and calls stay unchanged.
gvn_field_pressure.py: a large block with many locals and a direct fresh Point;
  the conservative block/live-range filter keeps field.get unchanged.

P26 DSE fixtures (use --opt=dse):

dse_positive.py: branch-local stores are overwritten by a join store; both
  branch stores may be deleted while branch RHS calls remain and output matches CPython.
dse_negative.py: a join read occurs before the join store; no store may be deleted.
