#include "rt_subprocess_private.h"

void proc_destroy(void* p) {
    PyAdamasProc* q = (PyAdamasProc*)p;
    if (q->out) pa_rc_dec(q->out);
    if (q->err) pa_rc_dec(q->err);
}

int64_t pa_subprocess_returncode(PyAdamasProc* p) { return p->returncode; }

PyAdamasStr* pa_subprocess_stdout(PyAdamasProc* p) {
    if (!p || !p->out) return str_new("", 0);
    return str_new(p->out->data, p->out->len);
}

PyAdamasStr* pa_subprocess_stderr(PyAdamasProc* p) {
    if (!p || !p->err) return str_new("", 0);
    return str_new(p->err->data, p->err->len);
}

int64_t pa_popen_pid(PyAdamasPopen* p) { return p->pid; }
int64_t pa_popen_returncode(PyAdamasPopen* p) { return p->rc; }

static PyAdamasFile* popen_wrap(int64_t* fd, const char* mode) {
    /* Binary mode on both systems; only POSIX uses buffered pipes. */
    const char* wmode = mode[0] == 'r' ? "rb" : "wb";
    PyAdamasStr* m = str_new(wmode, (int64_t)strlen(wmode));
    /* Pin m across pa_file_open allocations. */
    pa_gc_pin(m);
#if defined(_WIN32)
    PyAdamasFile* f = pa_file_open(NULL, *fd, m, 0, 0, 1);
#else
    PyAdamasFile* f = pa_file_open(NULL, *fd, m, -1, 0, 1);
#endif
    pa_gc_unpin(m);
    pa_rc_dec(m);
    *fd = -1; /* ownership transferred to file object */
    return f;
}

PyAdamasFile* pa_popen_stdout(PyAdamasPopen* p) {
    if (!p->out_obj) {
        if (p->out_fd < 0)
            pa_raise_c("AttributeError", "stdout was not opened with PIPE");
        p->out_obj = popen_wrap(&p->out_fd, "r");
    }
    pa_rc_inc(p->out_obj);
    return p->out_obj;
}

PyAdamasFile* pa_popen_stderr(PyAdamasPopen* p) {
    if (!p->err_obj) {
        if (p->err_fd < 0)
            pa_raise_c("AttributeError", "stderr was not opened with PIPE");
        p->err_obj = popen_wrap(&p->err_fd, "r");
    }
    pa_rc_inc(p->err_obj);
    return p->err_obj;
}

PyAdamasFile* pa_popen_stdin(PyAdamasPopen* p) {
    if (!p->in_obj) {
        if (p->in_fd < 0) pa_raise_c("AttributeError", "stdin was not opened with PIPE");
        p->in_obj = popen_wrap(&p->in_fd, "w");
    }
    pa_rc_inc(p->in_obj);
    return p->in_obj;
}
