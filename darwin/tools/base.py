from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Dict, Optional


@dataclass
class ToolResult:
    ok: bool
    output: str
    data: Dict[str, Any] = field(default_factory=dict)


class Tool(ABC):
    name: str
    description: str

    @abstractmethod
    def run(self, args: Dict[str, Any], ctx: "ToolContext") -> ToolResult:
        pass

    def schema(self) -> Dict[str, Any]:
        return {"name": self.name, "description": self.description}


@dataclass
class ToolContext:
    workspace: str
    allow_git_push: bool = False
    allow_git_commit: bool = True
    use_docker: bool = False
    docker_image: str = "python:3.12-slim"
    use_venv: bool = False
    venv_dir: str = ".darwin_venv"
    mcp_config_path: str = ""
    browser_profile_dir: str = ""
    _mcp_manager: Optional[Any] = field(default=None, repr=False)
