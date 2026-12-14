"""
LLM client for kbox.

Provides a unified interface for LLM completions using LiteLLM,
handling API key configuration and provider-specific setup.
"""

from __future__ import annotations

import logging
import re
from typing import TYPE_CHECKING, Any, Callable, Dict, List, Optional

if TYPE_CHECKING:
    from .config_manager import ConfigManager

# Type alias for LLM completion functions (litellm.completion signature)
CompletionFn = Callable[..., Any]

# Answers "does this model honour a JSON schema in response_format?"
# (litellm.supports_response_schema signature, reduced to the model name)
SchemaSupportFn = Callable[[str], bool]


# A curly double quote standing where JSON needs a straight one: right after
# an opening bracket, comma or colon, or right before a closing one, a comma
# or a colon. Curly quotes inside a value ("Say “Hello”") are left alone.
_CURLY_QUOTE_OPENING = re.compile(r"([\[{,:]\s*)[\u201c\u201d]")
_CURLY_QUOTE_CLOSING = re.compile(r"[\u201c\u201d](\s*[,:}\]])")
_TRAILING_COMMA = re.compile(r",(\s*[}\]])")


def strip_code_fence(content: str) -> str:
    """Return the JSON inside a markdown code block, or the stripped reply if none."""
    content = content.strip()
    if "```json" in content:
        return content.split("```json")[1].split("```")[0].strip()
    if "```" in content:
        return content.split("```")[1].split("```")[0].strip()
    return content


def repair_json(content: str) -> str:
    """
    Fix the slips models make in otherwise good JSON.

    Straightens curly quotes used as string delimiters and drops trailing
    commas. Only meant for use once strict parsing has already failed, so the
    patterns can be loose: at worst they turn one unparseable string into
    another.
    """
    content = _CURLY_QUOTE_OPENING.sub(r'\1"', content)
    content = _CURLY_QUOTE_CLOSING.sub(r'"\1', content)
    return _TRAILING_COMMA.sub(r"\1", content)


def _litellm_supports_response_schema(model: str) -> bool:
    import litellm

    return bool(litellm.supports_response_schema(model=model))


class LLMClient:
    """Client for LLM completions using LiteLLM."""

    def __init__(
        self,
        config_manager: "ConfigManager",
        completion_fn: Optional[CompletionFn] = None,
        schema_support_fn: Optional[SchemaSupportFn] = None,
    ):
        """
        Initialize LLMClient.

        Args:
            config_manager: For accessing LLM configuration (model, api_key, base_url)
            completion_fn: LLM completion function (defaults to litellm.completion)
            schema_support_fn: Answers whether a model honours a JSON schema in
                ``response_format`` (defaults to litellm's model capability map)
        """
        self.config = config_manager
        self.logger = logging.getLogger(__name__)
        self._completion_fn = completion_fn
        self._schema_support_fn = schema_support_fn or _litellm_supports_response_schema

    def is_configured(self) -> bool:
        """Check if LLM is properly configured."""
        model = self.config.get("llm_model")
        if not model:
            return False

        # For non-Ollama models, we need an API key
        if not model.startswith("ollama/"):
            api_key = self.config.get("llm_api_key")
            if not api_key:
                return False

        return True

    def supports_response_schema(self) -> bool:
        """
        Whether the configured model can be held to a JSON schema.

        True means ``response_format={"type": "json_schema", ...}`` is honoured
        (OpenAI structured outputs, and the providers LiteLLM translates it
        for). False for anything LiteLLM does not know about -- a local Ollama
        model, a custom endpoint -- and on any error asking, since the caller
        then just falls back to asking for JSON in the prompt.
        """
        model = self.config.get("llm_model")
        if not model:
            return False
        try:
            return self._schema_support_fn(model)
        except Exception as e:
            self.logger.warning(
                "Could not tell whether %s supports response_schema (%s); "
                "requesting without a JSON schema",
                model,
                e,
            )
            return False

    def completion(
        self,
        messages: List[Dict[str, str]],
        temperature: float,
        max_tokens: int,
        **kwargs: Any,
    ) -> Any:
        """
        Call the LLM for a completion.

        Args:
            messages: List of message dicts with 'role' and 'content' keys
            temperature: Sampling temperature (0.0 = deterministic, higher = more random)
            max_tokens: Maximum tokens in the response
            **kwargs: Additional arguments passed to litellm.completion
                      (e.g., reasoning_effort for reasoning models)

        Returns:
            LiteLLM completion response object

        Raises:
            Exception: If LLM call fails
        """
        # Get LLM config
        model = self.config.get("llm_model")
        api_key = self.config.get("llm_api_key")
        base_url = self.config.get("llm_base_url")

        # Get completion function (use litellm if not injected)
        completion_fn = self._completion_fn
        if completion_fn is None:
            import litellm

            # Configure litellm API keys based on model prefix
            if api_key:
                if model.startswith("claude") or model.startswith("anthropic"):
                    litellm.anthropic_key = api_key
                elif model.startswith("gemini"):
                    # litellm has no module-level `gemini_key` attribute; the key
                    # is passed through completion_kwargs["api_key"] below instead.
                    pass
                else:
                    litellm.openai_key = api_key

            # Drop unsupported params (e.g., reasoning_effort for non-reasoning models)
            litellm.drop_params = True
            completion_fn = litellm.completion

        # Build completion kwargs
        completion_kwargs: Dict[str, Any] = {
            "model": model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
            **kwargs,
        }

        if base_url:
            completion_kwargs["api_base"] = base_url

        if api_key and model.startswith("gemini"):
            completion_kwargs["api_key"] = api_key

        self.logger.debug("Calling LLM: model=%s, temperature=%s", model, temperature)

        return completion_fn(**completion_kwargs)
