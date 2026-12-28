"""Registers that list only licences in force (DEC-2026-12-28-07).

A product whose licence lapsed is no longer listed in these registers. If it was registered again
later, the register shows the later date. So the date a register of this kind gives is the latest
possible date of first registration (upper_bound), not a firm one. Each reason says how the Atlas
knows the register is of this kind; scripts/check_in_force_registers.py repeats the counts from the
archived files.

Kenya, Ethiopia, Nigeria, Ghana and Rwanda were already treated this way, each by its own rule in
the build scripts. This module adds the three registers that were read as complete until 1.3.1.
"""
from __future__ import annotations

DECISION = "DEC-2026-12-28-07"

REASONS = {
    "UGA": ("Uganda's register lists only licences in force: 787 of the 3,513 registration numbers in the February 2022 "
            "edition (22%) are no longer in the April 2024 edition. A product registered earlier whose licence lapsed "
            "cannot be seen, so this is a latest-possible date."),
    "ZWE": ("Zimbabwe's online register lists only licences in force: 3,172 of its 3,174 entries on 10 December 2026 "
            "have an expiry date after that day, and the other two show none. A product registered earlier whose licence lapsed cannot be seen, so this "
            "is a latest-possible date."),
    "TZA": ("Tanzania's register lists only licences in force: all 6,196 entries on 10 December 2026 have the status "
            "Registered/Compliant. A product registered earlier whose licence lapsed cannot be seen, so this is a "
            "latest-possible date."),
}

NOTE = f" The register lists only licences in force, so this is a latest-possible date ({DECISION})."
