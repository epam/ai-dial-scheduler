## schedules
- id: str <- PK, Logical FK to apscheduler_jobs.id (only used for joins, no real FK constraint)
- created_at: datetime
- updated_at: datetime
- display_name: str
- created_by: str
- service_id: str <- external service whose on-behalf-of credentials authenticate this
  schedule's execution, e.g. "dial-native"; required on create, backfilled to "dial-oauth"
  for schedules that existed before this column was added, then set to "dial-native" for
  every row when the scheduler adopted DIAL-native offline delegation
- trigger: json
- kwargs: json
- model: str | None <- GENERATED ALWAYS AS (kwargs -> 'payload' ->> 'model') STORED.
  Database-owned projection used by the schedules list and its `model` filter; NULL when the
  payload carries no model (REST/SSE targets). It exists so listing and filtering never detoast
  the whole `kwargs` document, which dominates the cost once payloads hold long chat histories.
  Being generated it cannot drift from `kwargs`, and writes to it are rejected by PostgreSQL
- is_deleted: bool <- soft-delete marker, NOT NULL DEFAULT false; set to true by DELETE
  /schedules/{id} only when the schedule has run history (otherwise the row is deleted outright).
  Never cleared — there is no restore. Rows that existed before this column was added were
  backfilled to false
- timezone: str <- VARCHAR(64) NOT NULL DEFAULT 'UTC'; IANA timezone identifier in which the
  trigger's cron fields and naive datetimes are evaluated, stored exactly as submitted (legacy
  names such as "Europe/Kiev" are not renamed). Rows that existed before this column was added
  were backfilled to 'UTC', which is how they had always been evaluated


## schedule_runs
- id: uuid
- created_at: datetime
- updated_at: datetime
- end_time: datetime | None
- status: str = "success|error|in_progress|missed",
- result: json
- schedule_id: str <- FK to schedules.id (on delete protect)
- schedule_snapshot: json <- store schedule's display name, trigger and kwargs
- conversation_id: str | None <- addressable DIAL conversation id created for the run; NULL when
  no conversation was created
- resolved_budget: str | None <- VARCHAR(256) NULL; the DIAL budget sent as `X-DIAL-BUDGET` with
  the run's target requests, written once before the first attempt (so failed runs keep it). NULL
  when the run had no budget, failed before or during budget resolution, the value could not be
  persisted (logged as `resolved_budget_persist_failed`), or the run predates this column (no
  backfill)
