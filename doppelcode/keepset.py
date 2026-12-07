"""Names that must never be renamed: C keywords, extensions and the standard library.

The standard library list is a fallback for machines without a compiler; when
include dirs are available, ``headers.harvest`` adds every identifier from the
system headers the project actually includes.
"""

from __future__ import annotations

C_KEYWORDS = set("""
auto break case char const continue default do double else enum extern float for goto if
inline int long register restrict return short signed sizeof static struct switch typedef
union unsigned void volatile while
_Alignas _Alignof _Atomic _Bool _Complex _Generic _Imaginary _Noreturn _Static_assert
_Thread_local _BitInt _Decimal32 _Decimal64 _Decimal128
alignas alignof bool constexpr false nullptr static_assert thread_local true typeof
typeof_unqual
asm __asm __asm__ __attribute__ __attribute __declspec __inline __inline__ __restrict
__restrict__ __volatile__ __extension__ __typeof__ __typeof __int64 __int128 __cdecl
__stdcall __fastcall __forceinline __builtin_va_list __builtin_offsetof __func__
__FUNCTION__ __PRETTY_FUNCTION__ __LINE__ __FILE__ __DATE__ __TIME__ __STDC__
__STDC_VERSION__ __COUNTER__ __has_include __has_attribute __VA_ARGS__ __VA_OPT__
defined __has_include_next __has_builtin __has_c_attribute
main
""".split())

C_STDLIB = set("""
NULL EOF BUFSIZ FILENAME_MAX FOPEN_MAX L_tmpnam SEEK_CUR SEEK_END SEEK_SET TMP_MAX
stdin stdout stderr FILE fpos_t size_t ssize_t ptrdiff_t wchar_t wint_t wctype_t
max_align_t nullptr_t offsetof va_list va_start va_end va_arg va_copy
EXIT_FAILURE EXIT_SUCCESS RAND_MAX MB_CUR_MAX div_t ldiv_t lldiv_t
int8_t int16_t int32_t int64_t uint8_t uint16_t uint32_t uint64_t
int_least8_t int_least16_t int_least32_t int_least64_t uint_least8_t uint_least16_t
uint_least32_t uint_least64_t int_fast8_t int_fast16_t int_fast32_t int_fast64_t
uint_fast8_t uint_fast16_t uint_fast32_t uint_fast64_t intptr_t uintptr_t intmax_t uintmax_t
INT8_MIN INT8_MAX INT16_MIN INT16_MAX INT32_MIN INT32_MAX INT64_MIN INT64_MAX UINT8_MAX
UINT16_MAX UINT32_MAX UINT64_MAX SIZE_MAX PTRDIFF_MIN PTRDIFF_MAX INTPTR_MIN INTPTR_MAX
UINTPTR_MAX INTMAX_MIN INTMAX_MAX UINTMAX_MAX INT8_C INT16_C INT32_C INT64_C UINT8_C
UINT16_C UINT32_C UINT64_C INTMAX_C UINTMAX_C
CHAR_BIT CHAR_MIN CHAR_MAX SCHAR_MIN SCHAR_MAX UCHAR_MAX SHRT_MIN SHRT_MAX USHRT_MAX INT_MIN
INT_MAX UINT_MAX LONG_MIN LONG_MAX ULONG_MAX LLONG_MIN LLONG_MAX ULLONG_MAX MB_LEN_MAX
FLT_MAX FLT_MIN FLT_EPSILON DBL_MAX DBL_MIN DBL_EPSILON LDBL_MAX LDBL_MIN LDBL_EPSILON
FLT_DIG DBL_DIG FLT_MANT_DIG DBL_MANT_DIG
errno EDOM ERANGE EILSEQ EINVAL ENOMEM ENOENT EACCES EAGAIN EBUSY EEXIST EINTR EIO
assert static_assert NDEBUG
true false bool
clock_t time_t tm tm_sec tm_min tm_hour tm_mday tm_mon tm_year tm_wday tm_yday tm_isdst
timespec tv_sec tv_nsec CLOCKS_PER_SEC TIME_UTC
jmp_buf setjmp longjmp sig_atomic_t signal raise SIGABRT SIGFPE SIGILL SIGINT SIGSEGV SIGTERM
SIG_DFL SIG_ERR SIG_IGN
lconv setlocale localeconv LC_ALL LC_COLLATE LC_CTYPE LC_MONETARY LC_NUMERIC LC_TIME
HUGE_VAL HUGE_VALF HUGE_VALL INFINITY NAN FP_INFINITE FP_NAN FP_NORMAL FP_SUBNORMAL FP_ZERO
M_PI M_E M_SQRT2 M_LN2 M_LN10 M_PI_2 M_PI_4
fclose fflush fopen freopen setbuf setvbuf fprintf fscanf printf scanf snprintf sprintf
sscanf vfprintf vfscanf vprintf vscanf vsnprintf vsprintf vsscanf fgetc fgets fputc fputs
getc getchar gets putc putchar puts ungetc fread fwrite fgetpos fseek fsetpos ftell rewind
clearerr feof ferror perror remove rename tmpfile tmpnam _IOFBF _IOLBF _IONBF fileno
atof atoi atol atoll strtod strtof strtold strtol strtoll strtoul strtoull rand srand
aligned_alloc calloc free malloc realloc abort atexit at_quick_exit exit _Exit getenv
quick_exit system bsearch qsort abs labs llabs div ldiv lldiv mblen mbtowc wctomb mbstowcs
wcstombs
memcpy memmove memset memcmp memchr strcpy strncpy strcat strncat strcmp strncmp strcoll
strxfrm strchr strrchr strspn strcspn strpbrk strstr strtok strerror strlen strdup strndup
strnlen strtok_r memccpy
isalnum isalpha isblank iscntrl isdigit isgraph islower isprint ispunct isspace isupper
isxdigit tolower toupper
acos asin atan atan2 cos sin tan acosh asinh atanh cosh sinh tanh exp exp2 expm1 frexp ilogb
ldexp log log10 log1p log2 logb modf scalbn scalbln cbrt fabs hypot pow sqrt erf erfc lgamma
tgamma ceil floor nearbyint rint lrint llrint round lround llround trunc fmod remainder
remquo copysign nan nextafter nexttoward fdim fmax fmin fma isfinite isinf isnan isnormal
signbit fpclassify sinf cosf tanf sqrtf powf fabsf floorf ceilf roundf expf logf log10f
atan2f fmodf fminf fmaxf
clock difftime mktime time asctime ctime gmtime localtime strftime timespec_get
thrd_t mtx_t cnd_t atomic_int atomic_bool memory_order
wcslen wcscpy wcscmp wprintf fwprintf swprintf
""".split())

# Words used as generated-name prefixes must never collide with these.
# Compiler format archetypes in __attribute__((format(gnu_printf, 1, 2))) (0.7.0b10: a large C project's twin renamed
# gnu_printf, and the compiler no longer checked its printf-style functions)
FORMAT_ARCHETYPES = frozenset("printf scanf strftime strfmon gnu_printf gnu_scanf gnu_strftime ms_printf ms_scanf "
                              "ms_strftime NSString CFString".split())
# Compiler attribute names (0.7.0b11): in __attribute__((format(printf, 1, 2))) or ((unused)) they are the
# compiler's words; a twin that renamed 'format' lost the attribute (only when no harvested header knew it)
ATTRIBUTE_NAMES = frozenset("format format_arg noreturn unused used aligned packed deprecated visibility weak section "
                            "always_inline noinline cold hot nonnull returns_nonnull warn_unused_result sentinel "
                            "constructor destructor may_alias fallthrough nonstring access alloc_size".split())
ALWAYS_KEEP = C_KEYWORDS | C_STDLIB | FORMAT_ARCHETYPES | ATTRIBUTE_NAMES

# common type and keyword names a compiler provides itself, with no header a project ships
# (fixed-point and half-precision types, character and floating types of newer standards). Unlike ALWAYS_KEEP they
# are kept only when the project never declares the name, so a project variable called 'accum' is still renamed.
# Reserved spellings (__x, _X: _Fract, _Accum, _Sat, _Float16) are kept by is_reserved already. A project's own
# list goes into "compiler_names" in its config (doppel compiler-names add).
COMPILER_PROVIDED = frozenset("""
fract accum sat
char8_t char16_t char32_t float_t double_t mbstate_t fenv_t fexcept_t imaxdiv_t wctrans_t
float16_t float32_t float64_t float128_t bfloat16_t
""".split())


def is_reserved(name: str) -> bool:
    """Implementation-reserved identifiers: __x and _X."""
    return name.startswith("__") or (len(name) > 1 and name[0] == "_" and name[1].isupper())
