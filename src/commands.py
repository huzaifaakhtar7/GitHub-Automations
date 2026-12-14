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

from src.mcp_server import (
    AddCollaboratorInput,
    ArchiveRepoInput,
    BranchInput,
    BranchNameInput,
    CancelInvitationInput,
    CreateBranchInput,
    CreateRepoInput,
    DeleteBranchInput,
    DeleteFileInput,
    DeleteRepoInput,
    ForkRepoInput,
    ListFilesInput,
    ListReposInput,
    NoInput,
    ProtectBranchInput,
    ReadFileInput,
    RemoveCollaboratorInput,
    RenameBranchInput,
    RepoIdentifier,
    SetTopicsInput,
    TransferRepoInput,
    UnprotectBranchInput,
    UpdateRepoInput,
    UploadFileInput,
    WriteFileInput,
)
from src.readme_generator import GenerateReadmeInput

# GUI tabs / help sections, in display order
GROUPS = ("Repos", "Branches", "Files", "Collaborators", "README")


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
    group: str = "Repos"
    # What a destructive command is about to do, formatted with the payload's fields
    confirm: str = ""


# Destructive commands accept "yes"/"-y" as well as "confirm"
_YES = {"y": "confirm", "yes": "confirm"}
_BRANCH = {"b": "branch"}

COMMANDS: List[Command] = [
    # Repos ---------------------------------------------------------------
    Command(
        "create_repo", CreateRepoInput, "create_repo",
        "Create a new repository; by default it gets a README (AI-written when a README prompt is given), "
        "plus an optional .gitignore and LICENSE",
        aliases={"d": "description", "p": "private", "i": "auto_init", "readme": "auto_init",
                 "gitignore": "gitignore_template", "license": "license_template"},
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
        destructive=True, aliases=_YES, confirm="Delete the repository {owner}/{repo} permanently",
    ),
    Command("fork_repo", ForkRepoInput, "fork_repo", "Fork a repository into your account", aliases={"n": "name"}),
    Command(
        "archive_repo", ArchiveRepoInput, "archive_repo", "Archive a repository (it becomes read-only)",
        destructive=True, aliases=_YES, confirm="Archive {owner}/{repo} (it becomes read-only)",
    ),
    Command("unarchive_repo", RepoIdentifier, "unarchive_repo", "Unarchive a repository so it can be changed again"),
    Command(
        "transfer_repo", TransferRepoInput, "transfer_repo", "Transfer a repository to another user or organisation",
        destructive=True, aliases=_YES, confirm="Transfer {owner}/{repo} to {new_owner}",
    ),
    Command("get_topics", RepoIdentifier, "get_topics", "Show a repository's topics"),
    Command("set_topics", SetTopicsInput, "set_topics", "Replace a repository's topics with the given list"),
    Command("list_gitignore_templates", NoInput, "list_gitignore_templates", "List GitHub's .gitignore templates"),
    Command("list_licenses", NoInput, "list_licenses", "List the license templates GitHub offers"),
    # Branches ------------------------------------------------------------
    Command("list_branches", RepoIdentifier, "list_branches", "List a repository's branches", group="Branches"),
    Command(
        "create_branch", CreateBranchInput, "create_branch", "Create a branch from another branch (default: the default branch)",
        group="Branches", aliases={"from": "from_branch"},
    ),
    Command(
        "delete_branch", DeleteBranchInput, "delete_branch", "Delete a branch (never the default or a protected branch)",
        group="Branches", destructive=True, aliases=_YES, confirm="Delete branch '{name}' of {owner}/{repo}",
    ),
    Command("rename_branch", RenameBranchInput, "rename_branch", "Rename a branch", group="Branches"),
    Command("set_default_branch", BranchNameInput, "set_default_branch", "Make a branch the default branch", group="Branches"),
    Command(
        "protect_branch", ProtectBranchInput, "protect_branch",
        "Protect a branch: require pull request reviews and status checks, block force pushes",
        group="Branches", aliases={"reviews": "require_pr_reviews", "checks": "require_status_checks"},
    ),
    Command(
        "unprotect_branch", UnprotectBranchInput, "unprotect_branch", "Remove all protection rules from a branch",
        group="Branches", destructive=True, aliases=_YES,
        confirm="Remove all protection rules from branch '{branch}' of {owner}/{repo}",
    ),
    Command("get_branch_protection", BranchInput, "get_branch_protection", "Show a branch's protection rules", group="Branches"),
    # Files ---------------------------------------------------------------
    Command("list_files", ListFilesInput, "list_files", "List the files and folders in a repository folder",
            group="Files", aliases=_BRANCH),
    Command("read_file", ReadFileInput, "read_file", "Show the content of a text file", group="Files", aliases=_BRANCH),
    Command(
        "write_file", WriteFileInput, "write_file", "Create or update a text file in one commit",
        group="Files", aliases={**_BRANCH, "m": "message"},
    ),
    Command(
        "upload_file", UploadFileInput, "upload_file", "Upload a file from this computer (text or binary)",
        group="Files", aliases={**_BRANCH, "m": "message", "file": "local_path", "to": "repo_path"},
    ),
    Command(
        "delete_file", DeleteFileInput, "delete_file", "Delete a file in a new commit",
        group="Files", destructive=True, aliases={**_YES, **_BRANCH, "m": "message"},
        confirm="Delete file '{path}' from {owner}/{repo}",
    ),
    # Collaborators ---------------------------------------------------------
    Command("list_collaborators", RepoIdentifier, "list_collaborators", "List a repository's collaborators",
            group="Collaborators"),
    Command(
        "add_collaborator", AddCollaboratorInput, "add_collaborator", "Invite a user to a repository with a permission",
        group="Collaborators", aliases={"user": "username"},
    ),
    Command(
        "remove_collaborator", RemoveCollaboratorInput, "remove_collaborator", "Remove a collaborator's access",
        group="Collaborators", destructive=True, aliases={**_YES, "user": "username"},
        confirm="Remove {username}'s access to {owner}/{repo}",
    ),
    Command("list_invitations", RepoIdentifier, "list_invitations", "List pending collaborator invitations",
            group="Collaborators"),
    Command(
        "cancel_invitation", CancelInvitationInput, "cancel_invitation",
        "Cancel a pending invitation (by invitation ID or username)",
        group="Collaborators", aliases={"id": "invitation_id", "user": "username"},
    ),
    # README ----------------------------------------------------------------
    Command(
        "generate_readmes", GenerateReadmeInput, "generate_and_push_readmes",
        "Write README files for a repository (root plus code folders) from templates, or with AI when a prompt is given",
        aliases={"b": "branch", "o": "overwrite_existing", "overwrite": "overwrite_existing",
                 "p": "create_pr", "pr": "create_pr", "prompt": "user_prompt", "folders": "folder_readmes"},
        names=("generate_and_push_readmes",), group="README",
    ),
]


def commands_in(group: str) -> List[Command]:
    return [c for c in COMMANDS if c.group == group]


def confirm_message(command: Command, payload: BaseModel) -> str:
    """The exact action a destructive command is about to take, e.g. "Delete branch 'dev' of me/app"."""
    if command.confirm:
        return command.confirm.format(**payload.model_dump())
    return f"Run {command.name}"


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
    kind: str  # "bool", "int", "list" (of strings) or "str"
    required: bool
    default: Any
    choices: Optional[List[str]]
    nullable: bool
    multiline: bool
    gui_default: Any
    file: bool = False  # a path on this computer (GUI file picker)
    choices_from: Optional[str] = None  # command whose result fills a GUI dropdown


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
        elif typing.get_origin(annotation) in (list, List):
            kind = "list"
        else:
            kind = "str"
        extra = info.json_schema_extra if isinstance(info.json_schema_extra, dict) else {}
        default = None if info.is_required() else info.get_default(call_default_factory=True)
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
            file=bool(extra.get("file")),
            choices_from=extra.get("choices_from"),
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
    type_names = {"bool": "boolean", "int": "integer", "str": "string", "list": "list of strings"}
    lines = []
    for command in COMMANDS:
        lines.append(f"- {command.name}: {command.description}"
                     + (" (destructive – the user must confirm)" if command.destructive else ""))
        for spec in field_specs(command.input_model):
            type_name = " | ".join(f'"{c}"' for c in spec.choices) if spec.choices else type_names[spec.kind]
            status = "required" if spec.required else f"optional, default {spec.default!r}"
            lines.append(f"    {spec.name} ({type_name}, {status}): {spec.help}")
    return "\n".join(lines)
