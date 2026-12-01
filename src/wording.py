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
