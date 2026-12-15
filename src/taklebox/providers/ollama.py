"""Initial Ollama adapter, restricted to operator-configured loopback endpoints."""

import asyncio
import re
from urllib.parse import urlsplit

import httpx
from ollama import AsyncClient, ChatResponse, ResponseError, Tool
from ollama import Message as OllamaMessage

from taklebox.config import InferenceConfig
from taklebox.core.contracts import (
    FailureKind,
    FinishReason,
    InferenceRequest,
    InferenceResult,
    JsonObject,
    OperationContext,
    ProjectedTool,
    ProviderCapabilities,
    ProviderInputAccounting,
    Role,
    TokenUsage,
    ToolProposal,
)


class ProviderFailure(RuntimeError):
    """Sanitized capability or generation failure."""

    def __init__(self, kind: FailureKind) -> None:
        self.kind = kind
        super().__init__(kind.value)


def _project(tool: ProjectedTool) -> Tool:
    if re.fullmatch(r"[A-Za-z0-9_-]{1,64}", tool.alias) is None:
        raise ProviderFailure(FailureKind.UNSUPPORTED)
    schema = tool.schema.to_mapping()
    properties = schema.get("properties")
    required = schema.get("required", [])
    if (
        set(schema) - {"type", "properties", "required"}
        or schema.get("type") != "object"
        or not isinstance(properties, dict)
        or not isinstance(required, list)
    ):
        raise ProviderFailure(FailureKind.UNSUPPORTED)
    seen: set[str] = set()
    for name in required:
        if not isinstance(name, str) or name not in properties or name in seen:
            raise ProviderFailure(FailureKind.UNSUPPORTED)
        seen.add(name)
    for prop in properties.values():
        if not isinstance(prop, dict) or set(prop) - {"type", "description"}:
            raise ProviderFailure(FailureKind.UNSUPPORTED)
        kind = prop.get("type")
        if kind not in ("string", "integer", "number", "boolean"):
            raise ProviderFailure(FailureKind.UNSUPPORTED)
        if "description" in prop and not isinstance(prop["description"], str):
            raise ProviderFailure(FailureKind.UNSUPPORTED)
    return Tool.model_validate(
        {
            "type": "function",
            "function": {
                "name": tool.alias,
                "description": tool.description,
                "parameters": schema,
            },
        }
    )


def _messages(request: InferenceRequest) -> list[OllamaMessage]:
    result: list[OllamaMessage] = []
    aliases: dict[str, str] = {}
    for message in request.messages:
        record: dict[str, object] = {"role": message.role.value, "content": message.text}
        if message.proposals:
            calls: list[dict[str, object]] = []
            for proposal in message.proposals:
                aliases[proposal.call_id] = proposal.alias
                calls.append(
                    {
                        "function": {
                            "name": proposal.alias,
                            "arguments": proposal.arguments.to_mapping(),
                        }
                    }
                )
            record["tool_calls"] = calls
        if message.role == Role.TOOL:
            if message.tool_call_id is None or message.tool_call_id not in aliases:
                raise ProviderFailure(FailureKind.MALFORMED)
            record["tool_name"] = aliases[message.tool_call_id]
        result.append(OllamaMessage.model_validate(record))
    return result


def _normalize(request: InferenceRequest, response: ChatResponse, budget: int) -> InferenceResult:
    if response.done is not True or response.message.role != "assistant":
        raise ProviderFailure(FailureKind.MALFORMED)
    usage = TokenUsage(response.prompt_eval_count, response.eval_count)
    text = response.message.content or ""
    if response.done_reason == "length" or (
        usage.output_tokens is not None and usage.output_tokens > budget
    ):
        return InferenceResult(request.context, FinishReason.LENGTH, text, usage=usage)
    if response.done_reason not in ("stop", "tool_calls"):
        raise ProviderFailure(FailureKind.MALFORMED)
    proposals: list[ToolProposal] = []
    allowed = {tool.alias for tool in request.tools}
    previous = {proposal.call_id for message in request.messages for proposal in message.proposals}
    for index, call in enumerate(response.message.tool_calls or ()):
        alias = call.function.name
        call_id = f"{request.context.correlation_id}:{index}"
        if alias not in allowed or call_id in previous:
            raise ProviderFailure(FailureKind.MALFORMED)
        proposals.append(
            ToolProposal(call_id, alias, JsonObject.from_mapping(dict(call.function.arguments)))
        )
    if response.done_reason == "tool_calls" and not proposals:
        raise ProviderFailure(FailureKind.MALFORMED)
    finish = FinishReason.TOOL_CALLS if proposals else FinishReason.STOP
    return InferenceResult(request.context, finish, text, tuple(proposals), usage)


class OllamaProvider:
    """One configured model; proposals only. Mock transport is for trusted tests."""

    def __init__(
        self,
        config: InferenceConfig,
        *,
        max_tokens: int = 1024,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        parsed = urlsplit(config.endpoint)
        if (
            config.provider != "ollama"
            or parsed.hostname not in ("127.0.0.1", "::1")
            or parsed.scheme not in ("http", "https")
            or parsed.path not in ("", "/")
            or parsed.username is not None
            or parsed.password is not None
            or "?" in config.endpoint
            or "#" in config.endpoint
            or any(char.isspace() for char in config.endpoint)
            or "\\" in config.endpoint
            or parsed.port == 0
        ):
            raise ValueError("M1 Ollama requires a literal loopback origin")
        if not config.model.strip() or config.model.endswith((":cloud", "-cloud")):
            raise ValueError("M1 Ollama requires a locally configured model")
        if not 1 <= max_tokens <= 32768:
            raise ValueError("invalid generation token ceiling")
        parameters = dict(config.parameters)
        if set(parameters) - {"num_ctx", "temperature", "top_p", "repeat_penalty"}:
            raise ValueError("unsupported configured Ollama option")
        self._config = config
        self._max_tokens = max_tokens
        self._transport = transport
        self._origin = config.endpoint.rstrip("/")

    async def _guard(self, request: httpx.Request) -> None:
        """Block destination drift and implicit SDK/environment authentication."""
        allowed = {httpx.URL(f"{self._origin}/api/{name}") for name in ("show", "chat")}
        if request.method != "POST" or request.url not in allowed:
            raise ProviderFailure(FailureKind.TRANSPORT)
        for name in ("authorization", "proxy-authorization", "cookie"):
            if name in request.headers:
                del request.headers[name]

    def _client(self) -> AsyncClient:
        return AsyncClient(
            host=self._origin,
            transport=self._transport,
            trust_env=False,
            follow_redirects=False,
            event_hooks={"request": [self._guard]},
        )

    @staticmethod
    def _check_deadline(context: OperationContext) -> None:
        if context.deadline <= asyncio.get_running_loop().time():
            raise ProviderFailure(FailureKind.TIMEOUT)

    async def _capabilities(self, client: AsyncClient) -> ProviderCapabilities:
        response = await client.show(self._config.model)
        # Missing capability metadata is not evidence of tool support.
        tools = "tools" in (response.capabilities or ())
        context_size = dict(self._config.parameters).get("num_ctx")
        return ProviderCapabilities(tools, context_size if isinstance(context_size, int) else None)

    async def capabilities(self, context: OperationContext) -> ProviderCapabilities:
        self._check_deadline(context)
        try:
            async with asyncio.timeout_at(context.deadline), self._client() as client:
                return await self._capabilities(client)
        except (TimeoutError, httpx.TimeoutException):
            raise ProviderFailure(FailureKind.TIMEOUT) from None
        except (ResponseError, httpx.HTTPError, ConnectionError):
            raise ProviderFailure(FailureKind.TRANSPORT) from None
        except (ValueError, TypeError):
            raise ProviderFailure(FailureKind.MALFORMED) from None

    async def account_input(self, request: InferenceRequest) -> ProviderInputAccounting | None:
        """No verified tokenizer/template bound or effective window in this adapter yet."""
        self._check_deadline(request.context)
        return None

    async def generate(self, request: InferenceRequest) -> InferenceResult:
        context = request.context
        try:
            self._check_deadline(context)
            if request.options.to_mapping():
                raise ProviderFailure(FailureKind.UNSUPPORTED)
            tools = [_project(tool) for tool in request.tools]
            messages = _messages(request)
            budget = min(request.token_budget, self._max_tokens)
            options = dict(self._config.parameters)
            options["num_predict"] = budget
            async with asyncio.timeout_at(context.deadline), self._client() as client:
                if tools and not (await self._capabilities(client)).tool_calling:
                    raise ProviderFailure(FailureKind.UNSUPPORTED)
                response = await client.chat(
                    model=self._config.model,
                    messages=messages,
                    tools=tools,
                    options=options,
                    stream=False,
                )
                return _normalize(request, response, budget)
        except ProviderFailure as exc:
            failure = exc.kind
        except (TimeoutError, httpx.TimeoutException):
            failure = FailureKind.TIMEOUT
        except (ResponseError, httpx.HTTPError, ConnectionError):
            failure = FailureKind.TRANSPORT
        except (ValueError, TypeError, OverflowError):
            failure = FailureKind.MALFORMED
        return InferenceResult(context, FinishReason.ERROR, failure=failure)
