"""Test defaults: artifacts stay in memory unless the shell sets ARTIFACT_SERVICE.

Set before the app is imported; load_dotenv() in app.config does not override it, so a
local .env with ARTIFACT_SERVICE=gcs does not make unit tests write to the bucket.
"""

import os

os.environ.setdefault("ARTIFACT_SERVICE", "memory")
