import argparse
import hashlib
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from sqlalchemy import Column, DateTime, MetaData, String, Table, create_engine, insert, select
from sqlalchemy.engine import Engine, URL

from app.db import models as _models
from app.db.database import Base, engine


_migration_metadata = MetaData()
_migration_runs = Table(
    "legacy_data_migrations",
    _migration_metadata,
    Column("source_sha256", String(64), primary_key=True),
    Column("migrated_at", DateTime, nullable=False),
)
_required_source_tables = {"auth_users", "auth_store_migrations", "leads"}
_batch_size = 500


def migrate_sqlite_database(source_path: Path, target_engine: Engine) -> dict[str, Any]:
    if not source_path.is_file():
        raise FileNotFoundError(f"Arquivo SQLite não encontrado: {source_path}")

    source_hash = _sha256_file(source_path)
    source_engine = _create_sqlite_engine(source_path)
    try:
        source_metadata = MetaData()
        source_metadata.reflect(bind=source_engine)
        source_tables = source_metadata.tables

        missing_tables = _required_source_tables - set(source_tables)
        if missing_tables:
            missing = ", ".join(sorted(missing_tables))
            raise RuntimeError(f"O SQLite de origem não contém as tabelas necessárias: {missing}.")

        unknown_tables = set(source_tables) - set(Base.metadata.tables) - {"sqlite_sequence"}
        if unknown_tables:
            unknown = ", ".join(sorted(unknown_tables))
            raise RuntimeError(f"Há tabelas SQLite sem modelo correspondente; migração cancelada: {unknown}.")

        Base.metadata.create_all(bind=target_engine)
        _migration_metadata.create_all(bind=target_engine)

        row_counts: dict[str, int] = {}
        with source_engine.connect() as source_connection, target_engine.begin() as target_connection:
            already_migrated = target_connection.scalar(
                select(_migration_runs.c.source_sha256).where(
                    _migration_runs.c.source_sha256 == source_hash
                )
            )
            if already_migrated:
                return {"already_migrated": True, "row_counts": {}}

            populated_tables = []
            for table in Base.metadata.sorted_tables:
                if target_connection.scalar(select(table).limit(1)) is not None:
                    populated_tables.append(table.name)
            if populated_tables:
                names = ", ".join(sorted(populated_tables))
                raise RuntimeError(
                    f"O PostgreSQL já contém dados nas tabelas {names}; "
                    "a migração foi cancelada sem sobrescrevê-los."
                )

            for target_table in Base.metadata.sorted_tables:
                source_table = source_tables.get(target_table.name)
                if source_table is None:
                    continue

                common_columns = [
                    column.name
                    for column in target_table.columns
                    if column.name in source_table.c
                ]
                if not common_columns:
                    continue

                source_query = select(
                    *(source_table.c[column_name] for column_name in common_columns)
                )
                copied = 0
                batch = []
                for row in source_connection.execute(source_query).mappings():
                    batch.append({column_name: row[column_name] for column_name in common_columns})
                    if len(batch) == _batch_size:
                        target_connection.execute(insert(target_table), batch)
                        copied += len(batch)
                        batch.clear()

                if batch:
                    target_connection.execute(insert(target_table), batch)
                    copied += len(batch)
                row_counts[target_table.name] = copied

            target_connection.execute(
                insert(_migration_runs).values(
                    source_sha256=source_hash,
                    migrated_at=datetime.now(timezone.utc).replace(tzinfo=None),
                )
            )

        return {"already_migrated": False, "row_counts": row_counts}
    finally:
        source_engine.dispose()


def _create_sqlite_engine(source_path: Path) -> Engine:
    return create_engine(
        URL.create("sqlite", database=str(source_path.resolve()))
    )


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source_file:
        for chunk in iter(lambda: source_file.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Migra os dados de um SQLite de produção para o PostgreSQL configurado."
    )
    parser.add_argument("--source", required=True, type=Path)
    args = parser.parse_args()

    if engine.dialect.name != "postgresql":
        raise RuntimeError("A migração exige um DATABASE_URL PostgreSQL.")

    result = migrate_sqlite_database(args.source, engine)
    if result["already_migrated"]:
        print("Este arquivo SQLite já foi migrado anteriormente.")
        return

    copied = ", ".join(
        f"{table}: {count}" for table, count in sorted(result["row_counts"].items())
    )
    print(f"Migração concluída. Linhas copiadas por tabela: {copied or 'nenhuma'}.")


if __name__ == "__main__":
    main()
