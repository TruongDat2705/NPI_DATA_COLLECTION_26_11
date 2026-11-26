import sqlite3
import os
import sys
from pathlib import Path


class Database:
    def __init__(self, database_path):
        self.database_path = Path(
            database_path
        )

        self.database_path.parent.mkdir(
            parents=True,
            exist_ok=True,
        )

    def connect(self):
        connection = sqlite3.connect(
            self.database_path,
            timeout=30,
        )

        connection.row_factory = (
            sqlite3.Row
        )

        connection.execute(
            "PRAGMA foreign_keys = ON"
        )

        connection.execute(
            "PRAGMA journal_mode = WAL"
        )

        return connection


def get_application_root():
    configured_root = os.getenv(
        "NPI_APP_ROOT",
        "",
    ).strip()

    if configured_root:
        return Path(
            configured_root
        ).resolve()

    if getattr(
        sys,
        "frozen",
        False,
    ):
        return Path(
            sys.executable
        ).resolve().parent

    return Path(
        __file__
    ).resolve().parent.parent


PROJECT_ROOT = get_application_root()

DATABASE_PATH = (
    PROJECT_ROOT
    / "data"
    / "npi_requests.db"
)


def get_connection():
    database = Database(
        DATABASE_PATH
    )

    return database.connect()