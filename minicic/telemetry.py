"""Local SDK exporters: allowlisted metadata, bounded queue, rotating JSONL."""
import json
import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path

from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor, SpanExporter, SpanExportResult
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import MetricExporter, MetricExportResult, PeriodicExportingMetricReader
from opentelemetry.sdk.resources import Resource
from sqlalchemy import event


def json_logger(directory, name):
    path = Path(directory)
    path.mkdir(parents=True, exist_ok=True, mode=0o700)
    logger = logging.Logger("minicic." + name)
    handler = RotatingFileHandler(path / (name + ".jsonl"), maxBytes=8_000_000, backupCount=3)
    handler.setFormatter(logging.Formatter("%(message)s"))
    # Export failures must be observable, not swallowed by logging's default handler.
    def fail(record):
        raise OSError("exportacao_local_falhou")
    handler.handleError = fail
    logger.addHandler(handler)
    return logger


class SpanJSON(SpanExporter):
    def __init__(self, logger):
        self.logger, self.failures = logger, 0

    def export(self, spans):
        try:
            for span in spans:
                self.logger.info(json.dumps({"name": span.name, "trace_id": f"{span.context.trace_id:032x}",
                    "span_id": f"{span.context.span_id:016x}", "parent_id": f"{span.parent.span_id:016x}" if span.parent else None,
                    "start_ns": span.start_time, "end_ns": span.end_time,
                    "attributes": dict(span.attributes or {})}, ensure_ascii=False))
            return SpanExportResult.SUCCESS
        except Exception:
            self.failures += 1
            return SpanExportResult.FAILURE


class MetricJSON(MetricExporter):
    def __init__(self, logger):
        super().__init__()
        self.logger, self.failures = logger, 0

    def export(self, metrics_data, timeout_millis=10000, **kwargs):
        try:
            for resource in metrics_data.resource_metrics:
                for scope in resource.scope_metrics:
                    for metric in scope.metrics:
                        for point in metric.data.data_points:
                            self.logger.info(json.dumps({"name": metric.name,
                                "time_ns": point.time_unix_nano, "attributes": dict(point.attributes),
                                "value": getattr(point, "value", None), "count": getattr(point, "count", None),
                                "sum": getattr(point, "sum", None), "min": getattr(point, "min", None),
                                "max": getattr(point, "max", None)}))
            return MetricExportResult.SUCCESS
        except Exception:
            self.failures += 1
            return MetricExportResult.FAILURE

    def force_flush(self, timeout_millis=10000):
        return True

    def shutdown(self, timeout_millis=30000, **kwargs):
        pass


class DropCounter(logging.Handler):
    def __init__(self):
        super().__init__()
        self.count = 0

    def emit(self, record):
        if record.getMessage().startswith("Queue full, dropping"):
            self.count += 1


class Telemetry:
    def __init__(self, engine, directory, instance):
        resource = Resource.create({"service.name": "minicic", "service.instance.id": instance})
        self.provider = TracerProvider(resource=resource)
        self.meter_provider = None
        self.exporters = []
        self.drops = DropCounter()
        logging.getLogger("opentelemetry.sdk._shared_internal").addHandler(self.drops)
        if directory:
            self.exporters = [SpanJSON(json_logger(directory, "traces")), MetricJSON(json_logger(directory, "metrics"))]
            self.provider.add_span_processor(BatchSpanProcessor(self.exporters[0], max_queue_size=2048,
                max_export_batch_size=128, schedule_delay_millis=1000))
            self.meter_provider = MeterProvider(resource=resource, metric_readers=[
                PeriodicExportingMetricReader(self.exporters[1], export_interval_millis=5000)])
            meter = self.meter_provider.get_meter("minicic")
            self.requests = meter.create_counter("http.requests")
            self.duration = meter.create_histogram("http.duration.ms", unit="ms")
        self.tracer = self.provider.get_tracer("minicic")
        self.operations = json_logger(directory, "operations") if directory else None
        self.directory = directory

        @event.listens_for(engine, "before_cursor_execute")
        def before(conn, cursor, statement, parameters, context, executemany):
            # Statement and parameters intentionally never enter a span.
            verb = statement.lstrip().split(None, 1)[0].upper() if statement.strip() else "OTHER"
            verb = verb if verb in {"SELECT", "INSERT", "UPDATE", "DELETE", "BEGIN", "COMMIT", "SHOW"} else "OTHER"
            context._minicic_span = self.tracer.start_span("db." + verb, attributes={"db.system.name": "postgresql", "db.operation.name": verb})

        @event.listens_for(engine, "after_cursor_execute")
        def after(conn, cursor, statement, parameters, context, executemany):
            context._minicic_span.end()

        @event.listens_for(engine, "handle_error")
        def error(context):
            span = getattr(context.execution_context, "_minicic_span", None)
            if span:
                span.end()

    def record(self, operation, status, milliseconds):
        if self.meter_provider:
            attrs = {"http.route": operation, "http.response.status_code": status}
            self.requests.add(1, attrs)
            self.duration.record(milliseconds, attrs)

    def failure(self, code, request_id):
        if self.operations:
            try:
                self.operations.error(json.dumps({"event": code, "request_id": request_id}))
            except Exception:
                pass

    def shutdown(self):
        self.provider.force_flush()
        self.provider.shutdown()
        if self.meter_provider:
            self.meter_provider.shutdown()
        if self.directory:
            Path(self.directory, "export-status.json").write_text(json.dumps({
                "export_failures": sum(x.failures for x in self.exporters),
                "queue_drops": self.drops.count, "queue_capacity": 2048, "sampling": "100%", "metric_interval_seconds": 5}) + "\n")
        logging.getLogger("opentelemetry.sdk._shared_internal").removeHandler(self.drops)
        for exporter in self.exporters:
            for handler in exporter.logger.handlers:
                handler.close()
