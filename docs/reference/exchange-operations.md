# Operate the Exchange

This page is for the person who runs the [exchange with a buyer](../features/supplier-exchange.md). It covers where records are kept, backup, restore, password changes and recovery.

## Where the records are

| Part | SQLite, the default | PostgreSQL |
|---|---|---|
| Decisions, steps and history | `exchange.db` and `proposals.db` in `EXCHANGE_ROOT` | One schema named `exchange` |
| Orders and products | `material/` in `EXCHANGE_ROOT` | The same folder |
| Hosts | One | Studio and worker may run on different hosts if both reach the database and the folder, and if their clocks agree within a few seconds. Claims on a step are compared by time |

Both kinds accept only additions to the history. In PostgreSQL the service also has no right to change or remove it, and the tables stop their owner too.

## Set up PostgreSQL

Tested with PostgreSQL 16. The tables need an owner and a separate role for the service.

1. Create a database, an owner and a login role for the service.
2. Write one private file (mode `0600`) for each of the two:

    ```json
    {"host": "db.example", "port": "5432", "database": "exchange",
     "user": "service", "password": "…", "ca": "/etc/idta/db-ca.pem"}
    ```

    `ca` is required for every host other than this one. The server's certificate has to match the host name.

3. Create the tables as the owner. Repeating the command checks them, sets the rights of the service again and names the first differences. Repeat it after an upgrade of PostgreSQL.

    ```bash
    python -m app.services.exchange.backup prepare --admin owner.json --service service
    ```

4. Set `EXCHANGE_DATABASE` to the file of the service. Keep the file of the owner away from the service.

Studio and worker compare the tables at start and refuse to run if a column, default, constraint, index, trigger, rule or function differs, or if the role of the service, or one it can take on, could change the history. They do not compare again while they run.

## Back up

```bash
python -m app.services.exchange.backup save --root "$EXCHANGE_ROOT" --backup /backups/2026-12-22
```

- Add `--database service.json` for PostgreSQL. The exchange can keep running.
- The folder must not exist yet. It is complete only when `manifest.json` is there.
- The command refuses a folder without an exchange. With PostgreSQL, that is what you see when `--database` was forgotten. It also refuses stored files without any record.
- `save` and `check --backup FOLDER` read everything again, compare each digest and replay each history.
- A backup contains orders and products. Protect it like the exchange. It contains no passwords and no keys.
- Signing keys, connector configuration and the received receipts of the worker are separate and need their own backup.

What was decided after the last backup is lost with the database, so the interval decides how much that can be.

## Restore, or move to PostgreSQL

1. Stop Studio and the worker.
2. Create an empty private folder. For PostgreSQL, also create empty tables with `prepare`. Do not reuse a folder that held an exchange in SQLite.
3. Restore. For PostgreSQL, add `--database owner.json`.

    ```bash
    python -m app.services.exchange.backup restore --root NEW_FOLDER --backup /backups/2026-12-22
    ```

4. Point `EXCHANGE_ROOT` and `EXCHANGE_DATABASE` to the new place and start again.

The command refuses a target that already holds an exchange. It compares every digest and replays each history before it writes anything. A backup from SQLite can be restored into PostgreSQL and the other way round.

**If the backup is older than the connectors.** The connectors may still hold offers or contracts that the restored history does not know. The worker does not adopt them. Restart both connectors, then let the worker register their new lifetime. Nothing is published by itself then: an approver chooses **Publish approved revision** for each product. Receipts that the buyer signed in between stay valid, but this history no longer lists them.

## Change the password

1. Change the password of the role in PostgreSQL.
2. Write the new settings to a second private file in the same folder and rename it over the old one. The rename leaves no moment without a complete file.

Every transaction reads the file again, so nothing has to be restarted. In between, steps wait and are tried again. If the file stays wrong, they go on waiting: `exchange_store_up` is then 0.

## Watch it

`/metrics` has three values for the exchange. They are totals and name no organisation. Keep `/metrics` on a private network.

| Value | Look into it when |
|---|---|
| `exchange_store_up` | It is 0. The database cannot be reached or did not answer within 3 seconds, or its tables differed when Studio started |
| `exchange_oldest_due_step_seconds` | It stays above about 15 minutes. The worker does not run, or a connector does not answer |
| `exchange_steps{state="…"}` | `rejected` or `conflict` grows |

`/health/readiness` does not depend on the exchange. A failed exchange database must not stop people from editing products.

## Follow one exchange

```bash
python -m app.services.exchange.backup history --root "$EXCHANGE_ROOT" --org ORGANISATION --revision REVISION
```

This prints every step of one revision and every event in order, with its time, as JSON. Add `--database service.json` for PostgreSQL. The start of the revision is enough, as Studio shows it.

The steps contain the identifiers of the contract negotiation, agreement and transfer. Search for them in the logs of the connectors to follow the same exchange there. The output names people and partners, so treat it as confidential.

## When something fails

| What you see | What it means | What to do |
|---|---|---|
| `Exchange store unavailable`, answer 503 | The database cannot be reached, or its tables differ | Check the settings and run `prepare` again, which names a difference |
| A step waits with `store-busy` | Another process held the database for too long, or the connection was lost | Nothing. The step is tried again |
| A step waits with `outcome-unknown` | A request may have been sent, and nobody can prove it | Wait for the reconciliation. If the request never appears, only a withdrawal ends it |
| A step is `rejected` | A connector ended the request | Read the reason in the connector, then ask again with a reason |
| `material_missing` | A stored file is gone | Restore it from a backup |
| `material_mismatch` | A stored file was changed | Move it away and restore it from a backup |

## Limits

- One writer at a time for each exchange, as with SQLite.
- The orders and products stay in a folder. Object storage is not supported.
- There is no distributed tracing. One exchange is followed through its identifiers.
- There is no built-in schedule for backups, and no point-in-time recovery beyond what PostgreSQL offers.
