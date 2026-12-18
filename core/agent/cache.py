"""
缓存查询 Mixin —— 从 agent_loop 抽出。

负责：上下文精确缓存查找、语义缓存匹配/写入、embedding 生成、本体签名。
由 AgentLoop 多继承使用，依赖 self.messages/self.semantic_cache 等实例属性。
"""
from __future__ import annotations

import hashlib
from typing import Any

from config.llm_config import create_llm_client
from core.storage.cache import answer_cache_allowed as _answer_cache_allowed
from core.observability.logger import setup_logger

logger = setup_logger("agent")

# 上下文缓存：检查最近多少条消息内的历史答案
_CONTEXT_CACHE_WINDOW = 40


def answer_cache_allowed(question: str) -> bool:
    """请求准备层可调用的纯函数：只有明确静态说明允许复用历史文本。

    默认不确定 miss；不依赖 Agent 实例、LLM、embedding 或外部服务。
    业务 READ/WRITE、未知表达、跨轮指代、纠正和实时问题均不放行。
    这里只约束答案缓存，不能用于关闭重新执行 SQL 的 PlanCache。
    """
    return _answer_cache_allowed(question)


class SemanticCacheMixin:
    """精确/语义缓存的查找与写入。"""

    def _check_recent_answer(self, question: str) -> str | None:
        """
        在最近消息中查找相同静态说明问题的文本答案，绝不跨 user 边界。
        调用时 question 已追加到 self.messages 末尾，因此排除最后一条。
        返回找到的答案文本，未找到则返回 None。
        """
        if not answer_cache_allowed(question):
            return None
        # 排除刚追加的本次问题
        history = self.messages[:-1]
        recent = (
            history[-_CONTEXT_CACHE_WINDOW:]
            if len(history) > _CONTEXT_CACHE_WINDOW
            else history
        )

        q = question.strip()
        # 从后往前找内容相同的历史 user 消息（去掉末尾拼接的经验区块后比较）
        for i in range(len(recent) - 1, -1, -1):
            m = recent[i]
            if m.get("role") != "user" or not isinstance(m.get("content"), str):
                continue
            base = m["content"].split("\n\n[历史经验参考]", 1)[0].strip()
            if base != q:
                continue
            answer = None
            for follow in recent[i + 1:]:
                if follow.get("role") == "user":
                    break
                # 工具轮可能包含动态业务结果，即使问句看似静态也不复用。
                if follow.get("role") == "tool" or follow.get("tool_calls"):
                    return None
                content = follow.get("content")
                if (
                    follow.get("role") == "assistant"
                    and isinstance(content, str)
                    and content.strip()
                    and not content.lstrip().startswith("[历史第")
                ):
                    answer = content
            # 最新同题轮次没有独立答案时直接 miss，不穿过它回捞更旧文本。
            return answer
        return None

    def cache_stats(self) -> dict:
        return self.semantic_cache.stats()

    def _ontology_signature(self) -> str:
        text = self._system_prompt or ""
        return hashlib.sha256(text.encode("utf-8", errors="ignore")).hexdigest()[:16]

    def _semantic_cache_match(self, session_id: str, question: str, embedding: list[float] | None) -> dict | None:
        if not answer_cache_allowed(question) or not embedding:
            return None
        match = self.semantic_cache.get(
            session_id=session_id,
            question_embedding=embedding,
            config_signature=self._cfg_signature,
            ontology_signature=self._ontology_signature(),
            question=question,
        )
        # 同时保护 fake/替换缓存后端：旧业务答案不能作为 partial 参考注入。
        if not match or not answer_cache_allowed(match.get("cached_question", "")):
            return None
        return match

    def _store_semantic_cache(
        self,
        session_id: str,
        question: str,
        answer: str,
        embedding: list[float] | None,
    ) -> None:
        if not answer_cache_allowed(question) or not embedding or not answer.strip():
            return
        self.semantic_cache.set(
            session_id=session_id,
            question=question,
            answer=answer,
            embedding=embedding,
            config_signature=self._cfg_signature,
            ontology_signature=self._ontology_signature(),
        )

    def _semantic_embedding(self, text: str) -> list[float] | None:
        # 语义缓存或计划缓存任一启用即需要 embedding（计划缓存以问题向量为 key）
        plan_enabled = getattr(self, "plan_cache", None) is not None and getattr(self.plan_cache, "enabled", False)
        if not self.semantic_cache.enabled and not plan_enabled:
            return None
        model = str(self._semantic_cfg.get("embedding_model") or "").strip()
        if not model:
            logger.warning("[语义缓存] 已启用但未配置 embedding_model，跳过语义缓存")
            return None

        embedding_cfg = {
            **self._runtime_cfg,
            "provider": self._semantic_cfg.get("embedding_provider", self._runtime_cfg.get("provider", "openai")),
            "model": model,
            "timeout": self._semantic_cfg.get("embedding_timeout", 5),
        }
        # 独立 embedding 端点（主 LLM 与 embedding 服务商不同时使用）
        if self._semantic_cfg.get("embedding_base_url"):
            embedding_cfg["base_url"] = self._semantic_cfg["embedding_base_url"]
        if self._semantic_cfg.get("embedding_api_key"):
            embedding_cfg["api_key"] = self._semantic_cfg["embedding_api_key"]
        try:
            client = create_llm_client(embedding_cfg)
            response = client.embeddings.create(model=model, input=text)
            return self._extract_embedding(response)
        except Exception as exc:  # noqa: BLE001
            logger.warning(f"[语义缓存] embedding 失败，退回普通 Agent 流程: {exc}")
            return None

    @classmethod
    def _extract_embedding(cls, response: Any) -> list[float] | None:
        data = cls._get_obj_value(response, "data", [])
        if not data:
            return None
        first = data[0]
        embedding = cls._get_obj_value(first, "embedding")
        if not isinstance(embedding, list):
            return None
        try:
            return [float(value) for value in embedding]
        except (TypeError, ValueError):
            return None
