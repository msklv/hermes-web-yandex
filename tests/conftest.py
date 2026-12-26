"""Load the plugin as a package with minimal Hermes stand-ins."""

import importlib.util
import os
import sys
import types
from pathlib import Path

# --- minimal stand-ins for the Hermes runtime -------------------------------
ws_prov = types.ModuleType("agent.web_search_provider")


class WebSearchProvider:
    name = "base"


def get_provider_env(name: str) -> str:
    return os.getenv(name, "")


ws_prov.WebSearchProvider = WebSearchProvider
ws_prov.get_provider_env = get_provider_env

agent = types.ModuleType("agent")
agent.web_search_provider = ws_prov
sys.modules["agent"] = agent
sys.modules["agent.web_search_provider"] = ws_prov

path = Path(__file__).resolve().parents[1] / "__init__.py"
spec = importlib.util.spec_from_file_location("hermes_plugins.web__yandex", path)
plugin = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = plugin
spec.loader.exec_module(plugin)
