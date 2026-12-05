from alembic import command
from alembic.config import Config


def test_migrations_match_models(tmp_path):
    """Upgrading an empty DB to head must give exactly the models' schema."""
    config = Config("alembic.ini")
    config.set_main_option("sqlalchemy.url", f"sqlite:///{tmp_path / 'm.db'}")
    config.attributes["configure_logger"] = False
    command.upgrade(config, "head")
    command.check(config)  # raises if autogenerate would find changes
    command.downgrade(config, "base")
