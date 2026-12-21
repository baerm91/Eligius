"""Normalization, duplicate detection, backup, and cleanup for Beizeichen."""
from __future__ import annotations

import hashlib
import json
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

from django.conf import settings
from django.db import transaction
from django.db.models import Q

CANONICAL_DOT = '\u2022'  # • BULLET
DOT_VARIANTS = (
    '\u25cf',  # ● BLACK CIRCLE
    '\u2219',  # ∙ BULLET OPERATOR
    '\u00b7',  # · MIDDLE DOT
    '\u26ab',  # ⚫ MEDIUM BLACK CIRCLE
    '\u2981',  # ⦁ Z NOTATION SPOT
    '\u22c5',  # ⋅ DOT OPERATOR
    '\u30fb',  # ・ KATAKANA MIDDLE DOT
    '\u2027',  # ‧ HYPHENATION POINT
    '\u2024',  # ․ ONE DOT LEADER
)

_DOT_TRANS = str.maketrans({ch: CANONICAL_DOT for ch in DOT_VARIANTS})


def normalize_beizeichen_name(value):
    """Replace bullet/dot variants with U+2022 and trim outer whitespace.

    ASCII period '.' (U+002E), hollow circles, and letters are intentionally preserved.
    """
    if not isinstance(value, str):
        return value
    return value.translate(_DOT_TRANS).strip()


def has_dot_variant(value) -> bool:
    return bool(value and any(ch in value for ch in DOT_VARIANTS))


def _codepoints(value: str) -> list[str]:
    return [f'U+{ord(ch):04X}' for ch in value if ord(ch) > 127]


def _dot_variant_q(field_name: str) -> Q:
    condition = Q(pk__in=[])
    for variant in DOT_VARIANTS:
        condition |= Q(**{f'{field_name}__contains': variant})
    return condition


def find_duplicate_beizeichen(model, name, *, exclude_pk=None):
    """Find an existing Beizeichen matching ``name`` after normalization.

    Uses exact Python string comparison so case-insensitive MySQL collations
    (e.g. ``utf8mb3_general_ci`` on ``slg_rvbeizeichen.name``) never produce
    false-positive duplicate matches.
    """
    normalized = normalize_beizeichen_name(name)
    if not normalized:
        return None

    candidate_q = Q(name=normalized)
    if CANONICAL_DOT in normalized:
        candidate_q |= _dot_variant_q('name')

    qs = model.objects.filter(candidate_q)
    if exclude_pk is not None:
        qs = qs.exclude(pk=exclude_pk)

    for pk, existing_name in qs.order_by('pk').values_list('pk', 'name'):
        if normalize_beizeichen_name(existing_name) == normalized:
            return (pk, existing_name)
    return None


def get_beizeichen_specs():
    from slg.models import AvBeizeichen, RvBeizeichen

    return {
        'av': {
            'model': AvBeizeichen,
            'fk_field': 'av_beizeichen',
            'mtoa_field': 'av_beizeichen',
        },
        'rv': {
            'model': RvBeizeichen,
            'fk_field': 'rv_beizeichen',
            'mtoa_field': 'rv_beizeichen',
        },
    }


def _resolve_model_keys(models):
    specs = get_beizeichen_specs()
    keys = []
    for key in models:
        if key not in specs:
            raise ValueError(f'Unbekanntes Beizeichen-Modell: {key!r}')
        if key not in keys:
            keys.append(key)
    return keys, specs


def plan_beizeichen_cleanup(*, models=('av', 'rv'), include_exact_duplicates=True):
    """Build a deterministic, read-only cleanup plan for Beizeichen tables."""
    from slg.models import Muenztyp, MuenztypObjektAnzeige, Obj

    keys, specs = _resolve_model_keys(models)
    model_plans = {}
    all_affected_obj_ids = set()

    for key in keys:
        spec = specs[key]
        model = spec['model']
        fk_field = spec['fk_field']
        mtoa_field = spec['mtoa_field']
        fk_id_field = f'{fk_field}_id'

        rows = list(model.objects.order_by('id').values('id', 'name'))
        grouped = defaultdict(list)
        for row in rows:
            grouped[normalize_beizeichen_name(row['name'])].append(row)

        candidate_groups = []
        action_ids = []
        skipped_empty = []
        for normalized, group_rows in sorted(grouped.items(), key=lambda item: (item[0], item[1][0]['id'])):
            if normalized == '' and any(r['name'] != '' for r in group_rows):
                skipped_empty.extend(group_rows)
                continue
            needs_rename = any(r['name'] != normalized for r in group_rows)
            needs_merge = include_exact_duplicates and len(group_rows) > 1
            # Even with include_exact_duplicates=False, dot/whitespace normalization
            # that collides onto an existing canonical row must merge.
            if not needs_rename and not needs_merge:
                continue
            candidate_groups.append((normalized, group_rows))
            action_ids.extend(r['id'] for r in group_rows)

        typ_ids_by_bz = defaultdict(list)
        obj_ids_by_bz = defaultdict(list)
        if action_ids:
            for typ_id, bz_id in Muenztyp.objects.filter(
                **{f'{fk_id_field}__in': action_ids}
            ).order_by('id').values_list('id', fk_id_field):
                typ_ids_by_bz[bz_id].append(typ_id)

            for obj_id, bz_id in Obj.objects.filter(
                **{f'{fk_id_field}__in': action_ids}
            ).order_by('id').values_list('id', fk_id_field):
                obj_ids_by_bz[bz_id].append(obj_id)

        groups = []
        model_affected_obj_ids = set()
        if action_ids:
            model_affected_obj_ids.update(
                Obj.objects.filter(
                    Q(**{f'{fk_id_field}__in': action_ids})
                    | Q(**{f'Typ__{fk_id_field}__in': action_ids})
                ).values_list('id', flat=True)
            )

        stale_mtoa_obj_ids = list(
            MuenztypObjektAnzeige.objects.filter(_dot_variant_q(mtoa_field))
            .order_by('obj_id')
            .values_list('obj_id', flat=True)
        )
        model_affected_obj_ids.update(stale_mtoa_obj_ids)
        all_affected_obj_ids.update(model_affected_obj_ids)

        for normalized, group_rows in candidate_groups:
            def _sort_key(row):
                bz_id = row['id']
                total_links = len(typ_ids_by_bz[bz_id]) + len(obj_ids_by_bz[bz_id])
                return (row['name'] != normalized, -total_links, bz_id)

            ordered = sorted(group_rows, key=_sort_key)
            keep_row = ordered[0]
            source_rows = ordered[1:]

            def _serialize_row(row):
                bz_id = row['id']
                return {
                    'id': bz_id,
                    'name': row['name'],
                    'codepoints': _codepoints(row['name']),
                    'typ_ids': list(typ_ids_by_bz[bz_id]),
                    'obj_ids': list(obj_ids_by_bz[bz_id]),
                }

            keep_entry = _serialize_row(keep_row)
            source_entries = [_serialize_row(row) for row in source_rows]
            groups.append({
                'normalized': normalized,
                'normalized_codepoints': _codepoints(normalized),
                'rename_keep': keep_row['name'] != normalized,
                'keep': keep_entry,
                'sources': source_entries,
            })

        model_plans[key] = {
            'model': model._meta.label,
            'fk_field': fk_field,
            'mtoa_field': mtoa_field,
            'total_rows': len(rows),
            'groups': groups,
            'skipped_empty': [
                {'id': r['id'], 'name': r['name'], 'codepoints': _codepoints(r['name'])}
                for r in skipped_empty
            ],
            'stale_mtoa_obj_ids': stale_mtoa_obj_ids,
            'affected_obj_ids': sorted(model_affected_obj_ids),
            'summary': {
                'groups': len(groups),
                'renames': sum(1 for g in groups if g['rename_keep']),
                'merge_groups': sum(1 for g in groups if g['sources']),
                'deleted_duplicates': sum(len(g['sources']) for g in groups),
                'moved_typ_count': sum(len(s['typ_ids']) for g in groups for s in g['sources']),
                'moved_obj_count': sum(len(s['obj_ids']) for g in groups for s in g['sources']),
                'affected_typ_count': sum(
                    len(g['keep']['typ_ids']) + sum(len(s['typ_ids']) for s in g['sources'])
                    for g in groups
                ),
                'affected_obj_count': len(model_affected_obj_ids),
            },
        }

    plan_payload = {
        'options': {
            'models': keys,
            'include_exact_duplicates': bool(include_exact_duplicates),
        },
        'models': model_plans,
        'all_affected_obj_ids': sorted(all_affected_obj_ids),
    }
    revision = hashlib.sha256(
        json.dumps(plan_payload, ensure_ascii=False, sort_keys=True).encode('utf-8')
    ).hexdigest()
    plan_payload['revision'] = revision
    return plan_payload


def write_backup_snapshot(plan, backup_path):
    """Write a complete JSON backup snapshot of affected rows and links."""
    target = Path(backup_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    db_cfg = settings.DATABASES.get('default', {})
    payload = {
        'created_at': datetime.now(timezone.utc).isoformat(),
        'database': {
            'engine': db_cfg.get('ENGINE'),
            'name': str(db_cfg.get('NAME') or ''),
        },
        'revision': plan['revision'],
        'options': plan['options'],
        'plan': plan['models'],
        'all_affected_obj_ids': plan['all_affected_obj_ids'],
    }
    with target.open('x', encoding='utf-8') as stream:
        json.dump(payload, stream, ensure_ascii=False, indent=2)
    return str(target)


@transaction.atomic
def apply_beizeichen_cleanup(*, models=('av', 'rv'), include_exact_duplicates=True, backup_path=None,
                             expected_revision=None):
    """Safely normalize and deduplicate Beizeichen with backup and integrity checks."""
    from slg.models import Muenztyp, MuenztypObjektAnzeige, Obj
    from slg.mtoa_sync import sync_objs_to_mtoa
    from slg.signals import mtoa_sync_paused

    keys, specs = _resolve_model_keys(models)
    plan = plan_beizeichen_cleanup(
        models=keys,
        include_exact_duplicates=include_exact_duplicates,
    )

    if expected_revision and expected_revision != plan['revision']:
        raise RuntimeError('Bestand seit der Vorschau geändert. Erneut prüfen.')
    written_backup = None
    if backup_path is not None:
        written_backup = write_backup_snapshot(plan, backup_path)

    results = {}
    with transaction.atomic():
        with mtoa_sync_paused():
            for key in keys:
                spec = specs[key]
                model = spec['model']
                fk_id_field = f"{spec['fk_field']}_id"
                model_plan = plan['models'][key]
                groups = model_plan['groups']

                all_ids = [
                    row['id']
                    for g in groups
                    for row in (g['keep'], *g['sources'])
                ]
                expected_names = {
                    row['id']: row['name']
                    for g in groups
                    for row in (g['keep'], *g['sources'])
                }
                keep_ids = [g['keep']['id'] for g in groups]

                if all_ids:
                    locked = list(
                        model.objects.select_for_update()
                        .filter(pk__in=all_ids)
                        .order_by('pk')
                    )
                    if len(locked) != len(all_ids):
                        raise RuntimeError(
                            f'{model._meta.label}: Bestand wurde während der Ausführung geändert '
                            f'(erwartet {len(all_ids)}, gefunden {len(locked)}).'
                        )
                    for instance in locked:
                        if instance.name != expected_names[instance.pk]:
                            raise RuntimeError(
                                f'{model._meta.label} #{instance.pk}: Name wurde geändert '
                                f'({expected_names[instance.pk]!r} -> {instance.name!r}).'
                            )

                    for linked_model, key_name in ((Muenztyp, 'typ_ids'), (Obj, 'obj_ids')):
                        expected = {(pk, r['id']) for g in groups for r in (g['keep'], *g['sources'])
                                    for pk in r[key_name]}
                        current = set(linked_model.objects.select_for_update()
                                      .filter(**{f'{fk_id_field}__in': all_ids})
                                      .values_list('pk', fk_id_field))
                        if current != expected:
                            raise RuntimeError('Verknüpfungen seit der Vorschau geändert. Erneut prüfen.')
                    pre_typ_count = Muenztyp.objects.filter(**{f'{fk_id_field}__in': all_ids}).count()
                    pre_obj_count = Obj.objects.filter(**{f'{fk_id_field}__in': all_ids}).count()

                    moved_typ_total = 0
                    moved_obj_total = 0
                    deleted_total = 0
                    renamed_total = 0

                    for group in groups:
                        keep_id = group['keep']['id']
                        source_ids = [s['id'] for s in group['sources']]
                        if source_ids:
                            moved_typ_total += Muenztyp.objects.filter(
                                **{f'{fk_id_field}__in': source_ids}
                            ).update(**{fk_id_field: keep_id})
                            moved_obj_total += Obj.objects.filter(
                                **{f'{fk_id_field}__in': source_ids}
                            ).update(**{fk_id_field: keep_id})

                            remaining_typ = Muenztyp.objects.filter(
                                **{f'{fk_id_field}__in': source_ids}
                            ).count()
                            remaining_obj = Obj.objects.filter(
                                **{f'{fk_id_field}__in': source_ids}
                            ).count()
                            if remaining_typ or remaining_obj:
                                raise RuntimeError(
                                    f'{model._meta.label}: Es bestehen noch Verknüpfungen auf '
                                    f'Quell-IDs {source_ids} (Typen: {remaining_typ}, Objekte: {remaining_obj}).'
                                )

                            model.objects.filter(pk__in=source_ids).delete()
                            deleted_total += len(source_ids)

                        if group['rename_keep']:
                            model.objects.filter(pk=keep_id).update(name=group['normalized'])
                            renamed_total += 1

                    post_typ_count = Muenztyp.objects.filter(**{f'{fk_id_field}__in': keep_ids}).count()
                    post_obj_count = Obj.objects.filter(**{f'{fk_id_field}__in': keep_ids}).count()
                    if post_typ_count != pre_typ_count:
                        raise RuntimeError(
                            f'{model._meta.label}: Anzahl der Münztyp-Verknüpfungen stimmt nicht '
                            f'(vorher {pre_typ_count}, nachher {post_typ_count}).'
                        )
                    if post_obj_count != pre_obj_count:
                        raise RuntimeError(
                            f'{model._meta.label}: Anzahl der Objekt-Verknüpfungen stimmt nicht '
                            f'(vorher {pre_obj_count}, nachher {post_obj_count}).'
                        )
                else:
                    moved_typ_total = 0
                    moved_obj_total = 0
                    deleted_total = 0
                    renamed_total = 0

                remaining_variants = model.objects.filter(_dot_variant_q('name')).count()
                if remaining_variants:
                    raise RuntimeError(
                        f'{model._meta.label}: {remaining_variants} Einträge enthalten noch Punkt-Varianten.'
                    )

                results[key] = {
                    'renames': renamed_total,
                    'merge_groups': sum(1 for g in groups if g['sources']),
                    'deleted_duplicates': deleted_total,
                    'moved_typ_count': moved_typ_total,
                    'moved_obj_count': moved_obj_total,
                    'remaining_dot_variants': remaining_variants,
                }

    affected_obj_ids = plan['all_affected_obj_ids']
    mtoa_created = 0
    mtoa_updated = 0
    for i in range(0, len(affected_obj_ids), 500):
        created, updated = sync_objs_to_mtoa(affected_obj_ids[i:i + 500])
        mtoa_created += created
        mtoa_updated += updated

    remaining_mtoa = {}
    for key in keys:
        mtoa_field = specs[key]['mtoa_field']
        count = MuenztypObjektAnzeige.objects.filter(_dot_variant_q(mtoa_field)).count()
        remaining_mtoa[key] = count
        if count:
            raise RuntimeError(
                f'MuenztypObjektAnzeige.{mtoa_field}: {count} Zeilen enthalten noch Punkt-Varianten.'
            )

    return {
        'revision': plan['revision'],
        'backup_path': written_backup,
        'models': results,
        'resynced_obj_count': len(affected_obj_ids),
        'mtoa_created': mtoa_created,
        'mtoa_updated': mtoa_updated,
        'remaining_mtoa_dot_variants': remaining_mtoa,
    }
