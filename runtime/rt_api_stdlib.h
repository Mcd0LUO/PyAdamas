/* File, process, system and standard library services. */
#pragma once
#include "rt_api_layout.h"

extern PyAdamasList* sys_argv_list;

/* Opaque file object defined in rt_file.c. */
typedef struct PyAdamasFile PyAdamasFile;
PyAdamasFile* pa_file_open(PyAdamasStr* path, int64_t fd, PyAdamasStr* mode, int64_t buffering,
                         int64_t newline, int64_t closefd);
void pa_file_config(PyAdamasFile* f, PyAdamasStr* encoding, PyAdamasStr* errors);
PyAdamasStr* pa_file_encoding(PyAdamasFile* f);
PyAdamasStr* pa_file_errors(PyAdamasFile* f);
PyAdamasStr* pa_file_read(PyAdamasFile* f, int64_t n);
PyAdamasStr* pa_file_readline(PyAdamasFile* f, int64_t size);
PyAdamasList* pa_file_readlines(PyAdamasFile* f, int64_t hint);
int64_t pa_file_write(PyAdamasFile* f, PyAdamasStr* s);
void pa_file_writelines(PyAdamasFile* f, PyAdamasList* lines);
int64_t pa_file_seek(PyAdamasFile* f, int64_t off, int64_t whence);
int64_t pa_file_tell(PyAdamasFile* f);
int64_t pa_file_truncate(PyAdamasFile* f, int64_t size);
int64_t pa_file_fileno(PyAdamasFile* f);
int64_t pa_file_isatty(PyAdamasFile* f);
int64_t pa_file_readable(PyAdamasFile* f);
int64_t pa_file_writable(PyAdamasFile* f);
int64_t pa_file_seekable(PyAdamasFile* f);
int64_t pa_file_closed(PyAdamasFile* f);
PyAdamasStr* pa_file_name(PyAdamasFile* f);
PyAdamasStr* pa_file_mode(PyAdamasFile* f);
void pa_file_close(PyAdamasFile* f);
void pa_file_flush(PyAdamasFile* f);
PyAdamasStr* pa_input(PyAdamasStr* prompt);
PyAdamasFile* pa_sys_stream(int64_t which);

/* Instance fallback dispatch for file-like objects (rt_lang.c). */
PyAdamasStr* pa_fileinst_read(void* v, int64_t n);
PyAdamasStr* pa_fileinst_readline(void* v, int64_t n);
PyAdamasList* pa_fileinst_readlines(void* v, int64_t hint);
int64_t pa_fileinst_write(void* v, PyAdamasStr* s);
void pa_fileinst_writelines(void* v, PyAdamasList* l);
int64_t pa_fileinst_seek(void* v, int64_t off, int64_t whence);
int64_t pa_fileinst_tell(void* v);
int64_t pa_fileinst_truncate(void* v, int64_t size);
void pa_fileinst_close(void* v);
void pa_fileinst_flush(void* v);
int64_t pa_fileinst_closed(void* v);
int64_t pa_fileinst_fileno(void* v);
int64_t pa_fileinst_isatty(void* v);
int64_t pa_fileinst_readable(void* v);
int64_t pa_fileinst_writable(void* v);
int64_t pa_fileinst_seekable(void* v);
PyAdamasStr* pa_fileinst_name(void* v);
PyAdamasStr* pa_fileinst_mode(void* v);
PyAdamasStr* pa_fileinst_encoding(void* v);
PyAdamasStr* pa_fileinst_errors(void* v);

void pa_import_module(int64_t* ready, void (*init)(void));

void pa_sys_set_args(int64_t argc, char** argv);
PyAdamasList* pa_sys_argv(void);
/* sys.intern(s): returns retained interned string (+1). */
PyAdamasStr* pa_sys_intern(PyAdamasStr* s);
PyAdamasStr* pa_sys_executable(void);
void pa_sys_exit(int64_t code);
void pa_sys_exit_str(PyAdamasStr* msg);
double pa_sys_float_info_f(int64_t which);
/* Stores a queryable limit only (default 1000; no runtime recursion limit enforced). */
int64_t pa_sys_getrecursionlimit(void);
int64_t pa_sys_setrecursionlimit(int64_t n);

/* random (MT19937). */
typedef struct PyAdamasRandom PyAdamasRandom;
/* deque ring buffer; pop/popleft transfer ownership. */
typedef struct PyAdamasDeque PyAdamasDeque;
PyAdamasDeque* pa_deque_new(int64_t maxlen);
PyAdamasDeque* pa_deque_from_list(PyAdamasList* items, int64_t maxlen);
void pa_deque_append(PyAdamasDeque* d, int64_t v);
void pa_deque_appendleft(PyAdamasDeque* d, int64_t v);
int64_t pa_deque_pop(PyAdamasDeque* d);
int64_t pa_deque_popleft(PyAdamasDeque* d);
int64_t pa_deque_len(PyAdamasDeque* d);
int64_t pa_deque_maxlen(PyAdamasDeque* d);
int64_t pa_deque_get(PyAdamasDeque* d, int64_t i);
void pa_deque_set(PyAdamasDeque* d, int64_t i, int64_t v);
void pa_deque_rotate(PyAdamasDeque* d, int64_t n);
void pa_deque_clear(PyAdamasDeque* d);
void pa_deque_extend(PyAdamasDeque* d, PyAdamasList* items);
void pa_deque_extendleft(PyAdamasDeque* d, PyAdamasList* items);
PyAdamasList* pa_deque_to_list(PyAdamasDeque* d);
void pa_deque_remove(PyAdamasDeque* d, int64_t v, int64_t kind);
int64_t pa_deque_count(PyAdamasDeque* d, int64_t v, int64_t kind);
int64_t pa_deque_index(PyAdamasDeque* d, int64_t v, int64_t kind);
void pa_deque_insert(PyAdamasDeque* d, int64_t i, int64_t v);
void pa_deque_reverse(PyAdamasDeque* d);
PyAdamasDeque* pa_deque_copy(PyAdamasDeque* d);

/* Opaque datetime/timedelta/path handles. */
typedef struct PyAdamasDateTime PyAdamasDateTime;
typedef struct PyAdamasTimeDelta PyAdamasTimeDelta;
typedef struct PyAdamasPath PyAdamasPath;
PyAdamasDateTime* pa_date_new(int64_t y, int64_t mo, int64_t d);
PyAdamasDateTime* pa_datetime_new(int64_t y, int64_t mo, int64_t d, int64_t h, int64_t mi,
                                int64_t s);
PyAdamasDateTime* pa_datetime_new_fields(PyAdamasList* fields);
PyAdamasDateTime* pa_datetime_now(int64_t is_date);
int64_t pa_datetime_field(PyAdamasDateTime* dt, int64_t idx);
PyAdamasStr* pa_datetime_isoformat(PyAdamasDateTime* dt);
PyAdamasStr* pa_datetime_str(PyAdamasDateTime* dt);
PyAdamasStr* pa_any_path_str(int64_t v);
PyAdamasStr* pa_datetime_strftime(PyAdamasDateTime* dt, PyAdamasStr* fmt);
PyAdamasTimeDelta* pa_timedelta_new(int64_t days, int64_t seconds, int64_t microseconds);
int64_t pa_timedelta_field(PyAdamasTimeDelta* td, int64_t idx);
double pa_timedelta_total_seconds(PyAdamasTimeDelta* td);
int64_t pa_timedelta_cmp(PyAdamasTimeDelta* a, PyAdamasTimeDelta* b);
PyAdamasTimeDelta* pa_timedelta_add(PyAdamasTimeDelta* a, PyAdamasTimeDelta* b);
PyAdamasTimeDelta* pa_timedelta_sub(PyAdamasTimeDelta* a, PyAdamasTimeDelta* b);
PyAdamasTimeDelta* pa_timedelta_mul(PyAdamasTimeDelta* td, int64_t k);
PyAdamasTimeDelta* pa_timedelta_neg(PyAdamasTimeDelta* td);
PyAdamasTimeDelta* pa_timedelta_floordiv_int(PyAdamasTimeDelta* td, int64_t k);
PyAdamasTimeDelta* pa_timedelta_truediv_int(PyAdamasTimeDelta* td, int64_t k);
int64_t pa_timedelta_floordiv_td(PyAdamasTimeDelta* a, PyAdamasTimeDelta* b);
double pa_timedelta_truediv_td(PyAdamasTimeDelta* a, PyAdamasTimeDelta* b);
PyAdamasStr* pa_timedelta_str(PyAdamasTimeDelta* td);
PyAdamasDateTime* pa_datetime_replace(PyAdamasDateTime* dt, PyAdamasList* fields);
PyAdamasDateTime* pa_datetime_add_delta(PyAdamasDateTime* dt, PyAdamasTimeDelta* td,
                                        int64_t sub);
PyAdamasTimeDelta* pa_datetime_diff(PyAdamasDateTime* a, PyAdamasDateTime* b);
int64_t pa_datetime_cmp(PyAdamasDateTime* a, PyAdamasDateTime* b);
PyAdamasPath* pa_path_new(PyAdamasStr* s);
PyAdamasStr* pa_path_str(PyAdamasPath* p);
PyAdamasPath* pa_path_join(PyAdamasPath* p, PyAdamasStr* s);
PyAdamasStr* pa_path_name(PyAdamasPath* p);
PyAdamasStr* pa_path_suffix(PyAdamasPath* p);
PyAdamasPath* pa_path_with_suffix(PyAdamasPath* p, PyAdamasStr* suffix);
PyAdamasPath* pa_path_with_name(PyAdamasPath* p, PyAdamasStr* name);
PyAdamasList* pa_path_parts(PyAdamasPath* p);
PyAdamasList* pa_path_parents(PyAdamasPath* p);
PyAdamasStr* pa_path_stem(PyAdamasPath* p);
PyAdamasPath* pa_path_parent(PyAdamasPath* p);
PyAdamasStr* pa_path_read_bytes(PyAdamasPath* p);
int64_t pa_path_write_bytes(PyAdamasPath* p, PyAdamasStr* data);
int64_t pa_path_is_absolute(PyAdamasPath* p);
PyAdamasPath* pa_path_relative_to(PyAdamasPath* p, PyAdamasStr* base);
PyAdamasPath* pa_path_resolve(PyAdamasPath* p);
/* PurePath lexicographical _parts comparison (-1/0/1). */
int64_t pa_path_cmp(PyAdamasPath* a, PyAdamasPath* b);
PyAdamasPath* pa_path_absolute(PyAdamasPath* p);
int64_t pa_path_touch(PyAdamasPath* p);
int64_t pa_path_exists(PyAdamasPath* p);
int64_t pa_path_is_file(PyAdamasPath* p);
int64_t pa_path_is_dir(PyAdamasPath* p);
PyAdamasStr* pa_path_read_text(PyAdamasPath* p, PyAdamasStr* encoding, PyAdamasStr* errors);
int64_t pa_path_write_text(PyAdamasPath* p, PyAdamasStr* text, PyAdamasStr* encoding, PyAdamasStr* errors);
PyAdamasList* pa_path_iterdir(PyAdamasPath* p);
PyAdamasList* pa_path_glob(PyAdamasPath* p, PyAdamasStr* pattern);
PyAdamasList* pa_path_rglob(PyAdamasPath* p, PyAdamasStr* pattern);
int64_t pa_path_mkdir(PyAdamasPath* p, int64_t mode, int64_t parents, int64_t exist_ok);

PyAdamasRandom* pa_random_new_i64(int64_t seed);
PyAdamasRandom* pa_random_new_auto(void);
void pa_random_seed_i64(PyAdamasRandom* r, int64_t seed);
void pa_random_seed_auto(PyAdamasRandom* r);
void pa_random_gseed_i64(int64_t seed);
void pa_random_gseed_auto(void);
PyAdamasList* pa_time_localtime_at(double secs);
PyAdamasList* pa_time_gmtime_at(double secs);
PyAdamasList* pa_time_localtime_now(void);
PyAdamasList* pa_time_gmtime_now(void);
PyAdamasRandom* pa_random_new(int64_t seed);
void pa_random_seed(PyAdamasRandom* r, int64_t seed);
double pa_random_next(PyAdamasRandom* r);
int64_t pa_random_randint(PyAdamasRandom* r, int64_t a, int64_t b);
int64_t pa_random_choice(PyAdamasRandom* r, PyAdamasList* seq);
double pa_random_uniform(PyAdamasRandom* r, double a, double b);
void pa_random_shuffle(PyAdamasRandom* r, PyAdamasList* seq);
void pa_random_gseed(int64_t seed);
double pa_random_gnext(void);
int64_t pa_random_grandint(int64_t a, int64_t b);
int64_t pa_random_gchoice(PyAdamasList* seq);
double pa_random_guniform(double a, double b);
void pa_random_gshuffle(PyAdamasList* seq);
/* r == NULL selects the global RNG. */
int64_t pa_random_randrange(PyAdamasRandom* r, int64_t a, int64_t b, int64_t step);
int64_t pa_random_getrandbits(PyAdamasRandom* r, int64_t k);
/* Little-endian bytes matching getrandbits(8n); returns owned bytes. */
PyAdamasStr* pa_random_randbytes(int64_t n);
double pa_random_gauss(PyAdamasRandom* r, double mu, double sigma);
/* Distribution helpers matching CPython Lib/random.py. */
double pa_random_gnormalvariate(double mu, double sigma);
double pa_random_ggammavariate(double alpha, double beta);
double pa_random_gbetavariate(double alpha, double beta);
double pa_random_glognormvariate(double mu, double sigma);
double pa_random_gparetovariate(double alpha);
double pa_random_gweibullvariate(double alpha, double beta);
double pa_random_expovariate(PyAdamasRandom* r, double lambd);
double pa_random_triangular(PyAdamasRandom* r, double low, double high, double mode);
PyAdamasList* pa_random_sample(PyAdamasRandom* r, PyAdamasList* seq, int64_t k);
PyAdamasList* pa_random_choices(PyAdamasRandom* r, PyAdamasList* seq, int64_t k);

void pa_os_mkdir(PyAdamasStr* path);
void pa_os_rmdir(PyAdamasStr* path);
void pa_os_remove(PyAdamasStr* path);
void pa_os_close(int64_t fd);
int64_t pa_os_path_islink(PyAdamasStr* path);
void pa_os_rename(PyAdamasStr* from, PyAdamasStr* to);
PyAdamasStr* pa_os_getcwd(void);
int64_t pa_os_cpu_count(void);
PyAdamasStr* pa_os_path_join(PyAdamasList* parts);
int64_t pa_os_path_exists(PyAdamasStr* path);
int64_t pa_os_path_isdir(PyAdamasStr* path);
int64_t pa_os_path_isfile(PyAdamasStr* path);
PyAdamasList* pa_os_listdir(PyAdamasStr* path);
PyAdamasStr* pa_os_getenv(PyAdamasStr* name, PyAdamasStr* def);
PyAdamasStr* pa_os_path_basename(PyAdamasStr* path);
PyAdamasStr* pa_os_path_dirname(PyAdamasStr* path);
PyAdamasList* pa_os_path_splitext(PyAdamasStr* path);
PyAdamasStr* pa_os_path_normpath(PyAdamasStr* path);
PyAdamasStr* pa_os_path_abspath(PyAdamasStr* path);
PyAdamasStr* pa_os_path_relpath(PyAdamasStr* path, PyAdamasStr* start);
PyAdamasStr* pa_os_path_expanduser(PyAdamasStr* path);
int64_t pa_os_getpid(void);
int64_t pa_os_getuid(void);
int64_t pa_os_geteuid(void);
int64_t pa_os_getppid(void);
/* Returns n random bytes (owned). */
PyAdamasStr* pa_os_urandom(int64_t n);
/* Returns strerror(3) text (owned). */
PyAdamasStr* pa_os_strerror(int64_t code);
PyAdamasList* pa_os_disk_usage(PyAdamasStr* path);
void pa_os_chdir(PyAdamasStr* path);
void pa_os_chmod(PyAdamasStr* path, int64_t mode);
int64_t pa_os_access(PyAdamasStr* path, int64_t mode);
void pa_os_makedirs(PyAdamasStr* path, int64_t exist_ok);
PyAdamasStr* pa_os_path_realpath(PyAdamasStr* s);
int64_t pa_os_path_getsize(PyAdamasStr* s);
double pa_os_path_getmtime(PyAdamasStr* s);
PyAdamasList* pa_os_path_split(PyAdamasStr* s);
int64_t pa_os_path_samefile(PyAdamasStr* a, PyAdamasStr* b);
int64_t pa_os_path_isabs(PyAdamasStr* s);
PyAdamasStr* pa_os_path_commonprefix(PyAdamasList* paths);
int64_t pa_os_umask(int64_t mask);
PyAdamasDict* pa_os_environ(void);
void pa_os_environ_set(PyAdamasStr* k, PyAdamasStr* v);
void pa_os_environ_unset(PyAdamasStr* k);
PyAdamasStr* pa_os_environ_get_req(PyAdamasStr* k);
PyAdamasStr* pa_os_environ_pop(PyAdamasStr* k, int64_t has_def, PyAdamasStr* def);
void pa_os_environ_update_dict(PyAdamasDict* d);
PyAdamasList* pa_os_walk(PyAdamasStr* top);
PyAdamasList* pa_os_stat(PyAdamasStr* path);
PyAdamasList* pa_os_lstat(PyAdamasStr* path);

int64_t pa_dylib_load(PyAdamasStr* path);
int64_t pa_dylib_close(int64_t handle);
int64_t pa_c_sym_default(const char* name);
int64_t pa_c_sym_handle(int64_t handle, const char* name);

double pa_time_time(void);
int64_t pa_time_time_ns(void);
int64_t pa_time_monotonic_ns(void);
int64_t pa_time_perf_counter_ns(void);
double pa_time_process_time(void);
double pa_time_monotonic(void);
double pa_time_perf_counter(void);
void pa_time_sleep(double seconds);

PyAdamasList* pa_itertools_chain(PyAdamasList* a, PyAdamasList* b, int64_t elem_kind);
PyAdamasList* pa_iter_chain_from_iterable(PyAdamasList* outer);
PyAdamasList* pa_itertools_repeat(int64_t v, int64_t n, int64_t elem_kind);
/* seqs is a temporary kind-0 list holding borrowed source list pointers. */
PyAdamasList* pa_itertools_product(PyAdamasList* seqs, int64_t elem_kind, int64_t repeat);
PyAdamasList* pa_itertools_permutations(PyAdamasList* pool, int64_t r, int64_t elem_kind);
PyAdamasList* pa_itertools_combinations(PyAdamasList* pool, int64_t r, int64_t elem_kind);
PyAdamasList* pa_itertools_combinations_wr(PyAdamasList* pool, int64_t r,
                                           int64_t elem_kind);
PyAdamasList* pa_itertools_zip_longest(PyAdamasList* seqs, int64_t elem_kind);
PyAdamasList* pa_itertools_zip_longest_fill(PyAdamasList* seqs, int64_t elem_kind,
                                            int64_t fill);
PyAdamasList* pa_itertools_accumulate(PyAdamasList* xs, int64_t is_float);
int64_t pa_functools_reduce(void* fn, PyAdamasList* xs, int64_t init, int64_t has_init);
double pa_functools_reduce_f(void* fn, PyAdamasList* xs, double init, int64_t has_init);
PyAdamasDict* pa_collections_counter(PyAdamasList* src, int64_t key_kind, int64_t key_own);
PyAdamasList* pa_collections_most_common(PyAdamasDict* d, int64_t n);

/* flags: bit0 sort_keys, bit1 ensure_ascii, bit2 allow_nan; indent INT64_MIN = None; seps borrowed. */
PyAdamasStr* pa_json_dumps_any(int64_t v, int64_t indent);
PyAdamasStr* pa_json_dumps_any_flags(int64_t v, int64_t indent, int64_t flags);
int64_t pa_json_dump_any(int64_t v, PyAdamasFile* f, int64_t indent, int64_t flags);
PyAdamasStr* pa_json_dumps(int64_t value, PyAdamasStr* desc, int64_t indent,
                           int64_t flags, PyAdamasList* seps);
int64_t pa_json_loads(PyAdamasStr* text, PyAdamasStr* desc);
/* File-stream json helpers; load reads all text and parses dynamically. */
int64_t pa_json_dump(int64_t value, PyAdamasStr* desc, PyAdamasFile* f, int64_t indent,
                     int64_t flags);
int64_t pa_json_load(PyAdamasFile* f);

/* Dynamic JSON helpers (see rt_json.c JSONOP_* for opcode encoding). */
int64_t pa_json_parse(PyAdamasStr* text);
int64_t pa_json_op(int64_t op, int64_t a, int64_t b, int64_t c);

typedef struct PyAdamasRegex PyAdamasRegex;
typedef struct PyAdamasMatch PyAdamasMatch;
int64_t pa_re_compile(PyAdamasStr* pat, int64_t flags);
int64_t pa_re_search_str(PyAdamasStr* pat, PyAdamasStr* text, int64_t flags, int64_t mode);
int64_t pa_re_search(PyAdamasRegex* re, PyAdamasStr* text, int64_t mode);
int64_t pa_re_group(PyAdamasMatch* m, int64_t n);
int64_t pa_re_group_str(PyAdamasMatch* m, PyAdamasStr* name);
int64_t pa_re_groups(PyAdamasMatch* m);
int64_t pa_re_groupdict(PyAdamasMatch* m);
int64_t pa_re_lastindex(PyAdamasMatch* m);
int64_t pa_re_lastgroup(PyAdamasMatch* m);
int64_t pa_re_start(PyAdamasMatch* m, int64_t n);
int64_t pa_re_end(PyAdamasMatch* m, int64_t n);
int64_t pa_re_span(PyAdamasMatch* m, int64_t n);
int64_t pa_re_findall_str(PyAdamasStr* pat, PyAdamasStr* text, int64_t flags);
int64_t pa_re_findall_groups_str(PyAdamasStr* pat, PyAdamasStr* text, int64_t flags);
int64_t pa_re_findall(PyAdamasRegex* re, PyAdamasStr* text);
int64_t pa_re_sub_str(PyAdamasStr* pat, PyAdamasStr* repl, PyAdamasStr* text, int64_t count,
                        int64_t flags);
int64_t pa_re_sub(PyAdamasRegex* re, PyAdamasStr* repl, PyAdamasStr* text, int64_t count);
/* Returns (result_str, match_count) 2-tuple. */
int64_t pa_re_subn_str(PyAdamasStr* pat, PyAdamasStr* repl, PyAdamasStr* text, int64_t count,
                        int64_t flags);
int64_t pa_re_subn(PyAdamasRegex* re, PyAdamasStr* repl, PyAdamasStr* text, int64_t count);
int64_t pa_re_split_str(PyAdamasStr* pat, PyAdamasStr* text, int64_t maxsplit, int64_t flags);
int64_t pa_re_split(PyAdamasRegex* re, PyAdamasStr* text, int64_t maxsplit);
int64_t pa_re_escape(PyAdamasStr* s);
/* Drop cached programs; active matches keep their leases until completion. */
void pa_re_purge(void);
int64_t pa_re_pattern_groups(PyAdamasRegex* re);
int64_t pa_re_pattern_flags(PyAdamasRegex* re);
int64_t pa_re_pattern_str(PyAdamasRegex* re);
int64_t pa_re_finditer(PyAdamasRegex* re, PyAdamasStr* text);
int64_t pa_re_finditer_str(PyAdamasStr* pat, PyAdamasStr* text, int64_t flags);
int64_t pa_re_expand(PyAdamasMatch* m, PyAdamasStr* tmpl);
int64_t pa_re_sub_fn(PyAdamasRegex* re, int64_t closure, PyAdamasStr* text, int64_t count);

typedef struct PyAdamasProc PyAdamasProc;
PyAdamasProc* pa_subprocess_run(PyAdamasList* argv, int64_t flags, double timeout,
                              PyAdamasStr* cwd, int64_t modes, PyAdamasStr* input,
                              PyAdamasDict* env);
int64_t pa_subprocess_returncode(PyAdamasProc* p);
PyAdamasStr* pa_subprocess_stdout(PyAdamasProc* p);
PyAdamasStr* pa_subprocess_stderr(PyAdamasProc* p);

typedef struct PyAdamasPopen PyAdamasPopen;
/* modes packs three stream modes into bits 0/21/42; env == NULL inherits parent environment. */
PyAdamasPopen* pa_popen_new(PyAdamasList* argv, int64_t shell, PyAdamasStr* cwd, int64_t modes,
                          PyAdamasDict* env);
int64_t pa_popen_pid(PyAdamasPopen* p);
int64_t pa_popen_returncode(PyAdamasPopen* p);
PyAdamasFile* pa_popen_stdout(PyAdamasPopen* p);
PyAdamasFile* pa_popen_stderr(PyAdamasPopen* p);
PyAdamasFile* pa_popen_stdin(PyAdamasPopen* p);
int64_t pa_popen_wait(PyAdamasPopen* p, double timeout);
/* Returns pa_dyn_none() while running, or raw exit code once exited. */
int64_t pa_popen_poll(PyAdamasPopen* p);
void pa_popen_kill(PyAdamasPopen* p);
void pa_popen_terminate(PyAdamasPopen* p);
void pa_popen_send_signal(PyAdamasPopen* p, int64_t sig);
PyAdamasList* pa_popen_communicate(PyAdamasPopen* p, PyAdamasStr* input);
