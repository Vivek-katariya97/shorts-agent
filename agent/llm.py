"""Gemini free tier with model fallback. Every call is logged, including failures."""
import json
import time

from . import config, db


class LLMError(RuntimeError):
    pass


_client = None
_failed: dict[str, int] = {}  # failures of each model in this run


def client():
    global _client
    if _client is None:
        if not config.GEMINI_API_KEY:
            raise LLMError("GEMINI_API_KEY is missing. Add it to .env (free key: https://aistudio.google.com/apikey).")
        from google import genai
        _client = genai.Client(api_key=config.GEMINI_API_KEY, http_options={"timeout": 120_000})  # milliseconds
    return _client


def ask_json(purpose: str, prompt: str, schema: dict, temperature: float = 0.8) -> dict:
    """Return JSON matching schema. Tries each model, with one wait-and-retry round."""
    c = client()
    errors = []
    for wait in (0, 35):
        if wait:
            print(f"  Every Gemini model failed. Trying again in {wait} seconds", flush=True)
            time.sleep(wait)  # free limits are per minute
        # A busy model goes to the back of the line, so one slow model does not delay every call.
        for model in sorted(config.GEMINI_MODELS, key=lambda m: _failed.get(m, 0)):
            started = time.time()
            try:
                r = c.models.generate_content(model=model, contents=prompt, config={
                    "temperature": temperature,
                    "response_mime_type": "application/json",
                    "response_json_schema": schema,
                })
                out = json.loads(r.text)
                missing = [k for k in schema.get("required", []) if k not in out]
                if missing:
                    raise ValueError(f"missing keys {missing}")
                u = r.usage_metadata
                db.insert("llm_calls", at=db.now(), purpose=purpose, model=model,
                          tokens_in=(u.prompt_token_count or 0) if u else 0,
                          tokens_out=((u.candidates_token_count or 0) + (u.thoughts_token_count or 0)) if u else 0,
                          seconds=round(time.time() - started, 1), ok=1, error="")
                return out
            except Exception as e:  # any provider error means: try the next model
                msg = str(e).replace(config.GEMINI_API_KEY, "***")[:300]
                _failed[model] = _failed.get(model, 0) + (100 if "404" in msg else 1)  # 404: it does not exist
                errors.append(f"{model}: {msg}")
                db.insert("llm_calls", at=db.now(), purpose=purpose, model=model, tokens_in=0, tokens_out=0,
                          seconds=round(time.time() - started, 1), ok=0, error=msg)
                print(f"  {model} failed, trying the next model: {msg[:110]}", flush=True)
    raise LLMError("All Gemini models failed.\n" + "\n".join(errors))
