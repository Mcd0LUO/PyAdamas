# traceback limit=None and integer truncation semantics.
# Output only contains stable bool/count results, no paths, line numbers or source text;
# recursion is deep enough that O2/O3 inlining does not change frame counts.
import sys
import traceback


def depth(n: int) -> None:
    if n == 0:
        raise ValueError("boom")
    depth(n - 1)


try:
    depth(2)
except ValueError as exc:
    tb = sys.exc_info()[2]
    frames = traceback.extract_tb(tb)
    n = len(frames)

    none_positional = traceback.extract_tb(tb, None)
    print("none_positional_count", len(none_positional) == n)
    print("none_positional_last",
          none_positional[-1][2] == frames[-1][2])

    none_keyword = traceback.extract_tb(tb, limit=None)
    print("none_keyword_count", len(none_keyword) == n)

    dynamic_none: object = None
    none_dynamic = traceback.extract_tb(tb, limit=dynamic_none)
    print("none_dynamic_count", len(none_dynamic) == n)

    default_frames = traceback.extract_tb(tb)
    print("default_count", len(default_frames) == n)

    zero_frames = traceback.extract_tb(tb, 0)
    print("zero_count", len(zero_frames) == 0)

    one_frames = traceback.extract_tb(tb, 1)
    print("positive_one_count", len(one_frames) == 1)
    print("positive_one_first",
          one_frames[0][2] == frames[0][2])

    two_frames = traceback.extract_tb(tb, 2)
    expected_two = 2 if n >= 2 else n
    print("positive_two_count", len(two_frames) == expected_two)

    neg_one = traceback.extract_tb(tb, -1)
    print("negative_one_count", len(neg_one) == 1)
    print("negative_one_last",
          neg_one[-1][2] == frames[-1][2])

    neg_two = traceback.extract_tb(tb, -2)
    expected_neg_two = 2 if n >= 2 else n
    expected_start = n - 2
    if expected_start < 0:
        expected_start = 0
    print("negative_two_count", len(neg_two) == expected_neg_two)
    print("negative_two_first",
          neg_two[0][2] == frames[expected_start][2])
    print("negative_two_last",
          neg_two[-1][2] == frames[-1][2])

    tb_lines = traceback.format_tb(tb, None)
    print("format_tb_none_count", len(tb_lines) == n)

    exc_text = traceback.format_exc(None)
    print("format_exc_header",
          exc_text.startswith("Traceback (most recent call last):"))
    print("format_exc_message", "ValueError: boom" in exc_text)
    print("format_exc_frame_count",
          exc_text.count('  File "') == n)

    exc_lines = traceback.format_exception(ValueError, exc, tb, None)
    exc_text2 = "".join(exc_lines)
    print("format_exception_header",
          exc_text2.startswith("Traceback (most recent call last):"))
    print("format_exception_message", "ValueError: boom" in exc_text2)
    print("format_exception_frame_count",
          exc_text2.count('  File "') == n)

    exc_lines_kw = traceback.format_exception(
        ValueError, exc, tb, limit=None)
    print("format_exception_keyword_count",
          "".join(exc_lines_kw).count('  File "') == n)

    bad_limit: object = "not-an-int"
    try:
        traceback.extract_tb(tb, bad_limit)
        print("bad_limit_type", "no_error")
    except TypeError as bad_exc:
        print("bad_limit_type", "TypeError")
        print("bad_limit_message", str(bad_exc))
    except ValueError as bad_exc:
        print("bad_limit_type", "ValueError")
        print("bad_limit_message", str(bad_exc))

# --- expect ---
# none_positional_count True
# none_positional_last True
# none_keyword_count True
# none_dynamic_count True
# default_count True
# zero_count True
# positive_one_count True
# positive_one_first True
# positive_two_count True
# negative_one_count True
# negative_one_last True
# negative_two_count True
# negative_two_first True
# negative_two_last True
# format_tb_none_count True
# format_exc_header True
# format_exc_message True
# format_exc_frame_count True
# format_exception_header True
# format_exception_message True
# format_exception_frame_count True
# format_exception_keyword_count True
# bad_limit_type TypeError
# bad_limit_message int() argument must be a number, not str
