"""Send one tiny span and print Sentry's HTTP answer."""
import logging, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "vendor"), str(ROOT / "bench"), str(ROOT / "profile/plugins")]
import run, burn_detective as bd
logging.basicConfig(level=logging.WARNING); logging.getLogger("urllib3.connectionpool").setLevel(logging.DEBUG)
bd.init_sentry(run.env_value("~/.config/sentry/credentials.env", "SENTRY_DSN"))
s = bd.traces.start_span(name="ingest check", parent_span=None, attributes={"sentry.op": "function"}); s.end()
print("trace", s.trace_id); bd.sentry_sdk.flush(timeout=20)
