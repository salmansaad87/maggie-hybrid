import json
from urllib import parse, request
from urllib.error import HTTPError, URLError


class HostedUnavailable(RuntimeError):
    """A transient hosted-model failure that can fall back to local inference."""


class NoRedirect(request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


class ModelEngine:
    def __init__(self, model, api_url, api_key):
        self.model = model
        self.api_url = api_url
        self.api_key = api_key
        self.online_opener = request.build_opener(NoRedirect())

    @staticmethod
    def validate_url(url):
        parsed = parse.urlsplit(url)
        if parsed.scheme not in ("https", "http") or not parsed.hostname:
            raise ValueError("MAGGIE_API_URL must be an HTTP(S) URL")
        if parsed.username or parsed.password or parsed.query or parsed.fragment:
            raise ValueError("MAGGIE_API_URL cannot include credentials, query, or fragment")
        if parsed.scheme == "http" and parsed.hostname not in ("localhost", "127.0.0.1", "::1"):
            raise ValueError("Use HTTPS for hosted AI endpoints")
        return url

    def hosted(self, messages):
        url = self.validate_url(self.api_url)
        payload = {
            "model": self.model,
            "messages": messages,
            "stream": False,
            "temperature": 0.2,
            "max_tokens": 850,
        }
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = "Bearer " + self.api_key
        req = request.Request(url, data=json.dumps(payload).encode("utf-8"), headers=headers)
        try:
            with self.online_opener.open(req, timeout=90) as response:
                result = json.load(response)
        except HTTPError as error:
            if error.code >= 500:
                raise HostedUnavailable(f"Hosted AI returned HTTP {error.code}") from error
            raise RuntimeError(f"Hosted AI request failed: {error}") from error
        except (URLError, TimeoutError) as error:
            raise HostedUnavailable(f"Hosted AI is unreachable: {error}") from error
        try:
            content = result["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as error:
            raise RuntimeError("Hosted AI returned an unexpected response") from error
        if not isinstance(content, str):
            raise RuntimeError("Hosted AI returned non-text content")
        return content

    def local(self, messages, local_api):
        installed = {
            model.get("name") or model.get("model")
            for model in local_api("/api/tags").get("models", [])
            if not model.get("remote_model") and not model.get("remote_host")
        }
        if self.model not in installed:
            raise RuntimeError(f"Local model {self.model} not installed")
        response = local_api(
            "/api/chat",
            {
                "model": self.model,
                "messages": messages,
                "stream": False,
                "options": {
                    "num_ctx": 4096,
                    "num_predict": 850,
                    "temperature": 0.2,
                    "num_gpu": 0,
                },
            },
        )
        return response["message"]["content"]

    def complete(self, messages, online, local_api, fallback_engine=None):
        if not online:
            return self.local(messages, local_api)
        if not self.api_url:
            raise RuntimeError("Configure a hosted AI endpoint before enabling it.")
        try:
            return self.hosted(messages)
        except HostedUnavailable as error:
            try:
                fallback = fallback_engine or self
                local_answer = fallback.local(messages, local_api)
            except Exception as local_error:
                raise RuntimeError(
                    f"{error}; local fallback is unavailable: {local_error}"
                ) from local_error
            return f"[Hosted AI unavailable; answered locally]\n\n{local_answer}"
