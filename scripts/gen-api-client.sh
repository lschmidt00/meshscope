#!/usr/bin/env bash
# Erzeugt den typisierten API-Client des Frontends aus dem OpenAPI-Schema des Backends.
# Nach jeder Änderung an API-Schemas ausführen (der Backend-Test test_openapi_up_to_date prüft das).
set -euo pipefail
root="$(cd "$(dirname "$0")/.." && pwd)"
(cd "$root/backend" && uv run python -m fmo.openapi_export "$root/frontend/src/api/openapi.json")
(cd "$root/frontend" && npm run --silent gen:api)
echo "API-Client aktualisiert: frontend/src/api/schema.d.ts"
