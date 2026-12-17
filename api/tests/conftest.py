import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
API = HERE.parent
TOOL = API.parent
# The handler imports the part 3 core (tool/src/awsr/core), as the deployed package does.
sys.path[:0] = [str(API), str(TOOL / "src")]

os.environ.setdefault("AWS_ACCESS_KEY_ID", "testing")
os.environ.setdefault("AWS_SECRET_ACCESS_KEY", "testing")
os.environ.setdefault("AWS_SESSION_TOKEN", "testing")
os.environ.setdefault("AWS_REGION", "eu-west-2")
os.environ["ACCOUNT_ID"] = "123456789012"  # moto's default account
