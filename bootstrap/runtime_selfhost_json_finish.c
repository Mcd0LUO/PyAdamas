/* Dynamic JSON helper dispatch closing runtime/rt_json.c (1/1 exports). */
#include "rt_json_value.h"
#include <stdint.h>
#include <stdio.h>
#include <string.h>

extern int64_t kernel_rt_json_type_name_id(int64_t jc);
extern int64_t kernel_rt_json_truthy_action(int64_t jc);
extern int64_t kernel_rt_json_len_action(int64_t jc);
extern int64_t kernel_rt_json_get_action(int64_t jc);
extern int64_t kernel_rt_json_dict_key_ok(int64_t dict_key_kind, int64_t key_jc);
extern int64_t kernel_rt_json_seq_key_ok(int64_t key_jc);
extern int64_t kernel_rt_json_as_int_action(int64_t jc);
extern int64_t kernel_rt_json_as_double_action(int64_t jc);
extern int64_t kernel_rt_json_miss_action(int64_t jc, int64_t fname_kind);

#define MARK(fn) extern __typeof__(fn) pilot_##fn __attribute__((alias(#fn)))

enum {
    JSONOP_GET = 1,
    JSONOP_GET_OR = 2,
    JSONOP_HAS = 3,
    JSONOP_LEN = 4,
    JSONOP_KEYS = 5,
    JSONOP_TYPE = 6,
    JSONOP_IS_NULL = 7,
    JSONOP_AS_STR = 8,
    JSONOP_AS_INT = 9,
    JSONOP_AS_FLOAT = 10,
    JSONOP_AS_BOOL = 11,
    JSONOP_NULL = 12,
    JSONOP_BOOL = 13,
    JSONOP_AS_DICT = 14,
    JSONOP_AS_LIST = 15,
    JSONOP_PATH = 16,
};

static _Noreturn void pilot_json_type_error(const char* fname, const char* what) {
    char msg[160];
    snprintf(msg, sizeof msg, "json.%s(): %s", fname, what);
    pa_raise_c("TypeError", msg);
}

static int64_t pilot_json_get_value(int64_t v, int64_t key, int* found, int has_def,
                                    int64_t def) {
    (void)def;
    int64_t kbox = 0;
    if (pa_any_int_box_value(key, &kbox)) key = kbox;
    int jc = json_classify(v);
    int act = (int)kernel_rt_json_get_action(jc);
    if (act == 1) {
        PyAdamasDict* d = (PyAdamasDict*)(uintptr_t)v;
        int kh = (int)d->key_kind;
        int kjc = json_classify(key);
        if (kh == 1) {
            if (!kernel_rt_json_dict_key_ok(kh, kjc)) {
                if (has_def) { *found = 0; return 0; }
                pilot_json_type_error("get", "object keys are strings");
            }
        } else if (kh == 0 || kh == 2) {
            if (!kernel_rt_json_dict_key_ok(kh, kjc)) {
                if (has_def) { *found = 0; return 0; }
                pilot_json_type_error("get", "object keys are ints");
            }
        }
        int64_t out = 0;
        if (pa_dict_try_get(d, key, &out)) {
            *found = 1;
            pa_rc_inc_unknown(out);
            return out;
        }
        *found = 0;
        return 0;
    }
    if (act == 2) {
        if (!kernel_rt_json_seq_key_ok(json_classify(key))) {
            if (has_def) { *found = 0; return 0; }
            pilot_json_type_error("get", "array index must be an int");
        }
        PyAdamasList* l = (PyAdamasList*)(uintptr_t)v;
        int64_t i = key;
        if (i < 0) i += l->len;
        if (i < 0 || i >= l->len) { *found = 0; return 0; }
        *found = 1;
        int64_t out = pa_list_get(l, i);
        pa_rc_inc_unknown(out);
        return out;
    }
    if (act == 3) {
        if (!kernel_rt_json_seq_key_ok(json_classify(key))) {
            if (has_def) { *found = 0; return 0; }
            pilot_json_type_error("get", "string index must be an int");
        }
        PyAdamasStr* s = (PyAdamasStr*)(uintptr_t)v;
        if (key < -s->pub || key >= s->pub) { *found = 0; return 0; }
        *found = 1;
        return (int64_t)(uintptr_t)pa_str_char_at(s, key);
    }
    if (has_def) { *found = 0; return 0; }
    pilot_json_type_error("get", "value is not an object or array");
}

static int64_t pilot_json_get_op(int64_t v, int64_t key, int has_def, int64_t def,
                                 int fname_kind) {
    int found = 0;
    int64_t r = pilot_json_get_value(v, key, &found, has_def, def);
    if (found) return r;
    if (has_def) {
        pa_rc_inc_unknown(def);
        return def;
    }
    int act = (int)kernel_rt_json_miss_action(json_classify(v), fname_kind);
    if (act == 1) return 0;
    if (act == 2) pa_raise_c("IndexError", "json.get(): array index out of range");
    if (act == 3) pa_raise_c("KeyError", "json.get(): key not found");
    pilot_json_type_error("get", "value is not an object or array");
}

static int64_t pilot_json_as_int(int64_t v) {
    int act = (int)kernel_rt_json_as_int_action(json_classify(v));
    if (act == 1) return v;
    if (act == 2) return *(int64_t*)(uintptr_t)v;
    if (act == 3) return json_bool_payload(v);
    pilot_json_type_error("as_int", "value is not an int");
    return 0;
}

static double pilot_json_as_double(int64_t v) {
    int act = (int)kernel_rt_json_as_double_action(json_classify(v));
    if (act == 1) return (double)v;
    if (act == 2) return (double)*(int64_t*)(uintptr_t)v;
    if (act == 3) return (double)json_bool_payload(v);
    if (act == 4) {
        double d;
        memcpy(&d, (void*)(uintptr_t)v, sizeof d);
        return d;
    }
    pilot_json_type_error("as_float", "value is not a number");
    return 0.0;
}

static int64_t pilot_json_truthy(int64_t v) {
    int act = (int)kernel_rt_json_truthy_action(json_classify(v));
    switch (act) {
        case 1: return v != 0;
        case 2: return 0;
        case 3: return json_bool_payload(v) != 0;
        case 4: return ((PyAdamasStr*)(uintptr_t)v)->len != 0;
        case 5: return ((PyAdamasList*)(uintptr_t)v)->len != 0;
        case 6: return ((PyAdamasDict*)(uintptr_t)v)->len != 0;
        case 7: {
            double d;
            memcpy(&d, (void*)(uintptr_t)v, sizeof d);
            return d != 0.0;
        }
        case 8: return pa_big_truth((PyAdamasBig*)(uintptr_t)v);
        case 9: return *(int64_t*)(uintptr_t)v != 0;
        default: return 1;
    }
}

static int64_t pilot_json_type_name(int64_t v) {
    static const char* const names[8] = {
        "int", "null", "bool", "str", "float", "list", "dict", "unknown"
    };
    int64_t id = kernel_rt_json_type_name_id(json_classify(v));
    if (id < 0 || id > 7) id = 7;
    const char* name = names[id];
    return (int64_t)(uintptr_t)str_new_ascii(name, (int64_t)strlen(name));
}

static int64_t pilot_json_len_op(int64_t v) {
    int act = (int)kernel_rt_json_len_action(json_classify(v));
    if (act == 1) return ((PyAdamasStr*)(uintptr_t)v)->pub;
    if (act == 2) return ((PyAdamasList*)(uintptr_t)v)->len;
    if (act == 3) return ((PyAdamasDict*)(uintptr_t)v)->len;
    if (act == 4) return 1;
    pilot_json_type_error("len", "value has no len()");
    return 0;
}

int64_t pa_json_op(int64_t op, int64_t a, int64_t b, int64_t c) {
    switch (op) {
        case JSONOP_GET:
            return pilot_json_get_op(a, b, 0, 0, 0);
        case JSONOP_GET_OR:
            return pilot_json_get_op(a, b, 1, c, 0);
        case JSONOP_HAS:
            return pilot_json_get_op(a, b, 0, 0, 1);
        case JSONOP_LEN:
            return pilot_json_len_op(a);
        case JSONOP_KEYS:
            if (json_classify(a) != JC_DICT)
                pilot_json_type_error("keys", "value is not an object");
            return (int64_t)(uintptr_t)pa_dict_keys((PyAdamasDict*)(uintptr_t)a);
        case JSONOP_TYPE:
            return pilot_json_type_name(a);
        case JSONOP_IS_NULL:
            return json_classify(a) == JC_NULL;
        case JSONOP_AS_STR:
            if (json_classify(a) != JC_STR)
                pilot_json_type_error("as_str", "value is not a string");
            pa_rc_inc((void*)(uintptr_t)a);
            return a;
        case JSONOP_AS_INT:
            return pilot_json_as_int(a);
        case JSONOP_AS_FLOAT: {
            double d = pilot_json_as_double(a);
            int64_t out;
            memcpy(&out, &d, sizeof out);
            return out;
        }
        case JSONOP_AS_BOOL:
            return pilot_json_truthy(a);
        case JSONOP_NULL:
            return json_null_new();
        case JSONOP_BOOL:
            return json_bool_new(a != 0);
        case JSONOP_AS_DICT:
            if (json_classify(a) != JC_DICT)
                pilot_json_type_error("as_dict", "value is not an object");
            pa_rc_inc((void*)(uintptr_t)a);
            return a;
        case JSONOP_AS_LIST:
            if (json_classify(a) != JC_LIST)
                pilot_json_type_error("as_list", "value is not an array");
            pa_rc_inc((void*)(uintptr_t)a);
            return a;
        case JSONOP_PATH: {
            if (!b) pilot_json_type_error("path", "path must be a list of str");
            PyAdamasList* keys = (PyAdamasList*)(uintptr_t)b;
            int64_t cur = a;
            int owned = 0;
            for (int64_t i = 0; i < keys->len; ++i) {
                int64_t key = keys->data[i];
                if (json_classify(key) != JC_STR)
                    pilot_json_type_error("path", "path must be a list of str");
                int found = 0;
                int64_t next = pilot_json_get_value(cur, key, &found, 0, 0);
                if (!found) {
                    if (owned) pa_rc_dec_unknown(cur);
                    pa_raise_c("KeyError", "json.path(): key not found");
                }
                if (owned) pa_rc_dec_unknown(cur);
                cur = next;
                owned = 1;
            }
            if (!owned) pa_rc_inc_unknown(cur);
            return cur;
        }
        default:
            pa_raise_c("ValueError", "json: bad helper opcode");
    }
    return 0;
}
MARK(pa_json_op);
