"""Compatibility entry point for running the CLI from the repository root."""

from sprint_agent.cli import (
    DEFAULT_CONFIG_PATH,
    DEFAULT_OUTPUT_PATH,
    DEFAULT_SAMPLE_PATH,
    PROJECT_ROOT,
    ReportRun,
    build_argument_parser,
    load_team_config,
    main,
    run_report,
)

__all__ = [
    "DEFAULT_CONFIG_PATH",
    "DEFAULT_OUTPUT_PATH",
    "DEFAULT_SAMPLE_PATH",
    "PROJECT_ROOT",
    "ReportRun",
    "build_argument_parser",
    "load_team_config",
    "main",
    "run_report",
]


if __name__ == "__main__":
    raise SystemExit(main())
