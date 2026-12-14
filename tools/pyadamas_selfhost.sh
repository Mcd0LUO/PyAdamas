#!/usr/bin/env bash
# Independent compatibility lane: canonical emitter settings and no secondary driver.
set -euo pipefail
here=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
driver=${PYADAMAS_SELFHOST_BIN:-"$here/pyadamas-selfhost"}
if [[ ! -x $driver && -z ${PYADAMAS_SELFHOST_BIN:-} && -x $here/../build/native/pyadamas ]]; then
    driver=$here/../build/native/pyadamas
fi
if [[ ! -x $driver || $driver -ef ${BASH_SOURCE[0]} ]]; then
    echo "Native compiler unavailable: $driver" >&2; exit 2
fi
if [[ ${PYADAMAS_FORCE_STAGE0:-0} == 1 || ${PYADAMAS_SELFHOST:-1} == 0 ]]; then
    echo "The C++ driver is archived; fallback is not supported" >&2; exit 2
fi
export PYADAMAS_NO_FALLBACK=1
if [[ ${1:-} == build || ${1:-} == build-batch || ${1:-} == asm || ${1:-} == run ]]; then
    export PYADAMAS_NO_RA=1 PYADAMAS_FWD_TEMP=0 PYADAMAS_SLOT_FWD=0 PYADAMAS_FWD_GLOBAL=0
    export PYADAMAS_CALL_LEA=0 PYADAMAS_INT_TESTFUSE=0 PYADAMAS_STG_FWD=0
    export PYADAMAS_LEN_CMP=0 PYADAMAS_IDX_FAST=0 PYADAMAS_RA_SLOTALIAS=0
    export PYADAMAS_EXIT_DEC_ELIDE=0 PYADAMAS_STR_INT_INLINE=1 PYADAMAS_I2S_RANGE=0
    export CANON_IR_TEXT=1
fi
exec "$driver" "$@"
