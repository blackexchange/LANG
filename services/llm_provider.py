import os
import logging
from langchain_core.language_models.chat_models import BaseChatModel


logger = logging.getLogger(__name__)


PROVIDERS = {
    "openai": {
        "env_key": "OPENAI_API_KEY",
        "default_model": "gpt-4o-mini",
    },
    "gemini": {
        "env_key": "GEMINI_API_KEY",
        "default_model": "gemini-2.0-flash",
    },
    "groq": {
        "env_key": "GROQ_API_KEY",
        "default_model": "llama-3.3-70b-versatile",
    },
}




def _env_float(key: str, default: float) -> float:
    val = os.getenv(key, "").strip()
    return float(val) if val else default




def _env_int(key: str, default: int) -> int:
    val = os.getenv(key, "").strip()
    return int(val) if val else default




def get_model_params() -> dict:
    """Lê os parâmetros do modelo a partir das variáveis de ambiente."""
    return {
        "temperature": _env_float("LLM_TEMPERATURE", 0.7),
        "max_tokens": _env_int("LLM_MAX_TOKENS", 2048),
        "top_p": _env_float("LLM_TOP_P", 1.0),
        "frequency_penalty": _env_float("LLM_FREQUENCY_PENALTY", 0.0),
        "presence_penalty": _env_float("LLM_PRESENCE_PENALTY", 0.0),
        "timeout": _env_int("LLM_TIMEOUT", 60),
    }




def _create_openai(model: str, params: dict) -> BaseChatModel:
    from langchain_openai import ChatOpenAI
    return ChatOpenAI(
        model=model,
        temperature=params["temperature"],
        max_tokens=params["max_tokens"],
        top_p=params["top_p"],
        frequency_penalty=params["frequency_penalty"],
        presence_penalty=params["presence_penalty"],
        request_timeout=params["timeout"],
    )




def _create_gemini(model: str, params: dict) -> BaseChatModel:
    from langchain_google_genai import ChatGoogleGenerativeAI
    return ChatGoogleGenerativeAI(
        model=model,
        temperature=params["temperature"],
        max_output_tokens=params["max_tokens"],
        top_p=params["top_p"],
        request_timeout=params["timeout"],
    )




def _create_groq(model: str, params: dict) -> BaseChatModel:
    from langchain_groq import ChatGroq
    return ChatGroq(
        model=model,
        temperature=params["temperature"],
        max_tokens=params["max_tokens"],
        request_timeout=params["timeout"],
    )




_FACTORIES = {
    "openai": _create_openai,
    "gemini": _create_gemini,
    "groq": _create_groq,
}




def detect_provider() -> str | None:
    """Retorna o primeiro provider que tiver API key preenchida."""
    for name, cfg in PROVIDERS.items():
        key = os.getenv(cfg["env_key"], "").strip()
        if key:
            return name
    return None




def get_llm(
    provider: str | None = None,
    model: str | None = None,
) -> BaseChatModel:
    """
    Cria uma instância do LLM.


    - Se `provider` não for passado, detecta automaticamente pelo .env
    - Se `model` não for passado, usa LLM_MODEL do .env ou o padrão do provider
    """
    provider = provider or detect_provider()
    if not provider:
        raise RuntimeError(
            "Nenhuma API key configurada. "
            "Preencha OPENAI_API_KEY, GEMINI_API_KEY ou GROQ_API_KEY no .env"
        )


    if provider not in _FACTORIES:
        raise ValueError(f"Provider '{provider}' não suportado. Use: {list(PROVIDERS)}")


    model = model or os.getenv("LLM_MODEL", "").strip() or PROVIDERS[provider]["default_model"]
    params = get_model_params()


    logger.info(
        "LLM provider=%s model=%s temp=%.1f max_tokens=%d top_p=%.1f",
        provider, model, params["temperature"], params["max_tokens"], params["top_p"],
    )


    return _FACTORIES[provider](model=model, params=params)




def list_available_providers() -> list[str]:
    """Retorna lista dos providers que possuem API key configurada."""
    return [name for name, cfg in PROVIDERS.items() if os.getenv(cfg["env_key"], "").strip()]
