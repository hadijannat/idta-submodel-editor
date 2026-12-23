# Exchange with a Buyer

Supplier Studio can hand a reviewed product to a buyer over a dataspace and show what happened to it. The feature is off by default. Studio works fully without it, and drafts stay in the browser.

!!! warning "Laboratory only"
    The exchange has been tested with fictional participants and orders on one computer. No partner, external identity provider or production dataspace was involved. Every exchange screen says so.

## What each person does

| Person | Permission | Steps |
|---|---|---|
| Author | `exchange:read`, `exchange:propose` | Apply the buyer's request, review the product, choose **Propose for exchange**, add the buyer's original request file |
| Approver | `exchange:read`, `exchange:approve` | Open **Exchange with a buyer**, download and inspect the exact files, then approve or reject with a reason |
| Operator | Access to the server | Run the connectors and the worker. Neither can be reached from the browser |

An author cannot approve their own proposal, whatever permissions the account has.

## From draft to receipt

1. **Propose.** Choose how long the buyer has access: without a fixed end, or until a fixed time. See [Terms of access](#terms-of-access). Studio sends the file it has just checked and the original buyer request. The server checks both again and refuses a product that does not meet the request.
   If the repository is BaSyx Java, first tick the [list order checkbox](supplier-studio.md#export-for-basyx-java) in the review. Without it BaSyx changes some products while storing them. The worker notices this, removes the product and **Stored** ends as **Failed**.
2. **Approve.** The approver sees the shell ID, the revision it replaces, both digests, accepted exceptions, provider, recipient and terms of access. If any of them has changed since, the approval is refused.
3. **Follow.** Each stage has its own evidence and time.

| Stage | Meaning |
|---|---|
| Stored in the repository | The package was read back from the repository and compared |
| Discoverable for the buyer | The registry names the approved revision |
| Offered | Only the named recipient sees the offer |
| Contract agreed | Both connectors report the same agreement |
| Transferred | The received bytes equal the approved file |
| Verified by the recipient | The buyer's own check of the file against the original request has a valid signature |
| Withdrawn | The offer, the registration and access under existing agreements have ended |

One stage never stands for another. A stored product may not be offered, and a finished transfer is not a verified receipt.

| State | What to do |
|---|---|
| Not started | Nothing. An earlier stage comes first |
| Waiting | Nothing. The worker takes the next step |
| Pending reconciliation | Nothing. A request was or may have been sent, and its result is being checked. Publishing again is not offered |
| Failed | If a connector ended a negotiation or transfer, an approver can **Ask again**. Otherwise the step was refused, and the operator finds the reason in the log of the worker |
| Remote state lost | The connectors were restarted and forgot their offers. An approver decides whether to **Publish approved revision** again. Earlier receipts stay valid. An earlier revision also shows this at **Discoverable** if a newer one was withdrawn before its registration was recorded, because nobody can tell which entry is left. At **Stored** it means that a newer revision was interrupted while it was written, and no step is left that would finish it. The earlier package may be gone. Propose the revision you want again and have it approved |
| Replaced by a newer revision | History. The time shown is when the step was confirmed |
| Ended by withdrawal | History. This revision was withdrawn |

A decision has a state of its own:

| Decision | What to do |
|---|---|
| Approved, not handed over yet | The approval is stored and stays valid. A step was still running, or no connector is registered. An approver chooses **Publish approved revision** later |
| Approval no longer valid | Another revision was published in between, or this one was withdrawn. Propose the file again |

Publishing an approved revision again repeats the decision of the approver who made it. Any account with `exchange:approve` may do that, also the author's.

## Terms of access

| Terms | What the connectors enforce |
|---|---|
| No fixed end | Only the named recipient sees the offer, gets a contract and gets the file, until you withdraw it |
| Until a fixed time | The same, and only until that time. Afterwards the supplier's connector shows no offer, agrees no contract, starts no transfer and refuses downloads, also with access it gave before |

- You enter the time in your own time zone. Studio also shows it in UTC, and the approver approves that exact UTC time.
- The end of a revision cannot change after its first publication, neither earlier nor later. To end access earlier, withdraw the revision. To give access for longer, publish a new revision.
- The time that counts is the clock of the supplier's connector.
- If the end passes while the buyer receives the file, **Transferred** can end as **Failed** although the buyer has it. There is no receipt then.
- If a proposal waits past its end, an approver has to reject it before the same file can be proposed with a later time.
- Copies that the buyer already has stay with the buyer. The registry entry stays until you withdraw the revision.
- These are the only two forms. They are set here and not in the Policy Builder. Its other rules, such as a purpose, a start time or parts of a product, have no counterpart in the connectors. The server refuses each of them by name and never leaves one out silently.

Studio shows what your own worker did and saw. It cannot ask as another company, so it says nothing about what others see. That only the recipient finds the product and its offer was tested in the lab with a third participant.

## Change or withdraw a product

A changed product is a new revision and needs its own proposal and approval. The shell ID stays the same. Earlier revisions and their receipts remain visible.

**Withdraw** ends the offer, open negotiations and transfers, and later downloads under existing agreements. It cannot be undone. Copies the buyer already has stay with the buyer.

## Set up

| Variable | Description | Default |
|---|---|---|
| `EXCHANGE_ENABLED` | Offer the exchange in Studio | `false` |
| `EXCHANGE_ROOT` | Existing private folder (mode `0700`) for the records. The worker uses the same one | unset |
| `EXCHANGE_DATABASE` | Private file with the PostgreSQL settings. See [Operate the Exchange](../reference/exchange-operations.md) | unset, SQLite |
| `EXCHANGE_PROVIDER` | Participant that provides the product. The laboratory worker accepts only `supplier` | unset |
| `EXCHANGE_RECIPIENT` | Participant that receives it. The laboratory worker accepts only `buyer` | unset |

`OIDC_ENABLED`, `OIDC_ISSUER_URL`, `OIDC_CLIENT_ID` and `OIDC_AUDIENCE` must be set as well. If anything is missing, or the folder is not an absolute path, the button does not appear and the routes answer 404.

- The identity provider needs a public client with PKCE and the redirect address `<Studio address>/studio-assets/signed-in.html`.
- The access token has to carry `sub`, `org`, `exp` and `permissions`. `org` separates organisations from each other.
- Studio keeps the token in memory only. Reloading the page or **Forget sign-in** removes it.
- Requests have up to 36 MB. A proxy in front of the server must allow that on `/api/exchange/`.

[One worker for each side](../reference/exchange-worker.md) shows how a supplier and a buyer each set up and run their own worker. The [laboratory notes](https://github.com/hadijannat/idta-submodel-editor/blob/main/interop/dataspace/README.md) describe recovery and known limits.

## Limits

- One product with one shell for each proposal, one buyer for each installation.
- The terms name the recipient and, if you want, an end. What the recipient does with the file afterwards needs an agreement between the parties.
- Two accounts of one person cannot be told apart. The identity provider has to ensure that.
- The records are in SQLite on one host unless [PostgreSQL](../reference/exchange-operations.md) is set up.
