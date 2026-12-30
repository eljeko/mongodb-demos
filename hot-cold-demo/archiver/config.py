from datetime import datetime, timedelta, timezone
import os

DB_NAME = "production"
HOT = "events"
COLD = "events_cold"
T0 = datetime(2026, 1, 10, 12, 0, tzinfo=timezone.utc)
T1 = T0 + timedelta(days=1)
HOT_WINDOW = timedelta(hours=72)
BATCH_SIZE = 2


def mongo_uri() -> str:
    return os.environ.get("MONGODB_URI", "mongodb://localhost:27017")
