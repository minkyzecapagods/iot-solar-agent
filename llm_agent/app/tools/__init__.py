"""Importar este pacote registra todas as tools (a allowlist é o REGISTRY)."""
from . import agenda, alertas, controle, historico, sensores, solar, todo  # noqa: F401
from .base import REGISTRY, ToolContext, result_for_llm, run_tool, select_tools  # noqa: F401
