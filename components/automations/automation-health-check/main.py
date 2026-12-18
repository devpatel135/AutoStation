"""Portable, read-only installation and scheduling health check."""
import platform
import wrapper_core as wrapper


@wrapper.entrypoint
def main():
    wrapper.run_item('runtime', lambda: wrapper.log_event('runtime_ready', {'os': platform.system()}))
    wrapper.set_result(healthy=True, operating_system=platform.system())


if __name__ == '__main__':
    raise SystemExit(main())
