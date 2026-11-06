"""Who is calling: a hospital agent (signed with its IAM credentials) or an HSPL user."""

import base64
import hmac

from settings import env, user_prefix


def hospital_from_caller(event: dict):
    """Map the signed caller to a hospital ID, e.g. user ehcms-sync-proto-hosp001 -> HOSP001.

    API Gateway has already verified the AWS signature (IAM auth), so the user ARN
    here is trustworthy. Returns None for anyone who is not a hospital agent.
    """
    iam = event.get("requestContext", {}).get("authorizer", {}).get("iam", {})
    arn = iam.get("userArn") or ""
    if ":user/" not in arn:
        return None
    user = arn.rsplit("/", 1)[-1]
    if not user.startswith(user_prefix()):
        return None
    hospital = user[len(user_prefix()):].upper()
    return hospital or None


def dashboard_allowed(event: dict) -> bool:
    """HTTP Basic authentication for the HSPL dashboard (prototype only)."""
    header = (event.get("headers") or {}).get("authorization", "")
    if not header.lower().startswith("basic "):
        return False
    try:
        user, _, password = base64.b64decode(header[6:]).decode("utf-8").partition(":")
    except (ValueError, UnicodeDecodeError):
        return False
    expected_user = env("DASHBOARD_USER", "hspl")
    expected_password = env("DASHBOARD_PASSWORD")
    if not expected_password:
        return False
    return (hmac.compare_digest(user, expected_user)
            and hmac.compare_digest(password, expected_password))
