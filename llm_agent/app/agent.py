"""Orquestrador: segurança (limite de mensagens, confirmação), loop de tool calling e publicação."""
from __future__ import annotations

import logging
import re
import threading
import time
from collections import defaultdict, deque

from .contract import Inbound, build_error, build_reply, dumps
from .ollama_client import OllamaClient, OllamaError
from .prompts import build_system_prompt
from .tools import ToolContext, result_for_llm, run_tool, select_tools
from .tools.base import fail
from .util import normalize

log = logging.getLogger("agent")

YES = {"sim", "s", "confirmo", "confirma", "pode", "pode sim", "isso", "ok", "yes"}
THINK_RE = re.compile(r"<think>.*?</think>", re.S)
MAX_REPLY_CHARS = 1500


class AgentFailure(Exception):
    """A LLM não conseguiu responder → o bridge dispara o fallback de comandos fixos."""


class RateLimiter:
    def __init__(self, per_minute: int):
        self.per_minute = per_minute
        self._hits: dict[str, deque] = defaultdict(deque)
        self._lock = threading.Lock()

    def allow(self, key: str, now: float | None = None) -> bool:
        if self.per_minute <= 0:
            return True
        now = now or time.time()
        with self._lock:
            hits = self._hits[key]
            while hits and now - hits[0] > 60:
                hits.popleft()
            if len(hits) >= self.per_minute:
                return False
            hits.append(now)
            return True


class Agent:
    def __init__(self, cfg, ha, ollama: OllamaClient, devices, alerts, publisher, clock):
        self.cfg = cfg
        self.ha = ha
        self.ollama = ollama
        self.devices = devices
        self.alerts = alerts
        self.publisher = publisher
        self.clock = clock
        self.rate = RateLimiter(cfg.agent.rate_limit_per_min)
        self._history: dict[str, deque] = {}
        self._confirmations: dict[str, tuple[dict, float]] = {}
        self._lock = threading.Lock()

    # --- entrada pública -----------------------------------------------------
    def handle(self, inbound: Inbound) -> None:
        """Processa um pedido e publica o resultado (resposta ou erro). Nunca lança."""
        started = time.time()
        rid = inbound.request_id
        log.info("[%s] pedido de ...%s: %s", rid, inbound.phone[-4:], inbound.text[:200])
        try:
            reply, images, mode, actions = self.process(inbound)
        except AgentFailure as exc:
            log.warning("[%s] falha da IA: %s", rid, exc)
            self._publish(self.cfg.mqtt.topic_error, build_error(rid, inbound.phone, str(exc)))
            return
        except Exception as exc:  # noqa: BLE001
            log.exception("[%s] erro inesperado", rid)
            self._publish(self.cfg.mqtt.topic_error, build_error(rid, inbound.phone, f"erro interno: {type(exc).__name__}"))
            return

        first = images[0] if images else None
        self._publish(self.cfg.mqtt.topic_out, build_reply(rid, inbound.phone, reply, image=first, mode=mode))
        for extra in images[1:]:  # o contrato tem uma imagem por mensagem
            self._publish(self.cfg.mqtt.topic_out, build_reply(rid, inbound.phone, extra["caption"], image=extra, mode=mode))
        log.info(
            "[%s] respondido em %.1fs | modo=%s | imagens=%d (%s KB) | ações=%s",
            rid, time.time() - started, mode, len(images),
            ",".join(str(len(i["data"]) // 1024) for i in images) or "0", actions,
        )

    def _publish(self, topic: str, payload: dict) -> None:
        self.publisher.publish(topic, dumps(payload), qos=1, retain=False)

    # --- núcleo (testável sem MQTT) ------------------------------------------
    def process(self, inbound: Inbound) -> tuple[str, list[dict], str, list[str]]:
        key = inbound.phone or "anon"
        text = inbound.text.strip()

        if not self.rate.allow(key):
            return (
                f"Muitas mensagens em pouco tempo (limite: {self.cfg.agent.rate_limit_per_min} por minuto). Aguarde um instante.",
                [], "agente", ["rate_limit"],
            )

        confirmation = self._take_confirmation(key)
        if confirmation is not None:
            if normalize(text) in YES:
                return self._execute_confirmation(confirmation)
            log.info("[%s] confirmação pendente cancelada (resposta diferente de SIM)", inbound.request_id)

        return self._run_llm(inbound, key, text)

    # --- confirmação de ações sensíveis ---------------------------------------
    def _take_confirmation(self, key: str):
        with self._lock:
            item = self._confirmations.pop(key, None)
        if not item:
            return None
        pending, expires = item
        return pending if time.time() <= expires else None

    def _execute_confirmation(self, pending: dict):
        device = self.devices.find(pending["device"])
        if device is None:
            return "Esse dispositivo não está mais disponível.", [], "agente", ["confirmacao_invalida"]
        result = self.devices.actuate(device, pending["action"], pending.get("duration_s"))
        if not result.get("ok"):
            return f"Não consegui: {result.get('erro', 'erro desconhecido')}.", [], "agente", ["confirmacao_falhou"]
        text = f"Pronto: {pending['action']} {device.name}"
        if result.get("desliga_em_s"):
            text += f" (desliga sozinho em {result['desliga_em_s'] // 60} min)"
        if result.get("aviso"):
            text += f". {result['aviso']}"
        return text + ".", [], "agente", [f"acionar_confirmado:{device.name}:{pending['action']}"]

    # --- LLM ------------------------------------------------------------------
    def _remember(self, key: str, user: str, assistant: str) -> None:
        turns = self.cfg.agent.history_turns
        if turns <= 0:
            return
        with self._lock:
            history = self._history.setdefault(key, deque(maxlen=turns))
            history.append((time.time(), user[:300], assistant[:400]))

    def _recent_history(self, key: str) -> list[dict]:
        ttl = self.cfg.agent.history_ttl_s
        with self._lock:
            history = self._history.get(key) or deque()
            fresh = [item for item in history if time.time() - item[0] <= ttl]
        messages: list[dict] = []
        for _, user, assistant in fresh:
            messages += [{"role": "user", "content": user}, {"role": "assistant", "content": assistant}]
        return messages

    def _run_llm(self, inbound: Inbound, key: str, text: str):
        deadline = time.time() + self.cfg.agent.deadline_s
        ctx = ToolContext(
            cfg=self.cfg, ha=self.ha, clock=self.clock, phone=inbound.phone,
            request_id=inbound.request_id, devices=self.devices, alerts=self.alerts,
        )
        tools = select_tools(normalize(text))
        schemas = [t.schema() for t in tools]
        log.info("[%s] ferramentas oferecidas: %s", inbound.request_id, ",".join(t.name for t in tools))

        messages = [{"role": "system", "content": build_system_prompt(self.clock.describe_now())}]
        messages += self._recent_history(key)
        messages.append({"role": "user", "content": text})

        calls_made = 0
        final = ""
        for round_index in range(self.cfg.agent.max_rounds):
            remaining = deadline - time.time()
            if remaining < 2:
                raise AgentFailure(f"tempo esgotado ({self.cfg.agent.deadline_s:g}s)")
            last_round = round_index == self.cfg.agent.max_rounds - 1
            try:
                reply = self.ollama.chat(messages, None if last_round else schemas, timeout=remaining)
            except OllamaError as exc:
                raise AgentFailure(str(exc)) from exc

            if not reply.tool_calls:
                final = reply.content
                break

            messages.append({
                "role": "assistant", "content": "",
                "tool_calls": [{"function": {"name": c.name, "arguments": c.arguments}} for c in reply.tool_calls],
            })
            for call in reply.tool_calls:
                calls_made += 1
                if calls_made > self.cfg.agent.max_tool_calls:
                    result = fail("limite de chamadas de ferramenta atingido neste pedido")
                else:
                    result = run_tool(call.name, call.arguments, ctx)
                log.info("[%s] tool %s(%s) -> ok=%s", inbound.request_id, call.name, call.arguments, result.get("ok"))
                messages.append({"role": "tool", "tool_name": call.name, "content": result_for_llm(result)})

            if ctx.pending_confirmation:
                pending = dict(ctx.pending_confirmation)
                question = pending.pop("pergunta", "Confirma? Responda SIM.")
                with self._lock:
                    self._confirmations[key] = (pending, time.time() + self.cfg.agent.confirm_ttl_s)
                return question, [], "agente", ctx.actions

        final = THINK_RE.sub("", final).strip()
        if not final and ctx.images:
            final = f"Aqui está: {ctx.images[0]['caption']}."
        if not final:
            raise AgentFailure("resposta vazia do modelo")
        if len(final) > MAX_REPLY_CHARS:
            final = final[: MAX_REPLY_CHARS - 1].rstrip() + "…"

        self._remember(key, text, final)
        return final, list(ctx.images), "llm", ctx.actions
