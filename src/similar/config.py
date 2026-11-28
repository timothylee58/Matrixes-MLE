from urllib.parse import quote

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")
    postgres_port: int = 5432
    rabbitmq_port: int = 5672
    database_url: str | None = None
    rabbitmq_url: str | None = None
    postgres_password: SecretStr | None = None
    rabbitmq_password: SecretStr | None = None
    queue_name: str = "company-events"
    dlq_name: str = "company-events.rejected"
    embedding_backend: str = "hash"
    prefetch: int = Field(default=16, ge=1, le=256)

    @property
    def db_url(self):
        if self.database_url:
            return self.database_url
        if self.postgres_password is None:
            raise ValueError("Run scripts/init_env.py or configure DATABASE_URL")
        password = quote(self.postgres_password.get_secret_value(), safe="")
        return f"postgresql://postgres:{password}@localhost:{self.postgres_port}/companies"

    @property
    def amqp_url(self):
        if self.rabbitmq_url:
            return self.rabbitmq_url
        if self.rabbitmq_password is None:
            raise ValueError("Run scripts/init_env.py or configure RABBITMQ_URL")
        password = quote(self.rabbitmq_password.get_secret_value(), safe="")
        return f"amqp://matrixes:{password}@localhost:{self.rabbitmq_port}/"
