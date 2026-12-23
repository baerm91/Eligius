"""REST endpoints for coin types, concordances and duplication."""

import re

from django.db import IntegrityError, transaction
from django.db.models import Count, Max, Min, Q
from django.http import JsonResponse
from rest_framework import generics
from rest_framework.authentication import SessionAuthentication, TokenAuthentication
from rest_framework.decorators import (
    api_view,
    authentication_classes,
    permission_classes,
)
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from ..authentication import QueryParamTokenAuthentication
from ..models import (
    AvBeizeichen,
    AvBildtyp,
    Metall,
    Muenzstand,
    Muenztyp,
    Mzstaette,
    Mztyp_Person,
    Mztyp_Schlagwort,
    Nominal,
    OffizinSymbol,
    Person,
    PersonFunktion,
    Ref,
    RvBeizeichen,
    RvBildtyp,
    Typ_Ref,
    Workflow,
)
from ..permissions import AuthenticatedReadStaffModelWrite, staff_with_perms
from ..serializers import MuenztypFilterSerializer, MuenztypSerializer
from ..services.beizeichen import normalize_beizeichen_name
from ..services.type_metadata import process_download_infos
from .utils import _request_object


@api_view(['GET'])
@authentication_classes([QueryParamTokenAuthentication, SessionAuthentication, TokenAuthentication])
@permission_classes([IsAuthenticated])
def get_konkordanzen(request):
    typ_id = request.GET.get('typ', None)
    konkordanzen = []

    if not typ_id:
        return JsonResponse({"konkordanzen": konkordanzen})

    try:
        typ_id = int(typ_id)
    except (TypeError, ValueError):
        return JsonResponse({"error": "Parameter 'typ' muss eine Zahl sein.", "konkordanzen": []}, status=400)

    typ = Muenztyp.objects.filter(id=typ_id).first()
    if not typ:
        return JsonResponse({"error": "Muenztyp nicht gefunden.", "konkordanzen": []}, status=404)

    for konkordanz in typ.Konkordanz.all():
        konkordanzen.append({"id": konkordanz.id, "titel": str(konkordanz)})

    return JsonResponse({"konkordanzen": konkordanzen})

@api_view(['POST'])
@authentication_classes([QueryParamTokenAuthentication, SessionAuthentication, TokenAuthentication])
@permission_classes([IsAuthenticated])
def konkordanzen_bulk(request):
    data = _request_object(request)
    raw_type_ids = data.get('type_ids') or data.get('ids') or []
    if not isinstance(raw_type_ids, list):
        return Response({'ok': False, 'error': 'type_ids must be a list'}, status=400)

    type_ids = []
    seen = set()
    for raw in raw_type_ids:
        try:
            type_id = int(raw)
        except (TypeError, ValueError):
            continue
        if type_id <= 0 or type_id in seen:
            continue
        seen.add(type_id)
        type_ids.append(type_id)

    if not type_ids:
        return Response({'ok': True, 'konkordanzen_by_type': {}, 'errors': {}})

    konkordanzen_by_type = {str(type_id): [] for type_id in type_ids}
    qs = Muenztyp.objects.filter(id__in=type_ids).prefetch_related('Konkordanz')
    for typ in qs:
        konkordanzen_by_type[str(typ.id)] = [
            {'id': konkordanz.id, 'titel': str(konkordanz)}
            for konkordanz in typ.Konkordanz.all()
        ]

    return Response({'ok': True, 'konkordanzen_by_type': konkordanzen_by_type, 'errors': {}})


@api_view(['POST'])
@authentication_classes([QueryParamTokenAuthentication, SessionAuthentication, TokenAuthentication])
@permission_classes([staff_with_perms('slg.change_muenztyp')])
def muenztyp_konkordanz_create(request, type_id=None):
    data = _request_object(request)
    source_type_id = type_id or data.get('source_type_id') or data.get('typ')
    target_type_id = data.get('target_type_id') or data.get('konkordanz') or data.get('Konkordanz')

    try:
        source_type_id = int(source_type_id)
        target_type_id = int(target_type_id)
    except (TypeError, ValueError):
        return Response({'ok': False, 'error': 'source_type_id and target_type_id must be numeric'}, status=400)

    if source_type_id <= 0 or target_type_id <= 0:
        return Response({'ok': False, 'error': 'source_type_id and target_type_id must be positive'}, status=400)
    if source_type_id == target_type_id:
        return Response({'ok': False, 'error': 'Ein Münztyp kann nicht mit sich selbst konkordiert werden'}, status=400)

    source = Muenztyp.objects.filter(pk=source_type_id).first()
    target = Muenztyp.objects.filter(pk=target_type_id).first()
    if not source:
        return Response({'ok': False, 'error': 'Quell-Münztyp nicht gefunden'}, status=404)
    if not target:
        return Response({'ok': False, 'error': 'Ziel-Münztyp nicht gefunden'}, status=404)

    already_linked = source.Konkordanz.filter(pk=target.pk).exists()
    with transaction.atomic():
        source.Konkordanz.add(target)

    konkordanzen = [
        {'id': konkordanz.id, 'titel': str(konkordanz)}
        for konkordanz in source.Konkordanz.all()
    ]
    return Response({
        'ok': True,
        'source_type_id': source.pk,
        'target_type_id': target.pk,
        'created': not already_linked,
        'konkordanzen': konkordanzen,
    }, status=200)


class MuenztypListCreate(generics.ListCreateAPIView):
    serializer_class = MuenztypSerializer
    authentication_classes = [
        QueryParamTokenAuthentication,
        SessionAuthentication,
        TokenAuthentication,
    ]
    permission_classes = [AuthenticatedReadStaffModelWrite]

    def get_queryset(self):
        queryset = Muenztyp.objects.all()
        muenztyptitel = self.request.query_params.get('muenztyptitel', None)
        if muenztyptitel is not None:
            queryset = queryset.filter(muenztyptitel=muenztyptitel)
        link = self.request.query_params.get('link', None)
        if link is not None:
            link_clean = link.strip()
            links = [link_clean]
            if link_clean.startswith('http://'):
                links.append('https://' + link_clean[7:])
            elif link_clean.startswith('https://'):
                links.append('http://' + link_clean[8:])

            slash_variants = []
            for l in links:
                slash_variants.append(l.rstrip('/'))
                slash_variants.append(l.rstrip('/') + '/')
            queryset = queryset.filter(link__in=list(dict.fromkeys(slash_variants)))
        return queryset

    def perform_create(self, serializer):
        instance = serializer.save()  # Speichert das Objekt
        process_download_infos(instance)      # Führt Ihre benutzerdefinierte Funktion aus

def _clean_concordia_value(value):
    value = "" if value is None else str(value).strip()
    return value or None

def _nomisma_candidates(value):
    clean = _clean_concordia_value(value)
    if not clean:
        return []
    values = [clean]
    if not clean.startswith("http://") and not clean.startswith("https://"):
        values.append(f"http://nomisma.org/id/{clean}")
        values.append(f"https://nomisma.org/id/{clean}")
    return values

def _lookup_by_name_or_nomisma(model, value, *, strict=False):
    clean = _clean_concordia_value(value)
    if not clean:
        return None
    if model in (AvBeizeichen, RvBeizeichen):
        clean = normalize_beizeichen_name(clean)
    candidates = _nomisma_candidates(clean)
    if strict:
        if model is Mzstaette:
            # A confirmed mint name or full URI identifies the catalogue entry,
            # even if another entry carries the same Nomisma suffix.
            field = "name_nom_id" if clean.startswith(("http://", "https://")) else "name__iexact"
            exact = list(model.objects.filter(**{field: clean})[:2])
            if exact:
                return exact[0] if len(exact) == 1 else None
        match = Q(name__iexact=clean)
        if hasattr(model, "name_nom_id"):
            suffix = clean.rstrip("/").split("/")[-1]
            match |= Q(name_nom_id__in=candidates) | Q(name_nom_id__iendswith=f"/{suffix}")
        hits = list(model.objects.filter(match)[:2])
        return hits[0] if len(hits) == 1 else None
    if hasattr(model, "name_nom_id"):
        obj = model.objects.filter(name_nom_id__in=candidates).first()
        if obj:
            return obj
    obj = model.objects.filter(name__iexact=clean).first()
    if obj:
        return obj
    if hasattr(model, "name_nom_id"):
        suffix = clean.rstrip("/").split("/")[-1]
        obj = model.objects.filter(name_nom_id__iendswith=f"/{suffix}").first()
        if obj:
            return obj
    return model.objects.filter(name__icontains=clean).first()

def _lookup_by_id_or_name(model, value, label=None):
    raw_id = None
    raw_label = label
    if isinstance(value, dict):
        raw_id = value.get("id") or value.get("target_id") or value.get("pk")
        raw_label = raw_label or value.get("name") or value.get("label") or value.get("target_label")
    else:
        raw_id = value

    try:
        if raw_id not in (None, ""):
            obj = model.objects.filter(pk=int(raw_id)).first()
            if obj:
                return obj
    except (TypeError, ValueError):
        pass

    return _lookup_by_name_or_nomisma(model, raw_label if raw_label not in (None, "") else value)

def _lookup_ref(value, ref_id=None):
    clean_id = _clean_concordia_value(ref_id)
    if clean_id:
        try:
            obj = Ref.objects.filter(pk=int(clean_id)).first()
            if obj:
                return obj
        except (TypeError, ValueError):
            pass
    clean = _clean_concordia_value(value)
    if not clean:
        return None
    obj = Ref.objects.filter(abk__iexact=clean).first()
    if obj:
        return obj
    return Ref.objects.filter(abk__icontains=clean).first()


def _unique_muenztyp_title(base_title):
    base = _clean_concordia_value(base_title) or "Kopie"
    candidate = base
    suffix = 2
    while Muenztyp.objects.filter(muenztyptitel=candidate).exists():
        candidate = f"{base} ({suffix})"
        suffix += 1
    return candidate


def _payload_clean_value(payload, *keys, allow_blank=False):
    for key in keys:
        if key in payload:
            value = "" if payload.get(key) is None else str(payload.get(key)).strip()
            if value or allow_blank:
                return value
    return None


def _copy_muenztyp_clone_relations(source, target):
    for relation in Mztyp_Person.objects.filter(Mztyp=source):
        Mztyp_Person.objects.get_or_create(
            Mztyp=target,
            idfk_Person=relation.idfk_Person,
            idfk_PersonFunktion=relation.idfk_PersonFunktion,
            appears_on_rev=relation.appears_on_rev,
        )
    for relation in Mztyp_Schlagwort.objects.filter(mztyp=source):
        Mztyp_Schlagwort.objects.get_or_create(
            mztyp=target,
            schlagwort=relation.schlagwort,
        )
    for relation in Typ_Ref.objects.filter(Typ=source):
        Typ_Ref.objects.get_or_create(
            Typ=target,
            Ref=relation.Ref,
            nummer=relation.nummer,
        )


def _payload_flag(payload, key):
    """Ja/Nein-Schalter aus JSON oder Formular: true, 1, "true", "ja" usw."""
    value = payload.get(key)
    if isinstance(value, bool):
        return value
    return str(value or "").strip().lower() in ("1", "true", "ja", "yes", "on")


def _duplicate_konkordanz_targets(payload, default_type_id, include_source=True):
    """Konkordanz-Ziele der Kopie. include_source=False: Ausgangstyp nicht automatisch (vgl.-Typen)."""
    raw_value = (
        payload.get("Konkordanz")
        or payload.get("konkordanz")
        or payload.get("konkordanz_id")
        or (default_type_id if include_source else None)
    )
    raw_values = raw_value if isinstance(raw_value, list) else [raw_value]
    target_ids = []
    seen_ids = set()

    for raw in raw_values:
        parts = [part.strip() for part in str(raw or "").replace(";", ",").split(",")]
        for part in parts:
            if not part:
                continue
            target = None
            try:
                target = Muenztyp.objects.filter(pk=int(part)).only("id").first()
            except (TypeError, ValueError):
                target = None
            if target is None:
                target = Muenztyp.objects.filter(
                    Q(muenztyptitel__iexact=part) | Q(titel__iexact=part)
                ).only("id").first()
            target_id = getattr(target, "pk", None)
            if target_id and target_id != default_type_id and target_id not in seen_ids:
                seen_ids.add(target_id)
                target_ids.append(target_id)

    if include_source and default_type_id not in seen_ids:
        target_ids.insert(0, default_type_id)
    return target_ids


# Felder, die beim Duplizieren überschrieben werden können. Concordia fragt sie per GET ab, bevor es
# Konkordanztypen anlegt, damit ein älterer Server nie still die Datierung des Ausgangstyps kopiert.
# „Nominal“, „Metall“, „workflow“ (ID oder genauer Name) und „quelltitel“ (23.12.2026): dieselbe Katalognummer in einem
# anderen Nominal. „quelltitel“ = {"erwartet": bisheriger, "neu": neuer Titel} benennt den Ausgangstyp in derselben
# Transaktion um, damit sich beide Typen durch die Nominalangabe unterscheiden.
# „ohne_konkordanz“: Kopie wird nicht automatisch mit dem Ausgangstyp konkordiert (vgl.-Typen, 15.12.2026).
DUPLICATE_OVERRIDES = ("muenztyptitel", "Ref", "RefId", "nummer", "link", "dat_von", "dat_bis", "dat_verb", "ohne_konkordanz",
                       "Nominal", "Metall", "workflow", "quelltitel")


def _duplicate_relations(payload):
    """Optionale Zuordnungen für die Kopie: (Felder, Fehlertext). Nur eindeutige Treffer, nie der erstbeste."""
    values = {}
    for key, model in (("Nominal", Nominal), ("Metall", Metall), ("workflow", Workflow)):
        if key not in payload:
            continue
        raw = "" if payload[key] is None else str(payload[key]).strip()
        if not raw and key == "Metall":
            values["Metall_id"] = None
            continue
        hits = list(model.objects.filter(pk=int(raw))) if raw.isdecimal() else list(model.objects.filter(name__iexact=raw)[:2])
        if len(hits) != 1:
            return {}, f"{key} „{raw}“ fehlt in Eligius oder ist mehrdeutig"
        values[key + "_id"] = hits[0].pk
    return values, None


def _rename_source(user, source, wanted):
    """Ausgangstyp umbenennen (Editor-Logik: Protokoll und MTOA-Abgleich). ValueError bei Konflikt."""
    from ..services import editor_api

    new = str(wanted.get("neu") or "").strip()
    if not new or wanted.get("erwartet") != source.muenztyptitel:
        raise ValueError("Der Titel des Ausgangstyps wurde inzwischen geändert. Bitte neu laden.")
    if Muenztyp.objects.filter(muenztyptitel__iexact=new).exclude(pk=source.pk).exists():
        raise ValueError(f"„{new}“ gibt es in Eligius schon.")
    preview = editor_api.preview(user.pk, "rename_coin_type", [source.pk], {"muenztyptitel": new})
    editor_api.apply(user.pk, "rename_coin_type", preview["preview_token"], confirmed=True, source="concordia_nominal")


def _duplicate_dating(payload, source):
    """Optionale Datierung für die Kopie: (Felder, Fehlertext)."""
    values = {}
    for key, label in (("dat_von", "Datierung von"), ("dat_bis", "Datierung bis")):
        if key not in payload:
            continue
        raw = payload.get(key)
        if raw is None or str(raw).strip() == "":
            values[key] = None
            continue
        try:
            number = int(str(raw).strip())
        except (TypeError, ValueError):
            return {}, f"{label} muss eine ganze Zahl sein"
        if abs(number) > 3000:
            return {}, f"{label} liegt außerhalb des gültigen Bereichs"
        values[key] = number
    if "dat_verb" in payload:
        verbal = "" if payload.get("dat_verb") is None else str(payload.get("dat_verb")).strip()
        if len(verbal) > Muenztyp._meta.get_field("dat_verb").max_length:
            return {}, "Datierung verbal ist zu lang"
        values["dat_verb"] = verbal or None
    start = values.get("dat_von", source.dat_von)
    end = values.get("dat_bis", source.dat_bis)
    if start is not None and end is not None and start > end:
        return {}, "Datierung von liegt nach Datierung bis"
    return values, None


class MuenztypDuplicateView(APIView):
    required_write_permissions = ['slg.add_muenztyp']
    authentication_classes = [
        QueryParamTokenAuthentication,
        SessionAuthentication,
        TokenAuthentication,
    ]
    permission_classes = [AuthenticatedReadStaffModelWrite]

    def get(self, request, type_id):
        return Response({"ok": True, "overrides": list(DUPLICATE_OVERRIDES)})

    def post(self, request, type_id):
        source = Muenztyp.objects.filter(pk=type_id).first()
        if not source:
            return Response({"ok": False, "error": "Muenztyp nicht gefunden"}, status=404)

        payload = _request_object(request)
        dating, dating_error = _duplicate_dating(payload, source)
        if dating_error:
            return Response({"ok": False, "error": dating_error}, status=400)
        relations, relation_error = _duplicate_relations(payload)
        if relation_error:
            return Response({"ok": False, "error": relation_error}, status=400)
        rename = payload.get("quelltitel")
        if rename is not None and not isinstance(rename, dict):
            return Response({"ok": False, "error": "quelltitel braucht „erwartet“ und „neu“"}, status=400)
        if rename and not request.user.has_perm("slg.change_muenztyp"):
            return Response({"ok": False, "error": "Keine Berechtigung, den Ausgangstyp umzubenennen"}, status=403)
        ref_requested = any(key in payload for key in ("Ref", "RefId"))
        ref_obj = _lookup_ref(payload.get("Ref"), payload.get("RefId")) if ref_requested else source.Ref
        if ref_requested and not ref_obj:
            return Response({"ok": False, "error": "Referenz konnte nicht gefunden werden"}, status=400)

        title = _payload_clean_value(payload, "muenztyptitel", "prefLabel", "title")
        nummer = _payload_clean_value(payload, "nummer")
        link = _payload_clean_value(payload, "link", "subject_base", allow_blank=True)

        data = {}
        for field in Muenztyp._meta.concrete_fields:
            if field.primary_key or getattr(field, "auto_now", False) or getattr(field, "auto_now_add", False):
                continue
            data[field.attname] = getattr(source, field.attname)

        data["muenztyptitel"] = _unique_muenztyp_title(title or f"{source.muenztyptitel} Kopie")
        data["Ref_id"] = ref_obj.pk if ref_obj else None
        if nummer is not None:
            data["nummer"] = nummer
        if link is not None:
            data["link"] = link
        data.update(dating)
        data.update(relations)

        try:
            with transaction.atomic():
                if rename:
                    if Muenztyp.objects.filter(muenztyptitel__iexact=title or "").exists():
                        raise ValueError(f"„{title}“ gibt es in Eligius schon.")
                    _rename_source(request.user, source, rename)
                duplicate = Muenztyp.objects.create(**data)
                _copy_muenztyp_clone_relations(source, duplicate)
                target_ids = _duplicate_konkordanz_targets(
                    payload, source.pk, include_source=not _payload_flag(payload, "ohne_konkordanz"),
                )
                konkordanzen = Muenztyp.objects.filter(pk__in=target_ids).exclude(pk=duplicate.pk)
                duplicate.Konkordanz.add(*konkordanzen)
        except ValueError as exc:
            return Response({"ok": False, "error": str(exc)}, status=409)
        except IntegrityError:
            return Response({"ok": False, "error": "Münztyp mit diesem Titel existiert bereits"}, status=409)

        return Response({
            "ok": True,
            "source_type_id": source.pk,
            "created_type_id": duplicate.pk,
            "type": MuenztypFilterSerializer([duplicate], many=True).data[0],
            "dating": {"dat_von": duplicate.dat_von, "dat_bis": duplicate.dat_bis, "dat_verb": duplicate.dat_verb},
        }, status=201)


DATING_FIELDS = ("dat_von", "dat_bis", "dat_verb")


def _dating_of(typ):
    return {"dat_von": typ.dat_von, "dat_bis": typ.dat_bis, "dat_verb": typ.dat_verb}


def _same_verbal(left, right):
    return (left or "").strip() == (right or "").strip()


class MuenztypDatingView(APIView):
    """Datierung (von, bis, verbal) eines bestehenden Münztyps setzen, z. B. aus der MIR-Datierungskontrolle.

    GET: aktuelle Datierung und die unterstützten Felder (Fähigkeitsprüfung für Concordia).
    POST: {"dat_von", "dat_bis", "dat_verb", "erwartet": {…}} – alle drei Felder sind nötig. „erwartet“ ist die
    Datierung, die der Aufrufer gesehen hat; weicht Eligius inzwischen ab, wird nichts geändert (409).
    Geschrieben wird über die Editor-Logik (Konfliktprüfung, Admin-Protokoll, MTOA-Abgleich)."""
    required_write_permissions = ['slg.change_muenztyp']
    authentication_classes = [
        QueryParamTokenAuthentication,
        SessionAuthentication,
        TokenAuthentication,
    ]
    permission_classes = [AuthenticatedReadStaffModelWrite]

    def get(self, request, type_id):
        typ = Muenztyp.objects.filter(pk=type_id).first()
        if not typ:
            return Response({"ok": False, "error": "Muenztyp nicht gefunden"}, status=404)
        return Response({"ok": True, "fields": list(DATING_FIELDS), "dating": _dating_of(typ)})

    def post(self, request, type_id):
        from ..services import editor_api

        payload = _request_object(request)
        if any(key not in payload for key in DATING_FIELDS):
            return Response({"ok": False, "error": "dat_von, dat_bis und dat_verb werden benötigt"}, status=400)
        try:
            # Sperre: zwischen Vergleich mit „erwartet“ und Schreiben darf niemand dazwischen ändern.
            with transaction.atomic():
                typ = Muenztyp.objects.select_for_update().filter(pk=type_id).first()
                if not typ:
                    return Response({"ok": False, "error": "Muenztyp nicht gefunden"}, status=404)
                dating, dating_error = _duplicate_dating(payload, typ)
                if dating_error:
                    return Response({"ok": False, "error": dating_error}, status=400)
                current = _dating_of(typ)
                expected = payload.get("erwartet")
                if isinstance(expected, dict):
                    seen, seen_error = _duplicate_dating({key: expected.get(key) for key in DATING_FIELDS}, typ)
                    if seen_error or seen["dat_von"] != current["dat_von"] or seen["dat_bis"] != current["dat_bis"] \
                            or not _same_verbal(seen["dat_verb"], current["dat_verb"]):
                        return Response({"ok": False, "error": "Die Datierung wurde in Eligius inzwischen geändert",
                                         "dating": current}, status=409)
                changes = {key: value for key, value in dating.items() if value != current[key]}
                if not changes:
                    return Response({"ok": True, "changed": [], "dating": current})
                preview = editor_api.preview(request.user.pk, 'update_coin_type', [typ.pk], changes)
                editor_api.apply(request.user.pk, 'update_coin_type', preview['preview_token'], confirmed=True,
                                 source='concordia_mir_datierung')
        except ValueError as exc:
            status = 409 if str(exc).startswith("Konflikt") else 400
            return Response({"ok": False, "error": str(exc)}, status=status)
        typ.refresh_from_db()
        return Response({"ok": True, "changed": sorted(changes), "dating": _dating_of(typ),
                         "object_count": (preview.get("impact") or {}).get("object_count")})


def _safe_int(value):
    clean = _clean_concordia_value(value)
    if clean is None:
        return None
    try:
        return int(clean)
    except (TypeError, ValueError):
        return None

def _add_concordia_person(muenztyp, raw_value, funktion_id, appears_on_rev, unresolved, *, strict=False):
    clean = _clean_concordia_value(raw_value)
    if not clean:
        return
    values = [part.strip() for part in re.split(r"[,;]", clean) if part.strip()]
    for value in values:
        person = _lookup_by_name_or_nomisma(Person, value, strict=strict)
        if not person:
            unresolved.append({"field": "person", "value": value})
            continue
        funktion = PersonFunktion.objects.filter(pk=funktion_id).first()
        if not funktion:
            unresolved.append({"field": "person_function", "value": funktion_id})
            continue
        Mztyp_Person.objects.get_or_create(
            Mztyp=muenztyp,
            idfk_Person=person,
            idfk_PersonFunktion=funktion,
            appears_on_rev=appears_on_rev,
        )

class ConcordiaMuenztypCreateView(APIView):
    required_write_permissions = ['slg.add_muenztyp']
    authentication_classes = [
        QueryParamTokenAuthentication,
        SessionAuthentication,
        TokenAuthentication,
    ]
    permission_classes = [AuthenticatedReadStaffModelWrite]

    def post(self, request, series=False):
        payload = _request_object(request)
        unresolved = []
        muenztyptitel = _clean_concordia_value(payload.get("muenztyptitel") or payload.get("prefLabel"))
        if not muenztyptitel:
            return Response({"ok": False, "error": "muenztyptitel or prefLabel is required"}, status=400)

        strict = series
        if strict and Muenztyp.objects.filter(muenztyptitel__iexact=muenztyptitel).exists():
            return Response({"error": "Typ bereits vorhanden. Bestand aktualisieren."}, status=409)
        with transaction.atomic():
            obj = Muenztyp(
                muenztyptitel=muenztyptitel,
                titel=_clean_concordia_value(payload.get("titel") or payload.get("generated_title")),
                link=_clean_concordia_value(payload.get("link") or payload.get("subject_base")),
                dat_von=_safe_int(payload.get("dat_von") or payload.get("hasStartDate")),
                dat_bis=_safe_int(payload.get("dat_bis") or payload.get("hasEndDate")),
                avleg=_clean_concordia_value(payload.get("avleg") or payload.get("legend_obv")),
                rvleg=_clean_concordia_value(payload.get("rvleg") or payload.get("legend_rev")),
                avbeschr=_clean_concordia_value(payload.get("avbeschr") or payload.get("desc_obv")),
                rvbeschr=_clean_concordia_value(payload.get("rvbeschr") or payload.get("desc_rev")),
                nummer=_clean_concordia_value(payload.get("nummer")),
            )

            obj.Nominal = _lookup_by_name_or_nomisma(Nominal, payload.get("Nominal") or payload.get("hasDenomination"), strict=strict)
            obj.Mzstaette = _lookup_by_name_or_nomisma(Mzstaette, payload.get("Mzstaette") or payload.get("hasMint"), strict=strict)
            obj.Muenzstand = _lookup_by_name_or_nomisma(Muenzstand, payload.get("Muenzstand") or payload.get("hasMuenzstand") or "Antike Herrscherprägung", strict=strict)
            obj.Ref = _lookup_ref(payload.get("Ref"), payload.get("RefId"))
            obj.av_bildtyp = _lookup_by_id_or_name(AvBildtyp, payload.get("av_bildtyp"), payload.get("av_bildtyp_label"))
            obj.rv_bildtyp = _lookup_by_id_or_name(RvBildtyp, payload.get("rv_bildtyp"), payload.get("rv_bildtyp_label"))
            if strict and payload.get("av_beizeichen"):
                obj.av_beizeichen = _lookup_by_name_or_nomisma(AvBeizeichen, payload["av_beizeichen"], strict=True)
                if not obj.av_beizeichen:
                    return Response({"error": "Aversbeizeichen fehlt oder ist mehrdeutig."}, status=409)
            obj.rv_beizeichen = _lookup_by_name_or_nomisma(RvBeizeichen, payload.get("rv_beizeichen") or payload.get("rv_beizeichen_suggestion") or payload.get("mintMark"), strict=strict)
            if "OffizinSymbol" in globals():
                obj.rv_offizin_symbol = _lookup_by_name_or_nomisma(OffizinSymbol, payload.get("rv_offizin_symbol") or payload.get("rv_offizin_symbol_suggestion") or payload.get("officinaMark"), strict=strict)

            if strict:
                if not obj.Ref or obj.Ref.abk.casefold() != str(payload.get("Ref")).casefold():
                    return Response({"error": "Referenz und Zitat-ID stimmen nicht überein."}, status=409)
                for side in ("av_bildtyp", "rv_bildtyp"):
                    resolved = getattr(obj, side)
                    label = payload.get(side + "_label")
                    if not resolved or str(resolved.pk) != str(payload.get(side)) or (label and label != resolved.name):
                        return Response({"error": f"Bildtyp geändert: {side}. Bitte neu auswählen."}, status=409)

            for field_name, raw_value, resolved in [
                ("hasDenomination", payload.get("hasDenomination"), obj.Nominal),
                ("hasMint", payload.get("hasMint"), obj.Mzstaette),
                ("hasMuenzstand", payload.get("hasMuenzstand"), obj.Muenzstand),
                ("Ref", payload.get("Ref"), obj.Ref),
                ("av_bildtyp", payload.get("av_bildtyp") or payload.get("av_bildtyp_label") or payload.get("desc_obv"), obj.av_bildtyp),
                ("rv_bildtyp", payload.get("rv_bildtyp") or payload.get("rv_bildtyp_label") or payload.get("desc_rev"), obj.rv_bildtyp),
                ("rv_beizeichen", payload.get("rv_beizeichen") or payload.get("rv_beizeichen_suggestion") or payload.get("mintMark"), obj.rv_beizeichen),
                ("rv_offizin_symbol", payload.get("rv_offizin_symbol") or payload.get("rv_offizin_symbol_suggestion") or payload.get("officinaMark"), getattr(obj, "rv_offizin_symbol", None)),
            ]:
                if _clean_concordia_value(raw_value) and not resolved:
                    unresolved.append({"field": field_name, "value": raw_value})

            try:
                obj.save()
            except IntegrityError:
                return Response({"ok": False, "error": "Münztyp mit diesem Titel existiert bereits"}, status=409)
            _add_concordia_person(obj, payload.get("hasAuthority"), 1, False, unresolved, strict=strict)
            _add_concordia_person(obj, payload.get("hasIssuer"), 1, False, unresolved, strict=strict)
            _add_concordia_person(obj, payload.get("dargestellt_av_eligius") or payload.get("dargestellt_av"), 2, False, unresolved, strict=strict)
            _add_concordia_person(obj, payload.get("dargestellt_rv"), 2, True, unresolved, strict=strict)
            if strict and unresolved:
                transaction.set_rollback(True)
                fields = ", ".join(str(entry["field"]) for entry in unresolved)
                return Response({"error": "Nicht aufgelöst: " + fields, "unresolved": unresolved}, status=409)

        return Response({
            "ok": True,
            "created_type_id": obj.id,
            "type": MuenztypFilterSerializer([obj], many=True).data[0],
            "unresolved": unresolved,
        }, status=201)

def _review_detail(typ, lock=False):
    from ..services import editor_api

    relations = Mztyp_Person.objects.filter(Mztyp=typ).order_by('pk')
    if lock:
        relations = relations.select_for_update()
    people = list(relations.values_list('idfk_PersonFunktion_id', 'appears_on_rev',
                                        'idfk_Person_id', 'idfk_Person__name', 'idfk_Person__name_nom_id'))
    # Same role IDs as Muenztyp.save and Obj's obverse/reverse person properties.
    def names(role, reverse=None):
        return ', '.join(dict.fromkeys(name for fn, rev, _, name, _ in people
                                      if fn == role and (reverse is None or rev == reverse)))

    detail = dict(MuenztypFilterSerializer(typ).data)
    detail['rulers'] = [{'id': pk, 'nomisma': (uri or '').rstrip('/').split('/')[-1], 'reverse': rev}
                        for fn, rev, pk, _, uri in people if fn == 1]
    detail.update(titel=typ.titel, muenzherr=names(1), dargestellt_av_eligius=names(2, False),
                  dargestellt_rv_eligius=names(2, True), workflow=typ.workflow.name if typ.workflow_id else None)
    detail['review_version'] = editor_api.digest([editor_api.row_state(typ), people, detail])
    return detail


@api_view(['POST'])
@authentication_classes([QueryParamTokenAuthentication, SessionAuthentication, TokenAuthentication])
@permission_classes([staff_with_perms('slg.change_muenztyp')])
def apply_review_description(request, type_id):
    """Fill an empty side or link its existing verbatim description to a matching image type."""
    from ..services import editor_api

    data = _request_object(request)
    side, text, pk = data.get('side'), data.get('description'), data.get('bildtyp_id')
    if (side not in ('av', 'rv') or not isinstance(text, str) or not text.strip()
            or len(text) > 2000 or not data.get('review_version')
            or (pk is not None and (type(pk) is not int or not 0 < pk < 2**63))):
        return Response({'error': 'Seite, Beschreibung und Prüfstand erforderlich.'}, status=400)
    model = AvBildtyp if side == 'av' else RvBildtyp
    picture, description = side + '_bildtyp', side + 'beschr'
    try:
        with transaction.atomic():
            typ = Muenztyp.objects.select_for_update().filter(pk=type_id).first()
            if not typ:
                return Response({'error': 'Münztyp nicht gefunden.'}, status=404)
            current = _review_detail(typ, lock=True)
            existing = (getattr(typ, description) or '').strip()
            if ((current['workflow'] or '').casefold() == 'kontrolliert'
                    or current['review_version'] != data['review_version']
                    or getattr(typ, picture + '_id')
                    or (existing and (pk is None or existing != text.strip()))):
                raise ValueError('Münztyp geändert oder Seite bereits beschrieben. Bitte neu laden.')
            if pk is not None:
                item = model.objects.select_for_update().filter(pk=pk).first()
                if not item or item.name.strip() != text.strip():
                    raise ValueError('Bildtyp und Bezeichnung stimmen nicht mehr überein.')
                changes = {picture: pk}
            else:
                changes = {description: text.strip()}
            plan = editor_api.preview(request.user.pk, 'update_coin_type', [typ.pk], changes)
            editor_api.apply(request.user.pk, 'update_coin_type', plan['preview_token'],
                             confirmed=True, source='concordia_typenkontrolle')
            typ.refresh_from_db()
            detail = _review_detail(typ)
    except ValueError as exc:
        return Response({'error': str(exc)}, status=409)
    return Response({'ok': True, 'id': type_id, 'type': detail})


@api_view(['POST'])
@authentication_classes([QueryParamTokenAuthentication, SessionAuthentication, TokenAuthentication])
@permission_classes([staff_with_perms('slg.change_muenztyp')])
def apply_review_title(request, type_id):
    from ..services import editor_api, editor_persons

    data = _request_object(request)
    key, title = data.get('ruler_key'), data.get('titel')
    if (not isinstance(key, str) or not re.fullmatch(r'[a-z0-9_-]{1,100}', key)
            or not isinstance(title, str) or not title.strip() or len(title) > 200
            or not data.get('review_version')):
        return Response({'error': 'Titel, Nomisma-ID und Prüfstand erforderlich.'}, status=400)
    source = 'concordia_typenkontrolle'
    try:
        with transaction.atomic():
            typ = Muenztyp.objects.select_for_update().filter(pk=type_id).first()
            if not typ:
                return Response({'error': 'Münztyp nicht gefunden.'}, status=404)
            current = _review_detail(typ, lock=True)
            if ((current['workflow'] or '').casefold() == 'kontrolliert'
                    or current['review_version'] != data['review_version']):
                raise ValueError('Münztyp inzwischen geändert. Bitte neu laden und prüfen.')
            rulers = current['rulers']
            if len(rulers) > 1:
                raise ValueError('Mehrere Münzherrenzuordnungen. Bitte direkt in Eligius prüfen.')
            ids = _nomisma_candidates(key)
            matches = list(Person.objects.select_for_update().filter(
                name_nom_id__in=ids + [value + '/' for value in ids])[:2])
            if len(matches) != 1:
                raise ValueError('Nomisma-ID des Münzherrn fehlt in Eligius oder ist mehrdeutig.')
            person = matches[0]
            if title != person.name and not (title.startswith(person.name + ' für ')
                                             and title[len(person.name + ' für '):].strip()):
                raise ValueError('Vorschlag und Münzherr in Eligius stimmen nicht überein.')
            if not rulers or rulers[0]['id'] != person.pk:
                side = 'rv' if rulers and rulers[0]['reverse'] else 'av'
                plan = editor_persons.preview_coin_type_ruler(
                    request.user.pk, [typ.pk], person.pk, side, 'replace' if rulers else 'add')
                editor_persons.assign_coin_type_ruler(request.user.pk, plan['preview_token'],
                                                      confirmed=True, source=source)
            if typ.titel != title:
                plan = editor_api.preview(request.user.pk, 'update_coin_type', [typ.pk], {'titel': title})
                editor_api.apply(request.user.pk, 'update_coin_type', plan['preview_token'],
                                 confirmed=True, source=source)
            typ.refresh_from_db()
            detail = _review_detail(typ)
            if detail['titel'] != title or [r['id'] for r in detail['rulers']] != [person.pk]:
                raise ValueError('Titel und Münzherr konnten nicht gemeinsam gespeichert werden.')
    except ValueError as exc:
        return Response({'error': str(exc)}, status=409)
    return Response({'ok': True, 'id': type_id, 'type': detail})


@api_view(['POST'])
@authentication_classes([QueryParamTokenAuthentication, SessionAuthentication, TokenAuthentication])
@permission_classes([staff_with_perms('slg.change_muenztyp')])
def mark_type_reviewed(request, type_id):
    from ..services import editor_api

    version = _request_object(request).get('review_version')
    if not version:
        return Response({'error': 'Prüfstand fehlt.'}, status=400)
    try:
        with transaction.atomic():
            typ = Muenztyp.objects.select_for_update().filter(pk=type_id).first()
            if not typ:
                return Response({'error': 'Münztyp nicht gefunden.'}, status=404)
            targets = list(Workflow.objects.filter(name__iexact='kontrolliert')[:2])
            if len(targets) != 1:
                return Response({'error': 'Workflow „kontrolliert“ fehlt oder ist mehrdeutig.'}, status=409)
            if typ.workflow_id == targets[0].pk or version != _review_detail(typ, lock=True)['review_version']:
                return Response({'error': 'Münztyp inzwischen geändert. Bitte neu laden und prüfen.'}, status=409)
            action = 'set_coin_type_workflow_status'
            preview = editor_api.preview(request.user.pk, action, [typ.pk], {'workflow': targets[0].pk})
            editor_api.apply(request.user.pk, action, preview['preview_token'], confirmed=True,
                             source='concordia_typenkontrolle')
    except ValueError as exc:
        return Response({'error': str(exc)}, status=409)
    return Response({'ok': True, 'id': type_id, 'workflow': targets[0].name})


@api_view(['POST'])
@authentication_classes([QueryParamTokenAuthentication, SessionAuthentication, TokenAuthentication])
@permission_classes([staff_with_perms('slg.change_muenztyp')])
def reopen_type(request, type_id):
    """Set a coin type back to "in Bearbeitung". Objects keep their own workflow."""
    from ..services import editor_api

    try:
        with transaction.atomic():
            typ = Muenztyp.objects.select_for_update().filter(pk=type_id).first()
            if not typ:
                return Response({'error': 'Münztyp nicht gefunden.'}, status=404)
            targets = list(Workflow.objects.filter(name__iexact='in Bearbeitung')[:2])
            if len(targets) != 1:
                return Response({'error': 'Workflow „in Bearbeitung“ fehlt oder ist mehrdeutig.'}, status=409)
            if typ.workflow_id == targets[0].pk:
                return Response({'error': 'Der Münztyp steht schon auf „in Bearbeitung“. Bitte neu laden.'}, status=409)
            action = 'set_coin_type_workflow_status'
            preview = editor_api.preview(request.user.pk, action, [typ.pk], {'workflow': targets[0].pk})
            editor_api.apply(request.user.pk, action, preview['preview_token'], confirmed=True,
                             source='concordia_typenkontrolle')
    except ValueError as exc:
        return Response({'error': str(exc)}, status=409)
    return Response({'ok': True, 'id': type_id, 'workflow': targets[0].name})


class MuenztypFilterView(APIView):
    """Return Muenztypen in Concordia type_filter format with rich filtering."""
    authentication_classes = [
        QueryParamTokenAuthentication,
        SessionAuthentication,
        TokenAuthentication,
    ]
    permission_classes = [AuthenticatedReadStaffModelWrite]
    MAX_LIMIT = 5000

    def get(self, request):
        qs = Muenztyp.objects.select_related(
            'Nominal', 'Mzstaette', 'av_bildtyp', 'rv_bildtyp', 'Ref',
            'rv_beizeichen', 'rv_offizin_symbol',
        )

        review = request.query_params.get('review')
        if review:
            qs = qs.exclude(workflow__name__iexact='kontrolliert')
            if review == 'index':
                # All titles, including types without objects or workflow. No detail limit.
                # Direct type assignments only. A shared type still has one review row.
                rows = list(qs.order_by('pk').values('id', 'muenztyptitel', 'titel', 'workflow__name').annotate(
                    object_count=Count('objekte'),
                    noe_object_count=Count('objekte', filter=Q(objekte__Slg__name='Landessammlungen Niederösterreich')),
                ))
                for row in rows:
                    row['landessammlungen_noe'] = row['noe_object_count'] > 0
                return Response({'review': review, 'types': rows})
            if not re.fullmatch(r'[1-9][0-9]{0,17}', review):
                return Response({'error': 'Invalid review ID'}, status=400)
            typ = qs.select_related('workflow').filter(pk=int(review)).first()
            return Response({'review': review, 'types': [_review_detail(typ)] if typ else []})

        # --- text search across title, citation and represented person ---
        q = (request.query_params.get('q') or '').strip()
        if q:
            for word in q.split():
                word = word.strip()
                if word:
                    qs = qs.filter(
                        Q(muenztyptitel__icontains=word)
                        | Q(titel__icontains=word)
                        | Q(Ref__abk__icontains=word)
                        | Q(Ref__zitat__icontains=word)
                        | Q(nummer__icontains=word)
                        | Q(mztyp_person__idfk_Person__name__icontains=word)
                    ).distinct()

        # --- legend filters ---
        for param, field in [('legend_obv', 'avleg'), ('legend_rev', 'rvleg')]:
            raw = (request.query_params.get(param) or '').strip()
            if raw:
                for term in [t.strip() for t in raw.split(',') if t.strip()]:
                    pattern = self._wildcard_to_lookup(term)
                    qs = qs.filter(**{f'{field}__{pattern[0]}': pattern[1]})

        # --- description filters ---
        for param, field in [('desc_obv', 'avbeschr'), ('desc_rev', 'rvbeschr')]:
            raw = (request.query_params.get(param) or '').strip()
            if raw:
                for term in [t.strip() for t in raw.split(',') if t.strip()]:
                    qs = qs.filter(**{f'{field}__icontains': term})

        # --- dargestellt_search (person name via Mztyp_Person) ---
        dargestellt_search = (request.query_params.get('dargestellt_search') or '').strip()
        if dargestellt_search:
            qs = qs.filter(
                mztyp_person__idfk_Person__name__icontains=dargestellt_search,
            ).distinct()

        # --- denomination (Nominal.name) ---
        denominations = request.query_params.getlist('denomination')
        denominations = [d.strip() for d in denominations if d.strip()]
        if denominations:
            qs = qs.filter(Nominal__name__in=denominations)

        # --- mintMark (rv_beizeichen.name; der Serializer liefert rv_*) ---
        mint_marks = request.query_params.getlist('mintMark')
        mint_marks = [normalize_beizeichen_name(m) for m in mint_marks if m.strip()]
        if mint_marks:
            qs = qs.filter(rv_beizeichen__name__in=mint_marks)

        # --- mintMark_search (text search) ---
        mintmark_search = normalize_beizeichen_name((request.query_params.get('mintMark_search') or '').strip())
        if mintmark_search:
            qs = qs.filter(rv_beizeichen__name__iregex=self._wildcard_mintmark_regex(mintmark_search))

        # --- officinaMark (rv_offizin_symbol.name) ---
        officina_marks = request.query_params.getlist('officinaMark')
        officina_marks = [o.strip() for o in officina_marks if o.strip()]
        if officina_marks:
            qs = qs.filter(rv_offizin_symbol__name__in=officina_marks)

        # --- dargestellt pills (exact person name) ---
        dargestellt_values = request.query_params.getlist('dargestellt')
        dargestellt_values = [d.strip() for d in dargestellt_values if d.strip()]
        if dargestellt_values:
            qs = qs.filter(
                mztyp_person__idfk_Person__name__in=dargestellt_values,
            ).distinct()

        # --- description delta filters ---
        for param, field in [('obv_desc_delta', 'avbeschr'), ('rev_desc_delta', 'rvbeschr')]:
            for delta in request.query_params.getlist(param):
                delta = (delta or '').strip().lower()
                if len(delta) < 2:
                    continue
                sign, word = delta[0], delta[1:]
                if not word:
                    continue
                if sign == '+':
                    qs = qs.filter(**{f'{field}__icontains': word})
                elif sign == '-':
                    qs = qs.exclude(**{f'{field}__icontains': word})

        # --- stats ---
        stats = qs.aggregate(
            total=Count('id'),
            range_start=Min('dat_von'),
            range_end=Max('dat_bis'),
        )
        total = stats['total'] or 0

        # --- limit ---
        try:
            limit = int(request.query_params.get('limit', self.MAX_LIMIT))
        except (TypeError, ValueError):
            limit = self.MAX_LIMIT
        limit = max(1, min(limit, self.MAX_LIMIT))

        type_ids = list(qs.order_by('muenztyptitel').values_list('id', flat=True)[:limit])
        types_qs = Muenztyp.objects.filter(id__in=type_ids).select_related(
            'Nominal', 'Mzstaette', 'av_bildtyp', 'rv_bildtyp', 'Ref',
            'rv_beizeichen', 'rv_offizin_symbol',
        ).order_by('muenztyptitel')

        # Prefetch person names for dargestellt_av_eligius
        person_map = {}
        mztp_rows = Mztyp_Person.objects.filter(
            Mztyp_id__in=type_ids,
        ).select_related('idfk_Person').values_list('Mztyp_id', 'idfk_Person__name')
        for mztyp_id, pname in mztp_rows:
            person_map.setdefault(mztyp_id, []).append(pname)

        results = []
        for obj in types_qs:
            obj._dargestellt_names = ', '.join(person_map.get(obj.id, []))
            results.append(obj)

        serializer = MuenztypFilterSerializer(results, many=True)
        return Response({
            'ok': True,
            'total': total,
            'returned': len(serializer.data),
            'limit': limit,
            'range_start': stats.get('range_start'),
            'range_end': stats.get('range_end'),
            'types': serializer.data,
        })

    @staticmethod
    def _wildcard_to_lookup(raw_term):
        """Convert Concordia wildcard syntax (^, €, ?) to Django ORM lookup."""
        starts_with = raw_term.startswith('^')
        ends_with = raw_term.endswith('€') and len(raw_term) > 1
        core = raw_term
        if starts_with:
            core = core[1:]
        if ends_with:
            core = core[:-1]

        if '?' in core:
            # Django escaped '_' in (i)contains/startswith → '?' als echtes
            # Einzelzeichen-Wildcard über einen Regex abbilden.
            pattern = ''.join('.' if ch == '?' else re.escape(ch) for ch in core)
            if starts_with:
                pattern = f'^{pattern}'
            if ends_with:
                pattern = f'{pattern}$'
            return ('iregex', pattern)

        if starts_with and ends_with:
            return ('iexact', core)
        if starts_with:
            return ('istartswith', core)
        if ends_with:
            return ('iendswith', core)
        return ('icontains', core)

    @staticmethod
    def _wildcard_mintmark_regex(raw_term):
        """Convert mintMark wildcard syntax so ? matches one char or a [symbol]."""
        starts_with = raw_term.startswith('^')
        ends_with = raw_term.endswith('€') and len(raw_term) > 1
        core = raw_term
        if starts_with:
            core = core[1:]
        if ends_with:
            core = core[:-1]

        parts = []
        for char in core:
            if char == '?':
                parts.append(r'(\[[^]]+\]|.)')
            else:
                parts.append(re.escape(char))

        pattern = ''.join(parts)
        if starts_with:
            pattern = f'^{pattern}'
        if ends_with:
            pattern = f'{pattern}$'
        return pattern
