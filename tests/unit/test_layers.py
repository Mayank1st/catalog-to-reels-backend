"""The call rules: route -> service -> repository -> model, and workers call services, agents, media and integrations."""
import ast

import pytest
from conftest import ROOT

APP = ROOT / "app"
FORBIDDEN = {
    "api": ["app.repositories", "app.agents", "app.integrations", "app.media", "app.workers", "sqlalchemy.select", "app.db.session.write"],
    "services": ["fastapi", "starlette", "app.api", "sqlalchemy.select", "sqlalchemy.update"],
    "repositories": ["app.api", "app.services", "app.workers", "app.agents", "app.integrations", "app.media"],
    "models": ["app.api", "app.services", "app.workers", "app.repositories"],
    "agents": ["app.api", "app.services", "app.workers", "app.repositories", "app.db", "app.models"],
    "media": ["app.api", "app.services", "app.workers", "app.repositories", "app.db", "app.models"],
    "integrations": ["app.api", "app.services", "app.workers", "app.repositories", "app.db", "app.models"],
    "workers": ["app.api", "app.repositories", "app.db", "sqlalchemy"],
}


def imports(path):
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.Import):
            yield from (a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom):
            yield from (f"{node.module}.{a.name}" for a in node.names)


@pytest.mark.parametrize("layer", FORBIDDEN)
def test_no_layer_reaches_past_its_neighbour(layer):
    for path in (APP / layer).rglob("*.py"):
        for name in imports(path):
            assert not any(name == f or name.startswith(f + ".") for f in FORBIDDEN[layer]), f"{path.relative_to(ROOT)} imports {name}"
