import sys
from unittest.mock import Mock

from agent.web_search_provider import WebSearchProvider


def test_register():
    plugin = sys.modules["hermes_plugins.web__yandex"]
    ctx = Mock()
    plugin.register(ctx)
    ctx.register_web_search_provider.assert_called_once()
    instance = ctx.register_web_search_provider.call_args.args[0]
    assert isinstance(instance, WebSearchProvider)
    assert instance.name == "yandex"
    assert instance.supports_search() and not instance.supports_extract()
