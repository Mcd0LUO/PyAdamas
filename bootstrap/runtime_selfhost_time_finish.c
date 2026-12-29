/* Clock, calendar and formatting wrappers closing runtime/rt_time.c (17/17 exports). */
#ifndef _XOPEN_SOURCE
#define _XOPEN_SOURCE 700
#endif
#include "rt_internal.h"
#include <errno.h>
#include <math.h>
#include <stdint.h>
#include <string.h>
#include <time.h>

extern double kernel_rt_time_ts_double(int64_t sec, int64_t nsec);
extern int64_t kernel_rt_time_ts_ns(int64_t sec, int64_t nsec);
extern int64_t kernel_rt_time_ts_status(double v);
extern int64_t kernel_rt_time_sleep_ok(double seconds);
extern int64_t kernel_rt_time_civil_days(int64_t y, int64_t m, int64_t d);
extern int64_t kernel_rt_time_month_days(int64_t y, int64_t m);
extern int64_t kernel_rt_time_wday(int64_t days);

#define MARK(fn) extern __typeof__(fn) pilot_##fn __attribute__((alias(#fn)))

double pa_time_time(void) {
    struct timespec ts;
    clock_gettime(CLOCK_REALTIME, &ts);
    return kernel_rt_time_ts_double((int64_t)ts.tv_sec, (int64_t)ts.tv_nsec);
}
MARK(pa_time_time);

int64_t pa_time_time_ns(void) {
    struct timespec ts;
    clock_gettime(CLOCK_REALTIME, &ts);
    return kernel_rt_time_ts_ns((int64_t)ts.tv_sec, (int64_t)ts.tv_nsec);
}
MARK(pa_time_time_ns);

int64_t pa_time_monotonic_ns(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return kernel_rt_time_ts_ns((int64_t)ts.tv_sec, (int64_t)ts.tv_nsec);
}
MARK(pa_time_monotonic_ns);

int64_t pa_time_perf_counter_ns(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return kernel_rt_time_ts_ns((int64_t)ts.tv_sec, (int64_t)ts.tv_nsec);
}
MARK(pa_time_perf_counter_ns);

double pa_time_process_time(void) {
    struct timespec ts;
    clock_gettime(CLOCK_PROCESS_CPUTIME_ID, &ts);
    return kernel_rt_time_ts_double((int64_t)ts.tv_sec, (int64_t)ts.tv_nsec);
}
MARK(pa_time_process_time);

double pa_time_monotonic(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return kernel_rt_time_ts_double((int64_t)ts.tv_sec, (int64_t)ts.tv_nsec);
}
MARK(pa_time_monotonic);

double pa_time_perf_counter(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return kernel_rt_time_ts_double((int64_t)ts.tv_sec, (int64_t)ts.tv_nsec);
}
MARK(pa_time_perf_counter);

void pa_time_sleep(double seconds) {
    if (!kernel_rt_time_sleep_ok(seconds))
        pa_raise_c("ValueError", "sleep length must be non-negative");
    struct timespec req;
    req.tv_sec = (time_t)seconds;
    req.tv_nsec = (long)((seconds - (double)req.tv_sec) * 1e9);
    if (req.tv_nsec < 0) req.tv_nsec = 0;
    while (nanosleep(&req, &req) != 0 && errno == EINTR) {
    }
}
MARK(pa_time_sleep);

static PyAdamasList* tm_to_tuple(const struct tm* t) {
    PyAdamasList* l = pa_list_new(9, 0);
    pa_list_append(l, (int64_t)t->tm_year + 1900, 0);
    pa_list_append(l, (int64_t)t->tm_mon + 1, 0);
    pa_list_append(l, (int64_t)t->tm_mday, 0);
    pa_list_append(l, (int64_t)t->tm_hour, 0);
    pa_list_append(l, (int64_t)t->tm_min, 0);
    pa_list_append(l, (int64_t)t->tm_sec, 0);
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
    t->tm_wday = (int)((v[6] + 1) % 7);
    t->tm_yday = (int)v[7] - 1;
    t->tm_isdst = (int)v[8];
}

static time_t timestamp_seconds(double secs) {
    int64_t st = kernel_rt_time_ts_status(secs);
    if (st == 1) pa_raise_c("ValueError", "Invalid value NaN (not a number)");
    if (st == 2) pa_raise_c("OverflowError", "timestamp out of range for platform time_t");
    return (time_t)floor(secs);
}

static PyAdamasList* time_fields(time_t tt, int local) {
    struct tm tmv;
    if (!(local ? localtime_r(&tt, &tmv) : gmtime_r(&tt, &tmv)))
        pa_raise_c("OSError", "timestamp out of range");
    return tm_to_tuple(&tmv);
}

PyAdamasList* pa_time_localtime_now(void) { return time_fields(time(NULL), 1); }
MARK(pa_time_localtime_now);

PyAdamasList* pa_time_gmtime_now(void) { return time_fields(time(NULL), 0); }
MARK(pa_time_gmtime_now);

PyAdamasList* pa_time_localtime_at(double secs) { return time_fields(timestamp_seconds(secs), 1); }
MARK(pa_time_localtime_at);

PyAdamasList* pa_time_gmtime_at(double secs) { return time_fields(timestamp_seconds(secs), 0); }
MARK(pa_time_gmtime_at);

PyAdamasList* pa_time_localtime(double secs) {
    return secs <= -1e299 ? pa_time_localtime_now() : pa_time_localtime_at(secs);
}
MARK(pa_time_localtime);

PyAdamasList* pa_time_gmtime(double secs) {
    return secs <= -1e299 ? pa_time_gmtime_now() : pa_time_gmtime_at(secs);
}
MARK(pa_time_gmtime);

PyAdamasList* pa_time_strptime(PyAdamasStr* s, PyAdamasStr* fmt) {
    struct tm tmv;
    memset(&tmv, 0, sizeof tmv);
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
        snprintf(buf, sizeof buf, "time data '%s' does not match format '%s'", s->data,
                 fmt->data);
        pa_raise_c("ValueError", buf);
    }
    int64_t dim = kernel_rt_time_month_days(year, mon);
    if (mday > dim) {
        snprintf(buf, sizeof buf, "day %lld must be in range 1..%lld for month %lld in year %lld",
                 (long long)mday, (long long)dim, (long long)mon, (long long)year);
        pa_raise_c("ValueError", buf);
    }
    int64_t days = kernel_rt_time_civil_days(year, mon, mday);
    tmv.tm_mday = (int)mday;
    tmv.tm_wday = (int)kernel_rt_time_wday(days);
    tmv.tm_yday = (int)(days - kernel_rt_time_civil_days(year, 1, 1));
    return tm_to_tuple(&tmv);
}
MARK(pa_time_strptime);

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
MARK(pa_time_strftime);

double pa_time_mktime(PyAdamasList* tm) {
    struct tm tmv;
    tuple_to_tm(tm, &tmv);
    if (!tm || tm->len <= 8) tmv.tm_isdst = -1;
    time_t r = mktime(&tmv);
    if (r == (time_t)-1) pa_raise_c("OverflowError", "mktime result out of range");
    return (double)r;
}
MARK(pa_time_mktime);
