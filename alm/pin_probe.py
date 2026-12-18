"""Probe whether Meta's Graph API lets a Page pin its own comment (read-only on failure)."""
import json

from . import meta_graph

COMMENT = "122097466359590631_2262611427665704"   # our affiliate comment on the first post
POST = "1548319211688701_122097466359590631"

attempts = [
    ("comment is_pinned", COMMENT, {"is_pinned": "true"}),
    ("comment pinned", COMMENT, {"pinned": "true"}),
    ("post pinned_comment", POST, {"pinned_comment": COMMENT}),
    ("post pinned_comment_id", POST, {"pinned_comment_id": COMMENT}),
]
out = {}
for name, oid, data in attempts:
    try:
        out[name] = {"ok": True, "resp": meta_graph._post(oid, data)}
    except Exception as exc:  # noqa: BLE001
        out[name] = {"ok": False, "err": str(exc)[:250]}
try:
    out["comment fields"] = meta_graph._get(COMMENT, {"fields": "id,is_hidden,can_hide,can_remove,can_like,can_comment,message"})
except Exception as exc:  # noqa: BLE001
    out["comment fields"] = str(exc)[:250]
try:
    meta = meta_graph._get(COMMENT, {"metadata": "1"})
    out["comment metadata fields"] = [f["name"] for f in meta.get("metadata", {}).get("fields", [])]
except Exception as exc:  # noqa: BLE001
    out["comment metadata fields"] = str(exc)[:250]
print(json.dumps(out, indent=2))
