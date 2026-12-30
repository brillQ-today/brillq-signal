"""OpenTelemetry's own checker, set up as its project sets it up, with every part pinned.

`weaver registry live-check` compares spans with the registry of the conventions. The conformance project of
OpenTelemetry adds policies for GenAI: names and kinds of spans, expected attributes, errors and content.
"""

from __future__ import annotations

import base64
import contextlib
import hashlib
import io
import json
import platform
import shutil
import socket
import subprocess
import tarfile
import time
import urllib.request
from pathlib import Path
from typing import Any

import grpc
from google.protobuf import json_format
from opentelemetry.proto.collector.trace.v1 import trace_service_pb2
from opentelemetry.proto.collector.trace.v1.trace_service_pb2_grpc import TraceServiceStub

WEAVER = "v0.28.0"
WEAVER_FILES = {
    ("Linux", "x86_64"): ("x86_64-unknown-linux-gnu", "9878e2d56ad82ae441b0b527377a4f6001ae19f4af362fb0a4d951884f59ab61"),
    ("Linux", "aarch64"): ("aarch64-unknown-linux-gnu", "dab3251667c64e7bf5e20f294667a5ac9c041ee21212f8390e6affe70c487ddc"),
    ("Darwin", "x86_64"): ("x86_64-apple-darwin", "40dd65d72b43bc97041b849203e450b322cd786629af8f926cfd2d05798d9ca4"),
    ("Darwin", "arm64"): ("aarch64-apple-darwin", "b334b37372325f77374b461fd6a11d38bc050122832eb83a9732fcd6831a5ab1"),
}
CONVENTIONS = "d0e74ba6c48bcc4ded473b1828a8212f06b23753"  # semantic-conventions-genai, release v0.1.0
CONFORMANCE = "00c0e86daae738ccb8b67e4ab2fac13111ead42e"  # what versions.env of that release names, like the weaver above
# The kind of problem that each finding of the checker is. "not_stable" holds for every GenAI attribute and is no problem.
KINDS = {"missing_attribute": "name of an attribute", "deprecated": "name of an attribute", "type_mismatch": "type",
         "undefined_enum_variant": "value", "genai_operation_name_unknown": "value", "genai_expected_attribute_missing": "missing attribute",
         "genai_span_name_format": "name of the span", "genai_span_kind_unexpected": "kind of the span",
         "error_type_missing_on_error": "error", "error_type_without_error_status": "error",
         "span_status_ok_set_by_instrumentation": "status", "genai_content_schema": "content"}

Problems = dict[tuple[str, str], str]  # kind and attribute, with the message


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


class Checker:
    def __init__(self, cache: Path) -> None:
        cache.mkdir(parents=True, exist_ok=True)
        system, digest = WEAVER_FILES[platform.system(), platform.machine()]
        tool = cache / f"weaver-{WEAVER}"
        if not tool.exists():
            data = _download(f"https://github.com/open-telemetry/weaver/releases/download/{WEAVER}/weaver-{system}.tar.xz")
            if hashlib.sha256(data).hexdigest() != digest:
                raise SystemExit("the downloaded weaver is not the one that was measured with")
            _unpack(data, tool)
        self.weaver = tool / "weaver"
        folders = {}
        for name, commit in (("semantic-conventions-genai", CONVENTIONS), ("semantic-conventions-conformance", CONFORMANCE)):
            folders[name] = cache / f"{name}-{commit[:12]}"
            if not folders[name].exists():
                _unpack(_download(f"https://codeload.github.com/open-telemetry/{name}/tar.gz/{commit}"), folders[name])
        conventions, tools = folders["semantic-conventions-genai"], folders["semantic-conventions-conformance"] / "tools"
        pins = (conventions / "versions.env").read_text(encoding="utf-8")
        if f"WEAVER_VERSION={WEAVER}\n" not in pins or f"CONFORMANCE_REF={CONFORMANCE}\n" not in pins:
            raise SystemExit("the release of the conventions names other versions of the checker")
        self.documents = conventions / "docs/gen-ai"
        self.registry = conventions / "model"
        self.policies, self.data = cache / "policies", cache / "data"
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
            for advice in _advice(sample):
                context = advice["context"] if isinstance(advice["context"], dict) else {}
                about = "gen_ai.operation.name" if advice["id"] == "genai_operation_name_unknown" else context.get("missing_attribute", "")
                here.setdefault((KINDS[advice["id"]], about), advice["message"])
            for attribute in sample["attributes"]:
                for advice in _advice(attribute) if attribute["name"].startswith(namespaces) else ():
                    here.setdefault((KINDS[advice["id"]], attribute["name"]), advice["message"])
            found.append(here)
        return found

    def _report(self, spans: list[dict[str, Any]]) -> dict[str, Any]:
        """Hands the spans over as an application does, by OTLP."""
        ports = []
        with contextlib.ExitStack() as held:
            for _ in range(2):
                listener = held.enter_context(socket.socket())
                listener.bind(("127.0.0.1", 0))
                ports.append(listener.getsockname()[1])
        process = subprocess.Popen(
            [self.weaver, "registry", "live-check", "--inactivity-timeout=600", f"--otlp-grpc-port={ports[0]}", f"--admin-port={ports[1]}",
             "--output=http", "--format=json", "--registry", self.registry, "--advice-policies", self.policies,
             "--advice-data", f"{self.data}/*.json"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

        def call(path: str, method: str = "GET") -> bytes:
            request = urllib.request.Request(f"http://127.0.0.1:{ports[1]}{path}", method=method, data=b"" if method == "POST" else None)
            with opener.open(request, timeout=900) as answer:
                data: bytes = answer.read()
                return data

        try:
            for _ in range(1200):
                with contextlib.suppress(OSError):
                    call("/health")
                    break
                if process.poll() is not None:
                    raise SystemExit("the checker ended early")
                time.sleep(0.1)
            options = [("grpc.enable_http_proxy", 0), ("grpc.max_send_message_length", -1)]
            with grpc.insecure_channel(f"127.0.0.1:{ports[0]}", options=options) as channel:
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


def _advice(sample: dict[str, Any]) -> list[dict[str, Any]]:
    return [advice for advice in (sample.get("live_check_result") or {}).get("all_advice", []) if advice["id"] != "not_stable"]


def _request(spans: list[dict[str, Any]]) -> trace_service_pb2.ExportTraceServiceRequest:
    def raw(span: dict[str, Any]) -> dict[str, Any]:
        return {"traceId": base64.b64encode(b"\1" * 16).decode(), "spanId": base64.b64encode(b"\1" * 8).decode(), "name": span["name"],
                "kind": span["kind"], "status": span["status"], "attributes": span["attributes"],
                "startTimeUnixNano": "1", "endTimeUnixNano": "2"}

    message: trace_service_pb2.ExportTraceServiceRequest = json_format.ParseDict(
        {"resourceSpans": [{"scopeSpans": [{"spans": [raw(span) for span in spans]}]}]}, trace_service_pb2.ExportTraceServiceRequest())
    return message
