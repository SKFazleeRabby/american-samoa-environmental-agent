from importlib.resources import files

import yaml
from langchain.agents.middleware import AgentMiddleware
from langgraph.config import get_stream_writer


def load_skill(name: str, *, announce: bool = True) -> tuple[str, str]:
    """Validate a packaged skill and make its application visible in the activity stream."""
    text = files("ai_drought_agent").joinpath("skills", name, "SKILL.md").read_text(encoding="utf-8")
    parts = text.split("---", 2)
    if len(parts) != 3 or parts[0].strip():
        raise ValueError(f"Skill {name} must start with YAML frontmatter.")
    metadata = yaml.safe_load(parts[1])
    if not isinstance(metadata, dict) or metadata.get("name") != name or not metadata.get("description"):
        raise ValueError(f"Skill {name} has invalid metadata.")
    try:
        writer = get_stream_writer()
    except RuntimeError:
        writer = None
    if writer and announce:
        writer({"activity": "skill", "skill": name})
    return text, parts[2].strip()


class SkillActivityMiddleware(AgentMiddleware):
    def __init__(self, name: str):
        self.skill_name = name

    def before_agent(self, state, runtime):
        load_skill(self.skill_name)

    async def abefore_agent(self, state, runtime):
        load_skill(self.skill_name)
