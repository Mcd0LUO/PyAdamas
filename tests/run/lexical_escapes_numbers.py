# Lexical boundaries: escapes, numbers, raw strings, multi-line strings, tabs, line continuation
#
# This group pins several real lexer bugs:
#   1) octal escapes \101 were not decoded
#   2) f-string literal parts did not decode escapes, and rf"" was not distinguished from f""
#   3) numeric underscores did not check position (1__0 / 1_ passed)
#   4) multi-line string token line numbers were recorded as the end line

oct_escape = "\101\102\103"          # ABC
hex_escape = "\x41\x42"
uni_escape = "\u4e2d\u6587"
wide_escape = "\U0001F600"
named_escape = "tab:\there\nnewline:\nquote:\"backslash:\\"
line_continuation = "abc\
def"

# Numbers: underscores may only sit between digits
big = 1_000_000
hexnum = 0xFF_FF
octnum = 0o7_5_5
binnum = 0b1010_0101
floatnum = 1_234.5_6
expnum = 1e1_0
hex_lead = 0x_FF                     # Underscore after the prefix is legal

# Raw strings: backslashes are not escapes
win_path = r"C:\Users\name\file.txt"
raw_quote = r"a\"b"

# Triple quotes: multi-line, containing quotes and backslashes
multi = """first
second "quoted" \n literal
third"""
multi_raw = r'''raw
\n stays'''

# Tabs in indentation expand to 8 columns, equivalent to spaces
if True:
	tab_indented = 1

# Blank lines, trailing comments and comment-only lines must all pass
# comment only

x = 1  # trailing

# Unary/binary mixing and right-associative exponentiation
pow_right = 2 ** 3 ** 2
unary = -2 ** 2
chain = 1 < 2 < 3

# --- expect ---
