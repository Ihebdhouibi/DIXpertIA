# Database setup

## Provisioning an environment from scratch

Run these four steps in order. They are safe to re-run.

```bash
# 1. Create the database (as a PostgreSQL superuser)
python -c "import psycopg2; from psycopg2.extensions import ISOLATION_LEVEL_AUTOCOMMIT as A; \
c=psycopg2.connect(host='localhost',port=5432,user='postgres',password='PASS',dbname='postgres'); \
c.set_isolation_level(A); c.cursor().execute('CREATE DATABASE dixpertia')"

# 2. Create the least-privilege roles, and record the two URLs it prints in .env
python db/setup_roles.py --superuser-url postgresql://postgres:PASS@localhost:5432/dixpertia

# 3. Build the schema
alembic upgrade head

# 4. Re-run step 2 so the table-level DELETE grants apply
#    (on a fresh database the tables did not exist yet in step 2)
python db/setup_roles.py --superuser-url postgresql://postgres:PASS@localhost:5432/dixpertia \
  --app-password <the one from step 2> --owner-password <the one from step 2>

# 5. Create the first administrator
python seed_users.py --email admin@example.tn
```

## Schema changes

**Never edit the database by hand, and never use `Base.metadata.create_all()`.**
`create_all()` creates missing tables but silently ignores changes to existing
ones: add a column to a model and nothing happens. It also leaves no version
history and no way back. `tables.py`, which did exactly this, was removed in
favour of Alembic.

```bash
# After editing a model in app/models/
alembic revision --autogenerate -m "short description"
# Read the generated file in alembic/versions/ before applying it.
# Autogenerate is a draft, not an authority: it misses CHECK constraints,
# some index changes, and anything it cannot infer from the models.
alembic upgrade head      # apply
alembic downgrade -1      # roll back one revision
alembic check             # fail if the models and the database have drifted
alembic current           # show the applied revision
```

## The two connections

| Variable | Role | Can |
|---|---|---|
| `DATABASE_URL` | `dixpertia_app` | SELECT / INSERT / UPDATE, DELETE on `services`, `invoice_items` (draft lines, #125) and `demo_videos` / `demo_previews` (#232) only |
| `SCHEMA_DATABASE_URL` | `dixpertia_owner` | CREATE / ALTER - used by Alembic only |

The application role is deliberately `NOSUPERUSER NOBYPASSRLS`: a superuser
bypasses row-level security entirely, which would make the policies in #43
silently inert.

## Supported version

PostgreSQL **17.x**. The audit in `docs/technical-audit/` was performed against
17.11 and the baseline migration was generated against it.

## Row-level security

Policies are applied by the `2f4f3ed01359` migration to `payslips`,
`leave_requests`, `invoices`, `invoice_items`, `clients`, `team_members` and
`devices`, and by the `0b81b058cead` migration (#265) to `invoice_flags`
(plus a scoped policy on `audit_events`, described below). Verify them at any
time with:

```bash
python db/verify_rls.py
```

### How identity reaches the database

`require_authentication` in `main.py` reads `sub` and `role` from the JWT and
publishes them through `app/core/identity.py`. An `after_begin` listener in
`app/core/database.py` then issues `set_config('app.user_id', ..., true)` on
every transaction the session opens, and the policies read it with
`current_setting`.

Three details that are easy to get wrong:

- **`require_authentication` must stay `async`.** As a sync dependency FastAPI
  runs it in a worker thread, where `ContextVar.set()` mutates that worker's
  copy of the context and the endpoint never sees it. Every insert was rejected
  by the policies until this was changed.
- **The identity is re-applied on every `begin`, not once per request.**
  `SET LOCAL` dies with its transaction, so a handler that calls `commit()` and
  then `refresh()` would otherwise run the refresh with no identity and, under
  RLS, see nothing.
- **`current_setting(..., true)` returns `''`, not `NULL`, once a
  transaction-local value has been set and the transaction has ended.** Policies
  therefore wrap it in `nullif(..., '')`; a policy testing `IS NULL` alone would
  not detect "no identity".

### Who bypasses

`dixpertia_owner` has a permissive `FOR ALL` policy on every protected table, so
migrations and maintenance scripts keep working under `FORCE ROW LEVEL
SECURITY`. It is scoped to that role by name rather than to a settable flag: a
GUC-based escape hatch could be flipped by `dixpertia_app` itself.

### `users` (#76)

Rows: admin, accountant and the reminder job read every account, since payslips,
the invoice review history and the reminder e-mails need other people's names
and addresses; the rule matches `employees`. Everyone else reads only their own
row. Only the admin creates or edits accounts.

Columns: the application role cannot read `hashedPassword` at all, not even on
its own row, and can update only the columns an admin edits. The ORM model
defers the column with `raiseload`, so an accidental read fails in Python, by
name. `db/sql/001-roles-and-grants.sql` narrows the blanket grant again on every
run, and `setup_roles.py` fails its verification if the column is readable.

Sign-in, forgot-password, the reset and activation links, and the per-request
session check all read `users` before anyone is identified. They go through
`SECURITY DEFINER` functions owned by the schema owner, with `search_path`
pinned and `EXECUTE` granted to the application role only:

| Function | Used by | Returns |
|---|---|---|
| `auth_account_by_email(email)` | sign-in, forgot-password | the account, with the hash for the one bcrypt comparison |
| `auth_session(user_id)` | every request (#62) | role, `isActive`, `isVerified`, `token_version`; no hash |
| `auth_spend_account_token(token, purpose, hash)` | reset and activation links | the account id, or NULL |

`auth_spend_account_token` takes the token itself and hashes it inside, so
reading `account_tokens` (which holds only hashes) is no way to set a password.
In one statement it checks the link is live, spends it, sets the password,
activates the account for an activation link and bumps `token_version`.

The issue proposed a separate `BYPASSRLS` role to own the functions. The schema
owner already passes the policies through `users_owner_all`, and a new role
would need another superuser provisioning step for no narrower access to these
two tables. If migrations ever run as a superuser instead of
`dixpertia_owner`, the functions would be owned by that superuser: run them as
the owner.

`seed_users.py` connects as the owner too: there is no signed-in admin to
create the first one.

---

### `invoice_flags` (#265)

Flags raised by the accountant on issued invoices live in their own table,
not in `invoices.review_status`. `validate` (formerly submit+approve) no
longer writes to `invoice_reviews`: the two moments live in `audit_events`
(validation) and `invoice_flags` (flag) respectively, and `invoice_reviews`
stays readable for historical data only.

The `invoice_flags` table has two policies, mirroring `invoice_reviews`:

- `invoice_flags_owner_all` — `dixpertia_owner` reads and writes every row.
- `invoice_flags_billing` — `dixpertia_app` reads and writes when
  `app.user_role IN ('admin', 'accountant')`; an employee sees nothing.

A third policy, **on `audit_events`**, lets the reminder job (role
`reminders`) read `invoice.validated` events — the "approved but not sent"
reminder used to read `invoice_reviews`, whose policy for that role was added
in `7c1e5a9d2b40`. The moment now lives in `audit_events`, so the read has to
be allowed there too, or the reminder silently never fires:

```sql
CREATE POLICY audit_events_invoice_events_read_by_reminders
    ON audit_events
    FOR SELECT TO dixpertia_app
    USING (
        nullif(current_setting('app.user_role', true), '') = 'reminders'
        AND entity = 'invoice'
        AND action = 'invoice.validated'
    )

## Business integrity constraints

The database enforces every single-row business rule. Verify at any time:

```bash
python db/verify_constraints.py
```

It attempts invalid writes inside a transaction that is always rolled back, so
it never modifies data. The audit's original run attempted 30 invalid writes
and **26 were accepted**, because the schema held zero CHECK constraints.

Rules now enforced:

| Table | Rule |
|---|---|
| `invoices` | amounts non-negative, TTC >= HT, due date >= issue date, author and amounts NOT NULL |
| `invoice_items` | quantity > 0, unit price >= 0, VAT between 0 and 100 |
| `leave_requests` | end >= start, no self-validation, a decided request names its validator, employee NOT NULL |
| `payslips` | net <= gross, both non-negative, `periode` pinned to the 1st so `uq_employee_periode` means one per month |
| `users` | role in (admin, employee, accountant), role and password hash NOT NULL, email unique case-insensitively |
| `devices` | price >= 0, serial number unique where present |
| `clients` | name unique case-insensitively |

The same rules are mirrored in the Pydantic input schemas, so the API answers
422 naming the field rather than letting the database raise and returning 500.
The database is the backstop, not the only check: `migrate_data.py` and
`insert_invoices.py` write directly and bypass the API entirely.

### Two rules deliberately not enforced here

Neither is a single-row rule, so neither can be a CHECK:

- **Overlapping leave requests** for one employee - needs an `EXCLUDE`
  constraint with `btree_gist`, or an application-level check.
- **Invoice header totals matching the sum of its lines** - needs a trigger, a
  generated column, or recomputation at issue time. The handler already
  computes totals server-side, so the header cannot disagree via the API; a
  direct write still could.

## Employees

An `employees` record is distinct from the `users` login account (#60). Payroll
and leave hang off the employee, so a login can be deactivated without taking
the payroll history with it.

```
users (login)  1 --- 0..1  employees  1 --- *  payslips
                                      1 --- *  leave_requests
```

`team_members` is gone. It duplicated names, e-mail and a free-text role from
`users` with no foreign key, so the two tables could describe the same person
differently.

### Leave balance is derived, never stored

Balance = `annual_entitlement_days` minus approved leave in the current
calendar year. **No carry-over** - the balance resets annually. A stored column
would drift out of step with the leave table the moment a request was approved,
and nothing would record why.

`annual_entitlement_days` has no default on purpose: it is a per-person
contractual term, and a company-wide guess would bake an invented figure into
every record.

### Delete behaviour

Every foreign key states its `ON DELETE` explicitly; none are left implicit.

| From | To | On delete | Why |
|---|---|---|---|
| `employees` | `users` | RESTRICT | a login owning payroll history must not vanish |
| `payslips` | `employees` | RESTRICT | payroll history outlives the person record |
| `leave_requests` | `employees` | RESTRICT | same |
| `leave_requests.valide_par_id` | `users` | RESTRICT | who approved must remain answerable |
| `invoices` | `clients` | RESTRICT | a client with invoices is not deletable |
| `invoices.cree_par_id` | `users` | RESTRICT | authorship of an issued invoice survives |
| `invoice_items` | `invoices` | CASCADE | lines belong to their invoice |
| `invoice_flags` | `invoices` | RESTRICT | a flag on an invoice is not deletable, not even after handling |
| `invoice_flags.flagged_by` | `users` | RESTRICT | the accountant who flagged must remain answerable |
| `invoice_flags.handled_by` | `users` | RESTRICT | whoever handled the flag must remain answerable |

`invoice_flags` is the only table where the FKs are tightened **after** the
migration that creates it, because `NO ACTION` would already have the same
practical effect (accounts are deactivated, never deleted — see *Accounts and
sessions*). Making the intent explicit matters if `DELETE /api/users` is ever
added: without `RESTRICT`, a delete would silently fail with `NO ACTION` at
commit time instead of returning a clear error.

The `invoice_items` cascade previously existed in the ORM only, so an ORM
delete removed the lines while a direct SQL delete was refused - the same
operation with two different outcomes depending on the code path.

### Self-validation is enforced by a trigger

An employee must not approve their own leave. This was a CHECK comparing
`valide_par_id` to `employee_id`, which stopped being meaningful once they
referenced different tables. `trg_leave_no_self_validation` resolves the
employee's `user_id` and rejects the match.

## Invoice status: two axes, not one

Invoices carry two independent status columns, and conflating them loses
information the accountant needs (#41).

| Column | Describes | Moves because |
|---|---|---|
| `statut` | the commercial state the client sees | the client relationship: issued, paid, overdue |
| `processing_status` | the accountant's workflow state | the monthly close: booked, reconciled, archived |

An invoice is routinely `PAYEE` and `pending` at the same time: the client has
paid, but nobody has entered it in the books yet. The reverse happens too. A
single enum could not express either, and "paid but not yet booked" is the
normal state of most invoices mid-month.

### What each processing state means

| State | Meaning |
|---|---|
| `pending` | It exists, nobody has handled it. The state on creation. |
| `processed` | Entered in the books. |
| `completed` | Booked **and** matched against an actual payment. |
| `archived` | The month it belongs to has been closed. |

`processed` and `completed` are deliberately distinct. Booking an invoice and
reconciling it against a bank line are separate acts, often days apart, and the
gap between them is what the accountant chases at month end.

### Archived is final, and the database enforces it

Once an invoice is archived, the trigger `invoice_archived_is_final` refuses:

- any change to `processing_status` -- it cannot move back
- any change to `numero`, `client_id`, `date_emission`, `date_echeance`,
  `montant_ht` or `montant_ttc`
- deletion of the row

A mistake found after the close is corrected by issuing a new document in the
open month, never by editing a closed one. That is what makes a closed month's
totals final, and it is the assumption the gapless-numbering rule in #38 is
built on.

`statut` is deliberately **not** frozen. A client can pay in November an invoice
archived with October's books, and the commercial state must still record it.
Needing exactly that is why the two axes are separate columns.

The rule lives in a trigger rather than in the API so that it holds for a direct
SQL write too. `db/verify_constraints.py` probes all six refusals, plus two
writes that must still be **accepted**: marking an archived invoice paid, and
moving an open invoice forward.

### Transitions are not otherwise constrained

Before archiving, an invoice moves freely between `pending`, `processed` and
`completed`, so the accountant can correct their own work while the month is
still open. Only the step into `archived` is one-way. If the accountant later
wants a stricter forward-only progression, it belongs in the same trigger.

The close itself -- which invoices get archived and when -- is owned separately
and is not implemented here.

### The commercial status: paid and cancelled (#126)

`statut` is what the counterparty sees. Its moves, held by
`trg_invoice_commercial_transitions` so a direct SQL write is refused too:

| From | To | Who | Condition |
|---|---|---|---|
| draft | sent | admin | approved by the accountant (#118) |
| draft | cancelled | admin | a reason; not while waiting for verification |
| sent | paid | admin or accountant | a payment date, not in the future nor before the issue date |
| sent | cancelled | admin | a reason; not once its month is closed |
| paid, cancelled | - | - | final |

- **Paid** means paid in full on `paid_on`. Partial payments are not modelled.
  Payment stays possible after the month is closed: late payment is why the
  archived seal leaves `statut` alone (#41).
- **Cancelled** keeps the reason and time (`cancellation_reason`,
  `cancelled_at`). A draft has no legal number, so it leaves no gap. An
  approved or sent invoice keeps its number in the series, marked cancelled, so
  the series stays gapless and the number justified; the accountants are
  notified to book a credit note, a document not issued by the application yet.
  A cancelled numbered invoice still counts in its month's figures until that
  credit note exists.
- An invoice waiting for verification cannot be cancelled: it is frozen until
  the accountant approves or rejects it, as for edits, so it never sits in the
  verification queue after it is gone.
- CHECKs tie the columns to the status: `paid_on` is set exactly when paid, the
  reason and time exactly when cancelled.
- **Overdue is derived, never stored** (#117): a sent invoice whose due date
  has passed reads as overdue (`Invoice.displayed_status()`); due today is not
  yet. The list filter applies the same condition, and "sent" excludes overdue
  invoices, so each invoice appears under one status.
  `ck_invoices_overdue_is_derived` refuses storing `EN_RETARD`; the enum value
  stays because PostgreSQL cannot drop one without rebuilding the type. Any
  figure computed in SQL (the dashboard summary of #120) must use the same
  condition: `statut = 'ENVOYEE' AND date_echeance < current_date`.


## Running the test suite

The suite in `tests/` needs a real PostgreSQL, because most of what it checks
lives in the database: the row-level security policies, the triggers carrying
the accountant's rules, and the CHECK constraints. None of it exists anywhere
else to test against, so there is no mock or SQLite path.

```bash
# A throw-away database. The suite drops and rebuilds its schema on every run.
createdb -U postgres dixpertia_test

TEST_DATABASE_URL=postgresql://postgres:PASS@localhost:5432/dixpertia_test pytest
```

Without `TEST_DATABASE_URL` the suite **skips** rather than running, so it can
never be pointed at a development database by accident -- it truncates the
business tables between tests.

### The application runs as the least-privileged role

The URL above is a superuser, used only to build the schema and set fixtures
up. The suite provisions `dixpertia_app` and `dixpertia_owner` from it and
points the application at the app role, exactly as in production.

That distinction is load-bearing. **A superuser bypasses row-level security
entirely**, so a suite that let the application connect as one would report
every policy test as passing while proving nothing. The first version of this
harness made that mistake and a policy test caught it.

### Next to the development database

Roles belong to the PostgreSQL server, not to a database, so provisioning
`dixpertia_test` resets the passwords of the same `dixpertia_app` and
`dixpertia_owner` that `dixpertia` uses. When the test database is on the same
server as the one in `.env`, the suite therefore provisions the roles with the
passwords already in `DATABASE_URL` and `SCHEMA_DATABASE_URL`, and the
development database keeps working after a run (#150). A test database on
another server (CI, a Docker container) gets fresh per-run passwords.

If the development roles stopped working after an earlier run, set them back
once, as a superuser, to the values in `.env`:

```bash
python db/setup_roles.py --superuser-url postgresql://postgres:PASS@localhost:5432/dixpertia \
    --app-password=<from DATABASE_URL> --owner-password=<from SCHEMA_DATABASE_URL>
```

### What it covers

| File | Protects |
|---|---|
| `test_authorisation.py` | every route x {anonymous, employee, accountant, admin}, and a check that no route escapes the matrix |
| `test_invoice_rules.py` | gapless numbering, chronological order, the two series, per-supplier references, the monthly close |
| `test_row_level_security.py` | an employee cannot read another's payroll; no response carries a password hash |
| `test_audit_trail.py` | one audit event per sensitive action, by the right actor; append-only; admin-only reads; no secret in the trail |
| `test_account_lifecycle.py` | inactive accounts refused; deactivation, role and password changes revoke sessions; reset and activation links hashed, single use, never a session; login timing |
| `test_users_rls.py` | who reads which accounts; the password hash unreadable and unwritable by the application role; the auth functions pin search_path and are not PUBLIC |
| `test_responses.py` | every JSON route declares a response model; no secret in any response; every closed-set column constrained by the database |
| `test_invoice_status.py` | paid and cancelled: who, when, the payment date, the reason, the closed month, and the same rules enforced in SQL |
| `test_invoice_overdue.py` | overdue derived at read time, the due-today boundary, the filter, the PDF, nothing stored |
| `test_i18n.py` | French and English: request language, account language for e-mails and notifications, client language for the PDF, every trigger message translated |

The schema is built from an empty one by `alembic upgrade head` on every run, so
a migration that only works against an existing database cannot pass by
accident.

A test that expects PostgreSQL to refuse something recognises the refusal by
its SQLSTATE (`tests/db_errors.py`, `refused_with(INSUFFICIENT_PRIVILEGE)`), not
by the message: the server writes its own messages in its configured language,
so "permission denied" is "droit refusé" on a French server (#161). Matching
text is fine for messages we write - a trigger's `RAISE EXCEPTION`, or a
constraint's name, which PostgreSQL quotes untranslated.


## Income and expense: one table, two directions

The accountant works with invoices both ways: **outgoing** to clients (income)
and **incoming** from suppliers (expenses). Until #40 the system modelled only
the first, so storing a supplier bill meant inventing a row in `clients` -- and
the client list silently mixed people who pay us with people we pay.

`invoices.direction` is `OUTGOING` or `INCOMING`. One table rather than two,
because the monthly close, the periods, the line items and every report want to
see both; two tables would have meant duplicating or UNIONing all of it.

`ck_invoice_counterparty` keeps the row coherent: an outgoing invoice has a
client and no supplier, an incoming one has a supplier and no client. Neither
both nor neither is possible.

### Two numbers on a supplier bill

| Column | Whose | Example |
|---|---|---|
| `numero` | **ours**, always | `FF-2026-0004` |
| `supplier_reference` | the supplier's, as printed | `2026-001` |

They never share a column. If they did, every report and filter would mix their
numbering with ours.

Our own number exists because a supplier's is not ours to assign and two
suppliers may well use the same one. `numero` stays globally unique because both
series are ours; `FA` is what we issue, `FF` is the internal filing reference for
what we receive.

### Uniqueness is per supplier, never global

`uq_supplier_reference` is `(supplier_id, supplier_reference)`.

- **Globally unique would be wrong.** Two suppliers both numbering a bill
  "2026-001" is ordinary, and a global constraint rejects the second one.
- **No uniqueness would be worse.** The same bill could be entered twice and so
  **paid twice**. Scoped per supplier, this is a real control against both
  honest duplication and a supplier resubmitting.

`db/verify_constraints.py` probes both sides: the same reference from a
*different* supplier must be **accepted**, and from the *same* supplier refused.

### Two series, two counters

`invoice_sequences` is keyed on `(series, year)`. A shared counter would
interleave sales and purchases, so `FA-2026-0003` could be followed by
`FA-2026-0007` with the gap taken by a purchase.

Both series are gapless. A purchase taking a number from the sales series is
refused.

### The chronological rule applies to OUTGOING only

Supplier bills arrive out of date order by nature -- one dated the 3rd is
routinely booked after one dated the 20th. Applying #39's rule to them would
reject ordinary bookkeeping.

Before #40 they were spared only because the trigger matched the `FA-` pattern,
which was an accident of pattern-matching. It is now scoped on `direction`,
which is what it always meant. `verify_constraints.py` probes a supplier bill
booked out of order and expects it **accepted**.

### Which month an expense belongs to

`date_emission` -- the supplier's own date, not the day it was entered. That is
the accrual and VAT treatment, confirmed with the accountant.

The consequence is deliberate: a bill arriving after its month has closed cannot
be booked to it, because the period seal from #42 refuses it. **A month should
therefore be closed only once its supplier bills are in.**

### VAT

Direction is what makes VAT reportable. The close records income and cost
separately on the period:

| | |
|---|---|
| `total_ht_outgoing`, `total_ttc_outgoing` | what we invoiced |
| `total_ht_incoming`, `total_ttc_incoming` | what we were billed |

VAT collected is `ttc - ht` on the outgoing side, VAT deductible the same on the
incoming side, and the difference is what the return owes. One pair of totals
would have added revenue to cost and produced a figure meaning nothing.

### Suppliers

`suppliers` is a separate table from `clients`, not one counterparty table with
a role flag. The same company could in principle be both, but conflating them
makes every revenue figure that counts clients wrong.

`ux_suppliers_nom_ci` stops the same supplier being created twice under
different casing -- which would let one bill be entered once under each, and so
be paid twice.

Row-level security matches the clients policy: admin and accountant read and
write; an employee sees nothing.


## Invoice numbering is gapless

The accountant requires invoice numbers to start at 1 and increase by exactly 1,
with no gaps and no duplicates (#38). The series **restarts each year**, keeping
the `FA-YYYY-NNNN` format: `FA-2026-0001` follows `FA-2025-0184`.

Since #40 there are **two** series, each with its own counter: `FA` for what we
issue and `FF` for the internal reference given to a supplier's bill. Both are
gapless and neither can take a number from the other.

### Why a counter table and not a sequence

A PostgreSQL sequence is deliberately **not** gapless. It does not roll back
when a transaction fails, precisely so concurrent writers never block each
other. An invoice number is a legal artefact, so the opposite trade-off is the
one wanted here.

`invoice_sequences` holds one row per year, and allocation happens inside the
transaction that creates the invoice:

```sql
UPDATE invoice_sequences SET last_number = last_number + 1
WHERE year = :year RETURNING last_number
```

That row lock is held until commit, which buys both properties:

- two concurrent creates **serialise**, so neither can take the same number
- a failed create **rolls the counter back with it**, so no number is burned

Invoice creation therefore serialises on one row per year. That is a deliberate
choice: a gapless counter and high write concurrency are fundamentally in
tension, and this company issues a few invoices a day. If volume ever makes the
lock hurt, the answer is to allocate at *issue* time rather than at draft
creation, not to drop the lock.

### What this replaced

The number came from `COUNT(*) + 1`, which broke three ways:

| | |
|---|---|
| Deleting an invoice | the next create computed a number that already existed, hit `invoices_numero_key` and returned 500 — and kept failing until someone worked out why |
| Two concurrent creates | both read the same count, both computed the same number, one failed |
| A failed transaction | left a hole nobody detected |

Measured after the change: 8 concurrent creates produced 8 distinct numbers with
zero failures.

### An invoice is never deleted

`invoice_is_never_deleted` refuses **every** delete, not only the archived ones
#41 protects. Deleting any invoice leaves a hole in the series, which is the
thing the accountant asked to be impossible.

An invoice issued in error is **cancelled**, keeping its row and its number with
`statut = ANNULEE`, and corrected by a credit note. That is the standard
accounting answer and the same shape as the correction rule for a closed month.

### The series is enforced, not just generated

`invoice_number_is_sequential` refuses an inserted number that is not exactly
one more than the highest already issued for its year, so a direct SQL write
cannot quietly break the series either.

**Scope, stated honestly:** the rule applies only to numbers matching
`FA-YYYY-NNNN` or `FF-YYYY-NNNN`. Those are our two series; a fixture using
another prefix (the seeder uses `PERF-`) is outside them. The API never lets a caller choose a number —
it is generated server-side — so the only writer this governs is a direct SQL
insert, where the operator is already the database owner.

### Finding a gap

With no deletes and a transactional counter, a gap cannot occur. To check
anyway:

```sql
SELECT year, expected
FROM (
    SELECT substring(numero from 4 for 4)::int AS year,
           generate_series(1, max(substring(numero from 9)::int)) AS expected
    FROM invoices
    WHERE numero ~ '^FA-[0-9]{4}-[0-9]+$'
    GROUP BY 1
) s
WHERE NOT EXISTS (
    SELECT 1 FROM invoices
    WHERE numero = 'FA-' || s.year || '-' || lpad(s.expected::text, 4, '0')
);
```

An empty result means the series is intact.


## Invoice numbers run in issue-date order

Invoice 3 cannot be dated before invoice 2 (#39). Formally, within one year's
series, `numero_a < numero_b` implies `date_emission_a <= date_emission_b`.

This held by accident until it was enforced. `date_emission` was hardcoded to
`date.today()` and `InvoiceCreate` never accepted it, so invoices could only be
created in order -- an implementation detail, not a guarantee. It would have
broken the first time anything backdated, imported history, or edited a date.

### Why a trigger and not a CHECK

The invariant holds **between rows**, and a `CHECK` sees only one row. A trigger
can look at the others, and it is also the only place that catches
`migrate_data.py` and `insert_invoices.py`, which write to this database
directly.

`invoice_number_follows_date` fires on insert, and on any update of
`date_emission` or `numero`. It checks **both directions**, because an update
can break the order from either side: moving an early invoice's date forward
past a later one, or a later invoice's date back before an earlier one.

### Dates may repeat

Several invoices are routinely issued on one day, so the rule is "not earlier
than", never "strictly later than". The second invoice of any morning would
otherwise be refused. `db/verify_constraints.py` probes exactly that case and
expects it to be **accepted**.

### Each year is its own series

2028 starts fresh and is not ordered against 2027, matching the per-year
numbering decided in #38.

### Backdating

Not currently possible through the API: `date_emission` is set server-side and
`InvoiceCreate` does not accept it. This change does not add backdating; it
means the invariant will already hold when backdating is added.

Two rules will then apply together: a date cannot break the series order (this
one), and it cannot fall in a closed month (the period seal from #42). Between
them, backdating is confined to the open month and to a position consistent with
the number -- which is the behaviour the accountant described.

### Cost

The two series triggers scan for neighbouring numbers on every insert, which
`ix_invoices_series` serves -- a partial expression index over the extracted year
and number, since `substring()` cannot use an ordinary index on `numero`.

Measured with 4000 invoices in one year's series:

| | per insert |
|---|---|
| with `ix_invoices_series` | 9.3 ms |
| without it | 15.1 ms |

Still slow for a hot write path, and deliberately accepted: this company issues
a few invoices a day, and the alternative is a series the accountant cannot
rely on. The figure grows with the size of a single year's series, so it is
worth re-measuring if volume ever changes by an order of magnitude.


## The monthly accounting period

The accountant works the books a month at a time. `accounting_periods` holds one
row per month (#42).

A table, not a month derived from `date_emission`, because closing is an **event**
rather than a property of the invoices: it has an actor, a moment and a result.
Deriving the month would record none of those, so nobody could answer "who closed
January, and when".

| Column | Meaning |
|---|---|
| `periode` | a `DATE` standing for the month, pinned to the 1st (same convention as `payslips.periode`) |
| `state` | `OPEN` or `CLOSED` |
| `closed_at`, `closed_by_id` | who closed it and when; null while open |
| `invoice_count`, `total_ht`, `total_ttc` | what the close counted, recorded as it ran |

`ck_period_close_is_complete` keeps those consistent: an open period carries no
close details, and a closed one carries all of them. A row can never claim to be
closed by nobody.

The totals are worth keeping because the invoices are frozen afterwards, so a
recount at any later date should still match. A mismatch means something
bypassed the rules.

### Closing refuses while the books are unfinished

`POST /api/periods/{YYYY-MM}/close` returns **409 with the list of invoices
blocking it** if any invoice in the month is not `completed`.

That is the decided rule rather than a convenience. Archived is terminal (#41),
so closing over unfinished work would freeze invoices nobody had booked, and
they could never be booked afterwards. Refusing gives the accountant a worklist
instead of a silent outcome.

`GET /api/periods/{YYYY-MM}` previews the same figures and the same blocking
list without closing anything, because the close cannot be undone.

### A closed month admits no further invoices

This is the rule that gives the close its meaning. The trigger
`invoice_period_is_open` refuses any invoice inserted into, or moved into, a
closed month.

Without it, closing would change nothing: an invoice dated into January could
still appear after January had been reported as final, and the totals recorded
on the period row would quietly stop matching the invoices they counted.

It is a trigger rather than an API check because `migrate_data.py` and
`insert_invoices.py` write to this database directly.

### There is no reopen, and that is a decision

A closed month stays closed. Its figures never change afterwards, which is what
makes them reportable. A mistake found later is corrected by issuing a new
document in the open month, referencing the original -- never by editing a
closed one.

A reopen could not do what it appears to do anyway: the #41 trigger refuses to
un-archive an invoice, so a reopened period would be able to gain new invoices
while its existing ones stayed frozen, and its recorded totals would be wrong
either way.

If the accountant turns out to need an escape hatch, it belongs here with an
audit record, not as a column someone edits by hand. Watch for anyone asking to
"just fix it in the database" -- that is the signal.

### Who may close

Admin and accountant. `rh` is excluded, exactly as it is for an invoice's
processing status: this is bookkeeping, not a commercial act. Enforced by the
router dependency and again by the `accounting_periods_write` policy, so a
direct connection as the application role cannot bypass it.

Every signed-in role may **read** the periods -- an employee filing an expense
has a legitimate reason to know which months are open. With no identity at all,
the table reads as empty.


## Indexes

Every index is justified by a measured query plan rather than by convention.
The procedure is reproducible on any environment:

```bash
# Fill the tables; --scale multiplies the volumes
python db/seed_perf_data.py --scale 10

# Print the plan the planner chooses for each access path
python db/measure_indexes.py

# Remove the fixtures again
python db/seed_perf_data.py --clear
```

`measure_indexes.py` flags any path still falling back to a sequential scan.
One is expected and deliberate: filtering `leave_requests` by `statut` has only
three distinct values, so an index saves about 7% and is not worth the write
cost. Everything else uses an index.

Measuring matters because an empty database cannot answer the question. With no
rows, PostgreSQL scans sequentially whatever indexes exist, because reading
nothing is cheaper than consulting an index -- so on an empty database every
index looks equally useless, and every plan looks the same.

### What a measurement changed

Three decisions came out differently than they would have by convention:

- `ix_users_email` looks redundant beside `ux_users_email_ci`, but is not. That
  index covers `lower(email)` and cannot serve `WHERE email = ?`. Dropping it
  turned login into a sequential scan, so it was kept.
- `payslips.employee_id` has no index of its own and needs none:
  `uq_employee_periode` is `(employee_id, periode)`, and a btree already serves
  lookups on its leading column.
- The invoice list index is ascending although the list reads newest first.
  PostgreSQL scans a btree backward at the same cost, so one ascending index
  serves both that and the accountant's ascending month range.

### Indexes that serve no query

`invoices.cree_par_id` and `leave_requests.valide_par_id` are indexed although
nothing selects on them. Both are `ON DELETE RESTRICT`, so deleting a user
makes PostgreSQL search the child table to check for references. Proving that
*no* row references the user means reading the whole table -- 1.7 ms against
20k invoices, while holding locks. With the index it is 0.045 ms.

### Redundant indexes

A primary key and a `UNIQUE` constraint each create an index already. The
models originally declared `index=True` on every primary key as well, which
produced a second, identical index on eight tables -- paid for on every insert
and update, and never chosen by the planner. Do not add `index=True` to a
primary key or to a column that already carries `unique=True`.

## Pagination

List endpoints take `limit` (default 50, maximum 200) and `offset`, and report
the unpaginated total in the `X-Total-Count` header. The cap is enforced by the
API, not left to the caller.

Ordering always ends in a unique tie-break, normally `id`. Without one, rows
that share a sort value have no defined order between queries, and a client
paging through the list sees some rows twice and never sees others. Walking 40
pages of the seeded invoices ordered by `date_emission` alone returned 123
duplicated rows out of 1000; adding `id` returned zero.

## Audit trail

`audit_events` records who did what (#63, AUDIT-DB-017). One row per sensitive
action, written by `app.services.audit.record_event()` inside the action's own
transaction: an action that fails or rolls back records nothing, and one that
commits is always recorded. An idempotent replay of an invoice creation creates
nothing, so it records nothing.

| Column | Meaning |
|---|---|
| `actor_id`, `actor_role` | the signed-in identity of the request, and its role at the time. NULL for an anonymous step (the two password-reset steps) |
| `action` | `entity.verb`, e.g. `invoice.approved` |
| `entity`, `entity_id` | the record acted on |
| `before`, `after` | the fields the action changed. Amounts are strings, so they stay exact |

### What is recorded

| Action | Where |
|---|---|
| `invoice.created` (both directions), `invoice.updated` | `app/routers/invoicing.py` |
| `invoice.submitted`, `.approved`, `.rejected`, `.sent` | the verification flow (#118) |
| `invoice.processing_status_changed` | the accountant's workflow |
| `accounting_period.closed` | `app/routers/accounting.py`; one event for the close, with the number of invoices archived |
| `leave_request.approved`, `.rejected` | `main.py` |
| `user.created`, `employee.created` | `main.py`; the role only |
| `user.updated`, `.role_changed`, `.deactivated`, `.reactivated` | `PATCH /api/users/{id}`, `POST .../deactivate` (#62); the changed fields, before and after |
| `user.activation_sent`, `user.activated` | the activation link (#62) |
| `user.password_reset_requested`, `user.password_reset` | `main.py`; an unknown e-mail records nothing |

Not recorded yet, because the endpoint does not exist: invoice cancellation
(#126). That issue adds it and must call `record_event()`.

**Never put a secret in `before`/`after`**: no password, hash, token or
temporary password. The trail is kept for years and read by people who must not
see them. `test_audit_trail.py` checks the account and reset flows for this.

### Append-only

- The application role holds `INSERT` and `SELECT` only. `UPDATE` and `DELETE`
  are revoked in the migration and again in `db/sql/001-roles-and-grants.sql`,
  whose blanket grant would otherwise restore `UPDATE` on every re-run.
  `setup_roles.py` fails its verification if they come back.
- `trg_audit_events_are_append_only` refuses `UPDATE` and `DELETE` from anyone,
  the owner included.
- `TRUNCATE` is never granted to the application role. The test suite empties
  the table with it between tests, as the owner.

### Who reads it, and who writes it

Row-level security: only the `admin` role reads the trail, through
`GET /api/audit-events` (filters `actorId`, `entity`, `entityId`, `action`,
`since`, `until`; `X-Total-Count`). Any request may write, but only in its own
name: the INSERT policy requires `actor_id` and `actor_role` to equal the
request's identity, or both NULL when nobody is signed in.

An actor is a foreign key with `ON DELETE RESTRICT`: an account that acted
cannot be deleted from under its trail. Accounts are deactivated, not deleted
(#62).

### Retention

**Proposed: 10 years, then purged**, aligned with the retention of the
accounting records the events describe. This is a proposal, not a confirmed
legal requirement: confirm the period with the business (and its accountant or
legal adviser) before deployment. Until then nothing is purged. A purge, when it
comes, runs as the owner with the append-only trigger disabled for that
statement only, and is itself recorded.

### Deferred from #63

- `created_by` / `updated_by` columns on business tables: the trail already
  answers "who" for every recorded action, and the invoice review history
  (`invoice_reviews`) keeps its own actors.
- `log_connections` and statement logging on the server: server configuration,
  part of the deployment milestone with the rest of #77.

## Accounts and sessions

How an account is created, signs in, and loses access (#62; AUDIT-DB-004,
-005, -009, -024).

### A token is checked against the account on every request

An access token is a JWT with `typ: "access"`, the account id and the
account's `token_version` at sign-in. `require_authentication` (main.py) checks
it before any route runs, and refuses it unless the account exists, is active,
is activated, and still has that `token_version`. A route that never loads the
current user is covered too. The role published to row-level security is the
account's, not the token's claim.

`token_version` goes up when the account is deactivated, when its role
changes, and when its password is reset or set by activation. Every session
issued before is then refused on its next request, instead of living out its
60 minutes. Editing a name does not sign anyone out.

### No delete; deactivation

Payslips and leave requests reference the account and payroll must be kept,
so an account is never deleted. `POST /api/users/{id}/deactivate` (or `PATCH`
with `isActive: false`) blocks it at once; `PATCH` with `isActive: true`
reactivates it. An admin cannot change their own role or deactivate
themselves, which also guarantees an active admin remains.

### Reset and activation links

Both are opaque random tokens (`secrets.token_urlsafe(32)`) sent by e-mail.
Only their SHA-256 is stored, in `account_tokens`; a database read hands out
nothing usable. Each is single use (`used_at`), expires (reset 1 hour,
activation 72 hours), and issuing a new one for the same purpose spends the
previous one. A token for one purpose is refused by the other endpoint, and
neither is ever accepted as a session.

`POST /api/users` creates the account with an unusable password and e-mails an
activation link: no password is chosen by the admin, returned in the response
or sent by e-mail. The account cannot sign in until its owner sets a password
through `POST /api/activate`. `activationEmailSent` in the response says
whether the e-mail left; `POST /api/users/{id}/activation` sends a new link.
Accounts that existed before #62 were marked activated by its migration.

A new password must be 12 characters at least and 72 bytes at most (bcrypt
reads no further, so a longer one would be silently truncated).

### Sign-in does not reveal who has an account

Every refusal is the same 401 `Invalid credentials`, whatever the reason:
unknown e-mail, wrong password, inactive or not activated. An unknown e-mail
still runs one bcrypt check against a dummy hash, so it takes as long as a
known one; the audit measured 24 ms against 292 ms before. `forgot-password`
answers the same for every e-mail.

### Not covered yet

- Rate limiting of `/api/login` and the reset endpoints. It belongs with the
  attempt counter 2FA needs (#44), in the deployment milestone.
- Changing one's own password from Settings: the form there is a placeholder.
  When it is built it must check the current password, apply the same policy
  and bump `token_version`.
- A server-side sign-out of one session. Signing out clears the browser's
  token; revoking every session is what deactivation and a reset do.

## Values and responses (#77)

### Closed sets are constrained by the database

A column that holds one of a fixed set of values (a role, a status, a type) is
never free text (AUDIT-DB-019). The rule, applied everywhere:

- **A workflow state, mirrored by a Python enum** - invoice `statut`,
  `processing_status`, `review_status`, review `action`, `direction`, leave
  `type_conge` and `statut`, period `state`, `employment_status` - is a
  PostgreSQL enum. Adding a state is a migration, which is the point: a new
  state needs its transitions and triggers reviewed.
- **A small set no workflow moves through** - `users.role`, notification
  `tone`, token `purpose`, invoice `series` - is a string with a `CHECK`. It is
  cheaper to change, and a PostgreSQL enum cannot drop a value.

Open on purpose, and listed in `test_responses.py`: audit `action` and
notification `kind` (event names that grow with features), notification
`ref_type`, and audit `actor_role` (a snapshot the INSERT policy already holds
to the caller's role). The test fails for any other closed-set column the
database does not constrain.

**Roles stay a fixed set**, not a table. Permissions are not configurable, and
the row-level security policies name roles literally; a roles table would only
move the list without making anything configurable. Revisit if per-role
permissions ever become something an admin edits. The `rh` role that the
invoice routes still listed was dropped: `ck_users_role` meant no account could
hold it.

### Every JSON response is an allowlist

Every route that answers with JSON declares a response model, so a field
reaches the client only if a schema names it (AUDIT-DB-020). The denylist
serialisation the audit found (`obj.__dict__` minus private columns) exposed
any column added later; it was removed with `GET /api/data` (#55) and must not
come back. `test_responses.py` fails for a route without a response model
(the PDF download, which returns a file, is the one exception) and for any
response that carries a password hash, a token or a token hash.

## Languages (#135)

French and English, French by default. Everything the server writes for a
person comes from `app/i18n.py`, where each French text sits next to its
English one:

| What | Language |
|---|---|
| API errors, dates and labels in responses | the request's `Accept-Language` (the UI sends its current language); French without it |
| Notification texts | rendered when read, in the request's language, from `notifications.kind` and `params`; `message` keeps an English copy for SQL readers |
| E-mails (activation, reset, reminders) | the recipient's `users.locale` |
| Invoice PDF | the client's `clients.locale`, so an invoice prints the same way whoever downloads it; a supplier bill, the request's |

`users.locale` is set by the admin at creation and edit, and by its owner
through `PUT /api/me/locale`, which calls `auth_set_locale()`: that function
changes only the caller's own row, because the UPDATE policy on `users` is
the admin's (#76).

Database triggers raise their messages in English; `translate_db_message()`
recognises each one and answers in the request's language. A new trigger
message needs its pattern and both texts in the catalog, or
`test_every_trigger_message_is_recognised` fails. API errors are
`ApiError(status, key, **params)`, returned as `{"detail": <text>, "code": <key>}`.

Amounts are Tunisian dinars with three decimals in both languages
(`1 234,500 TND`, `1,234.500 TND`); the invoice PDF printed `$` before.
