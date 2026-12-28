// Required to expose XSI strptime(3) under glibc.
#ifndef _XOPEN_SOURCE
#define _XOPEN_SOURCE 700
#endif
#include "rt_internal.h"

#include <errno.h>
#include <math.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

#if defined(_WIN32)
/* MinGW <time.h> omits strptime (provided by win_shim.c); declare it explicitly. */
char* strptime(const char* s, const char* fmt, struct tm* tm);
#endif

static double ts_to_double(const struct timespec* ts) {
    return (double)ts->tv_sec + (double)ts->tv_nsec / 1e9;
}

double pa_time_time(void) {
    struct timespec ts;
    clock_gettime(CLOCK_REALTIME, &ts);
    return ts_to_double(&ts);
}

static int64_t ts_to_ns(const struct timespec* ts) {
    return (int64_t)ts->tv_sec * 1000000000LL + (int64_t)ts->tv_nsec;
}

int64_t pa_time_time_ns(void) {
    struct timespec ts;
    clock_gettime(CLOCK_REALTIME, &ts);
    return ts_to_ns(&ts);
}

int64_t pa_time_monotonic_ns(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return ts_to_ns(&ts);
}

/* Matches CLOCK_MONOTONIC on Linux like CPython. */
int64_t pa_time_perf_counter_ns(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return ts_to_ns(&ts);
}

double pa_time_process_time(void) {
    struct timespec ts;
    clock_gettime(CLOCK_PROCESS_CPUTIME_ID, &ts);
    return ts_to_double(&ts);
}

double pa_time_monotonic(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return ts_to_double(&ts);
}

double pa_time_perf_counter(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return ts_to_double(&ts);
}

void pa_time_sleep(double seconds) {
    if (!(seconds >= 0.0)) pa_raise_c("ValueError", "sleep length must be non-negative");
    struct timespec req;
    req.tv_sec = (time_t)seconds;
    req.tv_nsec = (long)((seconds - (double)req.tv_sec) * 1e9);
    if (req.tv_nsec < 0) req.tv_nsec = 0;
    while (nanosleep(&req, &req) != 0 && errno == EINTR) {
    }
}


/* Represented as a 9-element int tuple (year, mon, mday, hour, min, sec, wday, yday, isdst). */
static PyAdamasList* tm_to_tuple(const struct tm* t) {
    PyAdamasList* l = pa_list_new(9, 0);
    pa_list_append(l, (int64_t)t->tm_year + 1900, 0);
    pa_list_append(l, (int64_t)t->tm_mon + 1, 0);
    pa_list_append(l, (int64_t)t->tm_mday, 0);
    pa_list_append(l, (int64_t)t->tm_hour, 0);
    pa_list_append(l, (int64_t)t->tm_min, 0);
    pa_list_append(l, (int64_t)t->tm_sec, 0);
    /* CPython tm_wday is Monday=0 (glibc is Sunday=0); tm_yday is 1-based. */
    pa_list_append(l, (int64_t)((t->tm_wday + 6) % 7), 0);
    pa_list_append(l, (int64_t)t->tm_yday + 1, 0);
    pa_list_append(l, (int64_t)t->tm_isdst, 0);
    return l;
}

static void tuple_to_tm(PyAdamasList* l, struct tm* t) {
    memset(t, 0, sizeof *t);
    int64_t v[9] = {1970, 1, 1, 0, 0, 0, 0, 0, 0};
    if (l) {
        for (int64_t i = 0; i < 9 && i < l->len; ++i) v[i] = l->data[i];
    }
    t->tm_year = (int)v[0] - 1900;
    t->tm_mon = (int)v[1] - 1;
    t->tm_mday = (int)v[2];
    t->tm_hour = (int)v[3];
    t->tm_min = (int)v[4];
    t->tm_sec = (int)v[5];
    t->tm_wday = (int)((v[6] + 1) % 7);  /* CPython (Mon=0) -> glibc (Sun=0) */
    t->tm_yday = (int)v[7] - 1;
    t->tm_isdst = (int)v[8];
}

static time_t timestamp_seconds(double secs) {
    if (isnan(secs)) pa_raise_c("ValueError", "Invalid value NaN (not a number)");
    /* Both target ABIs use signed time_t. Check before casting; INT64_MAX
       rounds up to the invalid upper endpoint in double precision. */
    double limit = sizeof(time_t) == 8 ? 0x1p63 : 0x1p31;
    if (secs < -limit || secs >= limit)
        pa_raise_c("OverflowError", "timestamp out of range for platform time_t");
    return (time_t)floor(secs);
}

static PyAdamasList* time_fields(time_t tt, int local) {
    struct tm tmv;
    if (!(local ? localtime_r(&tt, &tmv) : gmtime_r(&tt, &tmv)))
        pa_raise_c("OSError", "timestamp out of range");
    return tm_to_tuple(&tmv);
}

PyAdamasList* pa_time_localtime_now(void) { return time_fields(time(NULL), 1); }
PyAdamasList* pa_time_gmtime_now(void) { return time_fields(time(NULL), 0); }
PyAdamasList* pa_time_localtime_at(double secs) { return time_fields(timestamp_seconds(secs), 1); }
PyAdamasList* pa_time_gmtime_at(double secs) { return time_fields(timestamp_seconds(secs), 0); }

/* Only legacy emitters encode the current time as a numeric sentinel. */
PyAdamasList* pa_time_localtime(double secs) {
    return secs <= -1e299 ? pa_time_localtime_now() : pa_time_localtime_at(secs);
}

PyAdamasList* pa_time_gmtime(double secs) {
    return secs <= -1e299 ? pa_time_gmtime_now() : pa_time_gmtime_at(secs);
}


/* Gregorian date -> days since 1970-01-01 (Howard Hinnant days_from_civil).
   Avoids mktime so local timezone/DST never affects the result. */
static int64_t time_days_from_civil(int64_t y, int64_t m, int64_t d) {
    y -= m <= 2;
    int64_t era = (y >= 0 ? y : y - 399) / 400;
    int64_t yoe = y - era * 400;
    int64_t doy = (153 * (m + (m > 2 ? -3 : 9)) + 2) / 5 + d - 1;
    int64_t doe = yoe * 365 + yoe / 4 - yoe / 100 + doy;
    return era * 146097 + doe - 719468;
}

static int64_t time_month_days(int64_t y, int64_t m) {
    static const int64_t kDays[12] = {31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31};
    if (m == 2) {
        int leap = (y % 4 == 0 && y % 100 != 0) || y % 400 == 0;
        return leap ? 29 : 28;
    }
    return kDays[m - 1];
}

/* Compute derived fields via Gregorian math; platform strptime may omit them. */
PyAdamasList* pa_time_strptime(PyAdamasStr* s, PyAdamasStr* fmt) {
    struct tm tmv;
    memset(&tmv, 0, sizeof tmv);
    /* Keep CPython defaults (1900-01-01 00:00:00) for fields untouched by strptime. */
    tmv.tm_isdst = -1;
    tmv.tm_mday = 1;
    const char* rest = strptime(s->data, fmt->data, &tmv);
    char buf[512];
    if (!rest) {
        snprintf(buf, sizeof buf, "time data '%s' does not match format '%s'", s->data,
                 fmt->data);
        pa_raise_c("ValueError", buf);
    }
    if (*rest) {
        /* Require full match of format against input (CPython semantics). */
        snprintf(buf, sizeof buf, "unconverted data remains: %s", rest);
        pa_raise_c("ValueError", buf);
    }
    int64_t year = (int64_t)tmv.tm_year + 1900;
    int64_t mon = (int64_t)tmv.tm_mon + 1;
    int64_t mday = tmv.tm_mday ? (int64_t)tmv.tm_mday : 1;
    int64_t hour = (int64_t)tmv.tm_hour;
    int64_t minute = (int64_t)tmv.tm_min;
    int64_t sec = (int64_t)tmv.tm_sec;
    if (mon < 1 || mon > 12 || mday < 1 || hour < 0 || hour > 23 || minute < 0 ||
        minute > 59 || sec < 0 || sec > 61) {
        /* Validate date ranges uniformly across platforms and shims. */
        snprintf(buf, sizeof buf, "time data '%s' does not match format '%s'", s->data,
                 fmt->data);
        pa_raise_c("ValueError", buf);
    }
    int64_t dim = time_month_days(year, mon);
    if (mday > dim) {
        snprintf(buf, sizeof buf, "day %lld must be in range 1..%lld for month %lld in year %lld",
                 (long long)mday, (long long)dim, (long long)mon, (long long)year);
        pa_raise_c("ValueError", buf);
    }
    int64_t days = time_days_from_civil(year, mon, mday);
    tmv.tm_mday = (int)mday;
    tmv.tm_wday = (int)(((days + 4) % 7 + 7) % 7); /* 1970-01-01 was Thursday */
    tmv.tm_yday = (int)(days - time_days_from_civil(year, 1, 1));
    return tm_to_tuple(&tmv);
}
PyAdamasStr* pa_time_strftime(PyAdamasStr* fmt, PyAdamasList* tm) {
    struct tm tmv;
    if (tm) {
        tuple_to_tm(tm, &tmv);
    } else {
        time_t now = time(NULL);
        localtime_r(&now, &tmv);
    }
    char buf[1024];
    size_t n = strftime(buf, sizeof buf, fmt->data, &tmv);
    return str_new(buf, (int64_t)n);
}

double pa_time_mktime(PyAdamasList* tm) {
    struct tm tmv;
    tuple_to_tm(tm, &tmv);
    if (!tm || tm->len <= 8) tmv.tm_isdst = -1;
    time_t r = mktime(&tmv);
    if (r == (time_t)-1) pa_raise_c("OverflowError", "mktime result out of range");
    return (double)r;
}
