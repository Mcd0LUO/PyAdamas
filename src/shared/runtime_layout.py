# Runtime ABI: native x86-64, mirrored by runtime/rt_internal.h.
RT_ABI_VERSION: int = 1
RT_WORD_BYTES: int = 8
RT_MASK_BITS: int = 64

# PyAdamasFrame word indices; slots[] immediately follows the fixed header.
RT_FRAME_PREV: int = 0
RT_FRAME_N: int = 1
RT_FRAME_SCAN_BASE: int = 2
RT_FRAME_SCAN_WORDS: int = 3
RT_FRAME_SCAN_MASK: int = 4
RT_FRAME_CFA: int = 5
RT_FRAME_SLOTS: int = 6

# Low bits of slots[] addresses, not flags on the values themselves.
RT_FRAME_UNKNOWN: int = 1
RT_FRAME_SCAN_ONLY: int = 2

# Byte offsets from each C object base. Payload pointers follow the RC header.
RT_RC_BYTES: int = 32
RT_RC_NEXT_OFFSET: int = 0
RT_RC_PREV_OFFSET: int = 8
RT_RC_RC_OFFSET: int = 16
RT_RC_SIZE_OFFSET: int = 20
RT_RC_KIND_OFFSET: int = 24
RT_RC_MARKED_OFFSET: int = 25
RT_RC_YOUNG_IDX_OFFSET: int = 28

RT_STR_BYTES: int = 32
RT_STR_PUB_OFFSET: int = 0
RT_STR_LEN_OFFSET: int = 8
RT_STR_CHASH_OFFSET: int = 16
RT_STR_DATA_OFFSET: int = 24

RT_LIST_BYTES: int = 48
RT_LIST_LEN_OFFSET: int = 0
RT_LIST_CAP_OFFSET: int = 8
RT_LIST_DATA_OFFSET: int = 16
RT_LIST_ELEM_KIND_OFFSET: int = 24
RT_LIST_HEAP_BITS_OFFSET: int = 32
RT_LIST_BITS_CAP_OFFSET: int = 40

RT_DYNAMIC_BYTES: int = 16
RT_DYNAMIC_V_OFFSET: int = 0
RT_DYNAMIC_TAG_OFFSET: int = 8
