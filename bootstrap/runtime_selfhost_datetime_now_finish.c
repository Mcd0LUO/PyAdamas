/* pa_datetime_now wrapper closing runtime/rt_datetime.c (25/25 exports). */
#include "rt_internal.h"
#include <time.h>

extern int64_t kernel_rt_datetime_micro(int64_t nsec);

#define MARK(fn) extern __typeof__(fn) pilot_##fn __attribute__((alias(#fn)))

#define PYADAMAS_DT_MAGIC 0x44544d4500000001LL    /* "DTME" */

struct PyAdamasDateTime {
    int64_t magic;
    int64_t year, month, day;
    int64_t hour, minute, second;
    int32_t is_date; /* 1 = date (no time fields), 0 = datetime */
    int32_t microsecond;
};

static PyAdamasDateTime* dt_make(int64_t y, int64_t mo, int64_t d, int64_t h, int64_t mi,
                                 int64_t s, int64_t us, int is_date) {
    if (y < 1 || y > 9999) pa_raise_c("ValueError", "year must be in 1..9999");
    if (mo < 1 || mo > 12) pa_raise_c("ValueError", "month must be in 1..12");
    static const int64_t kDays[12] = {31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31};
    int leap = (y % 4 == 0 && y % 100 != 0) || y % 400 == 0;
    int64_t dim = mo == 2 && leap ? 29 : kDays[mo - 1];
    if (d < 1 || d > dim) pa_raise_c("ValueError", "day is out of range for month");
    if (h < 0 || h > 23) pa_raise_c("ValueError", "hour must be in 0..23");
    if (mi < 0 || mi > 59) pa_raise_c("ValueError", "minute must be in 0..59");
    if (s < 0 || s > 59) pa_raise_c("ValueError", "second must be in 0..59");
    if (us < 0 || us >= 1000000) pa_raise_c("ValueError", "microsecond must be in 0..999999");
    PyAdamasDateTime* dt =
        (PyAdamasDateTime*)rc_alloc((int64_t)sizeof(PyAdamasDateTime), dt_destroy, NULL,
                                    PYADAMAS_RC_OBJ_DATETIME);
    dt->magic = PYADAMAS_DT_MAGIC;
    dt->year = y;
    dt->month = mo;
    dt->day = d;
    dt->hour = h;
    dt->minute = mi;
    dt->second = s;
    dt->is_date = is_date;
    dt->microsecond = (int32_t)us;
    return dt;
}

PyAdamasDateTime* pa_datetime_now(int64_t is_date) {
    struct timespec ts;
    struct tm tmv;
    if (clock_gettime(CLOCK_REALTIME, &ts) || !localtime_r(&ts.tv_sec, &tmv))
        pa_raise_c("OverflowError", "current time out of range");
    int64_t us = kernel_rt_datetime_micro((int64_t)ts.tv_nsec);
    if (is_date) return dt_make(tmv.tm_year + 1900, tmv.tm_mon + 1, tmv.tm_mday, 0, 0, 0, 0, 1);
    return dt_make(tmv.tm_year + 1900, tmv.tm_mon + 1, tmv.tm_mday, tmv.tm_hour,
                   tmv.tm_min, tmv.tm_sec, us, 0);
}
MARK(pa_datetime_now);
