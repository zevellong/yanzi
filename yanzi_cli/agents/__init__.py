"""Agent-specific launch and resume contracts. Keep native argument order."""

from collections.abc import Callable, Iterable
from dataclasses import dataclass

from . import indexes


@dataclass(frozen=True)
class AgentAdapter:
    label: str
    index: Callable[[], Iterable[indexes.Session]]
    resume: str
    new: tuple[str, ...] = ()
    start: tuple[str, ...] = ()
    utilities: tuple[str, ...] = ()
    flags: tuple[str, ...] = ()
    states: Callable | None = None
    capabilities: frozenset[str] = frozenset()

    def arguments(self, row: indexes.Session | None) -> list[str]:
        return [self.resume, row.sid] if row else list(self.new)

    def normalize(self, args):
        if not args:
            return list(self.start)
        if args[0] == "new":
            return args[1:]
        return args

    def direct(self, args):
        utilities = (
            "update",
            "mcp",
            "plugin",
            "plugins",
            "install",
            "help",
            *self.utilities,
        )
        flags = ("-p", "--print", "-h", "--help", "-v", "--version", *self.flags)
        return bool(args and args[0] in utilities) or any(
            arg.partition("=")[0] in flags for arg in args
        )


AGENTS = {
    "codex": AgentAdapter(
        "Codex",
        indexes.codex,
        "resume",
        new=("new",),
        states=indexes.turn_states,
        capabilities=frozenset({"agents", "history", "answers", "turns", "sidebar"}),
    ),
    "claude": AgentAdapter(
        "Claude Code",
        indexes.claude,
        "--resume",
        utilities=("auth", "doctor", "agents", "logs", "stop", "respawn"),
    ),
    "agy": AgentAdapter(
        "agy",
        indexes.agy,
        "--conversation",
        new=("new",),
        start=("agentview",),
        flags=("--prompt", "--hub"),
        utilities=(
            "acp",
            "agent",
            "agents",
            "changelog",
            "conversations",
            "login",
            "logout",
            "mic-serve",
            "models",
            "remote-control",
            "server",
            "usage",
        ),
    ),
}
HOSTS = tuple(AGENTS)
LABELS = tuple(a.label for a in AGENTS.values())
