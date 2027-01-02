"""Opening desktop apps from an allow-list."""

import os
import platform
import re
import shutil
import subprocess

from backend.tools.registry import Ask, Outcome, Prepared, Risk, Tool, register

# Shell metacharacters that could chain or redirect commands.
_UNSAFE_PATTERN = re.compile(r"[&|;<>`$(){}!\"\']")

# Apps open_app may launch when ALLOWED_APPS is not set.
DEFAULT_ALLOWED_APPS = {
    "Windows": {"notepad", "calc", "mspaint", "explorer"},
    "Darwin": {"calculator", "textedit", "safari"},
    "Linux": {"firefox", "gedit", "gnome-calculator"},
}


def allowed_apps() -> set[str]:
    """Lower-cased app names open_app may launch (ALLOWED_APPS, comma-separated)."""
    configured = {
        name.strip().lower()
        for name in (os.getenv("ALLOWED_APPS") or "").split(",")
        if name.strip()
    }
    return configured or DEFAULT_ALLOWED_APPS.get(platform.system(), set())


def check_app(app_name: str) -> str:
    """Return the cleaned app name, or raise if open_app would refuse it."""
    app_name = app_name.strip()
    if not app_name:
        raise ValueError("App name cannot be empty")

    if _UNSAFE_PATTERN.search(app_name):
        raise ValueError(f"App name contains unsafe characters: {app_name}")

    allowed = allowed_apps()
    if app_name.lower() not in allowed:
        raise PermissionError(
            f"app not allowed: {app_name}. Permitted: {', '.join(sorted(allowed))}. "
            "Set ALLOWED_APPS to change this."
        )
    return app_name


def open_app(app_name: str) -> dict[str, str]:
    """Launch an allowed app. Raises if it is refused, missing or fails to start."""
    app_name = check_app(app_name)
    system = platform.system()

    if system == "Windows":
        # Verify the app exists before launching via cmd.
        resolved = shutil.which(app_name)
        if resolved is None:
            raise FileNotFoundError(f"app not found: {app_name}")
        command = ["cmd", "/c", "start", "", resolved]

    elif system == "Darwin":
        command = ["open", "-a", app_name]

    elif system == "Linux":
        command = [app_name]

    else:
        raise OSError("Unsupported operating system")

    subprocess.Popen(
        command,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )
    return {"app": app_name, "status": "launch_requested"}


# --- tool definition ---

# Friendlier names for the chat window.
_DISPLAY_NAMES = {
    "calc": "Calculator", "mspaint": "Paint", "notepad": "Notepad", "explorer": "File Explorer",
}


def _display(app: str) -> str:
    return _DISPLAY_NAMES.get(app.lower(), app)


def _prepare(args: dict) -> Prepared:
    app = check_app(str(args.get("app_name", "")))
    return Prepared(args={"app_name": app}, argument=app)


register(Tool(
    name="open_app",
    description="Open a desktop application.",
    parameters=lambda: {
        "app_name": f"Executable name, one of: {', '.join(sorted(allowed_apps()))}",
    },
    main="app_name",
    risk=Risk.ASK,
    for_model=True,
    direct=True,
    run=lambda args: open_app(args["app_name"]),
    label=lambda app: f"Open {_display(app)}",
    cannot="open apps",
    ask=Ask(
        prepare=_prepare,
        once=True,
        question=lambda apps: f"Open {' and '.join(apps)}?",
        yes_label=lambda app: f"Yes, open {_display(app)}",
        waiting="The app is not open yet.",
        never_claim="an app was opened",
        done=lambda app, _result: Outcome(
            reply=f"Opening {app}.",
            display=f"Opening {_display(app)}.",
            for_model=f"{app} was opened.",
        ),
        refused=lambda app: Outcome(
            reply=f"OK, I won't open {app}.",
            display=f"OK, I won't open {_display(app)}.",
            for_model=f"{app} was not opened.",
        ),
    ),
))
