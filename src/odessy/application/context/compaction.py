"""Single-provider text completion for the desktop compaction preview."""
from dataclasses import replace

from odessy.models.cloud_model import CloudModel
from odessy.models.failover import FailoverModel
from odessy.models.ollama_chat import OllamaChatModel
from odessy.models.ollama_model import OllamaModel, _request_ollama_chat

from .service import DEFAULT_BUDGET, SEMANTIC_TIMEOUT


def primary_model(model):
    return model.primary if isinstance(model, FailoverModel) else model


def text_completion(model):
    model = primary_model(model)
    if isinstance(model, CloudModel):
        isolated = replace(model, retries=0, prompt_cache=False, conversation_context=(),
                           timeout=min(model.timeout, int(SEMANTIC_TIMEOUT)),
                           max_tokens=min(model.max_tokens, 1536),
                           openai_max_tokens=min(model.openai_max_tokens or 1536, 1536))
        return isolated.complete_text
    if isinstance(model, (OllamaModel, OllamaChatModel)):
        isolated = replace(model, timeout=min(model.timeout, int(SEMANTIC_TIMEOUT)),
                           call_timeout=min(model.call_timeout, SEMANTIC_TIMEOUT),
                           num_predict=min(model.num_predict, 1536), conversation_context=())

        def complete(prompt):
            reply = _request_ollama_chat(isolated, [{'role': 'user', 'content': prompt}])
            message = reply['message']
            return '' if message.get('tool_calls') else message.get('content', '')

        return complete
    return None


def input_budget(model, configured_window=0):
    model = primary_model(model)
    budget = DEFAULT_BUDGET // 3
    if configured_window:
        budget = min(budget, configured_window)
    if isinstance(model, (OllamaModel, OllamaChatModel)):
        budget = min(budget, model.num_ctx - model.num_predict)
    return max(128, budget)
