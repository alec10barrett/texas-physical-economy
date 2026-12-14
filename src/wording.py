"""Small pure helpers for user-facing wording (no Streamlit)."""


def plural(n, singular, plural_form=None):
    """'1 well', '2 wells', '1 was', '3 were': the number and the word.

    plural(1, "well") -> "1 well"; plural(3, "was", "were") -> "3 were".
    """
    word = singular if n == 1 else (plural_form or singular + "s")
    return f"{n:,} {word}"


def word(n, singular, plural_form=None):
    """Just the word for a count: word(1, "was", "were") -> "was"."""
    return singular if n == 1 else (plural_form or singular + "s")


def sentence_list(label, items):
    """'Not included: a, b.' or '' when there is nothing to list."""
    items = [i for i in items if i]
    return f"{label}: {', '.join(items)}." if items else ""


def period_comparison_note(range_changed, span_years, n_early, n_recent,
                           min_reports=10):
    """Why no early-vs-recent comparison is shown, or None when the note
    isn't relevant: the comparison is shown, or the user never changed the
    year range (so they didn't ask for one)."""
    possible = (span_years >= 10 and n_early >= min_reports
                and n_recent >= min_reports)
    if possible or not range_changed:
        return None
    if span_years < 10:
        return ("To compare early and recent wells, pick a year range of at "
                "least 10 years.")
    return (f"No early-vs-recent comparison: it needs at least {min_reports} "
            "water-level reports in both the first and last five years of "
            f"the range (found {n_early:,} and {n_recent:,}).")


def and_list(items):
    """['a'] -> 'a'; ['a', 'b', 'c'] -> 'a, b and c'."""
    items = [str(i) for i in items if i]
    if len(items) <= 1:
        return "".join(items)
    return ", ".join(items[:-1]) + " and " + items[-1]


# ---- links

import re as _re

_URL = _re.compile(
    r"(?<![@\w./-])"
    r"((?:https?://)?(?:www\.)?[a-z0-9][a-z0-9-]*(?:\.[a-z0-9-]+)*"
    r"\.(?:gov|org|com|net|edu|us|info)(?![a-z0-9-])"
    r"(?:/[^\s<>()\[\]]*)?)", _re.IGNORECASE)


def _split_trailing(url):
    """('example.org/a', '.') - sentence punctuation isn't part of a URL."""
    stripped = url.rstrip(".,;:!?")
    return stripped, url[len(stripped):]


def _href(url):
    return url if url.lower().startswith("http") else "https://" + url


_LINKED = _re.compile(r"\[[^\]]*\]\([^)]*\)|<a\b.*?</a>", _re.IGNORECASE | _re.DOTALL)


def link_urls(text, html=False):
    """Make every website in text a link: markdown by default, or an <a>
    tag (new tab) when html=True. Bare domains (www.burnet-cad.org,
    msc.fema.gov) count; email addresses and text that is already a link
    don't, so running it twice changes nothing."""
    if not text:
        return text

    def sub(match):
        url, tail = _split_trailing(match.group(1))
        if html:
            link = (f'<a href="{_href(url)}" target="_blank" '
                    f'rel="noopener noreferrer">{url}</a>')
        else:
            link = f"[{url}]({_href(url)})"
        return link + tail
    out, last = [], 0
    for existing in _LINKED.finditer(text):
        out.append(_URL.sub(sub, text[last:existing.start()]))
        out.append(existing.group(0))
        last = existing.end()
    out.append(_URL.sub(sub, text[last:]))
    return "".join(out)


_PHONE = _re.compile(
    r"(?<![\d-])((?:1[-. ])?(?:\(\d{3}\)\s?|\d{3}[-. ])\d{3}[-.]\d{4})(?![\d-])")


def _tel(number):
    digits = _re.sub(r"\D", "", number)
    digits = digits[1:] if len(digits) == 11 and digits[0] == "1" else digits
    return f"tel:+1{digits}"


def link_contacts(text, html=False):
    """link_urls, plus phone numbers as tap-to-call tel: links. Text that is
    already a link is left alone, so running it twice changes nothing."""
    if not text:
        return text

    def phone(match):
        number = match.group(1)
        if html:
            return f'<a href="{_tel(number)}">{number}</a>'
        return f"[{number}]({_tel(number)})"
    out, last = [], 0
    for existing in _LINKED.finditer(text):
        out.append(_PHONE.sub(phone, text[last:existing.start()]))
        out.append(existing.group(0))
        last = existing.end()
    out.append(_PHONE.sub(phone, text[last:]))
    return link_urls("".join(out), html=html)
