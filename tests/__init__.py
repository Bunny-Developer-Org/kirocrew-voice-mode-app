"""The offline suite never calls a vendor: the 'Improve my prompts' HTTP client is replaced before any test runs.
A session built without an injected client therefore falls back to the verbatim transcript (reason
error:OfflineTestNetwork); tests of the cleanup itself inject their own fake client."""

from backend import prompt_cleanup as _cleanup


class OfflineTestNetwork(RuntimeError):
    pass


async def _no_network(method, url, headers, json, timeout):
    raise OfflineTestNetwork("vendor HTTP is disabled in the offline suite")


_cleanup.aiohttp_http = _no_network
