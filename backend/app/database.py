"""SQLAlchemy 2.x database engine, SQLite WAL+secure_delete pragmas, and Fail-Closed tenant guard."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from sqlalchemy import Engine, create_engine, event
from sqlalchemy.orm import DeclarativeBase, ORMExecuteState, Session, sessionmaker, with_loader_criteria


class TenantContextMissingError(RuntimeError):
    """Fail-Closed error raised when an ORM query touches a tenant-scoped table without workspace_id."""


class Base(DeclarativeBase):
    pass


class TenantScopedMixin:
    """Marker mixin for every table that carries workspace_id and requires strict row-level isolation."""


def _configure_sqlite_pragmas(dbapi_conn: Any, _conn_record: Any) -> None:
    cur = dbapi_conn.cursor()
    try:
        cur.execute("PRAGMA journal_mode=WAL;")
        cur.execute("PRAGMA foreign_keys=ON;")
        cur.execute("PRAGMA secure_delete=ON;")
        cur.execute("PRAGMA busy_timeout=30000;")
        cur.execute("PRAGMA synchronous=NORMAL;")
    finally:
        cur.close()


def _install_tenant_guard(session_factory: sessionmaker[Session]) -> None:
    @event.listens_for(session_factory, "do_orm_execute")
    def _enforce_workspace_tenant_isolation(execute_state: ORMExecuteState) -> None:
        if not (execute_state.is_select or execute_state.is_update or execute_state.is_delete):
            return
        if execute_state.is_column_load or execute_state.is_relationship_load:
            return
        if execute_state.execution_options.get("allow_system_bypass") is True:
            return

        # Detect all TenantScopedMixin entities touched by this ORM statement
        tenant_classes = [
            mapper.class_
            for mapper in execute_state.all_mappers
            if issubclass(mapper.class_, TenantScopedMixin)
        ]
        if not tenant_classes:
            return

        wid = execute_state.execution_options.get("workspace_id") or execute_state.session.info.get("workspace_id")
        if not wid or not isinstance(wid, str):
            raise TenantContextMissingError(
                "Refused ORM execution on tenant-scoped entity without workspace_id context"
            )

        if execute_state.is_select:
            stmt = execute_state.statement
            for cls in tenant_classes:
                stmt = stmt.options(
                    with_loader_criteria(
                        cls,
                        lambda c: c.workspace_id == wid,
                        include_aliases=True,
                        track_closure_variables=True,
                    )
                )
            execute_state.statement = stmt
        elif execute_state.is_update or execute_state.is_delete:
            stmt = execute_state.statement
            for cls in tenant_classes:
                if hasattr(cls, "workspace_id"):
                    stmt = stmt.where(cls.workspace_id == wid)
            execute_state.statement = stmt


def build_engine(database_url: str) -> Engine:
    is_sqlite = database_url.startswith("sqlite")
    if is_sqlite and database_url not in ("sqlite://", "sqlite:///:memory:"):
        raw_path = database_url.replace("sqlite:///", "", 1)
        Path(raw_path).parent.mkdir(parents=True, exist_ok=True)
    connect_args = {"check_same_thread": False, "timeout": 30} if is_sqlite else {}
    eng = create_engine(database_url, future=True, connect_args=connect_args, pool_pre_ping=True)
    if is_sqlite:
        event.listen(eng, "connect", _configure_sqlite_pragmas)
    return eng


def build_session_factory(engine: Engine) -> sessionmaker[Session]:
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)
    _install_tenant_guard(factory)
    return factory
