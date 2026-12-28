#if !defined(_WIN32)

#include "rt_subprocess_private.h"

#include <errno.h>
#include <fcntl.h>
#include <signal.h>
#include <sys/wait.h>
#include <unistd.h>

extern char** environ;

/* Child setup: dup2 stdio, close inherited parent pipe ends in close_list, chdir, exec. */
static void child_setup(int c_in, int c_out, int c_err, const int* close_list, int nclose,
                        const char* cwd, char** argv, int64_t shell, char** envp) {
    if (c_in >= 0 && c_in != 0) dup2(c_in, 0);
    if (c_out >= 0 && c_out != 1) dup2(c_out, 1);
    if (c_err >= 0 && c_err != 2) dup2(c_err, 2);
    for (int i = 0; i < nclose; ++i)
        if (close_list[i] >= 0) close(close_list[i]);
    if (cwd && cwd[0] && chdir(cwd) != 0) _exit(127);
    /* Non-NULL envp replaces environ completely (env={} gives an empty environment). */
    if (envp) environ = envp;
    if (shell) {
        int64_t n = 0;
        while (argv[n]) ++n;
        /* CPython shell=True: sh -c argv[0] argv[1] ... */
        char** sa = (char**)malloc(sizeof(char*) * (size_t)(n + 3));
        if (!sa) _exit(127);
        sa[0] = (char*)"sh";
        sa[1] = (char*)"-c";
        for (int64_t i = 0; i < n; ++i) sa[i + 2] = argv[i];
        sa[n + 2] = NULL;
        execv("/bin/sh", sa);
        _exit(127);
    }
    execvp(argv[0], argv);
    _exit(127);
}

/* Only close inherited parent fds > 2 so standard streams 0/1/2 stay open after dup2. */
static void push_close_fd(int* cl, int* ncl, int fd) {
    if (fd > 2 && *ncl < 10) cl[(*ncl)++] = fd;
}

/* NULL-terminated POSIX envp vector; NULL inherits parent environ, else freed by sp_env_free. */
static char** sp_env_build(PyAdamasDict* env) {
    if (!env) return NULL;
    pa_gc_pin(env);
    int64_t n = env->len;
    char** envp = (char**)malloc(sizeof(char*) * (size_t)(n + 1));
    if (!envp) {
        pa_gc_unpin(env);
        panic_c("out of memory");
    }
    int64_t done = 0;
    for (int64_t i = 0; i < n; ++i) {
        PyAdamasStr* k = NULL;
        PyAdamasStr* v = NULL;
        if (!sp_env_item(env, i, &k, &v)) {
            for (int64_t j = 0; j < done; ++j) free(envp[j]);
            free(envp);
            pa_gc_unpin(env);
            pa_raise_c("ValueError", "illegal environment variable name or value (need dict[str, str])");
        }
        size_t kl = (size_t)k->len, vl = (size_t)v->len;
        char* item = (char*)malloc(kl + 1 + vl + 1);
        if (!item) {
            for (int64_t j = 0; j < done; ++j) free(envp[j]);
            free(envp);
            pa_gc_unpin(env);
            panic_c("out of memory");
        }
        memcpy(item, k->data, kl);
        item[kl] = '=';
        memcpy(item + kl + 1, v->data, vl);
        item[kl + 1 + vl] = '\0';
        envp[i] = item;
        done++;
    }
    envp[n] = NULL;
    pa_gc_unpin(env);
    return envp;
}

static void sp_env_free(char** envp) {
    if (!envp) return;
    for (char** p = envp; *p; ++p) free(*p);
    free(envp);
}

PyAdamasProc* pa_subprocess_run(PyAdamasList* argv, int64_t flags, double timeout,
                                PyAdamasStr* cwd, int64_t modes, PyAdamasStr* input,
                                PyAdamasDict* env) {
    const int64_t capture = flags & 1;
    const int64_t text = flags & 2;
    const int64_t check = flags & 4;
    const int64_t shell = flags & 8;
    /* Always returns str (not bytes); text!=0 additionally normalizes CRLF -> LF. */
    int64_t stdin_mode = sp_mode(modes, 0);
    int64_t stdout_mode = sp_mode(modes, 21);
    int64_t stderr_mode = sp_mode(modes, 42);
    int64_t n = argv ? argv->len : 0;
    if (n == 0) pa_raise_c("ValueError", "subprocess.run() needs a non-empty argument list");
    char** cargv = (char**)malloc(sizeof(char*) * (size_t)(n + 1));
    if (!cargv) panic_c("out of memory");
    for (int64_t i = 0; i < n; ++i) cargv[i] = (char*)((PyAdamasStr*)argv->data[i])->data;
    cargv[n] = NULL;

    /* capture_output implies PIPE unless explicit stdout=/stderr= overrides. */
    if (capture) {
        if (stdout_mode == 0) stdout_mode = PYADAMAS_SP_PIPE;
        if (stderr_mode == 0) stderr_mode = PYADAMAS_SP_PIPE;
    }
    if (stdout_mode == PYADAMAS_SP_STDOUT) {
        free(cargv);
        pa_raise_c("ValueError", "subprocess.STDOUT can only be used for stderr");
    }
    if (input && stdin_mode != 0) {
        free(cargv);
        pa_raise_c("ValueError", "stdin and input arguments may not both be used.");
    }
    if (input) stdin_mode = PYADAMAS_SP_PIPE;
    const int capture_out = stdout_mode == PYADAMAS_SP_PIPE;
    const int capture_err = stderr_mode == PYADAMAS_SP_PIPE;

    int op[2] = {-1, -1}, ep[2] = {-1, -1}, ip[2] = {-1, -1};
    int devnull = -1;
    if (capture_out && pipe(op) != 0) {
        free(cargv);
        pa_raise_c("OSError", "subprocess: pipe failed");
    }
    if (capture_err && pipe(ep) != 0) {
        free(cargv);
        if (op[0] >= 0) close(op[0]);
        if (op[1] >= 0) close(op[1]);
        pa_raise_c("OSError", "subprocess: pipe failed");
    }
    int child_in = -1, child_out = -1, child_err = -1;
    if (stdin_mode == PYADAMAS_SP_PIPE) {
        /* Close stdin write end immediately if no input, or right after writing input. */
        if (pipe(ip) != 0) {
            free(cargv);
            if (op[0] >= 0) close(op[0]);
            if (op[1] >= 0) close(op[1]);
            if (ep[0] >= 0) close(ep[0]);
            if (ep[1] >= 0) close(ep[1]);
            pa_raise_c("OSError", "subprocess: pipe failed");
        }
        child_in = ip[0];
    } else if (stdin_mode == PYADAMAS_SP_DEVNULL) {
        devnull = open("/dev/null", O_RDONLY);
        if (devnull < 0) {
            free(cargv);
            pa_raise_c("OSError", "subprocess: cannot open /dev/null");
        }
        child_in = devnull;
    } else if (stdin_mode > 0) {
        child_in = (int)stdin_mode;
    }
    if (capture_out) {
        child_out = op[1];
    } else if (stdout_mode == PYADAMAS_SP_DEVNULL) {
        if (devnull < 0) devnull = open("/dev/null", O_WRONLY);
        if (devnull < 0) pa_raise_c("OSError", "subprocess: cannot open /dev/null");
        child_out = devnull;
    } else if (stdout_mode > 0) {
        child_out = (int)stdout_mode;
    }
    if (stderr_mode == PYADAMAS_SP_STDOUT) {
        /* Merge stderr into stdout (fall back to fd 1 if inherited). */
        child_err = child_out >= 0 ? child_out : 1;
    } else if (capture_err) {
        child_err = ep[1];
    } else if (stderr_mode == PYADAMAS_SP_DEVNULL) {
        if (devnull < 0) devnull = open("/dev/null", O_WRONLY);
        if (devnull < 0) pa_raise_c("OSError", "subprocess: cannot open /dev/null");
        child_err = devnull;
    } else if (stderr_mode > 0) {
        child_err = (int)stderr_mode;
    }

    char** envp = sp_env_build(env);
    pid_t pid = fork();
    if (pid < 0) {
        sp_env_free(envp);
        free(cargv);
        pa_raise_c("OSError", "subprocess: fork failed");
    }
    if (pid == 0) {
        int cl[10];
        int ncl = 0;
        push_close_fd(cl, &ncl, ip[0]);
        push_close_fd(cl, &ncl, ip[1]);
        push_close_fd(cl, &ncl, op[0]);
        push_close_fd(cl, &ncl, op[1]);
        push_close_fd(cl, &ncl, ep[0]);
        push_close_fd(cl, &ncl, ep[1]);
        push_close_fd(cl, &ncl, devnull);
        push_close_fd(cl, &ncl, (int)stdin_mode);
        push_close_fd(cl, &ncl, (int)stdout_mode);
        push_close_fd(cl, &ncl, (int)stderr_mode);
        child_setup(child_in, child_out, child_err, cl, ncl,
                    cwd ? cwd->data : NULL, cargv, shell, envp);
    }
    free(cargv);
    sp_env_free(envp);
    /* Close child/temp fds in parent; retain capture ends for poll loop. */
    if (ip[0] >= 0) close(ip[0]);
    int in_w = ip[1];
    ip[1] = -1;
    if (op[1] >= 0) close(op[1]);
    if (ep[1] >= 0) close(ep[1]);
    if (devnull >= 0) close(devnull);
    /* Temporarily ignore SIGPIPE while writing input; ignore EPIPE and restore handler before closing. */
    if (input && in_w >= 0) {
        struct sigaction sa_ign, sa_old;
        memset(&sa_ign, 0, sizeof sa_ign);
        sa_ign.sa_handler = SIG_IGN;
        sigemptyset(&sa_ign.sa_mask);
        sigaction(SIGPIPE, &sa_ign, &sa_old);
        size_t off = 0, total = (size_t)input->len;
        const char* p = input->data;
        while (off < total) {
            ssize_t w = write(in_w, p + off, total - off);
            if (w > 0) {
                off += (size_t)w;
            } else if (w < 0 && errno == EINTR) {
                continue;
            } else {
                break;
            }
        }
        sigaction(SIGPIPE, &sa_old, NULL);
    }
    if (in_w >= 0) close(in_w);
    int ofd = -1, efd = -1;
    if (capture_out) ofd = op[0];
    if (capture_err) efd = ep[0];

    char* obuf = NULL;
    char* ebuf = NULL;
    size_t olen = 0, ocap = 0, elen = 0, ecap = 0;
    double deadline = timeout >= 0.0 ? now_sec() + timeout : -1.0;
    int status = 0, reaped = 0;

    for (;;) {
        if (deadline >= 0.0 && now_sec() >= deadline) {
            kill(pid, SIGKILL);
            waitpid(pid, &status, 0);
            if (ofd >= 0) close(ofd);
            if (efd >= 0) close(efd);
            free(obuf);
            free(ebuf);
            char msg[256];
            snprintf(msg, sizeof msg, "Command timed out after %g seconds", timeout);
            pa_raise_c("TimeoutExpired", msg);
        }
        int pipes_open = ofd >= 0 || efd >= 0;
        if (reaped && !pipes_open) break;
        if (pipes_open) {
            struct pollfd pfds[2];
            int nf = 0;
            if (ofd >= 0) {
                pfds[nf].fd = ofd;
                pfds[nf].events = POLLIN;
                pfds[nf].revents = 0;
                nf++;
            }
            if (efd >= 0) {
                pfds[nf].fd = efd;
                pfds[nf].events = POLLIN;
                pfds[nf].revents = 0;
                nf++;
            }
            int wait_ms = -1;
            if (deadline >= 0.0) {
                double rem = deadline - now_sec();
                if (rem < 0.0) rem = 0.0;
                wait_ms = (int)(rem * 1000.0) + 1;
            }
            int pr = poll(pfds, (nfds_t)nf, wait_ms);
            if (pr > 0) {
                for (int i = 0; i < nf; ++i) {
                    if (!pfds[i].revents) continue;
                    int fd = pfds[i].fd;
                    char tmp[8192];
                    ssize_t got = read(fd, tmp, sizeof tmp);
                    if (got > 0) {
                        if (fd == ofd)
                            buf_append(&obuf, &olen, &ocap, tmp, (size_t)got);
                        else
                            buf_append(&ebuf, &elen, &ecap, tmp, (size_t)got);
                    } else if (got == 0 ||
                               (got < 0 && errno != EINTR && errno != EAGAIN)) {
                        close(fd);
                        if (fd == ofd)
                            ofd = -1;
                        else
                            efd = -1;
                    }
                }
            } else if (pr < 0 && errno != EINTR) {
                if (ofd >= 0) {
                    close(ofd);
                    ofd = -1;
                }
                if (efd >= 0) {
                    close(efd);
                    efd = -1;
                }
            }
        } else {
            int wait_ms = 10;
            if (deadline >= 0.0) {
                double rem = deadline - now_sec();
                if (rem < 0.0) rem = 0.0;
                int rms = (int)(rem * 1000.0) + 1;
                if (rms < wait_ms) wait_ms = rms;
            }
            poll(NULL, 0, wait_ms);
        }
        if (!reaped) {
            pid_t w = waitpid(pid, &status, WNOHANG);
            if (w == pid || (w < 0 && errno == ECHILD)) reaped = 1;
        }
    }

    int rc;
    if (WIFEXITED(status))
        rc = WEXITSTATUS(status);
    else if (WIFSIGNALED(status))
        rc = -WTERMSIG(status);
    else
        rc = -1;

    if (text) {
        sp_fold_crlf(obuf, &olen);
        sp_fold_crlf(ebuf, &elen);
    }

    if (check && rc != 0) {
        free(obuf);
        free(ebuf);
        char msg[256];
        snprintf(msg, sizeof msg, "Command returned non-zero exit status %lld", (long long)rc);
        pa_raise_c("CalledProcessError", msg);
    }

    PyAdamasProc* proc =
        (PyAdamasProc*)rc_alloc((int64_t)sizeof(PyAdamasProc), proc_destroy, NULL, PYADAMAS_RC_OBJ_PROC);
    /* Pin proc across both str_new allocations. */
    pa_gc_pin(proc);
    proc->returncode = rc;
    proc->out = str_new(obuf ? obuf : "", (int64_t)olen);
    proc->err = str_new(ebuf ? ebuf : "", (int64_t)elen);
    pa_gc_unpin(proc);
    free(obuf);
    free(ebuf);
    return proc;
}

static int64_t popen_reap(PyAdamasPopen* p, int64_t block);

void popen_destroy(void* p) {
    PyAdamasPopen* q = (PyAdamasPopen*)p;
    if (q->in_fd >= 0) {
        close((int)q->in_fd);
        q->in_fd = -1;
    }
    if (q->out_fd >= 0) {
        close((int)q->out_fd);
        q->out_fd = -1;
    }
    if (q->err_fd >= 0) {
        close((int)q->err_fd);
        q->err_fd = -1;
    }
    if (q->in_obj) {
        pa_rc_dec(q->in_obj);
        q->in_obj = NULL;
    }
    if (q->out_obj) {
        pa_rc_dec(q->out_obj);
        q->out_obj = NULL;
    }
    if (q->err_obj) {
        pa_rc_dec(q->err_obj);
        q->err_obj = NULL;
    }
    /* Fire-and-forget destructor (CPython): reap non-blockingly, else only close parent pipe fds. */
    if (!q->has_rc && q->pid > 0) popen_reap(q, 0);
}

/* Reap child (blocking or non-blocking); returns 1 once exit code is recorded. */
static int64_t popen_reap(PyAdamasPopen* p, int64_t block) {
    if (p->has_rc) return 1;
    int st = 0;
    pid_t w = waitpid((pid_t)p->pid, &st, block ? 0 : WNOHANG);
    if (w == (pid_t)p->pid || (w < 0 && errno == ECHILD)) {
        p->status = st;
        if (WIFEXITED(st))
            p->rc = WEXITSTATUS(st);
        else if (WIFSIGNALED(st))
            p->rc = -WTERMSIG(st);
        else
            p->rc = -1;
        p->has_rc = 1;
        return 1;
    }
    return 0;
}

PyAdamasPopen* pa_popen_new(PyAdamasList* argv, int64_t shell, PyAdamasStr* cwd, int64_t modes,
                          PyAdamasDict* env) {
    int64_t stdin_mode = sp_mode(modes, 0);
    int64_t stdout_mode = sp_mode(modes, 21);
    int64_t stderr_mode = sp_mode(modes, 42);
    int64_t n = argv ? argv->len : 0;
    if (n == 0) pa_raise_c("ValueError", "Popen() needs a non-empty argument list");
    char** cargv = (char**)malloc(sizeof(char*) * (size_t)(n + 1));
    if (!cargv) panic_c("out of memory");
    for (int64_t i = 0; i < n; ++i) cargv[i] = (char*)((PyAdamasStr*)argv->data[i])->data;
    cargv[n] = NULL;

    int ip[2] = {-1, -1}, op[2] = {-1, -1}, ep[2] = {-1, -1};
    int devnull = -1;
    int child_in = -1, child_out = -1, child_err = -1;

    if (stdin_mode == PYADAMAS_SP_PIPE) {
        if (pipe(ip) != 0) {
            free(cargv);
            pa_raise_c("OSError", "Popen: pipe failed");
        }
        child_in = ip[0];
    } else if (stdin_mode == PYADAMAS_SP_DEVNULL) {
        devnull = open("/dev/null", O_RDWR);
        child_in = devnull;
    }
    if (stdout_mode == PYADAMAS_SP_PIPE) {
        if (pipe(op) != 0) {
            free(cargv);
            pa_raise_c("OSError", "Popen: pipe failed");
        }
        child_out = op[1];
    } else if (stdout_mode == PYADAMAS_SP_DEVNULL) {
        if (devnull < 0) devnull = open("/dev/null", O_RDWR);
        child_out = devnull;
    }
    if (stderr_mode == PYADAMAS_SP_STDOUT) {
        /* Merge stderr into stdout (fall back to fd 1 if inherited). */
        child_err = child_out >= 0 ? child_out : 1;
    } else if (stderr_mode == PYADAMAS_SP_PIPE) {
        if (pipe(ep) != 0) {
            free(cargv);
            pa_raise_c("OSError", "Popen: pipe failed");
        }
        child_err = ep[1];
    } else if (stderr_mode == PYADAMAS_SP_DEVNULL) {
        if (devnull < 0) devnull = open("/dev/null", O_RDWR);
        child_err = devnull;
    }

    char** envp = sp_env_build(env);
    pid_t pid = fork();
    if (pid < 0) {
        sp_env_free(envp);
        free(cargv);
        pa_raise_c("OSError", "Popen: fork failed");
    }
    if (pid == 0) {
        int cl[7] = {ip[0], ip[1], op[0], op[1], ep[0], ep[1], devnull};
        child_setup(child_in, child_out, child_err, cl, 7, cwd ? cwd->data : NULL, cargv,
                    shell, envp);
    }
    free(cargv);
    sp_env_free(envp);

    if (ip[0] >= 0) close(ip[0]);
    if (op[1] >= 0) close(op[1]);
    if (ep[1] >= 0) close(ep[1]);
    if (devnull >= 0) close(devnull);

    PyAdamasPopen* p =
        (PyAdamasPopen*)rc_alloc((int64_t)sizeof(PyAdamasPopen), popen_destroy, NULL, PYADAMAS_RC_OBJ_POPEN);
    p->magic = PYADAMAS_POPEN_MAGIC;
    p->pid = (int64_t)pid;
    p->status = 0;
    p->has_rc = 0;
    p->rc = 0;
    p->in_fd = ip[1];
    p->out_fd = op[0];
    p->err_fd = ep[0];
    p->in_obj = NULL;
    p->out_obj = NULL;
    p->err_obj = NULL;
    return p;
}

int64_t pa_popen_wait(PyAdamasPopen* p, double timeout) {
    if (popen_reap(p, 0)) return p->rc;
    if (timeout < 0.0) {
        popen_reap(p, 1);
        return p->rc;
    }
    double deadline = now_sec() + timeout;
    for (;;) {
        if (popen_reap(p, 0)) return p->rc;
        if (now_sec() >= deadline) {
            char msg[256];
            snprintf(msg, sizeof msg, "Timeout %g expired", timeout);
            pa_raise_c("TimeoutExpired", msg);
        }
        poll(NULL, 0, 1);
    }
}

void pa_popen_kill(PyAdamasPopen* p) {
    if (!p->has_rc) kill((pid_t)p->pid, SIGKILL);
}

void pa_popen_terminate(PyAdamasPopen* p) {
    if (!p->has_rc) kill((pid_t)p->pid, SIGTERM);
}

void pa_popen_send_signal(PyAdamasPopen* p, int64_t sig) {
    if (!p->has_rc) kill((pid_t)p->pid, (int)sig);
}

/* Drain fd until EOF into buffer. */
static void drain(int64_t* fd, char** buf, size_t* len, size_t* cap) {
    char tmp[8192];
    for (;;) {
        ssize_t got = read((int)*fd, tmp, sizeof tmp);
        if (got > 0) {
            buf_append(buf, len, cap, tmp, (size_t)got);
        } else if (got == 0) {
            close((int)*fd);
            *fd = -1;
            return;
        } else if (errno != EINTR) {
            close((int)*fd);
            *fd = -1;
            return;
        }
    }
}

/* communicate(input): write input, close stdin, drain stdout/stderr, reap; returns [stdout, stderr]. */
PyAdamasList* pa_popen_communicate(PyAdamasPopen* p, PyAdamasStr* input) {
    if (input && p->in_obj) {
        pa_file_write(p->in_obj, input);
        pa_file_close(p->in_obj);
    } else if (p->in_fd >= 0) {
        if (input && input->len) {
            const char* q = input->data;
            size_t left = (size_t)input->len;
            while (left > 0) {
                ssize_t w = write((int)p->in_fd, q, left);
                if (w > 0) {
                    q += w;
                    left -= (size_t)w;
                } else if (w < 0 && errno != EINTR) {
                    break;
                }
            }
        }
        close((int)p->in_fd);
        p->in_fd = -1;
    }

    char* obuf = NULL;
    char* ebuf = NULL;
    size_t olen = 0, ocap = 0, elen = 0, ecap = 0;

    if (p->out_obj && p->err_obj) {
        /* Read sequentially once both pipes are wrapped in file objects. */
        PyAdamasStr* a = pa_file_read(p->out_obj, -1);
        /* Pin a across the second read allocation. */
        pa_gc_pin(a);
        PyAdamasStr* b = pa_file_read(p->err_obj, -1);
        buf_append(&obuf, &olen, &ocap, a->data, (size_t)a->len);
        buf_append(&ebuf, &elen, &ecap, b->data, (size_t)b->len);
        pa_gc_unpin(a);
        pa_rc_dec(a);
        pa_rc_dec(b);
    } else if (p->out_obj) {
        PyAdamasStr* a = pa_file_read(p->out_obj, -1);
        buf_append(&obuf, &olen, &ocap, a->data, (size_t)a->len);
        pa_rc_dec(a);
        if (p->err_fd >= 0) drain(&p->err_fd, &ebuf, &elen, &ecap);
    } else if (p->err_obj) {
        PyAdamasStr* b = pa_file_read(p->err_obj, -1);
        buf_append(&ebuf, &elen, &ecap, b->data, (size_t)b->len);
        pa_rc_dec(b);
        if (p->out_fd >= 0) drain(&p->out_fd, &obuf, &olen, &ocap);
    } else {
        while (p->out_fd >= 0 || p->err_fd >= 0) {
            struct pollfd pfds[2];
            int nf = 0;
            if (p->out_fd >= 0) {
                pfds[nf].fd = (int)p->out_fd;
                pfds[nf].events = POLLIN;
                pfds[nf].revents = 0;
                nf++;
            }
            if (p->err_fd >= 0) {
                pfds[nf].fd = (int)p->err_fd;
                pfds[nf].events = POLLIN;
                pfds[nf].revents = 0;
                nf++;
            }
            int pr = poll(pfds, (nfds_t)nf, -1);
            if (pr < 0) {
                if (errno == EINTR) continue;
                break;
            }
            for (int i = 0; i < nf; ++i) {
                if (!pfds[i].revents) continue;
                if ((int64_t)pfds[i].fd == p->out_fd)
                    drain(&p->out_fd, &obuf, &olen, &ocap);
                else
                    drain(&p->err_fd, &ebuf, &elen, &ecap);
            }
        }
    }

    popen_reap(p, 1);

    PyAdamasList* out = pa_list_new(2, 1);
    /* Pin out/so/se across sequential allocations. */
    pa_gc_pin(out);
    PyAdamasStr* so = str_new(obuf ? obuf : "", (int64_t)olen);
    pa_gc_pin(so);
    PyAdamasStr* se = str_new(ebuf ? ebuf : "", (int64_t)elen);
    pa_list_append(out, (int64_t)so, 2);
    pa_list_append(out, (int64_t)se, 2);
    pa_gc_unpin(so);
    pa_gc_unpin(out);
    free(obuf);
    free(ebuf);
    return out;
}

/* Non-blocking poll returning None box (pa_dyn_none()) if running, else raw exit code. */
int64_t pa_popen_poll(PyAdamasPopen* p) {
    if (p && popen_reap(p, 0)) return p->rc;
    return pa_dyn_none();
}

#endif
