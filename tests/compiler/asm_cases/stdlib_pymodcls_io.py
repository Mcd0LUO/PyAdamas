# canonical: module classes io.StringIO/BytesIO -- extern ctor + vcall method table + property.
import io

s = io.StringIO()
s.write("hello")
print(s.getvalue())
s.seek(1)
print(s.read())
print(s.closed)
s.close()
print(s.closed)
b = io.BytesIO()
b.write(b"abc")
print(b.getvalue())
b.seek(0)
print(b.read())
