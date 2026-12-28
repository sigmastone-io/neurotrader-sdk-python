# Contributing to the Neurotrader SDK for Python

This page says how you can take part in the development of the package `neurotrader`. At present
that means issues. We read every issue, and we do not yet merge pull requests from outside
Sigmastone. The page also records the rules that every change to this repository follows and the
checks that a change must pass, so that a proposal can be exact about what it asks for. The last
section says what belongs in the package and what does not.

## Issues

An issue is the way to propose a change. Open one at
<https://github.com/sigmastone-io/neurotrader-sdk-python/issues> when you find a defect, when the
documentation leaves a question open, or when an algorithm of yours needs something that the
package does not offer.

For a defect, we need enough to see the problem ourselves. Name the commit of the package, the
output of `python --version` and your operating system. Add the smallest algorithm that shows the
problem, and say what you expected and what happened instead. Say also in which form the algorithm
ran, as a program of your own or as a plugin, and name the version of Neurotrader that ran it.

For a proposal, describe the algorithm or the situation that needs the change before you describe
the change itself. The package is the contract between every algorithm in Python and the
application, so we add to it only what an author cannot do without, and the situation is what lets
us judge that.

Do not report a security problem in an issue, because an issue is public before a fix exists.
[SECURITY.md](SECURITY.md) describes how to report one in private. A question about the
application itself goes to support@sigmastone.io.

## Pull requests

We do not merge pull requests from outside Sigmastone at present, because the terms on which we
take code from other authors are not decided yet. If you have found the cause of a defect, or you
know how a change should look, describe it in an issue. We then make the change ourselves and name
the issue in the commit. This section will change when the terms are decided.

## Rules of a change

The rules of this section hold for every change that we make. They will hold for contributions
from outside once pull requests are open.

A change is made on a branch that starts from `dev`, and it reaches `dev` through a pull request.
`dev` is the default branch and the only one that lasts.

The first line of a commit message says what the commit does, as a sentence without a full stop,
for example "Test the rules of an instrument against the cases of every SDK". A message is written
in ASCII. It therefore uses the hyphen and straight quotes, and no typographic dashes. Each commit
has one author and is signed off with `git commit -s`, which adds a `Signed-off-by` line with the
name and the address of the author. A commit carries no `Co-Authored-By` line.

Every source file starts with two SPDX lines, which name Sigmastone OÜ as the holder of the
copyright and MPL-2.0 as the licence. A new file gets the same two lines.

## Checks

A change must pass the tests, the type check and the two checks of ruff. The following commands
set up an environment and run them. Run them in the folder of the repository, because ruff sorts
the imports of the tests differently when it is started somewhere else.

```
python -m venv .venv
.venv/bin/python -m pip install --upgrade pip
.venv/bin/python -m pip install -e . --group dev
.venv/bin/python -m pytest
.venv/bin/python -m mypy
.venv/bin/python -m ruff check .
.venv/bin/python -m ruff format --check .
```

On Windows, the interpreter of the environment is `.venv\Scripts\python`. The second command is
needed because the option `--group` exists since pip 25.1, and a new environment can hold an older
pip. `ruff format .` without `--check` rewrites the files.

The workflow `.github/workflows/ci.yml` runs the tests with Python 3.11, 3.12, 3.13 and 3.14, and
the other checks with Python 3.11.

The folder `tests/frames/` holds payloads of the plugin boundary that were recorded by the Rust
SDK, [neurotrader-sdk](https://github.com/sigmastone-io/neurotrader-sdk). The files are copies and
are never edited here. A change to a record starts in the Rust SDK, and the files are then copied
again. The same holds for `tests/frames/rules.json`, which a script of the Rust SDK writes.

## Versions and the changelog

The README describes what a version of the package means, in the section
[Versions](README.md#versions). The version is `__version__` in `src/neurotrader/__init__.py`. The
first change after a release raises it to the version of the next release of Neurotrader.

A change that an author of an algorithm can notice has a line in [CHANGELOG.md](CHANGELOG.md), in
the same commit. A change that can break an algorithm is listed there under "Breaking".

## Code style

The sources are formatted by ruff, with lines of up to 120 columns, and they pass mypy in its
strict mode. The settings of both are in `pyproject.toml`.

One rule has a test of its own. An amount is a `decimal.Decimal`, and the sources never call
`Decimal(x)` with a `float`, because the result has the binary error of the float in it. The two
conversions of the package are `from_f64` and `to_f64`. A test in `tests/test_amounts.py` searches
the sources and the examples for such a call.

## Scope

The package holds what the author of an algorithm needs, and nothing of the application. It has no
required dependency, so that an algorithm runs wherever Python 3.11 runs. A proposal that makes
another package necessary will be declined. An optional dependency, as `websockets` is for the
faster transport, is possible when the package still works without it.

The three SDKs of Neurotrader, for Rust, Python and C++, answer the same question with the same
result. The operations on the rules of an instrument have the same names and the same definitions
in all of them, and the recorded files of `tests/frames/` hold them to that. A proposal that
changes the result of such an operation is a proposal for all three SDKs and belongs in an issue
of the Rust SDK.

The file `src/neurotrader/plugin.py` is called by Neurotrader itself, and `session.py` and
`server.py` speak the protocol that Neurotrader speaks. A change to the methods, the return codes
or the messages there has to be made in Neurotrader at the same time, so it is made only together
with a release of Neurotrader.
