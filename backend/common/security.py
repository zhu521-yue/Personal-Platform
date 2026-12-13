import time

import jwt

from .config import ACCESS_SECONDS, PRIVATE_DIR, require_keys

ISSUER = "myagent-auth"
AUDIENCE = "myagent-api"
ALGORITHM = "RS256"


def read_public_key() -> bytes:
    require_keys()
    return (PRIVATE_DIR / "public.pem").read_bytes()


def verify_access(token: str, public_key: bytes) -> dict:
    try:
        result = jwt.decode_complete(
            token, public_key, algorithms=[ALGORITHM], issuer=ISSUER, audience=AUDIENCE,
            options={"require": ["iss", "aud", "sub", "sid", "iat", "exp", "jti"],
                     "strict_aud": True},
        )
        claims = result["payload"]
        if result["header"].get("typ") != "at+jwt" or not claims["jti"]:
            raise ValueError("Invalid token type or identifier")
        for key in ("sub", "sid"):
            value = claims[key]
            if not (isinstance(value, str) and value.isascii() and value.isdecimal()
                    and 0 < int(value) < 2**63):
                raise ValueError("Invalid identity")
        if (type(claims["exp"]) is not int or type(claims["iat"]) is not int
                or not 0 < claims["exp"] - claims["iat"] <= ACCESS_SECONDS
                or claims["iat"] > time.time()):
            raise ValueError("Invalid lifetime")
        return claims
    except (jwt.InvalidTokenError, TypeError, OverflowError, ValueError) as error:
        raise ValueError("Invalid access token") from error
