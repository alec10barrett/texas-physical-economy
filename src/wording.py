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
