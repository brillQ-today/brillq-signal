# Security of brillQ Signal

brillQ Signal reads exported traces and, as `Checker`, the spans of a running program. Both can hold whole conversations. A security problem here is recorded content that gets out through a check.

## Report a vulnerability

Please do not open a public issue for it. Write to [hello@brillq.today](mailto:hello@brillq.today?subject=Security%20of%20brillq-signal), or use **Report a vulnerability** on the [security page](https://github.com/brillQ-today/brillq-signal/security) where GitHub shows that button.

A good report names the commit or version you used, the smallest input that shows the problem (made-up data, please), what happens, and what an attacker gains by it.

We aim to answer within five working days, to say whether we can repeat the problem and what happens next. The correction comes with a test that fails without it, and with your name in the changelog if you want it there. The date of publication is agreed with you.

## Versions we look after

The `main` branch and the latest release.

## What counts as a vulnerability

- recorded messages, instructions, tool arguments or tool results that appear in the output, the JSON, a report or the lines that `Checker` writes to a log;
- a trace file that makes the tool read or write any other file than those you named;
- an error in `Checker` that reaches the program it is part of.

In every brillQ library also: a report page that runs a script or loads something, input that reaches the terminal as a control sequence, and a small input that keeps the tool busy without end or fills the memory.

## What it touches

| | |
|---|---|
| Network | none: the traces stay on your computer |
| Files | reads the trace files you name, and the conventions when you name a file of them; writes the report you ask for |
| Programs | none |
| Memory | `Checker` keeps the last 10,000 spans with all their attributes until `clear()`; with `log` or `on_finding` it keeps none |
| Environment | `NO_COLOR`, `FORCE_COLOR`, `CLICOLOR_FORCE` and `TERM` for the colours, `BRILLQ_DEBUG` to show full errors |
| Data run as code | never: no `eval`, `exec` or `pickle` |
| Other packages | none at run time; `brillq_signal.otel` uses the OpenTelemetry SDK |

## Known limits

These follow from how the library works. They are not vulnerabilities, and the [README](README.md) has more of them; ideas for narrowing them are welcome as ordinary [issues](https://github.com/brillQ-today/brillq-signal/issues).

- **Names and numbers are shown.** Span names, attribute names, numbers, and the values of attributes with a fixed list of values (such as the operation) appear in the findings, and the names of models and tools in the repairs. A secret that an application puts into a name appears there too.
- **It reports that content was recorded, and does not remove it.** Removing it is a setting of your instrumentation or exporter.

## Where the code comes from

Install brillQ Signal from [this repository](https://github.com/brillQ-today/brillq-signal). Releases on PyPI are built here, by the [release workflow](.github/workflows/release.yml), and PyPI names this repository as the publisher of each file. A package called `brillq-signal` that does not show this, or that lies in another place, is not ours.
