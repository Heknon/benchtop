import logging
import time

from opentelemetry import trace

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
log = logging.getLogger("refunds")
tracer = trace.get_tracer("refunds")

for order_id, ok in [("o-1", True), ("o-2", False)]:
    # TODO: this logs before the span starts, so it has no trace_id
    log.info("refund requested", extra={"app.order.id": order_id})
    with tracer.start_as_current_span("refund") as span:
        span.set_attribute("app.order.id", order_id)
        time.sleep(0.02)
    # TODO: this logs after the span ends, so the error isn't linked to the trace
    if not ok:
        log.error("refund rejected by bank", extra={"app.order.id": order_id})
