# SPDX-License-Identifier: MPL-2.0
"""The aas-core verification modules, with patterns that need little memory.

Some patterns repeat a capturing group. While Python's ``re`` matches one, it keeps
a record per character: 2.3 GB for an ``xs:anyURI`` of 400,000 characters, so one
small upload could exhaust the server. The library only asks whether a text matches,
so the groups need not capture; the same text then needs about 40 MB. Check texts
and models through this module.

Studio is shipped on its own and the rest of the application may not import it,
so this file exists twice, in ``app/services/studio`` and in ``app/utils``. A test
holds the two equal.
"""

import re

from aas_core3 import verification as v30
from aas_core3_1 import verification as v31

__all__ = ["v30", "v31"]

# An escape, a character class, or the start of a capturing group.
_TOKEN = re.compile(r"\\.|\[\^?\]?(?:\\.|[^\]\\])*\]|\((?!\?)", re.DOTALL)


def without_groups(pattern: re.Pattern[str]) -> re.Pattern[str]:
    """The same language, with groups that do not capture."""
    source = _TOKEN.sub(
        lambda token: "(?:" if token[0] == "(" else token[0], pattern.pattern
    )
    return re.compile(source, pattern.flags)


# The library reads the groups of its date pattern, which has another name.
for _module in (v30, v31):
    for _name, _value in list(vars(_module).items()):
        if _name.startswith("_REGEX_") and _value.groups:
            setattr(_module, _name, without_groups(_value))
