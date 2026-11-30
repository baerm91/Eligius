import hashlib
import json

from django.contrib import admin, messages
from django.contrib.admin.helpers import ACTION_CHECKBOX_NAME
from django.contrib.admin.models import CHANGE, LogEntry
from django.contrib.contenttypes.models import ContentType
from django.core import signing
from django.db import IntegrityError, transaction
from django.db.models import Count
from django.template.response import TemplateResponse
from django.utils import timezone

from .models import Obj, Slg, SlgTeil, build_bild_urls_for_invnr, resolve_bildpfad
from .mtoa_sync import sync_objs_to_mtoa


class CollectionFilter(admin.RelatedFieldListFilter):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.title = 'Sammlung'


class SlgTeilAdmin(admin.ModelAdmin):
    search_fields = ('name', 'idfk_Slg_SlgTeil__name')
    list_display = ('name', 'collection')
    list_filter = (('idfk_Slg_SlgTeil', CollectionFilter),)
    list_select_related = ('idfk_Slg_SlgTeil',)
    actions = ('merge_parts',)

    @admin.display(description='Sammlung', ordering='idfk_Slg_SlgTeil__name')
    def collection(self, part):
        return part.idfk_Slg_SlgTeil

    def has_merge_permission(self, request):
        return (self.has_change_permission(request) and self.has_delete_permission(request)
                and request.user.has_perm('slg.change_obj'))

    @admin.action(permissions=['merge'], description='Sammlungsteile zusammenführen')
    def merge_parts(self, request, queryset):
        try:
            with transaction.atomic():
                return self._preview_or_merge(request, queryset)
        except ValueError as exc:
            self.message_user(request, str(exc), messages.ERROR)
        except IntegrityError:
            self.message_user(request, 'Datenkonflikt beim Zusammenführen. Alle Änderungen wurden zurückgesetzt.', messages.ERROR)

    def _preview_or_merge(self, request, queryset):
        confirm = 'confirm' in request.POST
        parts_query = queryset.select_related(None).order_by('pk')
        parts = list(parts_query.select_for_update() if confirm else parts_query)
        ids = [p.pk for p in parts]
        if 'target' in request.POST and set(map(str, ids)) != set(request.POST.getlist(ACTION_CHECKBOX_NAME)):
            raise ValueError('Die Auswahl hat sich geändert. Bitte die Sammlungsteile erneut auswählen.')
        collections = {p.idfk_Slg_SlgTeil_id for p in parts}
        if len(parts) < 2 or len(collections) != 1 or None in collections:
            raise ValueError('Bitte mindestens zwei Sammlungsteile derselben Sammlung auswählen.')
        collection_query = Slg.objects.select_for_update() if confirm else Slg.objects
        collection = collection_query.get(pk=collections.pop())
        for part in parts:
            part.idfk_Slg_SlgTeil = collection

        objects = Obj.objects.filter(SlgTeil_id__in=ids)
        member_query = objects.select_for_update() if confirm else objects
        members = list(member_query.order_by('pk').values_list('pk', 'SlgTeil_id', 'Slg_id', 'invnr'))
        if any(slg_id != collection.pk for _, _, slg_id, _ in members):
            raise ValueError('Mindestens ein Objekt hat eine abweichende oder fehlende Sammlung. Bitte die Zuordnung prüfen.')
        duplicate = (objects.order_by().values('invnr').annotate(n=Count('pk'))
                     .filter(n__gt=1).order_by('invnr').first())
        if duplicate:
            raise ValueError(f'Die Inventarnummer „{duplicate["invnr"]}“ kommt in mehreren ausgewählten Teilen vor. Bitte zuerst klären.')

        target = next((part for part in parts if str(part.pk) == request.POST.get('target')), None)
        settings = {p.pk: resolve_bildpfad(collection, p) for p in parts}
        state = [collection.pk, [(p.pk, p.name, settings[p.pk]) for p in parts], members, target.pk if target else None]
        revision = hashlib.sha256(json.dumps(state).encode()).hexdigest()
        signer = signing.Signer(salt='slg.collection-part.merge')
        if confirm:
            if target is None or request.POST.get('revision') != signer.sign(revision):
                self.message_user(request, 'Die Vorschau hat sich geändert. Bitte erneut prüfen.', messages.WARNING)
            else:
                self._merge(request, parts, target, members)
                return None

        rows = {p.pk: dict(part=p, count=0, path=settings[p.pk][0]) for p in parts}
        for _, part_id, _, invnr in members:
            row = rows[part_id]
            row['count'] += 1
            if target and part_id != target.pk and 'example' not in row:
                before = build_bild_urls_for_invnr(invnr, collection, row['part']) or {}
                after = build_bild_urls_for_invnr(invnr, collection, target) or {}
                for key in dict.fromkeys([*before, *after]):
                    if before.get(key) != after.get(key):
                        row.update(example=invnr, before=before.get(key), after=after.get(key))
                        break
        return TemplateResponse(request, 'admin/slg/slgteil/merge.html', {
            **self.admin_site.each_context(request), 'opts': self.model._meta,
            'title': 'Sammlungsteile zusammenführen', 'collection': collection,
            'rows': rows.values(), 'target': target, 'revision': signer.sign(revision),
            'different_paths': len(set(settings.values())) > 1 or any('example' in r for r in rows.values()),
            'action_checkbox_name': ACTION_CHECKBOX_NAME, 'return_url': request.get_full_path(),
        })

    def _merge(self, request, parts, target, members):
        sources = {p.pk: p for p in parts if p.pk != target.pk}
        changes = [(pk, sources[part_id], invnr) for pk, part_id, _, invnr in members if part_id in sources]
        content_type = ContentType.objects.get_for_model(Obj)
        for start in range(0, len(changes), 500):
            batch = changes[start:start + 500]
            obj_ids = [pk for pk, _, _ in batch]
            Obj.objects.filter(pk__in=obj_ids).update(SlgTeil=target, modified_at=timezone.now())
            sync_objs_to_mtoa(obj_ids)
            LogEntry.objects.bulk_create([
                LogEntry(user=request.user, content_type=content_type, object_id=str(pk),
                         object_repr=invnr, action_flag=CHANGE,
                         change_message=f'Sammlungsteil von {source.name} (ID {source.pk}) auf {target.name} (ID {target.pk}) geändert.')
                for pk, source, invnr in batch
            ])
        old_parts = SlgTeil.objects.filter(pk__in=sources)
        self.log_deletions(request, old_parts)
        names = ', '.join(f'{p.name} (ID {p.pk})' for p in sources.values())
        self.log_change(request, target, f'Sammlungsteile zusammengeführt: {names}. {len(changes)} Objekte übertragen.')
        _, deleted = old_parts.delete()
        if deleted != {SlgTeil._meta.label: len(sources)}:
            raise ValueError('Weitere verknüpfte Datensätze gefunden. Die Zusammenführung wurde zurückgesetzt.')
        self.message_user(request, f'Sammlungsteile in „{target.name}“ zusammengeführt. Übertragene Objekte: {len(changes)}.')
