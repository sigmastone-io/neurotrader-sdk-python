# SPDX-FileCopyrightText: 2026 Sigmastone OÜ
# SPDX-License-Identifier: MPL-2.0

"""The version of a release is the same in the package, in its changelog and in the commands of its README."""

import re
from pathlib import Path

import neurotrader as nt

ROOT = Path(__file__).parent.parent


def test_the_documents_name_the_version_of_this_release() -> None:
    assert f"\n## {nt.__version__}\n" in (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    # PyPI and pip write 0.1.0b6 for 0.1.0-beta.6.
    on_pypi = re.sub(r"-(a|b|rc)[a-z]*\.", r"\1", nt.__version__)
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert f"\npip install neurotrader=={on_pypi}\n" in readme
    assert f'\npip install "neurotrader[websocket]=={on_pypi}"\n' in readme
