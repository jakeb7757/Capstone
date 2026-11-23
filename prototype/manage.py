"""Run GridForecast's Django management commands."""

import os
import sys


def default_settings_module(argv):
    for arg in argv[1:]:
        if arg == "--settings" or arg.startswith("--settings="):
            return "config.settings"
    for arg in argv[1:]:
        if not arg.startswith("-"):
            return "config.study_settings" if arg == "review_demo" else "config.settings"
    return "config.settings"


def main():
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", default_settings_module(sys.argv))
    from django.core.management import execute_from_command_line

    execute_from_command_line(sys.argv)


if __name__ == "__main__":
    main()
