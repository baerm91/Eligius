from django.urls import path, include
from django.views.decorators.cache import cache_page
from django.views.decorators.csrf import csrf_protect
from rest_framework import routers
from . import views
from . import api_views
from .views.api import assign_citation_group
from .views.type_sync import TypeSyncView
from .views.type_api import apply_review_description, apply_review_title, mark_type_reviewed, reopen_type
from .views.concordance_transfer import concordance_transfer_assign, concordance_transfer_list
#from .views import MzstaettenRView

router = routers.DefaultRouter()
router.register('mints/', views.MzstaettenRView)
urlpatterns = [
    # csrf_protect innerhalb von cache_page: Die Seiten enthalten {% csrf_token %}
    # (Sprachumschalter, Kontaktformular). Ohne csrf_protect würde cache_page die
    # Antwort ohne Set-Cookie/Vary: Cookie speichern und fremde Tokens ausliefern.
    path('', cache_page(60 * 5)(csrf_protect(views.index)), name="index_slg"),
    path('neuerschliessungen/', cache_page(60 * 5)(csrf_protect(views.neuerschliessungen)), name='neuerschliessungen'),
    path('pakete/<slug:slug>/', cache_page(60 * 5)(csrf_protect(views.paket_detail)), name='paket_detail'),
    path('about/', cache_page(60 * 30)(csrf_protect(views.about)), name="about"),
    #path('', include(router.urls)) 
    #path('<id>/', views.details, name="details_slg")
    path('api-token-auth/', api_views.obtain_auth_token, name='api_token_auth'),
    path('muenztyp/', views.MuenztypListCreate.as_view()),
    path('muenztyp/konkordanz/', views.muenztyp_konkordanz_create),
    path('muenztyp/<int:type_id>/konkordanz/', views.muenztyp_konkordanz_create),
    path('muenztyp/<int:type_id>/duplicate/', views.MuenztypDuplicateView.as_view()),
    path('muenztyp/<int:type_id>/datierung/', views.MuenztypDatingView.as_view()),
    path('muenztyp/<int:type_id>/kontrolliert/', mark_type_reviewed),
    path('muenztyp/<int:type_id>/in-bearbeitung/', reopen_type),
    path('muenztyp/<int:type_id>/titel/', apply_review_title),
    path('muenztyp/<int:type_id>/beschreibung/', apply_review_description),
    path('muenztyp_from_concordia/serie/avbeizeichen/', views.ConcordiaMuenztypCreateView.as_view(), {'series': True}),
    path('muenztyp_from_concordia/serie/', views.ConcordiaMuenztypCreateView.as_view(), {'series': True}),
    path('muenztyp_from_concordia/', views.ConcordiaMuenztypCreateView.as_view()),
    path('muenztyp_sync/', TypeSyncView.as_view()),
    path('muenztyp_filter/', views.MuenztypFilterView.as_view()),
    path('konkordanzen_bulk/', views.konkordanzen_bulk),
    path('export_coins/', views.export_coins_api, name='export_coins_api'),
    path('export_coin_states/', views.export_coin_states_api, name='export_coin_states_api'),
    path('objekt/', views.ObjektList.as_view()),
    path('objekte/bulk/', views.objekte_bulk_api, name='api-objekte-bulk'),
    path('objekte/gruppenkontrolle/', assign_citation_group, {'review': True}, name='api-gruppenkontrolle'),
    path('objekte/zitatgruppe/', assign_citation_group, name='api-zitatgruppe'),
    path('konkordanz_uebertrag/', concordance_transfer_list, name='api-konkordanz-uebertrag'),
    path('konkordanz_uebertrag/zuweisen/', concordance_transfer_assign, name='api-konkordanz-uebertrag-zuweisen'),
    path('objekt/<str:invnr>/personen/', views.ObjektPersonenView.as_view(), name='api-objekt-personen'),
    # API-Route 'objekt/<str:invnr>/' entfernt, da sie mit der Detailseiten-Route 'objekt/<int:id>/' kollidiert
    # Die API-Route ist weiterhin unter /api/objekt/<str:invnr>/ verfügbar
    path('avbildtyp/', views.AvBildtypList.as_view()),
    path('avbildtyp/<int:pk>/', views.AvBildtypDetail.as_view()),
    path('rvbildtyp/', views.RvBildtypList.as_view()),
    path('rvbildtyp/<int:pk>/', views.RvBildtypDetail.as_view()),
    path('mzstaette/', views.MzstaetteList.as_view()),
    path('mzstaette/<int:pk>/', views.MzstaetteDetail.as_view()),
    path('nominal/', views.NominalList.as_view()),
    path('person/', views.PersonList.as_view()),
    path('nominal/<int:pk>/', views.NominalDetail.as_view()),
    path('herstellungsmerkmale/', views.HerstellungsmerkmaleList.as_view()),
    path('sek_merkmale/', views.Sek_MerkmaleList.as_view()),
    path('muenzstand/', views.MuenzstandList.as_view()),
    path('muenzstand/<int:pk>/', views.MuenzstandDetail.as_view()),
    path('avbeizeichen/', views.AvBeizeichenList.as_view()),
    path('avbeizeichen/<int:pk>/', views.AvBeizeichenDetail.as_view()),
    path('avoffizin/', views.AvOffizinList.as_view()),
    path('avoffizin/<int:pk>/', views.AvOffizinDetail.as_view()),
    path('rvbeizeichen/', views.RvBeizeichenList.as_view()),
    path('rvbeizeichen/<int:pk>/', views.RvBeizeichenDetail.as_view()),
    path('rvoffizin/', views.RvOffizinList.as_view()),
    path('rvoffizin/<int:pk>/', views.RvOffizinDetail.as_view()),
    path('offizinsymbol/', views.OffizinSymbolList.as_view()),
    path('workflow/', views.WorkflowList.as_view()),
    path('workflow/<int:pk>/', views.WorkflowDetail.as_view()),
    path('ref/', views.RefList.as_view()),
    path('person_coin_images/', views.PersonCoinImagesView.as_view(), name='person-coin-images'),
    path('avschlagwort/', views.AvSchlagwortList.as_view(), name='avschlagwort-list'),
    path('avbildtyp-schlagwort/', views.AvBildtypSchlagwortList.as_view(), name='avbildtyp-schlagwort-list'),
    path('slgteil/<int:slg_id>/', views.SlgTeilListAPIView.as_view(), name='slgteil-list'),
    path('api/slgteile/<int:slg_id>/', views.SlgTeilListAPIView.as_view(), name='slgteil-list'),
    path('api/adjacent-invnrs/', views.get_adjacent_invnrs, name='adjacent_invnrs'),
    path('kontakt/', views.kontakt, name='kontakt'),
    path('objekt/<int:objekt_id>/aenderung/', views.objekt_aenderung, name='objekt_aenderung'),
    path('tools/graph/', views.graph_view, name='graph_view'),
    path('api/area-chart-data/', views.area_chart_data, name='area_chart_data'),
    path('api/facet/', views.facet_api, name='facet_api'),
    path('api/sammlungen/', views.sammlungen_api, name='sammlungen_api'),
    path('api/collections/', views.collections_api, name='collections_api'),
    path('api/stats/', views.stats_api, name='stats_api'),
    # path('api/context-coins/', views.context_coins, name='context_coins'),
    path('api/muenzen/<int:pk>/kontext/', views.CoinsContextAPI.as_view(), name='coin-context'),
    path('api/cycle-coin/', views.cycle_coin, name='cycle_coin'),
    # Neue API-Route für die Zeitleiste
    path('api/ereignisse/', views.ereignisse_api, name='ereignisse_api'),
    # Route für die Timeline-Ansicht
    path('timeline/', cache_page(60 * 5)(csrf_protect(views.timeline_view)), name='timeline_view'),
    # Katalog-URLs
    path('catalog/sort-titles/', views.catalog_sort_titles, name='catalog_sort_titles'),
    path('catalog/generate/', views.catalog_generate, name='catalog_generate'),
    
    # Excel Enrichment
    path('tools/excel-ocre-enrich/', views.excel_ocre_enrich, name='excel_ocre_enrich'),
]
