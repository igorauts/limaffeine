"""Manager-only child process for the normal START read-only audit.

Import the instance's pinned engine and run its unchanged main() once.  The
child reports only a bounded set of exit statuses; the manager alone owns
retries.  Upgrade audits continue to execute the original engine entrypoint.
No credentials, API bodies or UID are returned in the retry protocol.
"""
import http.client
import importlib.util
import os
from pathlib import Path
import ssl
import sys

# Private manager/child contract, independent of engine/release versions.
# The opaque upstream error is deliberately not called "transport": old Reader
# IPC combines transport, response/rejection and some snapshot failures.
RETRY_REASONS = {
    75: 'reader_upstream_unverified',
    76: 'reader_ipc_unavailable',
    77: 'reader_quota_or_busy',
    78: 'reader_rate_limit',
    79: 'get_transport_or_http_retry_exhausted',
}


def classify_failure(engine, exc, reader_unavailable, reader_empty):
    """Only explicit engine exception types + typed cause, never text matching."""
    if not isinstance(exc, engine.ExchangeTemporary):
        return 1, None
    cause = exc.__cause__
    if isinstance(cause, reader_empty):
        return 1, 'reader_zero_unproven'
    if isinstance(cause, reader_unavailable):
        reason = getattr(cause, 'reason', None)
        if reason == 'okx_error':
            return 75, RETRY_REASONS[75]
        if reason in ('reader_down', 'ipc_timeout', 'ipc_transport_failure'):
            return 76, RETRY_REASONS[76]
        if reason in ('quota_timeout', 'reader_busy'):
            return 77, RETRY_REASONS[77]
        if reason == 'okx_rate_limit':
            return 78, RETRY_REASONS[78]
        # Includes invalid_request/reader_rejected/snapshot_rejected and
        # unknown future reasons. No retry permission from logical rejection.
        if reason in ('invalid_request', 'reader_rejected', 'snapshot_rejected'):
            return 1, reason
        return 1, 'reader_reason_unrecognized'
    # Do not confuse an arbitrary filesystem/gate OSError with network IO.
    if isinstance(exc, engine.RateLimitedError) or isinstance(
            cause, (TimeoutError, ConnectionError, http.client.HTTPException,
                    ssl.SSLError)):
        return 79, RETRY_REASONS[79]
    return 1, None


def run_engine_audit(engine_path):
    path = Path(engine_path)
    if path.name != 'okx_bot.py' or path.is_symlink() or not path.is_file():
        raise RuntimeError('Invalid instance engine path')
    root = path.resolve().parent
    if root != Path.cwd().resolve():
        raise RuntimeError('Invalid instance audit working directory')
    if (os.environ.get('OKX_GRID_AUDIT') != 'READ_ONLY' or
            any(k.startswith('OKX_GRID_') and k != 'OKX_GRID_AUDIT'
                for k in os.environ)):
        raise RuntimeError('Only strict READ_ONLY startup audit is permitted')
    # Python -I isolates the interpreter from PYTHONPATH and the user site;
    # only this instance's pinned modules are used, not shared engine modules.
    sys.path.insert(0, str(root))
    sys.argv = [str(path)]
    spec = importlib.util.spec_from_file_location('_limaffeine_start_audit_engine', path)
    if spec is None or spec.loader is None:
        raise RuntimeError('Cannot load instance engine')
    engine = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = engine
    spec.loader.exec_module(engine)
    if (engine.AUDIT is not True or engine.LIVE is not False or
            engine.STATS_ONLY or engine.TERMINAL_ONLY):
        raise RuntimeError('Refusing non-audit engine execution')
    if not engine.ENV.get('OKX_POSITION_READER_SOCKET'):
        raise RuntimeError('Shared Reader socket is required for startup audit')
    from okx_position_reader_client import PositionReaderUnavailable, PositionReaderEmpty

    # Strict startup-only guard: no trade REST writes or direct position GET,
    # even if the control mode changes between manager checks. Other normal
    # GETs and all existing engine reconciliation/financial checks are intact.
    original_req = engine.A.req

    def reader_only_req(method, route, *args, **kwargs):
        if method != 'GET' or route.split('?', 1)[0] == '/api/v5/account/positions':
            raise RuntimeError('Startup audit forbids exchange writes and direct position GET')
        return original_req(method, route, *args, **kwargs)

    engine.A.req = reader_only_req
    try:
        engine.main()
    except Exception as exc:
        status, reason = classify_failure(
            engine, exc, PositionReaderUnavailable, PositionReaderEmpty)
        if reason is not None:
            print('START_AUDIT_FAILURE reason=' + reason, file=sys.stderr, flush=True)
        else:
            # Same operator-facing engine message as the original entrypoint.
            print('⛔ STOP:', str(exc), file=sys.stderr, flush=True)
        return status
    finally:
        engine.A.req = original_req
    return 0


def main():
    if len(sys.argv) != 2:
        print('START_AUDIT_FAILURE invalid invocation', file=sys.stderr)
        return 1
    try:
        return run_engine_audit(sys.argv[1])
    except KeyboardInterrupt:
        print('Проверка прервана. Торговля не запущена.', file=sys.stderr, flush=True)
        return 130
    except SystemExit:
        # Only a normal main() return is success; never trust arbitrary exit
        # status from an imported engine to authorize a retry or activation.
        print('START_AUDIT_FAILURE unexpected engine exit', file=sys.stderr, flush=True)
        return 1
    except Exception as exc:
        print('⛔ STOP:', str(exc), file=sys.stderr, flush=True)
        return 1


if __name__ == '__main__':
    sys.exit(main())
