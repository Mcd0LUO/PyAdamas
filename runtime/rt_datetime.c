#include "rt_internal.h"

#define PYADAMAS_DT_MAGIC 0x44544d4500000001LL    /* "DTME" */

struct PyAdamasDateTime {
    int64_t magic;
    int64_t year, month, day;
    int64_t hour, minute, second;
    int32_t is_date; /* 1 = date (no time fields), 0 = datetime */
    int32_t microsecond;
};
_Static_assert(sizeof(PyAdamasDateTime) == 64 && offsetof(PyAdamasDateTime, is_date) == 56,
               "datetime payload layout changed");

void dt_destroy(void* p) {
    (void)p; /* no pointer fields */
}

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
        (PyAdamasDateTime*)rc_alloc((int64_t)sizeof(PyAdamasDateTime), dt_destroy, NULL, PYADAMAS_RC_OBJ_DATETIME);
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

PyAdamasDateTime* pa_date_new(int64_t y, int64_t mo, int64_t d) {
    return dt_make(y, mo, d, 0, 0, 0, 0, 1);
}

PyAdamasDateTime* pa_datetime_new(int64_t y, int64_t mo, int64_t d, int64_t h, int64_t mi,
                                int64_t s) {
    return dt_make(y, mo, d, h, mi, s, 0, 0);
}

/* Seven integer fields do not fit the six-register generic SysV call ABI. */
PyAdamasDateTime* pa_datetime_new_fields(PyAdamasList* fields) {
    if (!fields || fields->len != 7) panic_c("invalid datetime field vector");
    const int64_t* f = fields->data;
    return dt_make(f[0], f[1], f[2], f[3], f[4], f[5], f[6], 0);
}

PyAdamasDateTime* pa_datetime_now(int64_t is_date) {
    struct timespec ts;
    struct tm tmv;
    if (clock_gettime(CLOCK_REALTIME, &ts) || !localtime_r(&ts.tv_sec, &tmv))
        pa_raise_c("OverflowError", "current time out of range");
    if (is_date) return pa_date_new(tmv.tm_year + 1900, tmv.tm_mon + 1, tmv.tm_mday);
    return dt_make(tmv.tm_year + 1900, tmv.tm_mon + 1, tmv.tm_mday, tmv.tm_hour,
                   tmv.tm_min, tmv.tm_sec, ts.tv_nsec / 1000, 0);
}

/* Gregorian days since 1970-01-01 (Howard Hinnant). */
static int64_t dt_days_from_civil(int64_t y, int64_t m, int64_t d) {
    y -= m <= 2;
    int64_t era = (y >= 0 ? y : y - 399) / 400;
    int64_t yoe = y - era * 400;
    int64_t doy = (153 * (m + (m > 2 ? -3 : 9)) + 2) / 5 + d - 1;
    int64_t doe = yoe * 365 + yoe / 4 - yoe / 100 + doy;
    return era * 146097 + doe - 719468;
}

/* Fields 0..5 are year through second. Weekday indices 6 and 7 are stable. */
int64_t pa_datetime_field(PyAdamasDateTime* dt, int64_t idx) {
    switch (idx) {
        case 0: return dt->year;
        case 1: return dt->month;
        case 2: return dt->day;
        case 3: return dt->hour;
        case 4: return dt->minute;
        case 5: return dt->second;
        case 6: {
            int64_t days = dt_days_from_civil(dt->year, dt->month, dt->day);
            return ((days + 3) % 7 + 7) % 7;  /* 1970-01-01 was Thursday. */
        }
        case 7: return pa_datetime_field(dt, 6) + 1;
        case 8:
            if (dt->is_date) pa_raise_c("AttributeError", "date has no microsecond");
            return dt->microsecond;
        default: return 0;
    }
}

static PyAdamasStr* dt_format(PyAdamasDateTime* dt, char separator) {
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

PyAdamasStr* pa_datetime_isoformat(PyAdamasDateTime* dt) { return dt_format(dt, 'T'); }
PyAdamasStr* pa_datetime_str(PyAdamasDateTime* dt) { return dt_format(dt, ' '); }

PyAdamasStr* pa_datetime_strftime(PyAdamasDateTime* dt, PyAdamasStr* fmt) {
    /* Replace naive %z/%Z with sentinels so strftime does not insert host timezone, then strip them. */
    const char* src = fmt ? fmt->data : "";
    int64_t slen = fmt ? fmt->len : 0;
    /* Allow six digits for %f, plus %E/%O and %z sentinels. */
    char* f = (char*)malloc((size_t)slen * 8 + 1);
    if (!f) panic_c("out of memory");
    int64_t fi = 0;
    for (int64_t i = 0; i < slen; ++i) {
        if (src[i] != '%') {
            f[fi++] = src[i];
            continue;
        }
        if (i + 1 < slen && src[i + 1] == '%') {
            f[fi++] = '%';
            f[fi++] = '%';
            ++i;
            continue;
        }
        if (i + 1 < slen && src[i + 1] == 'f') {
            snprintf(f + fi, 7, "%06d", dt->microsecond);
            fi += 6;
            ++i;
            continue;
        }
        int64_t j = i + 1;
        if (j < slen && (src[j] == 'E' || src[j] == 'O')) ++j;
        if (j < slen && (src[j] == 'z' || src[j] == 'Z')) {
            f[fi++] = '\x01';
            i = j;
            continue;
        }
        f[fi++] = src[i];
    }
    f[fi] = '\0';
    struct tm tmv;
    memset(&tmv, 0, sizeof tmv);
    tmv.tm_year = (int)dt->year - 1900;
    tmv.tm_mon = (int)dt->month - 1;
    tmv.tm_mday = (int)dt->day;
    tmv.tm_hour = (int)dt->hour;
    tmv.tm_min = (int)dt->minute;
    tmv.tm_sec = (int)dt->second;
    int64_t days = dt_days_from_civil(dt->year, dt->month, dt->day);
    tmv.tm_wday = (int)((days + 4) % 7);   /* 1970-01-01 was Thursday */
    if (tmv.tm_wday < 0) tmv.tm_wday += 7;
    tmv.tm_yday = (int)(days - dt_days_from_civil(dt->year, 1, 1));
    tmv.tm_isdst = 0;
    char buf[1024];
    size_t n = strftime(buf, sizeof buf, f, &tmv);
    free(f);
    /* Strip %z/%Z sentinels. */
    size_t w = 0;
    for (size_t i = 0; i < n; ++i)
        if (buf[i] != '\x01') buf[w++] = buf[i];
    return str_new(buf, (int64_t)w);
}


#define PYADAMAS_TD_MAGIC 0x54444c5400000001LL /* "TDLT" */

struct PyAdamasTimeDelta {
    int64_t magic;
    /* CPython normalized form: 0 <= seconds < 86400, 0 <= microseconds < 1000000. */
    int64_t days, seconds, microseconds;
};

void td_destroy(void* p) {
    (void)p; /* no pointer fields */
}

static void td_normalize(int64_t* d, int64_t* s, int64_t* us) {
    int64_t sec = *s + *us / 1000000;
    int64_t micro = *us % 1000000;
    if (micro < 0) {
        micro += 1000000;
        sec -= 1;
    }
    int64_t day = *d + sec / 86400;
    int64_t rem = sec % 86400;
    if (rem < 0) {
        rem += 86400;
        day -= 1;
    }
    *d = day;
    *s = rem;
    *us = micro;
}

PyAdamasTimeDelta* pa_timedelta_new(int64_t days, int64_t seconds, int64_t microseconds) {
    PyAdamasTimeDelta* td = (PyAdamasTimeDelta*)rc_alloc(
        (int64_t)sizeof(PyAdamasTimeDelta), td_destroy, NULL, PYADAMAS_RC_OBJ_TIMEDELTA);
    td->magic = PYADAMAS_TD_MAGIC;
    td->days = days;
    td->seconds = seconds;
    td->microseconds = microseconds;
    td_normalize(&td->days, &td->seconds, &td->microseconds);
    return td;
}

/* idx: 0=days, 1=seconds, 2=microseconds. */
int64_t pa_timedelta_field(PyAdamasTimeDelta* td, int64_t idx) {
    switch (idx) {
        case 0: return td->days;
        case 1: return td->seconds;
        case 2: return td->microseconds;
        default: return 0;
    }
}

int64_t pa_timedelta_cmp(PyAdamasTimeDelta* a, PyAdamasTimeDelta* b) {
    if (a->days != b->days) return a->days < b->days ? -1 : 1;
    if (a->seconds != b->seconds) return a->seconds < b->seconds ? -1 : 1;
    if (a->microseconds != b->microseconds) return a->microseconds < b->microseconds ? -1 : 1;
    return 0;
}

PyAdamasTimeDelta* pa_timedelta_add(PyAdamasTimeDelta* a, PyAdamasTimeDelta* b) {
    return pa_timedelta_new(a->days + b->days, a->seconds + b->seconds,
                            a->microseconds + b->microseconds);
}

PyAdamasTimeDelta* pa_timedelta_sub(PyAdamasTimeDelta* a, PyAdamasTimeDelta* b) {
    return pa_timedelta_new(a->days - b->days, a->seconds - b->seconds,
                            a->microseconds - b->microseconds);
}

PyAdamasTimeDelta* pa_timedelta_mul(PyAdamasTimeDelta* td, int64_t k) {
    return pa_timedelta_new(td->days * k, td->seconds * k, td->microseconds * k);
}

PyAdamasTimeDelta* pa_timedelta_neg(PyAdamasTimeDelta* td) {
    return pa_timedelta_new(-td->days, -td->seconds, -td->microseconds);
}

/* Use __int128 to prevent overflow when converting days * 86400e6 to microseconds. */
static __int128 td_total_us(const PyAdamasTimeDelta* td) {
    return ((__int128)td->days) * 86400000000LL + ((__int128)td->seconds) * 1000000LL +
           td->microseconds;
}

double pa_timedelta_total_seconds(PyAdamasTimeDelta* td) {
    /* Normalize before rounding: -1 us is not the floating sum -1 + 0.999999. */
    __int128 us = td_total_us(td);
    const __int128 exact = (__int128)1 << 53;
    if (us >= -exact && us <= exact) return (double)us / 1000000.0;
    return (double)(us / 1000000) + (double)(us % 1000000) / 1000000.0;
}

static PyAdamasTimeDelta* td_from_us(__int128 us) {
    const __int128 day = 86400000000LL;
    __int128 d = us / day;
    __int128 rem = us % day;
    if (rem < 0) {
        rem += day;
        --d;
    }
    return pa_timedelta_new((int64_t)d, (int64_t)(rem / 1000000), (int64_t)(rem % 1000000));
}

/* Floor division (round toward -inf for negatives). */
PyAdamasTimeDelta* pa_timedelta_floordiv_int(PyAdamasTimeDelta* td, int64_t k) {
    if (k == 0) pa_raise_c("ZeroDivisionError", "integer division or modulo by zero");
    __int128 us = td_total_us(td);
    __int128 q = us / k;
    if (us % k != 0 && ((us < 0) != (k < 0))) --q;
    return td_from_us(q);
}

/* Round half-to-even to microseconds (CPython semantics). */
PyAdamasTimeDelta* pa_timedelta_truediv_int(PyAdamasTimeDelta* td, int64_t k) {
    if (k == 0) pa_raise_c("ZeroDivisionError", "division by zero");
    __int128 us = td_total_us(td);
    int neg = (us < 0) != (k < 0);
    __int128 a = us < 0 ? -us : us;
    __int128 b = k < 0 ? -k : k;
    __int128 q = a / b;
    __int128 r = a % b;
    if (r * 2 > b || (r * 2 == b && (q & 1))) ++q;
    return td_from_us(neg ? -q : q);
}

int64_t pa_timedelta_floordiv_td(PyAdamasTimeDelta* a, PyAdamasTimeDelta* b) {
    __int128 ub = td_total_us(b);
    if (ub == 0) pa_raise_c("ZeroDivisionError", "integer division or modulo by zero");
    __int128 ua = td_total_us(a);
    __int128 q = ua / ub;
    if (ua % ub != 0 && ((ua < 0) != (ub < 0))) --q;
    return (int64_t)q;
}

double pa_timedelta_truediv_td(PyAdamasTimeDelta* a, PyAdamasTimeDelta* b) {
    __int128 ub = td_total_us(b);
    if (ub == 0) pa_raise_c("ZeroDivisionError", "division by zero");
    return (double)td_total_us(a) / (double)ub;
}

/* Seven values plus a presence mask distinguish omission from explicit negatives.
   Six-slot callers use the original sentinel protocol. */
PyAdamasDateTime* pa_datetime_replace(PyAdamasDateTime* dt, PyAdamasList* fields) {
    int64_t v[] = {dt->year, dt->month, dt->day, dt->hour, dt->minute, dt->second, dt->microsecond};
    if (fields && fields->len == 8) {
        int64_t present = fields->data[7];
        if (dt->is_date && (present & ~7))
            pa_raise_c("TypeError", "date.replace() does not accept time fields");
        for (int i = 0; i < 7; ++i)
            if (present & (1 << i)) v[i] = fields->data[i];
    } else if (fields && fields->len == 6) {
        for (int i = 0; i < 6; ++i)
            if (fields->data[i] >= 0) v[i] = fields->data[i];
    }
    if (dt->is_date) return pa_date_new(v[0], v[1], v[2]);
    return dt_make(v[0], v[1], v[2], v[3], v[4], v[5], v[6], 0);
}

/* Match CPython str(timedelta): omit days when 0, append .%06lld when microseconds != 0. */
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

static void civil_from_days(int64_t z, int64_t* y, int64_t* m, int64_t* d) {
    z += 719468;
    int64_t era = (z >= 0 ? z : z - 146096) / 146097;
    int64_t doe = z - era * 146097;
    int64_t yoe = (doe - doe / 1460 + doe / 36524 - doe / 146096) / 365;
    int64_t yy = yoe + era * 400;
    int64_t doy = doe - (365 * yoe + yoe / 4 - yoe / 100);
    int64_t mp = (5 * doy + 2) / 153;
    int64_t dd = doy - (153 * mp + 2) / 5 + 1;
    int64_t mm = mp + (mp < 10 ? 3 : -9);
    *y = yy + (mm <= 2);
    *m = mm;
    *d = dd;
}

/* datetime/date -> microseconds since 1970-01-01 00:00:00. */
static int64_t dt_epoch_us(PyAdamasDateTime* dt) {
    int64_t days = dt_days_from_civil(dt->year, dt->month, dt->day);
    int64_t secs = dt->hour * 3600 + dt->minute * 60 + dt->second;
    return days * 86400000000LL + secs * 1000000LL + dt->microsecond;
}

PyAdamasDateTime* pa_datetime_add_delta(PyAdamasDateTime* dt, PyAdamasTimeDelta* td,
                                        int64_t sub) {
    const int64_t day = 86400000000LL;
    /* A date uses normalized days only. Keep the sum wide until the range
       check: a valid timedelta can already exceed int64 microseconds. */
    __int128 delta = dt->is_date ? (__int128)td->days * day : td_total_us(td);
    __int128 sum = dt_epoch_us(dt) + (sub ? -delta : delta);
    if (sum < dt_days_from_civil(1, 1, 1) * day || sum >= dt_days_from_civil(10000, 1, 1) * day)
        pa_raise_c("OverflowError", "date value out of range");
    int64_t days = (int64_t)sum / day;
    int64_t rem = (int64_t)sum % day;
    if (rem < 0) { rem += day; --days; }
    int64_t y, m, d;
    civil_from_days(days, &y, &m, &d);
    int64_t secs = rem / 1000000;
    return dt_make(y, m, d, secs / 3600, (secs % 3600) / 60, secs % 60, rem % 1000000, dt->is_date);
}

PyAdamasTimeDelta* pa_datetime_diff(PyAdamasDateTime* a, PyAdamasDateTime* b) {
    int64_t us = dt_epoch_us(a) - dt_epoch_us(b);
    return pa_timedelta_new(us / 86400000000LL, (us % 86400000000LL) / 1000000LL,
                            us % 1000000LL);
}

int64_t pa_datetime_cmp(PyAdamasDateTime* a, PyAdamasDateTime* b) {
    int64_t va = dt_epoch_us(a);
    int64_t vb = dt_epoch_us(b);
    return va < vb ? -1 : (va > vb ? 1 : 0);
}
