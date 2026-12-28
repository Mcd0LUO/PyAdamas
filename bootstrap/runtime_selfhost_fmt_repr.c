/* P2-03: string repr escaping, format spec parsing, and integer/bool format writers.
   percent_format stays on the existing C path. */
#include "rt_internal.h"

typedef const uint8_t* Bytes;
extern int64_t kernel_rt_repr_str(Bytes src, int64_t n, uint8_t* out, int64_t capacity);
extern int64_t kernel_rt_fmt_parse_spec(Bytes spec, int64_t n, int64_t is_str,
                                        int64_t* fields, int64_t capacity);
extern int64_t kernel_rt_fmt_uint_group(uint64_t value, int64_t base, int64_t upper,
                                        int64_t group_char, uint8_t* out, int64_t capacity);
extern int64_t kernel_rt_fmt_pad_write(Bytes body, int64_t body_bytes, Bytes fill,
                                       const int64_t* meta, uint8_t* out, int64_t capacity);

extern __typeof__(pa_repr_str) original_pa_repr_str;
extern __typeof__(pa_fmt_i64) original_pa_fmt_i64;
extern __typeof__(pa_fmt_u64) original_pa_fmt_u64;
extern __typeof__(pa_fmt_bool) original_pa_fmt_bool;

#define MARK(fn) extern __typeof__(fn) pilot_##fn __attribute__((alias(#fn)))

enum { REPR_KERNEL_MIN = 8 };

static int fmt_plain_d(PyAdamasStr* spec) {
    if (!spec || spec->len == 0) return 1;
    return spec->len == 1 && spec->data[0] == 'd';
}

static __attribute__((noinline)) PyAdamasStr* fmt_pad_with(Bytes body, int64_t body_bytes, int64_t body_units,
                                 int64_t sign_byte, int64_t prefix_kind,
                                 PyAdamasStr* spec, const int64_t* fields, int64_t align) {
    uint8_t fill_buf[4] = {' ', 0, 0, 0};
    int64_t fill_len = 1;
    if (fields[0] > 0) {
        fill_len = fields[0];
        if (fill_len > 4 || fill_len > spec->len) panic_c("invalid format fill");
        for (int64_t i = 0; i < fill_len; ++i) fill_buf[i] = (uint8_t)spec->data[i];
    } else {
        fill_buf[0] = (uint8_t)fields[1];
    }
    int64_t meta[6] = {sign_byte, prefix_kind, fill_len, align, fields[5], body_units};
    int64_t total = kernel_rt_fmt_pad_write(body, body_bytes, fill_buf, meta, NULL, -1);
    if (total < 0) panic_c("out of memory");
    PyAdamasStr* out = str_alloc_raw(total);
    int64_t wrote = kernel_rt_fmt_pad_write(body, body_bytes, fill_buf, meta,
                                            (uint8_t*)out->data, total);
    if (wrote != total || out->data[total] != 0) panic_c("invalid format output");
    return str_seal(out);
}

static __attribute__((noinline)) PyAdamasStr* fmt_int_core(uint64_t mag, int64_t sign_byte,
                                 PyAdamasStr* spec, const int64_t* fields) {
    int64_t ftype = fields[8];
    int64_t base = 10;
    int64_t upper = 0;
    int64_t prefix_kind = 0;
    if (ftype == 'b') base = 2;
    else if (ftype == 'o') base = 8;
    else if (ftype == 'x') base = 16;
    else if (ftype == 'X') {
        base = 16;
        upper = 1;
    }
    int64_t group_char = fields[6];
    if (group_char != 0 && base != 10 && group_char != '_') {
        pa_raise_c("ValueError", "Cannot specify ',' with 'x', 'X', 'o' or 'b'.");
    }
    if (fields[4] != 0) {
        if (ftype == 'b') prefix_kind = 1;
        else if (ftype == 'o') prefix_kind = 2;
        else if (ftype == 'x') prefix_kind = 3;
        else if (ftype == 'X') prefix_kind = 4;
    }
    uint8_t body[128];
    int64_t body_len = kernel_rt_fmt_uint_group(mag, base, upper, group_char,
                                                body, (int64_t)sizeof(body));
    if (body_len < 1 || body_len > (int64_t)sizeof(body)) panic_c("invalid int format body");
    return fmt_pad_with(body, body_len, body_len, sign_byte, prefix_kind,
                        spec, fields, fields[2]);
}

PyAdamasStr* pa_repr_str(PyAdamasStr* v) {
    if (!v || v->len < REPR_KERNEL_MIN) return original_pa_repr_str(v);
    Bytes src = (Bytes)v->data;
    int64_t need = kernel_rt_repr_str(src, v->len, NULL, -1);
    if (need < 2) panic_c("invalid repr length");
    PyAdamasStr* out = str_alloc_raw(need);
    int64_t wrote = kernel_rt_repr_str(src, v->len, (uint8_t*)out->data, need);
    if (wrote != need || out->data[need] != 0) panic_c("invalid repr output");
    return str_seal(out);
}
MARK(pa_repr_str);

PyAdamasStr* pa_fmt_i64(int64_t v, PyAdamasStr* spec) {
    if (fmt_plain_d(spec)) return pa_str_from_i64(v);
    int64_t fields[9];
    int64_t rc = kernel_rt_fmt_parse_spec((Bytes)spec->data, spec->len, 0, fields, 9);
    if (rc == -3) return original_pa_fmt_i64(v, spec);
    if (rc == -2) pa_raise_c("ValueError", "Invalid format specifier");
    if (rc != 0) panic_c("invalid format spec parse");
    int64_t ftype = fields[8];
    if (ftype == 'f' || ftype == 'F' || ftype == 'e' || ftype == 'E' ||
        ftype == 'g' || ftype == 'G' || ftype == '%')
        return pa_fmt_f64((double)v, spec);
    if (ftype && ftype != 'd' && ftype != 'b' && ftype != 'o' && ftype != 'x' &&
        ftype != 'X' && ftype != 'n')
        pa_raise_c("ValueError", "Invalid format specifier for int");
    if (fields[7] >= 0)
        pa_raise_c("ValueError", "Precision not allowed in integer format specifier");
    int64_t sign_byte = 0;
    uint64_t mag;
    if (v < 0) {
        sign_byte = '-';
        mag = (uint64_t)(-(v + 1)) + 1;
    } else {
        mag = (uint64_t)v;
        if (fields[3] == '+' || fields[3] == ' ') sign_byte = fields[3];
    }
    return fmt_int_core(mag, sign_byte, spec, fields);
}
MARK(pa_fmt_i64);

PyAdamasStr* pa_fmt_u64(uint64_t v, PyAdamasStr* spec) {
    if (fmt_plain_d(spec)) return pa_str_from_u64(v);
    int64_t fields[9];
    int64_t rc = kernel_rt_fmt_parse_spec((Bytes)spec->data, spec->len, 0, fields, 9);
    if (rc == -3) return original_pa_fmt_u64(v, spec);
    if (rc == -2) pa_raise_c("ValueError", "Invalid format specifier");
    if (rc != 0) panic_c("invalid format spec parse");
    int64_t ftype = fields[8];
    if (ftype == 'f' || ftype == 'F' || ftype == 'e' || ftype == 'E' ||
        ftype == 'g' || ftype == 'G' || ftype == '%')
        return pa_fmt_f64((double)v, spec);
    if (ftype && ftype != 'd' && ftype != 'b' && ftype != 'o' && ftype != 'x' &&
        ftype != 'X' && ftype != 'n')
        pa_raise_c("ValueError", "Invalid format specifier for int");
    if (fields[7] >= 0)
        pa_raise_c("ValueError", "Precision not allowed in integer format specifier");
    int64_t sign_byte = 0;
    if (fields[3] == '+' || fields[3] == ' ') sign_byte = fields[3];
    return fmt_int_core(v, sign_byte, spec, fields);
}
MARK(pa_fmt_u64);

PyAdamasStr* pa_fmt_bool(int64_t v, PyAdamasStr* spec) {
    if (!spec) return original_pa_fmt_bool(v, spec);
    int64_t fields[9];
    int64_t rc = kernel_rt_fmt_parse_spec((Bytes)spec->data, spec->len, 0, fields, 9);
    if (rc == -3) return original_pa_fmt_bool(v, spec);
    if (rc == -2) pa_raise_c("ValueError", "Invalid format specifier");
    if (rc != 0) panic_c("invalid format spec parse");
    int64_t ftype = fields[8];
    if (ftype && ftype != 's' && ftype != 'd' && ftype != 'b' && ftype != 'o' &&
        ftype != 'x' && ftype != 'X' && ftype != 'n' && ftype != 'f' &&
        ftype != 'F' && ftype != 'e' && ftype != 'E' && ftype != 'g' &&
        ftype != 'G' && ftype != '%')
        pa_raise_c("ValueError", "Invalid format specifier for bool");
    if (ftype && ftype != 's')
        return pa_fmt_i64(v ? 1 : 0, spec);
    int64_t align = fields[2] == '>' ? '<' : fields[2];
    Bytes body = (Bytes)(v ? "True" : "False");
    int64_t len = v ? 4 : 5;
    return fmt_pad_with(body, len, len, 0, 0, spec, fields, align);
}
MARK(pa_fmt_bool);
