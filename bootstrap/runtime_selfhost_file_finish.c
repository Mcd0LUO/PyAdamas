/* File object wrappers closing runtime/rt_file.c (25/25 exports).
   Mode parsing, access flags, newline normalization and byte equality run as kernels. */
#include "rt_internal.h"

extern int64_t kernel_rt_file_mode_parse(const uint8_t* mode, int64_t n);
extern int64_t kernel_rt_file_access_flags(int64_t base, int64_t plus);
extern int64_t kernel_rt_file_newline_mode(int64_t binm, int64_t newline);
extern int64_t kernel_rt_file_bytes_eq(const uint8_t* a, int64_t an,
                                       const uint8_t* b, int64_t bn);

#define MARK(fn) extern __typeof__(fn) pilot_##fn __attribute__((alias(#fn)))

#include <errno.h>
#if defined(_WIN32)
#include "win_shim/utf8.h"
#include "win_shim/utf8_codec.h"
#include <fcntl.h>
#include <io.h>
#include <sys/stat.h>
#define file_seek64 _fseeki64
#define file_tell64 _ftelli64
#else
#include <iconv.h>
#define file_seek64 fseeko
#define file_tell64 ftello
#endif
#include <unistd.h>
#if !defined(_WIN32)
#include <sys/stat.h>
#endif


/* newline mode matching Python open(). */
enum { PYADAMAS_NL_UNIVERSAL = 0, PYADAMAS_NL_NONE = 1, PYADAMAS_NL_LF = 2, PYADAMAS_NL_CR = 3,
       PYADAMAS_NL_CRLF = 4 };

struct PyAdamasFile {
    FILE* fp;
    int64_t fd;
    int64_t closed;
    int64_t closefd;
    int64_t binary;
    int64_t readable;
    int64_t writable;
    int64_t newline;
    char* vbuf;       /* custom full buffer (user >1 or default 4 KiB for regular files) */
    PyAdamasStr* name;    /* owned */
    PyAdamasStr* mode;    /* owned, normalized Python mode */
    PyAdamasStr* encoding; /* owned, normalized encoding name */
    PyAdamasStr* errors;  /* owned: strict / ignore / replace */
    iconv_t dec_cd;   /* source -> UTF-8; NULL means identity */
    iconv_t enc_cd;   /* UTF-8 -> target */
    /* Decoded UTF-8 buffer after newline translation. */
    char* dbuf;
    int64_t dlen;
    int64_t dpos;
    int64_t dcap;
    /* Incomplete trailing multibyte bytes carried to next chunk. */
    char rawleft[16];
    int64_t rawleft_len;
    int64_t pending_cr;
    int64_t eof;
    int64_t text_off;  /* logical text position (decoded UTF-8 bytes) */
    int64_t raw_base;  /* raw file offset of current decode chunk */
    /* Streaming fds (pipes/tty/sockets) use a single read(2) instead of fread so readline/read
       do not block waiting to fill the buffer or reach EOF. */
    int64_t streaming;
};

/* Pipes/consoles must return available bytes promptly instead of looping in CRT fread. */
static int64_t file_fd_streaming(int64_t fd) {
#if defined(_WIN32)
    if (fd < 0) return 0;
    intptr_t handle = _get_osfhandle((int)fd);
    if (handle == -1) return 0;
    DWORD type = GetFileType((HANDLE)handle);
    return type == FILE_TYPE_PIPE || type == FILE_TYPE_CHAR;
#else
    struct stat st;
    if (fd < 0 || fstat((int)fd, &st) != 0) return 0;
    return !S_ISREG(st.st_mode);
#endif
}

static void pilot_file_destroy(void* p) {
    PyAdamasFile* f = (PyAdamasFile*)p;
    if (f->fp) {
        fclose(f->fp);
        f->fp = NULL;
    }
    free(f->vbuf);
    free(f->dbuf);
    if (f->name) pa_rc_dec(f->name);
    if (f->mode) pa_rc_dec(f->mode);
    if (f->encoding) pa_rc_dec(f->encoding);
    if (f->errors) pa_rc_dec(f->errors);
    if (f->dec_cd) iconv_close(f->dec_cd);
    if (f->enc_cd) iconv_close(f->enc_cd);
}

static char* file_cstr(PyAdamasStr* s) {
    char* p = (char*)malloc((size_t)s->len + 1);
    if (!p) panic_c("out of memory");
    memcpy(p, s->data, (size_t)s->len);
    p[s->len] = 0;
    return p;
}

static PyAdamasStr* file_norm_lower(PyAdamasStr* s) {
    PyAdamasStr* out = str_alloc_raw(s->len);
    char* p = (char*)out->data;
    for (int64_t i = 0; i < s->len; ++i) {
        char c = s->data[i];
        p[i] = (c >= 'A' && c <= 'Z') ? (char)(c - 'A' + 'a') : c;
    }
    return str_seal_n(out, s->pub);  /* ASCII lowercasing preserves code-point count */
}

static int file_str_is(PyAdamasStr* s, const char* lit) {
    size_t n = strlen(lit);
    return s && s->len == (int64_t)n &&
           kernel_rt_file_bytes_eq((const uint8_t*)s->data, s->len,
                                   (const uint8_t*)lit, (int64_t)n);
}
#if defined(_WIN32)
static int win_open_error(wchar_t* path, int err) {
    if (err == EACCES) {
        DWORD attr = GetFileAttributesW(path);
        if (attr != INVALID_FILE_ATTRIBUTES && (attr & FILE_ATTRIBUTE_DIRECTORY)) return EISDIR;
    }
    if (err == ENOENT) {
        /* The CRT also reports ENOENT when a parent is a regular file. */
        for (size_t i = wcslen(path); i > 1; --i) {
            if (path[i - 1] != L'/' && path[i - 1] != L'\\') continue;
            path[i - 1] = 0;
            DWORD attr = GetFileAttributesW(path);
            if (attr != INVALID_FILE_ATTRIBUTES)
                return (attr & FILE_ATTRIBUTE_DIRECTORY) ? err : ENOTDIR;
        }
    }
    return err;
}
#endif


/* Map fopen errno to OSError subclasses (FileNotFoundError/FileExistsError/etc.). */
static void file_open_raise(PyAdamasStr* path, int err) {
    const char* type = "OSError";
    switch (err) {
        case ENOENT: type = "FileNotFoundError"; break;
        case EEXIST: type = "FileExistsError"; break;
        case EACCES:
        case EPERM: type = "PermissionError"; break;
        case ENOTDIR: type = "NotADirectoryError"; break;
        case EISDIR: type = "IsADirectoryError"; break;
        default: break;
    }
    char buf[1200];
    snprintf(buf, sizeof buf, "[Errno %d] %s: '%.*s'", err, strerror(err),
             path ? (int)path->len : 0, path ? path->data : "");
    pa_raise_c(type, buf);
}

PyAdamasFile* pa_file_open(PyAdamasStr* path, int64_t fd, PyAdamasStr* mode, int64_t buffering,
                         int64_t newline, int64_t closefd) {
    const char* mp = mode ? mode->data : "r";
    int64_t mlen = mode ? mode->len : 1;
    int64_t mres = kernel_rt_file_mode_parse((const uint8_t*)mp, mlen);
    if (mres == -1) pa_raise_c("ValueError", "invalid open() mode");
    if (mres == -2)
        pa_raise_c("ValueError", "invalid mode: exactly one of r/w/a/x expected");
    if (mres == -3) pa_raise_c("ValueError", "invalid open() mode");
    if (mres == -4)
        pa_raise_c("ValueError", "can't have text and binary mode at once");
    int base_code = (int)(mres & 255);
    char base = base_code == 1 ? 'r' : base_code == 2 ? 'w' : base_code == 3 ? 'a' : 'x';
    int plus = (int)((mres >> 8) & 1);
    int bin = (int)((mres >> 9) & 1);
    if (buffering == 0 && !bin)
        pa_raise_c("ValueError", "can't have unbuffered text I/O");

    char cmode[8];
    int cn = 0;
    cmode[cn++] = base == 'x' ? 'w' : base;
#if !defined(_WIN32)
    if (base == 'x') cmode[cn++] = 'x';
#endif
    if (plus) cmode[cn++] = '+';
#if defined(_WIN32)
    /* Disable CRT newline translation; handled explicitly in file_translate_write/file_fill. */
    cmode[cn++] = 'b';
#else
    if (bin) cmode[cn++] = 'b';
#endif
    cmode[cn] = 0;

    FILE* fp = NULL;
    int64_t fdnum = fd;
    if (fd >= 0) {
        int fdc = (int)fd;
        if (!closefd) {
            fdc = dup(fdc);
            if (fdc < 0) pa_raise_c("OSError", "bad file descriptor");
        }
        fdnum = fdc;
        fp = fdopen(fdc, cmode);
        if (!fp) {
            if (!closefd) close(fdc);
            pa_raise_c("OSError", "cannot open file descriptor");
        }
    } else {
#if defined(_WIN32)
        wchar_t* p = pa_win_path(path->data);
        if (!p) file_open_raise(path, errno);
        wchar_t wm[8];
        for (int i = 0; i <= cn; ++i) wm[i] = cmode[i];
        /* Guard against MSVCRT ignoring fopen "x" mode and truncating existing files. */
        if (base == 'x') {
            int flags = _O_BINARY | _O_CREAT | _O_EXCL | (plus ? _O_RDWR : _O_WRONLY);
            int raw = _wopen(p, flags, _S_IREAD | _S_IWRITE);
            if (raw >= 0) {
                fp = _wfdopen(raw, wm);
                if (!fp) {
                    int saved = errno;
                    _close(raw);
                    errno = saved;
                }
            }
        } else {
            fp = _wfopen(p, wm);
        }
#else
        char* p = file_cstr(path);
        fp = fopen(p, cmode);
#endif
        int err = errno;
#if defined(_WIN32)
        if (!fp) err = win_open_error(p, err);
#endif
        free(p);
        if (!fp) file_open_raise(path, err);
        fdnum = fileno(fp);
    }

    PyAdamasFile* f =
        (PyAdamasFile*)rc_alloc((int64_t)sizeof(PyAdamasFile), pilot_file_destroy, NULL, PYADAMAS_RC_OBJ_FILE);
    memset(f, 0, sizeof *f);
    /* Pin f across mode/encoding/errors str_new allocations. */
    pa_gc_pin(f);
    f->fp = fp;
    f->fd = fdnum;
    f->closefd = closefd;
    f->binary = bin;
    /* Single fstat sets streaming flag and guides default regular-file buffering. */
#if !defined(_WIN32)
    int have_stat = 0;
    struct stat stbuf;
    have_stat = (fdnum >= 0 && fstat((int)fdnum, &stbuf) == 0);
    f->streaming = have_stat ? !S_ISREG(stbuf.st_mode) : 0;
#else
    f->streaming = file_fd_streaming(fdnum);
#endif
    int64_t acc = kernel_rt_file_access_flags((int64_t)base_code, (int64_t)plus);
    f->readable = (int64_t)(acc & 1);
    f->writable = (int64_t)((acc >> 1) & 1);
    f->newline = kernel_rt_file_newline_mode((int64_t)bin, newline);
    f->name = path;
    if (f->name) pa_rc_inc(f->name);
    {
        char nb[4];
        int nn = 0;
        nb[nn++] = base;
        if (plus) nb[nn++] = '+';
        if (bin) nb[nn++] = 'b';
        f->mode = str_new(nb, nn);
    }
    f->encoding = str_new("utf-8", 5);
    f->errors = str_new("strict", 6);
    pa_gc_unpin(f);
    if (buffering == 0) {
        setvbuf(fp, NULL, _IONBF, 0);
    } else if (buffering == 1) {
        setvbuf(fp, NULL, _IOLBF, 0);
    } else if (buffering > 1) {
        f->vbuf = (char*)malloc((size_t)buffering);
        if (!f->vbuf) panic_c("out of memory");
        setvbuf(fp, f->vbuf, _IOFBF, (size_t)buffering);
#if !defined(_WIN32)
    } else if (have_stat && S_ISREG(stbuf.st_mode)) {
        /* Provide a 4 KiB buffer for regular files to avoid glibc lazy st_blksize fstat. */
        f->vbuf = (char*)malloc(4096);
        if (!f->vbuf) panic_c("out of memory");
        setvbuf(fp, f->vbuf, _IOFBF, 4096);
#endif
    }
    return f;
}

/* Configure encoding/errors before any I/O; unknown names raise LookupError. */
void pa_file_config(PyAdamasFile* f, PyAdamasStr* enc, PyAdamasStr* errors) {
    if (!f) return;
    if (enc && pa_any_is_none((int64_t)(uintptr_t)enc)) enc = NULL;
    if (errors && pa_any_is_none((int64_t)(uintptr_t)errors)) errors = NULL;
    if (f->binary) {
        if (enc || errors)
            pa_raise_c("ValueError",
                         "binary mode doesn't take an encoding/errors argument");
        return;
    }
    PyAdamasStr* e = enc ? file_norm_lower(enc) : str_new("utf-8", 5);
    /* Pin e across er allocation. */
    pa_gc_pin(e);
    PyAdamasStr* er = errors ? file_norm_lower(errors) : str_new("strict", 6);
    pa_gc_unpin(e);
    if (!file_str_is(er, "strict") && !file_str_is(er, "ignore") &&
        !file_str_is(er, "replace")) {
        pa_rc_dec(e);
        pa_rc_dec(er);
        pa_raise_c("LookupError", "unknown error handler name");
    }
    iconv_t d = (iconv_t)0;
    iconv_t en = (iconv_t)0;
    {
        /* Try raw name, normalized uppercase name, and common aliases; route UTF-8 through iconv
           so invalid bytes honor the errors policy. */
        char norm[64];
        int nn = 0;
        for (int64_t i = 0; i < e->len && nn < 63; ++i) {
            char c = e->data[i];
            if (c == '-' || c == '_' || c == ' ') continue;
            norm[nn++] = (c >= 'a' && c <= 'z') ? (char)(c - 'a' + 'A') : c;
        }
        norm[nn] = 0;
        const char* mapped = NULL;
        if (!strcmp(norm, "LATIN1") || !strcmp(norm, "L1") || !strcmp(norm, "ISO88591") ||
            !strcmp(norm, "88591"))
            mapped = "ISO-8859-1";
        else if (!strcmp(norm, "UTF16"))
            mapped = "UTF-16";
        else if (!strcmp(norm, "UTF16LE"))
            mapped = "UTF-16LE";
        else if (!strcmp(norm, "UTF16BE"))
            mapped = "UTF-16BE";
        else if (!strcmp(norm, "UTF32"))
            mapped = "UTF-32";
        else if (!strcmp(norm, "UTF32LE"))
            mapped = "UTF-32LE";
        else if (!strcmp(norm, "UTF32BE"))
            mapped = "UTF-32BE";
        else if (!strcmp(norm, "ASCII") || !strcmp(norm, "USASCII") || !strcmp(norm, "646"))
            mapped = "ASCII";
        const char* cands[3];
        int nc = 0;
        char* orig = file_cstr(e);
        cands[nc++] = orig;
        cands[nc++] = norm;
        if (mapped) cands[nc++] = mapped;
        for (int ci = 0; ci < nc && d == (iconv_t)0; ++ci) {
            iconv_t cd = iconv_open("UTF-8", cands[ci]);
            if (cd == (iconv_t)-1) continue;
            iconv_t ce = iconv_open(cands[ci], "UTF-8");
            if (ce == (iconv_t)-1) {
                iconv_close(cd);
                continue;
            }
            d = cd;
            en = ce;
        }
        free(orig);
        if (d == (iconv_t)0) {
            pa_rc_dec(e);
            pa_rc_dec(er);
            pa_raise_c("LookupError", "unknown encoding");
        }
    }
    if (f->dec_cd) iconv_close(f->dec_cd);
    if (f->enc_cd) iconv_close(f->enc_cd);
    f->dec_cd = d;
    f->enc_cd = en;
    if (f->encoding) pa_rc_dec(f->encoding);
    if (f->errors) pa_rc_dec(f->errors);
    f->encoding = e;
    f->errors = er;
}

static FILE* file_check(PyAdamasFile* f) {
    if (!f || !f->fp || f->closed)
        pa_raise_c("ValueError", "I/O operation on closed file");
    return f->fp;
}


static void file_dbuf_append(PyAdamasFile* f, const char* p, int64_t n, int translate) {
    if (n <= 0) return;
    int64_t need = f->dlen + n + (translate && f->pending_cr);
    if (need > f->dcap) {
        int64_t ncap = f->dcap ? f->dcap : 8192;
        while (ncap < need) ncap *= 2;
        char* nb = (char*)realloc(f->dbuf, (size_t)ncap);
        if (!nb) panic_c("out of memory");
        f->dbuf = nb;
        f->dcap = ncap;
    }
    char* out = f->dbuf + f->dlen;
    if (!translate) {
        memcpy(out, p, (size_t)n);
        f->dlen += n;
        return;
    }
    /* Universal newlines: fold CRLF and lone CR to LF (pending_cr spans chunks). */
    /* Index f->dbuf directly (not a cached snapshot pointer) across appends within the same fill. */
    for (int64_t i = 0; i < n; ++i) {
        char c = p[i];
        if (f->pending_cr) {
            f->pending_cr = 0;
            f->dbuf[f->dlen++] = '\n';
            if (c == '\n') continue;
        }
        if (c == '\r') {
            f->pending_cr = 1;
            continue;
        }
        f->dbuf[f->dlen++] = c;
    }
}

/* Decode one raw chunk to UTF-8 and append to dbuf; returns 1 if data was read. */
static int file_fill(PyAdamasFile* f) {
    if (f->eof) return 0;
    f->dpos = f->dlen = 0;
    char raw[8192];
    int64_t rn = 0;
    if (f->rawleft_len) {
        memcpy(raw, f->rawleft, (size_t)f->rawleft_len);
        rn = f->rawleft_len;
        f->rawleft_len = 0;
    }
    size_t want = sizeof raw - (size_t)rn;
    size_t got;
    if (f->streaming) {
        /* Single read(2) for streaming fds so open writers never stall waiting to fill want. */
        ssize_t r = read((int)f->fd, raw + rn, want);
        got = r > 0 ? (size_t)r : 0;
    } else {
        got = fread(raw + rn, 1, want, f->fp);
    }
    int64_t total = rn + (int64_t)got;
    f->raw_base = (int64_t)file_tell64(f->fp) - total;
    if (total == 0) {
        if (f->pending_cr) {
            f->pending_cr = 0;
            file_dbuf_append(f, "\n", 1, 0);
        }
        f->eof = 1;
        return f->dlen > 0;
    }
    int translate = !f->binary && f->newline == PYADAMAS_NL_UNIVERSAL;
    if (!f->dec_cd) {
        file_dbuf_append(f, raw, total, translate);
    } else {
        char outbuf[16384];
        char* in = raw;
        size_t inleft = (size_t)total;
        for (;;) {
            char* outp = outbuf;
            size_t outleft = sizeof outbuf;
            size_t r = iconv(f->dec_cd, &in, &inleft, &outp, &outleft);
            file_dbuf_append(f, outbuf, (int64_t)(sizeof outbuf - outleft), translate);
            if (r != (size_t)-1) break;
            if (errno == E2BIG) continue;
            if (errno == EINVAL) {
                /* Carry incomplete multibyte sequence to next chunk. */
                if (inleft > 0 && inleft <= sizeof f->rawleft) {
                    memcpy(f->rawleft, in, inleft);
                    f->rawleft_len = (int64_t)inleft;
                }
                break;
            }
            if (errno == EILSEQ) {
                if (file_str_is(f->errors, "strict"))
                    pa_raise_c("UnicodeDecodeError", "invalid byte sequence");
                if (file_str_is(f->errors, "replace"))
                    file_dbuf_append(f, "\xEF\xBF\xBD", 3, translate);
                /* Emit one replacement char per maximal invalid subpart (skip lead + continuation bytes). */
                {
                    unsigned char c0 = (unsigned char)*in;
                    int64_t skip = 1;
                    if (c0 >= 0xF0) skip = 4;
                    else if (c0 >= 0xE0) skip = 3;
                    else if (c0 >= 0xC0) skip = 2;
                    ++in;
                    --inleft;
                    while (skip > 1 && inleft > 0 &&
                           ((unsigned char)*in & 0xC0) == 0x80) {
                        ++in;
                        --inleft;
                        --skip;
                    }
                }
                continue;
            }
            break;
        }
    }
    /* Short read means EOF only on regular files; streaming fds hit EOF only at read == 0. */
    if (f->streaming ? got == 0 : got < want) {
        f->eof = 1;
        /* Flush pending lone trailing CR as LF at EOF. */
        if (f->pending_cr) {
            f->pending_cr = 0;
            file_dbuf_append(f, "\n", 1, 0);
        }
        /* Handle trailing incomplete multibyte sequence at EOF according to errors policy. */
        if (f->rawleft_len > 0) {
            if (file_str_is(f->errors, "strict"))
                pa_raise_c("UnicodeDecodeError", "unexpected end of data");
            if (file_str_is(f->errors, "replace"))
                file_dbuf_append(f, "\xEF\xBF\xBD", 3, 0);
            f->rawleft_len = 0;
        }
    }
    return f->dlen > 0;
}

static int file_takec(PyAdamasFile* f) {
    if (f->dpos >= f->dlen && !file_fill(f)) return -1;
    ++f->text_off;
    return (unsigned char)f->dbuf[f->dpos++];
}

PyAdamasStr* pa_file_read(PyAdamasFile* f, int64_t n) {
    /* Delegate non-file FileLike instances to rt_lang.c dynamic dispatch. */
    if (f && !pa_is_file(f)) return pa_fileinst_read(f, n);
    FILE* fp = file_check(f);
    if (f->binary) {
        char* buf = NULL;
        int64_t len = 0, cap = 0;
        int64_t remain = n < 0 ? INT64_MAX : n;
        char chunk[4096];
        while (remain > 0) {
            size_t want = remain < (int64_t)sizeof chunk ? (size_t)remain : sizeof chunk;
            size_t got = fread(chunk, 1, want, fp);
            if (got == 0) break;
            if (len + (int64_t)got > cap) {
                int64_t ncap = cap ? cap : 8192;
                while (ncap < len + (int64_t)got) ncap *= 2;
                char* nb = (char*)realloc(buf, (size_t)ncap);
                if (!nb) panic_c("out of memory");
                buf = nb;
                cap = ncap;
            }
            memcpy(buf + len, chunk, got);
            len += (int64_t)got;
            if (n >= 0) remain -= (int64_t)got;
            if (got < want) break;
        }
        PyAdamasStr* s = str_new_bytes(buf ? buf : "", len);
        free(buf);
        return s;
    }
    char* out = NULL;
    int64_t len = 0, cap = 0;
    if (n < 0) {
        for (;;) {
            if (f->dpos >= f->dlen && !file_fill(f)) break;
            int64_t take = f->dlen - f->dpos;
            if (len + take > cap) {
                int64_t ncap = cap ? cap : 8192;
                while (ncap < len + take) ncap *= 2;
                char* nb = (char*)realloc(out, (size_t)ncap);
                if (!nb) panic_c("out of memory");
                out = nb;
                cap = ncap;
            }
            memcpy(out + len, f->dbuf + f->dpos, (size_t)take);
            f->dpos += take;
            f->text_off += take;
            len += take;
        }
    } else {
        /* Text read(n) counts code points (preserving byte text_off for tell/seek); carry split
           multibyte sequences across chunk boundaries via pend. */
        int64_t chars = 0, pend = 0;
        for (;;) {
            if (chars >= n && pend == 0) break;
            if (f->dpos >= f->dlen && !file_fill(f)) break;
            int64_t avail = f->dlen - f->dpos;
            if (len + avail > cap) {
                int64_t ncap = cap ? cap : 8192;
                while (ncap < len + avail) ncap *= 2;
                char* nb = (char*)realloc(out, (size_t)ncap);
                if (!nb) panic_c("out of memory");
                out = nb;
                cap = ncap;
            }
            while (f->dpos < f->dlen) {
                unsigned char c = (unsigned char)f->dbuf[f->dpos];
                if ((c & 0xC0) == 0x80) {
                    if (pend > 0) --pend;
                } else {
                    if (pend > 0) pend = 0; /* truncated previous char */
                    if (chars >= n) break;
                    ++chars;
                    pend = (int64_t)str_seq_len(c) - 1;  /* continuation byte belongs to leading code point */
                }
                out[len++] = (char)c;
                ++f->dpos;
                ++f->text_off;
            }
        }
    }
    PyAdamasStr* s = str_new(out ? out : "", len);
    free(out);
    return s;
}

PyAdamasStr* pa_file_readline(PyAdamasFile* f, int64_t size) {
    /* Delegate non-file FileLike instances to rt_lang.c dynamic dispatch. */
    if (f && !pa_is_file(f)) return pa_fileinst_readline(f, size);
    FILE* fp = file_check(f);
    if (f->binary) {
        char* buf = NULL;
        int64_t len = 0, cap = 0;
        int c;
        while ((size < 0 || len < size) && (c = fgetc(fp)) != EOF) {
            if (len + 1 > cap) {
                int64_t ncap = cap ? cap * 2 : 128;
                char* nb = (char*)realloc(buf, (size_t)ncap);
                if (!nb) panic_c("out of memory");
                buf = nb;
                cap = ncap;
            }
            buf[len++] = (char)c;
            if (c == '\n') break;
        }
        PyAdamasStr* s = str_new_bytes(buf ? buf : "", len);
        free(buf);
        return s;
    }
    char* buf = NULL;
    int64_t len = 0, cap = 0;
    int64_t chars = 0, pend = 0;
    for (;;) {
        if (size >= 0 && chars >= size && pend == 0) break;
        int c = file_takec(f);
        if (c < 0) break;
        if (len + 1 > cap) {
            int64_t ncap = cap ? cap * 2 : 128;
            char* nb = (char*)realloc(buf, (size_t)ncap);
            if (!nb) panic_c("out of memory");
            buf = nb;
            cap = ncap;
        }
        buf[len++] = (char)c;
        if ((c & 0xC0) == 0x80) {
            if (pend > 0) --pend;
        } else {
            if (pend > 0) pend = 0;
            ++chars;
            pend = (int64_t)str_seq_len((unsigned char)c) - 1;
        }
        if (c == '\n') break;
    }
    PyAdamasStr* s = str_new(buf ? buf : "", len);
    free(buf);
    return s;
}

PyAdamasList* pa_file_readlines(PyAdamasFile* f, int64_t hint) {
    /* Delegate non-file FileLike instances to rt_lang.c dynamic dispatch. */
    if (f && !pa_is_file(f)) return pa_fileinst_readlines(f, hint);
    PyAdamasList* out = pa_list_new(4, 1);
    /* Pin out across per-line pa_file_readline allocations. */
    pa_gc_pin(out);
    int64_t total = 0;
    for (;;) {
        PyAdamasStr* line = pa_file_readline(f, -1);
        if (line->len == 0) {
            // Release unused trailing empty string at EOF.
            pa_rc_dec(line);
            break;
        }
        // Transfer producer ref from pa_file_readline directly to list (do not extra-inc).
        pa_list_append(out, (int64_t)line, 2);
        total += line->pub;  /* CPython hint counts characters, not bytes */
        if (hint > 0 && total >= hint) break;
    }
    pa_gc_unpin(out);
    return out;
}


/* Translate outgoing LF to CR or CRLF when configured. */
static PyAdamasStr* file_translate_write(PyAdamasFile* f, PyAdamasStr* s) {
    int64_t nl = f->newline;
#if defined(_WIN32)
    if (nl == PYADAMAS_NL_UNIVERSAL && f->fp != stdout && f->fp != stderr)
        nl = PYADAMAS_NL_CRLF;
#endif
    if (nl != PYADAMAS_NL_CR && nl != PYADAMAS_NL_CRLF) return s;
    if (f->newline == PYADAMAS_NL_CR) {
        PyAdamasStr* out = str_new(s->data, s->len);
        for (int64_t i = 0; i < out->len; ++i)
            if (((char*)out->data)[i] == '\n') ((char*)out->data)[i] = '\r';
        return out;
    }
    int64_t extra = 0;
    for (int64_t i = 0; i < s->len; ++i)
        if (s->data[i] == '\n') ++extra;
    PyAdamasStr* out = str_alloc_raw(s->len + extra);
    char* p = (char*)out->data;
    int64_t j = 0;
    for (int64_t i = 0; i < s->len; ++i) {
        if (s->data[i] == '\n') {
            p[j++] = '\r';
            p[j++] = '\n';
        } else {
            p[j++] = s->data[i];
        }
    }
    return str_seal_n(out, s->pub + extra);  /* each LF -> CRLF adds at most 1 byte */
}

// Returns bytes written; applies errors policy on encoding failure.
static void file_write_bytes(PyAdamasFile* f, const char* p, int64_t n) {
    if (n <= 0) return;
    if (!f->enc_cd) {
        fwrite(p, 1, (size_t)n, f->fp);
        return;
    }
    char outbuf[16384];
    char* in = (char*)p;
    size_t inleft = (size_t)n;
    for (;;) {
        char* outp = outbuf;
        size_t outleft = sizeof outbuf;
        size_t r = iconv(f->enc_cd, &in, &inleft, &outp, &outleft);
        size_t produced = sizeof outbuf - outleft;
        if (produced) fwrite(outbuf, 1, produced, f->fp);
        if (r != (size_t)-1) break;
        if (errno == E2BIG) continue;
        if (errno == EINVAL) { /* incomplete UTF-8 sequence */
            if (file_str_is(f->errors, "strict"))
                pa_raise_c("UnicodeEncodeError", "invalid UTF-8 input");
            break;
        }
        if (errno == EILSEQ) {
            if (file_str_is(f->errors, "strict"))
                pa_raise_c("UnicodeEncodeError",
                             "character cannot be encoded in the target encoding");
            if (file_str_is(f->errors, "replace")) fwrite("?", 1, 1, f->fp);
            /* Emit one "?" per invalid UTF-8 sequence (skip lead + continuation bytes). */
            {
                unsigned char c0 = (unsigned char)*in;
                int64_t skip = 1;
                if (c0 >= 0xF0) skip = 4;
                else if (c0 >= 0xE0) skip = 3;
                else if (c0 >= 0xC0) skip = 2;
                ++in;
                --inleft;
                while (skip > 1 && inleft > 0 && ((unsigned char)*in & 0xC0) == 0x80) {
                    ++in;
                    --inleft;
                    --skip;
                }
            }
            continue;
        }
        break;
    }
}

/* Seek underlying FILE* back to logical position and discard decode buffer before write/truncate. */
static void file_sync_raw(PyAdamasFile* f) {
    if (f->binary) return;
    if (!(f->dpos < f->dlen || f->rawleft_len || f->pending_cr)) return;
    int64_t raw_target = f->raw_base + f->dpos + f->rawleft_len;
    if (file_seek64(f->fp, raw_target, SEEK_SET) != 0)
        pa_raise_c("OSError", "seek failed");
    f->dlen = f->dpos = 0;
    f->rawleft_len = 0;
    f->pending_cr = 0;
    f->eof = 0;
    f->raw_base = raw_target;
    if (f->dec_cd) iconv(f->dec_cd, NULL, NULL, NULL, NULL);
    if (f->enc_cd) iconv(f->enc_cd, NULL, NULL, NULL, NULL);
}

int64_t pa_file_write(PyAdamasFile* f, PyAdamasStr* s) {
    /* Delegate non-file FileLike instances to rt_lang.c dynamic dispatch. */
    if (f && !pa_is_file(f)) return pa_fileinst_write(f, s);
    FILE* fp = file_check(f);
    if (f->binary) {
        return (int64_t)fwrite(s->data, 1, (size_t)s->len, fp);
    }
    file_sync_raw(f);
    PyAdamasStr* t = file_translate_write(f, s);
    file_write_bytes(f, t->data, t->len);
    if (t != s) pa_rc_dec(t);
    f->text_off += s->len;
    return s->pub;
}

void pa_file_writelines(PyAdamasFile* f, PyAdamasList* lines) {
    /* Delegate non-file FileLike instances to rt_lang.c dynamic dispatch. */
    if (f && !pa_is_file(f)) { pa_fileinst_writelines(f, lines); return; }
    for (int64_t i = 0; i < lines->len; ++i)
        pa_file_write(f, (PyAdamasStr*)lines->data[i]);
}

/* Text seek re-decodes from offset 0 and discards target decoded UTF-8 bytes to match tell(). */
static void file_text_reset(PyAdamasFile* f) {
    fflush(f->fp);
    if (file_seek64(f->fp, 0, SEEK_SET) != 0)
        pa_raise_c("OSError", "seek failed");
    f->dlen = f->dpos = 0;
    f->rawleft_len = 0;
    f->pending_cr = 0;
    f->eof = 0;
    f->text_off = 0;
    f->raw_base = 0;
    if (f->dec_cd) iconv(f->dec_cd, NULL, NULL, NULL, NULL);
    if (f->enc_cd) iconv(f->enc_cd, NULL, NULL, NULL, NULL);
}

static int64_t file_text_skip(PyAdamasFile* f, int64_t target) {
    while (f->text_off < target) {
        if (f->dpos >= f->dlen && !file_fill(f)) break;
        int64_t take = target - f->text_off;
        int64_t avail = f->dlen - f->dpos;
        if (take > avail) take = avail;
        f->dpos += take;
        f->text_off += take;
    }
    return f->text_off;
}

static int64_t file_raw_position(FILE* fp) {
    int64_t pos = file_tell64(fp);
    if (pos < 0) pa_raise_c("OSError", "tell failed");
    return pos;
}

int64_t pa_file_seek(PyAdamasFile* f, int64_t off, int64_t whence) {
    /* Delegate non-file FileLike instances to rt_lang.c dynamic dispatch. */
    if (f && !pa_is_file(f)) return pa_fileinst_seek(f, off, whence);
    FILE* fp = file_check(f);
    /* Write-only text streams pair tell/seek directly on raw encoded position. */
    if (!f->binary && f->readable) {
        int64_t target;
        if (whence == 2) {
            file_text_reset(f);
            int64_t total = file_text_skip(f, INT64_MAX);
            target = total + off;
            if (target < 0) pa_raise_c("OSError", "negative seek position");
            if (off != 0) {
                file_text_reset(f);
                file_text_skip(f, target);
            }
        } else {
            int64_t cur = whence == 1 ? f->text_off : 0;
            target = cur + off;
            if (target < 0) pa_raise_c("OSError", "negative seek position");
            file_text_reset(f);
            file_text_skip(f, target);
        }
        return f->text_off;
    }
    int w = whence == 1 ? SEEK_CUR : whence == 2 ? SEEK_END : SEEK_SET;
    if (file_seek64(fp, off, w) != 0) pa_raise_c("OSError", "seek failed");
    f->dlen = f->dpos = 0;
    f->rawleft_len = 0;
    f->pending_cr = 0;
    f->eof = 0;
    f->text_off = 0;
    if (f->dec_cd) iconv(f->dec_cd, NULL, NULL, NULL, NULL);
    if (f->enc_cd) iconv(f->enc_cd, NULL, NULL, NULL, NULL);
    return file_raw_position(fp);
}

int64_t pa_file_tell(PyAdamasFile* f) {
    /* Delegate non-file FileLike instances to rt_lang.c dynamic dispatch. */
    if (f && !pa_is_file(f)) return pa_fileinst_tell(f);
    FILE* fp = file_check(f);
    if (f->binary || !f->readable) return file_raw_position(fp);
    return f->text_off;
}

int64_t pa_file_truncate(PyAdamasFile* f, int64_t size) {
    /* Delegate non-file FileLike instances to rt_lang.c dynamic dispatch. */
    if (f && !pa_is_file(f)) return pa_fileinst_truncate(f, size);
    FILE* fp = file_check(f);
    /* No-arg truncate uses raw buffer position; explicit size aligns logical position first. */
    if (size < 0) {
        size = file_raw_position(fp);
    } else {
        file_sync_raw(f);
    }
    fflush(fp);
#if defined(_WIN32)
    if (_chsize_s(fileno(fp), size) != 0)
#else
    if (ftruncate(fileno(fp), (off_t)size) != 0)
#endif
        pa_raise_c("OSError", "truncate failed");
    return size;
}

int64_t pa_file_fileno(PyAdamasFile* f) {
    /* Delegate non-file FileLike instances to rt_lang.c dynamic dispatch. */
    if (f && !pa_is_file(f)) return pa_fileinst_fileno(f);
    return (int64_t)fileno(file_check(f));
}
int64_t pa_file_isatty(PyAdamasFile* f) {
    /* Delegate non-file FileLike instances to rt_lang.c dynamic dispatch. */
    if (f && !pa_is_file(f)) return pa_fileinst_isatty(f);
    return isatty(fileno(file_check(f))) ? 1 : 0;
}
int64_t pa_file_readable(PyAdamasFile* f) {
    /* Delegate non-file FileLike instances to rt_lang.c dynamic dispatch. */
    if (f && !pa_is_file(f)) return pa_fileinst_readable(f);
    return f ? f->readable : 0;
}
int64_t pa_file_writable(PyAdamasFile* f) {
    /* Delegate non-file FileLike instances to rt_lang.c dynamic dispatch. */
    if (f && !pa_is_file(f)) return pa_fileinst_writable(f);
    return f ? f->writable : 0;
}
int64_t pa_file_seekable(PyAdamasFile* f) {
    /* Delegate non-file FileLike instances to rt_lang.c dynamic dispatch. */
    if (f && !pa_is_file(f)) return pa_fileinst_seekable(f);
    if (!f || !f->fp || f->closed) return 0;
    return file_seek64(f->fp, 0, SEEK_CUR) == 0 ? 1 : 0;
}
int64_t pa_file_closed(PyAdamasFile* f) {
    /* Delegate non-file FileLike instances to rt_lang.c dynamic dispatch. */
    if (f && !pa_is_file(f)) return pa_fileinst_closed(f);
    return f ? f->closed : 1;
}

/* Identify file objects via pa_unknown_is_heap (works with index disabled), kind OBJ,
   and h->size >= sizeof(PyAdamasFile) (pool-aligned alloc size; File is the largest OBJ). */
int64_t pa_is_file(void* v) {
    if (!pa_unknown_is_heap((int64_t)(uintptr_t)v)) return 0;
    PyAdamasRc* h = (PyAdamasRc*)v - 1;
    return h->kind == PYADAMAS_RC_OBJ_FILE && h->size >= (int64_t)sizeof(PyAdamasFile) ? 1 : 0;
}

PyAdamasStr* pa_file_name(PyAdamasFile* f) {
    /* Delegate non-file FileLike instances to rt_lang.c dynamic dispatch. */
    if (f && !pa_is_file(f)) return pa_fileinst_name(f);
    if (!f) return str_new("", 0);
    if (f->name) return str_new(f->name->data, f->name->len);
    return pa_str_from_i64(f->fd);
}

PyAdamasStr* pa_file_mode(PyAdamasFile* f) {
    /* Delegate non-file FileLike instances to rt_lang.c dynamic dispatch. */
    if (f && !pa_is_file(f)) return pa_fileinst_mode(f);
    if (!f || !f->mode) return str_new("", 0);
    return str_new(f->mode->data, f->mode->len);
}

PyAdamasStr* pa_file_encoding(PyAdamasFile* f) {
    /* Delegate non-file FileLike instances to rt_lang.c dynamic dispatch. */
    if (f && !pa_is_file(f)) return pa_fileinst_encoding(f);
    if (!f || !f->encoding) return str_new("", 0);
    return str_new(f->encoding->data, f->encoding->len);
}

PyAdamasStr* pa_file_errors(PyAdamasFile* f) {
    /* Delegate non-file FileLike instances to rt_lang.c dynamic dispatch. */
    if (f && !pa_is_file(f)) return pa_fileinst_errors(f);
    if (!f || !f->errors) return str_new("", 0);
    return str_new(f->errors->data, f->errors->len);
}

void pa_file_close(PyAdamasFile* f) {
    /* Delegate non-file FileLike instances to rt_lang.c dynamic dispatch. */
    if (f && !pa_is_file(f)) { pa_fileinst_close(f); return; }
    if (!f || !f->fp) return;
    fclose(f->fp);
    f->fp = NULL;
    f->closed = 1;
}

void pa_file_flush(PyAdamasFile* f) {
    /* Delegate non-file FileLike instances to rt_lang.c dynamic dispatch. */
    if (f && !pa_is_file(f)) { pa_fileinst_flush(f); return; }
    fflush(file_check(f));
}

PyAdamasStr* pa_input(PyAdamasStr* prompt) {
    if (prompt && prompt->len > 0) {
        fwrite(prompt->data, 1, (size_t)prompt->len, stdout);
        fflush(stdout);
    }
    /* Read through sys.stdin rather than fgetc so stdio buffering cannot steal bytes from read(2). */
    PyAdamasFile* f = pa_sys_stream(0);
    PyAdamasStr* line = pa_file_readline(f, -1);
    if (line->len == 0 && f->eof) {
        pa_rc_dec(line);
        pa_raise_c("EOFError", "EOF when reading a line");
    }
    /* Strip trailing newline (universal newlines normalize line endings to \n). */
    if (line->len > 0 && line->data[line->len - 1] == '\n') {
        PyAdamasStr* out = str_new(line->data, line->len - 1);
        pa_rc_dec(line);
        return out;
    }
    return line;
}

/* Wrap C stdio streams directly (no dup) as immortal objects sharing print buffering order. */
static PyAdamasFile* sys_stream_files[3];

PyAdamasFile* pa_sys_stream(int64_t which) {
    if (which < 0 || which > 2) return NULL;
    PyAdamasFile* cached = sys_stream_files[which];
    if (cached) return cached;
    FILE* fp = which == 0 ? stdin : which == 1 ? stdout : stderr;
    PyAdamasFile* f =
        (PyAdamasFile*)rc_alloc((int64_t)sizeof(PyAdamasFile), pilot_file_destroy, NULL, PYADAMAS_RC_OBJ_FILE);
    /* Pin f across name/mode str_new allocations before rc becomes IMMORTAL. */
    pa_gc_pin(f);
    f->fp = fp;
    f->fd = (int64_t)which;
    f->closed = 0;
    f->closefd = 1;
    f->binary = 0;
    f->streaming = file_fd_streaming((int64_t)which);
    f->readable = which == 0;
    f->writable = which != 0;
    f->newline = PYADAMAS_NL_UNIVERSAL;
    f->vbuf = NULL;
    f->name = str_new(which == 0 ? "<stdin>" : which == 1 ? "<stdout>" : "<stderr>",
                      which == 0 ? 7 : which == 1 ? 8 : 8);
    f->mode = str_new(which == 0 ? "r" : "w", 1);
    pa_gc_unpin(f);  // unpin before marking IMMORTAL (dec is a no-op here)
    ((PyAdamasRc*)f - 1)->rc = PYADAMAS_RC_IMMORTAL;
    sys_stream_files[which] = f;
    return f;
}

MARK(pa_file_close);
MARK(pa_file_closed);
MARK(pa_file_config);
MARK(pa_file_encoding);
MARK(pa_file_errors);
MARK(pa_file_fileno);
MARK(pa_file_flush);
MARK(pa_file_isatty);
MARK(pa_file_mode);
MARK(pa_file_name);
MARK(pa_file_open);
MARK(pa_file_read);
MARK(pa_file_readable);
MARK(pa_file_readline);
MARK(pa_file_readlines);
MARK(pa_file_seek);
MARK(pa_file_seekable);
MARK(pa_file_tell);
MARK(pa_file_truncate);
MARK(pa_file_writable);
MARK(pa_file_write);
MARK(pa_file_writelines);
MARK(pa_input);
MARK(pa_is_file);
MARK(pa_sys_stream);
