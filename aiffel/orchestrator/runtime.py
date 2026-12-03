"""Chargement du contenu agent au format ECC (ADR-03) depuis ``runtime/``.

- ``agents/<nom>/AGENT.md`` : identité et périmètre de l'agent ;
- ``rules/*.md`` : règles toujours présentes dans le prompt ;
- ``skills/<nom>/SKILL.md`` : workflows chargés à la demande (seuls ``name`` et ``description``
  figurent dans le prompt ; le corps est lu par l'outil ``load_skill``).

Une extension peut apporter son propre contenu (``Extension.runtime_dir``, même arborescence) :
il remplace, nom pour nom, l'agent, une règle (même nom de fichier) ou un savoir-faire (même
``name``), et ajoute les autres.

Le prompt « stable » ne dépend d'aucune ferme : il est identique d'une requête à l'autre et donc
mis en cache.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

RUNTIME_DIR = Path(__file__).resolve().parents[2] / "runtime"


@dataclass(frozen=True)
class Document:
    name: str
    description: str
    body: str


def parse_markdown(text: str, fallback_name: str) -> Document:
    """Frontmatter minimal (``clé: valeur`` entre deux lignes ``---``), puis le corps."""
    meta: dict[str, str] = {}
    body = text
    if text.startswith("---\n"):
        head, sep, rest = text[4:].partition("\n---\n")
        if sep:
            body = rest
            for line in head.splitlines():
                key, colon, value = line.partition(":")
                if colon:
                    meta[key.strip()] = value.strip()
    return Document(
        name=meta.get("name", fallback_name),
        description=meta.get("description", ""),
        body=body.strip(),
    )


@dataclass(frozen=True)
class AgentRuntime:
    agent: Document
    rules: tuple[Document, ...]
    skills: dict[str, Document]

    @classmethod
    def load(
        cls,
        root: Path = RUNTIME_DIR,
        agent: str = "assistant",
        overlays: Sequence[Path] = (),
    ) -> "AgentRuntime":
        agent_doc: Document | None = None
        rules: dict[str, Document] = {}
        skills: dict[str, Document] = {}
        for base in (root, *overlays):
            path = base / "agents" / agent / "AGENT.md"
            if path.is_file():
                agent_doc = parse_markdown(path.read_text(), agent)
            for path in sorted((base / "rules").glob("*.md")):
                rules[path.name] = parse_markdown(path.read_text(), path.stem)
            for path in sorted((base / "skills").glob("*/SKILL.md")):
                doc = parse_markdown(path.read_text(), path.parent.name)
                skills[doc.name] = doc
        if agent_doc is None:
            raise FileNotFoundError(f"agents/{agent}/AGENT.md introuvable")
        return cls(
            agent_doc,
            tuple(rules[name] for name in sorted(rules)),
            {name: skills[name] for name in sorted(skills)},
        )

    def stable_prompt(self) -> str:
        parts = [self.agent.body, "# Règles"]
        parts += [rule.body for rule in self.rules]
        if self.skills:
            parts.append(
                "# Savoir-faire disponibles\n"
                "Avant une tâche qui correspond à l'un d'eux, charge-le avec l'outil `load_skill` "
                "et suis-le.\n"
                + "\n".join(f"- `{s.name}` : {s.description}" for s in self.skills.values())
            )
        return "\n\n".join(parts)
