"""Current-catalogue discovery; do not advertise complete historical coverage."""

from legalize.fetcher.base import NormDiscovery
from legalize.fetcher.mx.client import PILOT_IDS


class MexicoDiscovery(NormDiscovery):
    def discover_all(self, client, **kwargs):
        if client is None:
            yield from PILOT_IDS
        else:
            yield from client.discover_metadata()

    def discover_daily(self, client, target_date, **kwargs):
        raise NotImplementedError(
            "Historical/daily discovery is not validated for the Mexico pilot"
        )
