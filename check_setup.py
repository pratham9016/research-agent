"""Stage 0 check for the research-agent project.
Run:  python check_setup.py            (uses llama3.1:8b)
      python check_setup.py qwen2.5:7b (check a different model)
Prints PASS / WARN / FAIL for each item, with a fix for anything that is not PASS."""
import importlib.util
import json
import os
import shutil
import sys
import urllib.error
import urllib.request

MODEL = sys.argv[1] if len(sys.argv) > 1 else "llama3.1:8b"
OLLAMA = "http://localhost:11434"
counts = {"PASS": 0, "WARN": 0, "FAIL": 0}


def report(status, name, fix=""):
    counts[status] += 1
    print(f"[{status}] {name}")
    if fix and status != "PASS":
        print(f"        fix: {fix}")


def call(path, payload=None, timeout=10):
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(OLLAMA + path, data=data, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode())


# 1. Python version
v = sys.version_info
if (v.major, v.minor) >= (3, 11):
    report("PASS", f"Python {v.major}.{v.minor}.{v.micro}")
elif (v.major, v.minor) >= (3, 10):
    report("WARN", f"Python {v.major}.{v.minor} works, but 3.11 is recommended",
           "conda create -n agent python=3.11 -y")
else:
    report("FAIL", f"Python {v.major}.{v.minor} is too old", "conda create -n agent python=3.11 -y")

# 2. Virtual environment
env = os.environ.get("CONDA_DEFAULT_ENV") or ("venv" if sys.prefix != sys.base_prefix else "")
if env and env != "base":
    report("PASS", f"Using environment '{env}'")
else:
    report("WARN", "Not in a project environment (using base or the system Python)",
           "conda create -n agent python=3.11 -y && conda activate agent")

# 3. Packages
for pkg, pip_name in [("requests", "requests"), ("pytest", "pytest"), ("streamlit", "streamlit")]:
    if importlib.util.find_spec(pkg):
        report("PASS", f"Package {pkg} is installed")
    else:
        report("WARN", f"Package {pkg} is missing", f"pip install {pip_name}")

# 4. Ollama installed
if shutil.which("ollama"):
    report("PASS", "Ollama is installed")
else:
    report("FAIL", "Ollama is not installed", "Download it from https://ollama.com/download and open the app once")

# 5. Ollama running
models = None
try:
    models = [m["name"] for m in call("/api/tags").get("models", [])]
    report("PASS", "Ollama is running")
except (urllib.error.URLError, OSError, ValueError):
    report("FAIL", "Ollama is not running (nothing answered on localhost:11434)",
           "Open the Ollama app, or run 'ollama serve' in another terminal tab")

# 6. Model downloaded
if models is not None:
    have = any(m == MODEL or m == MODEL + ":latest" or m.startswith(MODEL + ":") for m in models)
    if have:
        report("PASS", f"Model {MODEL} is downloaded")
    else:
        shown = ", ".join(models) if models else "none"
        report("FAIL", f"Model {MODEL} is not downloaded (you have: {shown})", f"ollama pull {MODEL}")

    # 7. Can the model call a tool?
    if have:
        print("        (testing tool calling, this can take a minute the first time...)")
        payload = {
            "model": MODEL,
            "stream": False,
            "messages": [{"role": "user", "content": "What is 17 plus 25? Use the add tool."}],
            "tools": [{
                "type": "function",
                "function": {
                    "name": "add",
                    "description": "Add two numbers",
                    "parameters": {
                        "type": "object",
                        "properties": {"a": {"type": "number"}, "b": {"type": "number"}},
                        "required": ["a", "b"],
                    },
                },
            }],
            "options": {"temperature": 0},
        }
        try:
            msg = call("/api/chat", payload, timeout=300).get("message", {})
            calls = msg.get("tool_calls") or []
            if calls and calls[0]["function"]["name"] == "add":
                report("PASS", f"{MODEL} can call a tool ({calls[0]['function']['arguments']})")
            else:
                report("WARN", f"{MODEL} answered in plain text instead of calling the tool",
                       "Try a different model: ollama pull qwen2.5:7b, then python check_setup.py qwen2.5:7b")
        except Exception as e:  # noqa: BLE001
            report("FAIL", f"Tool-calling test failed: {e}", "Make sure Ollama is running, then run this again")

print()
print(f"{counts['PASS']} passed, {counts['WARN']} warnings, {counts['FAIL']} failed")
if counts["FAIL"]:
    print("Fix the FAIL items first, then run this script again.")
sys.exit(1 if counts["FAIL"] else 0)
