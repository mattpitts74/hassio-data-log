# Hassio Data Log: development reference

This document explains the purpose, architecture, data contract, and release
workflow for the Hassio Data Log integration. It is the starting point for any
future work on the integration.

## Purpose and boundary

Hassio Data Log records selected Home Assistant entity states and automation
events in the separate Hassio Data Log service. It is deliberately an HTTP
client only: it **never connects to Postgres directly**.

```text
Home Assistant custom integration
  -> http://192.168.0.10:8099 (Hassio Data Log API)
  -> Postgres (owned by the logger service)
```

The integration must remain independent from the fixed legacy greenhouse
snapshot flow (`POST /log`). That legacy flow is proven in production and is
not managed by this integration.

## API contract

The integration expects the logger service to provide:

| Endpoint | Use | Expected success |
| --- | --- | --- |
| `GET /health` | Validate setup and reconfiguration | `200` |
| `POST /log/telemetry` | Scheduled entity reading | any `2xx` |
| `POST /log/event` | Free-form automation event | any `2xx` |

### Telemetry payload

```json
{
  "sensor_key": "garden_light",
  "entity_id": "sensor.garden_light_sensor",
  "value": 52218.4,
  "friendly_name": "Garden Light Sensor",
  "unit_of_measurement": "lx",
  "device_class": "illuminance",
  "state_class": "measurement"
}
```

`sensor_key` is a stable user-defined slug. Prefer meaningful keys such as
`garden_light`, `pond_temperature`, or `front_door_state`; do not rename a key
casually because it is the stable grouping key in the telemetry database.

### Automation event payload

```yaml
service: hassio_data_log.log_event
data:
  event_type: irrigation_completed
  message: North bed watering finished
  data:
    duration_minutes: 15
    zone: north_bed
```

The API stores `event_type`, `message`, and arbitrary JSON-compatible `data`.
Do not add a dedicated API endpoint for each automation type.

## User-facing configuration

The integration has one config entry. Its data holds the logger URL.

- **Initial setup** validates `GET /health` before creating the entry.
- **Reconfigure** changes the URL and validates it before reloading.
- **Options → Add sensor** selects an entity and chooses 1, 5, 15, 30, or 60
  minute logging. It derives a readable, collision-safe `sensor_key` from the
  entity's friendly name automatically.
- **Options → Change sensor frequency** updates only the schedule. The
  selection label uses the HA friendly name, current interval, and key.
- **Options → Remove sensor** stops future scheduled posts but does not delete
  historic database records.

Configured sensor details are stored in the config entry's options. A sensor
record contains an opaque internal ID, entity ID, stable `sensor_key`, saved
friendly-name fallback, and interval key.

## Reliability behavior

`HassioDataLogRuntime` owns all HTTP delivery.

1. Each configured entity posts once after setup, then a Home Assistant
   `async_track_time_interval` callback schedules later posts at its selected interval.
2. The HTTP client retries one transient failure after one second.
3. If delivery still fails, the record is appended to a Home Assistant
   `Store`-backed queue, surviving restarts.
4. The queue is retried every five minutes and is also flushed before new
   records are sent, preserving order.
5. The queue is capped at 500 records. If full, the oldest records are dropped
   and a warning is logged.

This is at-least-once delivery in the normal case. A timeout after the logger
has committed a record can result in a duplicate; the logger API currently has
no idempotency key. If duplicate prevention becomes important, add a client
generated `event_id`/`reading_id` and enforce uniqueness in the logger API and
database together.

Unavailable HA states (`unknown`, `unavailable`, empty, and `none`) are skipped
rather than logged as misleading values. Normal scalar states are converted to
booleans, integers, floats, or strings before posting.

## Diagnostics

The integration provides a **Delivery status** sensor. Its attributes include:

- logger URL and reachability;
- number of queued records;
- failed post count;
- most recent successful and failed delivery timestamps;
- most recent failure summary;
- number of configured sensors.
- number of sources currently queued or unavailable;
- active schedules and the most recent scheduled callback timestamp.

`configured_source_details` is the per-source diagnostic list. Each entry has
the HA entity ID, database key, interval, current status, and—once sampled—the
latest sample and successful upload times. `Uploaded` means the logger API
accepted the post; `Queued` means delivery will be retried; `Unavailable` means
the source currently has no usable HA state.

Use `hassio_data_log.log_now` from Developer Tools to test all configured
sources immediately, or pass `entity_id` to test just one source. Confirm the
result in Delivery status and, when needed, in the logger database.

Use this entity first when checking a reporting problem. Logger-side checks are
also available in its `telemetry_reading` and `automation_event` tables.

## Source layout

```text
custom_components/hassio_data_log/
  __init__.py       runtime, scheduling, delivery queue, service registration
  client.py         HTTP client and health check
  config_flow.py    setup, reconfigure, and sensor-management options flow
  const.py          domain, config keys, intervals, queue settings
  sensor.py         Delivery status entity
  services.yaml     HA service UI description
  translations/     custom-integration UI strings; use en.json directly
  brand/icon.png    integration icon
```

For custom integrations, use `translations/en.json`; Home Assistant does not
compile a core-style `strings.json` for custom components.

## Local development and checks

The source workspace for the full logger application is separate from this
repository. The integration-only repository intentionally contains no database
credentials, backups, Docker files, or logger server code.

### Local source location

The working copy used for integration development is:

```text
/home/mattpitts74/docker/hassio_db/greenhouse_logger/custom_components/hassio_data_log/
```

This is the copy to edit during logger-application work. It is **not** a Git
checkout. The publishable integration repository is:

```text
https://github.com/mattpitts74/hassio-data-log
```

Before publishing, copy or apply the intended changes from the local source
location into a clean clone of that repository and compare the directories.
Do not copy the wider `greenhouse_logger` workspace to HACS or to the public
repository.

Before releasing an integration update:

```bash
python3 -m py_compile custom_components/hassio_data_log/*.py
python3 -m json.tool custom_components/hassio_data_log/manifest.json >/dev/null
python3 -m json.tool custom_components/hassio_data_log/translations/en.json >/dev/null
```

Also test manually on live HA:

1. Install the updated release through HACS and restart HA.
2. Confirm the Delivery status sensor becomes `Connected`.
3. Add a low-risk sensor and verify a new `telemetry_reading` row.
4. Change its frequency and verify the next timestamp follows the new schedule.
5. Call `hassio_data_log.log_event` and verify an `automation_event` row.
6. Temporarily make the logger unavailable only if safe; confirm the queue
   grows, then recovers after the service returns.

## GitHub and HACS update workflow

This repository is public because HACS cannot install private GitHub
repositories. It contains only the integration.

Use this sequence for every publishable integration update:

1. Edit and test the local source at
   `/home/mattpitts74/docker/hassio_db/greenhouse_logger/custom_components/hassio_data_log/`.
2. Clone or update a clean checkout of `mattpitts74/hassio-data-log`, then copy
   only the changed integration files and documentation into it.
3. Review `git diff`, run the Python/JSON checks above, and confirm that every
   constant used by new runtime code is imported. This catches startup-only
   failures that syntax checks alone cannot find.
4. Update `custom_components/hassio_data_log/manifest.json` using SemVer and
   update `README.md`/this document when user-visible behavior changes.
5. Commit and push directly to `main` when that is the intended release path:

   ```bash
   git switch main
   git pull --ff-only origin main
   git add README.md DEVELOPMENT.md custom_components/hassio_data_log/
   git commit -m "Describe the change"
   git push origin main
   ```

6. Create a matching **published** GitHub release from `main`; HACS discovers
   releases, not only commits. For example:

   ```bash
   gh release create v0.2.10 --repo mattpitts74/hassio-data-log \
     --target main --title v0.2.10 --generate-notes
   ```

7. In HACS, run **Update information** for Hassio Data Log if the release does
   not appear immediately, then download the new version.
8. Restart Home Assistant to load the updated custom integration.
9. Verify all of the following before considering the release complete:

   - HACS shows installed version = available version, with no pending update.
   - **Settings → Devices & services** shows Hassio Data Log as loaded.
   - `sensor.delivery_status` is available and its
     `configured_source_details` attribute is present.
   - Call `hassio_data_log.log_now` for one low-risk configured source; it
     becomes `Uploaded`, the queue stays at zero, and the logger database gets
     a new `telemetry_reading` row.

If a custom integration fails after restart, inspect the Home Assistant system
log for `hassio_data_log` before making another release. Fix the error, bump the
patch version again, publish a new matching release, then repeat steps 7–9.

Users add this repository through **HACS → Integrations → Custom repositories**
with type **Integration**. HACS owns the files under
`/config/custom_components/hassio_data_log`; do not use the old manual archive
to overwrite an HACS-managed installation after this migration.

## Planned improvement candidates

- Add HA-native config-flow and runtime tests using the Home Assistant test
  framework.
- Add an explicit idempotency key to the logger API and queue envelopes.
- Support per-sensor state-change logging in addition to fixed intervals.
- Add a sensor management view that lists last delivery per configured sensor.
- Add optional API-token authentication when LAN-only access is no longer
  sufficient.
