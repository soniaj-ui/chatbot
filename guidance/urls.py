from django.urls import path
from django.contrib.auth import views as auth_views

from . import auth_views as account_views
from . import call_views, knowledge_views, prompt_views, speech_views, views

urlpatterns = [
    path("login", auth_views.LoginView.as_view(template_name="guidance/login.html"), name="login"),
    path("register", account_views.register, name="register"),
    path("logout", auth_views.LogoutView.as_view(), name="logout"),
    path("", views.dashboard, name="dashboard"),
    path("api/catalogue", views.catalogue),
    path("api/enquiries", views.enquiries),
    path("api/enquiries/<int:enquiry_id>/sessions", call_views.start),
    path("api/sessions", call_views.sessions),
    path("api/sessions/<int:session_id>", call_views.session_detail),
    path("api/sessions/<int:session_id>/turns", call_views.turn),
    path("api/sessions/<int:session_id>/livekit-token", call_views.livekit_token),
    path("api/prompts", prompt_views.prompts),
    path("api/prompts/<int:prompt_id>/activate", prompt_views.activate_prompt),
    path("api/prompts/<int:prompt_id>/update", prompt_views.update_prompt),
    path("api/prompts/<int:prompt_id>/delete", prompt_views.delete_prompt),
    path("api/knowledge", knowledge_views.knowledge_documents),
    path("api/knowledge/<int:document_id>/delete", knowledge_views.delete_knowledge_document),
    path("api/speech", speech_views.speech),
    path("api/client-log", speech_views.client_log),
]
