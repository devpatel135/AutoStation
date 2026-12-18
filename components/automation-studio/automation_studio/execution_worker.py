"""Private subprocess adapter to the existing wrapper lifecycle, never a source runner."""
import json
import sys
from pathlib import Path


def main(argv=None):
    payload, root, result, mode = (argv or sys.argv[1:])
    from wrapper_core.testing import run_payload
    try:
        out = run_payload(Path(payload), tmp_root=Path(root), dry_run=mode == 'dry-run',
                          error_handling={'max_retries': 0})
        record = out.record
        status = record.get('status')
        # Never serialize arbitrary result/error/event/output strings across this boundary.
        safe = {'status': status if status in {'success','failed','escalated','skipped','cancelled','timeout','hung','dry_run'} else 'failed',
                'exit_code': out.exit_code if type(out.exit_code) is int else 1,
                'items': {key: value for key, value in (record.get('items') or {}).items()
                          if key in {'total','success','failed','skipped'} and type(value) is int and 0 <= value <= 100000000},
                'duration_ms': max(0, min(int(record.get('duration_ms') or 0), 1000000))}
    except Exception:
        safe = {'status': 'failed', 'exit_code': 1, 'items': {}, 'diagnostic': 'Lifecycle failed; review trusted source and required locally installed dependencies'}
    Path(result).write_text(json.dumps(safe), encoding='utf-8')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
