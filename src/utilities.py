"""Water systems on the state's public-water-system map that aren't a
utility a land buyer can connect to.

The service-area layers include systems that exist for one institution: a
prison unit, a school, a military base, a mobile-home or RV park. Their
shapes cover land that no utility will serve. Detection is by name and
deliberately conservative: only words that name an institution, never a
bare place name (Fort Worth, Camp Wood and Lake Jackson are towns). The
systems are set aside, not deleted: the cards still say one is mapped.
"""

import re

INSTITUTIONAL = re.compile(
    r"\b(TDCJ|CRIMINAL JUSTICE|PRISON|CORRECTIONAL|PENITENTIARY|JAIL|"
    r"DETENTION|STATE SCHOOL|STATE HOSPITAL|AIR FORCE|AFB|ARMY|NAVAL|"
    r"ISD|UNIVERSITY|COLLEGE|MOBILE HOME|MHP|RV PARK)\b", re.IGNORECASE)


def is_institutional(name):
    return bool(INSTITUTIONAL.search(str(name or "")))


def split_systems(names):
    """(systems a buyer could connect to, institutional systems)."""
    names = [n for n in names or [] if n]
    return ([n for n in names if not is_institutional(n)],
            [n for n in names if is_institutional(n)])
