"""Apply the revision-six timeout to the frozen GPT-4o transport's HTTP client."""
from contextlib import contextmanager
from unittest.mock import patch

import gpt4o_vsi_v1_transport as transport


MIN_TIMEOUT_SECONDS = 180


class _TimeoutClient:
    def __init__(self, client):
        self.client = client

    def post(self, *args, timeout, **kwargs):
        connect, read = timeout
        timeout = (max(connect, MIN_TIMEOUT_SECONDS), max(read, MIN_TIMEOUT_SECONDS))
        return self.client.post(*args, timeout=timeout, **kwargs)

    def __getattr__(self, name):
        # transmit catches the underlying client's exception classes.
        return getattr(self.client, name)


@contextmanager
def enforce_timeout():
    with patch.object(transport, 'requests', _TimeoutClient(transport.requests)):
        yield
