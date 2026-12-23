# SPDX-License-Identifier: MPL-2.0
"""With `EXCHANGE_TEST_STORE=postgres`, the same tests keep their records there.

See `test_postgres.py` for `EXCHANGE_TEST_DATABASE`, which is needed too. Every
`Store(folder)` then opens tables of its own. Tests about the SQLite file are left out.
"""

import os
from pathlib import Path

import pytest

from app.services.exchange import postgres, proposals, store

ON = os.environ.get("EXCHANGE_TEST_STORE") == "postgres"
FOLDER = Path(os.environ["EXCHANGE_TEST_DATABASE"]) if ON else Path("/")
# They are about the file, about SQLite's loose types, or repeated in `test_postgres.py`.
ONLY_SQLITE = {
    "test_store.py": None,
    "test_atomic_kill.py": None,
    "test_backup.py": None,
    "test_postgres.py": None,
    "test_failures.py": {"test_permanent_database_fault_is_not_called_retryable"},
    "test_claims.py": {"test_due_time_corruption[x]", "test_due_time_corruption[1.5]"},
    "test_liveness.py": {"test_the_database_itself_refuses_a_second_withdrawal"},
    "test_proposals.py": {"test_proposals_cannot_be_changed_or_removed"},
}
_BOOM = "CREATE TRIGGER boom BEFORE INSERT ON "


def _in_postgres(sql: str) -> str:
    """The few statements with which tests prepare a fault or look at the tables."""
    if sql.startswith(_BOOM):
        table = sql[len(_BOOM) :].split()[0]
        return (
            "DO $do$ BEGIN CREATE FUNCTION boom() RETURNS trigger LANGUAGE plpgsql AS"
            " $$ BEGIN RAISE unique_violation; END $$; CREATE TRIGGER boom BEFORE"
            f" INSERT ON {table} FOR EACH ROW EXECUTE FUNCTION boom(); END $do$"
        )
    return {
        "DROP TRIGGER boom": "DROP FUNCTION boom CASCADE",
        "DROP TRIGGER IF EXISTS events_no_update": "ALTER TABLE events"
        " DISABLE TRIGGER events_append",
        "PRAGMA table_info(operations)": "SELECT 0, column_name FROM"
        " information_schema.columns WHERE table_name='operations'"
        " AND table_schema=current_schema()",
    }.get(sql, sql)


MADE: set[str] = set()


def _switch(module, name, patch):
    local = getattr(module, name)

    class Switched(local):
        def __new__(cls, root):
            if cls is not Switched:  # another store that builds on this one
                return super().__new__(cls)
            path = local(root).path  # its rules for the folder still apply
            space = "t" + store.sha(str(root).encode())[:20]
            if space not in MADE:
                postgres.prepare(FOLDER / "admin.json", space, "service")
                MADE.add(space)
            # As the owner, since some tests damage the tables on purpose.
            found = postgres.PostgresStore(FOLDER / "admin.json", space, True)
            found.path = path
            return found

    patch.setattr(module, name, Switched)


if ON:
    _patch = pytest.MonkeyPatch()
    _switch(proposals, "ProposalStore", _patch)
    _switch(store, "Store", _patch)
    _plain = postgres.Connection.execute
    _patch.setattr(
        postgres.Connection,
        "execute",
        lambda self, sql, values=(): _plain(self, _in_postgres(sql), values),
    )


@pytest.fixture(autouse=ON)
def _tables_go_with_the_test():
    yield
    if MADE:
        raw = postgres._open(FOLDER / "admin.json")
        try:
            for space in sorted(MADE):
                raw.cursor().execute(f"DROP SCHEMA {space} CASCADE")
                raw.commit()
        finally:
            raw.close()
        MADE.clear()


def pytest_collection_modifyitems(items):
    if not ON:
        return
    for item in items:
        left_out = ONLY_SQLITE.get(item.path.name, set())
        if item.path.parent == Path(__file__).parent and (
            left_out is None or item.name in left_out
        ):
            item.add_marker(pytest.mark.skip(reason="only for SQLite"))
