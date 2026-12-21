"""djangoproject URL Configuration

The `urlpatterns` list routes URLs to views. For more information please see:
    https://docs.djangoproject.com/en/2.1/topics/http/urls/
Examples:
Function views
    1. Add an import:  from my_app import views
    2. Add a URL to urlpatterns:  path('', views.home, name='home')
Class-based views
    1. Add an import:  from other_app.views import Home
    2. Add a URL to urlpatterns:  path('', Home.as_view(), name='home')
Including another URLconf
    1. Import the include() function: from django.urls import include, path
    2. Add a URL to urlpatterns:  path('blog/', include('blog.urls'))

Add django_select to your urlconf if you use any ModelWidgets:

url(r'^select2/', include('django_select2.urls')),
"""
from django.contrib import admin
from django.urls import path, include, re_path
from django.conf import settings
from django.conf.urls.static import static
from django.views.decorators.cache import cache_page
from django.views.decorators.csrf import csrf_protect
from slg.language_views import switch_language
from django.views.i18n import JavaScriptCatalog
from django.views.generic import RedirectView, TemplateView
from django.views.decorators.http import last_modified
from django.utils import timezone
from rest_framework import routers, serializers, viewsets

from slg.api_views import ExportObjLSNO
from slg.lab_views import lab, health
from slg import webmcp
from slg import seo
from slg.oai.views import oai_endpoint
from slg.oai.media import bild_weiterleitung

from slg.views import impressum, datenschutz, objekt_detail_partial, export_xlsx, get_konkordanzen, PraegeherrTimelineView, RvSchlagwortTimelineView, NominalModalView, PersonModalView, SammlungView, ObjektView, MzstaettenRView, jsonresp, rdfliboutput, collection_nomisma_rdf, collection_nomisma_void, MzUpdate, ObjCreateView, ObjUpdateView, TypView, AvSchlagwortView, RvSchlagwortView, ObjektDetail, objekt_list_view_mtoa, sammlungen_uebersicht

# csrf_protect innerhalb von cache_page, damit gecachte Antworten nie ein fremdes
# CSRF-Token ohne passendes Cookie ausliefern (Sprachumschalter in der Navbar).
browse_view = objekt_list_view_mtoa if settings.DEBUG else cache_page(60 * 5)(csrf_protect(objekt_list_view_mtoa))

# JS-Übersetzungskatalog: ändert sich nur mit einem Deploy. Die Navbar hängt
# ?l=<Sprache> an, damit der Browser-Cache je Sprache getrennt ist (die Sprache
# kommt sonst nur aus dem Cookie). Last-Modified = Prozessstart -> 304 nach Ablauf.
_ui_js_last_modified = timezone.now()
ui_js_view = JavaScriptCatalog.as_view(domain='django')
if not settings.DEBUG:
    # last_modified außen, sonst beantwortet cache_page If-Modified-Since mit 200.
    ui_js_view = last_modified(lambda request, **kwargs: _ui_js_last_modified)(cache_page(60 * 60 * 6)(ui_js_view))

urlpatterns = [
    # Temporary bridge until nginx serves /fotos/ directly, bypassing Django.
    re_path(
        r"^fotos/LSNOE/(?P<photo>(?:RA/(?:[0-9]+-[0-9]+/)?|UHA/)"
        r"(?:thumbnails/)?[\w-][\w.-]*\.(?:jpg|webp))\Z",
        RedirectView.as_view(url="/static/fotos/LSNOE/%(photo)s", permanent=False),
    ),
    path('google08d264f6f3dcadbd.html', TemplateView.as_view(
        template_name='slg/google08d264f6f3dcadbd.html',
    )),
    # Technische SEO: robots.txt und Sitemap-Index mit Teil-Sitemaps
    path('robots.txt', seo.robots_txt, name='robots_txt'),
    path('sitemap.xml', seo.sitemap_index, name='sitemap_index'),
    path('sitemap-<section>.xml', seo.sitemap_section, name='sitemap_section'),
    # Language is a cookie preference, never part of resource URLs/URIs.
    path('i18n/setlang/', switch_language, name='set_language'),
    path('i18n/ui.js', ui_js_view, name='ui_javascript_catalog'),
    path('oai/', oai_endpoint, name='oai_endpoint'),
    path('bild/<int:obj_id>/<slug:ansicht>/', bild_weiterleitung, name='bild_weiterleitung'),
    path('api/webmcp/manifest/', webmcp.manifest, name='webmcp_manifest'),
    path('api/webmcp/data/<str:tool_name>/', webmcp.data, name='webmcp_data'),
    path('api/webmcp/navigation/<str:tool_name>/', webmcp.navigation, name='webmcp_navigation'),
    path('api/webmcp/context/', webmcp.context, name='webmcp_context'),
    path('lab/', lab, name='lab'),
    path('health', health, name='health'),
    # /about/ kommt aus slg.urls (gecacht); ein Eintrag hier überschattete ihn.
    path('impressum/', impressum, name='impressum'),
    path('datenschutz/', datenschutz, name='datenschutz'),
    path('sammlungen/', sammlungen_uebersicht, name='sammlungen_uebersicht'),
    path('admin/', admin.site.urls),
    #path('posts/', include('posts.urls')),
    #path('slg/', include('slg.urls')),
    path('slg/<int:id>/', SammlungView, name='Sammlung'),
    path('slg/<int:id>/nomisma.rdf', collection_nomisma_rdf, name='collection_nomisma_rdf'),
    path('slg/<int:id>/void.rdf', collection_nomisma_void, name='collection_nomisma_void'),
    path('objekt/<int:id>/', ObjektView, name='Objekt'),
    path('typ/<int:id>/', TypView, name='Typ'),
    path('av_schlagwort/<int:id>/', AvSchlagwortView, name='AvSchlagwort'),
    path('rv_schlagwort/<int:id>/', RvSchlagwortView, name='RvSchlagwort'),
    path('rv_schlagwort/<int:id>/timeline', RvSchlagwortTimelineView, name='RvSchlagwortTimeline'),
    
    path('person/<int:id>/timeline', PraegeherrTimelineView, name='PraegeherrTimeline'),
    path('person/<int:id>/modal/', PersonModalView, name='PersonModal'),
    path('nominal/<int:id>/modal/', NominalModalView, name='NominalModal'),
    path('id/<int:id>/update/', MzUpdate, name='Objekt_Update'),
    path('id/<int:pk>/edit/', ObjUpdateView.as_view(), name='update_object'),
    path('create/', ObjCreateView.as_view(), name='create_object'),
    # path('id/<int:id>/update/', MzUpdate.as_view(), name='Objekt'),
    path('id/<int:id>.ttl', rdfliboutput, name='ObjTTl'),
    #path('slg/<int:id>.json', jsonresp, name='Objekt'),
    path('browse/', browse_view, name='Objektliste'),
    # path('slg/objekte/', include('django_select2.urls'), objekt_list_view, name='Objektliste'),
    #path('select2/',include('django_select2.urls')),
    #path('api-auth/', include('rest_framework.urls')),
    path('', include('slg.urls'), name='index'),
    # WICHTIG: Spezifische API-Routen müssen VOR dem allgemeinen 'api/' include stehen!
    # Die Reihenfolge ist kritisch: Django prüft URLs von oben nach unten.
    # Wenn 'api/' include zuerst kommt, wird 'api/objekt/<invnr>/' nie erreicht.
    path('api/objekt/<str:invnr>/', ObjektDetail.as_view(), name='api-objekt-detail'),
    # Eigener Namespace, damit {% url %}/reverse() die öffentlichen Pfade ohne /api/-Präfix liefern
    # (sonst gewinnt dieser zweite Include und alle Links zeigen auf /api/...; SEO: Duplicate Content).
    path('api/', include(('slg.urls', 'slg'), namespace='slg_api')),  # Allgemeine API-Routen (muss NACH spezifischen Routen stehen!)
    path('select2/', include('django_select2.urls')),
    path('adminactions/', include('adminactions.urls')),
    #path('api/postings/', include('slg.api.urls', 'slg', namespace='api-postings'))
    path('ajax/get-konkordanzen/', get_konkordanzen, name='get-konkordanzen'),
    path('export-obj-lsno/', ExportObjLSNO.as_view(), name='export-obj-lsno'),
    path('export_xlsx/', export_xlsx, name='export_xlsx'),
    path('objekt_detail_partial/', objekt_detail_partial, name='objekt_detail_partial'),
] 




if settings.DEBUG:
    import debug_toolbar
    urlpatterns = [
        path('__debug__/', include(debug_toolbar.urls)),
    ] + urlpatterns

# Nur Media-URLs im DEBUG-Modus hinzufügen und nie als Root-Catch-All ('/') registrieren.
# Sonst matcht django.views.static.serve z. B. '/browse' und verhindert APPEND_SLASH-Redirects.
media_url = getattr(settings, 'MEDIA_URL', '')
media_root = getattr(settings, 'MEDIA_ROOT', '')
if settings.DEBUG and media_url and media_url != '/' and media_root:
    urlpatterns = urlpatterns + static(media_url, document_root=media_root)
