"""Run with:  pytest   (or the Testing panel in VS Code)"""
import hashlib
import hmac

from app.diff_utils import annotate_patch, commentable_lines
from app.main import verify_signature

PATCH = """@@ -10,4 +10,5 @@ def add(a, b):
 def add(a, b):
-    return a - b
+    # fixed the operator
+    return a + b

 def sub(a, b):
\\ No newline at end of file"""


def test_commentable_lines():
    # line 10 = context, 11-12 = added, 13-14 = context
    assert commentable_lines(PATCH) == {10, 11, 12, 13, 14}


def test_annotate_patch_numbers_new_lines():
    out = annotate_patch(PATCH)
    assert "   11 +    # fixed the operator" in out
    assert "   12 +    return a + b" in out
    assert "-    return a - b" in out


def test_verify_signature():
    body, secret = b'{"hello": "world"}', "s3cret"
    good = "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    assert verify_signature(body, good, secret)
    assert not verify_signature(body, "sha256=bad", secret)
    assert not verify_signature(body, None, secret)
