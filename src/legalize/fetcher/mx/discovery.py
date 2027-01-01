"""Explicit pilot discovery; do not advertise complete daily coverage."""

from legalize.fetcher.base import NormDiscovery
from legalize.fetcher.mx.client import PILOT_IDS


class MexicoDiscovery(NormDiscovery):
    def discover_all(self, client, **kwargs):
        yield from PILOT_IDS

    def discover_daily(self, client, target_date, **kwargs):
        raise NotImplementedError(
            "Historical/daily discovery is not validated for the Mexico pilot"
        )
