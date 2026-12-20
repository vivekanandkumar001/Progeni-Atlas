"""Connectivity audit helper: boot the app and dump the route map.

Run from backend/ with the venv python. Uses a throwaway local Mongo URI so
the check never touches the real Atlas cluster.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

os.environ.setdefault("MONGO_URI", "mongodb://127.0.0.1:27017/progeni_connectivity_check")
os.environ["MONGODB_URI"] = os.environ["MONGO_URI"]
os.environ.setdefault("MONGODB_DB_NAME", "progeni_connectivity_check")

from dotenv import load_dotenv  # noqa: E402

load_dotenv(".env")  # does not override the vars set above

from app import get_app  # noqa: E402

app = get_app()
rules = sorted(
    (str(rule), ",".join(sorted(rule.methods - {"HEAD", "OPTIONS"})))
    for rule in app.url_map.iter_rules()
)
out_path = os.path.join(os.environ.get("TEMP", "."), "progeni_routes.txt")
with open(out_path, "w", encoding="utf-8") as fh:
    for rule, methods in rules:
        fh.write(f"{methods}\t{rule}\n")

print(f"BOOT OK - blueprints registered, {len(rules)} routes")
print(f"route dump -> {out_path}")
