/* Remaining pure datetime/timedelta wrappers (24/25 of runtime/rt_datetime.c;
   pa_datetime_now keeps clock_gettime/localtime_r in C). */
#include "rt_internal.h"
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

struct PyAdamasDateTime {
    int64_t magic;
    int64_t year, month, day;
    int64_t hour, minute, second;
    int32_t is_date;
    int32_t microsecond;
};
_Static_assert(sizeof(PyAdamasDateTime) == 64 && offsetof(PyAdamasDateTime, is_date) == 56,
               "datetime payload layout changed");

struct PyAdamasTimeDelta {
    int64_t magic;
    int64_t days, seconds, microseconds;
};

extern int64_t kernel_rt_dt_days_from_civil(int64_t y, int64_t m, int64_t d);
extern int64_t kernel_rt_dt_strftime_scan(const uint8_t* src, int64_t n, int64_t us,
                                          uint8_t* out, int64_t cap);
extern int64_t kernel_rt_dt_strip_sentinel(const uint8_t* src, int64_t n,
                                           uint8_t* out, int64_t cap);
extern int64_t kernel_rt_td_field_idx(int64_t days, int64_t secs, int64_t us, int64_t idx);

#define MARK(fn) extern __typeof__(fn) pilot_##fn __attribute__((alias(#fn)))

static PyAdamasStr* dt_fin_format(PyAdamasDateTime* dt, char separator) {
    char buf[64];
    int n = snprintf(buf, sizeof buf, "%04d-%02d-%02d", (int)dt->year, (int)dt->month, (int)dt->day);
    if (!dt->is_date) {
        n += snprintf(buf + n, sizeof buf - n, "%c%02d:%02d:%02d", separator,
                      (int)dt->hour, (int)dt->minute, (int)dt->second);
        if (dt->microsecond)
            n += snprintf(buf + n, sizeof buf - n, ".%06d", dt->microsecond);
    }
    return str_new(buf, n);
}

PyAdamasStr* pa_datetime_isoformat(PyAdamasDateTime* dt) {
    return dt_fin_format(dt, 'T');
}
MARK(pa_datetime_isoformat);

PyAdamasStr* pa_datetime_str(PyAdamasDateTime* dt) {
    return dt_fin_format(dt, ' ');
}
MARK(pa_datetime_str);

PyAdamasStr* pa_datetime_strftime(PyAdamasDateTime* dt, PyAdamasStr* fmt) {
    const uint8_t* src = (const uint8_t*)(fmt ? fmt->data : "");
    int64_t slen = fmt ? fmt->len : 0;
    int64_t fcap = slen * 8 + 1;
    char* f = (char*)malloc((size_t)fcap);
    if (!f) panic_c("out of memory");
    int64_t fi = kernel_rt_dt_strftime_scan(src, slen, dt->microsecond,
                                            (uint8_t*)f, fcap - 1);
    f[fi] = '\0';
    struct tm tmv;
    memset(&tmv, 0, sizeof tmv);
    tmv.tm_year = (int)dt->year - 1900;
    tmv.tm_mon = (int)dt->month - 1;
    tmv.tm_mday = (int)dt->day;
    tmv.tm_hour = (int)dt->hour;
    tmv.tm_min = (int)dt->minute;
    tmv.tm_sec = (int)dt->second;
    int64_t days = kernel_rt_dt_days_from_civil(dt->year, dt->month, dt->day);
    tmv.tm_wday = (int)((days + 4) % 7);
    if (tmv.tm_wday < 0) tmv.tm_wday += 7;
    tmv.tm_yday = (int)(days - kernel_rt_dt_days_from_civil(dt->year, 1, 1));
    tmv.tm_isdst = 0;
    char buf[1024];
    size_t n = strftime(buf, sizeof buf, f, &tmv);
    free(f);
    char cleaned[1024];
    int64_t w = kernel_rt_dt_strip_sentinel((const uint8_t*)buf, (int64_t)n,
                                            (uint8_t*)cleaned, (int64_t)sizeof cleaned);
    return str_new(cleaned, w);
}
MARK(pa_datetime_strftime);

int64_t pa_timedelta_field(PyAdamasTimeDelta* td, int64_t idx) {
    return kernel_rt_td_field_idx(td->days, td->seconds, td->microseconds, idx);
}
MARK(pa_timedelta_field);

static inline __int128 td_fin_total_us(const PyAdamasTimeDelta* td) {
    return ((__int128)td->days) * 86400000000LL + ((__int128)td->seconds) * 1000000LL +
           td->microseconds;
}

static inline PyAdamasTimeDelta* td_fin_from_us(__int128 us) {
    const __int128 day = 86400000000LL;
    __int128 d = us / day;
    __int128 rem = us % day;
    if (rem < 0) {
        rem += day;
        --d;
    }
    return pa_timedelta_new((int64_t)d, (int64_t)(rem / 1000000), (int64_t)(rem % 1000000));
}

PyAdamasTimeDelta* pa_timedelta_floordiv_int(PyAdamasTimeDelta* td, int64_t k) {
    if (k == 0) pa_raise_c("ZeroDivisionError", "integer division or modulo by zero");
    __int128 us = td_fin_total_us(td);
    __int128 q = us / k;
    if (us % k != 0 && ((us < 0) != (k < 0))) --q;
    return td_fin_from_us(q);
}
MARK(pa_timedelta_floordiv_int);

PyAdamasTimeDelta* pa_timedelta_truediv_int(PyAdamasTimeDelta* td, int64_t k) {
    if (k == 0) pa_raise_c("ZeroDivisionError", "division by zero");
    __int128 us = td_fin_total_us(td);
    int neg = (us < 0) != (k < 0);
    __int128 a = us < 0 ? -us : us;
    __int128 b = k < 0 ? -k : k;
    __int128 q = a / b;
    __int128 r = a % b;
    if (r * 2 > b || (r * 2 == b && (q & 1))) ++q;
    return td_fin_from_us(neg ? -q : q);
}
MARK(pa_timedelta_truediv_int);

int64_t pa_timedelta_floordiv_td(PyAdamasTimeDelta* a, PyAdamasTimeDelta* b) {
    __int128 ub = td_fin_total_us(b);
    if (ub == 0) pa_raise_c("ZeroDivisionError", "integer division or modulo by zero");
    __int128 ua = td_fin_total_us(a);
    __int128 q = ua / ub;
    if (ua % ub != 0 && ((ua < 0) != (ub < 0))) --q;
    return (int64_t)q;
}
MARK(pa_timedelta_floordiv_td);

double pa_timedelta_truediv_td(PyAdamasTimeDelta* a, PyAdamasTimeDelta* b) {
    __int128 ub = td_fin_total_us(b);
    if (ub == 0) pa_raise_c("ZeroDivisionError", "division by zero");
    return (double)td_fin_total_us(a) / (double)ub;
}
MARK(pa_timedelta_truediv_td);

PyAdamasStr* pa_timedelta_str(PyAdamasTimeDelta* td) {
    char buf[128];
    int64_t h = td->seconds / 3600;
    int64_t m = (td->seconds % 3600) / 60;
    int64_t s = td->seconds % 60;
    int n;
    if (td->days != 0) {
        n = snprintf(buf, sizeof buf, "%lld day%s, %lld:%02lld:%02lld", (long long)td->days,
                     (td->days == 1 || td->days == -1) ? "" : "s", (long long)h,
                     (long long)m, (long long)s);
    } else {
        n = snprintf(buf, sizeof buf, "%lld:%02lld:%02lld", (long long)h, (long long)m,
                     (long long)s);
    }
    if (td->microseconds != 0 && n > 0 && n < (int)sizeof buf)
        n += snprintf(buf + n, sizeof buf - (size_t)n, ".%06lld",
                      (long long)td->microseconds);
    return str_new(buf, (int64_t)n);
}
MARK(pa_timedelta_str);
