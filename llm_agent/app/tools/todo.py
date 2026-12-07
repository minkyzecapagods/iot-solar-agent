"""Listas To-do nativas do HA (todo.shopping_list e outras)."""
from __future__ import annotations

import re

from ..ha_client import HaError
from ..util import normalize
from .base import ToolContext, fail, ok, tool

DEFAULT_WORDS = {"", "compras", "mercado", "supermercado", "shopping", "shopping list", "lista", "lista de compras", "feira", "lista de feira", "todo", "to-do", "to do", "to do list", "to-do list"}
MAX_ITEMS = 30


def _lists(ctx: ToolContext) -> list[dict]:
    return [s for s in ctx.ha.get_states() if s["entity_id"].startswith("todo.")]


def resolve_list(ctx: ToolContext, name: str) -> tuple[str | None, list[str]]:
    key = normalize(name)
    default = ctx.cfg.entity("todo_default")
    if key in DEFAULT_WORDS:
        return default, []
    if re.fullmatch(r"todo\.[a-z0-9_]+", key):
        return key, []
    lists = _lists(ctx)
    matches = [
        s["entity_id"]
        for s in lists
        if key in normalize((s.get("attributes") or {}).get("friendly_name", "")) or key.replace(" ", "_") in s["entity_id"]
    ]
    if len(matches) == 1:
        return matches[0], []
    return None, matches or [s["entity_id"] for s in lists]


def _items(ctx: ToolContext, entity_id: str, statuses: list[str]) -> list[dict]:
    response = ctx.ha.call_service(
        "todo", "get_items", {"entity_id": entity_id, "status": statuses}, return_response=True
    )
    return (response.get(entity_id) or {}).get("items", []) or []


def _list_error(name: str, options: list[str]) -> dict:
    return fail(f"não encontrei a lista '{name}'", listas_disponiveis=options)


@tool(
    "listar_todo",
    "Lista os itens de uma lista de tarefas/compras do Home Assistant.",
    {
        "lista": {"type": "string", "description": "nome da lista (padrão: compras)"},
        "status": {"type": "string", "description": "pendentes (padrão), concluidos ou todos"},
    },
    (),
    group="todo",
)
def listar_todo(ctx: ToolContext, args: dict) -> dict:
    entity_id, options = resolve_list(ctx, args.get("lista", ""))
    if entity_id is None:
        return _list_error(args.get("lista", ""), options)
    status = normalize(args.get("status", "pendentes"))
    wanted = {"concluidos": ["completed"], "concluido": ["completed"], "todos": ["needs_action", "completed"]}.get(
        status, ["needs_action"]
    )
    items = _items(ctx, entity_id, wanted)
    shown = [
        {"item": i.get("summary"), "status": "concluído" if i.get("status") == "completed" else "pendente", **({"vence": i["due"]} if i.get("due") else {})}
        for i in items[:MAX_ITEMS]
    ]
    return ok(lista=entity_id, total=len(items), itens=shown)


@tool(
    "adicionar_todo",
    "Adiciona um item a uma lista de tarefas/compras, com vencimento ou descrição opcionais.",
    {
        "lista": {"type": "string", "description": "nome da lista (padrão: compras)"},
        "item": {"type": "string", "description": "texto do item"},
        "vencimento": {"type": "string", "description": "opcional: AAAA-MM-DD ou AAAA-MM-DD HH:MM"},
        "descricao": {"type": "string", "description": "opcional: detalhes/prioridade"},
    },
    ("item",),
    group="todo",
)
def adicionar_todo(ctx: ToolContext, args: dict) -> dict:
    entity_id, options = resolve_list(ctx, args.get("lista", ""))
    if entity_id is None:
        return _list_error(args.get("lista", ""), options)

    data = {"entity_id": entity_id, "item": args["item"].strip()}
    extras: dict = {}
    if args.get("vencimento"):
        due = args["vencimento"].strip()
        extras["due_datetime" if re.search(r"\d{2}:\d{2}", due) else "due_date"] = due
    if args.get("descricao"):
        extras["description"] = args["descricao"].strip()

    ignored = False
    try:
        ctx.ha.call_service("todo", "add_item", {**data, **extras})
    except HaError as exc:
        if not extras or exc.code != "http":
            raise
        ctx.ha.call_service("todo", "add_item", data)  # a lista pode não aceitar critérios extras
        ignored = True

    ctx.actions.append(f"todo_add:{entity_id}")
    result = ok(lista=entity_id, adicionado=data["item"])
    if ignored:
        result["aviso"] = "esta lista não suporta vencimento/descrição; item adicionado sem eles"
    return result


@tool(
    "concluir_todo",
    "Marca um item de uma lista como concluído.",
    {
        "lista": {"type": "string", "description": "nome da lista (padrão: compras)"},
        "item": {"type": "string", "description": "texto do item"},
    },
    ("item",),
    group="todo",
)
def concluir_todo(ctx: ToolContext, args: dict) -> dict:
    entity_id, options = resolve_list(ctx, args.get("lista", ""))
    if entity_id is None:
        return _list_error(args.get("lista", ""), options)

    wanted = normalize(args["item"])
    pending = _items(ctx, entity_id, ["needs_action"])
    exact = [i for i in pending if normalize(i.get("summary", "")) == wanted]
    partial = [i for i in pending if wanted and wanted in normalize(i.get("summary", ""))]
    matches = exact or partial
    if not matches:
        return fail(f"não achei '{args['item']}' entre os itens pendentes", pendentes=[i.get("summary") for i in pending[:15]])
    if len(matches) > 1:
        return fail(f"'{args['item']}' bate com mais de um item", opcoes=[i.get("summary") for i in matches[:8]])

    target = matches[0]
    ctx.ha.call_service("todo", "update_item", {"entity_id": entity_id, "item": target.get("uid") or target["summary"], "status": "completed"})
    ctx.actions.append(f"todo_done:{entity_id}")
    return ok(lista=entity_id, concluido=target["summary"])


@tool(
    "criar_lista_todo",
    "Cria uma nova lista de tarefas (a API do HA não cria listas; devolve as existentes e como criar).",
    {"nome_lista": {"type": "string", "description": "nome da nova lista"}},
    ("nome_lista",),
    group="todo",
)
def criar_lista_todo(ctx: ToolContext, args: dict) -> dict:
    existing = [
        {"id": s["entity_id"], "nome": (s.get("attributes") or {}).get("friendly_name", s["entity_id"])}
        for s in _lists(ctx)
    ]
    wanted = normalize(args["nome_lista"])
    for item in existing:
        if normalize(item["nome"]) == wanted:
            return ok(ja_existe=True, lista=item["id"])
    return fail(
        "a API REST do Home Assistant não cria listas",
        como_criar="Configurações > Dispositivos e serviços > Adicionar integração > Local To-do, com o nome desejado",
        listas_existentes=existing,
    )
