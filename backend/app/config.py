import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Settings:
    database_url: str = os.environ.get(
        "DATABASE_URL", "postgresql://hotel:hotel@127.0.0.1:5432/derycode_hotel"
    )
    # Tokens are signed with this, so a stolen token cannot be forged without it.
    secret: str = os.environ.get("HOTEL_API_SECRET", "")
    token_ttl_minutes: int = int(os.environ.get("HOTEL_TOKEN_TTL_MINUTES", "720"))
    # A hotel is a small, known set of machines: refuse to start without a secret.
    require_auth: bool = os.environ.get("HOTEL_REQUIRE_AUTH", "1") != "0"


settings = Settings()
