# Hassio Data Log

Hassio Data Log is a Home Assistant custom integration for reliably recording
selected entity readings and free-form automation events to a local Hassio Data
Log HTTP service.

It does not connect to Postgres directly. The logger service remains the single
database boundary.

## Install with HACS

1. In HACS, open the menu in the top-right corner and choose **Custom repositories**.
2. Add `https://github.com/mattpitts74/hassio-data-log` as an **Integration**.
3. Download **Hassio Data Log**, then restart Home Assistant.
4. Add **Hassio Data Log** from **Settings → Devices & services**.
5. Enter the URL of your local logger, for example `http://192.168.0.10:8099`.

The setup flow verifies the logger health endpoint before saving.

## Add a sensor

Open the integration's **Configure** menu and select **Add sensor**. Choose:

- the Home Assistant entity;
- a logging interval (1, 5, 15, 30, or 60 minutes).

The integration sends an initial reading immediately, then uses Home Assistant's
event-loop timer at the selected cadence. It includes the entity ID,
friendly name, unit, device class, and state class with each reading. A stable
database key such as `garden_light` is created automatically from the friendly
name. The selected interval is included too, allowing the logger to identify
gaps accurately in long-term charts and summaries.

## Log an automation event

```yaml
action:
  - service: hassio_data_log.log_event
    data:
      event_type: irrigation_completed
      message: North bed watering finished
      data:
        duration_minutes: 15
        zone: north_bed
```

## Logging visibility and diagnostics

The integration creates one **Hassio Data Log** device with a **Delivery
status** sensor. It keeps the entity list uncluttered while making every
configured source visible in the sensor's attributes:

- logger reachability, queued record count, last successful delivery, and the
  most recent error;
- a count of sources with an issue; and
- `configured_source_details`, listing each entity, database key, interval,
  latest sample/upload time, and current result (`Uploaded`, `Queued`, or
  `Unavailable`).

Add the Delivery status entity to a dashboard as a native Tile card, then tap
it to inspect the source list. Failed telemetry and event deliveries are stored
persistently inside Home Assistant and retried every five minutes (up to 500
records).

Use `hassio_data_log.log_now` from Developer Tools to immediately log all
configured sources, or select one entity to test only that source.

Use the integration's **Reconfigure** action to safely change the logger URL.

## Development and maintenance

See [DEVELOPMENT.md](DEVELOPMENT.md) for the data contract, queue behavior,
source layout, validation steps, and HACS release workflow.
