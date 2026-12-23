# Operate the Exchange

This page is for the person who runs the [exchange with a buyer](../features/supplier-exchange.md). It covers where records are kept, backup, restore, password changes and recovery. [Run the Exchange Worker](exchange-worker.md) explains how to install the worker itself.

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

### Back up on a schedule

`add` writes the next backup of a series into one existing private folder and removes those beyond the newest `--keep`. Let cron or systemd start it:

```text
*/10 * * * * cd /app/backend && python -m app.services.exchange.backup add --root /srv/exchange --database /etc/idta/service.json --folder /backups/exchange --keep 36
```

This keeps the last six hours. Every backup is a full copy and is read again after writing. The new one is written before the oldest goes, so these 36 need a little more than 37 times the space of the exchange. Keep older ones with a second line, for example once a day into another folder with `--keep 30`. Measure one run first, and choose an interval that is clearly longer. On a Mac with a local disk and SQLite, 1,000 products of 1 MB took 6 s and 5,000 small ones 17 s.

- The folder must be private (mode `0700`) and is for `add` alone. It removes old folders that are named like its own.
- Only one run works at a time. A second one ends with an error. Run `add` for one folder from one host only, because not every network drive passes the lock on. A local disk is the safe choice. Copy the finished backups from there.
- A failed run removes what it wrote and no older backup. What a killed run left is removed by the next one.
- If an old backup cannot be removed, the new one is still written. The command ends with an error that names the folder, until you remove it.
- A new backup must contain every revision, event, decision and file of the last one. If not, the exchange was lost or replaced. The run ends with an error and removes nothing, so a damaged exchange cannot push out the good backups.
- `add` also compares the list and the four history tables of the last backup with their digests. If they are damaged, the error says so. First check that the exchange still has its newest decisions, because the next run cannot notice what only that backup held. Then move it away, and keep it. Only `check` reads everything in a backup.
- The clock must be later than the last backup. If it once ran ahead, run `check` on that backup and then move it away, or start a new folder.
- After you restore an older backup, start a new folder.

**Alarm.** A schedule that stopped reports nothing by itself. Ask for the age from your monitoring, on the host that holds the backups:

```bash
python -m app.services.exchange.backup age --folder /backups/exchange --limit 1200
```

The command ends with 1 if the newest complete backup is older than the limit in seconds, if there is none, or if its time lies in the future. The age counts from the start of the backup, which is the time up to which all decisions are in it.

What was decided after the last backup is lost with the database, so the interval decides how much that can be. Copy the folder to another host. A backup on the same disk is lost with it. `age` does not look inside a backup, so run `check` on the copy.

## Restore, or move to PostgreSQL

1. Stop Studio, the worker and the timer for backups.
2. Create an empty private folder. For PostgreSQL, also create empty tables with `prepare`. Do not reuse a folder that held an exchange in SQLite.
3. Restore. For PostgreSQL, add `--database owner.json`.

    ```bash
    python -m app.services.exchange.backup restore --root NEW_FOLDER --backup /backups/2026-12-22
    ```

4. Point `EXCHANGE_ROOT` and `EXCHANGE_DATABASE` to the new place. Change `--root` and `--database` of the timer too: it would go on saving the old exchange, and no alarm would tell you. Then start again.

The command refuses a target that already holds an exchange. It compares every digest and replays each history before it writes anything. A backup from SQLite can be restored into PostgreSQL and the other way round.

**If the backup is older than the connectors.** The connectors may still hold offers or contracts that the restored history does not know. The supplier's worker compares both and does nothing while they differ. The buyer's worker notices a contract that its connector lacks. One that its records lack shows as a step that waits with `connector`. Give the connector an empty database and run [`adopt`](exchange-worker.md#when-a-connector-restarts). Nothing is published by itself then: an approver chooses **Publish approved revision** for each product. Receipts that the buyer signed in between stay valid, but this history no longer lists them.

## Change the password

1. Change the password of the role in PostgreSQL.
2. Write the new settings to a second private file in the same folder and rename it over the old one. The rename leaves no moment without a complete file.

Every transaction reads the file again, so nothing has to be restarted. In between, steps wait and are tried again. If the file stays wrong, they go on waiting: `exchange_store_up` is then 0.

## Change the keys of a connector or the registry

This was rehearsed in the laboratory while a contract was open, on one host and without a partner. The connectors had databases. Plan an interruption, because these services read their keys only at start.

**Registry password.** Change it in the database, give the registry the new one and restart it. In between, steps that need the registry wait and are tried again. Its entries stay.

**Connector.** Signing key, transfer key and management key:

1. Agree on a time with every partner. Each connector of the laboratory knows one key for each partner. Your requests are refused until both sides have started with the new one, whoever begins.
2. Write the new keys, pass on the new public key and restart both connectors.
3. Give each worker the new management key of its connector, and the buyer's worker the new key for downloads. It reads them for every request.
4. Try the old keys. The management address and the download must refuse them.

Contracts stay. Access that was given under the old transfer key ends, so a buyer who has not downloaded yet needs a new transfer. The buyer's `receive` step ends as `rejected` after five minutes. A person then runs `again REVISION transfer`.

A connector without a database forgets its contracts at the restart. The worker then stops until someone runs `adopt`, and an approver publishes each product again.

The key that signs a buyer's receipts belongs to the buyer. Changing it was not rehearsed. Keep the old public key as long as its receipts have to be checked.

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
| A step is `rejected` | A connector ended the request or the transfer, or refused the download | Read the reason in the connector, then ask again with a reason |
| The worker says `not-adopted` | Its connector lost its records | See [When a connector restarts](exchange-worker.md#when-a-connector-restarts) |
| `material_missing` | A stored file is gone | Restore it from a backup |
| `material_mismatch` | A stored file was changed | Move it away and restore it from a backup |

## Limits

- One writer at a time for each exchange, as with SQLite.
- The orders and products stay in a folder. Object storage is not supported.
- There is no distributed tracing. One exchange is followed through its identifiers.
- The timer for backups is yours, for example cron. Every backup is a full copy, and there is no point-in-time recovery beyond what PostgreSQL offers.
