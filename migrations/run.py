"""Entrypoint for the migrations Job container.

Runs `prisma migrate deploy` against the LiteLLM writer database using the
recovery logic in `litellm_proxy_extras.ProxyExtrasDBManager.setup_database`
(P3005 baseline + P3009/P3018 idempotent-error handling, retries, etc.), then
builds the request-log indexes the migrations leave out
(`litellm_proxy_extras.request_log_indexes`), waiting for them. The job exits
non-zero when an index could not be built so that it is rerun. A serving proxy
that runs the migrations itself builds the same indexes in the background once
it serves.

Env vars:
  DATABASE_URL                  required unless it can be assembled at
                                startup from the discrete DATABASE_* vars
                                (password auth) or minted from an IAM token
                                (`IAM_TOKEN_DB_AUTH=true`)
  DIRECT_URL                    optional — used by `migrate diff` when the
                                primary URL is a pooler (e.g. Neon -pooler)
  USE_V2_MIGRATION_RESOLVER     "false" → fall back to the v1 resolver
                                (legacy diff-and-force recovery). Defaults
                                to "true": the v2 resolver avoids the schema
                                thrashing seen during rolling deploys when
                                two LiteLLM versions contend for the same DB.
  USE_PRISMA_DB_PUSH            "true" → use `prisma db push` instead of
                                `migrate deploy`. Default false.
"""

import os
import sys
from collections.abc import Callable
from typing import Final

from litellm_proxy_extras._logging import logger
from litellm_proxy_extras.utils import ProxyExtrasDBManager, str_to_bool

from litellm.proxy.db.db_url_settings import DatabaseURLSettings

PENDING_MIGRATIONS_EXIT_CODE: Final = 10


def _apply_database_url() -> bool:
    DatabaseURLSettings.from_env().apply_to_env()
    return bool(os.getenv("DATABASE_URL"))


def pending_migration_check(
    pending_names: Callable[[], tuple[str, ...]],
    *,
    use_db_push: bool,
) -> int:
    if use_db_push:
        sys.stdout.write("Prisma db push mode requires a full database backup.\n")
        return PENDING_MIGRATIONS_EXIT_CODE

    pending: Final = pending_names()
    if not pending:
        sys.stdout.write("No pending Prisma migrations.\n")
        return 0

    sys.stdout.write(f"{len(pending)} pending Prisma migration(s): {', '.join(pending)}\n")
    return PENDING_MIGRATIONS_EXIT_CODE


def main() -> int:
    args: Final = tuple(sys.argv[1:])
    use_db_push: Final = str_to_bool(os.getenv("USE_PRISMA_DB_PUSH"))

    if args == ("--has-pending-migrations",):
        if not use_db_push and not _apply_database_url():
            logger.error(
                "DATABASE_URL is not set and could not be assembled from the "
                "DATABASE_* env vars — cannot inspect pending migrations."
            )
            return 1
        return pending_migration_check(
            ProxyExtrasDBManager.pending_migration_names,
            use_db_push=use_db_push,
        )

    if args:
        sys.stderr.write(f"Unknown migration entrypoint arguments: {' '.join(args)}\n")
        return 2

    if not _apply_database_url():
        logger.error(
            "DATABASE_URL is not set and could not be assembled from the DATABASE_* env vars — cannot run migrations."
        )
        return 1

    # v2 is the safer default for componentized deploys: it skips the
    # diff-and-force recovery from v1 that caused schema thrashing during
    # rolling deploys. Set USE_V2_MIGRATION_RESOLVER=false to opt back into v1.
    use_v2 = str_to_bool(os.getenv("USE_V2_MIGRATION_RESOLVER", "true"))

    logger.info(
        "Starting prisma migration job (use_migrate=%s, use_v2_resolver=%s)",
        not use_db_push,
        use_v2,
    )
    ok = ProxyExtrasDBManager.run_migration_job(
        use_migrate=not use_db_push,
        use_v2_resolver=use_v2,
    )
    if not ok:
        logger.error("Migration job failed after retries.")
        return 1
    logger.info("Migration job completed successfully.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
