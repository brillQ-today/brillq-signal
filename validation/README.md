# Measured on other people's data

The spans, the checker and the conventions come from the projects named below. brillQ ran the measurement. `run.py` repeats it.

## What was asked

1. How many of the problems that OpenTelemetry's own checker finds does `brillq-signal check` find too, among the attributes that are missing and among the data that is wrong?
2. How many of the problems that brillQ Signal reports hold?
3. Does the same hold for the version of the conventions that is being prepared?
4. Does its reader of OTLP JSON take and refuse what protobuf asks of a parser?

## Whose data and tools

| Source | What it is | Version | Licence |
|---|---|---|---|
| [OpenTelemetry's instrumentations for GenAI](https://github.com/open-telemetry/opentelemetry-python-genai) | spans of 16 packages | commit `45f250e` | Apache 2.0 |
| [OpenLLMetry](https://github.com/traceloop/openllmetry) | spans of 24 packages | commit `a998208` | Apache 2.0 |
| [Logfire](https://github.com/pydantic/logfire) | spans of 11 integrations | commit `7ae06b6` | MIT |
| [Pydantic AI](https://github.com/pydantic/pydantic-ai) | spans of the framework itself | commit `c7a768c` | MIT |
| [Semantic conventions for GenAI](https://github.com/open-telemetry/semantic-conventions-genai) | the registry and the documents that both tools follow | release v0.1.0, and v0.2.0-unreleased as of 29 December 2026, commit `753c589` | Apache 2.0 |
| [weaver](https://github.com/open-telemetry/weaver) | OpenTelemetry's checker, `weaver registry live-check` | v0.28.0 for the release, v0.30.0 for the coming version | Apache 2.0 |
| [Conformance project of OpenTelemetry](https://github.com/open-telemetry/semantic-conventions-conformance) | the rules for GenAI spans that the checker runs | commits `00c0e86` and `782d26b` | Apache 2.0 |
| [Conformance tests of protobuf](https://github.com/protocolbuffers/protobuf/tree/main/conformance) | what a parser of its JSON form has to take and to refuse | commit `57aab01` | BSD 3-Clause |

`spans.jsonl.xz` holds texts from the test suites of the first four projects, under the licences of these projects. Copyright The OpenTelemetry Authors, Traceloop and Pydantic Services Inc.

## How it was measured

- **Spans.** The test suites of these projects run their instrumentations against recorded answers of real providers and against stand-ins. A pytest plugin, `record_spans.py`, wrote down every span as the instrumentation hands it over: 13,146 spans, 8,537 of them different, in `spans.jsonl.xz`. What the suites expect of the spans was not used.
- **Two halves.** Within each project a hash of the package name splits the packages. One half served to find mistakes in the library. Every figure below is from the other half, 25 packages with 6,937 spans, on which the finished library was measured.
- **Two versions of the conventions.** `tools/build_conventions.py` turns the files of each version into the data that brillQ Signal goes by. For the release these are the data that the package carries; otherwise `run.py` stops. The rules are the same for both versions, only the data differ.
- **Checker.** It runs as the conformance project sets it up, in the versions that each version of the conventions names.
- **One problem** is a combination of package, operation, kind and attribute, such as "OpenAI, chat, missing attribute, `server.address`". A suite repeats the same span many times, but whoever maintains the instrumentation has one thing to correct. brillQ Signal has found a problem when it reports it on every span on which the checker does.
- **One kind of problem** is the same kind and attribute, in however many packages and operations. One rule can find the same thing in ten packages, so the kinds are counted as well as the problems.
- **Missing and wrong** are counted apart. Missing is an attribute that the conventions ask for. Wrong is what is there and breaks a rule: a name, a type, a value, a content, or the name, kind or status of the span.
- **A reported problem holds** when the checker reports it too, or when the conventions themselves ask for it. `documents.py` reads the requirement level and the condition from the tables of their documents and the notes below them, and validates recorded content with the package `jsonschema`. "If available" and "if specified" cannot be read from a span, so such a problem stays open. Among the spans with the same problem the worst verdict counts.
- Question 1 counts findings of every level, question 2 errors and warnings. Attributes outside GenAI are left out.
- **The format.** `wire.py` takes the values from the tests that protobuf has for its own parsers and puts each into the field of a span that has the same type. Maps, times and other types that OTLP does not use are left out, and so are values that OTLP or a wider field decides otherwise.
- Ranges in brackets are 95% Wilson intervals.

## Results

### The release, v0.1.0

- brillQ Signal finds **431 of the 443 problems** that the checker reports, 97.3% (95.3-98.4). In 16 of the 25 packages it finds all of them.
  - **Missing:** 157 of 165 attributes, 95.2% (90.7-97.5).
  - **Wrong:** 274 of 278, 98.6% (96.4-99.4).
  - The documents bear out **none of the other twelve**: five are against them, and for seven the span does not tell. [What it misses](#what-it-misses) names them.
- Of its own 308 errors and warnings **302 hold**, 98.1% (95.8-99.1). Six stay open, and none contradicts the documents.
- **By kinds:** the 443 problems are 110 kinds of problems, and 106 of them are found wherever the checker reports them. The own 308 are 36 kinds: 26 that the checker reports too, 8 that only the documents bear out, and 2 that stay open.

| Kind of problem | Reported by the checker, and found | Reported by brillQ Signal | The checker agrees | Only the documents ask for it | Open |
|---|---:|---:|---:|---:|---:|
| **Missing:** attribute that the conventions ask for | 157 of 165 | 228 | 157 | 67 | 4 |
| **Wrong:** unknown or deprecated name of an attribute | 210 of 210 | 37 | 37 | 0 | 0 |
| value outside the list | 36 of 36 | 5 | 5 | 0 | 0 |
| name of the span | 17 of 21 | 17 | 17 | 0 | 0 |
| content that breaks its JSON schema | 6 of 6 | 6 | 6 | 0 | 0 |
| type of the value | 5 of 5 | 5 | 5 | 0 | 0 |
| kind of the span | 0 of 0 | 5 | 0 | 5 | 0 |
| number that cannot be true or contradicts another | 0 of 0 | 5 | 0 | 3 | 2 |
| **all** | **431 of 443** | **308** | **227** | **75** | **6** |

### The coming version, v0.2.0-unreleased

- brillQ Signal finds **467 of the 482 problems** that the checker reports, 96.9% (94.9-98.1), and 304 of its own 310 errors and warnings hold, 98.1% (95.8-99.1). Nothing in this version stayed unread.
- **By kinds:** 108 of 115 are found wherever the checker reports them. The own 310 are 37 kinds: 29 that the checker reports too, 7 that only the documents bear out, and 1 that stays open.

| Kind of problem | Reported by the checker, and found | Reported by brillQ Signal | The checker agrees | Only the documents ask for it | Open |
|---|---:|---:|---:|---:|---:|
| **Missing:** attribute that the conventions ask for | 204 of 212 | 230 | 204 | 22 | 4 |
| **Wrong:** unknown or deprecated name of an attribute | 198 of 198 | 35 | 35 | 0 | 0 |
| value outside the list | 35 of 40 | 5 | 5 | 0 | 0 |
| name of the span | 17 of 17 | 17 | 17 | 0 | 0 |
| content that breaks its JSON schema | 3 of 3 | 8 | 3 | 5 | 0 |
| type of the value | 5 of 7 | 5 | 5 | 0 | 0 |
| kind of the span | 5 of 5 | 5 | 5 | 0 | 0 |
| number that cannot be true or contradicts another | 0 of 0 | 5 | 0 | 3 | 2 |
| **all** | **467 of 482** | **310** | **274** | **30** | **6** |

[Every week](https://github.com/brillQ-today/brillq-signal/actions/workflows/conventions.yml) GitHub repeats this with the last release and the coming version of that day. [Its page](https://github.com/brillQ-today/brillq-signal/tree/conventions) shows the figures, what the two versions ask differently, and the data of both for checks of your own.

### The format, OTLP JSON

Of 164 values from protobuf's tests, 60 to take and 104 to refuse, brillQ Signal decides **all 164** as the tests ask. The official parser for Python decides 142, 86.6% (80.5-91.0): it takes `true` for a number and for an enum, `inf`, `NAN` and digits of other scripts. The reader was written with these tests at hand. So this says that it keeps to the format, not how it would do on tests that nobody had seen.

### More about the figures

- **Complete is not correct.** On 1,441 of the 10,658 GenAI spans of all packages nothing is missing. 48 of these are wrong all the same by v0.1.0, mostly because a tool span has another name than the conventions ask for, and 193 by the coming version, which gives the result of a tool a schema. That is why there are two scores.
- **Notes are not errors.** An instrumentation may add names and values of its own. brillQ Signal lists them as notes, and warns only when a name is deprecated or looks like a spelling mistake. That is why it finds 210 names and warns about 37.
- **Beyond the checker.** The 75 problems that only the documents bear out are 13 kinds, repeated in many packages. The checker knows nothing of a missing `openai.api.type` (16), `gen_ai.operation.name` (10), `server.port` (9) and `gen_ai.response.time_to_first_chunk` (3), of a wrong kind of the span (5) and of totals that are smaller than one of their parts (3). One is a missing `gen_ai.request.model`, which OpenAI requires. The other 28 are attributes that the checker asks of a call of a model and not of an agent, such as the token counts.
- **Numbers that cannot be true.** Each of these findings was looked at, in both halves. OpenLLMetry's package for Bedrock records 4 input tokens of which 18,131 come from the cache, because the provider counts the two apart; whoever adds up the input tokens misses nearly all of them. The others come from made-up numbers in tests: a total of 0 with 12 to 90 tokens in one of its parts, or 11 text tokens of which 55 come from the cache (24 spans of the package for Google GenAI), and a top-p of 2, 10 or more than 10³⁰⁸ (8 spans). On 19 spans of the package for OpenAI, `fetch_response` counts tokens a second time. v0.1.0 does not want that, and the coming version does, so by that one nothing is said.
- **For comparison:** whoever compares only the names of attributes with the list finds 210 of the 443 problems, 47.4% (42.8-52.1), which is 75.5% (70.2-80.2) of the wrong data and none of the missing.
- **Recorded twice.** `record.py` recorded the spans again in fresh environments, and the comparison came out the same.
- **Time.** brillQ Signal reads and checks the 8,537 different spans in two to four seconds. The checker takes about two minutes.

## What it misses

- **Seven attributes for what a request may leave out.** `gen_ai.request.encoding_formats` (six times) holds the formats that an embeddings request names, "if specified", and `gen_ai.retrieval.top_k` (once) how many documents a search "was asked to return". The checker wants both on every such span. brillQ Signal does not ask for them, because the span of a request that names none is complete without.
- **One failed span without `error.type`.** It carries nothing but the name of the agent it belongs to. brillQ Signal takes such a span for one of the application and does not judge it.
- **Four names of spans**, which are right by the documents of v0.1.0. For `invoke_workflow` they ask for the operation and `gen_ai.agent.name`; the checker wants `gen_ai.workflow.name`, which the conventions do not have. For an agent with an empty name it wants a space after `invoke_agent`.
- **Values under outdated names.** The checker of the coming version also objects to the type or the value of attributes that are outdated, such as `gen_ai.system`, seven times. brillQ Signal names the attribute that takes their place and the form that the value has there, and counts one problem, not two.
- **Events, metrics and attributes outside GenAI.** The checker judges them, brillQ Signal does not.

## Limits of the measurement

- **One registry for both.** The data that brillQ Signal carries is generated from the registry that the checker reads. The figures say that the rules are applied rightly, not that the registry is right.
- **Spans of tests.** Many come from the test of a single function and lack what the same instrumentation records in an application. The figures judge the two tools, not the instrumentations.
- **Kind of the span.** For v0.1.0 the rule of the checker never reports anything, because its condition compares the operation with the wrong values. The documents decided these five problems alone. The checker of the coming version reports them.
- **What was known beforehand.** The findings of the checker for one package of this half, OpenLLMetry for OpenAI, were seen while it was set up. How the documents are read was written down when the problems were known; `run.py --sample 15` shows random ones with the verdict. After a look at the contradicting numbers of this half, the advice for them got other words and they became one finding for each total. No figure depends on that.
- **Nobody else judges the limits of a number.** The checker has no rules for them, and the documents do not say that top-p ends at 1. Such problems count as open, although the quantity leaves no doubt.
- **Two departures from the plan.** Logfire announces a span with a copy when it starts; these copies are left out. Unknown and deprecated names count as one kind, because the checker reports some deprecated names as unknown.
- **A moving target.** The coming version is a state of work. Its figures stand for the day that is named above, and the weekly page has those of today.

## Repeat it

```bash
pip install -e . -r validation/requirements.txt    # Python 3.13, on Linux or macOS
python validation/run.py                # measures and writes results.json
python validation/run.py --check        # exit code 1 when a figure differs from results.json
python validation/run.py --sample 15    # also shows random problems that only brillQ Signal reports
python validation/newest.py FOLDER      # the last release and the coming version of today, as every week on GitHub
python validation/record.py FILE        # records the spans again; needs git, uv and 12 GB
```

The first run downloads about 40 MB. A run takes two to three minutes.
