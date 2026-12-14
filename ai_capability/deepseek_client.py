"""Real DeepSeek chat client (OpenAI-compatible) for ai_capability.

Opt-in: set GF_AI_PROVIDER=deepseek and DEEPSEEK_API_KEY in .env. Groq
remains the default everywhere else. The key is read from the environment
or .env, never logged, and never returned. A successful call is recorded
through the factory's existing cost log (_log_ai_cost), so DeepSeek usage
is measured rather than invisible. No network call happens at import time.
"""

import json
import os
import time
import urllib.error
import urllib.request

DEEPSEEK_API_URL = "https://api.deepseek.com/chat/completions"
DEEPSEEK_MODEL = "deepseek-chat"
_ENV_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".env")


def get_deepseek_key():
    key = os.environ.get("DEEPSEEK_API_KEY")
    if key and key.strip():
        return key.strip()
    try:
        with open(_ENV_PATH, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line.startswith("DEEPSEEK_API_KEY="):
                    return line.split("=", 1)[1].strip().strip('"').strip("'") or None
    except OSError:
        pass
    return None


def deepseek_chat(system_prompt, user_prompt, max_tokens=4096, timeout=30, retries=3, cost_context=None, model=None):
    """Call DeepSeek with timeout + retry. Auth/bad-request errors (401/403/400)
    are not retried. Returns the real content string; raises RuntimeError on
    failure. Never includes the key in an error message."""
    key = get_deepseek_key()
    if not key:
        raise RuntimeError("DEEPSEEK_API_KEY غير موجود في البيئة أو .env")
    chosen_model = model or DEEPSEEK_MODEL
    payload = json.dumps({
        "model": chosen_model,
        "max_tokens": max_tokens,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
    }).encode("utf-8")
    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {key}",
        "Accept": "application/json",
    }
    last_error = None
    for attempt in range(1, retries + 1):
        try:
            req = urllib.request.Request(DEEPSEEK_API_URL, data=payload, method="POST", headers=headers)
            started = time.time()
            with urllib.request.urlopen(req, timeout=timeout) as r:
                result = json.loads(r.read().decode("utf-8"))
            latency_ms = round((time.time() - started) * 1000)
            try:
                from book_generator import _log_ai_cost
                _log_ai_cost(chosen_model, result.get("usage"), cost_context, latency_ms=latency_ms)
            except Exception:
                pass
            msg = result["choices"][0]["message"]
            return msg.get("content") or msg.get("reasoning_content") or ""
        except urllib.error.HTTPError as e:
            last_error = e
            if e.code in (400, 401, 403):
                break
        except Exception as e:
            last_error = e
        if attempt < retries:
            time.sleep(min(2 ** (attempt - 1), 5))
    raise RuntimeError(f"DeepSeek call failed: {last_error}")
