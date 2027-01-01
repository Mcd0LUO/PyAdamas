#if !defined(_WIN32)

#include "rt_subprocess_private.h"

#include <errno.h>
#include <fcntl.h>
#include <signal.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include <unistd.h>
#if defined(__linux__)
#include <sys/syscall.h>
#endif

extern char** environ;

/* Reject embedded NULs in argv/cwd before fork (execve would silently truncate). */
static void sp_check_args(PyAdamasList* argv, int64_t n, PyAdamasStr* cwd) {
    for (int64_t i = 0; i < n; ++i) {
        PyAdamasStr* s = (PyAdamasStr*)argv->data[i];
        if (strlen(s->data) != (size_t)s->len)
            pa_raise_c("ValueError", "embedded null byte");
    }
    if (cwd && strlen(cwd->data) != (size_t)cwd->len)
        pa_raise_c("ValueError", "embedded null byte");
}

/* Build the shell argv in the parent so the post-fork child only uses async-signal-safe ops. */
static char** sp_shell_argv(char** cargv, int64_t n) {
    char** sa = (char**)malloc(sizeof(char*) * (size_t)(n + 3));
    if (!sa) panic_c("out of memory");
    sa[0] = (char*)"sh";
    sa[1] = (char*)"-c";
    for (int64_t i = 0; i < n; ++i) sa[i + 2] = cargv[i];
    sa[n + 2] = NULL;
    return sa;
}

/* Join dir + '/' + name into a fresh string. */
static char* sp_path_join(const char* dir, size_t dlen, const char* name, size_t nlen) {
    char* out = (char*)malloc(dlen + 1 + nlen + 1);
    if (!out) panic_c("out of memory");
    memcpy(out, dir, dlen);
    out[dlen] = '/';
    memcpy(out + dlen + 1, name, nlen + 1);
    return out;
}

static char* sp_getcwd(void) {
    size_t cap = 512;
    for (;;) {
        char* buf = (char*)malloc(cap);
        if (!buf) panic_c("out of memory");
        if (getcwd(buf, cap)) return buf;
        free(buf);
        if (errno != ERANGE) return NULL;
        cap *= 2;
    }
}

/* Absolute base directory for relative/empty PATH entries: the child cwd when
   set, else the parent cwd. NULL when the parent cwd is unavailable. */
static char* sp_resolve_base(const char* cwd) {
    if (cwd && cwd[0] == '/') {
        size_t cl = strlen(cwd);
        char* d = (char*)malloc(cl + 1);
        if (!d) panic_c("out of memory");
        memcpy(d, cwd, cl + 1);
        return d;
    }
    char* pwd = sp_getcwd();
    if (!pwd) return NULL;
    if (!cwd || !cwd[0]) return pwd;
    size_t a = strlen(pwd), b = strlen(cwd);
    char* out = (char*)malloc(a + 1 + b + 1);
    if (!out) panic_c("out of memory");
    memcpy(out, pwd, a);
    out[a] = '/';
    memcpy(out + a + 1, cwd, b + 1);
    free(pwd);
    return out;
}

/* Resolve a bare program name using PATH in the parent. Returns an absolute
   path when found. On a miss returns NULL and sets *found_err to EACCES/ENOENT;
   returns NULL with *found_err == 0 when prog contains '/' (execve resolves it
   in the child). */
static char* sp_resolve_path(const char* prog, char** envp, const char* cwd, int* found_err) {
    *found_err = 0;
    if (!prog || strchr(prog, '/')) return NULL;
    if (!prog[0]) {
        *found_err = ENOENT;
        return NULL;
    }
    const char* path = NULL;
    if (envp) {
        for (char** e = envp; *e; ++e) {
            if (strncmp(*e, "PATH=", 5) == 0) {
                path = *e + 5;
                break;
            }
        }
    } else {
        path = getenv("PATH");
    }
    if (!path) path = "/bin:/usr/bin";
    size_t plen = strlen(prog);
    char* base = NULL;
    size_t blen = 0;
    int base_tried = 0;
    int saw_eacces = 0;
    const char* p = path;
    for (;;) {
        const char* q = strchr(p, ':');
        size_t dlen = q ? (size_t)(q - p) : strlen(p);
        char* cand;
        if (dlen > 0 && p[0] == '/') {
            cand = sp_path_join(p, dlen, prog, plen);
        } else {
            /* Lazily resolve base so absolute PATH entries work even if getcwd() fails. */
            if (!base_tried) {
                base = sp_resolve_base(cwd);
                blen = base ? strlen(base) : 0;
                base_tried = 1;
            }
            if (!base) {
                if (!q) break;
                p = q + 1;
                continue;
            }
            if (dlen > 0) {
                /* Relative PATH entry: resolve against the absolute base first. */
                char* dir = (char*)malloc(blen + 1 + dlen + 1);
                if (!dir) panic_c("out of memory");
                memcpy(dir, base, blen);
                dir[blen] = '/';
                memcpy(dir + blen + 1, p, dlen);
                dir[blen + 1 + dlen] = '\0';
                cand = sp_path_join(dir, blen + 1 + dlen, prog, plen);
                free(dir);
            } else {
                /* Empty PATH entry means the current directory. */
                cand = sp_path_join(base, blen, prog, plen);
            }
        }
        struct stat sb;
        if (stat(cand, &sb) == 0 && !S_ISDIR(sb.st_mode)) {
            if (access(cand, X_OK) == 0) {
                free(base);
                return cand;
            }
            saw_eacces = 1;
        }
        free(cand);
        if (!q) break;
        p = q + 1;
    }
    free(base);
    *found_err = saw_eacces ? EACCES : ENOENT;
    return NULL;
}

/* Exception class and message for an unresolved bare program name. */
static const char* sp_missing_exc(int err, char* msg, size_t cap, const char* prog) {
    if (err == EACCES) {
        snprintf(msg, cap, "[Errno 13] Permission denied: '%s'", prog);
        return "PermissionError";
    }
    snprintf(msg, cap, "[Errno 2] No such file or directory: '%s'", prog);
    return "FileNotFoundError";
}

/* Close all inherited fds > 2 after stdio dup2 so the child does not leak parent handles. */
static void child_close_fds(void) {
#if defined(__linux__) && defined(SYS_close_range)
    if (syscall(SYS_close_range, 3U, ~0U, 0) == 0) return;
#endif
    long mx = sysconf(_SC_OPEN_MAX);
    if (mx < 3) mx = 1024;
    if (mx > 1048576) mx = 1048576;
    for (int fd = 3; fd < (int)mx; ++fd) close(fd);
}

/* Child setup: dup2 stdio, close all other inherited fds, chdir, execve. */
static void child_setup(int c_in, int c_out, int c_err, const char* cwd,
                        char** argv, const char* exec_file, char** envp) {
    if (c_in >= 0 && c_in != 0) dup2(c_in, 0);
    if (c_out >= 0 && c_out != 1) dup2(c_out, 1);
    if (c_err >= 0 && c_err != 2) dup2(c_err, 2);
    child_close_fds();
    if (cwd && cwd[0] && chdir(cwd) != 0) _exit(127);
    execve(exec_file, argv, envp ? envp : environ);
    _exit(127);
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
    sp_check_args(argv, n, cwd);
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
        devnull = open("/dev/null", O_RDWR);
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
        if (devnull < 0) devnull = open("/dev/null", O_RDWR);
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
        if (devnull < 0) devnull = open("/dev/null", O_RDWR);
        if (devnull < 0) pa_raise_c("OSError", "subprocess: cannot open /dev/null");
        child_err = devnull;
    } else if (stderr_mode > 0) {
        child_err = (int)stderr_mode;
    }

    char** envp = sp_env_build(env);
    char** shell_argv = shell ? sp_shell_argv(cargv, n) : NULL;
    char* resolved = NULL;
    int rerr = 0;
    if (!shell) resolved = sp_resolve_path(cargv[0], envp, cwd ? cwd->data : NULL, &rerr);
    if (!shell && !resolved && (!cargv[0] || strchr(cargv[0], '/') == NULL)) {
        /* Bare name missing from PATH: raise in the parent instead of letting
           execve() run a cwd-relative file of the same name. */
        if (op[0] >= 0) close(op[0]);
        if (op[1] >= 0) close(op[1]);
        if (ep[0] >= 0) close(ep[0]);
        if (ep[1] >= 0) close(ep[1]);
        if (ip[0] >= 0) close(ip[0]);
        if (ip[1] >= 0) close(ip[1]);
        if (devnull >= 0) close(devnull);
        char msg[512];
        const char* exc = sp_missing_exc(rerr, msg, sizeof msg, cargv[0] ? cargv[0] : "");
        sp_env_free(envp);
        free(shell_argv);
        free(cargv);
        pa_raise_c(exc, msg);
    }
    const char* exec_file = shell ? "/bin/sh" : (resolved ? resolved : cargv[0]);
    char** exec_argv = shell ? shell_argv : cargv;
    pid_t pid = fork();
    if (pid < 0) {
        free(resolved);
        free(shell_argv);
        sp_env_free(envp);
        free(cargv);
        pa_raise_c("OSError", "subprocess: fork failed");
    }
    if (pid == 0)
        child_setup(child_in, child_out, child_err, cwd ? cwd->data : NULL,
                    exec_argv, exec_file, envp);
    free(resolved);
    free(shell_argv);
    free(cargv);
    sp_env_free(envp);
    /* Close child/temp fds in parent; retain capture ends for poll loop. */
    if (ip[0] >= 0) close(ip[0]);
    int in_w = ip[1];
    ip[1] = -1;
    if (op[1] >= 0) close(op[1]);
    if (ep[1] >= 0) close(ep[1]);
    if (devnull >= 0) close(devnull);
    const char* in_ptr = input ? input->data : NULL;
    size_t in_off = 0, in_total = input ? (size_t)input->len : 0;
    struct sigaction sa_old;
    int sig_saved = 0;
    if (in_w >= 0) {
        int fl = fcntl(in_w, F_GETFL, 0);
        if (fl >= 0) fcntl(in_w, F_SETFL, fl | O_NONBLOCK);
        if (in_total == 0) {
            close(in_w);
            in_w = -1;
        } else {
            struct sigaction sa_ign;
            memset(&sa_ign, 0, sizeof sa_ign);
            sa_ign.sa_handler = SIG_IGN;
            sigemptyset(&sa_ign.sa_mask);
            sigaction(SIGPIPE, &sa_ign, &sa_old);
            sig_saved = 1;
        }
    }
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
            if (in_w >= 0) close(in_w);
            if (ofd >= 0) close(ofd);
            if (efd >= 0) close(efd);
            if (sig_saved) sigaction(SIGPIPE, &sa_old, NULL);
            free(obuf);
            free(ebuf);
            char msg[256];
            snprintf(msg, sizeof msg, "Command timed out after %g seconds", timeout);
            pa_raise_c("TimeoutExpired", msg);
        }
        if (reaped && ofd < 0 && efd < 0 && in_w < 0) break;
        int pipes_open = ofd >= 0 || efd >= 0 || in_w >= 0;
        if (pipes_open) {
            struct pollfd pfds[3];
            int nf = 0, out_i = -1, in_i = -1;
            if (ofd >= 0) {
                pfds[nf].fd = ofd;
                pfds[nf].events = POLLIN;
                pfds[nf].revents = 0;
                out_i = nf++;
            }
            if (efd >= 0) {
                pfds[nf].fd = efd;
                pfds[nf].events = POLLIN;
                pfds[nf].revents = 0;
                nf++;
            }
            if (in_w >= 0) {
                pfds[nf].fd = in_w;
                pfds[nf].events = POLLOUT;
                pfds[nf].revents = 0;
                in_i = nf++;
            }
            int wait_ms = -1;
            if (deadline >= 0.0) {
                double rem = deadline - now_sec();
                if (rem < 0.0) rem = 0.0;
                wait_ms = rem > 2147483.0 ? 2147483647 : (int)(rem * 1000.0) + 1;
            } else if (ofd < 0 && efd < 0) {
                wait_ms = 10;
            }
            int pr = poll(pfds, (nfds_t)nf, wait_ms);
            if (pr > 0) {
                for (int i = 0; i < nf; ++i) {
                    if (!pfds[i].revents) continue;
                    if (i == in_i) {
                        if (in_w >= 0) {
                            short rev = pfds[i].revents;
                            if (rev & (POLLERR | POLLHUP | POLLNVAL)) {
                                close(in_w);
                                in_w = -1;
                            } else if (rev & POLLOUT) {
                                while (in_off < in_total) {
                                    ssize_t w = write(in_w, in_ptr + in_off, in_total - in_off);
                                    if (w > 0) {
                                        in_off += (size_t)w;
                                    } else if (w < 0 && errno == EINTR) {
                                        continue;
                                    } else if (w < 0 && (errno == EAGAIN || errno == EWOULDBLOCK)) {
                                        break;
                                    } else {
                                        in_off = in_total;
                                        break;
                                    }
                                }
                                if (in_off >= in_total) {
                                    close(in_w);
                                    in_w = -1;
                                }
                            }
                        }
                        continue;
                    }
                    int is_out = i == out_i;
                    int *slot = is_out ? &ofd : &efd;
                    if (*slot < 0) continue;
                    int fd = pfds[i].fd;
                    char tmp[8192];
                    ssize_t got = read(fd, tmp, sizeof tmp);
                    if (got > 0) {
                        if (is_out)
                            buf_append(&obuf, &olen, &ocap, tmp, (size_t)got);
                        else
                            buf_append(&ebuf, &elen, &ecap, tmp, (size_t)got);
                    } else if (got == 0 ||
                               (got < 0 && errno != EINTR && errno != EAGAIN)) {
                        close(fd);
                        *slot = -1;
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
                if (in_w >= 0) {
                    close(in_w);
                    in_w = -1;
                }
            }
        } else {
            int wait_ms = 10;
            if (deadline >= 0.0) {
                double rem = deadline - now_sec();
                if (rem < 0.0) rem = 0.0;
                int rms = rem > 2147483.0 ? 2147483647 : (int)(rem * 1000.0) + 1;
                if (rms < wait_ms) wait_ms = rms;
            }
            poll(NULL, 0, wait_ms);
        }
        if (!reaped) {
            pid_t w = waitpid(pid, &status, WNOHANG);
            if (w == pid || (w < 0 && errno == ECHILD)) {
                reaped = 1;
                if (in_w >= 0) {
                    close(in_w);
                    in_w = -1;
                }
            }
        }
    }
    if (sig_saved) sigaction(SIGPIPE, &sa_old, NULL);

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
    sp_check_args(argv, n, cwd);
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
    char** shell_argv = shell ? sp_shell_argv(cargv, n) : NULL;
    char* resolved = NULL;
    int rerr = 0;
    if (!shell) resolved = sp_resolve_path(cargv[0], envp, cwd ? cwd->data : NULL, &rerr);
    if (!shell && !resolved && (!cargv[0] || strchr(cargv[0], '/') == NULL)) {
        /* Bare name missing from PATH: raise in the parent instead of letting
           execve() run a cwd-relative file of the same name. */
        if (op[0] >= 0) close(op[0]);
        if (op[1] >= 0) close(op[1]);
        if (ep[0] >= 0) close(ep[0]);
        if (ep[1] >= 0) close(ep[1]);
        if (ip[0] >= 0) close(ip[0]);
        if (ip[1] >= 0) close(ip[1]);
        if (devnull >= 0) close(devnull);
        char msg[512];
        const char* exc = sp_missing_exc(rerr, msg, sizeof msg, cargv[0] ? cargv[0] : "");
        sp_env_free(envp);
        free(shell_argv);
        free(cargv);
        pa_raise_c(exc, msg);
    }
    const char* exec_file = shell ? "/bin/sh" : (resolved ? resolved : cargv[0]);
    char** exec_argv = shell ? shell_argv : cargv;
    pid_t pid = fork();
    if (pid < 0) {
        free(resolved);
        free(shell_argv);
        sp_env_free(envp);
        free(cargv);
        pa_raise_c("OSError", "Popen: fork failed");
    }
    if (pid == 0)
        child_setup(child_in, child_out, child_err, cwd ? cwd->data : NULL,
                    exec_argv, exec_file, envp);
    free(resolved);
    free(shell_argv);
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

/* communicate(input): write input, close stdin, drain stdout/stderr, reap; returns [stdout, stderr]. */
PyAdamasList* pa_popen_communicate(PyAdamasPopen* p, PyAdamasStr* input) {
    const char* in_ptr = input ? input->data : NULL;
    size_t in_off = 0, in_total = input ? (size_t)input->len : 0;
    int in_fd = -1, in_wrapped = 0;
    if (p->in_obj) {
        in_fd = (int)pa_file_fileno(p->in_obj);
        in_wrapped = 1;
    } else if (p->in_fd >= 0) {
        in_fd = (int)p->in_fd;
        p->in_fd = -1;
    }
    int out_fd = -1, err_fd = -1, out_wrapped = 0, err_wrapped = 0;
    if (p->out_obj) {
        out_fd = (int)pa_file_fileno(p->out_obj);
        out_wrapped = 1;
    } else if (p->out_fd >= 0) {
        out_fd = (int)p->out_fd;
        p->out_fd = -1;
    }
    if (p->err_obj) {
        err_fd = (int)pa_file_fileno(p->err_obj);
        err_wrapped = 1;
    } else if (p->err_fd >= 0) {
        err_fd = (int)p->err_fd;
        p->err_fd = -1;
    }
    struct sigaction sa_old;
    int sig_saved = 0;
    if (in_fd >= 0) {
        if (in_total == 0) {
            if (in_wrapped) pa_file_close(p->in_obj);
            else close(in_fd);
            in_fd = -1;
        } else {
            int fl = fcntl(in_fd, F_GETFL, 0);
            if (fl >= 0) fcntl(in_fd, F_SETFL, fl | O_NONBLOCK);
            struct sigaction sa_ign;
            memset(&sa_ign, 0, sizeof sa_ign);
            sa_ign.sa_handler = SIG_IGN;
            sigemptyset(&sa_ign.sa_mask);
            sigaction(SIGPIPE, &sa_ign, &sa_old);
            sig_saved = 1;
        }
    }

    char* obuf = NULL;
    char* ebuf = NULL;
    size_t olen = 0, ocap = 0, elen = 0, ecap = 0;

    while (out_fd >= 0 || err_fd >= 0 || in_fd >= 0) {
        struct pollfd pfds[3];
        int nf = 0, out_i = -1, in_i = -1;
        if (out_fd >= 0) {
            pfds[nf].fd = out_fd;
            pfds[nf].events = POLLIN;
            pfds[nf].revents = 0;
            out_i = nf++;
        }
        if (err_fd >= 0) {
            pfds[nf].fd = err_fd;
            pfds[nf].events = POLLIN;
            pfds[nf].revents = 0;
            nf++;
        }
        if (in_fd >= 0) {
            pfds[nf].fd = in_fd;
            pfds[nf].events = POLLOUT;
            pfds[nf].revents = 0;
            in_i = nf++;
        }
        int pr = poll(pfds, (nfds_t)nf, -1);
        if (pr < 0) {
            if (errno == EINTR) continue;
            break;
        }
        for (int i = 0; i < nf; ++i) {
            if (!pfds[i].revents) continue;
            if (i == in_i) {
                if (in_fd < 0) continue;
                short rev = pfds[i].revents;
                if (rev & (POLLERR | POLLHUP | POLLNVAL)) {
                    if (in_wrapped) pa_file_close(p->in_obj);
                    else close(in_fd);
                    in_fd = -1;
                } else if (rev & POLLOUT) {
                    while (in_off < in_total) {
                        ssize_t w = write(in_fd, in_ptr + in_off, in_total - in_off);
                        if (w > 0) {
                            in_off += (size_t)w;
                        } else if (w < 0 && errno == EINTR) {
                            continue;
                        } else if (w < 0 && (errno == EAGAIN || errno == EWOULDBLOCK)) {
                            break;
                        } else {
                            in_off = in_total;
                            break;
                        }
                    }
                    if (in_off >= in_total) {
                        if (in_wrapped) pa_file_close(p->in_obj);
                        else close(in_fd);
                        in_fd = -1;
                    }
                }
                continue;
            }
            int is_out = i == out_i;
            int *slot = is_out ? &out_fd : &err_fd;
            if (*slot < 0) continue;
            char tmp[8192];
            ssize_t got = read(pfds[i].fd, tmp, sizeof tmp);
            if (got > 0) {
                if (is_out)
                    buf_append(&obuf, &olen, &ocap, tmp, (size_t)got);
                else
                    buf_append(&ebuf, &elen, &ecap, tmp, (size_t)got);
            } else if (got == 0 ||
                       (got < 0 && errno != EINTR && errno != EAGAIN && errno != EWOULDBLOCK)) {
                if (is_out) {
                    if (!out_wrapped) close(out_fd);
                    out_fd = -1;
                } else {
                    if (!err_wrapped) close(err_fd);
                    err_fd = -1;
                }
            }
        }
    }
    if (sig_saved) sigaction(SIGPIPE, &sa_old, NULL);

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
