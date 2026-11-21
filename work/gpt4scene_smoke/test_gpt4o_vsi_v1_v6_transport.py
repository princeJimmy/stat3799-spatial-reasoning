import json
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest
import requests

import gpt4o_vsi_v1_v6_transport as revised


def client(post):
    return SimpleNamespace(post=post, RequestException=requests.RequestException, Timeout=requests.Timeout,
                           ConnectionError=requests.ConnectionError, exceptions=requests.exceptions)


def test_timeout_is_the_only_request_change():
    fake = client(Mock())
    fake.post.return_value = SimpleNamespace(status_code=200, headers={'x-ratelimit-limit-tokens':'5000'},
        text=json.dumps(dict(model='fixture', choices=[dict(finish_reason='stop', message=dict(content='5'))])))
    t = revised.transport
    with patch.object(t, 'requests', fake):
        prior = t.transmit(b'frozen body', 'dummy')
        old = fake.post.call_args
        with revised.enforce_timeout():
            new = t.transmit(b'frozen body', 'dummy')
        assert t.requests is fake
    assert t.requests is requests
    assert fake.post.call_count == 2 and new == prior
    args, kwargs = fake.post.call_args
    assert old.kwargs['timeout'] == (20,180)
    assert args == old.args and kwargs == dict(old.kwargs, timeout=(180,180))


@pytest.mark.parametrize('exc', [requests.ConnectTimeout, requests.ReadTimeout])
def test_timeout_preserves_exception_type_and_retry_policy(exc):
    t = revised.transport
    fake = client(Mock(side_effect=exc()))
    with patch.object(t, 'requests', fake), revised.enforce_timeout():
        failure = t.transmit(b'payload', 'dummy')
    assert fake.post.call_count == 1
    assert failure['error'] == exc.__name__ and failure['retry_class'] == 'server'
    assert failure['http_status'] is None and failure['usage'] is None
    assert t.may_retry([failure], 'main')


def test_no_shortening_of_longer_timeout():
    post = Mock()
    revised._TimeoutClient(client(post)).post('fixture', timeout=(240,300))
    post.assert_called_once_with('fixture', timeout=(240,300))
