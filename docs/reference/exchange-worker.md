# Run the Exchange Worker

Supplier Studio records decisions. The exchange worker carries them out: it stores the approved product, registers it, offers it, and follows the contract up to the signed receipt. Supplier and buyer each run their own worker.

!!! warning "What was tested"
    Both workers were tested in an isolated laboratory on one computer, with Eclipse EDC 0.18.2, BaSyx and the Tractus-X registry. No partner and no public dataspace took part. The [limits](#limits) say what is fixed to that laboratory.

## What each side runs

| | Supplier | Buyer |
|---|---|---|
| Decides | A second person in Supplier Studio | A person with the commands `look` and `obtain` |
| Calls | Its own connector, the registry and its repository | Its own connector, the registry, the supplier's download address and the supplier's address for receipts |
| Listens | At one HTTPS address, for receipts only | Nowhere |
| Keeps | Its own store, the files for delivery and the receipts it received | Its own store and the receipts it sent |
| Holds | The management key of its connector | The management key of its connector and the key that proves its identity at a download |

A worker never calls the partner's connector, repository or store. It learns what the partner did from its own connector, the registry, the catalogue and the receipt.

The buyer also runs the **inspector**. That is a separate process, because it starts containers and uses the key that signs receipts. The buyer's worker needs neither. Give the inspector a user of its own, or a program that takes over the worker can use both.

The receipt proves that the inspector checked exactly this file against an order it holds. Which order that is, and what the receipt says about the agreement and the transfer, comes from the buyer's worker. The inspector cannot check it.

## Before you start

- Python 3.11 or later, with the packages of the backend.
- A connector with the extensions of [the laboratory](https://github.com/hadijannat/idta-submodel-editor/tree/main/interop/dataspace). Give it a database. Without one it forgets every contract at a restart.
- For the buyer: Docker, and the inspection kit for the container.
- A clock that a time service keeps right. For downloads, keep the buyer's clock at most 2 seconds ahead of the supplier's and at most 15 seconds behind. In our tests a download failed when it was 10 seconds ahead or 30 seconds behind. Receipts allow 30 seconds.

## Write the settings

One JSON file holds all settings of a worker. It must belong to the user who runs the worker and be closed to others (mode `0600`). It contains no secret, only where the files with secrets are. An unknown or missing entry is refused.

Both sides:

| Entry | Meaning |
|---|---|
| `side` | `supplier` or `buyer` |
| `organization` | The name under which the store keeps the records. For a supplier, the same as in Studio |
| `store` | The private folder (mode `0700`) with the records. For a supplier, the `EXCHANGE_ROOT` of Studio |
| `database` | The file with the settings for [PostgreSQL](exchange-operations.md#set-up-postgresql), or `null` for SQLite |
| `keys` | The private folder with the keys. The worker reads `keys/<side>/management.key`, and the buyer also `keys/buyer/private.json`. The buyer's folder has to be named `keys` |
| `ca` | Certificate authority for your own services and the registry, or `null` for those the computer trusts. Nobody else may be able to change the file or its folder. Give the file itself, not a link |
| `addresses` | Where the services are: `connector` (management address) and `registry`. Supplier: also `repository`. Buyer: also `download` |

These addresses are all the worker can reach. An address on another computer needs `https`.

Supplier only:

| Entry | Meaning |
|---|---|
| `files` | A private folder with a folder `files` in it, which the connector's download reads. The worker writes one folder there for each revision |
| `receipts` | `listen` (address and port), `certificate` and `key` for HTTPS, `ledger` (folder for received receipts), `buyerKey` (the buyer's public key for receipts) and `forbidden` (digests of your own public keys, which are never accepted as the buyer's) |

Buyer only:

| Entry | Meaning |
|---|---|
| `partner` | The supplier's address for receipts |
| `partnerCa` | Certificate authority for the supplier's two addresses, `partner` and `download`, or `null`. It vouches for none of your own services. The same rule applies to its file |
| `inspector` | The socket that the inspector printed at its start, `unix://…` |
| `outbox` | Folder for the receipts that were sent |

## Start

1. Buyer: start the inspector. `--order` is needed once and creates the signing key. Send the public key in `buyer.json` to the supplier by a way you both trust.

    ```bash
    python interop/dataspace/inspector.py --kit KIT --home /srv/inspector --order order.json \
      --socket /run/inspector/s --group studio-buyer
    ```

    Only the inspector's user needs Docker. `--home` is its private folder (mode `0700`). The folder of the socket belongs to the same user and to a group that only the inspector's user and the worker's user are in (mode `0710`). Without `--socket` and `--group`, inspector and worker have to run as the same user, and nothing separates them.

2. Try every address and key once. Nothing is changed.

    ```bash
    python interop/dataspace/exchange_worker.py settings.json check
    ```

3. Start the worker. Let systemd or a similar service start it again if it ends.

    ```bash
    python interop/dataspace/exchange_worker.py settings.json run
    ```

It prints one line of JSON for each event, and a wait that lasts only once. No line contains a token, a key or a file. `SIGTERM` ends it after the current step. A worker that was killed loses nothing: the next one goes on when the lease of the interrupted step has run out. Several workers of one side can run at the same time.

## Obtain a product as the buyer

```bash
python interop/dataspace/exchange_worker.py settings.json look SHELL
python interop/dataspace/exchange_worker.py settings.json obtain SHELL --revision REVISION --order order.json --by NAME
```

`look` shows the revision that is on offer now. `obtain` orders exactly that one. Add `--replaces REVISION` if you hold an earlier revision of the same product. The worker then asks for the contract, downloads the file, has it inspected and sends the signed receipt.

| Command | Use |
|---|---|
| `again REVISION negotiate\|transfer --by NAME` | Ask once more: after a request was refused, or when the file does not come although the contract stands |
| `give-up REVISION --by NAME` | End all access to a revision on your side |
| `history REVISION` | Every step and event of a revision |

After `again REVISION transfer` the worker first ends the former transfer. It sends the new request about two minutes after the former one was answered, when no late copy of it can arrive any more. Until then the step waits with `settling`.

The supplier decides in Supplier Studio. These commands are refused there, except `history`.

## When a connector restarts

At its first start the worker leaves a mark on its connector. A connector with a database still has the mark after a restart, and the worker goes on with every open contract. A request that was under way during the restart can end. The step is `rejected` then, and a person asks again.

| What the worker says | What it means | What to do |
|---|---|---|
| Nothing, or a short wait | The connector was away and is back | Nothing |
| `not-adopted` | The mark is gone: the connector lost its database or never had one | Check that it is the right connector. Then run `adopt`. Open steps are closed, and people decide again for each product |
| `connector`, with "not the recorded ones" or "does not know a recorded" | The connector's database is older or newer than the records, for example after a restore | See below |

**An older database of the connector.** It may offer what was withdrawn, or lack a contract that was made since. The worker does nothing then. The file itself stays closed after a withdrawal, because the download does not depend on that database. To go on, give the connector an empty database, start it and run `adopt`. An approver then publishes each product again.

## When something is refused

| What you see | What it means | What to do |
|---|---|---|
| `receipt-held` at the buyer | The supplier has the receipt and has not accepted it yet | Nothing. If it lasts, ask the supplier whether its worker runs, and whether it says `receipt-unmatched` |
| `receipt-unmatched` at the supplier | A genuine receipt has arrived, and neither the records nor the connector prove its transfer. The line names the revisions. It happens when the supplier's connector lost its contracts before the worker had recorded the transfer, or after an older backup was restored. It also happens when the buyer's key signed something that never took place. So the line alone proves neither a loss here nor a delivery | Nothing can repair it. The receipt is kept and not accepted, and the buyer's step stays open. Ask the buyer whether they have the product |
| `store-refused` with a list of revisions | These revisions wait for another step. All others go on | Nothing. If it lasts, look at the history of the revision |
| `receive` is `rejected` at the buyer | The download was refused for five minutes, for example after new keys, or the transfer had ended before it | `again REVISION transfer` |
| `inspect` ends as `conflict`, with `not-passed` or `pins-mismatch` | The product did not pass the inspection. No receipt is sent | Tell the supplier. `give-up` ends your access to it |
| `inspection … HTTP 503` | Docker does not answer, or the inspection of this file broke off | Check Docker. The step is tried again. If Docker runs and only this file fails, tell the supplier |
| `receipt -> HTTP 503` at the buyer | The supplier holds 100 receipts that its worker has not accepted, and takes no more | Ask the supplier whether its worker runs, and whether it says `receipt-unmatched` |
| `receipts-turned-away` at the supplier | Requests to the address for receipts were refused or broken off. The number is the total since the start | If it grows, find out who can reach that address |
| A step waits with `outcome-unknown` | A request may have been sent, and nobody can prove it | Wait. If it never appears, only `give-up` or a withdrawal ends it |

## Keep the sides apart

The worker of each side needs its own user, folder and network rules. In the laboratory the operating system enforced this: a worker could open neither the folder of the other side nor Docker, and only its own port. Set up the same with a user for each worker and for the inspector, and a firewall. Only the inspector's user may use Docker. The addresses in the settings limit what the worker calls, but not what a program with the same rights could do.

## Limits

- **Names and protocol addresses.** The participants are called `supplier` and `buyer`, and the connectors know each other under the laboratory's addresses. These are part of the signed receipt and of the connector's extensions. Another pair of companies needs them as settings first. The addresses the worker calls are settings already.
- **Secrets of the buyer's connector.** The extension of the laboratory keeps access tokens in a private file. An installation needs a vault product.
- **One partner for each worker.**
- **1,000 entries.** The worker reads each list of its connector in one request and stops at 1,000 negotiations, transfers or offers. Everything but the closing of access waits then, and a withdrawal is not confirmed. A connector that never removes old entries reaches that by itself, and a buyer with a valid contract can cause it. Watch the number, and limit how many requests a partner may send.
- **Late copies.** A copy of a request that arrives after the receipt was accepted, or after a withdrawal was confirmed, can leave a transfer open on the supplier's connector. After a withdrawal it opens no file.
- **A receipt for an earlier transfer.** If the buyer fetched the product again before its first receipt arrived, the supplier's worker accepts that receipt and keeps it. Studio goes on waiting for the receipt of the newest transfer. If the buyer gives up before that, Studio shows no receipt, although the worker holds one.
- **The address for receipts** accepts anyone who can reach it, keeps only what the buyer's key signed, and at most 100 receipts that are not accepted yet. A receipt that nothing proves is never removed and counts towards the 100. So whoever misuses the buyer's key can fill the desk for good, and a new key does not free it. Contracts, downloads and withdrawals still work then. Limit who can reach it.
- **Backup.** The store, the ledgers, the keys, the inspector's volume and the databases of the connector are separate. Restore the connector's database only together with the records of the same time.
