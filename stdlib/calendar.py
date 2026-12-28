"""Calendar arithmetic and text calendars.

A subset of CPython's calendar module: isleap, leapdays, weekday, monthrange,
monthcalendar, timegm, the day/month name tables, weekheader, firstweekday,
month/prmonth, calendar/prcal, and the Calendar/TextCalendar classes.

Design constraints:
- No datetime dependency: weekday and timegm use integer civil-date math
  (Howard Hinnant days_from_civil) and agree with CPython for years 1..9999.
- day_name/day_abbr/month_name/month_abbr are plain lists (CPython exposes
  localized read-only objects): len, indexing and slicing work, but there is
  no locale switching.
- HTMLCalendar and its localized subclasses are not provided.
- IllegalMonthError only derives from ValueError: custom exception classes in
  PyAdamas do not support multiple inheritance, so the CPython
  ValueError+IndexError bases are not reproducible.
"""

mdays: list[int] = [0, 31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31]

day_name: list[str] = ["Monday", "Tuesday", "Wednesday", "Thursday",
                       "Friday", "Saturday", "Sunday"]
day_abbr: list[str] = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]

month_name: list[str] = ["", "January", "February", "March", "April", "May",
                         "June", "July", "August", "September", "October",
                         "November", "December"]
month_abbr: list[str] = ["", "Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul",
                         "Aug", "Sep", "Oct", "Nov", "Dec"]

error: Any = ValueError

# Weekday constants (CPython calendar.MONDAY..SUNDAY, Monday=0).
MONDAY: int = 0
TUESDAY: int = 1
WEDNESDAY: int = 2
THURSDAY: int = 3
FRIDAY: int = 4
SATURDAY: int = 5
SUNDAY: int = 6

_MINYEAR = 1
_MAXYEAR = 9999


class IllegalMonthError(ValueError):
    """Raised when the month number is outside 1..12."""


class IllegalWeekdayError(ValueError):
    """Raised when the weekday number is outside 0..6."""


_firstweekday = 0


def firstweekday() -> int:
    """Return the current first day of the week (0=Monday)."""
    return _firstweekday


def setfirstweekday(firstweekday: int) -> None:
    """Set the first day of the week (0=Monday .. 6=Sunday)."""
    global _firstweekday
    if firstweekday < 0 or firstweekday > 6:
        raise IllegalWeekdayError(
            "bad weekday number " + str(firstweekday) +
            "; must be 0 (Monday) to 6 (Sunday)")
    _firstweekday = firstweekday


def isleap(year: int) -> bool:
    """Return True if year is a leap year."""
    return year % 4 == 0 and (year % 100 != 0 or year % 400 == 0)


def leapdays(y1: int, y2: int) -> int:
    """Return the number of leap years in the range [y1, y2)."""
    a = y1 - 1
    b = y2 - 1
    return (b // 4 - a // 4) - (b // 100 - a // 100) + (b // 400 - a // 400)


def _days_from_civil(y: int, m: int, d: int) -> int:
    """Return the number of days from 1970-01-01 to a civil date (may be negative)."""
    yy = y
    if m <= 2:
        yy = y - 1
    era = yy // 400
    yoe = yy - era * 400
    mp = (m + 9) % 12
    doy = (153 * mp + 2) // 5 + d - 1
    doe = yoe * 365 + yoe // 4 - yoe // 100 + doy
    return era * 146097 + doe - 719468


def _monthlen(year: int, month: int) -> int:
    base = mdays[month]
    if month == 2 and isleap(year):
        return base + 1
    return base


def _validate_month(month: int) -> None:
    if month < 1 or month > 12:
        raise IllegalMonthError(
            "bad month number " + str(month) + "; must be 1-12")


def weekday(year: int, month: int, day: int) -> int:
    """Return the weekday of the given date (0=Monday .. 6=Sunday)."""
    y = year
    if y < _MINYEAR or y > _MAXYEAR:
        y = 2000 + y % 400
    _validate_month(month)
    limit = _monthlen(y, month)
    if day < 1 or day > limit:
        raise ValueError("day is out of range for month")
    n = _days_from_civil(y, month, day)
    # 1970-01-01 was a Thursday: n=0 -> 3
    return (n + 3) % 7


def monthrange(year: int, month: int) -> tuple[int, int]:
    """Return (weekday of day 1, number of days in the month)."""
    _validate_month(month)
    day1 = weekday(year, month, 1)
    return day1, _monthlen(year, month)


def _monthdays(year: int, month: int, first: int) -> list[int]:
    """Return the month grid as a flat list, 7 entries per row, 0 outside the month."""
    day1, ndays = monthrange(year, month)
    out: list[int] = []
    before = (day1 - first) % 7
    i = 0
    while i < before:
        out.append(0)
        i += 1
    d = 1
    while d <= ndays:
        out.append(d)
        d += 1
    after = (first - day1 - ndays) % 7
    i = 0
    while i < after:
        out.append(0)
        i += 1
    return out


def _monthcalendar_first(first: int, year: int,
                         month: int) -> list[list[int]]:
    flat = _monthdays(year, month, first)
    rows: list[list[int]] = []
    i = 0
    while i + 7 <= len(flat):
        row: list[int] = []
        j = 0
        while j < 7:
            row.append(flat[i + j])
            j += 1
        rows.append(row)
        i += 7
    return rows


def monthcalendar(year: int, month: int) -> list[list[int]]:
    """Return the weekday matrix of the month: 7 day numbers per row, 0 outside the month."""
    return _monthcalendar_first(_firstweekday, year, month)


def timegm(tm: tuple[int, ...]) -> int:
    """Convert a UTC time tuple (year, month, day, hour, minute, second) to a Unix timestamp."""
    if len(tm) < 6:
        raise ValueError("not enough values to unpack (expected 6, got " + str(len(tm)) + ")")
    year = tm[0]
    month = tm[1]
    if year < 1 or year > 9999:
        raise ValueError("year must be in 1..9999, not " + str(year))
    if month < 1 or month > 12:
        raise ValueError("month must be in 1..12, not " + str(month))
    day = tm[2]
    hour = tm[3]
    minute = tm[4]
    second = tm[5]
    days = _days_from_civil(year, month, 1) + day - 1
    hours = days * 24 + hour
    minutes = hours * 60 + minute
    return minutes * 60 + second


def _center(s: str, width: int) -> str:
    """Pad like CPython str.center: the extra odd pad character goes on the left."""
    marg = width - len(s)
    if marg <= 0:
        return s
    left = marg // 2
    if (marg & width & 1) != 0:
        left = left + 1
    return " " * left + s + " " * (marg - left)


def formatweekday(day: int, width: int) -> str:
    """Return a day name centered in width (full name when width >= 9, else abbreviation)."""
    names = day_abbr
    if width >= 9:
        names = day_name
    return _center(names[day][:width], width)


def formatweekheader(width: int) -> str:
    """Return the week header line starting at the current first weekday."""
    return formatweekheader_from(_firstweekday, width)


def weekheader(width: int) -> str:
    """Return the week header line starting at the current first weekday."""
    return formatweekheader_from(_firstweekday, width)


def formatweekheader_from(first: int, width: int) -> str:
    """Return the week header line starting at first."""
    out: list[str] = []
    i = 0
    while i < 7:
        d = (first + i) % 7
        out.append(formatweekday(d, width))
        i += 1
    return " ".join(out)


def formatmonthname(year: int, month: int, width: int, withyear: bool) -> str:
    """Return the centered month title, optionally including the year."""
    name = month_name[month]
    if withyear:
        name = name + " " + str(year)
    return _center(name, width)


def formatday(day: int, width: int) -> str:
    if day == 0:
        return " " * width
    # CPython right-justifies the day number to 2 digits before centering it
    return _center(str(day).rjust(2), width)


def formatweek(week: list[int], width: int) -> str:
    out: list[str] = []
    for d in week:
        out.append(formatday(d, width))
    return " ".join(out)


def formatstring(cols: list[str], colwidth: int, spacing: int) -> str:
    sep = " " * spacing
    parts: list[str] = []
    for c in cols:
        parts.append(_center(c, colwidth))
    return sep.join(parts)


def _formatmonth_first(first: int, year: int, month: int, w: int = 0,
                       l: int = 0) -> str:
    width = w
    if width < 2:
        width = 2
    lines = l
    if lines < 1:
        lines = 1
    head = formatmonthname(year, month, 7 * (width + 1) - 1, True).rstrip()
    parts: list[str] = [head + "\n" * lines]
    parts.append(formatweekheader_from(first, width).rstrip()
                 + "\n" * lines)
    rows = _monthcalendar_first(first, year, month)
    for row in rows:
        parts.append(formatweek(row, width).rstrip() + "\n" * lines)
    return "".join(parts)


def formatmonth(year: int, month: int, w: int = 0, l: int = 0) -> str:
    """Return the multi-line text calendar for the month."""
    return _formatmonth_first(_firstweekday, year, month, w, l)


def month(year: int, month: int, w: int = 0, l: int = 0) -> str:
    """Return the multi-line text calendar for the month."""
    return formatmonth(year, month, w, l)


def prmonth(year: int, month: int, w: int = 0, l: int = 0) -> None:
    """Print the text calendar for the month."""
    print(formatmonth(year, month, w, l), end="")


def _formatyear_first(first: int, year: int, w: int = 2, l: int = 1,
                      c: int = 6, m: int = 3) -> str:
    """Return the multi-line text calendar for a year (m months per row, column spacing c)."""
    width = w
    if width < 2:
        width = 2
    lines = l
    if lines < 1:
        lines = 1
    spacing = c
    if spacing < 2:
        spacing = 2
    cols = m
    if cols < 1:
        cols = 1
    colwidth = (width + 1) * 7 - 1
    parts: list[str] = []
    parts.append(_center(str(year), colwidth * cols + spacing * (cols - 1)).rstrip())
    parts.append("\n" * lines)
    header = formatweekheader_from(first, width)
    nrows = (12 + cols - 1) // cols
    ri = 0
    while ri < nrows:
        start = cols * ri + 1
        end = cols * (ri + 1) + 1
        if end > 13:
            end = 13
        parts.append("\n" * lines)
        names: list[str] = []
        k = start
        while k < end:
            names.append(formatmonthname(year, k, colwidth, False))
            k += 1
        parts.append(formatstring(names, colwidth, spacing).rstrip())
        parts.append("\n" * lines)
        headers: list[str] = []
        k = start
        while k < end:
            headers.append(header)
            k += 1
        parts.append(formatstring(headers, colwidth, spacing).rstrip())
        parts.append("\n" * lines)
        cals: list[list[int]] = []
        k = start
        while k < end:
            cals.append(_monthdays(year, k, first))
            k += 1
        height = 0
        for cal in cals:
            h = len(cal) // 7
            if h > height:
                height = h
        j = 0
        while j < height:
            weeks: list[str] = []
            for cal in cals:
                if j * 7 >= len(cal):
                    weeks.append("")
                else:
                    weeks.append(formatweek(cal[j * 7:(j + 1) * 7], width))
            parts.append(formatstring(weeks, colwidth, spacing).rstrip())
            parts.append("\n" * lines)
            j += 1
        ri += 1
    return "".join(parts)




def formatyear(year: int, w: int = 2, l: int = 1, c: int = 6,
               m: int = 3) -> str:
    """Return the multi-line text calendar for a year (m months per row, column spacing c)."""
    return _formatyear_first(_firstweekday, year, w, l, c, m)


def calendar(year: int, w: int = 2, l: int = 1, c: int = 6,
             m: int = 3) -> str:
    """Return the multi-line text calendar for a year (m months per row, column spacing c)."""
    return formatyear(year, w, l, c, m)


def prcal(year: int, w: int = 2, l: int = 1, c: int = 6, m: int = 3) -> None:
    """Print the text calendar for a year."""
    print(formatyear(year, w, l, c, m), end="")

class Calendar:
    """Base calendar: date matrices relative to firstweekday.

    A subset of CPython calendar.Calendar.
    """

    firstweekday: int

    def __init__(self, firstweekday: int = 0) -> None:
        self.firstweekday = firstweekday % 7

    def getfirstweekday(self) -> int:
        return self.firstweekday

    def setfirstweekday(self, firstweekday: int) -> None:
        self.firstweekday = firstweekday % 7

    def iterweekdays(self) -> list[int]:
        out: list[int] = []
        i = 0
        while i < 7:
            out.append((self.firstweekday + i) % 7)
            i += 1
        return out

    def itermonthdays(self, year: int, month: int) -> list[int]:
        return _monthdays(year, month, self.firstweekday)

    def itermonthdays2(self, year: int, month: int) -> list[tuple[int, int]]:
        flat = _monthdays(year, month, self.firstweekday)
        out: list[tuple[int, int]] = []
        i = 0
        while i < len(flat):
            out.append((flat[i], (self.firstweekday + i) % 7))
            i += 1
        return out

    def monthdayscalendar(self, year: int, month: int) -> list[list[int]]:
        return _monthcalendar_first(self.firstweekday, year, month)

    def monthdays2calendar(self, year: int,
                           month: int) -> list[list[tuple[int, int]]]:
        days = self.itermonthdays2(year, month)
        rows: list[list[tuple[int, int]]] = []
        i = 0
        while i + 7 <= len(days):
            row: list[tuple[int, int]] = []
            j = 0
            while j < 7:
                row.append(days[i + j])
                j += 1
            rows.append(row)
            i += 7
        return rows


class TextCalendar(Calendar):
    """Text calendar with the commonly used methods of CPython calendar.TextCalendar."""

    def formatweekday(self, day: int, width: int) -> str:
        return formatweekday(day, width)

    def formatweekheader(self, width: int) -> str:
        return formatweekheader_from(self.firstweekday, width)

    def formatmonthname(self, year: int, month: int, width: int,
                        withyear: bool = True) -> str:
        return formatmonthname(year, month, width, withyear)

    def formatday(self, day: int, width: int) -> str:
        return formatday(day, width)

    def formatweek(self, theweek: list[int], width: int) -> str:
        return formatweek(theweek, width)

    def formatmonth(self, year: int, month: int, w: int = 0,
                    l: int = 0) -> str:
        return _formatmonth_first(self.firstweekday, year, month, w, l)

    def prmonth(self, year: int, month: int, w: int = 0,
                l: int = 0) -> None:
        print(self.formatmonth(year, month, w, l), end="")

    def formatyear(self, year: int, w: int = 2, l: int = 1, c: int = 6,
                   m: int = 3) -> str:
        return _formatyear_first(self.firstweekday, year, w, l, c, m)

    def pryear(self, year: int, w: int = 2, l: int = 1, c: int = 6,
               m: int = 3) -> None:
        print(self.formatyear(year, w, l, c, m), end="")
