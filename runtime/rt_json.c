// Dynamic JSON accessors, conversions and helper dispatch.
#include "rt_json_value.h"

enum {
    /* Must match JSONOP_* in src/lower_import_misc.cpp. */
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

static _Noreturn void json_type_error(const char* fname, const char* what) {
    char msg[160];
    snprintf(msg, sizeof msg, "json.%s(): %s", fname, what);
    pa_raise_c("TypeError", msg);
}

/* Returns an owned ref in *found==1 case. */
static int64_t json_get_value(int64_t v, int64_t key, int* found, int has_def,
                              int64_t def) {
    (void)def;
    int64_t kbox = 0;
    if (pa_any_int_box_value(key, &kbox)) key = kbox;
    int jc = json_classify(v);
    if (jc == JC_DICT) {
        PyAdamasDict* d = (PyAdamasDict*)(uintptr_t)v;
        int kh = (int)d->key_kind;
        if (kh == 1) {
            if (json_classify(key) != JC_STR) {
                if (has_def) { *found = 0; return 0; }
                json_type_error("get", "object keys are strings");
            }
        } else if (kh == 0 || kh == 2) {
            if (pa_unknown_is_heap(key)) {
                if (has_def) { *found = 0; return 0; }
                json_type_error("get", "object keys are ints");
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
    if (jc == JC_LIST) {
        if (pa_unknown_is_heap(key)) {
            if (has_def) { *found = 0; return 0; }
            json_type_error("get", "array index must be an int");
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
    if (jc == JC_STR) {
        if (pa_unknown_is_heap(key)) {
            if (has_def) { *found = 0; return 0; }
            json_type_error("get", "string index must be an int");
        }
        PyAdamasStr* s = (PyAdamasStr*)(uintptr_t)v;
        if (key < -s->pub || key >= s->pub) { *found = 0; return 0; }
        *found = 1;
        return (int64_t)pa_str_char_at(s, key);
    }
    if (has_def) { *found = 0; return 0; }
    json_type_error("get", "value is not an object or array");
}

static int64_t json_get_op(int64_t v, int64_t key, int has_def, int64_t def,
                           int fname_kind) {
    int found = 0;
    int64_t r = json_get_value(v, key, &found, has_def, def);
    if (found) return r;
    if (has_def) {
        pa_rc_inc_unknown(def);
        return def;
    }
    if (fname_kind == 1) {
        return 0;
    }
    if (json_classify(v) == JC_LIST) {
        pa_raise_c("IndexError", "json.get(): array index out of range");
    }
    if (json_classify(v) == JC_DICT) {
        pa_raise_c("KeyError", "json.get(): key not found");
    }
    json_type_error("get", "value is not an object or array");
}

static int64_t json_as_int(int64_t v) {
    int jc = json_classify(v);
    if (jc == JC_NONHEAP) return v;
    if (jc == JC_INTBOX) return *(int64_t*)(uintptr_t)v;
    if (jc == JC_BOOL) return json_bool_payload(v);
    json_type_error("as_int", "value is not an int");
}

static double json_as_double(int64_t v) {
    int jc = json_classify(v);
    if (jc == JC_NONHEAP) return (double)v;
    if (jc == JC_INTBOX) return (double)*(int64_t*)(uintptr_t)v;
    if (jc == JC_BOOL) return (double)json_bool_payload(v);
    if (jc == JC_FLOAT) {
        double d;
        memcpy(&d, (void*)(uintptr_t)v, sizeof d);
        return d;
    }
    json_type_error("as_float", "value is not a number");
}

static int64_t json_truthy(int64_t v) {
    int jc = json_classify(v);
    switch (jc) {
        case JC_NONHEAP: return v != 0;
        case JC_NULL: return 0;
        case JC_BOOL: return json_bool_payload(v) != 0;
        case JC_STR: return ((PyAdamasStr*)(uintptr_t)v)->len != 0;
        case JC_LIST: return ((PyAdamasList*)(uintptr_t)v)->len != 0;
        case JC_DICT: return ((PyAdamasDict*)(uintptr_t)v)->len != 0;
        case JC_FLOAT: {
            double d;
            memcpy(&d, (void*)(uintptr_t)v, sizeof d);
            return d != 0.0;
        }
        case JC_BIG: return pa_big_truth((PyAdamasBig*)(uintptr_t)v);
        case JC_INTBOX: return *(int64_t*)(uintptr_t)v != 0;
        default: return 1;
    }
}

static int64_t json_type_name(int64_t v) {
    const char* name = "unknown";
    switch (json_classify(v)) {
        case JC_NONHEAP: name = "int"; break;
        case JC_NULL: name = "null"; break;
        case JC_BOOL: name = "bool"; break;
        case JC_STR: name = "str"; break;
        case JC_FLOAT: name = "float"; break;
        case JC_LIST: name = "list"; break;
        case JC_DICT: name = "dict"; break;
        case JC_BIG: name = "int"; break;
        case JC_INTBOX: name = "int"; break;
        default: name = "unknown"; break;
    }
    return (int64_t)str_new_ascii(name, (int64_t)strlen(name));
}

static int64_t json_len_op(int64_t v) {
    switch (json_classify(v)) {
        case JC_STR: return ((PyAdamasStr*)(uintptr_t)v)->pub;
        case JC_LIST: return ((PyAdamasList*)(uintptr_t)v)->len;
        case JC_DICT: return ((PyAdamasDict*)(uintptr_t)v)->len;
        case JC_BIG: return 1;
        case JC_INTBOX: return 1;
        default: json_type_error("len", "value has no len()");
    }
}

int64_t pa_json_op(int64_t op, int64_t a, int64_t b, int64_t c) {
    switch (op) {
        case JSONOP_GET:
            return json_get_op(a, b, 0, 0, 0);
        case JSONOP_GET_OR:
            return json_get_op(a, b, 1, c, 0);
        case JSONOP_HAS:
            return json_get_op(a, b, 0, 0, 1);
        case JSONOP_LEN:
            return json_len_op(a);
        case JSONOP_KEYS:
            if (json_classify(a) != JC_DICT)
                json_type_error("keys", "value is not an object");
            return (int64_t)pa_dict_keys((PyAdamasDict*)(uintptr_t)a);
        case JSONOP_TYPE:
            return json_type_name(a);
        case JSONOP_IS_NULL:
            return json_classify(a) == JC_NULL;
        case JSONOP_AS_STR:
            if (json_classify(a) != JC_STR)
                json_type_error("as_str", "value is not a string");
            pa_rc_inc((void*)(uintptr_t)a);
            return a;
        case JSONOP_AS_INT:
            return json_as_int(a);
        case JSONOP_AS_FLOAT: {
            double d = json_as_double(a);
            int64_t out;
            memcpy(&out, &d, sizeof out);
            return out;
        }
        case JSONOP_AS_BOOL:
            return json_truthy(a);
        case JSONOP_NULL:
            return json_null_new();
        case JSONOP_BOOL:
            return json_bool_new(a != 0);
        case JSONOP_AS_DICT:
            if (json_classify(a) != JC_DICT)
                json_type_error("as_dict", "value is not an object");
            pa_rc_inc((void*)(uintptr_t)a);
            return a;
        case JSONOP_AS_LIST:
            if (json_classify(a) != JC_LIST)
                json_type_error("as_list", "value is not an array");
            pa_rc_inc((void*)(uintptr_t)a);
            return a;
        case JSONOP_PATH: {
            if (!b) json_type_error("path", "path must be a list of str");
            PyAdamasList* keys = (PyAdamasList*)(uintptr_t)b;
            int64_t cur = a;
            int owned = 0;
            for (int64_t i = 0; i < keys->len; ++i) {
                int64_t key = keys->data[i];
                if (json_classify(key) != JC_STR)
                    json_type_error("path", "path must be a list of str");
                int found = 0;
                int64_t next = json_get_value(cur, key, &found, 0, 0);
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
}
