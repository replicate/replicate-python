import base64
import hmac
import time
from hashlib import sha256

import httpx
import pytest
import respx
from httpx import Request

import replicate
from replicate.client import Client
from replicate.webhook import (
    InvalidSecretKeyError,
    InvalidSignatureError,
    InvalidTimestampError,
    MissingWebhookBodyError,
    MissingWebhookHeaderError,
    WebhookSigningSecret,
)


@pytest.fixture
def webhook_signing_secret():
    # This is a test secret and should not be used in production
    return WebhookSigningSecret(key="whsec_MfKQ9r8GKYqrTwjUPD8ILPZIo2LaLaSw")


@pytest.mark.asyncio
@pytest.mark.parametrize("async_flag", [True, False])
@respx.mock
async def test_get_webhook_secret(async_flag, webhook_signing_secret):
    respx.get("https://api.replicate.com/v1/webhooks/default/secret").mock(
        return_value=httpx.Response(200, json={"key": webhook_signing_secret.key})
    )

    client = Client(api_token="test-token")

    if async_flag:
        secret = await client.webhooks.default.async_secret()
    else:
        secret = client.webhooks.default.secret()

    assert isinstance(secret, WebhookSigningSecret)
    assert secret.key == webhook_signing_secret.key

    body = '{"test": 2432232314}'
    headers = {
        "Content-Type": "application/json",
        "Webhook-ID": "msg_p5jXN8AQM9LWM0D4loKWxJek",
        "Webhook-Timestamp": "1614265330",
        "Webhook-Signature": "v1,g0hM9SsE+OTPJTGt/tmIKtSyZlE3uFJELVlNIOLJ1OE=",
    }

    request = Request(
        method="POST",
        url="http://test.host/webhook",
        headers=headers,
        content=body.encode(),
    )

    client.webhooks.validate(request=request, secret=secret)


def test_validate_webhook_invalid_signature(webhook_signing_secret):
    headers = {
        "Content-Type": "application/json",
        "Webhook-ID": "msg_p5jXN8AQM9LWM0D4loKWxJek",
        "Webhook-Timestamp": "1614265330",
        "Webhook-Signature": "v1,invalid_signature",
    }
    body = '{"test": 2432232314}'

    with pytest.raises(InvalidSignatureError, match="Webhook signature is invalid"):
        replicate.webhooks.validate(
            headers=headers, body=body, secret=webhook_signing_secret
        )


def test_validate_webhook_missing_webhook_id(webhook_signing_secret):
    headers = {
        "Content-Type": "application/json",
    }
    body = '{"test": 2432232314}'

    with pytest.raises(MissingWebhookHeaderError, match="Missing webhook id"):
        replicate.webhooks.validate(
            headers=headers, body=body, secret=webhook_signing_secret
        )


def test_validate_webhook_invalid_secret():
    headers = {
        "Content-Type": "application/json",
        "Webhook-ID": "msg_p5jXN8AQM9LWM0D4loKWxJek",
        "Webhook-Timestamp": "1614265330",
        "Webhook-Signature": "v1,invalid_signature",
    }
    body = '{"test": 2432232314}'

    with pytest.raises(InvalidSecretKeyError, match="Invalid secret key format"):
        replicate.webhooks.validate(
            headers=headers,
            body=body,
            secret=WebhookSigningSecret(key="invalid_secret_format"),
        )


def test_validate_webhook_missing_headers(webhook_signing_secret):
    headers = None
    body = '{"test": 2432232314}'

    with pytest.raises(MissingWebhookHeaderError, match="Missing webhook headers"):
        replicate.webhooks.validate(
            headers=headers,  # type: ignore
            body=body,
            secret=webhook_signing_secret,
        )


def test_validate_webhook_missing_body(webhook_signing_secret):
    headers = {
        "Content-Type": "application/json",
        "Webhook-ID": "msg_p5jXN8AQM9LWM0D4loKWxJek",
        "Webhook-Timestamp": "1614265330",
        "Webhook-Signature": "v1,g0hM9SsE+OTPJTGt/tmIKtSyZlE3uFJELVlNIOLJ1OE=",
    }
    body = None

    with pytest.raises(MissingWebhookBodyError, match="Missing webhook body"):
        replicate.webhooks.validate(
            headers=headers,
            body=body,  # type: ignore
            secret=webhook_signing_secret,
        )


@pytest.mark.parametrize(
    "timestamp_offset, timestamp_invalid",
    [
        (-3601, True),  # 1 hour and 1 second in the past
        (3601, True),  # 1 hour and 1 second in the future
        (-3599, False),  # 59 minutes and 59 seconds in the past (valid)
        (3599, False),  # 59 minutes and 59 seconds in the future (valid)
    ],
)
def test_validate_webhook_timestamp(
    webhook_signing_secret, timestamp_offset, timestamp_invalid
):
    current_time = int(time.time())
    timestamp = str(current_time + timestamp_offset)

    headers = {
        "Content-Type": "application/json",
        "Webhook-ID": "msg_p5jXN8AQM9LWM0D4loKWxJek",
        "Webhook-Timestamp": timestamp,
        "Webhook-Signature": "v1,invalid_signature",
    }
    body = '{"test": 2432232314}'

    with pytest.raises(
        (InvalidTimestampError if timestamp_invalid else InvalidSignatureError),
    ):
        replicate.webhooks.validate(
            headers=headers,
            body=body,
            secret=webhook_signing_secret,
            tolerance=3600,
        )


def _signed_headers(secret, body, timestamp=None, signature_prefix=""):
    webhook_id = "msg_p5jXN8AQM9LWM0D4loKWxJek"
    timestamp = timestamp or str(int(time.time()))
    key = base64.b64decode(secret.key.split("_")[1])
    digest = hmac.new(key, f"{webhook_id}.{timestamp}.{body}".encode(), sha256).digest()
    signature = f"{signature_prefix}v1,{base64.b64encode(digest).decode()}"
    return {
        "Webhook-ID": webhook_id,
        "Webhook-Timestamp": timestamp,
        "Webhook-Signature": signature,
    }


@pytest.mark.parametrize(
    "signature_prefix",
    ["", "v2,abc ", "garbage ", "v1,abc "],
    ids=["single", "unknown-version", "malformed", "bad-base64"],
)
def test_validate_webhook_ignores_unusable_signatures(
    webhook_signing_secret, signature_prefix
):
    body = '{"test": 2432232314}'
    headers = _signed_headers(
        webhook_signing_secret, body, signature_prefix=signature_prefix
    )

    replicate.webhooks.validate(
        headers=headers, body=body, secret=webhook_signing_secret
    )


@pytest.mark.parametrize("signature", ["v1,abc", "garbage", "v2,abc", ","])
def test_validate_webhook_unusable_signature_is_invalid(
    webhook_signing_secret, signature
):
    body = '{"test": 2432232314}'
    headers = _signed_headers(webhook_signing_secret, body)
    headers["Webhook-Signature"] = signature

    with pytest.raises(InvalidSignatureError, match="Webhook signature is invalid"):
        replicate.webhooks.validate(
            headers=headers, body=body, secret=webhook_signing_secret
        )


def test_validate_webhook_non_numeric_timestamp(webhook_signing_secret):
    body = '{"test": 2432232314}'
    headers = _signed_headers(webhook_signing_secret, body, timestamp="not-a-time")

    with pytest.raises(InvalidTimestampError, match="Invalid webhook timestamp"):
        replicate.webhooks.validate(
            headers=headers,
            body=body,
            secret=webhook_signing_secret,
            tolerance=300,
        )


def test_validate_webhook_invalid_secret_does_not_leak_key():
    secret = WebhookSigningSecret(key="not-a-whsec-key-value")
    headers = {
        "Webhook-ID": "msg_p5jXN8AQM9LWM0D4loKWxJek",
        "Webhook-Timestamp": "1614265330",
        "Webhook-Signature": "v1,abc=",
    }

    with pytest.raises(InvalidSecretKeyError) as excinfo:
        replicate.webhooks.validate(headers=headers, body='{"test": 1}', secret=secret)
    assert secret.key not in str(excinfo.value)
