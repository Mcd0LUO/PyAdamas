// rt_file.c —— 文件对象与文本编码
#include "rt_internal.h"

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

/* ── 文件对象 ─────────────────────────────────────────────────── */

/* newline 参数（与 Python 对应）。 */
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
    char* vbuf;       /* 自己分配的全缓冲（buffering > 1 自定义，或普通文件默认 4KB） */
    PyAdamasStr* name;    /* 拥有 */
    PyAdamasStr* mode;    /* 拥有，规范化后的 Python 风格 mode */
    PyAdamasStr* encoding; /* 拥有，规范化后的编码名 */
    PyAdamasStr* errors;  /* 拥有，strict / ignore / replace */
    iconv_t dec_cd;   /* 源编码 → UTF-8；NULL 表示恒等 */
    iconv_t enc_cd;   /* UTF-8 → 目标编码 */
    /* 解码缓冲：已转成 UTF-8 且做完换行翻译的字节 */
    char* dbuf;
    int64_t dlen;
    int64_t dpos;
    int64_t dcap;
    /* 上一块末尾不完整的多字节序列，留到下一块 */
    char rawleft[16];
    int64_t rawleft_len;
    int64_t pending_cr;
    int64_t eof;
    int64_t text_off;  /* 文本模式的逻辑位置（解码后的 UTF-8 字节数） */
    int64_t raw_base;  /* 当前解码块对应的原始文件偏移 */
    /* 流式 fd（管道/tty/socket，非普通文件）。文本模式的预读缓冲用
       stdio 的 fread 填充，而 glibc 的 fread 会**循环 read(2) 直到凑满
       请求量或 EOF** —— 写端不关就永远等。交互式协议（LSP/REPL/管道工具）
       的 readline()/read(n) 只需要「当前可读的那点字节」，所以流式 fd
       改走一次 read(2)：有多少拿多少，readline 外层循环继续要、read(n)
       也继续要，语义不变而不会等到 EOF。
       普通文件保持 fread（一次拿一大块，快且没有阻塞问题）。 */
    int64_t streaming;
};

/* 管道与控制台不能让 fread 等到整块填满才返回；逐行读取应在写端仍开启
   或用户按回车后立即返回。Windows 控制台是 FILE_TYPE_CHAR，CRT 的 fread
   会循环 _read 直到凑满 8192 字节，交互式 input() 因此会一直等下一行。 */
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

void file_destroy(void* p) {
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
    return str_seal_n(out, s->pub);  /* ASCII 大小写不改变码点数 */
}

static int file_str_is(PyAdamasStr* s, const char* lit) {
    size_t n = strlen(lit);
    return s && s->len == (int64_t)n && memcmp(s->data, lit, n) == 0;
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


/* fopen 失败按 errno 映射到 OSError 子类（与 rt_os.c os_raise 同口径，
 * stdlib2：zipfile/shutil/tempfile 需要 FileNotFoundError/FileExistsError
 * 等具体类型）。消息带 errno 与路径，口径合理即可，不逐字对齐 CPython。 */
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
    char base = 0;
    int plus = 0, bin = 0, text = 0;
    const char* mp = mode ? mode->data : "r";
    int64_t mlen = mode ? mode->len : 1;
    for (int64_t i = 0; i < mlen; ++i) {
        char c = mp[i];
        if (c == 'r' || c == 'w' || c == 'a' || c == 'x') {
            if (base)
                pa_raise_c("ValueError", "invalid mode: exactly one of r/w/a/x expected");
            base = c;
        } else if (c == '+') {
            plus = 1;
        } else if (c == 'b') {
            bin = 1;
        } else if (c == 't') {
            text = 1;
        } else {
            pa_raise_c("ValueError", "invalid open() mode");
        }
    }
    if (!base) pa_raise_c("ValueError", "invalid open() mode");
    if (bin && text) pa_raise_c("ValueError", "can't have text and binary mode at once");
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
    /* 换行由 file_translate_write/file_fill 统一处理，不能让 CRT 再翻译一次。 */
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
        /* MSVCRT 可能忽略 fopen 的 x 修饰符并截断已有文件。 */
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
        (PyAdamasFile*)rc_alloc((int64_t)sizeof(PyAdamasFile), file_destroy, NULL, PYADAMAS_RC_OBJ_FILE);
    memset(f, 0, sizeof *f);
    /* 下面三次 str_new（mode/encoding/errors）都会走 rc_alloc，f 此时只在
       本帧 C 局部变量里，先 pin 住，否则主收集落在这里会把它清扫掉。 */
    pa_gc_pin(f);
    f->fp = fp;
    f->fd = fdnum;
    f->closefd = closefd;
    f->binary = bin;
    /* 整个 open 只做一次 fstat：既判定 streaming（非普通文件），又给下面的
       默认缓冲提供 S_ISREG 依据。glibc 用自己的缓冲时会在首次 I/O 时再
       fstat(2) 一次探 st_blksize；预置用户缓冲后那次就省掉了。 */
#if !defined(_WIN32)
    int have_stat = 0;
    struct stat stbuf;
    have_stat = (fdnum >= 0 && fstat((int)fdnum, &stbuf) == 0);
    f->streaming = have_stat ? !S_ISREG(stbuf.st_mode) : 0;
#else
    f->streaming = file_fd_streaming(fdnum);
#endif
    f->readable = base == 'r' || plus;
    f->writable = base != 'r' || plus;
    f->newline = bin ? PYADAMAS_NL_NONE : (newline < 0 || newline > 4 ? 0 : newline);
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
        /* 普通文件默认缓冲：自己给 stdio 一块 4KB 全缓冲，避免 glibc
           首次 I/O 时为 st_blksize 再发一次 fstat(2)（47_open 每 open
           一次）。非普通文件（管道/tty）保持 stdio 默认语义（行缓冲）。 */
        f->vbuf = (char*)malloc(4096);
        if (!f->vbuf) panic_c("out of memory");
        setvbuf(fp, f->vbuf, _IOFBF, 4096);
#endif
    }
    return f;
}

/* encoding/errors 必须在任何 I/O 之前配置；未知编码抛 LookupError。 */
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
    /* er 的分配可能触发主收集，而 e 此时只在 C 局部变量里。 */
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
        /* Python 的编码名和 glibc iconv 不完全一致（如 "latin-1"）。
           依次尝试：原名、去分隔符大写名、常见别名映射。UTF-8 也走
           iconv：这样非法字节会按 errors 策略处理，和 CPython 一致。 */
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

/* ── 文本模式的解码缓冲 ───────────────────────────────────────── */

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
    /* 通用换行：\r\n 与单独 \r 折成 \n，跨块用 pending_cr 挂起 */
    /* 修：这里原来用快照指针 out 当基址、再用 f->dlen（每次写入都 ++）
       当下标，第二次 append（同一 fill 里的 iconv E2BIG / EILSEQ replace 路径）
       起写地址会翻倍到 dbuf + 2*dlen0 —— 缓冲区越界写。改成直接用 f->dbuf
       的下标写。 */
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

/* 把一块原始字节转成 UTF-8 并追加到解码缓冲；返回 1 表示读到了数据。 */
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
        /* 见 PyAdamasFile::streaming 的注释：流式 fd 只做一次 read(2)，
           有数据就返回（不凑满 want）。这样 readline()/read(n) 不会因为
           写端还开着而卡到 EOF。stdio 缓冲在这条路径上从不被填充
           （文本模式的读全部经 file_fill），所以直接 read(2) 不会与
           stdio 缓冲抢数据。 */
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
                /* 不完整的多字节序列：留到下一块 */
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
                /* 一个非法「最大子部件」只出一个替换符：跳过前导字节 + 后续
                   续字节（0b10xxxxxx），否则 2/3 字节的非法字符会出多个 U+FFFD
                   或（strict ignore 下）拆出后续字节。 */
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
    /* 普通文件：短读即 EOF。流式 fd：一次 read(2) 的短读只表示「当前
       没有更多可读」，EOF 只在 read 返回 0 时成立 —— 写端还开着时后面
       可能继续有数据。 */
    if (f->streaming ? got == 0 : got < want) {
        f->eof = 1;
        /* 修：文件以单个 \r 结尾时，通用换行的 pending_cr 还挂起；
           以前这里只置 eof，下一次 file_fill 直接 return 0，待折的 \n 丢掉
           （read_text("...\r") 比 CPython 少一个换行）。EOF 时补发。 */
        if (f->pending_cr) {
            f->pending_cr = 0;
            file_dbuf_append(f, "\n", 1, 0);
        }
        /* 文件尾留下不完整的多字节序列（如 UTF-8 的孤 0xE9）：iconv 报
           EINVAL 时暂存在 rawleft 等下一块，但 EOF 后不会再有下一块。
           以前直接丢弃 —— strict 下应抛 UnicodeDecodeError("unexpected end
           of data")，replace 下补一个替换符，ignore 下丢弃。 */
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
    /* P4（lang_gaps）file 协议泛化：非 file 值（FileLike 类实例，
     io.StringIO 等）委托实例侧分派（rt_lang.c 方法名→槽登记表）。
     门控关时 file 槽只可能是真 file，此分支永不命中。 */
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
        /* CPython 文本模式 read(n) 的 n 是**码点数**（二进制模式仍是字节数）。
           text_off 仍按解码后的 UTF-8 字节累计，tell/seek 的往返口径不变。
           字符可能跨 file_fill 的块边界：块尾只到前导字节时用 pend 记住还差
           几个续字节，继续从下一块补满，绝不把半截字符交给调用方。 */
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
                    if (pend > 0) pend = 0; /* 上一个字符被截断，按边界处理 */
                    if (chars >= n) break;
                    ++chars;
                    pend = (int64_t)str_seq_len(c) - 1;  /* 续字节归入前导的码点 */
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
    /* P4（lang_gaps）file 协议泛化：非 file 值（FileLike 类实例，
     io.StringIO 等）委托实例侧分派（rt_lang.c 方法名→槽登记表）。
     门控关时 file 槽只可能是真 file，此分支永不命中。 */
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
    /* P4（lang_gaps）file 协议泛化：非 file 值（FileLike 类实例，
     io.StringIO 等）委托实例侧分派（rt_lang.c 方法名→槽登记表）。
     门控关时 file 槽只可能是真 file，此分支永不命中。 */
    if (f && !pa_is_file(f)) return pa_fileinst_readlines(f, hint);
    PyAdamasList* out = pa_list_new(4, 1);
    /* 每行一次 pa_file_readline（内部 str_new）；out 只在本帧 C 局部变量里。 */
    pa_gc_pin(out);
    int64_t total = 0;
    for (;;) {
        PyAdamasStr* line = pa_file_readline(f, -1);
        if (line->len == 0) {
            // 文件末尾的空串没人持有：还掉。0.321 之前它靠 GC 堆链兜底
            // （字符串是 tracked 叶子，退出时随链一起 free），字符串变成
            // 索引叶子之后必须显式释放。
            pa_rc_dec(line);
            break;
        }
        // **append 只借用，列表拿走的是产生者的那一份引用，不再额外 inc。**
        // 原来的 pa_rc_inc 让每行多留一个引用（rc 永不归零）：tracked 叶子
        // 时代被 pa_gc_shutdown 的「沿链 free」掩盖，字符串不再进链之后
        // 就是真实泄漏（ASan detect_leaks 实测 174_gc_construct_roots 漏
        // 10MB / 10 万行）。
        pa_list_append(out, (int64_t)line, 2);
        total += line->pub;  /* CPython 的 hint 是字符数，不是字节数 */
        if (hint > 0 && total >= hint) break;
    }
    pa_gc_unpin(out);
    return out;
}

/* ── 写入 ─────────────────────────────────────────────────────── */

/* 写侧换行翻译：newline="\r" / "\r\n" 时把 \n 换掉。 */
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
    return str_seal_n(out, s->pub + extra);  /* 每个 \n 换成 \r\n 只多一个 ASCII */
}

// 返回实际写出的字节数；出错按 errors 策略处理。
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
        if (errno == EINVAL) { /* 输入不是完整的 UTF-8 序列 */
            if (file_str_is(f->errors, "strict"))
                pa_raise_c("UnicodeEncodeError", "invalid UTF-8 input");
            break;
        }
        if (errno == EILSEQ) {
            if (file_str_is(f->errors, "strict"))
                pa_raise_c("UnicodeEncodeError",
                             "character cannot be encoded in the target encoding");
            if (file_str_is(f->errors, "replace")) fwrite("?", 1, 1, f->fp);
            /* 一个非法 UTF-8「字符」出一个 '?'：跳过前导字节 + 续字节，
               否则 "café" 用 ascii 编码会得到 "caf??"（CPython 是 "caf?"）。 */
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

/* 把底层句柄退回到逻辑位置并清空解码缓冲。文本模式预读会让 ftell
   领先于逻辑位置，写/截断之前必须先对齐。 */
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
    /* P4（lang_gaps）file 协议泛化：非 file 值（FileLike 类实例，
     io.StringIO 等）委托实例侧分派（rt_lang.c 方法名→槽登记表）。
     门控关时 file 槽只可能是真 file，此分支永不命中。 */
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
    /* P4（lang_gaps）file 协议泛化：非 file 值（FileLike 类实例，
     io.StringIO 等）委托实例侧分派（rt_lang.c 方法名→槽登记表）。
     门控关时 file 槽只可能是真 file，此分支永不命中。 */
    if (f && !pa_is_file(f)) { pa_fileinst_writelines(f, lines); return; }
    for (int64_t i = 0; i < lines->len; ++i)
        pa_file_write(f, (PyAdamasStr*)lines->data[i]);
}

/* 文本定位：位置按解码后的 UTF-8 字节计。从文件头重解码并丢弃前 target
   个字节；这是 O(n) 但和 tell 的返回值自洽，也与 CPython 的 cookie 同形。 */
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
    /* P4（lang_gaps）file 协议泛化：非 file 值（FileLike 类实例，
     io.StringIO 等）委托实例侧分派（rt_lang.c 方法名→槽登记表）。
     门控关时 file 槽只可能是真 file，此分支永不命中。 */
    if (f && !pa_is_file(f)) return pa_fileinst_seek(f, off, whence);
    FILE* fp = file_check(f);
    /* 只写文本流不能回读定位，tell/seek 直接配对使用编码后的底层位置。 */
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
    /* P4（lang_gaps）file 协议泛化：非 file 值（FileLike 类实例，
     io.StringIO 等）委托实例侧分派（rt_lang.c 方法名→槽登记表）。
     门控关时 file 槽只可能是真 file，此分支永不命中。 */
    if (f && !pa_is_file(f)) return pa_fileinst_tell(f);
    FILE* fp = file_check(f);
    if (f->binary || !f->readable) return file_raw_position(fp);
    return f->text_off;
}

int64_t pa_file_truncate(PyAdamasFile* f, int64_t size) {
    /* P4（lang_gaps）file 协议泛化：非 file 值（FileLike 类实例，
     io.StringIO 等）委托实例侧分派（rt_lang.c 方法名→槽登记表）。
     门控关时 file 槽只可能是真 file，此分支永不命中。 */
    if (f && !pa_is_file(f)) return pa_fileinst_truncate(f, size);
    FILE* fp = file_check(f);
    /* CPython 无参 truncate 用底层缓冲位置（文本预读后是原始偏移）；
       显式 size 按字节截断，先把逻辑位置对齐到底层句柄。 */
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
    /* P4（lang_gaps）file 协议泛化：非 file 值（FileLike 类实例，
     io.StringIO 等）委托实例侧分派（rt_lang.c 方法名→槽登记表）。
     门控关时 file 槽只可能是真 file，此分支永不命中。 */
    if (f && !pa_is_file(f)) return pa_fileinst_fileno(f);
    return (int64_t)fileno(file_check(f));
}
int64_t pa_file_isatty(PyAdamasFile* f) {
    /* P4（lang_gaps）file 协议泛化：非 file 值（FileLike 类实例，
     io.StringIO 等）委托实例侧分派（rt_lang.c 方法名→槽登记表）。
     门控关时 file 槽只可能是真 file，此分支永不命中。 */
    if (f && !pa_is_file(f)) return pa_fileinst_isatty(f);
    return isatty(fileno(file_check(f))) ? 1 : 0;
}
int64_t pa_file_readable(PyAdamasFile* f) {
    /* P4（lang_gaps）file 协议泛化：非 file 值（FileLike 类实例，
     io.StringIO 等）委托实例侧分派（rt_lang.c 方法名→槽登记表）。
     门控关时 file 槽只可能是真 file，此分支永不命中。 */
    if (f && !pa_is_file(f)) return pa_fileinst_readable(f);
    return f ? f->readable : 0;
}
int64_t pa_file_writable(PyAdamasFile* f) {
    /* P4（lang_gaps）file 协议泛化：非 file 值（FileLike 类实例，
     io.StringIO 等）委托实例侧分派（rt_lang.c 方法名→槽登记表）。
     门控关时 file 槽只可能是真 file，此分支永不命中。 */
    if (f && !pa_is_file(f)) return pa_fileinst_writable(f);
    return f ? f->writable : 0;
}
int64_t pa_file_seekable(PyAdamasFile* f) {
    /* P4（lang_gaps）file 协议泛化：非 file 值（FileLike 类实例，
     io.StringIO 等）委托实例侧分派（rt_lang.c 方法名→槽登记表）。
     门控关时 file 槽只可能是真 file，此分支永不命中。 */
    if (f && !pa_is_file(f)) return pa_fileinst_seekable(f);
    if (!f || !f->fp || f->closed) return 0;
    return file_seek64(f->fp, 0, SEEK_CUR) == 0 ? 1 : 0;
}
int64_t pa_file_closed(PyAdamasFile* f) {
    /* P4（lang_gaps）file 协议泛化：非 file 值（FileLike 类实例，
     io.StringIO 等）委托实例侧分派（rt_lang.c 方法名→槽登记表）。
     门控关时 file 槽只可能是真 file，此分支永不命中。 */
    if (f && !pa_is_file(f)) return pa_fileinst_closed(f);
    return f ? f->closed : 1;
}

/* P4（lang_gaps）：unknown 字是不是 file 对象。file 没有魔数，按
   堆探针 + kind OBJ + 尺寸下限判别。两个坑（167/81 门控关回归实测）：
   1) 不能用 rc_index_has——无 unknown 值的程序会跳过索引维护
      （ir_module_can_skip_index_maint），真 file 也查不到；pa_unknown_is_heap
      带 exact-RC 堆链回退，两种模式都认得。
   2) h->size 是池对齐后的 alloc_size，不是请求尺寸——用 >= 而不是 ==。
      File 是最大的 OBJ 种类（Class/ExcValue/Complex 都远小于它），
      >= sizeof(PyAdamasFile) 在当前 OBJ 家族里唯一 identifies file。 */
int64_t pa_is_file(void* v) {
    if (!pa_unknown_is_heap((int64_t)(uintptr_t)v)) return 0;
    PyAdamasRc* h = (PyAdamasRc*)v - 1;
    return h->kind == PYADAMAS_RC_OBJ_FILE && h->size >= (int64_t)sizeof(PyAdamasFile) ? 1 : 0;
}

PyAdamasStr* pa_file_name(PyAdamasFile* f) {
    /* P4（lang_gaps）file 协议泛化：非 file 值（FileLike 类实例，
     io.StringIO 等）委托实例侧分派（rt_lang.c 方法名→槽登记表）。
     门控关时 file 槽只可能是真 file，此分支永不命中。 */
    if (f && !pa_is_file(f)) return pa_fileinst_name(f);
    if (!f) return str_new("", 0);
    if (f->name) return str_new(f->name->data, f->name->len);
    return pa_str_from_i64(f->fd);
}

PyAdamasStr* pa_file_mode(PyAdamasFile* f) {
    /* P4（lang_gaps）file 协议泛化：非 file 值（FileLike 类实例，
     io.StringIO 等）委托实例侧分派（rt_lang.c 方法名→槽登记表）。
     门控关时 file 槽只可能是真 file，此分支永不命中。 */
    if (f && !pa_is_file(f)) return pa_fileinst_mode(f);
    if (!f || !f->mode) return str_new("", 0);
    return str_new(f->mode->data, f->mode->len);
}

PyAdamasStr* pa_file_encoding(PyAdamasFile* f) {
    /* P4（lang_gaps）file 协议泛化：非 file 值（FileLike 类实例，
     io.StringIO 等）委托实例侧分派（rt_lang.c 方法名→槽登记表）。
     门控关时 file 槽只可能是真 file，此分支永不命中。 */
    if (f && !pa_is_file(f)) return pa_fileinst_encoding(f);
    if (!f || !f->encoding) return str_new("", 0);
    return str_new(f->encoding->data, f->encoding->len);
}

PyAdamasStr* pa_file_errors(PyAdamasFile* f) {
    /* P4（lang_gaps）file 协议泛化：非 file 值（FileLike 类实例，
     io.StringIO 等）委托实例侧分派（rt_lang.c 方法名→槽登记表）。
     门控关时 file 槽只可能是真 file，此分支永不命中。 */
    if (f && !pa_is_file(f)) return pa_fileinst_errors(f);
    if (!f || !f->errors) return str_new("", 0);
    return str_new(f->errors->data, f->errors->len);
}

void pa_file_close(PyAdamasFile* f) {
    /* P4（lang_gaps）file 协议泛化：非 file 值（FileLike 类实例，
     io.StringIO 等）委托实例侧分派（rt_lang.c 方法名→槽登记表）。
     门控关时 file 槽只可能是真 file，此分支永不命中。 */
    if (f && !pa_is_file(f)) { pa_fileinst_close(f); return; }
    if (!f || !f->fp) return;
    fclose(f->fp);
    f->fp = NULL;
    f->closed = 1;
}

void pa_file_flush(PyAdamasFile* f) {
    /* P4（lang_gaps）file 协议泛化：非 file 值（FileLike 类实例，
     io.StringIO 等）委托实例侧分派（rt_lang.c 方法名→槽登记表）。
     门控关时 file 槽只可能是真 file，此分支永不命中。 */
    if (f && !pa_is_file(f)) { pa_fileinst_flush(f); return; }
    fflush(file_check(f));
}

PyAdamasStr* pa_input(PyAdamasStr* prompt) {
    if (prompt && prompt->len > 0) {
        fwrite(prompt->data, 1, (size_t)prompt->len, stdout);
        fflush(stdout);
    }
    /* 走 sys.stdin 文件对象（文本模式、通用换行）而不是 stdio 的 fgetc：
       流式 fd（管道/tty）的读路径已统一由 file_fill 的一次 read(2) 承担，
       两套缓冲混用会丢数据 —— fgetc 会把一整块读进 stdio 自己的缓冲，
       之后 sys.stdin.readline() 的 read(2) 就看不到那部分字节了。 */
    PyAdamasFile* f = pa_sys_stream(0);
    PyAdamasStr* line = pa_file_readline(f, -1);
    if (line->len == 0 && f->eof) {
        pa_rc_dec(line);
        pa_raise_c("EOFError", "EOF when reading a line");
    }
    /* CPython input() 去掉行尾换行（通用换行已折成 \n）。 */
    if (line->len > 0 && line->data[line->len - 1] == '\n') {
        PyAdamasStr* out = str_new(line->data, line->len - 1);
        pa_rc_dec(line);
        return out;
    }
    return line;
}

/* sys.stdin / sys.stdout / sys.stderr：直接包住 C 标准流（不 dup），
   这样和 print 共用同一个 FILE*，缓冲顺序一致；对象永久存活，进程退出
   时不会被析构掉。close() 会像 CPython 一样关掉底层流。 */
static PyAdamasFile* sys_stream_files[3];

PyAdamasFile* pa_sys_stream(int64_t which) {
    if (which < 0 || which > 2) return NULL;
    PyAdamasFile* cached = sys_stream_files[which];
    if (cached) return cached;
    FILE* fp = which == 0 ? stdin : which == 1 ? stdout : stderr;
    PyAdamasFile* f =
        (PyAdamasFile*)rc_alloc((int64_t)sizeof(PyAdamasFile), file_destroy, NULL, PYADAMAS_RC_OBJ_FILE);
    /* 下面的 name/mode 两次 str_new 都可能触发主收集：f 只在 C 局部变量里，
       而且它的 rc 还没被改成 IMMORTAL。 */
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
    pa_gc_unpin(f);  // f 的 rc 改成 IMMORTAL 之前撤销 pin（此处 dec 是空操作）
    ((PyAdamasRc*)f - 1)->rc = PYADAMAS_RC_IMMORTAL;
    sys_stream_files[which] = f;
    return f;
}
