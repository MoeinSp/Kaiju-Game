from django.urls import path

from sitepages import views

app_name = "sitepages"

urlpatterns = [
    path("", views.home, name="home"),
    path("about/", views.about, name="about"),
    path("contact/", views.contact, name="contact"),
    path("pricing/", views.pricing, name="pricing"),
    path("terms/", views.terms, name="terms"),
    path("privacy/", views.privacy, name="privacy"),
    path("refund/", views.refund, name="refund"),
    path("complaints/", views.complaints, name="complaints"),
]
