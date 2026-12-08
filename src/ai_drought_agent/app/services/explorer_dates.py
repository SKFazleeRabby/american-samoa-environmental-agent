"""Deterministic calendar-month periods for observation questions."""
from calendar import monthrange
from datetime import date
import re


MONTHS = {name: number for number, names in enumerate([
    ("jan", "january"), ("feb", "february"), ("mar", "march"), ("apr", "april"),
    ("may",), ("jun", "june"), ("jul", "july"), ("aug", "august"),
    ("sep", "sept", "september"), ("oct", "october"), ("nov", "november"),
    ("dec", "december"),
], 1) for name in names}
MONTH_PATTERN = r"\b(" + "|".join(sorted(MONTHS, key=len, reverse=True)) + r")\.?\s*(\d{4})?\b"
YEAR_WORDS = {'one': 1, 'two': 2, 'three': 3, 'four': 4, 'five': 5,
              'six': 6, 'seven': 7, 'eight': 8, 'nine': 9, 'ten': 10}
YEAR_REFERENCE = re.compile(r'\b(?:(last|previous|this|current|next|following)\s+year|'
                            r'(\d+|' + '|'.join(YEAR_WORDS) + r')\s+years?\s+ago)\b')


def calendar_year_period(question: str, today: date, completed_through: date):
    """A broad current-year request means year-to-date; explicit future dates stay invalid.

    Leave month/day, rolling-window and multi-year grammar to their own parsers.
    """
    if re.search(MONTH_PATTERN, question) or re.search(
        r'\b(?:since|until|before|after|quarter|quarters|weeks?|days?|ago)\b|\d{4}-\d{2}-\d{2}', question):
        return None
    years = re.findall(r'\b(?:19|20)\d{2}\b', question)
    references = list(YEAR_REFERENCE.finditer(question))
    if len(years) > 1 or len(references) > 1 or (years and references):
        return None
    if years:
        year = int(years[0])
    elif references and references[0][1]:
        year = today.year + {'last':-1,'previous':-1,'this':0,'current':0,'next':1,'following':1}[references[0][1]]
    elif re.search(r'\byear[ -]to[ -]date\b|\bytd\b', question):
        year = today.year
    else:
        return None
    return date(year,1,1), completed_through if year == today.year else date(year,12,31)


def named_month_period(question: str, today: date, completed_through: date, *, reference_year: int | None = None):
    """Return a whole month/range, or None for date grammar requiring clarification.

    Resolve explicit/relative years before using a prior selection's reference year.
    Never reinterpret day-level or open-ended requests as whole months.
    """
    references = list(YEAR_REFERENCE.finditer(question))
    if len(references) > 1:
        return None  # Multiple relative anchors need structured interpretation.
    relative_year = None
    if references:
        reference = references[0]
        if reference[1]:
            offset = {'last': -1, 'previous': -1, 'this': 0, 'current': 0, 'next': 1, 'following': 1}[reference[1]]
        else:
            offset = -(int(reference[2]) if reference[2].isdigit() else YEAR_WORDS[reference[2]])
        relative_year = today.year + offset
        # Remove the recognized year phrase before checking day/week grammar.
        question = question[:reference.start()] + question[reference.end():]
    months = list(re.finditer(MONTH_PATTERN, question))
    if not months or len(months) > 2:
        return None
    if re.search(r"\b(?:first|last|early|late|mid|middle|half|fortnight|week|weeks|day|days|excluding|except|between)\b|\b\d{1,2}(?:st|nd|rd|th)?\b", question):
        return None
    if re.search(r"\b(?:since|before|after)\b|\b\d{1,2}\s+(?:" + "|".join(MONTHS) + r")\b", question):
        return None
    if any(re.match(r"\s+\d{1,2}(?:\b|,)", question[m.end():]) for m in months):
        return None
    if len(months) == 1 and re.search(r"\buntil\b", question):
        return None
    if len(months) == 2:
        separator = question[months[0].end():months[1].start()].strip()
        if not re.fullmatch(r"(?:to|through|thru|until|[-–—])", separator):
            return None
    years = [int(m[2]) if m[2] else None for m in months]
    if relative_year is not None:
        if any(years):
            return None  # Do not silently choose between two supplied year specifications.
        years = [relative_year] * len(months)
    elif not any(years) and reference_year is not None and not re.search(r'\byears?\b|\bago\b', question):
        years = [reference_year] * len(months)
    if not any(years):
        return None
    start_year, end_year = years[0] or years[-1], years[-1] or years[0]
    start = date(start_year, MONTHS[months[0][1]], 1)
    end_month = MONTHS[months[-1][1]]
    end = date(end_year, end_month, monthrange(end_year, end_month)[1])
    if (end.year, end.month) == (today.year, today.month):
        end = completed_through
    return start, end
