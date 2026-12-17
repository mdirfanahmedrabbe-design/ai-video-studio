"""100+ built-in professional skills (gzip+base64 chunks, decompressed at import)."""
import gzip, base64
from . import (
    skills_builtin_b64_0, skills_builtin_b64_1, skills_builtin_b64_2,
    skills_builtin_b64_3, skills_builtin_b64_4, skills_builtin_b64_5,
)

_SRC_B64 = (
    skills_builtin_b64_0._B64_0
    + skills_builtin_b64_1._B64_1
    + skills_builtin_b64_2._B64_2
    + skills_builtin_b64_3._B64_3
    + skills_builtin_b64_4._B64_4
    + skills_builtin_b64_5._B64_5
)
_g = globals()
_g.setdefault("__package__", "backend.app")
_g.setdefault("__name__", "backend.app.skills_builtin")
exec(compile(gzip.decompress(base64.b64decode(_SRC_B64)).decode("utf-8"), "skills_builtin.py", "exec"), _g)
