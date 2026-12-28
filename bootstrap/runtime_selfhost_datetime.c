/* P2-04: datetime and timedelta pure calendar/arithmetic kernels.
   now/strftime and formatting stay on the original C path. */
#include "rt_internal.h"

#define PYADAMAS_DT_MAGIC 0x44544d4500000001LL /* "DTME" */
#define PYADAMAS_TD_MAGIC 0x54444c5400000001LL /* "TDLT" */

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

extern void dt_destroy(void* p);
extern void td_destroy(void* p);

extern int64_t kernel_rt_dt_validate(const int64_t* fields, int64_t n);
extern int64_t kernel_rt_dt_weekday(int64_t y, int64_t mo, int64_t d);
extern int64_t kernel_rt_words_cmp(const int64_t* a, const int64_t* b, int64_t n);
extern int64_t kernel_rt_dt_diff(const int64_t* a, const int64_t* b, int64_t* out, int64_t capacity);
extern int64_t kernel_rt_dt_add_delta(const int64_t* dt, const int64_t* td, int64_t sub,
                                      int64_t is_date, int64_t* out, int64_t capacity);
extern int64_t kernel_rt_td_normalize(int64_t days, int64_t seconds, int64_t microseconds,
                                      int64_t* out, int64_t capacity);
extern double kernel_rt_td_total_seconds(int64_t days, int64_t seconds, int64_t microseconds);

extern __typeof__(pa_date_new) original_pa_date_new;
extern __typeof__(pa_datetime_new) original_pa_datetime_new;
extern __typeof__(pa_datetime_new_fields) original_pa_datetime_new_fields;
extern __typeof__(pa_datetime_field) original_pa_datetime_field;
extern __typeof__(pa_datetime_cmp) original_pa_datetime_cmp;
extern __typeof__(pa_datetime_diff) original_pa_datetime_diff;
extern __typeof__(pa_datetime_add_delta) original_pa_datetime_add_delta;
extern __typeof__(pa_datetime_replace) original_pa_datetime_replace;
extern __typeof__(pa_timedelta_new) original_pa_timedelta_new;
extern __typeof__(pa_timedelta_cmp) original_pa_timedelta_cmp;
extern __typeof__(pa_timedelta_add) original_pa_timedelta_add;
extern __typeof__(pa_timedelta_sub) original_pa_timedelta_sub;
extern __typeof__(pa_timedelta_mul) original_pa_timedelta_mul;
extern __typeof__(pa_timedelta_neg) original_pa_timedelta_neg;
extern __typeof__(pa_timedelta_total_seconds) original_pa_timedelta_total_seconds;

#define MARK(fn) extern __typeof__(fn) pilot_##fn __attribute__((alias(#fn)))

static __attribute__((noinline)) PyAdamasDateTime* dt_make_checked(const int64_t* f, int is_date) {
    int64_t err = kernel_rt_dt_validate(f, 7);
    if (err != 0) {
        switch (err) {
            case 1: pa_raise_c("ValueError", "year must be in 1..9999"); break;
            case 2: pa_raise_c("ValueError", "month must be in 1..12"); break;
            case 3: pa_raise_c("ValueError", "day is out of range for month"); break;
            case 4: pa_raise_c("ValueError", "hour must be in 0..23"); break;
            case 5: pa_raise_c("ValueError", "minute must be in 0..59"); break;
            case 6: pa_raise_c("ValueError", "second must be in 0..59"); break;
            case 7: pa_raise_c("ValueError", "microsecond must be in 0..999999"); break;
            default: panic_c("invalid datetime validation code"); break;
        }
    }
    PyAdamasDateTime* dt = (PyAdamasDateTime*)rc_alloc(
        (int64_t)sizeof(PyAdamasDateTime), dt_destroy, NULL, PYADAMAS_RC_OBJ_DATETIME);
    dt->magic = PYADAMAS_DT_MAGIC;
    dt->year = f[0];
    dt->month = f[1];
    dt->day = f[2];
    dt->hour = f[3];
    dt->minute = f[4];
    dt->second = f[5];
    dt->is_date = is_date;
    dt->microsecond = (int32_t)f[6];
    return dt;
}

static __attribute__((noinline)) PyAdamasTimeDelta* td_make_norm(int64_t d, int64_t s, int64_t us) {
    int64_t norm[3];
    if (kernel_rt_td_normalize(d, s, us, norm, 3) != 3) panic_c("invalid timedelta normalization");
    PyAdamasTimeDelta* td = (PyAdamasTimeDelta*)rc_alloc(
        (int64_t)sizeof(PyAdamasTimeDelta), td_destroy, NULL, PYADAMAS_RC_OBJ_TIMEDELTA);
    td->magic = PYADAMAS_TD_MAGIC;
    td->days = norm[0];
    td->seconds = norm[1];
    td->microseconds = norm[2];
    return td;
}

static void dt_to_words(const PyAdamasDateTime* dt, int64_t out[7]) {
    out[0] = dt->year;
    out[1] = dt->month;
    out[2] = dt->day;
    out[3] = dt->hour;
    out[4] = dt->minute;
    out[5] = dt->second;
    out[6] = dt->microsecond;
}

PyAdamasDateTime* pa_date_new(int64_t y, int64_t mo, int64_t d) {
    int64_t f[7] = {y, mo, d, 0, 0, 0, 0};
    return dt_make_checked(f, 1);
}
MARK(pa_date_new);

PyAdamasDateTime* pa_datetime_new(int64_t y, int64_t mo, int64_t d,
                                  int64_t h, int64_t mi, int64_t s) {
    int64_t f[7] = {y, mo, d, h, mi, s, 0};
    return dt_make_checked(f, 0);
}
MARK(pa_datetime_new);

PyAdamasDateTime* pa_datetime_new_fields(PyAdamasList* fields) {
    if (!fields || fields->len != 7) panic_c("invalid datetime field vector");
    return dt_make_checked(fields->data, 0);
}
MARK(pa_datetime_new_fields);

int64_t pa_datetime_field(PyAdamasDateTime* dt, int64_t idx) {
    switch (idx) {
        case 0: return dt->year;
        case 1: return dt->month;
        case 2: return dt->day;
        case 3: return dt->hour;
        case 4: return dt->minute;
        case 5: return dt->second;
        case 6: return kernel_rt_dt_weekday(dt->year, dt->month, dt->day);
        case 7: return kernel_rt_dt_weekday(dt->year, dt->month, dt->day) + 1;
        case 8:
            if (dt->is_date) pa_raise_c("AttributeError", "date has no microsecond");
            return dt->microsecond;
        default: return 0;
    }
}
MARK(pa_datetime_field);

int64_t pa_datetime_cmp(PyAdamasDateTime* a, PyAdamasDateTime* b) {
    int64_t fa[7], fb[7];
    dt_to_words(a, fa);
    dt_to_words(b, fb);
    return kernel_rt_words_cmp(fa, fb, 7);
}
MARK(pa_datetime_cmp);

PyAdamasTimeDelta* pa_datetime_diff(PyAdamasDateTime* a, PyAdamasDateTime* b) {
    int64_t fa[7], fb[7], out[3];
    dt_to_words(a, fa);
    dt_to_words(b, fb);
    if (kernel_rt_dt_diff(fa, fb, out, 3) != 3) panic_c("invalid datetime diff");
    PyAdamasTimeDelta* td = (PyAdamasTimeDelta*)rc_alloc(
        (int64_t)sizeof(PyAdamasTimeDelta), td_destroy, NULL, PYADAMAS_RC_OBJ_TIMEDELTA);
    td->magic = PYADAMAS_TD_MAGIC;
    td->days = out[0];
    td->seconds = out[1];
    td->microseconds = out[2];
    return td;
}
MARK(pa_datetime_diff);

PyAdamasDateTime* pa_datetime_add_delta(PyAdamasDateTime* dt, PyAdamasTimeDelta* td,
                                        int64_t sub) {
    int64_t fd[7], ft[3], out[7];
    dt_to_words(dt, fd);
    ft[0] = td->days;
    ft[1] = td->seconds;
    ft[2] = td->microseconds;
    int64_t rc = kernel_rt_dt_add_delta(fd, ft, sub, dt->is_date, out, 7);
    if (rc == -2) pa_raise_c("OverflowError", "date value out of range");
    if (rc != 7) panic_c("invalid datetime delta output");
    return dt_make_checked(out, dt->is_date);
}
MARK(pa_datetime_add_delta);

PyAdamasDateTime* pa_datetime_replace(PyAdamasDateTime* dt, PyAdamasList* fields) {
    int64_t v[7];
    dt_to_words(dt, v);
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
    return dt_make_checked(v, dt->is_date);
}
MARK(pa_datetime_replace);

PyAdamasTimeDelta* pa_timedelta_new(int64_t days, int64_t seconds, int64_t microseconds) {
    return td_make_norm(days, seconds, microseconds);
}
MARK(pa_timedelta_new);

int64_t pa_timedelta_cmp(PyAdamasTimeDelta* a, PyAdamasTimeDelta* b) {
    int64_t fa[3] = {a->days, a->seconds, a->microseconds};
    int64_t fb[3] = {b->days, b->seconds, b->microseconds};
    return kernel_rt_words_cmp(fa, fb, 3);
}
MARK(pa_timedelta_cmp);

PyAdamasTimeDelta* pa_timedelta_add(PyAdamasTimeDelta* a, PyAdamasTimeDelta* b) {
    return td_make_norm(a->days + b->days, a->seconds + b->seconds,
                        a->microseconds + b->microseconds);
}
MARK(pa_timedelta_add);

PyAdamasTimeDelta* pa_timedelta_sub(PyAdamasTimeDelta* a, PyAdamasTimeDelta* b) {
    return td_make_norm(a->days - b->days, a->seconds - b->seconds,
                        a->microseconds - b->microseconds);
}
MARK(pa_timedelta_sub);

PyAdamasTimeDelta* pa_timedelta_mul(PyAdamasTimeDelta* td, int64_t k) {
    return td_make_norm(td->days * k, td->seconds * k, td->microseconds * k);
}
MARK(pa_timedelta_mul);

PyAdamasTimeDelta* pa_timedelta_neg(PyAdamasTimeDelta* td) {
    return td_make_norm(-td->days, -td->seconds, -td->microseconds);
}
MARK(pa_timedelta_neg);

double pa_timedelta_total_seconds(PyAdamasTimeDelta* td) {
    if (td->days > 106751991167000LL || td->days < -106751991167000LL)
        return original_pa_timedelta_total_seconds(td);
    return kernel_rt_td_total_seconds(td->days, td->seconds, td->microseconds);
}
MARK(pa_timedelta_total_seconds);
