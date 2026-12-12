// rt_time.c —— time 模块
// strptime(3) 是 XSI 扩展：没有这个宏时 glibc 只声明 strftime（-Werror 会拦下）。
#ifndef _XOPEN_SOURCE
#define _XOPEN_SOURCE 700
#endif
#include "rt_internal.h"

#include <errno.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

#if defined(_WIN32)
/* MinGW 的 <time.h> 不声明 strptime（XSI 扩展，实现在 win_shim.c）。
   不声明就调用是隐式声明 —— 交叉编译告警，而且是未定义行为。 */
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

/* perf_counter 与 monotonic 同源（CPython 在 Linux 上也用 CLOCK_MONOTONIC）。 */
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


/* ── struct_time：本项目用「9 元 int 元组」表示（CPython 也有下标访问）──
   字段顺序与 struct_time 一致：year, mon, mday, hour, min, sec, wday, yday,
   isdst；与 CPython 的差异是 t.tm_year 这类字段名不可用（用 t[0]），
   见 docs/stdlib-gaps.md。 */
static PyAdamasList* tm_to_tuple(const struct tm* t) {
    PyAdamasList* l = pa_list_new(9, 0);
    pa_list_append(l, (int64_t)t->tm_year + 1900, 0);
    pa_list_append(l, (int64_t)t->tm_mon + 1, 0);
    pa_list_append(l, (int64_t)t->tm_mday, 0);
    pa_list_append(l, (int64_t)t->tm_hour, 0);
    pa_list_append(l, (int64_t)t->tm_min, 0);
    pa_list_append(l, (int64_t)t->tm_sec, 0);
    /* CPython struct_time：tm_wday 周一=0（glibc 周日=0），tm_yday 1-based。 */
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
    t->tm_wday = (int)((v[6] + 1) % 7);  /* CPython(周一=0) -> glibc(周日=0) */
    t->tm_yday = (int)v[7] - 1;
    t->tm_isdst = (int)v[8];
}

PyAdamasList* pa_time_localtime(double secs) {
    struct tm tmv;
    time_t tt;
    if (secs <= -1e299) tt = time(NULL);
    else tt = (time_t)secs;
    localtime_r(&tt, &tmv);
    return tm_to_tuple(&tmv);
}

PyAdamasList* pa_time_gmtime(double secs) {
    struct tm tmv;
    time_t tt;
    if (secs <= -1e299) tt = time(NULL);
    else tt = (time_t)secs;
    gmtime_r(&tt, &tmv);
    return tm_to_tuple(&tmv);
}


/* 公历 → 1970-01-01 起的天数（Howard Hinnant 的 days_from_civil）。
   rt_datetime.c 里也有一份：两个 TU 各自静态，且这里**不能用 mktime**
   （会引入本地时区/夏令时，结果随环境变）。 */
static int64_t time_days_from_civil(int64_t y, int64_t m, int64_t d) {
    y -= m <= 2;
    int64_t era = (y >= 0 ? y : y - 399) / 400;
    int64_t yoe = y - era * 400;
    int64_t doy = (153 * (m + (m > 2 ? -3 : 9)) + 2) / 5 + d - 1;
    int64_t doe = yoe * 365 + yoe / 4 - yoe / 100 + doy;
    return era * 146097 + doe - 719468;
}

/* 某年某月的天数（闰年规则与 rt_datetime.c 的 dt_make 一致）。 */
static int64_t time_month_days(int64_t y, int64_t m) {
    static const int64_t kDays[12] = {31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31};
    if (m == 2) {
        int leap = (y % 4 == 0 && y % 100 != 0) || y % 400 == 0;
        return leap ? 29 : 28;
    }
    return kDays[m - 1];
}

/* 格式串里是否有 %Z/%z（跳过 %% 与 %E/%O 修饰）。有的话 isdst 用平台解析结果，
   否则按 CPython 报 -1（未知），避免把 memset 的 0 当成“标准时间”。 */
static int time_fmt_has_tz(const char* f) {
    for (; *f; ++f) {
        if (*f != '%') continue;
        ++f;
        if (*f == '%') continue;
        if (*f == 'E' || *f == 'O') ++f;
        if (*f == 'z' || *f == 'Z') return 1;
    }
    return 0;
}

/* time.strptime(s, fmt)（0.518）：C 的 strptime 填 struct tm，再展开成 9 个 int 的
   list（顺序与 localtime/gmtime 一致）。解析失败抛 ValueError（CPython 的文本是
   "time data '...' does not match format '...'"）。

   0.953（P2）补三处与 CPython 的差异：
     1. 平台 strptime 不保证填派生字段（glibc 不填 tm_yday，MinGW 桩两个都不填；
        tm_wday 还是周日=0），这里统一按公历日期算 wday（周一=0）/yday（1-based）；
     2. 没有 %Z/%z 时 isdst 一律 -1（“未知”），与 CPython 的 struct_time 一致；
     3. 格式串必须吃完输入（尾部余串报 "unconverted data remains: ..."），并校验
        月/日/时分秒范围（含闰年；Win64 桩以前接受 13 月、0 日、2 月 30 日）。 */
PyAdamasList* pa_time_strptime(PyAdamasStr* s, PyAdamasStr* fmt) {
    struct tm tmv;
    memset(&tmv, 0, sizeof tmv);
    /* strptime 不碰的字段保持 CPython 的缺省值 1900-01-01 00:00:00。 */
    tmv.tm_year = 70;
    tmv.tm_mday = 1;
    const char* rest = strptime(s->data, fmt->data, &tmv);
    char buf[512];
    if (!rest) {
        snprintf(buf, sizeof buf, "time data '%s' does not match format '%s'", s->data,
                 fmt->data);
        pa_raise_c("ValueError", buf);
    }
    if (*rest) {
        /* CPython 要求格式串与输入完全匹配；以前只判 NULL，日期后的垃圾被静默忽略。 */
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
        /* 平台 strptime 正常会先拒掉；Win64 桩以前不校验，这里统一兜底。 */
        snprintf(buf, sizeof buf, "time data '%s' does not match format '%s'", s->data,
                 fmt->data);
        pa_raise_c("ValueError", buf);
    }
    int64_t dim = time_month_days(year, mon);
    if (mday > dim) {
        /* 与 CPython 同日期的报错文本一致（如 2 月 30 日）。 */
        snprintf(buf, sizeof buf, "day %lld must be in range 1..%lld for month %lld in year %lld",
                 (long long)mday, (long long)dim, (long long)mon, (long long)year);
        pa_raise_c("ValueError", buf);
    }
    int64_t days = time_days_from_civil(year, mon, mday);
    int64_t wday = (days + 3) % 7; /* 1970-01-01 是周四，CPython 的周一=0 */
    if (wday < 0) wday += 7;
    int64_t yday = days - time_days_from_civil(year, 1, 1) + 1;
    int64_t isdst = time_fmt_has_tz(fmt->data) ? (int64_t)tmv.tm_isdst : -1;
    PyAdamasList* l = pa_list_new(9, 0);
    pa_list_append(l, year, 0);
    pa_list_append(l, mon, 0);
    pa_list_append(l, mday, 0);
    pa_list_append(l, hour, 0);
    pa_list_append(l, minute, 0);
    pa_list_append(l, sec, 0);
    pa_list_append(l, wday, 0);
    pa_list_append(l, yday, 0);
    pa_list_append(l, isdst, 0);
    return l;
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
