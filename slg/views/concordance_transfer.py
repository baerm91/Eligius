"""Concordia: Objekte eines Zitats anzeigen und auf konkordante Münztypen übertragen.

GET  /api/konkordanz_uebertrag/                 Zitate mit Anzahl typisierter Objekte
GET  /api/konkordanz_uebertrag/?zitat=RIC%20II  Typen dieses Zitats mit Objekten und Konkordanzen
POST /api/konkordanz_uebertrag/zuweisen/        {"source_type", "target_type", "members": [{"id", "inv"}]}

Der Übertrag ändert nur Objekte, die noch dem Quelltyp zugewiesen sind und deren
Inventarnummer zur ID passt. Das Ziel muss eine Konkordanz des Quelltyps sein.
"""

import re

from django.db import transaction
from django.db.models import Count, Prefetch
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework.authentication import SessionAuthentication, TokenAuthentication
from rest_framework.decorators import api_view, authentication_classes, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from ..authentication import QueryParamTokenAuthentication
from ..models import Muenztyp, Obj
from ..permissions import staff_with_perms
from .utils import _request_object

MAX_MEMBERS = 5000
CONTROLLED = 3  # Workflow.reihenfolge für „kontrolliert“


def _natural(value):
    return [int(part) if part.isdigit() else part.casefold() for part in re.split(r'(\d+)', str(value or ''))]


def _workflow(row):
    return {'name': row.name, 'reihenfolge': row.reihenfolge} if row else None


def _side(legend, description, bildtyp):
    # Beschreibung steht als Freitext oder im Bildtyp; Concordia zeigt beides zum Vergleich der Typen.
    return {'legende': legend or '', 'beschreibung': description or '', 'bildtyp': bildtyp.name if bildtyp else ''}


def _type_summary(typ):
    return {
        'id': typ.pk,
        'titel': str(typ),
        'zitat': typ.Ref.abk if typ.Ref_id else '',
        'nummer': typ.nummer or '',
        'workflow': _workflow(typ.workflow),
        # Nominal und Münzstätte vergleicht Concordia zwischen Quell- und Zieltyp.
        'nominal': typ.Nominal.name if typ.Nominal_id else '',
        'muenzstaette': (typ.Mzstaette.name or '') if typ.Mzstaette_id else '',
        'av': _side(typ.avleg, typ.avbeschr, typ.av_bildtyp),
        'rv': _side(typ.rvleg, typ.rvbeschr, typ.rv_bildtyp),
    }


@api_view(['GET'])
@authentication_classes([QueryParamTokenAuthentication, SessionAuthentication, TokenAuthentication])
@permission_classes([IsAuthenticated])
def concordance_transfer_list(request):
    zitat = (request.query_params.get('zitat') or '').strip()
    if not zitat:
        rows = (Obj.objects.filter(Typ__Ref__isnull=False).values('Typ__Ref__abk')
                .annotate(objekte=Count('pk')).order_by('Typ__Ref__abk'))
        return Response({'ok': True, 'zitate': [
            {'zitat': row['Typ__Ref__abk'], 'objekte': row['objekte']} for row in rows if row['Typ__Ref__abk']]})

    objects = (Obj.objects.filter(Typ__Ref__abk=zitat)
               .select_related('Typ', 'workflow', 'Slg', 'SlgTeil').order_by('pk'))
    by_type = {}
    for obj in objects:
        by_type.setdefault(obj.Typ_id, []).append({
            'id': obj.pk,
            'inv': obj.invnr,
            'slg': obj.Slg.name if obj.Slg_id else '',
            'slgteil': obj.SlgTeil.name if obj.SlgTeil_id else '',
            'workflow': _workflow(obj.workflow),
            'controlled': bool(obj.workflow and obj.workflow.reihenfolge == CONTROLLED),
            'typ_unsicher': bool(obj.Typ_unsicher),
        })
    related = ('Ref', 'workflow', 'av_bildtyp', 'rv_bildtyp', 'Nominal', 'Mzstaette')
    types = (Muenztyp.objects.filter(pk__in=by_type).select_related(*related)
             .prefetch_related(Prefetch('Konkordanz', queryset=Muenztyp.objects.select_related(*related))))
    result = []
    for typ in types:
        item = _type_summary(typ)
        item['konkordanzen'] = sorted((_type_summary(k) for k in typ.Konkordanz.all()),
                                      key=lambda k: (k['zitat'] == zitat, _natural(k['titel'])))
        item['objekte'] = by_type[typ.pk]
        result.append(item)
    result.sort(key=lambda t: _natural(t['titel']))
    return Response({'ok': True, 'zitat': zitat, 'objekte': sum(len(v) for v in by_type.values()),
                     'typen': result})


@api_view(['POST'])
@authentication_classes([QueryParamTokenAuthentication, SessionAuthentication, TokenAuthentication])
@permission_classes([staff_with_perms('slg.change_obj')])
def concordance_transfer_assign(request):
    from django.contrib.admin.models import CHANGE, LogEntry
    from django.contrib.contenttypes.models import ContentType
    from ..mtoa_sync import sync_objs_to_mtoa

    data = _request_object(request)
    members = data.get('members')
    source_id, target_id = data.get('source_type'), data.get('target_type')
    if type(source_id) is not int or type(target_id) is not int or source_id == target_id:
        return Response({'error': 'Quell- und Zieltyp müssen verschiedene Typ-IDs sein.'}, status=400)
    if not isinstance(members, list) or not 0 < len(members) <= MAX_MEMBERS:
        return Response({'error': f'1 bis {MAX_MEMBERS} Objekte erwartet.'}, status=400)
    if any(not isinstance(m, dict) or type(m.get('id')) is not int
           or not isinstance(m.get('inv'), str) for m in members):
        return Response({'error': 'Objekt-ID und Inventarnummer werden benötigt.'}, status=400)
    expected = {m['id']: m['inv'] for m in members}
    with transaction.atomic():
        source = get_object_or_404(Muenztyp, pk=source_id)
        target = get_object_or_404(Muenztyp, pk=target_id)
        if not source.Konkordanz.filter(pk=target.pk).exists():
            return Response({'error': 'Der Zieltyp ist keine Konkordanz des Quelltyps.'}, status=400)
        rows = Obj.objects.select_for_update().filter(pk__in=expected).values_list('pk', 'invnr', 'Typ_id')
        ids = sorted(pk for pk, inv, typ in rows if expected[pk] == inv and typ == source.pk)
        if ids:
            Obj.objects.filter(pk__in=ids).update(Typ=target, modified_at=timezone.now())
            sync_objs_to_mtoa(ids)
            content_type = ContentType.objects.get_for_model(Obj)
            LogEntry.objects.bulk_create([
                LogEntry(user=request.user, content_type=content_type, object_id=str(pk),
                         object_repr=expected[pk][:200], action_flag=CHANGE,
                         change_message=f'Concordia Konkordanz-Übertrag: Münztyp {source.pk} → {target.pk}.')
                for pk in ids
            ])
    return Response({'assigned': len(ids), 'skipped': len(expected) - len(ids)})
