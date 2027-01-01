"""OpenTelemetry's own checker for a version of the conventions, set up as its project sets it up.

`weaver registry live-check` compares spans with the registry of the conventions. The conformance project of
OpenTelemetry adds policies for GenAI: names and kinds of spans, expected attributes, errors and content. Which weaver
and which state of that project belong to a version stands in its file versions.env.
"""

from __future__ import annotations

import base64
import contextlib
import hashlib
import io
import json
import platform
import re
import runpy
import shutil
import socket
import subprocess
import tarfile
import threading
import time
import urllib.request
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import grpc
from google.protobuf import json_format
from opentelemetry.proto.collector.trace.v1 import trace_service_pb2
from opentelemetry.proto.collector.trace.v1.trace_service_pb2_grpc import TraceServiceStub

GITHUB = "https://github.com/open-telemetry"
SYSTEMS = {("Linux", "x86_64"): "x86_64-unknown-linux-gnu", ("Linux", "aarch64"): "aarch64-unknown-linux-gnu",
           ("Darwin", "x86_64"): "x86_64-apple-darwin", ("Darwin", "arm64"): "aarch64-apple-darwin"}
# What was measured with. The checksum of any other weaver is taken from its release.
SHA256 = {
    ("v0.28.0", "x86_64-unknown-linux-gnu"): "9878e2d56ad82ae441b0b527377a4f6001ae19f4af362fb0a4d951884f59ab61",
    ("v0.28.0", "aarch64-unknown-linux-gnu"): "dab3251667c64e7bf5e20f294667a5ac9c041ee21212f8390e6affe70c487ddc",
    ("v0.28.0", "x86_64-apple-darwin"): "40dd65d72b43bc97041b849203e450b322cd786629af8f926cfd2d05798d9ca4",
    ("v0.28.0", "aarch64-apple-darwin"): "b334b37372325f77374b461fd6a11d38bc050122832eb83a9732fcd6831a5ab1",
    ("v0.30.0", "x86_64-unknown-linux-gnu"): "2df1261d2418029ca881d90eb1409a1d187d0f807b0b5f2ca8569c7ff5eb7791",
    ("v0.30.0", "aarch64-unknown-linux-gnu"): "b5605ed8c6b63f4c8511e9b203f29fd4f04ba9bbf6420b45da4081a563685add",
    ("v0.30.0", "x86_64-apple-darwin"): "0529213781766a6dfe14e904e1a260a555b7bf3010ac7636ea05c3503e3d2c7a",
    ("v0.30.0", "aarch64-apple-darwin"): "2b9bd11dcaba8c77ad5d1d03cfdc6ff65ca0c86f2cc8d6ae113d457dae9df8a8",
}
# The kind of problem that each finding of the checker is. Its "missing_attribute" is a name that the registry lacks.
KINDS = {"missing_attribute": "name of an attribute", "deprecated": "name of an attribute", "type_mismatch": "type",
         "undefined_enum_variant": "value", "genai_operation_name_unknown": "value", "genai_expected_attribute_missing": "missing attribute",
         "error_type_missing_on_error": "missing attribute", "genai_span_name_format": "name of the span",
         "genai_span_kind_unexpected": "kind of the span", "error_type_without_error_status": "status of the span",
         "span_status_ok_set_by_instrumentation": "status of the span", "genai_content_schema": "content"}
# What a finding about the whole span is about, where the finding itself does not say it.
ABOUT = {"genai_operation_name_unknown": "gen_ai.operation.name", "error_type_missing_on_error": "error.type"}
# No problems: one holds for every GenAI attribute, the other for every attribute that the general conventions define.
REMARKS = {"not_stable", "unexpected_attribute"}

Problems = dict[tuple[str, str], str]  # kind and attribute, with the message
_STARTING = threading.Lock()  # so that two checkers never take the same port


# Commits of semantic-conventions-genai.
RELEASE = "d0e74ba6c48bcc4ded473b1828a8212f06b23753"  # v0.1.0
COMING = "753c589d59b8e5d3224059f5579ed4d460d3da5d"  # what is being prepared after it, as of 29 December 2026


def _download(address: str) -> bytes:
    for attempt in range(4):
        try:
            with urllib.request.urlopen(address, timeout=120) as answer:
                data: bytes = answer.read()
                return data
        except OSError:
            if attempt == 3:
                raise
            time.sleep(2 ** (attempt + 1))
    raise AssertionError


def _unpack(data: bytes, target: Path) -> Path:
    """The only folder of an archive, as target."""
    part = target.with_suffix(".part")
    shutil.rmtree(part, ignore_errors=True)
    with tarfile.open(fileobj=io.BytesIO(data)) as archive:
        archive.extractall(part, filter="data")
    [inner] = part.iterdir()
    inner.rename(target)
    part.rmdir()
    return target


def _source(name: str, commit: str, cache: Path) -> Path:
    """A project of OpenTelemetry at a commit."""
    folder = cache / f"{name}-{commit[:12]}"
    if not folder.exists():
        _unpack(_download(f"https://codeload.github.com/open-telemetry/{name}/tar.gz/{commit}"), folder)
    return folder


def _weaver(version: str, cache: Path) -> Path:
    system = SYSTEMS[platform.system(), platform.machine()]
    folder = cache / f"weaver-{version}"
    if not folder.exists():
        address = f"{GITHUB}/weaver/releases/download/{version}/weaver-{system}.tar.xz"
        data = _download(address)
        digest = SHA256.get((version, system)) or _download(f"{address}.sha256").decode().split()[0]
        if hashlib.sha256(data).hexdigest() != digest:
            raise SystemExit(f"the downloaded weaver {version} is not the one that it should be")
        _unpack(data, folder)
    return folder / "weaver"


class Checker:
    def __init__(self, commit: str, cache: Path) -> None:
        """The checker for the conventions at a commit."""
        cache.mkdir(parents=True, exist_ok=True)
        self.conventions = _source("semantic-conventions-genai", commit, cache)
        named = self.conventions / "versions.env"
        self.date = datetime.fromtimestamp(named.stat().st_mtime, timezone.utc).date().isoformat()  # an archive of GitHub has the time of the commit
        pins = dict(re.findall(r"^(\w+)=(\S+)$", named.read_text(encoding="utf-8"), re.M))
        self.versions = {"semantic-conventions-genai": commit, "weaver": pins["WEAVER_VERSION"],
                         "semantic-conventions-conformance": pins["CONFORMANCE_REF"]}
        self.weaver = _weaver(pins["WEAVER_VERSION"], cache)
        tools = _source("semantic-conventions-conformance", pins["CONFORMANCE_REF"], cache) / "tools"
        self.registry = self.conventions / "model"
        self.policies, self.data = cache / f"policies-{commit[:12]}", cache / f"data-{commit[:12]}"
        for folder in (self.policies, self.data):
            shutil.rmtree(folder, ignore_errors=True)
            folder.mkdir()
        runner, genai = tools / "runner/src/opentelemetry/conformance", tools / "gen-ai/runner/src/genai_conformance"
        for file in [*(runner / "policies").glob("*.rego"), *(genai / "policies").glob("*.rego")]:
            shutil.copy(file, self.policies)
        # The data for the policies, prepared as the conformance project does it.
        made = subprocess.run([self.weaver, "registry", "generate", "--quiet", "--v2", "--registry", self.registry,
                               "--templates", runner / "weaver-templates", "coverage-model", self.data], capture_output=True, text=True, check=False)
        if made.returncode:
            raise SystemExit(f"the checker cannot read the conventions:\n{made.stderr[-2000:]}")
        self.options: list[str] = []
        self.unknown: set[str] = set()  # findings of the checker that are not compared
        types = runpy.run_path(str(genai / "_coverage.py")).get("span_types")
        if types:  # the policies read from the registry which spans there are, and the checker follows its second format
            model = json.loads((self.data / "coverage-model.json").read_text(encoding="utf-8"))
            (self.data / "span-types.json").write_text(json.dumps(types(model).policy), encoding="utf-8")
            self.options = ["--v2", "--search-all-attributes"]
        for file in (self.registry / "gen-ai").glob("*.json"):
            text = file.read_text(encoding="utf-8").replace('"$ref": "http://json-schema.org/draft-07/schema#"', '"type": "object"')
            (self.data / file.name).write_text(text, encoding="utf-8")

    def problems(self, spans: list[dict[str, Any]], namespaces: tuple[str, ...]) -> list[Problems]:
        """What the checker finds on each span. Remarks on attributes outside the namespaces are left out."""
        report = self._report(spans)
        samples = [sample["span"] for sample in report["samples"] if "span" in sample]
        if [sample["name"] for sample in samples] != [span["name"] for span in spans]:
            raise SystemExit("the checker did not answer for every span")
        found = []
        for sample in samples:
            here: Problems = {}
            for advice in self._advice(sample):
                context = advice["context"] if isinstance(advice["context"], dict) else {}
                about = ABOUT.get(advice["id"]) or context.get("missing_attribute", "")
                here.setdefault((KINDS[advice["id"]], about), advice["message"])
            for attribute in sample["attributes"]:
                for advice in self._advice(attribute) if attribute["name"].startswith(namespaces) else ():
                    here.setdefault((KINDS[advice["id"]], attribute["name"]), advice["message"])
            found.append(here)
        return found

    def _advice(self, sample: dict[str, Any]) -> list[dict[str, Any]]:
        every = [advice for advice in (sample.get("live_check_result") or {}).get("all_advice", []) if advice["id"] not in REMARKS]
        self.unknown |= {advice["id"] for advice in every} - KINDS.keys()
        return [advice for advice in every if advice["id"] in KINDS]

    def _start(self) -> tuple[subprocess.Popen[bytes], Callable[..., bytes], int]:
        """The running checker, a function that asks it, and the port that takes spans."""
        ports = []
        with contextlib.ExitStack() as held:
            for _ in range(3):
                listener = held.enter_context(socket.socket())
                listener.bind(("127.0.0.1", 0))
                ports.append(listener.getsockname()[1])
        process = subprocess.Popen(
            [self.weaver, "registry", "live-check", "--inactivity-timeout=600", f"--otlp-grpc-port={ports[0]}", f"--admin-port={ports[1]}",
             "--output=http", "--format=json", "--registry", self.registry, "--advice-policies", self.policies,
             "--advice-data", f"{self.data}/*.json", *([*self.options, f"--otlp-http-port={ports[2]}"] if self.options else [])],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

        def call(path: str, method: str = "GET") -> bytes:
            request = urllib.request.Request(f"http://127.0.0.1:{ports[1]}{path}", method=method, data=b"" if method == "POST" else None)
            with opener.open(request, timeout=900) as answer:
                data: bytes = answer.read()
                return data

        for _ in range(1200):
            with contextlib.suppress(OSError):
                call("/health")
                return process, call, ports[0]
            if process.poll() is not None:
                raise SystemExit("the checker ended early")
            time.sleep(0.1)
        process.kill()
        raise SystemExit("the checker does not answer")

    def _report(self, spans: list[dict[str, Any]]) -> dict[str, Any]:
        """Hands the spans over as an application does, by OTLP."""
        with _STARTING:
            process, call, port = self._start()
        try:
            options = [("grpc.enable_http_proxy", 0), ("grpc.max_send_message_length", -1)]
            with grpc.insecure_channel(f"127.0.0.1:{port}", options=options) as channel:
                send = TraceServiceStub(channel).Export  # type: ignore[no-untyped-call]
                for start in range(0, len(spans), 20):
                    send(_request(spans[start:start + 20]), timeout=600)
            call("/stop", "POST")
            report: dict[str, Any] = json.loads(call("/report"))
            call("/shutdown", "POST")
            process.wait(60)
            return report
        finally:
            if process.poll() is None:
                process.kill()


def _request(spans: list[dict[str, Any]]) -> trace_service_pb2.ExportTraceServiceRequest:
    def raw(span: dict[str, Any]) -> dict[str, Any]:
        return {"traceId": base64.b64encode(b"\1" * 16).decode(), "spanId": base64.b64encode(b"\1" * 8).decode(), "name": span["name"],
                "kind": span["kind"], "status": span["status"], "attributes": span["attributes"],
                "startTimeUnixNano": "1", "endTimeUnixNano": "2"}

    message: trace_service_pb2.ExportTraceServiceRequest = json_format.ParseDict(
        {"resourceSpans": [{"scopeSpans": [{"spans": [raw(span) for span in spans]}]}]}, trace_service_pb2.ExportTraceServiceRequest())
    return message
