from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    bot_token: str = Field(..., alias="BOT_TOKEN")

    database_url: str = Field(..., alias="DATABASE_URL")
    legacy_sqlite_url: str | None = Field(
        default=None,
        alias="LEGACY_SQLITE_URL",
    )

    remnawave_internal_squad_uuid: str | None = Field(
        default=None,
        alias="REMNAWAVE_INTERNAL_SQUAD_UUID",
    )
    remnawave_base_url: str = Field(..., alias="REMNAWAVE_BASE_URL")
    remnawave_api_key: str = Field(..., alias="REMNAWAVE_API_KEY")

    admin_ids_raw: str = Field("", alias="ADMIN_IDS")

    app_name: str = "subscription-service"
    debug: bool = Field(False, alias="DEBUG")

    @property
    def admin_ids(self) -> set[int]:
        if not self.admin_ids_raw.strip():
            return set()

        return {
            int(value.strip())
            for value in self.admin_ids_raw.split(",")
            if value.strip().isdigit()
        }


settings = Settings()
