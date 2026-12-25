from pydantic import BaseModel


# Reasoning models can need several minutes for a long answer, such as a full coverage assessment.
REQUEST_TIMEOUT_SECONDS = 600


class LLMResponse(BaseModel):
    content: str
    provider: str
    model: str
    raw_response: dict | list | str | None = None
    json_valid: bool = False
    warning: str = ""


class LLMProviderError(RuntimeError):
    pass


class LLMProvider:
    async def generate(
        self,
        system_prompt: str,
        user_prompt: str,
        json_mode: bool = True,
    ) -> LLMResponse:
        raise NotImplementedError
