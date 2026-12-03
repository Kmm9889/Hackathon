from django.urls import path

from portaria import views, views_auth

app_name = 'portaria'

urlpatterns = [
    path('', views.inicio, name='inicio'),
    path('pos-login/', views_auth.pos_login, name='pos_login'),
    path('meus-dados/', views.meus_dados, name='meus_dados'),
    path('portaria/', views.tela_portaria, name='tela_portaria'),
    path('historico/', views.historico_acessos, name='historico'),
    path('historico/exportar-csv/', views.exportar_historico_csv, name='exportar_historico_csv'),
    path('painel/', views.painel_administrativo, name='painel_administrativo'),
    path('midia/pessoa/<int:pessoa_id>/foto/', views.foto_pessoa, name='foto_pessoa'),
    path(
        'midia/pessoa/<int:pessoa_id>/codigo-barras/',
        views.barcode_pessoa,
        name='barcode_pessoa',
    ),
    path('api/identificar-rosto/', views.api_identificar_rosto, name='api_identificar_rosto'),
    path('api/buscar-pessoa/', views.api_buscar_pessoa, name='api_buscar_pessoa'),
    path(
        'api/buscar-codigo-barras/',
        views.api_buscar_por_codigo_barras,
        name='api_buscar_codigo_barras',
    ),
    path('api/pessoa/<int:pessoa_id>/', views.api_detalhe_pessoa, name='api_detalhe_pessoa'),
    path('api/registrar-acesso/', views.api_registrar_acesso, name='api_registrar_acesso'),
    path('api/registrar-visitante/', views.api_registrar_visitante, name='api_registrar_visitante'),
    path('api/solicitacao-saida/', views.api_criar_solicitacao_saida, name='api_criar_solicitacao_saida'),
    path(
        'api/solicitacao-saida/<int:solicitacao_id>/status/',
        views.api_status_solicitacao_saida,
        name='api_status_solicitacao_saida',
    ),
    path(
        'api/solicitacao-saida/<int:solicitacao_id>/simular/',
        views.api_simular_resposta_whatsapp,
        name='api_simular_resposta_whatsapp',
    ),
    path('webhook/whatsapp/', views.webhook_whatsapp, name='webhook_whatsapp'),
]
