"""
Publiceert de huidige versie naar GitHub, zodat alle geïnstalleerde MuisRecorders zichzelf bijwerken.

Gebruik:  verhoog eerst VERSION in muisrecorder.py, dan:  python publiceer.py
Nodig: GitHub CLI (gh), ingelogd.
"""
import base64
import json
import os
import re
import subprocess
import sys

REPO = "wander22322/MuisRecorder"
HERE = os.path.dirname(os.path.abspath(__file__))
APP_FILES = ["muisrecorder.py", "Start MuisRecorder.bat"]          # deze worden bijgewerkt bij gebruikers
REPO_FILES = APP_FILES + ["version.json", "publiceer.py", "README.md"]


def gh(*args, data=None):
    r = subprocess.run(["gh", "api", *args] + (["--input", "-"] if data is not None else []),
                       input=json.dumps(data) if data is not None else None,
                       capture_output=True, text=True, encoding="utf-8")
    return r.returncode, r.stdout, r.stderr


def main():
    src = open(os.path.join(HERE, "muisrecorder.py"), encoding="utf-8").read()
    version = re.search(r'^VERSION = "([\d.]+)"', src, re.M).group(1)
    compile(src, "muisrecorder.py", "exec")
    with open(os.path.join(HERE, "version.json"), "w", encoding="utf-8") as fh:
        json.dump({"version": version, "files": APP_FILES}, fh, indent=2)

    # version.json als laatste, zodat gebruikers nooit een half-geüploade versie krijgen
    order = [f for f in REPO_FILES if f != "version.json"] + ["version.json"]
    for name in order:
        path = os.path.join(HERE, name)
        if not os.path.exists(path):
            continue
        content = base64.b64encode(open(path, "rb").read()).decode()
        code, out, _ = gh(f"repos/{REPO}/contents/{name}?ref=main")
        remote = json.loads(out) if code == 0 else {}
        sha = remote.get("sha")
        if sha and remote.get("content", "").replace("\n", "") == content:
            print(f"  = {name} (ongewijzigd)")
            continue
        body = {"message": f"MuisRecorder {version}: {name}", "content": content, "branch": "main"}
        if sha:
            body["sha"] = sha
        code, out, err = gh("-X", "PUT", f"repos/{REPO}/contents/{name}", data=body)
        if code != 0:
            sys.exit(f"Uploaden van {name} mislukt:\n{err}")
        print(f"  ↑ {name}")
    print(f"Versie {version} gepubliceerd.")


if __name__ == "__main__":
    main()
