/* Internal runtime interface shared across runtime compilation units. */
#pragma once

/* Compatibility entry for runtime clients and ABI probes. Individual
   interfaces below can also be included directly by narrow consumers. */
#include "rt_api_platform.h"
#include "rt_api_layout.h"
#include "rt_api_values.h"
#include "rt_api_memory.h"
#include "rt_api_unwind.h"
#include "rt_api_concurrency.h"
#include "rt_api_containers.h"
#include "rt_api_text.h"
#include "rt_api_stdlib.h"
