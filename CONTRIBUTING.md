# Contributing to brillQ Signal

Problems, ideas, measurements and pull requests are welcome, in English or Polish.

## Tell us something

- **Something is wrong?** [Open an issue](https://github.com/brillQ-today/brillq-signal/issues/new/choose) with the smallest example that shows it. A single span in OTLP JSON, with made-up values, is usually enough.
- **A security problem?** Not in an issue, please: [SECURITY.md](SECURITY.md) says how.
- **You measured it on your own data?** There is a form for that. Results that make us look bad are as useful as good ones.
- **A larger change?** Open an issue first, so that we agree on the direction before you spend time on it.

## Good places to start

- **The next release of the conventions**: `tools/build_conventions.py` turns it into the bundled data, and [a weekly page](https://github.com/brillQ-today/brillq-signal/tree/conventions) shows what it asks differently.
- **Traces of an SDK or framework** that are read wrongly, or a finding that is not justified.
- **A mistake in instrumentation** that made a cost report or a dashboard wrong and that a check could have shown.

## Set up

You need Python 3.10 or newer and git.

```bash
git clone https://github.com/brillQ-today/brillq-signal
cd brillq-signal
python -m venv .venv
source .venv/bin/activate                    # on Windows: .venv\Scripts\activate
python -m pip install --upgrade pip          # dependency groups need pip 25.1 or newer
python -m pip install -e . --group dev
```

## Check your change

```bash
python -m pytest                             # about 5 seconds
ruff check .                                 # style
mypy --strict src                            # types
```

```bash
python -m coverage run -m pytest             # lines and branches that no test reaches
python -m coverage combine
python -m coverage report
```

GitHub runs the same checks for every pull request, on Linux with Python 3.10 to 3.15 and on Windows and macOS with Python 3.13, and runs the library [together with the nine others](https://github.com/brillQ-today/brillQ-today/tree/main/integration). The share of lines and branches that the tests run has to stay at 99% or more; the [coverage page](https://github.com/brillQ-today/brillq-signal/tree/coverage) shows every file.

## What we look for

- **A test that fails without your change**, with data that you made up or that may be published.
- **No dependencies.** The library uses the standard library only. Tools for tests and style belong in the `dev` group of `pyproject.toml`.
- **Messages that a person can act on.** Wrong input gets one line that says what to do and exit code 2, not a traceback.
- **Honest figures.** A number in the README comes from a run that others can repeat, and it says on which data.
- **Plain words** in names, messages and documents.

## Where things are

| | |
|---|---|
| [`cli.py`](src/brillq_signal/cli.py) | Command line interface |
| [`content.py`](src/brillq_signal/content.py) | Recorded messages, tool definitions and documents, checked against the JSON schemas of the conventions |
| [`lint.py`](src/brillq_signal/lint.py) | Checking spans against the OpenTelemetry GenAI semantic conventions |
| [`rules.py`](src/brillq_signal/rules.py) | The conventions as data: the bundled release, or another version from a file |
| [`visual.py`](src/brillq_signal/visual.py) | The picture and the report of checked traces: what is missing on each span, and what is there and wrong |
| [`examples/`](examples) | traces to try the tool on; the README shows what it says about them |
| [`tools/`](tools) | how the bundled data is made |
| [`validation/`](validation) | measurements on data made by others |
| [`skills/`](skills) | the skill that teaches coding agents to use the library |
| [`tests/`](tests) | the tests; `test_console.py` and `test_report.py` are the same in every brillQ library |
| `_console.py`, `_stage.py` | terminal output and drawing, the same files in all ten brillQ libraries: please open an issue before you change them |

## Licence of contributions

What you contribute is published under the [Apache License 2.0](LICENSE), like the rest of the project (section 5 of the licence). Please send only work that you may give under it.
