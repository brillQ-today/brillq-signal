"""A provider on this machine, for tests with real frameworks: it speaks as OpenAI and Google do. To the first request of
a conversation it answers with a call of the tool, and once the result of the tool is there with a text."""

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

TEXT, ARGUMENTS = "It was sent yesterday.", {"number": 17}


def responses(asked):
    """OpenAI's Responses API."""
    done = any(isinstance(item, dict) and item.get("type") == "function_call_output" for item in asked["input"])
    text = {"type": "message", "id": "msg_1", "status": "completed", "role": "assistant", "content": [{"type": "output_text", "text": TEXT, "annotations": []}]}
    call = {"type": "function_call", "id": "fc_1", "call_id": "call_1", "status": "completed", "name": "lookup_order", "arguments": json.dumps(ARGUMENTS)}
    usage = {"input_tokens": 120, "input_tokens_details": {"cached_tokens": 20, "cache_write_tokens": 0}, "output_tokens": 30,
             "output_tokens_details": {"reasoning_tokens": 10}, "total_tokens": 150}
    return {"id": "resp_1", "object": "response", "created_at": 1767225600, "status": "completed", "model": asked["model"], "output": [text if done else call],
            "parallel_tool_calls": True, "tool_choice": "auto", "tools": asked["tools"], "usage": usage}


def chat_completions(asked):
    """OpenAI's Chat Completions API: one answer, or the events of a stream."""
    done = any(message["role"] == "tool" for message in asked["messages"])
    call = {"index": 0, "id": "call_1", "type": "function", "function": {"name": "lookup_order", "arguments": json.dumps(ARGUMENTS)}}
    message = {"role": "assistant", "content": TEXT} if done else {"role": "assistant", "content": None, "tool_calls": [call]}
    reason = "stop" if done else "tool_calls"
    usage = {"prompt_tokens": 120, "completion_tokens": 30, "total_tokens": 150, "prompt_tokens_details": {"cached_tokens": 20},
             "completion_tokens_details": {"reasoning_tokens": 10}}
    head = {"id": "chatcmpl_1", "created": 1767225600, "model": asked["model"]}
    if not asked.get("stream"):
        return {**head, "object": "chat.completion", "choices": [{"index": 0, "message": message, "finish_reason": reason}], "usage": usage}
    head["object"] = "chat.completion.chunk"
    return [{**head, "choices": [{"index": 0, "delta": message, "finish_reason": None}]},
            {**head, "choices": [{"index": 0, "delta": {}, "finish_reason": reason}]}, {**head, "choices": [], "usage": usage}]


def generate_content(asked):
    """Google's Gemini API."""
    done = any("functionResponse" in part for content in asked["contents"] for part in content["parts"])
    part = {"text": TEXT} if done else {"functionCall": {"name": "lookup_order", "args": ARGUMENTS}}
    usage = {"promptTokenCount": 120, "cachedContentTokenCount": 20, "candidatesTokenCount": 20, "thoughtsTokenCount": 10, "totalTokenCount": 150}
    return {"responseId": "resp_1", "modelVersion": "gemini-3.5-flash", "usageMetadata": usage,
            "candidates": [{"index": 0, "content": {"role": "model", "parts": [part]}, "finishReason": "STOP"}]}


class Provider(BaseHTTPRequestHandler):
    def do_POST(self):
        asked = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        answer = next(speak for path, speak in {"/responses": responses, "/chat/completions": chat_completions, ":generateContent": generate_content}.items()
                      if self.path.endswith(path))(asked)
        streamed = isinstance(answer, list)
        body = "".join(f"data: {json.dumps(part)}\n\n" for part in answer) + "data: [DONE]\n\n" if streamed else json.dumps(answer)
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream" if streamed else "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body.encode())

    def log_message(self, *args):
        """Nothing on the screen."""


def start():
    """The running provider, and the environment in which a program talks to it and to nobody else."""
    server = ThreadingHTTPServer(("127.0.0.1", 0), Provider)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    here, nowhere = f"http://127.0.0.1:{server.server_port}", "http://127.0.0.1:9"
    return server, {
        "OPENAI_BASE_URL": f"{here}/v1", "OPENAI_API_BASE": f"{here}/v1", "OPENAI_API_KEY": "none", "GOOGLE_GEMINI_BASE_URL": here, "GOOGLE_API_KEY": "none",
        "HTTP_PROXY": nowhere, "HTTPS_PROXY": nowhere, "http_proxy": nowhere, "https_proxy": nowhere, "NO_PROXY": "127.0.0.1", "no_proxy": "127.0.0.1",
        "OTEL_PYTHON_OPENAI_AGENTS_DISABLE_TRACE_EXPORT": "true"}
