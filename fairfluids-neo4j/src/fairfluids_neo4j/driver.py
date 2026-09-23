"""Official Neo4j driver wrapper with bounded batches and transient retries."""

from __future__ import annotations

import logging
import os
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

from dotenv import load_dotenv
from neo4j import GraphDatabase
from neo4j.exceptions import TransientError

from .cypher import SCHEMA_STATEMENTS

LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True)
class Neo4jConfig:
    uri: str
    user: str
    password: str
    database: str = "neo4j"
    batch_size: int = 1000
    max_retries: int = 5
    retry_base_seconds: float = 0.25
    connection_timeout: float = 10.0

    def __post_init__(self) -> None:
        if not self.uri:
            raise ValueError("Neo4j URI must not be empty")
        if not self.user:
            raise ValueError("Neo4j user must not be empty")
        if not self.password:
            raise ValueError("Neo4j password must not be empty")
        if self.batch_size < 1:
            raise ValueError("batch_size must be at least 1")
        if self.max_retries < 0:
            raise ValueError("max_retries must not be negative")

    @classmethod
    def from_env(
        cls,
        env_file: str | Path | None = None,
        *,
        batch_size: int | None = None,
    ) -> "Neo4jConfig":
        if env_file is not None:
            load_dotenv(env_file)
        else:
            load_dotenv()
        auth = os.getenv("NEO4J_AUTH", "")
        auth_user, separator, auth_password = auth.partition("/")
        return cls(
            uri=os.getenv("NEO4J_URI", "bolt://localhost:7687"),
            user=os.getenv("NEO4J_USER", auth_user if separator else "neo4j"),
            password=os.getenv("NEO4J_PASSWORD", auth_password if separator else ""),
            database=os.getenv("NEO4J_DATABASE", "neo4j"),
            batch_size=(
                batch_size
                if batch_size is not None
                else int(os.getenv("FAIRFLUIDS_NEO4J_BATCH_SIZE", "1000"))
            ),
            max_retries=int(os.getenv("FAIRFLUIDS_NEO4J_MAX_RETRIES", "5")),
            retry_base_seconds=float(
                os.getenv("FAIRFLUIDS_NEO4J_RETRY_BASE_SECONDS", "0.25")
            ),
            connection_timeout=float(os.getenv("NEO4J_CONNECTION_TIMEOUT", "10")),
        )


def _chunks(
    rows: Sequence[Mapping[str, Any]], size: int
) -> Iterable[Sequence[Mapping[str, Any]]]:
    for start in range(0, len(rows), size):
        yield rows[start : start + size]


class Neo4jConnection:
    def __init__(self, config: Neo4jConfig):
        self.config = config
        self._driver = GraphDatabase.driver(
            config.uri,
            auth=(config.user, config.password),
            connection_timeout=config.connection_timeout,
        )

    def __enter__(self) -> "Neo4jConnection":
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def close(self) -> None:
        self._driver.close()

    def verify_connectivity(self) -> None:
        self._driver.verify_connectivity()

    def init_schema(self) -> None:
        with self._driver.session(database=self.config.database) as session:
            for statement in SCHEMA_STATEMENTS:
                session.run(statement).consume()

    def _write_once(self, query: str, rows: Sequence[Mapping[str, Any]]) -> None:
        with self._driver.session(database=self.config.database) as session:
            with session.begin_transaction() as transaction:
                transaction.run(query, rows=list(rows)).consume()
                transaction.commit()

    def execute_batch(
        self,
        query: str,
        rows: Sequence[Mapping[str, Any]],
        *,
        batch_size: int | None = None,
    ) -> int:
        """Execute all rows in bounded transactions and retry transient errors."""

        if not rows:
            return 0
        size = batch_size or self.config.batch_size
        if size < 1:
            raise ValueError("batch_size must be at least 1")

        written = 0
        for batch in _chunks(rows, size):
            for attempt in range(self.config.max_retries + 1):
                try:
                    self._write_once(query, batch)
                    written += len(batch)
                    break
                except TransientError:
                    if attempt >= self.config.max_retries:
                        raise
                    delay = self.config.retry_base_seconds * (2**attempt)
                    LOGGER.warning(
                        "Transient Neo4j failure; retrying batch in %.2fs "
                        "(attempt %d/%d)",
                        delay,
                        attempt + 1,
                        self.config.max_retries,
                    )
                    time.sleep(delay)
        return written

    def execute(
        self, query: str, parameters: Mapping[str, Any] | None = None
    ) -> None:
        with self._driver.session(database=self.config.database) as session:
            session.run(query, parameters or {}).consume()

    def query(
        self, query: str, parameters: Mapping[str, Any] | None = None
    ) -> list[dict[str, Any]]:
        with self._driver.session(database=self.config.database) as session:
            result = session.run(query, parameters or {})
            return [record.data() for record in result]


__all__ = ["Neo4jConfig", "Neo4jConnection"]
