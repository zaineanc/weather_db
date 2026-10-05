"""
main.py - Entry point: opens the pipeline control menu (see control/pipeline_control.py).

    venv\\Scripts\\python.exe main.py            menu
    venv\\Scripts\\python.exe main.py --status   (or --monthly, --manual, --stop, --schedule)

Every run and stop still asks you to confirm, and only one copy can be open
at a time - those safeguards live in control/pipeline_control.py.
"""

import sys

from control.pipeline_control import main

if __name__ == "__main__":
    sys.exit(main())
