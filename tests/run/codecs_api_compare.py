# codecs common API comparison (same script as CPython 3.14, byte-identical 0 diff)
# errors="replace"/"ignore" do not work in PA (str.encode ignores errors arg); see report.
import codecs

print("u8", codecs.encode("hello"))
print("u8dec", codecs.decode(b"hello"))
print("asc", codecs.encode("hello", "ascii"))
print("ascdec", codecs.decode(b"hello", "ascii"))
print("empty", codecs.encode(""))

# --- expect ---
# u8 b'hello'
# u8dec hello
# asc b'hello'
# ascdec hello
# empty b''
