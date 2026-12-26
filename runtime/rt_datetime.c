#include "rt_internal.h"

#include <dirent.h>
#include <errno.h>
#include <sys/stat.h>
#include <unistd.h>
#if defined(_WIN32)
#include <ctype.h>
#include "win_shim/utf8.h"
static inline int dt_is_sep(char c) { return c == '/' || c == '\\'; }
static inline int64_t dt_win_drive(const char* p, int64_t n) {
    if (n >= 2 && isalpha((unsigned char)p[0]) && p[1] == ':') return 2;
    return 0;
}
static int dt_win_stat_utf8(const char* path, struct _stat64* st) {
    size_t len = strlen(path);
    char* tmp = NULL;
    const char* target = path;
    while (len > 1 && dt_is_sep(path[len - 1])) {
        if (len == 3 && dt_win_drive(path, 3) == 2) break;
        --len;
    }
    if (path[len] != '\0') {
        tmp = (char*)malloc(len + 1);
        if (!tmp) { errno = ENOMEM; return -1; }
        memcpy(tmp, path, len);
        tmp[len] = '\0';
        target = tmp;
    }
    wchar_t* w = pa_win_path(target);
    free(tmp);
    if (!w) return -1;
    int rc = _wstat64(w, st);
    free(w);
    return rc;
}
#else
static inline int dt_is_sep(char c) { return c == '/'; }
#endif

#define PYADAMAS_DT_MAGIC 0x44544d4500000001LL    /* "DTME" */
#define PYADAMAS_PATH_MAGIC 0x5041544800000001LL  /* "PATH" */

struct PyAdamasDateTime {
    int64_t magic;
    int64_t year, month, day;
    int64_t hour, minute, second;
    int64_t is_date; /* 1 = date (no time fields), 0 = datetime */
};

struct PyAdamasPath {
    int64_t magic;
    PyAdamasStr* path; /* owned */
};

void dt_destroy(void* p) {
    (void)p; /* no pointer fields */
}

static PyAdamasDateTime* dt_make(int64_t y, int64_t mo, int64_t d, int64_t h, int64_t mi,
                             int64_t s, int64_t is_date) {
    if (mo < 1 || mo > 12) pa_raise_c("ValueError", "month must be in 1..12");
    static const int64_t kDays[12] = {31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31};
    int leap = (y % 4 == 0 && y % 100 != 0) || y % 400 == 0;
    int64_t dim = mo == 2 && leap ? 29 : kDays[mo - 1];
    if (d < 1 || d > dim) pa_raise_c("ValueError", "day is out of range for month");
    if (h < 0 || h > 23) pa_raise_c("ValueError", "hour must be in 0..23");
    if (mi < 0 || mi > 59) pa_raise_c("ValueError", "minute must be in 0..59");
    if (s < 0 || s > 59) pa_raise_c("ValueError", "second must be in 0..59");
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
    return dt;
}

PyAdamasDateTime* pa_date_new(int64_t y, int64_t mo, int64_t d) {
    return dt_make(y, mo, d, 0, 0, 0, 1);
}

PyAdamasDateTime* pa_datetime_new(int64_t y, int64_t mo, int64_t d, int64_t h, int64_t mi,
                                int64_t s) {
    return dt_make(y, mo, d, h, mi, s, 0);
}

PyAdamasDateTime* pa_datetime_now(int64_t is_date) {
    time_t t = time(NULL);
    struct tm tmv;
    localtime_r(&t, &tmv);
    if (is_date) return pa_date_new(tmv.tm_year + 1900, tmv.tm_mon + 1, tmv.tm_mday);
    return pa_datetime_new(tmv.tm_year + 1900, tmv.tm_mon + 1, tmv.tm_mday, tmv.tm_hour,
                             tmv.tm_min, tmv.tm_sec);
}

/* idx: 0=year, 1=month, 2=day, 3=hour, 4=minute, 5=second, 6=weekday (Mon=0), 7=isoweekday (Mon=1). */
int64_t pa_datetime_field(PyAdamasDateTime* dt, int64_t idx) {
    switch (idx) {
        case 0: return dt->year;
        case 1: return dt->month;
        case 2: return dt->day;
        case 3: return dt->hour;
        case 4: return dt->minute;
        case 5: return dt->second;
        case 6: {
            struct tm tmv;
            memset(&tmv, 0, sizeof tmv);
            tmv.tm_year = (int)dt->year - 1900;
            tmv.tm_mon = (int)dt->month - 1;
            tmv.tm_mday = (int)dt->day;
            time_t t = timegm(&tmv);
            struct tm out;
            gmtime_r(&t, &out);
            return out.tm_wday == 0 ? 6 : out.tm_wday - 1;
        }
        case 7: return pa_datetime_field(dt, 6) + 1;   // isoweekday: Mon=1
        default: return 0;
    }
}

PyAdamasStr* pa_datetime_isoformat(PyAdamasDateTime* dt) {
    char buf[64];
    int n;
    if (dt->is_date)
        n = snprintf(buf, sizeof buf, "%04lld-%02lld-%02lld", (long long)dt->year,
                     (long long)dt->month, (long long)dt->day);
    else
        n = snprintf(buf, sizeof buf, "%04lld-%02lld-%02lldT%02lld:%02lld:%02lld",
                     (long long)dt->year, (long long)dt->month, (long long)dt->day,
                     (long long)dt->hour, (long long)dt->minute, (long long)dt->second);
    return str_new(buf, n);
}

/* str()/print() uses space separator between date and time (unlike isoformat() "T"). */
PyAdamasStr* pa_datetime_str(PyAdamasDateTime* dt) {
    char buf[64];
    int n;
    if (dt->is_date)
        n = snprintf(buf, sizeof buf, "%04lld-%02lld-%02lld", (long long)dt->year,
                     (long long)dt->month, (long long)dt->day);
    else
        n = snprintf(buf, sizeof buf, "%04lld-%02lld-%02lld %02lld:%02lld:%02lld",
                     (long long)dt->year, (long long)dt->month, (long long)dt->day,
                     (long long)dt->hour, (long long)dt->minute, (long long)dt->second);
    return str_new(buf, n);
}

/* Howard Hinnant days_from_civil for accurate tm_wday and tm_yday in strftime. */
static int64_t dt_days_from_civil(int64_t y, int64_t m, int64_t d) {
    y -= m <= 2;
    int64_t era = (y >= 0 ? y : y - 399) / 400;
    int64_t yoe = y - era * 400;
    int64_t doy = (153 * (m + (m > 2 ? -3 : 9)) + 2) / 5 + d - 1;
    int64_t doe = yoe * 365 + yoe / 4 - yoe / 100 + doy;
    return era * 146097 + doe - 719468;
}

PyAdamasStr* pa_datetime_strftime(PyAdamasDateTime* dt, PyAdamasStr* fmt) {
    /* Replace naive %z/%Z with sentinels so strftime does not insert host timezone, then strip them. */
    const char* src = fmt ? fmt->data : "";
    int64_t slen = fmt ? fmt->len : 0;
    /* Room for %f -> 6 zeros (3x expansion) plus %E/%O and %z sentinels. */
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
            /* Format bare %f as "000000" (whole-second precision); leave %Ef/%Of literal (CPython). */
            memcpy(f + fi, "000000", 6);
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

double pa_timedelta_total_seconds(PyAdamasTimeDelta* td) {
    return (double)td->days * 86400.0 + (double)td->seconds + (double)td->microseconds / 1e6;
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

/* -1 keeps the existing field value. */
PyAdamasDateTime* pa_datetime_replace(PyAdamasDateTime* dt, PyAdamasList* fields) {
    int64_t y = dt->year, mo = dt->month, d = dt->day;
    int64_t h = dt->hour, mi = dt->minute, s = dt->second;
    if (fields && fields->len >= 6) {
        const int64_t* f = fields->data;
        if (f[0] >= 0) y = f[0];
        if (f[1] >= 0) mo = f[1];
        if (f[2] >= 0) d = f[2];
        if (f[3] >= 0) h = f[3];
        if (f[4] >= 0) mi = f[4];
        if (f[5] >= 0) s = f[5];
    }
    if (dt->is_date) return pa_date_new(y, mo, d);
    return pa_datetime_new(y, mo, d, h, mi, s);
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

/* Gregorian date <-> days since 1970-01-01 (Howard Hinnant). */
static int64_t days_from_civil(int64_t y, int64_t m, int64_t d) {
    y -= m <= 2;
    int64_t era = (y >= 0 ? y : y - 399) / 400;
    int64_t yoe = y - era * 400;
    int64_t doy = (153 * (m + (m > 2 ? -3 : 9)) + 2) / 5 + d - 1;
    int64_t doe = yoe * 365 + yoe / 4 - yoe / 100 + doy;
    return era * 146097 + doe - 719468;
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
    int64_t days = days_from_civil(dt->year, dt->month, dt->day);
    int64_t secs = dt->hour * 3600 + dt->minute * 60 + dt->second;
    return days * 86400000000LL + secs * 1000000LL;
}

PyAdamasDateTime* pa_datetime_add_delta(PyAdamasDateTime* dt, PyAdamasTimeDelta* td,
                                        int64_t sub) {
    int64_t sign = sub ? -1 : 1;
    if (dt->is_date) {
        // date + timedelta uses only days (CPython semantics).
        int64_t days = days_from_civil(dt->year, dt->month, dt->day) + sign * td->days;
        int64_t y, m, d;
        civil_from_days(days, &y, &m, &d);
        return pa_date_new(y, m, d);
    }
    int64_t us = dt_epoch_us(dt) + sign * (td->days * 86400000000LL +
                                            td->seconds * 1000000LL + td->microseconds);
    int64_t days = us / 86400000000LL;
    int64_t rem = us % 86400000000LL;
    if (rem < 0) {
        rem += 86400000000LL;
        --days;
    }
    int64_t y, m, d;
    civil_from_days(days, &y, &m, &d);
    int64_t secs = rem / 1000000LL;
    return pa_datetime_new(y, m, d, secs / 3600, (secs % 3600) / 60, secs % 60);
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


void path_destroy(void* p) {
    PyAdamasPath* pp = (PyAdamasPath*)p;
    if (pp->path) pa_rc_dec(pp->path);
}

/* Adopt a newly produced string (rc=1) without incrementing (use after str_alloc_raw/str_seal). */
static PyAdamasPath* pa_path_adopt(PyAdamasStr* s) {
    pa_gc_pin(s);
    PyAdamasPath* p = (PyAdamasPath*)rc_alloc((int64_t)sizeof(PyAdamasPath), path_destroy, NULL, PYADAMAS_RC_OBJ_PATH);
    p->magic = PYADAMAS_PATH_MAGIC;
    p->path = s;
    pa_gc_unpin(s);
    return p;
}

/* Normalize per CPython PurePosixPath: collapse "//", drop ".", trim trailing "/", keep "..". */
static PyAdamasStr* path_norm(const char* s, int64_t n) {
    if (!s || n <= 0) return pa_str_from_cstr(".");
#if defined(_WIN32)
    int64_t drv = dt_win_drive(s, n);
    char sep = (memchr(s, '\\', (size_t)n) != NULL) ? '\\' : '/';
    int absolute = n > drv && dt_is_sep(s[drv]);
    int64_t i = drv;
#else
    int64_t drv = 0;
    char sep = '/';
    int absolute = s[0] == '/';
    int64_t i = 0;
#endif
    char* buf = (char*)malloc((size_t)n + 3);
    if (!buf) pa_raise_c("MemoryError", "path normalization");
    int64_t k = 0;
    for (int64_t d = 0; d < drv; ++d) buf[k++] = s[d];
    int any = 0;
    while (i < n) {
        while (i < n && dt_is_sep(s[i])) ++i;
        int64_t st = i;
        while (i < n && !dt_is_sep(s[i])) ++i;
        int64_t len = i - st;
        if (len == 0) continue;
        if (len == 1 && s[st] == '.') continue;
        if (any) buf[k++] = sep;
        else if (absolute) buf[k++] = sep;
        memcpy(buf + k, s + st, (size_t)len);
        k += len;
        any = 1;
    }
    if (k == drv) buf[k++] = absolute ? sep : '.';
    buf[k] = 0;
    PyAdamasStr* out = pa_str_from_cstr(buf);
    free(buf);
    return out;
}

PyAdamasPath* pa_path_new(PyAdamasStr* s) {
    /* Pin borrowed/temporary arg s across rc_alloc so GC cannot sweep it before rc_inc. */
    pa_gc_pin(s);
    PyAdamasPath* p = (PyAdamasPath*)rc_alloc((int64_t)sizeof(PyAdamasPath), path_destroy, NULL, PYADAMAS_RC_OBJ_PATH);
    p->magic = PYADAMAS_PATH_MAGIC;
    /* Normalize on construction (PurePosixPath semantics). */
    p->path = s ? path_norm(s->data, s->len) : pa_str_from_cstr(".");
    pa_gc_unpin(s);
    return p;
}

/* Returns an owned reference. */
PyAdamasStr* pa_path_str(PyAdamasPath* p) {
    if (p->path) pa_rc_inc(p->path);
    return p->path;
}

/* Convert unknown path-like (str or Path) to an owned str; other types raise TypeError. */
PyAdamasStr* pa_any_path_str(int64_t v) {
    if (pa_unknown_is_heap(v)) {
        PyAdamasRc* h = (PyAdamasRc*)(uintptr_t)((uint64_t)v - (uint64_t)PYADAMAS_RC_HDR);
        if (h->kind == PYADAMAS_RC_OBJ_PATH) return pa_path_str((PyAdamasPath*)(uintptr_t)v);
        if (h->kind == PYADAMAS_RC_STR) {
            pa_rc_inc((void*)(uintptr_t)v);
            return (PyAdamasStr*)(uintptr_t)v;
        }
        pa_raise_c("TypeError", "expected str or Path object");
        return NULL;
    }
    pa_raise_c("TypeError", "expected str or Path object");
    return NULL;
}

/* Insert '/' only when neither side already has a separator. */
PyAdamasPath* pa_path_join(PyAdamasPath* p, PyAdamasStr* s) {
    /* Absolute RHS replaces LHS (CPython semantics). */
#if defined(_WIN32)
    if (s && s->len > 0 && (dt_win_drive(s->data, s->len) == 2 || dt_is_sep(s->data[0])))
        return pa_path_new(s);
#else
    if (s && s->len > 0 && s->data[0] == '/') return pa_path_new(s);
#endif
    PyAdamasStr* a = p->path;
    int64_t an = a ? a->len : 0;
    int64_t bn = s ? s->len : 0;
    int sep = an > 0 && bn > 0 && !dt_is_sep(a->data[an - 1]) && !dt_is_sep(s->data[0]);
#if defined(_WIN32)
    char sepch = (an > 0 && memchr(a->data, '\\', (size_t)an) != NULL) ? '\\' : '/';
#else
    char sepch = '/';
#endif
    PyAdamasStr* out = str_alloc_raw(an + bn + (sep ? 1 : 0));
    char* d = (char*)out->data;
    if (an) memcpy(d, a->data, (size_t)an);
    int64_t k = an;
    if (sep) d[k++] = sepch;
    if (bn) memcpy(d + k, s->data, (size_t)bn);
    return pa_path_adopt(str_seal_n(out, (a ? a->pub : 0) + (s ? s->pub : 0) + (sep ? 1 : 0)));
}

/* Start of final component (ignoring trailing separator). */
static int64_t path_last_seg(const char* s, int64_t n) {
#if defined(_WIN32)
    int64_t drv = dt_win_drive(s, n);
    int64_t end = n;
    while (end > drv && dt_is_sep(s[end - 1])) --end;
    int64_t i = end;
    while (i > drv && !dt_is_sep(s[i - 1])) --i;
    return i;
#else
    int64_t end = n;
    while (end > 0 && s[end - 1] == '/') --end;
    int64_t i = end;
    while (i > 0 && s[i - 1] != '/') --i;
    return i;
#endif
}

PyAdamasStr* pa_path_name(PyAdamasPath* p) {
    PyAdamasStr* s = p->path;
    int64_t n = s ? s->len : 0;
    if (n == 0) return str_new("", 0);
    int64_t i = path_last_seg(s->data, n);
    int64_t end = n;
    while (end > i && dt_is_sep(s->data[end - 1])) --end;
    return str_new(s->data + i, end - i);
}

PyAdamasStr* pa_path_suffix(PyAdamasPath* p) {
    PyAdamasStr* s = p->path;
    int64_t n = s ? s->len : 0;
    if (n == 0) return str_new("", 0);
    int64_t start = path_last_seg(s->data, n);
    int64_t end = n;
    while (end > start && dt_is_sep(s->data[end - 1])) --end;
    for (int64_t i = end - 1; i > start; --i)
        if (s->data[i] == '.') return str_new(s->data + i, end - i);
    return str_new("", 0);
}

PyAdamasPath* pa_path_with_suffix(PyAdamasPath* p, PyAdamasStr* suffix) {
    PyAdamasStr* s = p->path;
    int64_t n = s ? s->len : 0;
    int64_t start = path_last_seg(s->data, n);
    int64_t end = n;
    while (end > start && dt_is_sep(s->data[end - 1])) --end;
    int64_t cut = end;
    for (int64_t i = end - 1; i > start; --i)
        if (s->data[i] == '.') {
            cut = i;
            break;
        }
    int64_t sn = suffix ? suffix->len : 0;
    PyAdamasStr* out = str_alloc_raw(cut + sn);
    if (cut) memcpy((char*)out->data, s->data, (size_t)cut);
    if (sn) memcpy((char*)out->data + cut, suffix->data, (size_t)sn);
    return pa_path_adopt(str_seal(out));
}


// Path.with_name(name): replace final path component.
// Empty name, name with "/", empty path, or trailing "/" raise ValueError.
PyAdamasPath* pa_path_with_name(PyAdamasPath* p, PyAdamasStr* name) {
    PyAdamasStr* s = p->path;
    int64_t n = s ? s->len : 0;
    int64_t nn = name ? name->len : 0;
    if (nn == 0) pa_raise_c("ValueError", "empty name");
    for (int64_t i = 0; i < nn; ++i)
        if (dt_is_sep(name->data[i])) pa_raise_c("ValueError", "Invalid name");
    if (n == 0) pa_raise_c("ValueError", "empty path has no name");
    int64_t start = path_last_seg(s->data, n);
    int64_t end = n;
    while (end > start && dt_is_sep(s->data[end - 1])) --end;
    if (end == start) pa_raise_c("ValueError", "has an empty name");
    // CPython treats '.' and '..' as having no name (PurePath("").name == "").
    if (end - start == 1 && s->data[start] == '.')
        pa_raise_c("ValueError", "empty name");
    if (end - start == 2 && s->data[start] == '.' && s->data[start + 1] == '.')
        pa_raise_c("ValueError", "empty name");
    PyAdamasStr* out = str_alloc_raw(start + nn);
    if (start) memcpy((char*)out->data, s->data, (size_t)start);
    if (nn) memcpy((char*)out->data + start, name->data, (size_t)nn);
    return pa_path_adopt(str_seal(out));
}

PyAdamasList* pa_path_parts(PyAdamasPath* p) {
    PyAdamasStr* s = p->path;
    int64_t n = s ? s->len : 0;
    PyAdamasList* out = pa_list_new(0, 1);
    /* Pin out across str_new allocations inside loop. */
    pa_gc_pin(out);
    int64_t i = 0;
#if defined(_WIN32)
    int64_t drv = dt_win_drive(s->data, n);
    if (drv == 2) {
        if (n > 2 && dt_is_sep(s->data[2])) {
            pa_list_append(out, (int64_t)str_new(s->data, 3), 2);
            i = 3;
        } else {
            pa_list_append(out, (int64_t)str_new(s->data, 2), 2);
            i = 2;
        }
    } else if (n > 0 && dt_is_sep(s->data[0])) {
        pa_list_append(out, (int64_t)str_new(s->data, 1), 2);
        i = 1;
    }
#else
    if (n > 0 && s->data[0] == '/') {
        pa_list_append(out, (int64_t)str_new("/", 1), 2);
        i = 1;
    }
#endif
    while (i < n) {
        while (i < n && dt_is_sep(s->data[i])) ++i;
        int64_t start = i;
        while (i < n && !dt_is_sep(s->data[i])) ++i;
        int64_t len = i - start;
        if (len == 0) continue;
        if (len == 1 && s->data[start] == '.') continue;
        pa_list_append(out, (int64_t)str_new(s->data + start, len), 2);
    }
    pa_gc_unpin(out);
    return out;
}

PyAdamasStr* pa_path_stem(PyAdamasPath* p) {
    PyAdamasStr* s = p->path;
    int64_t n = s ? s->len : 0;
    if (n == 0) return str_new("", 0);
    int64_t start = path_last_seg(s->data, n);
    int64_t end = n;
    while (end > start && dt_is_sep(s->data[end - 1])) --end;
    for (int64_t i = end - 1; i > start; --i)
        if (s->data[i] == '.') return str_new(s->data + start, i - start);
    return str_new(s->data + start, end - start);
}

PyAdamasPath* pa_path_parent(PyAdamasPath* p) {
    PyAdamasStr* s = p->path;
    int64_t n = s ? s->len : 0;
#if defined(_WIN32)
    int64_t drv = dt_win_drive(s->data, n);
    int64_t root_end = (n > drv && dt_is_sep(s->data[drv])) ? drv + 1 : drv;
    int64_t end = n;
    while (end > root_end && dt_is_sep(s->data[end - 1])) --end;
    int64_t i = end;
    while (i > root_end && !dt_is_sep(s->data[i - 1])) --i;
    int64_t cut = i;
    while (cut > root_end && dt_is_sep(s->data[cut - 1])) --cut;
    if (cut == 0 && root_end > 0) cut = root_end;
#else
    int64_t end = n;
    while (end > 0 && s->data[end - 1] == '/') --end;
    int64_t i = end;
    while (i > 0 && s->data[i - 1] != '/') --i;
    int64_t cut = i;
    while (cut > 1 && s->data[cut - 1] == '/') --cut;
#endif
    PyAdamasStr* out = str_alloc_raw(cut);
    if (cut) memcpy((char*)out->data, s->data, (size_t)cut);
    return pa_path_adopt(str_seal(out));
}

static void path_parents_push(PyAdamasList* out, const char* data, int64_t n) {
    PyAdamasStr* s = str_alloc_raw(n);
    if (n > 0) memcpy((char*)s->data, data, (size_t)n);
    /* Adopt normalized parent slice directly without allocating another string. */
    pa_list_append(out, (int64_t)pa_path_adopt(str_seal(s)), 2);
}

/* Parents from immediate parent to root (relative paths end with "."). */
PyAdamasList* pa_path_parents(PyAdamasPath* p) {
    PyAdamasList* out = pa_list_new(0, 1);
    pa_gc_pin(out);
    PyAdamasStr* s = p ? p->path : NULL;
    int64_t n = s ? s->len : 0;
    char* buf = (char*)malloc((size_t)n + 2);
    if (!buf) {
        pa_gc_unpin(out);
        panic_c("out of memory");
    }
    if (n > 0) memcpy(buf, s->data, (size_t)n);
    buf[n] = 0;
    int64_t len = n;
    if (len <= 0) {
        buf[0] = '.';
        buf[1] = 0;
        len = 1;
    }
    while (1) {
        if (len == 1 && buf[0] == '.') break;
#if defined(_WIN32)
        int64_t drv = dt_win_drive(buf, len);
        if (drv == 2 && (len == 2 || (len == 3 && dt_is_sep(buf[2])))) break;
        int64_t root_end = (len > drv && dt_is_sep(buf[drv])) ? drv + 1 : drv;
        int64_t end = len;
        while (end > root_end && dt_is_sep(buf[end - 1])) --end;
        int64_t i = end;
        while (i > root_end && !dt_is_sep(buf[i - 1])) --i;
        int64_t cut = i;
        while (cut > root_end && dt_is_sep(buf[cut - 1])) --cut;
        if (cut == 0 && root_end > 0) cut = root_end;
#else
        if (len == 1 && buf[0] == '/') break;
        int64_t end = len;
        while (end > 0 && buf[end - 1] == '/') --end;
        int64_t i = end;
        while (i > 0 && buf[i - 1] != '/') --i;
        int64_t cut = i;
        while (cut > 1 && buf[cut - 1] == '/') --cut;
#endif
        if (cut == len) break;
        if (cut == 0) {
            path_parents_push(out, ".", 1);
            break;
        }
        path_parents_push(out, buf, cut);
        buf[cut] = 0;
        len = cut;
    }
    free(buf);
    pa_gc_unpin(out);
    return out;
}

static char* path_cstr(PyAdamasPath* p) {
    PyAdamasStr* s = p->path;
    int64_t n = s ? s->len : 0;
    char* b = (char*)malloc((size_t)n + 1);
    if (!b) panic_c("out of memory");
    if (n) memcpy(b, s->data, (size_t)n);
    b[n] = '\0';
    return b;
}

/* Compare component-by-component (PurePath._parts order, where absolute paths start with "/"). */
static int path_seg_next(const PyAdamasStr* s, int64_t* pos, const char** out,
                         int64_t* olen) {
    const int64_t n = s ? s->len : 0;
    const char* d = s ? s->data : NULL;
    int64_t p = *pos;
    if (p < n && dt_is_sep(d[p])) {
        *out = "/";
        *olen = 1;
        *pos = p + 1;
        return 1;
    }
    if (p >= n) return 0;
    const int64_t st = p;
    while (p < n && !dt_is_sep(d[p])) ++p;
    *out = d + st;
    *olen = p - st;
    *pos = p;
    return 1;
}

int pa_path_cmp(PyAdamasPath* a, PyAdamasPath* b) {
    const PyAdamasStr* x = a ? a->path : NULL;
    const PyAdamasStr* y = b ? b->path : NULL;
    int64_t xi = 0, yi = 0;
    for (;;) {
        const char* xs = NULL;
        const char* ys = NULL;
        int64_t xn = 0, yn = 0;
        const int hx = path_seg_next(x, &xi, &xs, &xn);
        const int hy = path_seg_next(y, &yi, &ys, &yn);
        if (!hx && !hy) return 0;
        if (!hx) return -1;
        if (!hy) return 1;
        const int64_t m = xn < yn ? xn : yn;
        const int c = m ? memcmp(xs, ys, (size_t)m) : 0;
        if (c != 0) return c < 0 ? -1 : 1;
        if (xn != yn) return xn < yn ? -1 : 1;
    }
}

int64_t pa_path_exists(PyAdamasPath* p) {
    char* c = path_cstr(p);
#if defined(_WIN32)
    struct _stat64 st;
    int ok = dt_win_stat_utf8(c, &st) == 0;
#else
    struct stat st;
    int ok = stat(c, &st) == 0;
#endif
    free(c);
    return ok ? 1 : 0;
}

int64_t pa_path_is_file(PyAdamasPath* p) {
    char* c = path_cstr(p);
#if defined(_WIN32)
    struct _stat64 st;
    int ok = dt_win_stat_utf8(c, &st) == 0 && S_ISREG(st.st_mode);
#else
    struct stat st;
    int ok = stat(c, &st) == 0 && S_ISREG(st.st_mode);
#endif
    free(c);
    return ok ? 1 : 0;
}

int64_t pa_path_is_dir(PyAdamasPath* p) {
    char* c = path_cstr(p);
#if defined(_WIN32)
    struct _stat64 st;
    int ok = dt_win_stat_utf8(c, &st) == 0 && S_ISDIR(st.st_mode);
#else
    struct stat st;
    int ok = stat(c, &st) == 0 && S_ISDIR(st.st_mode);
#endif
    free(c);
    return ok ? 1 : 0;
}

/* Read raw bytes (pub == len == byte count; content may not be valid UTF-8). */
static PyAdamasStr* path_read_all(PyAdamasPath* p) {
    char* c = path_cstr(p);
#if defined(_WIN32)
    wchar_t* w = pa_win_path(c);
    FILE* f = w ? _wfopen(w, L"rb") : NULL;
    free(w);
#else
    FILE* f = fopen(c, "rb");
#endif
    if (!f) {
        free(c);
        pa_raise_c("FileNotFoundError", "No such file or directory");
    }
    fseek(f, 0, SEEK_END);
    long sz = ftell(f);
    if (sz < 0) sz = 0;
    fseek(f, 0, SEEK_SET);
    PyAdamasStr* out = str_alloc_raw(sz);
    size_t got = sz ? fread((char*)out->data, 1, (size_t)sz, f) : 0;
    out->len = (int64_t)got;
    out->pub = (int64_t)got;
    fclose(f);
    free(c);
    return out;
}

/* Read text via pa_file_open/read for UTF-8 validation, errors policy, universal newlines,
   and code-point pub count. */
PyAdamasStr* pa_path_read_text(PyAdamasPath* p, PyAdamasStr* encoding,
                               PyAdamasStr* errors) {
    char* c = path_cstr(p);
    PyAdamasStr* path = str_new(c, (int64_t)strlen(c));
    free(c);
    PA_PIN_SCOPE(path);
    PyAdamasStr* mode = str_new("r", 1);
    PA_PIN_SCOPE(mode);
    /* newline=-1 selects universal newlines. */
    PyAdamasFile* f = pa_file_open(path, -1, mode, -1, -1, 1);
    PA_PIN_SCOPE(f);
    PyAdamasFile* volatile f_guard = f;
    void* h = pa_handler_push();
    if (PA_C_SETJMP(h) != 0) {
        pa_handler_leave(h);
        pa_file_close(f_guard);
        pa_exc_reraise();
    }
    pa_file_config(f, encoding, errors);
    PyAdamasStr* out = pa_file_read(f, -1);
    pa_handler_leave(h);
    pa_file_close(f);
    pa_rc_dec(path);
    pa_rc_dec(mode);
    return out;
}

int64_t pa_path_write_text(PyAdamasPath* p, PyAdamasStr* text) {
    char* c = path_cstr(p);
#if defined(_WIN32)
    wchar_t* w = pa_win_path(c);
    FILE* f = w ? _wfopen(w, L"wb") : NULL;
    free(w);
#else
    FILE* f = fopen(c, "wb");
#endif
    if (!f) {
        free(c);
        pa_raise_c("OSError", "cannot open file for writing");
    }
    if (text && text->len) fwrite(text->data, 1, (size_t)text->len, f);
    fclose(f);
    free(c);
    return 0;
}

/* Read raw bytes (pub == len == byte count). */
PyAdamasStr* pa_path_read_bytes(PyAdamasPath* p) {
    return path_read_all(p);
}

int64_t pa_path_write_bytes(PyAdamasPath* p, PyAdamasStr* data) {
    return pa_path_write_text(p, data);
}

int64_t pa_path_is_absolute(PyAdamasPath* p) {
    PyAdamasStr* s = p->path;
#if defined(_WIN32)
    if (!s || s->len <= 0) return 0;
    int64_t drv = dt_win_drive(s->data, s->len);
    return (drv == 2 && s->len > 2 && dt_is_sep(s->data[2])) ? 1 : 0;
#else
    return s && s->len > 0 && s->data[0] == '/' ? 1 : 0;
#endif
}

/* Base must be a component prefix of path, else ValueError. */
PyAdamasPath* pa_path_relative_to(PyAdamasPath* p, PyAdamasStr* base) {
    PyAdamasStr* s = p->path;
    int64_t n = s ? s->len : 0;
    int64_t bn = base ? base->len : 0;
    const char* sd = s ? s->data : "";
    const char* bd = base ? base->data : "";
    while (bn > 0 && dt_is_sep(bd[bn - 1])) --bn;
    int ok = n >= bn && (bn == 0 || memcmp(sd, bd, (size_t)bn) == 0);
    if (ok && n > bn && !dt_is_sep(sd[bn])) ok = 0;
    if (!ok) pa_raise_c("ValueError", "is not in the subpath of");
    int64_t off = bn < n ? bn + 1 : n;
    PyAdamasStr* out = str_alloc_raw(n - off);
    if (n > off) memcpy((char*)out->data, sd + off, (size_t)(n - off));
    return pa_path_adopt(str_seal(out));
}

/* Returns a new owned Path reference. */
static PyAdamasPath* path_clone(PyAdamasPath* p) {
    PyAdamasStr* s = p->path;
    PyAdamasStr* cp = str_alloc_raw(s ? s->len : 0);
    if (s && s->len) memcpy((char*)cp->data, s->data, (size_t)s->len);
    return pa_path_adopt(str_seal(cp));
}

/* Fall back to cwd + path when realpath fails (non-existent path). */
PyAdamasPath* pa_path_resolve(PyAdamasPath* p) {
    char* c = path_cstr(p);
#if defined(_WIN32)
    wchar_t* w = pa_win_path(c);
    wchar_t* full = w ? _wfullpath(NULL, w, 0) : NULL;
    free(w);
    if (full) {
        char* u = pa_win_utf8_from_wide(full);
        free(full);
        free(c);
        if (u) {
            PyAdamasStr* s = str_new(u, (int64_t)strlen(u));
            free(u);
            return pa_path_new(s);
        }
        return path_clone(p);
    }
    free(c);
    return path_clone(p);
#else
    char* r = realpath(c, NULL);
    if (r) {
        PyAdamasStr* s = str_new(r, (int64_t)strlen(r));
        free(r);
        free(c);
        return pa_path_new(s);
    }
    free(c);
    return path_clone(p);
#endif
}

PyAdamasPath* pa_path_absolute(PyAdamasPath* p) {
    PyAdamasStr* s = p->path;
    int64_t n = s ? s->len : 0;
#if defined(_WIN32)
    if (pa_path_is_absolute(p)) return path_clone(p);
    wchar_t* wcwd = _wgetcwd(NULL, 0);
    char* ucwd = wcwd ? pa_win_utf8_from_wide(wcwd) : NULL;
    free(wcwd);
    const char* cwd = ucwd ? ucwd : "";
    size_t cl = strlen(cwd);
    int sep = cl > 0 && !dt_is_sep(cwd[cl - 1]);
    PyAdamasStr* out = str_alloc_raw((int64_t)cl + (sep ? 1 : 0) + n);
    char* d = (char*)out->data;
    if (cl) memcpy(d, cwd, cl);
    if (sep) d[cl++] = '\\';
    if (n) memcpy(d + cl, s->data, (size_t)n);
    free(ucwd);
    return pa_path_adopt(str_seal(out));
#else
    if (n > 0 && s->data[0] == '/') return path_clone(p);
    char cwd[4096];
    if (!getcwd(cwd, sizeof cwd)) cwd[0] = '\0';
    PyAdamasStr* out = str_alloc_raw((int64_t)strlen(cwd) + 1 + n);
    char* d = (char*)out->data;
    size_t cl = strlen(cwd);
    memcpy(d, cwd, cl);
    d[cl] = '/';
    if (n) memcpy(d + cl + 1, s->data, (size_t)n);
    return pa_path_adopt(str_seal(out));
#endif
}

int64_t pa_path_touch(PyAdamasPath* p) {
    char* c = path_cstr(p);
#if defined(_WIN32)
    wchar_t* w = pa_win_path(c);
    FILE* f = w ? _wfopen(w, L"ab") : NULL;
    free(w);
#else
    FILE* f = fopen(c, "ab");
#endif
    if (!f) {
        free(c);
        pa_raise_c("OSError", "cannot touch file");
    }
    fclose(f);
    free(c);
    return 0;
}

/* dir + sep + name without duplicating trailing separator. */
static char* path_join_cstr(const char* dir, const char* name) {
    size_t dn = strlen(dir);
    size_t nn = strlen(name);
    int sep = dn > 0 && !dt_is_sep(dir[dn - 1]);
    char* b = (char*)malloc(dn + nn + (size_t)sep + 1);
    if (!b) panic_c("out of memory");
    memcpy(b, dir, dn);
    size_t k = dn;
#if defined(_WIN32)
    if (sep) b[k++] = (memchr(dir, '\\', dn) != NULL) ? '\\' : '/';
#else
    if (sep) b[k++] = '/';
#endif
    memcpy(b + k, name, nn);
    b[k + nn] = '\0';
    return b;
}

static void path_list_push(PyAdamasList* out, const char* full) {
    size_t n = strlen(full);
    PyAdamasStr* s = str_alloc_raw((int64_t)n);
    memcpy((char*)s->data, full, n);
    str_seal(s);
    /* Ownership of pa_path_new result transfers directly to list. */
    pa_list_append(out, (int64_t)pa_path_new(s), 2);
}

static int path_is_dot(const char* name) {
    return name[0] == '.' && (name[1] == '\0' || (name[1] == '.' && name[2] == '\0'));
}

PyAdamasList* pa_path_iterdir(PyAdamasPath* p) {
    char* c = path_cstr(p);
    DIR* d = opendir(c);
    if (!d) {
        free(c);
        pa_raise_c("FileNotFoundError", "No such file or directory");
    }
    PyAdamasList* out = pa_list_new(0, 1);
    /* Pin out across str_alloc/pa_path_new allocations inside path_list_push. */
    pa_gc_pin(out);
    struct dirent* e;
    while ((e = readdir(d)) != NULL) {
        if (path_is_dot(e->d_name)) continue;
        char* full = path_join_cstr(c, e->d_name);
        path_list_push(out, full);
        free(full);
    }
    closedir(d);
    free(c);
    pa_gc_unpin(out);
    return out;
}

/* Single-segment glob matching (* and ?; no character classes). */
static int path_pat_match(const char* p, int64_t pn, const char* s, int64_t sn) {
    int64_t pi = 0, si = 0, star = -1, mark = 0;
    while (si < sn) {
        if (pi < pn && (p[pi] == '?' || p[pi] == s[si])) {
            ++pi;
            ++si;
        } else if (pi < pn && p[pi] == '*') {
            star = pi++;
            mark = si;
        } else if (star >= 0) {
            pi = star + 1;
            si = ++mark;
        } else {
            return 0;
        }
    }
    while (pi < pn && p[pi] == '*') ++pi;
    return pi == pn;
}

typedef struct {
    const char* p;
    int64_t n;
} PatSeg;

static void glob_walk(const char* dir, const PatSeg* segs, int64_t nseg, int64_t idx,
                      PyAdamasList* out) {
    if (idx >= nseg) {
        path_list_push(out, dir);
        return;
    }
    const PatSeg* sg = &segs[idx];
    int last = idx == nseg - 1;

    /* ** matches zero or more directory segments. */
    if (sg->n == 2 && sg->p[0] == '*' && sg->p[1] == '*') {
        glob_walk(dir, segs, nseg, idx + 1, out);
        DIR* d = opendir(dir);
        if (!d) return;
        struct dirent* e;
        while ((e = readdir(d)) != NULL) {
            if (path_is_dot(e->d_name)) continue;
            char* sub = path_join_cstr(dir, e->d_name);
#if defined(_WIN32)
            struct _stat64 st;
            if (dt_win_stat_utf8(sub, &st) == 0 && S_ISDIR(st.st_mode)) glob_walk(sub, segs, nseg, idx, out);
#else
            struct stat st;
            if (stat(sub, &st) == 0 && S_ISDIR(st.st_mode)) glob_walk(sub, segs, nseg, idx, out);
#endif
            free(sub);
        }
        closedir(d);
        return;
    }

    DIR* d = opendir(dir);
    if (!d) return;
    struct dirent* e;
    while ((e = readdir(d)) != NULL) {
        if (path_is_dot(e->d_name)) continue;
        if (!path_pat_match(sg->p, sg->n, e->d_name, (int64_t)strlen(e->d_name))) continue;
        char* sub = path_join_cstr(dir, e->d_name);
        if (last) {
            path_list_push(out, sub);
        } else {
#if defined(_WIN32)
            struct _stat64 st;
            if (dt_win_stat_utf8(sub, &st) == 0 && S_ISDIR(st.st_mode)) glob_walk(sub, segs, nseg, idx + 1, out);
#else
            struct stat st;
            if (stat(sub, &st) == 0 && S_ISDIR(st.st_mode)) glob_walk(sub, segs, nseg, idx + 1, out);
#endif
        }
        free(sub);
    }
    closedir(d);
}

PyAdamasList* pa_path_glob(PyAdamasPath* p, PyAdamasStr* pattern) {
    /* Absolute patterns start at root; relative patterns start at self. */
#if defined(_WIN32)
    int64_t drv = dt_win_drive(pattern->data, pattern->len);
    int absolute = (drv == 2 && pattern->len > 2 && dt_is_sep(pattern->data[2])) ||
                   (pattern->len > 0 && dt_is_sep(pattern->data[0]));
    char* base = NULL;
    int64_t i = 0;
    if (absolute) {
        if (drv == 2) {
            base = (char*)malloc(4);
            if (!base) panic_c("out of memory");
            base[0] = pattern->data[0];
            base[1] = ':';
            base[2] = pattern->data[2];
            base[3] = '\0';
            i = 3;
        } else {
            base = (char*)malloc(2);
            if (!base) panic_c("out of memory");
            base[0] = pattern->data[0];
            base[1] = '\0';
            i = 1;
        }
    } else {
        base = path_cstr(p);
    }
#else
    int absolute = pattern->len > 0 && pattern->data[0] == '/';
    char* base = absolute ? NULL : path_cstr(p);
    if (absolute) {
        base = (char*)malloc(2);
        if (!base) panic_c("out of memory");
        base[0] = '/';
        base[1] = '\0';
    }
    int64_t i = 0;
#endif

    /* Split path segments, ignoring consecutive and trailing separators. */
    PatSeg segs[32];
    int64_t nseg = 0;
    int64_t n = pattern->len;
    while (i < n) {
        while (i < n && dt_is_sep(pattern->data[i])) ++i;
        int64_t st = i;
        while (i < n && !dt_is_sep(pattern->data[i])) ++i;
        if (i > st) {
            if (nseg >= 32) {
                free(base);
                pa_raise_c("ValueError", "pathlib: pattern has too many segments");
            }
            segs[nseg].p = pattern->data + st;
            segs[nseg].n = i - st;
            ++nseg;
        }
    }

    PyAdamasList* out = pa_list_new(0, 1);
    /* Pin out across recursive glob_walk allocations. */
    pa_gc_pin(out);
    if (nseg > 0) glob_walk(base, segs, nseg, 0, out);
    pa_gc_unpin(out);
    free(base);
    return out;
}

// Delegate rglob(pattern) to glob("**/" + pattern).
PyAdamasList* pa_path_rglob(PyAdamasPath* p, PyAdamasStr* pattern) {
    int64_t n = pattern ? pattern->len : 0;
    char* pref = (char*)malloc((size_t)n + 4);
    if (!pref) panic_c("out of memory");
    memcpy(pref, "**/", 3);
    if (n) memcpy(pref + 3, pattern->data, (size_t)n);
    PyAdamasStr* pre = str_new(pref, n + 3);
    free(pref);
    /* Pin pre across pa_path_glob allocations. */
    pa_gc_pin(pre);
    PyAdamasList* out = pa_path_glob(p, pre);
    pa_gc_unpin(pre);
    pa_rc_dec(pre);
    return out;
}

int64_t pa_path_mkdir(PyAdamasPath* p, int64_t mode, int64_t parents, int64_t exist_ok) {
    char* c = path_cstr(p);
#if defined(_WIN32)
    (void)mode;
    struct _stat64 st;
    int existed = dt_win_stat_utf8(c, &st) == 0;
    if (existed) {
        if (!S_ISDIR(st.st_mode) || !exist_ok) {
            free(c);
            pa_raise_c("FileExistsError", "File exists");
        }
        free(c);
        return 0;
    }

    if (!parents) {
        wchar_t* w = pa_win_path(c);
        int rc = w ? _wmkdir(w) : -1;
        int e = errno;
        free(w);
        free(c);
        if (rc != 0) pa_raise_c(e == ENOENT ? "FileNotFoundError" : "OSError", "cannot create directory");
        return 0;
    }

    int64_t n = (int64_t)strlen(c);
    int64_t start_i = dt_win_drive(c, n) == 2 ? 3 : 1;
    if (start_i > n) start_i = n;
    for (int64_t i = start_i; i <= n; ++i) {
        if (i != n && !dt_is_sep(c[i])) continue;
        char save = c[i];
        c[i] = '\0';
        if (c[0]) {
            wchar_t* w = pa_win_path(c);
            int rc = w ? _wmkdir(w) : -1;
            int e = errno;
            free(w);
            if (rc != 0 && e != EEXIST) {
                struct _stat64 st2;
                if (!(i < n && dt_win_stat_utf8(c, &st2) == 0 && S_ISDIR(st2.st_mode))) {
                    c[i] = save;
                    free(c);
                    pa_raise_c("OSError", "cannot create directory");
                }
            }
        }
        c[i] = save;
    }
    free(c);
    return 0;
#else
    struct stat st;
    int existed = stat(c, &st) == 0;
    if (existed) {
        if (!S_ISDIR(st.st_mode) || !exist_ok) {
            free(c);
            pa_raise_c("FileExistsError", "File exists");
        }
        free(c);
        return 0;
    }

    if (!parents) {
        if (mkdir(c, (mode_t)mode) != 0) {
            int e = errno;
            free(c);
            pa_raise_c(e == ENOENT ? "FileNotFoundError" : "OSError", "cannot create directory");
        }
        free(c);
        return 0;
    }

    int64_t n = (int64_t)strlen(c);
    for (int64_t i = 1; i <= n; ++i) {
        if (i != n && c[i] != '/') continue;
        char save = c[i];
        c[i] = '\0';
        if (c[0] && mkdir(c, (mode_t)mode) != 0 && errno != EEXIST) {
            c[i] = save;
            free(c);
            pa_raise_c("OSError", "cannot create directory");
        }
        c[i] = save;
    }
    free(c);
    return 0;
#endif
}
