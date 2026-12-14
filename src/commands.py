"""Command registry shared by the GUI, the CLIs and the agent.

Add a command once here – an input model plus an MCPServer method – and it
shows up in the GUI command menu, ``python main.py <command>``,
``python -m src.cli`` and the agent's tool list.
"""
import types
import typing
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple, Type, Union

from pydantic import BaseModel, ValidationError
from pydantic_core import PydanticUndefined

from src.mcp_server import (
    CreateRepoInput,
    DeleteRepoInput,
    ListReposInput,
    RepoIdentifier,
    UpdateRepoInput,
)
from src.readme_generator import GenerateReadmeInput


@dataclass(frozen=True)
class Command:
    name: str
    input_model: Type[BaseModel]
    method: str  # name of the MCPServer coroutine that runs it
    description: str
    destructive: bool = False  # needs an explicit "YES" before it runs
    # Other names for arguments (CLI flags, key=value, LLM args) -> model field.
    # One-letter aliases become short flags such as "-d".
    aliases: Dict[str, str] = field(default_factory=dict)
    # Other names for the command itself
    names: Tuple[str, ...] = ()


COMMANDS: List[Command] = [
    Command(
        "create_repo", CreateRepoInput, "create_repo",
        "Create a new repository; by default it gets a README (AI-written when a README prompt is given)",
        aliases={"d": "description", "p": "private", "i": "auto_init", "readme": "auto_init"},
    ),
    Command("get_repo", RepoIdentifier, "get_repo", "Show a repository's details"),
    Command(
        "list_repos", ListReposInput, "list_repos", "List the logged-in user's repositories",
        aliases={"v": "visibility", "l": "limit"},
    ),
    Command(
        "update_repo", UpdateRepoInput, "update_repo", "Rename a repository or change its description or visibility",
        aliases={"n": "new_name", "d": "description"},
    ),
    Command(
        "delete_repo", DeleteRepoInput, "delete_repo", "Delete a repository permanently",
        destructive=True, aliases={"y": "confirm", "yes": "confirm"},
    ),
    Command(
        "generate_readmes", GenerateReadmeInput, "generate_and_push_readmes",
        "Write README files for a repository (root plus code folders) from templates, or with AI when a prompt is given",
        aliases={"b": "branch", "o": "overwrite_existing", "overwrite": "overwrite_existing",
                 "p": "create_pr", "pr": "create_pr", "prompt": "user_prompt", "folders": "folder_readmes"},
        names=("generate_and_push_readmes",),
    ),
]


def get_command(name: str) -> Optional[Command]:
    for command in COMMANDS:
        if name == command.name or name in command.names:
            return command
    return None


# ---------------------------------------------------------------------------
# Field introspection – how each front end renders an input model
# ---------------------------------------------------------------------------
@dataclass
class FieldSpec:
    name: str
    label: str
    help: str
    kind: str  # "bool", "int" or "str"
    required: bool
    default: Any
    choices: Optional[List[str]]
    nullable: bool
    multiline: bool
    gui_default: Any


_UNION_TYPES = (Union, getattr(types, "UnionType", Union))


def field_specs(model: Type[BaseModel]) -> List[FieldSpec]:
    specs = []
    for name, info in model.model_fields.items():
        annotation, nullable = info.annotation, False
        if typing.get_origin(annotation) in _UNION_TYPES:
            args = [a for a in typing.get_args(annotation) if a is not type(None)]
            nullable, annotation = len(args) < len(typing.get_args(annotation)), args[0]
        choices = None
        if typing.get_origin(annotation) is typing.Literal:
            choices, kind = [str(a) for a in typing.get_args(annotation)], "str"
        elif annotation is bool and nullable:
            # Optional[bool]: true / false / leave unchanged
            choices, kind = ["true", "false"], "str"
        elif annotation is bool:
            kind = "bool"
        elif annotation is int:
            kind = "int"
        else:
            kind = "str"
        extra = info.json_schema_extra if isinstance(info.json_schema_extra, dict) else {}
        default = None if info.default is PydanticUndefined else info.default
        specs.append(FieldSpec(
            name=name,
            label=info.title or name.replace("_", " ").capitalize(),
            help=info.description or "",
            kind=kind,
            required=info.is_required(),
            default=default,
            choices=choices,
            nullable=nullable,
            multiline=bool(extra.get("multiline")),
            gui_default=extra.get("gui_default", default),
        ))
    return specs


def build_payload(command: Command, data: Dict[str, Any]) -> BaseModel:
    """Validate raw arguments (aliases allowed, e.g. ``prompt`` or ``yes``) into the command's model."""
    fields = command.input_model.model_fields
    resolved: Dict[str, Any] = {}
    for key, value in data.items():
        key = key.replace("-", "_")
        name = command.aliases.get(key, key)
        # "private" is an accepted legacy name in UpdateRepoInput
        if name not in fields and not (name == "private" and "visibility" in fields):
            raise ValueError(f"Unknown argument '{key}' for {command.name}. Valid: {', '.join(fields)}")
        resolved[name] = value
    return command.input_model.model_validate(resolved)


def format_validation_error(exc: ValidationError) -> str:
    return "; ".join(f"{'.'.join(str(p) for p in e['loc']) or 'input'}: {e['msg']}" for e in exc.errors())


async def execute(server: Any, command: Command, payload: BaseModel) -> Any:
    return await getattr(server, command.method)(payload)


def to_jsonable(result: Any) -> Any:
    if isinstance(result, BaseModel):
        return result.model_dump()
    if isinstance(result, list):
        return [to_jsonable(r) for r in result]
    return result


def describe_commands() -> str:
    """Tool documentation for the LLM, generated from the input models."""
    type_names = {"bool": "boolean", "int": "integer", "str": "string"}
    lines = []
    for command in COMMANDS:
        lines.append(f"- {command.name}: {command.description}" + (" (destructive)" if command.destructive else ""))
        for spec in field_specs(command.input_model):
            type_name = " | ".join(f'"{c}"' for c in spec.choices) if spec.choices else type_names[spec.kind]
            status = "required" if spec.required else f"optional, default {spec.default!r}"
            lines.append(f"    {spec.name} ({type_name}, {status}): {spec.help}")
    return "\n".join(lines)
