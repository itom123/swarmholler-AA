"""Build a literal, field-aware FTS5 query shared by the offline catalogs."""

import re


def match_expression(q, title, author):
    clauses = []
    prefix_budget = 4
    for prefix, text in [("", q), ("title:", title), ("author:", author)]:
        for token in re.findall(r"[^\W_]+\*?", text[:256])[:20]:
            stem = token.rstrip("*")
            wants_prefix = token.endswith("*")
            cjk = re.search(r"[\u3040-\u30ff\u3400-\u9fff]", stem)
            prefix_allowed = bool(cjk) or (wants_prefix and len(stem) >= 3)
            suffix = "*" if prefix_allowed and prefix_budget > 0 else ""
            if suffix:
                prefix_budget -= 1
            clauses.append(prefix + '"' + stem + '"' + suffix)
    return " AND ".join(clauses)
