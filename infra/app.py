"""CDK entry point. Packages the code with your config, then defines the stack."""
import json
import shutil
import subprocess
import sys
from pathlib import Path

import aws_cdk as cdk

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

import config  # noqa: E402
from stack import JobDigestStack  # noqa: E402



def _libraries() -> Path:
    """The Lambda's libraries, built for Linux and reused until the versions change."""
    wanted = ROOT / "requirements-lambda.txt"
    folder = ROOT / "build" / "libraries"
    stamp = folder.with_suffix(".txt")
    if not stamp.exists() or stamp.read_text() != wanted.read_text():
        shutil.rmtree(folder, ignore_errors=True)
        subprocess.run([sys.executable, "-m", "pip", "install", "--quiet", "-r", str(wanted),
                        "--target", str(folder), "--platform", "manylinux2014_x86_64",
                        "--python-version", "3.13", "--only-binary=:all:"],
                       check=True, stdout=sys.stderr)
        stamp.write_text(wanted.read_text())
    return folder


app = cdk.App()
override = app.node.try_get_context("config")  # e.g. -c config=config.example.yaml
path = ROOT / (override or "config.yaml")
if not path.exists():
    sys.exit("config.yaml is missing: copy config.example.yaml and edit it")
raw = config.read_raw(path)
cfg = config.parse(raw)
if not override and "example.com" in cfg.sender + cfg.recipient:
    sys.exit("set your real email addresses in config.yaml first")

package = ROOT / "build" / "lambda"
shutil.rmtree(package, ignore_errors=True)
shutil.copytree(_libraries(), package)
shutil.copytree(ROOT / "src", package, dirs_exist_ok=True,
                ignore=shutil.ignore_patterns("__pycache__"))
(package / "config.json").write_text(json.dumps(raw), encoding="utf-8")

JobDigestStack(app, "JobDigest", cfg=cfg, package=str(package),
               page_code=str(ROOT / "src" / "web"),
               env=cdk.Environment(region="us-west-2"))
app.synth()
