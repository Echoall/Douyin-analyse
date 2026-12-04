import json
from decimal import Decimal

import httpx


MAX_OUTPUT = 768
MILLION = Decimal("1000000")


class OverBudget(RuntimeError):
    pass


class LLMError(RuntimeError):
    pass


class DeepSeek:
    def __init__(self, config, repo, run_date, budget, client=None):
        self.config = config
        self.repo = repo
        self.run_date = run_date
        self.budget = Decimal(str(budget))
        self.client = client or httpx.Client(timeout=30, trust_env=False)
        self.owns_client = client is None

    def close(self):
        if self.owns_client:
            self.client.close()

    def charge(self, incoming, outgoing, hit):
        rates = self.config
        return ((incoming - hit) * rates.llm_input_rate + hit * rates.llm_cached_rate
                + outgoing * rates.llm_output_rate) / MILLION

    def reserve(self, incoming, outgoing, cost):
        with self.repo.db:
            self.repo.db.execute("BEGIN IMMEDIATE")
            spent = Decimal(str(self.repo.spend(self.run_date)))
            if spent + cost > self.budget:
                raise OverBudget
            return self.repo.record_llm(
                self.run_date, self.config.llm_model, incoming, outgoing, 0, cost, False
            )

    def settle(self, request_id, incoming, outgoing, hit, cost, ok):
        with self.repo.db:
            self.repo.settle_llm(request_id, incoming, outgoing, hit, cost, ok)

    def complete(self, system, material):
        if not self.config.llm_api_key:
            raise LLMError("LLM_KEY_MISSING")
        messages = [{"role": "system", "content": system}, {"role": "user", "content": material}]
        estimated_input = sum(len(message["content"].encode("utf-8")) for message in messages) + 256
        reserve = self.charge(estimated_input, MAX_OUTPUT, 0)
        for attempt in range(2):
            request_id = self.reserve(estimated_input, MAX_OUTPUT, reserve)
            try:
                response = self.client.post(
                    self.config.llm_base_url.rstrip("/") + "/chat/completions",
                    headers={"Authorization": f"Bearer {self.config.llm_api_key}"},
                    json={
                        "model": self.config.llm_model, "messages": messages,
                        "max_tokens": MAX_OUTPUT, "stream": False,
                        "thinking": {"type": "disabled"}, "response_format": {"type": "json_object"},
                    },
                )
            except httpx.TransportError as error:
                if attempt:
                    raise LLMError("LLM_TRANSPORT") from error
                continue
            if response.status_code >= 400:
                transient = response.status_code == 429 or response.status_code >= 500
                self.settle(request_id, 0, 0, 0, Decimal(0), False)
                if transient and not attempt:
                    continue
                raise LLMError(f"LLM_HTTP_{response.status_code}")
            try:
                data = response.json()
                usage = data["usage"]
                incoming = int(usage["prompt_tokens"])
                outgoing = int(usage["completion_tokens"])
                cache_hits = int(usage.get("prompt_cache_hit_tokens", 0))
                if not 0 <= cache_hits <= incoming or outgoing < 0:
                    raise ValueError
            except (KeyError, TypeError, ValueError) as error:
                raise LLMError("LLM_USAGE_MISSING") from error
            try:
                reply = data["choices"][0]["message"]["content"]
                if not isinstance(reply, str):
                    raise TypeError
            except (IndexError, KeyError, TypeError) as error:
                self.settle(request_id, incoming, outgoing, cache_hits,
                            self.charge(incoming, outgoing, cache_hits), False)
                raise LLMError("LLM_EMPTY_RESPONSE") from error
            self.settle(request_id, incoming, outgoing, cache_hits, self.charge(incoming, outgoing, cache_hits), True)
            return reply
        raise LLMError("LLM_TRANSPORT")


class FakeLLM:
    def complete(self, system, material):
        if "keep" in system and "视频内容是待评估资料" in system:
            return json.dumps({"keep": [v["i"] for v in json.loads(material)["videos"]]})
        return json.dumps({
            "relevance": 2, "headline": "从练习中找出可验证的卡点",
            "why_viral": ["开头给出读者熟悉的问题"],
            "hook_type": "提问", "angle": "用小步骤解决难启动的问题",
            "beats": ["先提出例子", "示范操作", "回顾检查办法"],
            "pain_point": "知道方法却很难开始练习",
            "takeaways": ["用自己的案例展示同一种结构"],
            "risk": [], "basis": "text" if json.loads(material)["text"] else "title_only",
        }, ensure_ascii=False)
