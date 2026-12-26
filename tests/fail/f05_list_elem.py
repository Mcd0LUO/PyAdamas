# expect: unsupported: declared type mismatch at list.append of 'xs': str -> int (str/bytes assigned to numeric type)
xs: list[int] = [1, 2]
xs.append("s")
