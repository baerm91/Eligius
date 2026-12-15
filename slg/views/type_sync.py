"""Versioned read model for Concordia. No hooks in editorial writes.

Compare projected data, including vocabulary and bulk edits, under a single
scanner lock. Only the last revision per ID is needed, even for old clients.
"""
import hashlib
import uuid
import json
import zlib
from collections import defaultdict
from datetime import timedelta

from django.db import transaction
from django.utils import timezone
from rest_framework.response import Response

from ..models import AvBildtyp_Schlagwort, ConcordiaTypeRevision as Revision, Muenztyp, Mztyp_Person
from .type_api import MuenztypFilterView

PAGE_SIZE = 500
# Same fields as MuenztypFilterSerializer plus the search-only fields.
FIELDS = {
    'id': 'pk', 'prefLabel': 'muenztyptitel', 'subject_base': 'link',
    'obv_legend': 'avleg', 'rev_legend': 'rvleg', 'desc_obv': 'avbeschr', 'desc_rev': 'rvbeschr',
    'hasStartDate': 'dat_von', 'hasEndDate': 'dat_bis', 'dat_verb': 'dat_verb',
    'hasDenomination': 'Nominal__name', 'hasMint': 'Mzstaette__name',
    'mintMark': 'rv_beizeichen__name', 'officinaMark': 'rv_offizin_symbol__name',
}
EXTRA = ('titel', 'nummer', 'Ref__abk', 'Ref__zitat', 'av_bildtyp_id', 'av_bildtyp__name',
         'av_bildtyp__abk', 'rv_bildtyp_id', 'rv_bildtyp__name')


def changes_since(previous):
    persons = defaultdict(list)
    for pk, name in Mztyp_Person.objects.order_by('pk').values_list('Mztyp_id', 'idfk_Person__name').iterator():
        persons[pk].append(name)
    tags = defaultdict(list)
    for av, pk, name in AvBildtyp_Schlagwort.objects.order_by('pk').values_list(
            'avbildtyp_id', 'schlagwort_id', 'schlagwort__name').iterator():
        tags[av].append(dict(id=pk, name=name, display_name=name))
    for row in Muenztyp.objects.order_by('pk').values_list(*FIELDS.values(), *EXTRA).iterator():
        pk = row[0]
        names = persons.get(pk, [])
        av, av_name, abk, rv, rv_name = row[-5:]
        keywords = tags.get(av, [])
        digest = hashlib.sha256(repr((row, names, keywords)).encode()).hexdigest()
        if previous.pop(pk, None) == digest:
            continue
        item = dict(zip(FIELDS, row))
        for key in ('hasDenomination', 'hasMint', 'mintMark', 'officinaMark'):
            item[key] = item[key] or ''
        item.update(
            _search=row[len(FIELDS):-5], _persons=names, dargestellt_av_eligius=', '.join(names),
            av_bildtyp=dict(id=av, name=av_name, display_name=av_name, abk=abk, schlagworte=keywords) if av else None,
            rv_bildtyp=dict(id=rv, name=rv_name, display_name=rv_name) if rv else None,
        )
        # Save exactly the snapshot that was hashed, even if an editor makes
        # another change before the client requests this page.
        yield pk, digest, zlib.compress(json.dumps(item, ensure_ascii=False).encode(), 1)
    for pk in previous:
        yield pk, '', None


@transaction.atomic
def refresh(force):
    meta, _ = Revision.objects.select_for_update().get_or_create(
        type_id=0, defaults={'digest': uuid.uuid4().hex})
    now = timezone.now()
    if meta.checked and now - meta.checked < timedelta(minutes=5) and not force:
        return meta
    previous = dict(Revision.objects.exclude(type_id=0).exclude(digest='').values_list('type_id', 'digest'))
    changes = [Revision(type_id=pk, digest=digest, revision=meta.revision + 1, payload=payload)
               for pk, digest, payload in changes_since(previous)]
    if changes:
        meta.revision += 1
        options = {}
        if transaction.get_connection().features.supports_update_conflicts_with_target:
            options['unique_fields'] = ['type_id']
        Revision.objects.bulk_create(changes, batch_size=500, update_conflicts=True,
                                     update_fields=['digest', 'revision', 'payload'], **options)
    meta.checked = now
    meta.save()
    return meta


class TypeSyncView(MuenztypFilterView):
    def get(self, request):
        params = request.query_params
        try:
            since, after, until = [int(params.get(key, 0)) for key in ('since', 'after', 'until')]
            if min(since, after, until) < 0 or max(since, after, until) >= 2**63:
                raise ValueError
        except ValueError:
            return Response({'error': 'Invalid cursor'}, status=400)
        meta = Revision.objects.filter(type_id=0).first() if after else None
        if meta is None:
            meta = refresh(params.get('force') == '1')
        if (params.get('epoch', meta.digest) != meta.digest or since > meta.revision
                or until > meta.revision or (after and not until)):
            return Response({'reset': True}, status=409)
        until = until or meta.revision
        # A concurrent scan may advance a row past this window. It will be
        # included on the next poll, which starts at "until".
        changes = Revision.objects.filter(type_id__gt=after, revision__gt=since, revision__lte=until)
        if not since:
            changes = changes.exclude(digest='')
        page = list(changes.order_by('type_id').values_list('type_id', 'payload')[:PAGE_SIZE + 1])
        items = [json.loads(zlib.decompress(payload)) for _, payload in page[:PAGE_SIZE] if payload]
        return Response(dict(version=1, epoch=meta.digest, until=until,
                             after=page[PAGE_SIZE-1][0] if len(page) > PAGE_SIZE else 0,
                             types=items, deleted=[pk for pk, payload in page[:PAGE_SIZE] if not payload]),
                        headers={'Cache-Control': 'private, no-store'})
