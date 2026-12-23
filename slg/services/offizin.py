"""Dublettenprüfung für Offizinen."""

# Griechische Großbuchstaben, die wie lateinische aussehen, und die beiden
# Epsilon-Zeichen gelten als gleich. Γ, Δ, Θ, ς und Ziffernfolgen (IV, IIII)
# bleiben eigenständige Lesungen.
_LOOKALIKES = str.maketrans('ΑΒΕΖΗΙΚΜΝΟΡΤΥΧ∈', 'ABEZHIKMNOPTYXϵ')


def offizin_key(name):
    return (name or '').strip().translate(_LOOKALIKES)


def find_duplicate_offizin(model, name, *, exclude_pk=None):
    """Vergleich in Python: Die MySQL-Kollation setzt verschiedene Zeichen gleich."""
    key = offizin_key(name)
    if not key:
        return None
    rows = model.objects.order_by('pk')
    if exclude_pk is not None:
        rows = rows.exclude(pk=exclude_pk)
    for pk, existing in rows.values_list('pk', 'name'):
        if offizin_key(existing) == key:
            return pk, existing
    return None
