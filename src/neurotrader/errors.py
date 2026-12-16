# SPDX-FileCopyrightText: 2026 Sigmastone OÜ
# SPDX-License-Identifier: MPL-2.0

"""The exceptions an author raises or meets."""

from __future__ import annotations


class Refusal(Exception):
    """The algorithm declines, and says why.

    Raise it from ``validate``, ``setup`` or ``restore_state``. Its message reaches the user of the engine as it is
    written here. Every other exception counts as a defect in the program: the user sees its type and message, and the
    traceback is printed where the program runs.
    """


class UnknownSeriesError(LookupError):
    """A step was asked for an indicator series that the algorithm did not declare."""
