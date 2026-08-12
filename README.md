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
name.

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

## Reliability and diagnostics

The integration exposes a **Delivery status** sensor. Its attributes include
logger reachability, queued record count, last successful delivery, the most
recent error, active schedules, and the most recent scheduler tick. Failed
telemetry and event deliveries are stored persistently
inside Home Assistant and retried every five minutes (up to 500 records).

Use the integration's **Reconfigure** action to safely change the logger URL.

## Development and maintenance

See [DEVELOPMENT.md](DEVELOPMENT.md) for the data contract, queue behavior,
source layout, validation steps, and HACS release workflow.
