# SPDX-FileCopyrightText: 2026 Sigmastone OÜ
# SPDX-License-Identifier: MPL-2.0

"""The version of a release is the same in the package, in its changelog and in the commands of its README."""

from pathlib import Path

import neurotrader as nt

ROOT = Path(__file__).parent.parent


def test_the_documents_name_the_version_of_this_release() -> None:
    assert f"\n## {nt.__version__}\n" in (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    assert f'neurotrader-sdk-python@v{nt.__version__}"' in (ROOT / "README.md").read_text(encoding="utf-8")
